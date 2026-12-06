"""Periodic bounded outbox publishing task."""
import asyncio
from collections import Counter
from time import monotonic

from celery.utils.log import get_task_logger
from redis.asyncio import Redis

from app.core.config import get_settings
from app.db import models  # noqa: F401
from app.modules.events.relay import claim_events, deliver_claim
from app.workers.celery_app import celery_app
from app.workers.runtime import worker_sessions

logger = get_task_logger(__name__)


async def _relay():
    settings = get_settings()
    counts: Counter[str] = Counter()
    deadline = monotonic() + 35
    async with worker_sessions() as sessions:
        async with sessions() as session:
            claims = await claim_events(
                session, limit=settings.events_relay_batch_size,
                lease_seconds=settings.events_relay_lease_seconds,
            )
        if not claims:
            return counts
        counts["claimed"] = len(claims)
        async with Redis.from_url(
            settings.events_redis_url,
            socket_connect_timeout=3, socket_timeout=3,
        ) as redis:
            async def publish(channel: str, body: str) -> int:
                async with asyncio.timeout(4):
                    return await redis.publish(channel, body)
            for claim in claims:
                if monotonic() >= deadline:
                    # Unprocessed finite leases become due automatically.
                    break
                async with sessions() as session:
                    outcome = await deliver_claim(session, claim, publish)
                    counts[outcome] += 1
    return counts


@celery_app.task(name="vaultforge.events.relay", ignore_result=True)
def relay_outbox():
    counts = asyncio.run(_relay())
    if counts:
        logger.info("outbox relay %s", dict(counts))
