"""Database session factories for async (FastAPI) and sync (Celery) contexts."""

from collections.abc import AsyncGenerator
from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings

settings = get_settings()

async_engine = create_async_engine(
    settings.database_url,
    pool_pre_ping=True,
    pool_size=10,
    max_overflow=20,
)

AsyncSessionLocal = async_sessionmaker(async_engine, class_=AsyncSession, expire_on_commit=False)


@lru_cache(maxsize=1)
def _get_sync_engine():
    """Lazy-init sync engine (psycopg2) — only needed for Celery workers."""
    return create_engine(
        settings.database_url_sync,
        pool_pre_ping=True,
        pool_size=5,
    )


@lru_cache(maxsize=1)
def _get_sync_session_factory():
    return sessionmaker(_get_sync_engine(), class_=Session, expire_on_commit=False)


async def get_async_session() -> AsyncGenerator[AsyncSession, None]:
    """Yield an async DB session for FastAPI dependency injection."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def get_sync_session() -> Session:
    """Return a sync DB session for Celery workers (use as context manager)."""
    return _get_sync_session_factory()()


class SyncSessionContext:
    """Context manager wrapper with auto-commit/rollback for Celery tasks."""

    def __enter__(self) -> Session:
        self.session = get_sync_session()
        return self.session

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if exc_type is not None:
            self.session.rollback()
        else:
            self.session.commit()
        self.session.close()