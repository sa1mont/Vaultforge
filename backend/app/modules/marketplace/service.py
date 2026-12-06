from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.events.service import emit_event

from app.modules.economy import service as economy
from app.modules.economy.domain import OperationCommand
from app.modules.inventory import service as inventory
from app.modules.marketplace.domain import MarketError, listing_total, plan_cancel, plan_purchase
from app.modules.marketplace.models import MarketCommand, MarketListing, MarketPurchase
from app.modules.marketplace.schemas import (
    BuyRequest, CancelRequest, ListingCreate, ListingRead, ListingResult,
    PurchaseRead, PurchaseResult,
)


async def _reserve_command(
    session: AsyncSession, key: UUID, kind: str, request_data: dict[str, Any],
) -> tuple[MarketCommand, bool]:
    if not session.in_transaction():
        raise RuntimeError("Market command requires an active transaction")

    statement = (
        insert(MarketCommand)
        .values(idempotency_key=key, kind=kind, request_data=request_data)
        .on_conflict_do_nothing(index_elements=[MarketCommand.idempotency_key])
        .returning(MarketCommand)
    )
    command = (await session.execute(statement)).scalar_one_or_none()
    if command is not None:
        return command, False

    existing = (await session.scalars(
        select(MarketCommand).where(MarketCommand.idempotency_key == key)
    )).one_or_none()

    if existing is None:
        raise MarketError("retry_required", "Retry using the same idempotency key")
    if existing.kind != kind or existing.request_data != request_data:
        raise MarketError("idempotency_conflict", "Key belongs to another marketplace command")
    if existing.response_data is None:
        # A normal successful command commits its response in the same transaction.
        raise MarketError("retry_required", "Stored command has no completed response")

    return existing, True


def _request_data(body: BaseModel, listing_id: UUID | None = None) -> dict[str, Any]:
    data = body.model_dump(mode="json", exclude={"idempotency_key"})
    if listing_id is not None:
        data["listing_id"] = str(listing_id)
    return data


async def _save_result(
    session: AsyncSession, command: MarketCommand, result: BaseModel,
) -> None:
    command.response_data = result.model_dump(mode="json")
    await session.flush()


def _replay_data(command: MarketCommand) -> dict[str, Any]:
    # Return the original snapshot, not the current mutable listing state.
    return {**command.response_data, "replayed": True}


async def _lock_listing(session: AsyncSession, listing_id: UUID) -> MarketListing:
    statement = (
        select(MarketListing)
        .where(MarketListing.id == listing_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    listing = (await session.scalars(statement)).one_or_none()
    if listing is None:
        raise MarketError("listing_not_found", "Listing not found")
    return listing


async def create_listing(session: AsyncSession, body: ListingCreate) -> ListingResult:
    async with session.begin():
        command, replayed = await _reserve_command(
            session, body.idempotency_key, "list", _request_data(body),
        )
        if replayed:
            return ListingResult.model_validate(_replay_data(command))

        listing_total(body.quantity, body.price_per_unit)

        seller_inventory = (await inventory.lock_inventories(
            session, body.source_inventory_id,
        ))[body.source_inventory_id]
        seller_wallet = (await economy.lock_wallets(
            session, body.seller_wallet_id,
        ))[body.seller_wallet_id]

        if seller_inventory.player_id != seller_wallet.player_id:
            raise MarketError("ownership_mismatch", "Seller inventory and wallet belong to different players")

        # Move quantity out of the source stack into the listing reservation.
        template_id = await inventory.remove_items_in_transaction(
            session, seller_inventory, body.source_slot, body.quantity,
        )

        listing = MarketListing(
            id=uuid4(),
            seller_player_id=seller_inventory.player_id,
            seller_wallet_id=seller_wallet.id,
            source_inventory_id=seller_inventory.id,
            item_template_id=template_id,
            currency_code=seller_wallet.currency_code,
            initial_quantity=body.quantity,
            remaining_quantity=body.quantity,
            price_per_unit=body.price_per_unit,
            status="active",
        )
        session.add(listing)
        await session.flush()
        await session.refresh(listing, ["created_at"])

        result = ListingResult(listing=ListingRead.model_validate(listing))
        emit_event(session, "marketplace.listed", "listing", listing.id, [listing.seller_player_id], {"listing_id": str(listing.id), "item_template_id": str(listing.item_template_id), "quantity": listing.initial_quantity})
        await _save_result(session, command, result)

    return result


async def buy_listing(
    session: AsyncSession, listing_id: UUID, body: BuyRequest,
) -> PurchaseResult:
    # One unit of work for stock, inventory, wallet, ledger and receipt.
    async with session.begin():
        command, replayed = await _reserve_command(
            session, body.idempotency_key, "buy", _request_data(body, listing_id),
        )
        if replayed:
            return PurchaseResult.model_validate(_replay_data(command))

        listing = await _lock_listing(session, listing_id)
        purchase_plan = plan_purchase(
            listing.status, listing.remaining_quantity, body.quantity, listing.price_per_unit,
        )

        buyer_inventory = (await inventory.lock_inventories(
            session, body.buyer_inventory_id,
        ))[body.buyer_inventory_id]

        wallets = await economy.lock_wallets(
            session, body.buyer_wallet_id, listing.seller_wallet_id,
        )
        buyer_wallet = wallets[body.buyer_wallet_id]
        seller_wallet = wallets[listing.seller_wallet_id]

        if buyer_inventory.player_id != buyer_wallet.player_id:
            raise MarketError("ownership_mismatch", "Buyer inventory and wallet belong to different players")
        if buyer_wallet.player_id == listing.seller_player_id:
            raise MarketError("self_purchase", "Seller cannot buy their own listing")
        if seller_wallet.player_id != listing.seller_player_id:
            raise MarketError("ownership_mismatch", "Listing seller wallet is invalid")
        if buyer_wallet.currency_code != listing.currency_code:
            raise MarketError("currency_mismatch", "Buyer wallet uses the wrong currency")

        # These helpers flush when needed, but neither commits.
        await inventory.add_items_in_transaction(
            session, buyer_inventory, listing.item_template_id, body.quantity,
        )

        payment = await economy.execute_operation_in_transaction(
            session,
            OperationCommand(
                kind="transfer", idempotency_key=uuid4(),
                amount=purchase_plan.total_price,
                source_wallet_id=buyer_wallet.id,
                target_wallet_id=seller_wallet.id,
            ),
            locked_wallets=wallets,
        )
        if payment.replayed:
            # An internal payment key must be fresh; never reuse another receipt.
            raise MarketError("retry_required", "Unexpected payment-key collision; retry market command")

        listing.remaining_quantity = purchase_plan.remaining_quantity
        listing.status = purchase_plan.status

        purchase = MarketPurchase(
            id=uuid4(),
            listing_id=listing.id,
            buyer_player_id=buyer_wallet.player_id,
            buyer_inventory_id=buyer_inventory.id,
            buyer_wallet_id=buyer_wallet.id,
            currency_code=listing.currency_code,
            quantity=body.quantity,
            price_per_unit=listing.price_per_unit,
            total_price=purchase_plan.total_price,
            economy_transaction_id=payment.transaction.id,
        )
        session.add(purchase)
        await session.flush()
        await session.refresh(purchase, ["created_at"])

        result = PurchaseResult(
            purchase=PurchaseRead.model_validate(purchase),
            listing=ListingRead.model_validate(listing),
            transaction=payment.transaction,
        )
        emit_event(session, "marketplace.purchased", "listing", listing.id, [listing.seller_player_id, buyer_wallet.player_id], {"listing_id": str(listing.id), "purchase_id": str(purchase.id), "item_template_id": str(listing.item_template_id), "quantity": purchase.quantity, "total_price": purchase.total_price, "currency_code": listing.currency_code, "remaining_quantity": listing.remaining_quantity, "buyer_player_id": str(buyer_wallet.player_id), "seller_player_id": str(listing.seller_player_id)})
        await _save_result(session, command, result)

    return result


async def cancel_listing(
    session: AsyncSession, listing_id: UUID, body: CancelRequest,
) -> ListingResult:
    async with session.begin():
        command, replayed = await _reserve_command(
            session, body.idempotency_key, "cancel", _request_data(body, listing_id),
        )
        if replayed:
            return ListingResult.model_validate(_replay_data(command))

        listing = await _lock_listing(session, listing_id)
        quantity = plan_cancel(listing.status, listing.remaining_quantity)

        target = (await inventory.lock_inventories(
            session, body.return_inventory_id,
        ))[body.return_inventory_id]

        if target.player_id != listing.seller_player_id:
            raise MarketError("ownership_mismatch", "Reserved items must return to the seller")

        await inventory.add_items_in_transaction(
            session, target, listing.item_template_id, quantity,
        )

        listing.remaining_quantity = 0
        listing.status = "cancelled"
        await session.flush()

        result = ListingResult(listing=ListingRead.model_validate(listing))
        emit_event(session, "marketplace.cancelled", "listing", listing.id, [listing.seller_player_id], {"listing_id": str(listing.id), "returned_quantity": quantity, "item_template_id": str(listing.item_template_id)})
        await _save_result(session, command, result)

    return result


async def list_listings(
    session: AsyncSession, *, listing_status: str | None,
    item_template_id: UUID | None, seller_player_id: UUID | None,
    limit: int, offset: int,
) -> list[ListingRead]:
    statement = select(MarketListing)
    if listing_status is not None:
        statement = statement.where(MarketListing.status == listing_status)
    if item_template_id is not None:
        statement = statement.where(MarketListing.item_template_id == item_template_id)
    if seller_player_id is not None:
        statement = statement.where(MarketListing.seller_player_id == seller_player_id)

    statement = statement.order_by(
        MarketListing.created_at.desc(), MarketListing.id.desc(),
    ).offset(offset).limit(limit)

    rows = (await session.scalars(statement)).all()
    return [ListingRead.model_validate(row) for row in rows]


async def get_listing(session: AsyncSession, listing_id: UUID) -> ListingRead:
    listing = await session.get(MarketListing, listing_id, populate_existing=True)
    if listing is None:
        raise MarketError("listing_not_found", "Listing not found")
    return ListingRead.model_validate(listing)


async def get_purchase(session: AsyncSession, purchase_id: UUID) -> PurchaseRead:
    purchase = await session.get(MarketPurchase, purchase_id)
    if purchase is None:
        raise MarketError("purchase_not_found", "Purchase not found")
    return PurchaseRead.model_validate(purchase)
