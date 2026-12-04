# -*- coding: utf-8 -*-
"""
src/platform/db.py: database engine factory.

Analytics runs on SQLite only. ``DATABASE_URL`` may point at another SQLite
file (tests, dev tooling); any other backend is rejected (#682).

No UI framework dependencies: importable from the CLI, desktop bridge and API.
"""
from __future__ import annotations

from functools import lru_cache

from sqlalchemy import create_engine, event, Engine

from src.platform.settings import AppSettings, get_settings


def build_engine(settings: AppSettings | None = None) -> Engine:
    cfg = settings or get_settings()
    return create_sqlite_engine(_resolve_url(cfg))


def create_sqlite_engine(url: str) -> Engine:
    """The one factory for ``cvm_financials.db`` engines (ADR 0012 rule 7)."""
    if not url.startswith("sqlite"):
        # Never echo the URL: it may carry credentials.
        raise ValueError("DATABASE_URL must be a sqlite:/// URL; Analytics supports only SQLite.")
    engine = create_engine(url, connect_args={"check_same_thread": False})
    event.listen(engine, "connect", _set_connection_pragmas)
    configure_sqlite_foreign_keys(engine)
    return engine


def _set_connection_pragmas(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    try:
        # busy_timeout first: switching a database to WAL waits for its lock.
        # 30 s outlasts the mart rebuild that ends every data update (12-14 s, #761).
        cursor.execute("PRAGMA busy_timeout = 30000")
        cursor.execute("PRAGMA journal_mode = WAL")
        cursor.execute("PRAGMA synchronous = NORMAL")
        cursor.execute("PRAGMA temp_store = MEMORY")
        cursor.execute("PRAGMA cache_size = -64000")
    finally:
        cursor.close()


def configure_sqlite_foreign_keys(engine: Engine) -> None:
    """Enable SQLite foreign-key enforcement for every connection in an engine."""
    if engine.dialect.name != "sqlite" or getattr(engine, "_cvm_fk_hook", False):
        return

    def _enable_foreign_keys(dbapi_connection) -> None:
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("PRAGMA foreign_keys = ON")
        finally:
            cursor.close()

    @event.listens_for(engine, "connect")
    def _enable_foreign_keys_on_connect(dbapi_connection, _connection_record) -> None:
        _enable_foreign_keys(dbapi_connection)

    @event.listens_for(engine, "checkout")
    def _enable_foreign_keys_on_checkout(dbapi_connection, _connection_record, _connection_proxy) -> None:
        _enable_foreign_keys(dbapi_connection)

    setattr(engine, "_cvm_fk_hook", True)


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    return build_engine(get_settings())


def _resolve_url(settings: AppSettings) -> str:
    if settings.database_url:
        return settings.database_url
    return settings.paths.sqlite_url
