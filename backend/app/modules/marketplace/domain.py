from dataclasses import dataclass

from app.modules.economy.domain import MAX_BALANCE


MAX_LISTING_QUANTITY = 100000


class MarketError(Exception):
    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(message)


@dataclass(frozen=True)
class PurchasePlan:
    total_price: int
    remaining_quantity: int
    status: str


def listing_total(quantity: int, price_per_unit: int) -> int:
    if (
        type(quantity) is not int
        or not 1 <= quantity <= MAX_LISTING_QUANTITY
        or type(price_per_unit) is not int
        or not 1 <= price_per_unit <= MAX_BALANCE
    ):
        raise MarketError("invalid_listing", "Invalid quantity or unit price")

    total = quantity * price_per_unit
    if total > MAX_BALANCE:
        raise MarketError("price_limit", "Total price exceeds economy amount limit")
    return total


def plan_purchase(
    status: str, remaining_quantity: int, quantity: int, price_per_unit: int,
) -> PurchasePlan:
    if status != "active" or remaining_quantity <= 0:
        raise MarketError("listing_inactive", "Listing is not active")
    if type(quantity) is not int or quantity < 1:
        raise MarketError("invalid_listing", "Purchase quantity must be positive")
    if quantity > remaining_quantity:
        raise MarketError("insufficient_stock", "Not enough reserved items")
    total = listing_total(quantity, price_per_unit)
    remaining = remaining_quantity - quantity
    return PurchasePlan(total, remaining, "active" if remaining else "sold")


def plan_cancel(status: str, remaining_quantity: int) -> int:
    if status != "active" or remaining_quantity <= 0:
        raise MarketError("listing_inactive", "Listing is not active")
    return remaining_quantity
