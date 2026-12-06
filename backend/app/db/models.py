"""Import every ORM model here so Alembic sees one complete metadata registry."""

from app.modules.players.models import Player
from app.modules.catalog.models import ItemTemplate
from app.modules.inventory.models import Inventory, InventoryStack

from app.modules.economy.models import Currency, Wallet, EconomyTransaction, LedgerEntry

from app.modules.marketplace.models import MarketListing, MarketPurchase, MarketCommand

from app.modules.crafting.models import Recipe, RecipeInput, RecipeOutput, CraftingJob, CraftingCommand

from app.modules.events.models import OutboxEvent

from app.modules.auth.models import Account, AuthSession

__all__ = ["Player", "ItemTemplate", "Inventory", "InventoryStack", "Currency", "Wallet", "EconomyTransaction", "LedgerEntry", "MarketListing", "MarketPurchase", "MarketCommand", "Recipe", "RecipeInput", "RecipeOutput", "CraftingJob", "CraftingCommand", "OutboxEvent", "Account", "AuthSession"]
