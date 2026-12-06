from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, WebSocket
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.modules.events.domain import EventType
from app.modules.events.schemas import EventRead, OutboxQueueRead
from app.modules.events.service import get_queue, list_events
from app.modules.events.websocket import stream_events

router = APIRouter(prefix="/events", tags=["Events"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


@router.get("", response_model=list[EventRead])
async def history(
    session: SessionDependency, player_id: UUID | None = None,
    event_type: EventType | None = None,
    limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
):
    return await list_events(session, player_id=player_id, event_type=event_type, limit=limit, offset=offset)


@router.get("/queue", response_model=OutboxQueueRead)
async def queue(session: SessionDependency):
    return await get_queue(session)


@router.websocket("/ws")
async def websocket(socket: WebSocket, player_id: UUID | None = None):
    # Filtering is for client UX, NOT authorization. Local MVP only.
    await stream_events(socket, player_id)
