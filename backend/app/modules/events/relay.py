"""Transactional outbox relay. Network I/O never holds a database lock."""
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from uuid import UUID, uuid4

from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.events.domain import CHANNEL, EventEnvelope, retry_delay
from app.modules.events.models import OutboxEvent
from app.modules.events.service import envelope


@dataclass(frozen=True)
class EventClaim:
    event: EventEnvelope
    token: UUID
    attempt: int


async def claim_events(
    session: AsyncSession, *, limit: int, lease_seconds: int,
    event_ids: tuple[UUID, ...] | None = None,
) -> list[EventClaim]:
    if not 1 <= limit <= 50 or not 1 <= lease_seconds <= 600:
        raise ValueError("Invalid relay batch or lease")
    async with session.begin():
        now = (await session.execute(select(func.clock_timestamp()))).scalar_one()
        statement = select(OutboxEvent).where(
            OutboxEvent.published_at.is_(None), OutboxEvent.next_attempt_at <= now,
        )
        if event_ids is not None:
            statement = statement.where(OutboxEvent.id.in_(event_ids))
        rows = (await session.scalars(
            statement.order_by(OutboxEvent.next_attempt_at, OutboxEvent.id)
            .limit(limit).with_for_update(skip_locked=True)
            .execution_options(populate_existing=True),
        )).all()
        claims = []
        for row in rows:
            row.lease_token = uuid4()
            row.next_attempt_at = now + timedelta(seconds=lease_seconds)
            row.attempt_count += 1
            claims.append(EventClaim(envelope(row), row.lease_token, row.attempt_count))
        await session.flush()
    return claims


async def finish_claim(
    session: AsyncSession, claim: EventClaim, error_code: str | None = None,
) -> bool:
    async with session.begin():
        row = (await session.scalars(
            select(OutboxEvent).where(OutboxEvent.id == claim.event.id)
            .with_for_update().execution_options(populate_existing=True),
        )).one_or_none()
        if row is None or row.published_at is not None or row.lease_token != claim.token:
            return False

        now = (await session.execute(select(func.clock_timestamp()))).scalar_one()
        # Calculate time before changing state, so autoflush never observes
        # a half-written transition (also with SQLAlchemy 2.1).
        if error_code is None:
            row.published_at = now
            row.next_attempt_at = None
            row.lease_token = None
            row.last_error = None
        else:
            row.next_attempt_at = now + timedelta(seconds=retry_delay(row.attempt_count))
            row.lease_token = None
            row.last_error = error_code[:64]
        await session.flush()
    return True


async def deliver_claim(
    session: AsyncSession, claim: EventClaim, publisher: Callable[[str, str], Awaitable[int]],
) -> str:
    # Successful Redis PUBLISH means the broker accepted it, not every client did.
    try:
        await publisher(CHANNEL, claim.event.model_dump_json())
    except (RedisError, OSError, TimeoutError):
        recorded = await finish_claim(session, claim, "redis_publish_failed")
        return "deferred" if recorded else "stale"
    recorded = await finish_claim(session, claim)
    return "published" if recorded else "stale"
