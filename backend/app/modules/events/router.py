from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, WebSocket
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session, SessionLocal
from app.core.config import get_settings
from app.modules.auth.dependencies import Actor, Admin, player_scope
from app.modules.auth.security import COOKIE_NAME, InvalidToken, origin_allowed
from app.modules.auth.service import authenticate
from app.modules.events.domain import EventType
from app.modules.events.schemas import EventRead, OutboxQueueRead
from app.modules.events.service import get_queue, list_events
from app.modules.events.websocket import stream_events

router = APIRouter(prefix="/events", tags=["Events"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


@router.get("", response_model=list[EventRead])
async def history(
    actor: Actor, session: SessionDependency, player_id: UUID | None = None,
    event_type: EventType | None = None,
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
):
    return await list_events(session, player_id=player_scope(actor, player_id), event_type=event_type,
                             limit=limit, offset=offset, include_marketplace=actor.role == "admin")


@router.get("/queue", response_model=OutboxQueueRead)
async def queue(actor: Admin, session: SessionDependency):
    return await get_queue(session)


@router.websocket("/ws")
async def websocket(socket: WebSocket, player_id: UUID | None = None):
    authorization = socket.headers.get("authorization", "")
    scheme, _, bearer_token = authorization.partition(" ")
    if authorization and (scheme.lower() != "bearer" or not bearer_token):
        await socket.close(code=1008)
        return
    token = bearer_token if authorization else socket.cookies.get(COOKIE_NAME)
    if not token or not origin_allowed(socket.headers.get("origin"), get_settings().allowed_origins, required=not bool(authorization)):
        await socket.close(code=1008)
        return
    try:
        async with SessionLocal() as session:
            actor = await authenticate(session, token)
    except InvalidToken:
        await socket.close(code=1008)
        return
    if actor.role != "admin":
        if player_id is not None and player_id != actor.player_id:
            await socket.close(code=1008)
            return
        player_id = actor.player_id

    async def still_valid() -> bool:
        try:
            async with SessionLocal() as session:
                current = await authenticate(session, token)
            return current == actor
        except InvalidToken:
            return False

    await stream_events(socket, player_id, private_only=actor.role != "admin", still_valid=still_valid)
