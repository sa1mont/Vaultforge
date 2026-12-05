import unittest
from uuid import UUID

from app.modules.economy.domain import (
    MAX_BALANCE, BalancePlan, EconomyError, OperationCommand,
    matches_operation, plan_balances, validate_command,
)


A = UUID(int=1)
B = UUID(int=2)
KEY = UUID(int=3)


class EconomyDomainTests(unittest.TestCase):
    def credit(self, amount):
        return OperationCommand("credit", KEY, amount, target_wallet_id=B)

    def debit(self, amount):
        return OperationCommand("debit", KEY, amount, source_wallet_id=A)

    def transfer(self, amount):
        return OperationCommand("transfer", KEY, amount, source_wallet_id=A, target_wallet_id=B)

    def assert_error(self, code, function, *args):
        with self.assertRaises(EconomyError) as caught:
            function(*args)
        self.assertEqual(caught.exception.code, code)

    def test_credit(self):
        self.assertEqual(plan_balances(self.credit(500), None, 100), BalancePlan(None, 600))

    def test_debit(self):
        self.assertEqual(plan_balances(self.debit(50), 100, None), BalancePlan(50, None))

    def test_debit_to_zero(self):
        self.assertEqual(plan_balances(self.debit(50), 50, None), BalancePlan(0, None))

    def test_transfer(self):
        self.assertEqual(plan_balances(self.transfer(70), 100, 10), BalancePlan(30, 80))

    def test_transfer_conserves_currency(self):
        result = plan_balances(self.transfer(10), 100, 90)
        self.assertEqual(result.source_after + result.target_after, 190)

    def test_insufficient_funds(self):
        self.assert_error("insufficient_funds", plan_balances, self.debit(101), 100, None)

    def test_transfer_insufficient_funds(self):
        self.assert_error("insufficient_funds", plan_balances, self.transfer(101), 100, 0)

    def test_credit_overflow(self):
        self.assert_error("balance_limit", plan_balances, self.credit(2), None, MAX_BALANCE - 1)

    def test_transfer_overflow(self):
        self.assert_error("balance_limit", plan_balances, self.transfer(2), 100, MAX_BALANCE - 1)

    def test_exact_balance_limit(self):
        self.assertEqual(plan_balances(self.credit(1), None, MAX_BALANCE - 1), BalancePlan(None, MAX_BALANCE))

    def test_zero_and_negative_amounts(self):
        for amount in (0, -1, MAX_BALANCE + 1, True, 1.5):
            with self.subTest(amount=amount):
                self.assert_error("invalid_amount", validate_command, self.credit(amount))

    def test_transfer_same_wallet(self):
        self.assert_error(
            "invalid_operation", validate_command,
            OperationCommand("transfer", KEY, 1, source_wallet_id=A, target_wallet_id=A),
        )

    def test_invalid_wallet_state(self):
        self.assert_error("invalid_wallet_state", plan_balances, self.transfer(1), -1, 5)

    def test_missing_destination_balance(self):
        self.assert_error("invalid_wallet_state", plan_balances, self.transfer(1), 100, None)

    def test_exact_operation_replay(self):
        self.assertTrue(matches_operation(
            self.transfer(10), kind="transfer", amount=10,
            source_wallet_id=A, target_wallet_id=B,
        ))

    def test_different_amount_is_not_replay(self):
        self.assertFalse(matches_operation(
            self.transfer(10), kind="transfer", amount=11,
            source_wallet_id=A, target_wallet_id=B,
        ))

    def test_different_recipient_is_not_replay(self):
        self.assertFalse(matches_operation(
            self.transfer(10), kind="transfer", amount=10,
            source_wallet_id=A, target_wallet_id=UUID(int=4),
        ))


if __name__ == "__main__":
    unittest.main()
