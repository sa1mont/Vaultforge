from datetime import datetime

from pydantic import BaseModel

from app.modules.events.domain import EventEnvelope


class EventRead(EventEnvelope):
    published_at: datetime | None
    attempt_count: int
    next_attempt_at: datetime | None
    last_error: str | None


class OutboxQueueRead(BaseModel):
    pending: int
    due: int
    leased: int
    retry_waiting: int
    published: int
