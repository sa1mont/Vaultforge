from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.catalog.schemas import Rarity


class WarehouseCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    player_id: UUID
    kind: Literal["warehouse"] = "warehouse"
    capacity: int = Field(default=100, ge=1, le=500, strict=True)


class InventorySummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    player_id: UUID
    kind: str
    capacity: int


class StackRead(BaseModel):
    id: UUID
    slot_index: int
    item_template_id: UUID
    code: str
    name: str
    rarity: Rarity
    max_stack: int
    quantity: int


class InventoryRead(InventorySummary):
    used_slots: int
    slots: list[StackRead]


class AddItemsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    item_template_id: UUID
    quantity: int = Field(ge=1, le=1000000, strict=True)


class RemoveItemsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slot_index: int = Field(ge=0, le=499, strict=True)
    quantity: int = Field(ge=1, le=1000000, strict=True)


class MoveItemsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_slot: int = Field(ge=0, le=499, strict=True)
    target_inventory_id: UUID
    target_slot: int = Field(ge=0, le=499, strict=True)
    quantity: int = Field(ge=1, le=1000000, strict=True)


class MoveItemsResult(BaseModel):
    source: InventoryRead
    target: InventoryRead
