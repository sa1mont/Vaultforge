import random
import unittest

from app.modules.economy.domain import MAX_BALANCE
from app.modules.marketplace.domain import MarketError, listing_total, plan_cancel, plan_purchase


class MarketplaceDomainTests(unittest.TestCase):
    def assert_error(self, code, fn, *args):
        with self.assertRaises(MarketError) as caught:
            fn(*args)
        self.assertEqual(caught.exception.code, code)

    def test_total(self):
        self.assertEqual(listing_total(8, 10), 80)
        self.assertEqual(listing_total(1, MAX_BALANCE), MAX_BALANCE)

    def test_invalid_listing(self):
        for quantity, price in [(0, 1), (100001, 1), (1, 0), (1, True), (False, 2), (1, 1.5)]:
            with self.subTest(quantity=quantity, price=price):
                self.assert_error("invalid_listing", listing_total, quantity, price)

    def test_total_limit(self):
        self.assert_error("price_limit", listing_total, 2, MAX_BALANCE)

    def test_partial_purchase(self):
        plan = plan_purchase("active", 8, 3, 10)
        self.assertEqual((plan.total_price, plan.remaining_quantity, plan.status), (30, 5, "active"))

    def test_final_purchase(self):
        plan = plan_purchase("active", 5, 5, 10)
        self.assertEqual((plan.total_price, plan.remaining_quantity, plan.status), (50, 0, "sold"))

    def test_oversell(self):
        self.assert_error("insufficient_stock", plan_purchase, "active", 5, 6, 10)

    def test_zero_quantity(self):
        self.assert_error("invalid_listing", plan_purchase, "active", 5, 0, 10)

    def test_inactive_listing(self):
        for status in ("sold", "cancelled"):
            self.assert_error("listing_inactive", plan_purchase, status, 0, 1, 10)
            self.assert_error("listing_inactive", plan_cancel, status, 0)

    def test_cancel_remaining(self):
        self.assertEqual(plan_cancel("active", 5), 5)

    def test_randomized_conservation(self):
        rng = random.Random(42)
        for _ in range(1000):
            initial = remaining = rng.randint(1, 100000)
            price = rng.randint(1, MAX_BALANCE // initial)
            sold = revenue = 0
            for _ in range(rng.randint(1, 10)):
                if not remaining:
                    break
                quantity = rng.randint(1, remaining)
                plan = plan_purchase("active", remaining, quantity, price)
                remaining = plan.remaining_quantity
                sold += quantity
                revenue += plan.total_price
                self.assertEqual(sold + remaining, initial)
                self.assertEqual(revenue, sold * price)
                self.assertEqual(plan.status, "active" if remaining else "sold")
            if remaining:
                self.assertEqual(plan_cancel("active", remaining) + sold, initial)
