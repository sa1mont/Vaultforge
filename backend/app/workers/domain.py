"""Pure scheduling rules. PostgreSQL, not Redis, owns the schedule."""
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid5

# Stable and deliberately fixed across worker processes and releases.
COMPLETION_NAMESPACE = UUID("345bfe67-0afc-4689-b86c-80e6d0a2c20b")
BASE_RETRY_SECONDS = 10
MAX_RETRY_SECONDS = 300


@dataclass(frozen=True)
class DispatchClaim:
    job_id: UUID
    token: UUID
    attempt: int


def completion_key(job_id: UUID) -> UUID:
    return uuid5(COMPLETION_NAMESPACE, str(job_id))


def retry_delay(attempt: int) -> int:
    if type(attempt) is not int or attempt < 1:
        raise ValueError("Attempt must be a positive integer")
    return min(MAX_RETRY_SECONDS, BASE_RETRY_SECONDS * 2 ** min(attempt - 1, 5))


def next_retry_at(now: datetime, ready_at: datetime, attempt: int) -> datetime:
    if now.utcoffset() is None or ready_at.utcoffset() is None:
        raise ValueError("Expected timezone-aware timestamps")
    return max(ready_at, now + timedelta(seconds=retry_delay(attempt)))


def is_due(status: str, ready_at: datetime, next_attempt_at: datetime | None, now: datetime) -> bool:
    return status == "pending" and next_attempt_at is not None and ready_at <= now and next_attempt_at <= now
