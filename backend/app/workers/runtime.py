"""Celery uses prefork children and asyncio.run. Never reuse the API's pool."""
from contextlib import asynccontextmanager

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import get_settings


@asynccontextmanager
async def worker_sessions():
    engine = create_async_engine(
        get_settings().database_url,
        poolclass=NullPool,
        connect_args={
            "timeout": 10,
            "server_settings": {
                "statement_timeout": "30000",
                "lock_timeout": "15000",
            },
        },
    )
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()
