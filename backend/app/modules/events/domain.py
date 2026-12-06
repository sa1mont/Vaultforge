"""Versioned event contract and pure routing/retry rules."""
from collections import OrderedDict
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

CHANNEL = "vaultforge.v1.events"
EventType = Literal[
    "player.created", "inventory.created", "inventory.changed",
    "economy.wallet_created", "economy.transaction",
    "marketplace.listed", "marketplace.purchased", "marketplace.cancelled",
    "crafting.started", "crafting.completed", "crafting.cancelled",
]


class EventEnvelope(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: UUID
    schema_version: Literal[1] = 1
    event_type: EventType
    aggregate_type: str = Field(min_length=1, max_length=40)
    aggregate_id: UUID
    player_ids: list[UUID]
    payload: dict[str, Any]
    occurred_at: datetime


def visible_to(event: EventEnvelope, player_id: UUID | None) -> bool:
    # Market changes invalidate the global list, not just the participants' screens.
    return player_id is None or player_id in event.player_ids or event.event_type.startswith("marketplace.")


def retry_delay(attempt: int) -> int:
    if type(attempt) is not int or attempt < 1:
        raise ValueError("Attempt must be a positive integer")
    return min(300, 5 * 2 ** min(attempt - 1, 6))


class RecentEventIds:
    """Bounded process-local deduplication; not a durable delivery receipt."""
    def __init__(self, capacity: int = 2048):
        if capacity < 1:
            raise ValueError("Capacity must be positive")
        self.capacity = capacity
        self._ids: OrderedDict[UUID, None] = OrderedDict()

    def remember(self, event_id: UUID) -> bool:
        if event_id in self._ids:
            self._ids.move_to_end(event_id)
            return False
        self._ids[event_id] = None
        if len(self._ids) > self.capacity:
            self._ids.popitem(last=False)
        return True
