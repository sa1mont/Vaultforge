"""Pure rules for bounded integer balances and operation replay."""

from dataclasses import dataclass
from typing import Literal
from uuid import UUID


MAX_BALANCE = 1_000_000_000_000
OperationKind = Literal["credit", "debit", "transfer"]


class EconomyError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class OperationCommand:
    kind: OperationKind
    idempotency_key: UUID
    amount: int
    source_wallet_id: UUID | None = None
    target_wallet_id: UUID | None = None


@dataclass(frozen=True)
class BalancePlan:
    source_after: int | None
    target_after: int | None


def validate_command(command: OperationCommand) -> None:
    if type(command.amount) is not int or not 1 <= command.amount <= MAX_BALANCE:
        raise EconomyError("invalid_amount", "Amount must be a positive bounded integer")

    source, target = command.source_wallet_id, command.target_wallet_id
    if command.kind == "credit":
        valid = source is None and target is not None
    elif command.kind == "debit":
        valid = source is not None and target is None
    elif command.kind == "transfer":
        valid = source is not None and target is not None and source != target
    else:
        valid = False
    if not valid:
        raise EconomyError("invalid_operation", "Invalid source or destination for this operation")


def matches_operation(
    command: OperationCommand,
    *,
    kind: str,
    amount: int,
    source_wallet_id: UUID | None,
    target_wallet_id: UUID | None,
) -> bool:
    return (
        command.kind == kind
        and command.amount == amount
        and command.source_wallet_id == source_wallet_id
        and command.target_wallet_id == target_wallet_id
    )


def plan_balances(
    command: OperationCommand,
    source_balance: int | None,
    target_balance: int | None,
) -> BalancePlan:
    validate_command(command)

    for wallet_id, balance in (
        (command.source_wallet_id, source_balance),
        (command.target_wallet_id, target_balance),
    ):
        if wallet_id is None:
            if balance is not None:
                raise EconomyError("invalid_wallet_state", "Unexpected wallet balance")
        elif type(balance) is not int or not 0 <= balance <= MAX_BALANCE:
            raise EconomyError("invalid_wallet_state", "Wallet balance is invalid")

    source_after = None
    target_after = None

    if source_balance is not None:
        if source_balance < command.amount:
            raise EconomyError("insufficient_funds", "Source wallet has insufficient funds")
        source_after = source_balance - command.amount

    if target_balance is not None:
        if target_balance + command.amount > MAX_BALANCE:
            raise EconomyError("balance_limit", "Destination balance would exceed the limit")
        target_after = target_balance + command.amount

    return BalancePlan(source_after, target_after)
