from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.health import router as health_router
from app.db.session import engine
from app.db import models  # noqa: F401 — register ORM models
from app.modules.players.router import router as players_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        yield
    finally:
        await engine.dispose()


app = FastAPI(
    title="Vaultforge",
    version="0.1.0",
    description="Virtual inventory and economy engine.",
    lifespan=lifespan,
)

app.include_router(health_router)
app.include_router(players_router, prefix="/api/v1")
