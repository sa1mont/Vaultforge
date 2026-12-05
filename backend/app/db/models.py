"""Import every ORM model here so Alembic sees one complete metadata registry."""

from app.modules.players.models import Player
from app.modules.catalog.models import ItemTemplate
from app.modules.inventory.models import Inventory, InventoryStack

__all__ = ["Player", "ItemTemplate", "Inventory", "InventoryStack"]
