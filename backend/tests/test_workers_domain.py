import unittest
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from app.modules.crafting.schemas import JobResult
from app.workers.domain import completion_key, is_due, next_retry_at, retry_delay


class SchedulingTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 6, tzinfo=timezone.utc)

    def test_completion_key_stable_per_job(self):
        job = uuid4()
        self.assertEqual(completion_key(job), completion_key(job))
        self.assertNotEqual(completion_key(job), completion_key(uuid4()))
        self.assertEqual(completion_key(job).version, 5)

    def test_backoff(self):
        self.assertEqual([retry_delay(n) for n in range(1, 9)], [10, 20, 40, 80, 160, 300, 300, 300])
        self.assertEqual(retry_delay(10**8), 300)

    def test_invalid_attempt(self):
        for invalid in (0, -1, True, 1.5):
            with self.assertRaises(ValueError):
                retry_delay(invalid)

    def test_retry_never_before_ready_time(self):
        ready = self.now + timedelta(seconds=100)
        self.assertEqual(next_retry_at(self.now, ready, 1), ready)
        self.assertEqual(next_retry_at(self.now, self.now, 3), self.now + timedelta(seconds=40))

    def test_aware_time_required(self):
        with self.assertRaises(ValueError):
            next_retry_at(self.now.replace(tzinfo=None), self.now, 1)

    def test_due_at_exact_boundary(self):
        self.assertTrue(is_due("pending", self.now, self.now, self.now))

    def test_not_due_until_lease_or_retry_expires(self):
        later = self.now + timedelta(seconds=1)
        self.assertFalse(is_due("pending", self.now, later, self.now))
        self.assertTrue(is_due("pending", self.now, later, later))
        self.assertFalse(is_due("pending", later, later, self.now))

    def test_terminal_jobs_never_dispatched(self):
        for status in ("completed", "cancelled"):
            self.assertFalse(is_due(status, self.now, None, self.now))
            self.assertFalse(is_due(status, self.now, self.now, self.now))


    def test_old_crafting_receipt_remains_readable(self):
        # No scheduling metadata in a v0.5 JSONB receipt.
        job_id, player, recipe, bag = [uuid4() for _ in range(4)]
        timestamp = self.now.isoformat()
        result = JobResult.model_validate({
            "replayed": True,
            "job": {
                "id": str(job_id), "player_id": str(player), "recipe_id": str(recipe),
                "source_inventory_id": str(bag), "output_inventory_id": str(bag),
                "settled_inventory_id": None, "batch_size": 1, "duration_seconds": 5,
                "status": "pending", "started_at": timestamp,
                "ready_at": (self.now + timedelta(seconds=5)).isoformat(),
                "finished_at": None, "inputs": [], "outputs": [],
            },
        })
        assert result.replayed
        assert result.job.auto_attempts == 0
        assert result.job.next_attempt_at is None
        assert result.job.last_auto_error is None
