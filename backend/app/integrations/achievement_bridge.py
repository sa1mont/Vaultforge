"""Optional live adapter. Run on the host, not automatically in the backend."""
import argparse
import asyncio
import json
import os
from uuid import UUID

import httpx
from pydantic import ValidationError
from websockets.asyncio.client import connect
from websockets.exceptions import WebSocketException

from app.modules.events.domain import EventEnvelope, RecentEventIds
from app.integrations.achievement_mapping import achievement_payload


async def run(vaultforge_url: str, achievement_url: str, api_key: str, player_id: UUID | None, vf_token: str):
    if player_id is not None:
        separator = "&" if "?" in vaultforge_url else "?"
        vaultforge_url += f"{separator}player_id={player_id}"
    recent = RecentEventIds(4096)
    delay = 2
    async with httpx.AsyncClient(timeout=5, follow_redirects=False) as client:
        while True:
            try:
                async with connect(vaultforge_url, open_timeout=5, max_size=262144, additional_headers={"Authorization": "Bearer " + vf_token}) as stream:
                    print("Connected to Vaultforge live stream", flush=True)
                    delay = 2
                    async for raw in stream:
                        try:
                            message = json.loads(raw)
                            if not isinstance(message, dict) or message.get("type") != "event":
                                continue
                            event = EventEnvelope.model_validate(message["event"])
                        except (ValueError, KeyError, ValidationError):
                            continue
                        body = achievement_payload(event, player_id)
                        if body is None or not recent.remember(event.id):
                            continue
                        try:
                            response = await client.post(
                                achievement_url, json=body, headers={"X-API-Key": api_key},
                            )
                            response.raise_for_status()
                            print(f"Alert accepted: {event.event_type} {event.id}", flush=True)
                        except (httpx.HTTPError, OSError):
                            # Achievement Alert 1.0 has no idempotency contract;
                            # never retry an ambiguous HTTP POST automatically.
                            print(f"Alert delivery failed: {event.id} (not retried)", flush=True)
            except (OSError, WebSocketException, TimeoutError):
                print(f"Live stream unavailable, reconnecting in {delay}s", flush=True)
            await asyncio.sleep(delay)
            delay = min(30, delay * 2)


def main():
    parser = argparse.ArgumentParser(description="Optional Vaultforge -> Achievement Alert live bridge")
    parser.add_argument("--vaultforge-url", default="ws://127.0.0.1:8001/api/v1/events/ws")
    parser.add_argument("--achievement-url", default="http://127.0.0.1:8000/api/achievements/unlock")
    parser.add_argument("--player-id", type=UUID)
    args = parser.parse_args()
    key = os.environ.get("ACHIEVEMENT_API_KEY")
    if not key:
        parser.error("Set ACHIEVEMENT_API_KEY in the environment (same key as Achievement Alert)")
    vf_token = os.environ.get("VAULTFORGE_ACCESS_TOKEN")
    if not vf_token:
        parser.error("Set VAULTFORGE_ACCESS_TOKEN to a token from /api/v1/auth/token")
    try:
        asyncio.run(run(args.vaultforge_url, args.achievement_url, key, args.player_id, vf_token))
    except KeyboardInterrupt:
        print("Bridge stopped")


if __name__ == "__main__":
    main()
