from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.events.service import emit_event

from app.modules.economy.domain import (
    EconomyError, OperationCommand, matches_operation, plan_balances, validate_command,
)
from app.modules.economy.models import Currency, EconomyTransaction, LedgerEntry, Wallet
from app.modules.economy.schemas import (
    CurrencyCreate, CurrencyRead, LedgerEntryRead, OperationResult,
    TransactionRead, WalletCreate, WalletHistoryEntry, WalletRead,
)
from app.modules.players.models import Player


async def create_currency(session: AsyncSession, body: CurrencyCreate) -> CurrencyRead:
    async with session.begin():
        statement = (
            insert(Currency)
            .values(code=body.code, name=body.name)
            .on_conflict_do_nothing(index_elements=[Currency.code])
            .returning(Currency)
        )
        item = (await session.execute(statement)).scalar_one_or_none()
        if item is None:
            raise EconomyError("currency_exists", "Currency code already exists")
        result = CurrencyRead.model_validate(item)
    return result


async def list_currencies(
    session: AsyncSession, limit: int, offset: int,
) -> list[CurrencyRead]:
    rows = (await session.scalars(
        select(Currency).order_by(Currency.code).offset(offset).limit(limit)
    )).all()
    return [CurrencyRead.model_validate(row) for row in rows]


async def create_wallet(session: AsyncSession, body: WalletCreate) -> WalletRead:
    async with session.begin():
        if await session.get(Player, body.player_id) is None:
            raise EconomyError("player_not_found", "Player not found")
        if await session.get(Currency, body.currency_code) is None:
            raise EconomyError("currency_not_found", "Currency not found")

        statement = (
            insert(Wallet)
            .values(
                id=uuid4(), player_id=body.player_id,
                currency_code=body.currency_code, balance=0, version=0,
            )
            .on_conflict_do_nothing(
                index_elements=[Wallet.player_id, Wallet.currency_code]
            )
            .returning(Wallet)
        )
        wallet = (await session.execute(statement)).scalar_one_or_none()
        if wallet is None:
            raise EconomyError("wallet_exists", "Wallet for this currency already exists")
        emit_event(session, "economy.wallet_created", "wallet", wallet.id, [wallet.player_id], {
            "wallet_ids": [str(wallet.id)], "currency_code": wallet.currency_code,
        })
        result = WalletRead.model_validate(wallet)
    return result


async def get_wallet(session: AsyncSession, wallet_id: UUID) -> WalletRead:
    wallet = await session.get(Wallet, wallet_id, populate_existing=True)
    if wallet is None:
        raise EconomyError("wallet_not_found", "Wallet not found")
    return WalletRead.model_validate(wallet)


async def list_wallets(session: AsyncSession, player_id: UUID) -> list[WalletRead]:
    if await session.get(Player, player_id) is None:
        raise EconomyError("player_not_found", "Player not found")
    rows = (await session.scalars(
        select(Wallet)
        .where(Wallet.player_id == player_id)
        .order_by(Wallet.currency_code)
        .execution_options(populate_existing=True)
    )).all()
    return [WalletRead.model_validate(row) for row in rows]


async def lock_wallets(
    session: AsyncSession, *wallet_ids: UUID | None,
) -> dict[UUID, Wallet]:
    """Lock all affected wallets in the same order for every operation."""
    result = {}
    for wallet_id in sorted({value for value in wallet_ids if value is not None}, key=lambda value: value.int):
        statement = (
            select(Wallet)
            .where(Wallet.id == wallet_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        wallet = (await session.scalars(statement)).one_or_none()
        if wallet is None:
            raise EconomyError("wallet_not_found", "Wallet not found")
        result[wallet_id] = wallet
    return result


async def _find_by_key(
    session: AsyncSession, idempotency_key: UUID,
) -> EconomyTransaction | None:
    statement = select(EconomyTransaction).where(
        EconomyTransaction.idempotency_key == idempotency_key
    )
    return (await session.scalars(statement)).one_or_none()


async def _receipt(
    session: AsyncSession, transaction: EconomyTransaction,
) -> TransactionRead:
    entries = (await session.scalars(
        select(LedgerEntry)
        .where(LedgerEntry.transaction_id == transaction.id)
        .order_by(LedgerEntry.delta, LedgerEntry.wallet_id)
    )).all()

    return TransactionRead(
        id=transaction.id,
        idempotency_key=transaction.idempotency_key,
        kind=transaction.kind,
        currency_code=transaction.currency_code,
        amount=transaction.amount,
        source_wallet_id=transaction.source_wallet_id,
        target_wallet_id=transaction.target_wallet_id,
        created_at=transaction.created_at,
        entries=[LedgerEntryRead.model_validate(entry) for entry in entries],
    )


async def _replay(
    session: AsyncSession, command: OperationCommand,
    existing: EconomyTransaction,
) -> OperationResult:
    if not matches_operation(
        command,
        kind=existing.kind,
        amount=existing.amount,
        source_wallet_id=existing.source_wallet_id,
        target_wallet_id=existing.target_wallet_id,
    ):
        raise EconomyError(
            "idempotency_conflict", "Idempotency key already belongs to another operation"
        )
    return OperationResult(
        replayed=True, transaction=await _receipt(session, existing),
    )


async def execute_operation(
    session: AsyncSession, command: OperationCommand,
) -> OperationResult:
    async with session.begin():
        return await execute_operation_in_transaction(session, command)


async def execute_operation_in_transaction(
    session: AsyncSession, command: OperationCommand,
    locked_wallets: dict[UUID, Wallet] | None = None,
) -> OperationResult:
    """Do not commit; outer use case owns the unit of work."""
    if not session.in_transaction():
        raise RuntimeError("Economy operation requires an active transaction")
    validate_command(command)

    existing = await _find_by_key(session, command.idempotency_key)
    if existing is not None:
        return await _replay(session, command, existing)

    wallets = locked_wallets
    if wallets is None:
        wallets = await lock_wallets(
            session, command.source_wallet_id, command.target_wallet_id,
        )
    else:
        required = {wallet_id for wallet_id in (
            command.source_wallet_id, command.target_wallet_id,
        ) if wallet_id is not None}
        if not required.issubset(wallets):
            raise RuntimeError("Missing prelocked wallets")
    source = wallets.get(command.source_wallet_id)
    target = wallets.get(command.target_wallet_id)

    if source is not None and target is not None:
        if source.currency_code != target.currency_code:
            raise EconomyError("currency_mismatch", "Wallets use different currencies")

    currency = source.currency_code if source is not None else target.currency_code

    # Reserve the globally unique command key in the *same* transaction,
    # before changing either balance. ON CONFLICT resolves concurrent retries.
    statement = (
        insert(EconomyTransaction)
        .values(
            id=uuid4(),
            idempotency_key=command.idempotency_key,
            kind=command.kind,
            currency_code=currency,
            amount=command.amount,
            source_wallet_id=command.source_wallet_id,
            target_wallet_id=command.target_wallet_id,
        )
        .on_conflict_do_nothing(index_elements=[EconomyTransaction.idempotency_key])
        .returning(EconomyTransaction)
    )
    transaction = (await session.execute(statement)).scalar_one_or_none()

    if transaction is None:
        # Under PostgreSQL READ COMMITTED, this new statement can see the
        # transaction whose successful insert caused the conflict.
        existing = await _find_by_key(session, command.idempotency_key)
        if existing is None:
            raise EconomyError("retry_required", "Retry the operation with the same key")
        return await _replay(session, command, existing)

    plan = plan_balances(
        command,
        source.balance if source is not None else None,
        target.balance if target is not None else None,
    )

    if source is not None:
        assert plan.source_after is not None
        source.balance = plan.source_after
        source.version += 1
        session.add(LedgerEntry(
            transaction_id=transaction.id, wallet_id=source.id,
            wallet_version=source.version,
            currency_code=currency, delta=-command.amount,
            balance_after=plan.source_after,
        ))

    if target is not None:
        assert plan.target_after is not None
        target.balance = plan.target_after
        target.version += 1
        session.add(LedgerEntry(
            transaction_id=transaction.id, wallet_id=target.id,
            wallet_version=target.version,
            currency_code=currency, delta=command.amount,
            balance_after=plan.target_after,
        ))

    await session.flush()

    result = OperationResult(
        replayed=False, transaction=await _receipt(session, transaction),
    )

    emit_event(session, "economy.transaction", "transaction", result.transaction.id,
               [wallet.player_id for wallet in wallets.values()], {
                   "wallet_ids": [str(entry.wallet_id) for entry in result.transaction.entries],
                   "kind": result.transaction.kind, "currency_code": result.transaction.currency_code,
                   "amount": result.transaction.amount,
               })
    return result


async def get_transaction(session: AsyncSession, transaction_id: UUID) -> TransactionRead:
    transaction = await session.get(EconomyTransaction, transaction_id)
    if transaction is None:
        raise EconomyError("transaction_not_found", "Transaction not found")
    return await _receipt(session, transaction)


async def get_wallet_history(
    session: AsyncSession, wallet_id: UUID, limit: int, offset: int,
) -> list[WalletHistoryEntry]:
    await get_wallet(session, wallet_id)

    statement = (
        select(LedgerEntry, EconomyTransaction)
        .select_from(LedgerEntry)
        .join(EconomyTransaction, EconomyTransaction.id == LedgerEntry.transaction_id)
        .where(LedgerEntry.wallet_id == wallet_id)
        .order_by(LedgerEntry.wallet_version.desc())
        .offset(offset)
        .limit(limit)
    )
    rows = (await session.execute(statement)).all()

    return [
        WalletHistoryEntry(
            **LedgerEntryRead.model_validate(entry).model_dump(),
            kind=transaction.kind,
            created_at=transaction.created_at,
        )
        for entry, transaction in rows
    ]
