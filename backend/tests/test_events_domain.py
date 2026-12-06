import unittest
from datetime import datetime, timezone
from uuid import uuid4

from pydantic import ValidationError

from app.integrations.achievement_mapping import achievement_payload
from app.modules.events.domain import EventEnvelope, RecentEventIds, retry_delay, visible_to


def sample(kind, players):
    return EventEnvelope(
        id=uuid4(), event_type=kind, aggregate_type="example",
        aggregate_id=uuid4(), player_ids=players, payload={"quantity": 3},
        occurred_at=datetime.now(timezone.utc),
    )


class EventsTests(unittest.TestCase):
    def test_serialization_roundtrip(self):
        event = sample("crafting.completed", [uuid4()])
        self.assertEqual(EventEnvelope.model_validate_json(event.model_dump_json()), event)

    def test_unknown_contract_rejected(self):
        event = sample("crafting.completed", [uuid4()])
        for update in ({"schema_version": 2}, {"event_type": "unknown"}, {"payload": 12}):
            with self.assertRaises(ValidationError):
                EventEnvelope.model_validate({**event.model_dump(), **update})

    def test_player_filter(self):
        player = uuid4()
        event = sample("inventory.changed", [player])
        self.assertTrue(visible_to(event, player))
        self.assertTrue(visible_to(event, None))
        self.assertFalse(visible_to(event, uuid4()))

    def test_global_market_invalidation(self):
        self.assertTrue(visible_to(sample("marketplace.purchased", [uuid4()]), uuid4()))

    def test_bounded_deduplication(self):
        cache = RecentEventIds(2)
        a, b, c = uuid4(), uuid4(), uuid4()
        self.assertTrue(cache.remember(a))
        self.assertTrue(cache.remember(b))
        self.assertFalse(cache.remember(a))
        self.assertTrue(cache.remember(c))  # b was least recent
        self.assertTrue(cache.remember(b))

    def test_retry_limit(self):
        self.assertEqual([retry_delay(n) for n in range(1, 9)], [5, 10, 20, 40, 80, 160, 300, 300])
        self.assertEqual(retry_delay(10**9), 300)
        with self.assertRaises(ValueError):
            retry_delay(0)

    def test_bridge_craft(self):
        event = sample("crafting.completed", [uuid4()])
        body = achievement_payload(event)
        self.assertEqual(body["id"], f"vaultforge_{event.id}")
        self.assertEqual(set(body["achievement"]), {"title", "description", "icon", "rarity", "reward"})
        self.assertIsNone(achievement_payload(sample("crafting.started", [uuid4()])))

    def test_bridge_does_not_alert_bystander(self):
        player = uuid4()
        trade = sample("marketplace.purchased", [player])
        self.assertIsNotNone(achievement_payload(trade, player))
        self.assertIsNone(achievement_payload(trade, uuid4()))
