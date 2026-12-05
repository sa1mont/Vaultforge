from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.economy.domain import MAX_BALANCE
from app.modules.economy.schemas import TransactionRead
from app.modules.marketplace.domain import MAX_LISTING_QUANTITY


ListingStatus = Literal["active", "sold", "cancelled"]


class ListingCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_inventory_id: UUID
    source_slot: int = Field(ge=0, le=499, strict=True)
    seller_wallet_id: UUID
    quantity: int = Field(ge=1, le=MAX_LISTING_QUANTITY, strict=True)
    price_per_unit: int = Field(ge=1, le=MAX_BALANCE, strict=True)
    idempotency_key: UUID


class BuyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    buyer_inventory_id: UUID
    buyer_wallet_id: UUID
    quantity: int = Field(ge=1, le=MAX_LISTING_QUANTITY, strict=True)
    idempotency_key: UUID


class CancelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    return_inventory_id: UUID
    idempotency_key: UUID


class ListingRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    seller_player_id: UUID
    seller_wallet_id: UUID
    source_inventory_id: UUID
    item_template_id: UUID
    currency_code: str
    initial_quantity: int
    remaining_quantity: int
    price_per_unit: int
    status: ListingStatus
    created_at: datetime


class PurchaseRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    listing_id: UUID
    buyer_player_id: UUID
    buyer_inventory_id: UUID
    buyer_wallet_id: UUID
    currency_code: str
    quantity: int
    price_per_unit: int
    total_price: int
    economy_transaction_id: UUID
    created_at: datetime


class ListingResult(BaseModel):
    replayed: bool = False
    listing: ListingRead


class PurchaseResult(BaseModel):
    replayed: bool = False
    purchase: PurchaseRead
    listing: ListingRead
    transaction: TransactionRead
