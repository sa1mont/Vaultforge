from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.health import router as health_router
from app.db.session import engine
from app.db import models  # noqa: F401 — register ORM models
from app.modules.players.router import router as players_router
from app.modules.catalog.router import router as catalog_router
from app.modules.inventory.router import router as inventory_router
from app.modules.economy.router import router as economy_router
from app.modules.marketplace.router import router as marketplace_router
from app.modules.crafting.router import router as crafting_router
from app.modules.events.router import router as events_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        await engine.dispose()


app = FastAPI(
    title="Vaultforge",
    version="0.7.0",
    description="Virtual inventory and economy engine.",
    lifespan=lifespan,
)

app.include_router(health_router)
app.include_router(players_router, prefix="/api/v1")

app.include_router(catalog_router, prefix="/api/v1")
app.include_router(inventory_router, prefix="/api/v1")

app.include_router(economy_router, prefix="/api/v1")

app.include_router(marketplace_router, prefix="/api/v1")

app.include_router(crafting_router, prefix="/api/v1")

app.include_router(events_router, prefix="/api/v1")
