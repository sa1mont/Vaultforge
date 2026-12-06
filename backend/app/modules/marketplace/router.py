from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.modules.auth.dependencies import (Actor, Admin, player_scope, inventory_owner, wallet_owner, listing_owner, job_owner, transaction_owner, purchase_owner)
from app.modules.economy.domain import EconomyError
from app.modules.inventory.domain import InventoryError
from app.modules.marketplace import service
from app.modules.marketplace.domain import MarketError
from app.modules.marketplace.schemas import (
    BuyRequest, CancelRequest, ListingCreate, ListingRead, ListingResult,
    ListingStatus, PurchaseRead, PurchaseResult,
)


router = APIRouter(prefix="/marketplace", tags=["Marketplace"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


def _http_error(error: MarketError | InventoryError | EconomyError) -> HTTPException:
    if error.code in {
        "listing_not_found", "purchase_not_found", "inventory_not_found",
        "item_not_found", "wallet_not_found", "slot_empty",
    }:
        code = 404
    elif error.code in {
        "invalid_listing", "price_limit", "slot_out_of_range", "invalid_amount", "invalid_operation",
    }:
        code = 422
    else:
        code = 409

    return HTTPException(
        status_code=code,
        detail={"code": error.code, "message": error.message},
    )


@router.post(
    "/listings", response_model=ListingResult, status_code=status.HTTP_201_CREATED,
    responses={200: {"model": ListingResult, "description": "Idempotent replay"}},
)
async def create_listing(body: ListingCreate, actor: Actor, session: SessionDependency, response: Response):
    await inventory_owner(actor, body.source_inventory_id)
    await wallet_owner(actor, body.seller_wallet_id)
    try:
        result = await service.create_listing(session, body)
    except (MarketError, InventoryError, EconomyError) as error:
        raise _http_error(error) from error

    if result.replayed:
        response.status_code = status.HTTP_200_OK
    return result


@router.get("/listings", response_model=list[ListingRead])
async def list_listings(
    actor: Actor, session: SessionDependency,
    listing_status: ListingStatus | None = Query(None, alias="status"),
    item_template_id: UUID | None = None,
    seller_player_id: UUID | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    if actor.role != "admin" and seller_player_id != actor.player_id:
        if listing_status is not None and listing_status != "active":
            raise HTTPException(403, "Only active public listings are visible")
        listing_status = "active"
    return await service.list_listings(
        session, listing_status=listing_status, item_template_id=item_template_id,
        seller_player_id=seller_player_id, limit=limit, offset=offset,
    )


@router.get("/listings/{listing_id}", response_model=ListingRead)
async def get_listing(listing_id: UUID, actor: Actor, session: SessionDependency):
    try:
        listing = await service.get_listing(session, listing_id)
        if actor.role != "admin" and listing.status != "active" and listing.seller_player_id != actor.player_id:
            raise HTTPException(404, "Resource not found")
        return listing
    except MarketError as error:
        raise _http_error(error) from error


@router.post(
    "/listings/{listing_id}/buy", response_model=PurchaseResult, status_code=status.HTTP_201_CREATED,
    responses={200: {"model": PurchaseResult, "description": "Idempotent replay"}},
)
async def buy_listing(
    listing_id: UUID, body: BuyRequest, actor: Actor, session: SessionDependency, response: Response,
):
    await inventory_owner(actor, body.buyer_inventory_id)
    await wallet_owner(actor, body.buyer_wallet_id)
    try:
        result = await service.buy_listing(session, listing_id, body)
    except (MarketError, InventoryError, EconomyError) as error:
        raise _http_error(error) from error

    if result.replayed:
        response.status_code = status.HTTP_200_OK
    return result


@router.post("/listings/{listing_id}/cancel", response_model=ListingResult)
async def cancel_listing(listing_id: UUID, body: CancelRequest, actor: Actor, session: SessionDependency):
    await listing_owner(actor, listing_id)
    await inventory_owner(actor, body.return_inventory_id)
    try:
        return await service.cancel_listing(session, listing_id, body)
    except (MarketError, InventoryError, EconomyError) as error:
        raise _http_error(error) from error


@router.get("/purchases/{purchase_id}", response_model=PurchaseRead)
async def get_purchase(purchase_id: UUID, actor: Actor, session: SessionDependency):
    await purchase_owner(actor, purchase_id)
    try:
        return await service.get_purchase(session, purchase_id)
    except MarketError as error:
        raise _http_error(error) from error
