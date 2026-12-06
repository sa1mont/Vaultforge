from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import or_, select

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.modules.auth.schemas import Principal
from app.modules.auth.security import COOKIE_NAME, CSRF_HEADER, InvalidToken, origin_allowed
from app.modules.auth.service import authenticate
from app.modules.inventory.models import Inventory
from app.modules.economy.models import Wallet, EconomyTransaction
from app.modules.marketplace.models import MarketListing, MarketPurchase
from app.modules.crafting.models import CraftingJob

bearer = HTTPBearer(auto_error=False)
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def unauthorized():
    return HTTPException(401, "Authentication required", headers={"WWW-Authenticate": "Bearer"})


def reject_origin(request: Request, *, csrf: bool = True):
    if not origin_allowed(request.headers.get("origin"), get_settings().allowed_origins):
        raise HTTPException(403, "Origin not allowed")
    if csrf and request.headers.get(CSRF_HEADER) != "1":
        raise HTTPException(403, "CSRF header required")


async def current_actor(request: Request, credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]) -> Principal:
    if request.headers.get("authorization") and credentials is None:
        raise unauthorized()
    token = credentials.credentials if credentials else request.cookies.get(COOKIE_NAME)
    if not token:
        raise unauthorized()
    if credentials is None and request.method not in SAFE_METHODS:
        reject_origin(request)
    try:
        async with SessionLocal() as session:
            return await authenticate(session, token)
    except InvalidToken:
        raise unauthorized() from None


Actor = Annotated[Principal, Depends(current_actor)]


async def require_admin(actor: Actor) -> Principal:
    if actor.role != "admin":
        raise HTTPException(403, "Administrator role required")
    return actor


Admin = Annotated[Principal, Depends(require_admin)]


def player_scope(actor: Principal, player_id: UUID | None = None) -> UUID | None:
    if actor.role == "admin":
        return player_id
    if player_id is not None and player_id != actor.player_id:
        raise HTTPException(403, "Player scope forbidden")
    return actor.player_id


async def require_owned(actor: Principal, model, resource_id: UUID, owner_column):
    if actor.role == "admin":
        return
    async with SessionLocal() as session:
        allowed = await session.scalar(select(model.id).where(model.id == resource_id, owner_column == actor.player_id))
    if allowed is None:
        raise HTTPException(404, "Resource not found")


async def inventory_owner(actor: Principal, resource_id: UUID):
    await require_owned(actor, Inventory, resource_id, Inventory.player_id)


async def wallet_owner(actor: Principal, resource_id: UUID):
    await require_owned(actor, Wallet, resource_id, Wallet.player_id)


async def listing_owner(actor: Principal, resource_id: UUID):
    await require_owned(actor, MarketListing, resource_id, MarketListing.seller_player_id)


async def job_owner(actor: Principal, resource_id: UUID):
    await require_owned(actor, CraftingJob, resource_id, CraftingJob.player_id)


async def transaction_owner(actor: Principal, resource_id: UUID):
    if actor.role == "admin":
        return
    async with SessionLocal() as session:
        owned = select(Wallet.id).where(Wallet.player_id == actor.player_id)
        found = await session.scalar(select(EconomyTransaction.id).where(EconomyTransaction.id == resource_id,
            or_(EconomyTransaction.source_wallet_id.in_(owned), EconomyTransaction.target_wallet_id.in_(owned))))
    if found is None:
        raise HTTPException(404, "Resource not found")


async def purchase_owner(actor: Principal, resource_id: UUID):
    if actor.role == "admin":
        return
    async with SessionLocal() as session:
        found = await session.scalar(select(MarketPurchase.id).join(MarketListing, MarketListing.id == MarketPurchase.listing_id)
            .where(MarketPurchase.id == resource_id, or_(MarketPurchase.buyer_player_id == actor.player_id, MarketListing.seller_player_id == actor.player_id)))
    if found is None:
        raise HTTPException(404, "Resource not found")
