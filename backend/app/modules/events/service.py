"""Append-only domain events in the caller's own unit of work."""
from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.events.domain import EventEnvelope, EventType
from app.modules.events.models import OutboxEvent
from app.modules.events.schemas import EventRead, OutboxQueueRead


def emit_event(
    session: AsyncSession, event_type: EventType, aggregate_type: str,
    aggregate_id: UUID, player_ids: list[UUID], payload: dict[str, Any],
) -> UUID:
    if not session.in_transaction():
        raise RuntimeError("Events require the caller's active transaction")
    event = EventEnvelope(
        id=uuid4(), event_type=event_type, aggregate_type=aggregate_type,
        aggregate_id=aggregate_id, player_ids=sorted(set(player_ids), key=lambda x: x.int),
        payload=payload, occurred_at=datetime.now(timezone.utc),
    )
    data = event.model_dump(mode="json")
    # occurred_at and next_attempt_at use PostgreSQL defaults, not the app clock.
    session.add(OutboxEvent(
        id=event.id, schema_version=1, event_type=event.event_type,
        aggregate_type=event.aggregate_type, aggregate_id=event.aggregate_id,
        player_ids=data["player_ids"], payload=data["payload"],
    ))
    return event.id


def envelope(row: OutboxEvent) -> EventEnvelope:
    return EventEnvelope(
        id=row.id, schema_version=row.schema_version, event_type=row.event_type,
        aggregate_type=row.aggregate_type, aggregate_id=row.aggregate_id,
        player_ids=row.player_ids, payload=row.payload, occurred_at=row.occurred_at,
    )


def event_read(row: OutboxEvent) -> EventRead:
    return EventRead(
        **envelope(row).model_dump(),
        published_at=row.published_at, attempt_count=row.attempt_count,
        next_attempt_at=row.next_attempt_at, last_error=row.last_error,
    )


async def list_events(
    session: AsyncSession, *, player_id: UUID | None, event_type: EventType | None,
    limit: int, offset: int, include_marketplace: bool = True,
) -> list[EventRead]:
    statement = select(OutboxEvent)
    if player_id is not None:
        own = OutboxEvent.player_ids.contains([str(player_id)])
        statement = statement.where(or_(own, OutboxEvent.event_type.startswith("marketplace.")) if include_marketplace else own)
    if event_type is not None:
        statement = statement.where(OutboxEvent.event_type == event_type)
    rows = (await session.scalars(
        statement.order_by(OutboxEvent.occurred_at.desc(), OutboxEvent.id.desc())
        .limit(limit).offset(offset),
    )).all()
    return [event_read(row) for row in rows]


async def get_queue(session: AsyncSession) -> OutboxQueueRead:
    now = func.statement_timestamp()
    pending = OutboxEvent.published_at.is_(None)
    statement = select(
        func.count().filter(pending).label("pending"),
        func.count().filter(pending, OutboxEvent.next_attempt_at <= now).label("due"),
        func.count().filter(pending, OutboxEvent.next_attempt_at > now, OutboxEvent.lease_token.is_not(None)).label("leased"),
        func.count().filter(pending, OutboxEvent.next_attempt_at > now, OutboxEvent.lease_token.is_(None)).label("retry_waiting"),
        func.count().filter(OutboxEvent.published_at.is_not(None)).label("published"),
    ).select_from(OutboxEvent)
    return OutboxQueueRead(**(await session.execute(statement)).mappings().one())
