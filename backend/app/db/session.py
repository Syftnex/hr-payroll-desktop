"""SQLAlchemy engine/session for the local SQLite database."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import ConnectionPoolEntry

from app.core.config import get_settings
from app.core.fsperms import restrict_file


def restrict_database_files(database_url: str) -> None:
    """0600 (or user-only ACL) on the DB file and its WAL/SHM sidecars."""
    if not database_url.startswith("sqlite:///"):
        return
    db_file = Path(database_url.removeprefix("sqlite:///"))
    if str(db_file) == ":memory:":
        return
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_file) + suffix)
        if candidate.exists():
            restrict_file(candidate)


class Base(DeclarativeBase):
    """Declarative base; feature models register here when they are built."""


def _make_engine(database_url: str) -> Engine:
    connect_args = (
        {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    )
    engine = create_engine(database_url, connect_args=connect_args, future=True)
    if database_url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _enable_foreign_keys(
            dbapi_connection: sqlite3.Connection, _record: ConnectionPoolEntry
        ) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            # Concurrent writers (e.g. two finalize requests) wait
            # for the write lock instead of failing immediately, so
            # conditional-UPDATE claims serialize cleanly.
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.close()
            restrict_database_files(database_url)

    return engine


settings = get_settings()
engine = _make_engine(settings.database_url)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_session() -> Iterator[Session]:
    """FastAPI dependency yielding a scoped session (standards: python)."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
