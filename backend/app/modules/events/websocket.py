"""Live invalidation stream. Clients must refetch state on reconnect."""
import asyncio
import logging
from contextlib import suppress
from collections.abc import Awaitable, Callable
from uuid import UUID

from fastapi import WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.modules.events.domain import CHANNEL, EventEnvelope, RecentEventIds, visible_to

logger = logging.getLogger(__name__)


async def _send(socket: WebSocket, message: dict) -> None:
    async with asyncio.timeout(5):
        await socket.send_json(message)


async def _receive_until_disconnect(socket: WebSocket) -> None:
    while True:
        message = await socket.receive()
        if message["type"] == "websocket.disconnect":
            return


async def _forward(socket: WebSocket, pubsub, player_id: UUID | None, private_only: bool = False) -> None:
    loop = asyncio.get_running_loop()
    next_heartbeat = loop.time() + 15
    recent = RecentEventIds()
    while True:
        message = await pubsub.get_message(ignore_subscribe_messages=False, timeout=1.0)
        if message is not None:
            if message["type"] == "subscribe":
                # A re-subscription implies a potential gap after Redis reconnect.
                await _send(socket, {"type": "resync_required"})
            elif message["type"] == "message":
                try:
                    event = EventEnvelope.model_validate_json(message["data"])
                except (ValidationError, ValueError, TypeError):
                    logger.warning("Ignored invalid event envelope from Redis")
                else:
                    if not visible_to(event, player_id) or not recent.remember(event.id):
                        continue
                    if private_only and player_id not in event.player_ids:
                        # Other players' market changes invalidate public listings,
                        # without revealing their purchase/transaction payload.
                        await _send(socket, {"type": "resync_required"})
                    else:
                        await _send(socket, {"type": "event", "event": event.model_dump(mode="json")})
        if loop.time() >= next_heartbeat:
            await _send(socket, {"type": "heartbeat"})
            next_heartbeat = loop.time() + 15


class SessionExpired(Exception):
    pass


async def _watch_session(still_valid: Callable[[], Awaitable[bool]]) -> None:
    while True:
        await asyncio.sleep(5)
        if not await still_valid():
            raise SessionExpired()


async def stream_events(socket: WebSocket, player_id: UUID | None, *, private_only: bool = False,
                        still_valid: Callable[[], Awaitable[bool]] | None = None) -> None:
    await socket.accept()
    close_code = 1000
    try:
        async with Redis.from_url(
            get_settings().events_redis_url, socket_connect_timeout=3,
            socket_timeout=5, health_check_interval=15,
        ) as redis:
            async with redis.pubsub() as pubsub:
                await pubsub.subscribe(CHANNEL)
                # Wait for subscription ACK before telling the client to refetch.
                async with asyncio.timeout(5):
                    while True:
                        message = await pubsub.get_message(ignore_subscribe_messages=False, timeout=1.0)
                        if message is not None and message["type"] == "subscribe":
                            break
                await _send(socket, {"type": "ready", "schema_version": 1, "resync_required": True})

                tasks = [
                    asyncio.create_task(_forward(socket, pubsub, player_id, private_only)),
                    asyncio.create_task(_receive_until_disconnect(socket)),
                ]
                if still_valid is not None:
                    tasks.append(asyncio.create_task(_watch_session(still_valid)))
                try:
                    done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                    for task in done:
                        task.result()
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
    except SessionExpired:
        close_code = 1008
    except WebSocketDisconnect:
        return
    except (RedisError, OSError, TimeoutError):
        close_code = 1013
        logger.warning("Live event stream interrupted; client must reconnect and resync")
    except RuntimeError:
        # ASGI send/disconnect race.
        return
    finally:
        with suppress(WebSocketDisconnect, RuntimeError, OSError):
            await socket.close(code=close_code)
