"""Pure translation from Vaultforge events to Achievement Alert REST payloads."""
from uuid import UUID

from app.modules.events.domain import EventEnvelope


def achievement_payload(event: EventEnvelope, player_id: UUID | None = None) -> dict | None:
    # Global market updates may be sent to non-participating filtered clients.
    if player_id is not None and player_id not in event.player_ids:
        return None
    if event.event_type == "crafting.completed":
        data = {
            "title": "Мастерская Vaultforge",
            "description": "Изготовление предметов завершено",
            "icon": "⚒️", "rarity": "rare", "reward": 100,
        }
    elif event.event_type == "marketplace.purchased":
        data = {
            "title": "Успешная сделка",
            "description": "Покупка на рынке Vaultforge завершена",
            "icon": "💰", "rarity": "epic", "reward": 200,
        }
    else:
        return None
    return {"id": f"vaultforge_{event.id}", "achievement": data}

