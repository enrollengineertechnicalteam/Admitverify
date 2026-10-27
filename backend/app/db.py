from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from .config import get_settings


class Base(DeclarativeBase):
    pass


def engine_kwargs(url: str) -> dict:
    if url.startswith("sqlite"):
        from sqlalchemy.pool import StaticPool

        return {"connect_args": {"check_same_thread": False}, "poolclass": StaticPool}
    kwargs: dict = {"pool_pre_ping": True, "pool_recycle": 1800}  # cloud hosts drop idle connections
    if "pooler.supabase.com" in url or ":6543" in url:
        kwargs["connect_args"] = {"prepare_threshold": None}  # PgBouncer in transaction mode cannot keep prepared statements
    return kwargs


def make_engine(url: str | None = None):
    url = url or get_settings().database_url
    return create_engine(url, **engine_kwargs(url))


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
