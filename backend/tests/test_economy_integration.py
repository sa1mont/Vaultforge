import asyncio
from uuid import uuid4

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.modules.events.models import OutboxEvent
from app.db.session import SessionLocal, engine
from app.modules.economy.domain import EconomyError, OperationCommand
from app.modules.economy.models import Currency, EconomyTransaction, LedgerEntry, Wallet
from app.modules.economy.schemas import CurrencyCreate, WalletCreate
from app.modules.economy.service import (
    create_currency, create_wallet, execute_operation,
    get_wallet, get_wallet_history,
)
from app.modules.inventory.models import Inventory
from app.modules.players.models import Player
from app.modules.players.service import create_player


def require_test_database():
    if not get_settings().postgres_db.endswith("_test"):
        pytest.skip("Use a dedicated migrated database ending in _test")


def mint(wallet_id, amount, key=None):
    return OperationCommand(
        kind="credit", idempotency_key=key or uuid4(),
        amount=amount, target_wallet_id=wallet_id,
    )


def transfer(source_id, target_id, amount, key=None):
    return OperationCommand(
        kind="transfer", idempotency_key=key or uuid4(), amount=amount,
        source_wallet_id=source_id, target_wallet_id=target_id,
    )


@pytest.mark.integration
@pytest.mark.asyncio
async def test_ledger_idempotency_and_atomic_failures():
    require_test_database()
    suffix = uuid4().hex[:12]

    try:
        async with engine.connect() as connection:
            outer = await connection.begin()
            try:
                async with AsyncSession(
                    bind=connection,
                    expire_on_commit=False,
                    join_transaction_mode="create_savepoint",
                ) as session:
                    a = await create_player(session, f"test_econ_a_{suffix}")
                    b = await create_player(session, f"test_econ_b_{suffix}")
                    gold = await create_currency(session, CurrencyCreate(code=f"g_{suffix}", name="Gold"))
                    crystal = await create_currency(session, CurrencyCreate(code=f"c_{suffix}", name="Crystal"))
                    wa = await create_wallet(session, WalletCreate(player_id=a.id, currency_code=gold.code))
                    wb = await create_wallet(session, WalletCreate(player_id=b.id, currency_code=gold.code))
                    wc = await create_wallet(session, WalletCreate(player_id=b.id, currency_code=crystal.code))

                    command = mint(wa.id, 100)
                    first = await execute_operation(session, command)
                    again = await execute_operation(session, command)

                    assert first.replayed is False
                    assert again.replayed is True
                    assert first.transaction == again.transaction
                    assert first.transaction.entries[0].delta == 100
                    assert first.transaction.entries[0].wallet_version == 1

                    with pytest.raises(EconomyError) as caught:
                        await execute_operation(session, mint(wa.id, 101, command.idempotency_key))
                    assert caught.value.code == "idempotency_conflict"

                    move = transfer(wa.id, wb.id, 70)
                    receipt = await execute_operation(session, move)
                    assert receipt.replayed is False
                    assert sum(entry.delta for entry in receipt.transaction.entries) == 0
                    assert {e.wallet_id: e.balance_after for e in receipt.transaction.entries} == {
                        wa.id: 30, wb.id: 70,
                    }

                    debit = OperationCommand("debit", uuid4(), 20, source_wallet_id=wb.id)
                    await execute_operation(session, debit)

                    # The replay now returns the original receipt, not current balances.
                    replay = await execute_operation(session, move)
                    assert replay.replayed is True
                    assert replay.transaction == receipt.transaction

                    failed = transfer(wa.id, wb.id, 31)
                    with pytest.raises(EconomyError) as caught:
                        await execute_operation(session, failed)
                    assert caught.value.code == "insufficient_funds"

                    with pytest.raises(EconomyError) as caught:
                        await execute_operation(session, transfer(wa.id, wc.id, 1))
                    assert caught.value.code == "currency_mismatch"

                    assert (await get_wallet(session, wa.id)).balance == 30
                    assert (await get_wallet(session, wb.id)).balance == 50
                    assert (await get_wallet(session, wc.id)).balance == 0

                    failed_record = await session.scalar(
                        select(EconomyTransaction).where(
                            EconomyTransaction.idempotency_key == failed.idempotency_key
                        )
                    )
                    assert failed_record is None

                    history = await get_wallet_history(session, wb.id, 100, 0)
                    assert [(e.wallet_version, e.delta, e.balance_after) for e in history] == [
                        (2, -20, 50), (1, 70, 70),
                    ]
            finally:
                if outer.is_active:
                    await outer.rollback()
    finally:
        await engine.dispose()


@pytest.mark.integration
@pytest.mark.asyncio
async def test_concurrent_retries_and_competing_transfers():
    require_test_database()
    suffix = uuid4().hex[:12]
    code = f"r_{suffix}"
    usernames = [f"test_wallet_{label}_{suffix}" for label in ("a", "b", "c")]

    try:
        async with SessionLocal() as session:
            profiles = [await create_player(session, name) for name in usernames]
            currency = await create_currency(session, CurrencyCreate(code=code, name="Race gold"))
            wallets = [
                await create_wallet(session, WalletCreate(player_id=p.id, currency_code=currency.code))
                for p in profiles
            ]
        a, b, c = wallets

        async def run(command):
            async with SessionLocal() as session:
                try:
                    return await execute_operation(session, command)
                except EconomyError as error:
                    return error.code

        grant = mint(a.id, 100)
        grants = await asyncio.gather(run(grant), run(grant))
        assert all(not isinstance(result, str) for result in grants)
        assert sorted(result.replayed for result in grants) == [False, True]
        assert grants[0].transaction == grants[1].transaction

        results = await asyncio.gather(
            run(transfer(a.id, b.id, 70)),
            run(transfer(a.id, c.id, 70)),
        )
        assert sum(not isinstance(result, str) for result in results) == 1
        assert [result for result in results if isinstance(result, str)] == ["insufficient_funds"]

        async with SessionLocal() as session:
            current = [await get_wallet(session, wallet.id) for wallet in wallets]
            assert current[0].balance == 30
            assert current[0].version == 2
            assert current[1].balance + current[2].balance == 70
            assert sum(wallet.balance for wallet in current) == 100
            history = await get_wallet_history(session, a.id, 100, 0)
            assert [(entry.wallet_version, entry.delta) for entry in history] == [(2, -70), (1, 100)]

    finally:
        try:
            # Only synthetic data of this test in the dedicated test database.
            async with SessionLocal.begin() as session:
                await session.execute(delete(LedgerEntry).where(LedgerEntry.currency_code == code))
                await session.execute(delete(EconomyTransaction).where(EconomyTransaction.currency_code == code))
                await session.execute(delete(Wallet).where(Wallet.currency_code == code))
                players = select(Player.id).where(Player.username.in_(usernames))
                for event_player_id in (await session.scalars(players)).all():
                    await session.execute(delete(OutboxEvent).where(OutboxEvent.player_ids.contains([str(event_player_id)])))
                await session.execute(delete(Inventory).where(Inventory.player_id.in_(players)))
                await session.execute(delete(Player).where(Player.username.in_(usernames)))
                await session.execute(delete(Currency).where(Currency.code == code))
        finally:
            await engine.dispose()
