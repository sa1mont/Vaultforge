from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from app.modules.auth.router import router as auth_router
from app.modules.auth.service import signing_secret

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
    signing_secret()
    try:
        yield
    finally:
        await engine.dispose()


app = FastAPI(
    title="Vaultforge",
    version="1.0.0",
    description="Virtual inventory and economy engine.",
    lifespan=lifespan,
)

@app.exception_handler(RequestValidationError)
async def safe_validation_errors(request: Request, exc: RequestValidationError):
    # Pydantic validation input may contain credentials. Do not echo raw input.
    return JSONResponse(status_code=422, content={"detail": [
        {"loc": list(error["loc"]), "msg": error["msg"], "type": error["type"]}
        for error in exc.errors()
    ]})


@app.middleware("http")
async def private_response_headers(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
    return response


app.include_router(health_router)
app.include_router(auth_router, prefix="/api/v1")
app.include_router(players_router, prefix="/api/v1")

app.include_router(catalog_router, prefix="/api/v1")
app.include_router(inventory_router, prefix="/api/v1")

app.include_router(economy_router, prefix="/api/v1")

app.include_router(marketplace_router, prefix="/api/v1")

app.include_router(crafting_router, prefix="/api/v1")

app.include_router(events_router, prefix="/api/v1")
