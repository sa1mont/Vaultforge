from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class PlayerCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str = Field(min_length=3, max_length=32, pattern=r"^[a-z0-9_]{3,32}$")


class InventorySummary(BaseModel):
    id: UUID
    kind: str
    capacity: int


class PlayerProfile(BaseModel):
    id: UUID
    username: str
    created_at: datetime
    inventory: InventorySummary
