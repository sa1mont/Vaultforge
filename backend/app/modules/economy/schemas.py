from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.economy.domain import MAX_BALANCE, OperationKind


class CurrencyCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    code: str = Field(min_length=2, max_length=16, pattern=r"^[a-z][a-z0-9_]{1,15}$")
    name: str = Field(min_length=1, max_length=64)


class CurrencyRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    name: str


class WalletCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    player_id: UUID
    currency_code: str = Field(min_length=2, max_length=16, pattern=r"^[a-z][a-z0-9_]{1,15}$")


class WalletRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    player_id: UUID
    currency_code: str
    balance: int
    version: int


class AdjustmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    wallet_id: UUID
    amount: int = Field(ge=1, le=MAX_BALANCE, strict=True)
    idempotency_key: UUID


class TransferRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_wallet_id: UUID
    target_wallet_id: UUID
    amount: int = Field(ge=1, le=MAX_BALANCE, strict=True)
    idempotency_key: UUID


class LedgerEntryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    transaction_id: UUID
    wallet_id: UUID
    wallet_version: int
    currency_code: str
    delta: int
    balance_after: int


class TransactionRead(BaseModel):
    id: UUID
    idempotency_key: UUID
    kind: OperationKind
    currency_code: str
    amount: int
    source_wallet_id: UUID | None
    target_wallet_id: UUID | None
    created_at: datetime
    entries: list[LedgerEntryRead]


class OperationResult(BaseModel):
    replayed: bool
    transaction: TransactionRead


class WalletHistoryEntry(LedgerEntryRead):
    kind: OperationKind
    created_at: datetime
