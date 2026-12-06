from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.modules.auth.dependencies import (Actor, Admin, player_scope, inventory_owner, wallet_owner, listing_owner, job_owner, transaction_owner, purchase_owner)
from app.modules.inventory import service
from app.modules.inventory.domain import InventoryError
from app.modules.inventory.schemas import (
    AddItemsRequest, InventoryRead, InventorySummary, MoveItemsRequest,
    MoveItemsResult, RemoveItemsRequest, WarehouseCreate,
)


router = APIRouter(prefix="/inventories", tags=["Inventory"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]

NOT_FOUND_CODES = {"inventory_not_found", "item_not_found", "player_not_found", "slot_empty"}


def _http_error(error: InventoryError) -> HTTPException:
    code = 404 if error.code in NOT_FOUND_CODES else 409
    if error.code == "slot_out_of_range":
        code = 422
    return HTTPException(
        status_code=code,
        detail={"code": error.code, "message": error.message},
    )


@router.post("", response_model=InventoryRead, status_code=status.HTTP_201_CREATED)
async def create_warehouse(body: WarehouseCreate, actor: Actor, session: SessionDependency):
    player_scope(actor, body.player_id)
    try:
        return await service.create_warehouse(session, body)
    except InventoryError as error:
        raise _http_error(error) from error


@router.get("", response_model=list[InventorySummary])
async def list_inventories(player_id: UUID, actor: Actor, session: SessionDependency):
    player_scope(actor, player_id)
    try:
        return await service.list_inventories(session, player_id)
    except InventoryError as error:
        raise _http_error(error) from error


@router.get("/{inventory_id}", response_model=InventoryRead)
async def get_inventory(inventory_id: UUID, actor: Actor, session: SessionDependency):
    await inventory_owner(actor, inventory_id)
    try:
        return await service.get_inventory(session, inventory_id)
    except InventoryError as error:
        raise _http_error(error) from error


@router.post("/{inventory_id}/add", response_model=InventoryRead)
async def add_items(
    inventory_id: UUID, body: AddItemsRequest, actor: Admin, session: SessionDependency,
):
    try:
        return await service.add_items(
            session, inventory_id, body.item_template_id, body.quantity,
        )
    except InventoryError as error:
        raise _http_error(error) from error


@router.post("/{inventory_id}/remove", response_model=InventoryRead)
async def remove_items(
    inventory_id: UUID, body: RemoveItemsRequest, actor: Actor, session: SessionDependency,
):
    await inventory_owner(actor, inventory_id)
    try:
        return await service.remove_items(
            session, inventory_id, body.slot_index, body.quantity,
        )
    except InventoryError as error:
        raise _http_error(error) from error


@router.post("/{inventory_id}/move", response_model=MoveItemsResult)
async def move_items(
    inventory_id: UUID, body: MoveItemsRequest, actor: Actor, session: SessionDependency,
):
    await inventory_owner(actor, inventory_id)
    await inventory_owner(actor, body.target_inventory_id)
    try:
        return await service.move_items(
            session, inventory_id, body.source_slot,
            body.target_inventory_id, body.target_slot, body.quantity,
        )
    except InventoryError as error:
        raise _http_error(error) from error
