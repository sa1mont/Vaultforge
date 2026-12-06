from typing import Literal
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field, SecretStr

Role = Literal["player", "admin"]


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=32, pattern=r"^[a-z0-9_]{3,32}$")
    password: SecretStr = Field(min_length=12, max_length=128)


class AccountRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    username: str
    player_id: UUID
    role: Role


class Principal(AccountRead):
    session_id: UUID


class TokenRead(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class BindAccount(Credentials):
    player_id: UUID


class DirectoryEntry(BaseModel):
    id: UUID
    username: str


class RecipientWallet(BaseModel):
    id: UUID
    currency_code: str
