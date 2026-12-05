from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


Rarity = Literal["common", "rare", "epic", "legendary"]


class ItemTemplateCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    code: str = Field(min_length=2, max_length=64, pattern=r"^[a-z0-9_]+$")
    name: str = Field(min_length=1, max_length=100)
    rarity: Rarity
    max_stack: int = Field(ge=1, le=100000, strict=True)
    attributes: dict[str, Any] = Field(default_factory=dict)


class ItemTemplateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    name: str
    rarity: Rarity
    max_stack: int
    attributes: dict[str, Any]
