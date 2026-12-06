from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session
from app.modules.auth.dependencies import (Actor, Admin, player_scope, inventory_owner, wallet_owner, listing_owner, job_owner, transaction_owner, purchase_owner)
from app.modules.economy import service
from app.modules.auth.schemas import RecipientWallet
from app.modules.economy.models import Wallet
from sqlalchemy import select
from app.modules.economy.domain import EconomyError, OperationCommand
from app.modules.economy.schemas import (
    AdjustmentRequest, CurrencyCreate, CurrencyRead, OperationResult,
    TransactionRead, TransferRequest, WalletCreate, WalletHistoryEntry, WalletRead,
)


router = APIRouter(prefix="/economy", tags=["Economy"])
SessionDependency = Annotated[AsyncSession, Depends(get_session)]


def _http_error(error: EconomyError) -> HTTPException:
    if error.code in {"player_not_found", "currency_not_found", "wallet_not_found", "transaction_not_found"}:
        code = 404
    elif error.code in {"invalid_amount", "invalid_operation"}:
        code = 422
    else:
        code = 409
    return HTTPException(
        status_code=code,
        detail={"code": error.code, "message": error.message},
    )


@router.post("/currencies", response_model=CurrencyRead, status_code=status.HTTP_201_CREATED)
async def create_currency(body: CurrencyCreate, actor: Admin, session: SessionDependency):
    try:
        return await service.create_currency(session, body)
    except EconomyError as error:
        raise _http_error(error) from error


@router.get("/currencies", response_model=list[CurrencyRead])
async def list_currencies(
    actor: Actor, session: SessionDependency,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    return await service.list_currencies(session, limit, offset)


@router.post("/wallets", response_model=WalletRead, status_code=status.HTTP_201_CREATED)
async def create_wallet(body: WalletCreate, actor: Actor, session: SessionDependency):
    player_scope(actor, body.player_id)
    try:
        return await service.create_wallet(session, body)
    except EconomyError as error:
        raise _http_error(error) from error


@router.get("/wallets", response_model=list[WalletRead])
async def list_wallets(player_id: UUID, actor: Actor, session: SessionDependency):
    player_scope(actor, player_id)
    try:
        return await service.list_wallets(session, player_id)
    except EconomyError as error:
        raise _http_error(error) from error


@router.get("/recipients", response_model=list[RecipientWallet])
async def recipients(player_id: UUID, actor: Actor, session: SessionDependency):
    rows = (await session.execute(select(Wallet.id, Wallet.currency_code).where(Wallet.player_id == player_id))).all()
    return [RecipientWallet(id=row.id, currency_code=row.currency_code) for row in rows]


@router.get("/wallets/{wallet_id}", response_model=WalletRead)
async def get_wallet(wallet_id: UUID, actor: Actor, session: SessionDependency):
    await wallet_owner(actor, wallet_id)
    try:
        return await service.get_wallet(session, wallet_id)
    except EconomyError as error:
        raise _http_error(error) from error


@router.get("/wallets/{wallet_id}/ledger", response_model=list[WalletHistoryEntry])
async def get_wallet_history(
    wallet_id: UUID,
    actor: Actor, session: SessionDependency,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
):
    await wallet_owner(actor, wallet_id)
    try:
        return await service.get_wallet_history(session, wallet_id, limit, offset)
    except EconomyError as error:
        raise _http_error(error) from error


async def _execute(command: OperationCommand, session: AsyncSession, response: Response):
    try:
        result = await service.execute_operation(session, command)
    except EconomyError as error:
        raise _http_error(error) from error

    if result.replayed:
        response.status_code = status.HTTP_200_OK

    return result


@router.post(
    "/credit", response_model=OperationResult, status_code=status.HTTP_201_CREATED,
    responses={200: {"model": OperationResult, "description": "Idempotent replay"}},
)
async def credit(body: AdjustmentRequest, actor: Admin, session: SessionDependency, response: Response):
    return await _execute(
        OperationCommand(
            kind="credit", idempotency_key=body.idempotency_key,
            amount=body.amount, target_wallet_id=body.wallet_id,
        ),
        session, response,
    )


@router.post(
    "/debit", response_model=OperationResult, status_code=status.HTTP_201_CREATED,
    responses={200: {"model": OperationResult, "description": "Idempotent replay"}},
)
async def debit(body: AdjustmentRequest, actor: Admin, session: SessionDependency, response: Response):
    return await _execute(
        OperationCommand(
            kind="debit", idempotency_key=body.idempotency_key,
            amount=body.amount, source_wallet_id=body.wallet_id,
        ),
        session, response,
    )


@router.post(
    "/transfer", response_model=OperationResult, status_code=status.HTTP_201_CREATED,
    responses={200: {"model": OperationResult, "description": "Idempotent replay"}},
)
async def transfer(body: TransferRequest, actor: Actor, session: SessionDependency, response: Response):
    await wallet_owner(actor, body.source_wallet_id)
    return await _execute(
        OperationCommand(
            kind="transfer", idempotency_key=body.idempotency_key,
            amount=body.amount, source_wallet_id=body.source_wallet_id,
            target_wallet_id=body.target_wallet_id,
        ),
        session, response,
    )


@router.get("/transactions/{transaction_id}", response_model=TransactionRead)
async def get_transaction(transaction_id: UUID, actor: Actor, session: SessionDependency):
    await transaction_owner(actor, transaction_id)
    try:
        return await service.get_transaction(session, transaction_id)
    except EconomyError as error:
        raise _http_error(error) from error
