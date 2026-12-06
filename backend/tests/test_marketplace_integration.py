import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.modules.events.models import OutboxEvent
from app.db.session import SessionLocal, engine
from app.modules.catalog.models import ItemTemplate
from app.modules.catalog.schemas import ItemTemplateCreate
from app.modules.catalog.service import create_template
from app.modules.economy.domain import EconomyError, OperationCommand
from app.modules.economy.models import Currency, EconomyTransaction, LedgerEntry, Wallet
from app.modules.economy.schemas import CurrencyCreate, WalletCreate
from app.modules.economy.service import create_currency, create_wallet, execute_operation, get_wallet
from app.modules.inventory.models import Inventory, InventoryStack
from app.modules.inventory.service import add_items, get_inventory
from app.modules.marketplace import service
from app.modules.marketplace.domain import MarketError
from app.modules.marketplace.models import MarketCommand, MarketListing, MarketPurchase
from app.modules.marketplace.schemas import BuyRequest, CancelRequest, ListingCreate
from app.modules.players.models import Player
from app.modules.players.service import create_player


def require_test_database():
    if not get_settings().postgres_db.endswith("_test"):
        pytest.skip("Use a dedicated migrated database ending in _test")


async def prepare(session, suffix, usernames, buyer_funds):
    players = [await create_player(session, username) for username in usernames]
    currency = await create_currency(
        session, CurrencyCreate(code=f"m_{suffix}", name="Market gold"),
    )
    wallets = [
        await create_wallet(session, WalletCreate(player_id=p.id, currency_code=currency.code))
        for p in players
    ]
    item = await create_template(session, ItemTemplateCreate(
        code=f"iron_{suffix}", name="Iron", rarity="common", max_stack=100,
    ))
    await add_items(session, players[0].inventory.id, item.id, 10)
    for wallet in wallets[1:]:
        await execute_operation(session, OperationCommand(
            kind="credit", idempotency_key=uuid4(), amount=buyer_funds, target_wallet_id=wallet.id,
        ))
    return players, wallets, item


def listing_request(seller, wallet, quantity):
    return ListingCreate(
        source_inventory_id=seller.inventory.id, source_slot=0,
        seller_wallet_id=wallet.id, quantity=quantity, price_per_unit=10,
        idempotency_key=uuid4(),
    )


def buy_request(buyer, wallet, quantity):
    return BuyRequest(
        buyer_inventory_id=buyer.inventory.id, buyer_wallet_id=wallet.id,
        quantity=quantity, idempotency_key=uuid4(),
    )


async def quantity_of(session, player, item):
    view = await get_inventory(session, player.inventory.id)
    return sum(slot.quantity for slot in view.slots if slot.item_template_id == item.id)


@pytest.mark.integration
@pytest.mark.asyncio
async def test_marketplace_lifecycle_and_rollback():
    require_test_database()
    suffix = uuid4().hex[:12]
    usernames = [f"market_{label}_{suffix}" for label in ("a", "b")]
    try:
        async with engine.connect() as connection:
            outer = await connection.begin()
            try:
                async with AsyncSession(
                    bind=connection, expire_on_commit=False,
                    join_transaction_mode="create_savepoint",
                ) as session:
                    players, wallets, item = await prepare(session, suffix, usernames, 50)
                    seller, buyer = players
                    sw, bw = wallets
                    body = listing_request(seller, sw, 8)
                    listed = await service.create_listing(session, body)
                    listing_id = listed.listing.id
                    replay = await service.create_listing(session, body)
                    assert not listed.replayed and replay.replayed
                    assert replay.listing == listed.listing
                    assert await quantity_of(session, seller, item) == 2
                    await session.rollback()

                    buy = buy_request(buyer, bw, 3)
                    sold = await service.buy_listing(session, listing_id, buy)
                    assert sold.listing.remaining_quantity == 5
                    assert sold.purchase.total_price == 30
                    assert sold.purchase.economy_transaction_id == sold.transaction.id
                    assert len(sold.transaction.entries) == 2
                    assert {e.wallet_id: e.delta for e in sold.transaction.entries} == {bw.id: -30, sw.id: 30}
                    again = await service.buy_listing(session, listing_id, buy)
                    assert again.replayed and again.purchase == sold.purchase
                    assert again.transaction == sold.transaction
                    with pytest.raises(MarketError) as caught:
                        await service.buy_listing(session, listing_id, buy.model_copy(update={"quantity": 4}))
                    assert caught.value.code == "idempotency_conflict"

                    failed = buy_request(buyer, bw, 3)
                    with pytest.raises(EconomyError) as caught:
                        await service.buy_listing(session, listing_id, failed)
                    assert caught.value.code == "insufficient_funds"

                    # Inventory writes were attempted before the payment failed.
                    assert await quantity_of(session, buyer, item) == 3
                    assert (await service.get_listing(session, listing_id)).remaining_quantity == 5
                    assert (await get_wallet(session, bw.id)).balance == 20
                    assert await session.get(MarketCommand, failed.idempotency_key) is None
                    # Successful purchase only; its replay and rolled-back purchase add no event.
                    events = (await session.scalars(select(OutboxEvent).where(
                        OutboxEvent.aggregate_id == listing_id,
                        OutboxEvent.event_type == "marketplace.purchased",
                    ))).all()
                    assert len(events) == 1 and events[0].payload["purchase_id"] == str(sold.purchase.id)
                    additions = (await session.scalars(select(OutboxEvent).where(
                        OutboxEvent.aggregate_id == buyer.inventory.id,
                        OutboxEvent.event_type == "inventory.changed",
                    ))).all()
                    assert len(additions) == 1 and additions[0].payload["quantity"] == 3
                    await session.rollback()

                    cancel = CancelRequest(
                        return_inventory_id=seller.inventory.id, idempotency_key=uuid4(),
                    )
                    cancelled = await service.cancel_listing(session, listing_id, cancel)
                    assert cancelled.listing.status == "cancelled"
                    assert cancelled.listing.remaining_quantity == 0
                    assert (await service.cancel_listing(session, listing_id, cancel)).replayed
                    # Original snapshots survive later changes of the listing.
                    assert (await service.buy_listing(session, listing_id, buy)).listing == sold.listing

                    assert await quantity_of(session, seller, item) == 7
                    assert await quantity_of(session, buyer, item) == 3
                    assert (await get_wallet(session, sw.id)).balance == 30
                    assert (await get_wallet(session, bw.id)).balance == 20
                    purchases = (await session.scalars(
                        select(MarketPurchase).where(MarketPurchase.listing_id == listing_id)
                    )).all()
                    assert len(purchases) == 1
            finally:
                if outer.is_active:
                    await outer.rollback()
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_competing_buyers_and_concurrent_retry():
    require_test_database()
    suffix = uuid4().hex[:12]
    code = f"m_{suffix}"
    usernames = [f"market_{label}_{suffix}" for label in ("a", "b", "c")]
    command_keys = []
    try:
        async with SessionLocal() as session:
            players, wallets, item = await prepare(session, suffix, usernames, 100)
            body = listing_request(players[0], wallets[0], 5)
            command_keys.append(body.idempotency_key)
            listing_id = (await service.create_listing(session, body)).listing.id

        requests = [buy_request(players[i], wallets[i], 4) for i in (1, 2)]
        command_keys.extend(req.idempotency_key for req in requests)

        async def run(body):
            async with SessionLocal() as session:
                try:
                    return await service.buy_listing(session, listing_id, body)
                except MarketError as error:
                    return error.code

        results = await asyncio.wait_for(
            asyncio.gather(run(requests[0]), run(requests[1]), run(requests[0])),
            timeout=30,
        )
        successes = [result for result in results if not isinstance(result, str)]
        assert sum(not result.replayed for result in successes) == 1
        assert all(result.purchase == successes[0].purchase for result in successes)
        assert all(result == "insufficient_stock" for result in results if isinstance(result, str))
        if not isinstance(results[0], str):
            assert sorted(result.replayed for result in successes) == [False, True]
        else:
            assert len(successes) == 1

        async with SessionLocal() as session:
            listing = await service.get_listing(session, listing_id)
            assert listing.remaining_quantity == 1
            assert listing.status == "active"
            quantities = [await quantity_of(session, p, item) for p in players]
            assert quantities[0] == 5
            assert sorted(quantities[1:]) == [0, 4]
            assert sum(quantities) + listing.remaining_quantity == 10
            balances = [(await get_wallet(session, w.id)).balance for w in wallets]
            assert balances[0] == 40
            assert sorted(balances[1:]) == [60, 100]
            assert sum(balances) == 200
            purchases = (await session.scalars(
                select(MarketPurchase).where(MarketPurchase.listing_id == listing_id)
            )).all()
            assert len(purchases) == 1
    finally:
        try:
            async with SessionLocal.begin() as session:
                players_query = select(Player.id).where(Player.username.in_(usernames))
                for event_player_id in (await session.scalars(players_query)).all():
                    await session.execute(delete(OutboxEvent).where(OutboxEvent.player_ids.contains([str(event_player_id)])))
                inventories_query = select(Inventory.id).where(Inventory.player_id.in_(players_query))
                listings_query = select(MarketListing.id).where(MarketListing.seller_player_id.in_(players_query))
                await session.execute(delete(MarketCommand).where(MarketCommand.idempotency_key.in_(command_keys)))
                await session.execute(delete(MarketPurchase).where(MarketPurchase.listing_id.in_(listings_query)))
                await session.execute(delete(MarketListing).where(MarketListing.seller_player_id.in_(players_query)))
                await session.execute(delete(LedgerEntry).where(LedgerEntry.currency_code == code))
                await session.execute(delete(EconomyTransaction).where(EconomyTransaction.currency_code == code))
                await session.execute(delete(Wallet).where(Wallet.currency_code == code))
                await session.execute(delete(InventoryStack).where(InventoryStack.inventory_id.in_(inventories_query)))
                await session.execute(delete(Inventory).where(Inventory.player_id.in_(players_query)))
                await session.execute(delete(Player).where(Player.username.in_(usernames)))
                await session.execute(delete(ItemTemplate).where(ItemTemplate.code == f"iron_{suffix}"))
                await session.execute(delete(Currency).where(Currency.code == code))
        finally:
            await engine.dispose()
