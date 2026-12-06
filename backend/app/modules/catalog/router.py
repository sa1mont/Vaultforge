from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.modules.auth.dependencies import (Actor, Admin, player_scope, inventory_owner, wallet_owner, listing_owner, job_owner, transaction_owner, purchase_owner)
from app.modules.catalog import service
from app.modules.catalog.schemas import ItemTemplateCreate, ItemTemplateRead


router = APIRouter(prefix="/items", tags=["Catalog"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


@router.post("", response_model=ItemTemplateRead, status_code=status.HTTP_201_CREATED)
async def create_template(body: ItemTemplateCreate, actor: Admin, session: SessionDependency):
    try:
        return await service.create_template(session, body)
    except service.ItemCodeTaken as error:
        raise HTTPException(
            status_code=409,
            detail={"code": "item_code_taken", "message": "Item code already exists"},
        ) from error


@router.get("", response_model=list[ItemTemplateRead])
async def list_templates(
    actor: Actor, session: SessionDependency,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    return await service.list_templates(session, limit, offset)


@router.get("/{item_id}", response_model=ItemTemplateRead)
async def get_template(item_id: UUID, actor: Actor, session: SessionDependency):
    item = await service.get_template(session, item_id)
    if item is None:
        raise HTTPException(
            status_code=404,
            detail={"code": "item_not_found", "message": "Item template not found"},
        )
    return item
