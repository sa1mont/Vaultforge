"""Live envelope handling with in-memory pubsub/socket stand-ins."""
from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi import WebSocketDisconnect

from app.modules.events.domain import EventEnvelope
from app.modules.events.websocket import _forward


@pytest.mark.asyncio
async def test_websocket_filters_duplicates_and_signals_redis_resubscribe():
    player = uuid4()

    def event(kind, recipient):
        return EventEnvelope(
            id=uuid4(), event_type=kind, aggregate_type="test", aggregate_id=uuid4(),
            player_ids=[recipient], payload={}, occurred_at=datetime.now(timezone.utc),
        )

    own = event("inventory.changed", player)
    other = event("inventory.changed", uuid4())
    market = event("marketplace.listed", uuid4())
    messages = iter([
        {"type": "message", "data": own.model_dump_json()},
        {"type": "message", "data": own.model_dump_json()},
        {"type": "message", "data": other.model_dump_json()},
        {"type": "message", "data": market.model_dump_json()},
        {"type": "message", "data": "not-json"},
        {"type": "subscribe", "data": 1},
    ])
    sent = []

    class PubSub:
        async def get_message(self, **kwargs):
            try:
                return next(messages)
            except StopIteration:
                raise WebSocketDisconnect()

    class Socket:
        async def send_json(self, body):
            sent.append(body)

    with pytest.raises(WebSocketDisconnect):
        await _forward(Socket(), PubSub(), player)
    assert [message["type"] for message in sent] == ["event", "event", "resync_required"]
    assert sent[0]["event"]["id"] == str(own.id)
    assert sent[1]["event"]["id"] == str(market.id)
