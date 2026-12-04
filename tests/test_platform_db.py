# -*- coding: utf-8 -*-
from __future__ import annotations

import threading
import time
from dataclasses import replace

import pytest

from src.platform.db import build_engine, create_sqlite_engine
from src.platform.settings import build_settings


def test_build_engine_accepts_a_sqlite_database_url(tmp_path):
    settings = replace(build_settings(project_root=tmp_path), database_url=f"sqlite:///{tmp_path / 'x.db'}")

    assert build_engine(settings).dialect.name == "sqlite"


def test_build_engine_rejects_a_non_sqlite_database_url(tmp_path):
    # #682: the external PostgreSQL path is retired; only SQLite is supported.
    settings = replace(build_settings(project_root=tmp_path), database_url="postgresql://u:secret@host/db")

    with pytest.raises(ValueError, match="only SQLite") as excinfo:
        build_engine(settings)
    assert "secret" not in str(excinfo.value)


def test_cvm_database_rejects_a_non_sqlite_database_url(monkeypatch, tmp_path):
    from src.financials.database import CVMDatabase

    monkeypatch.setenv("DATABASE_URL", "postgresql://u:secret@host/db")

    with pytest.raises(ValueError, match="only SQLite"):
        CVMDatabase(str(tmp_path / "x.db"))


_STANDARD_PRAGMAS = {"journal_mode": "wal", "synchronous": 1, "foreign_keys": 1, "busy_timeout": 30000}


def _pragmas(conn) -> dict:
    return {name: conn.exec_driver_sql(f"PRAGMA {name}").scalar() for name in _STANDARD_PRAGMAS}


def test_every_financial_database_connection_gets_the_standard_pragmas(monkeypatch, tmp_path):
    # ADR 0012 rule 7: one factory, for the app engine and the CVM import writer alike.
    from src.financials.database import CVMDatabase

    monkeypatch.delenv("DATABASE_URL", raising=False)
    settings = replace(build_settings(project_root=tmp_path), database_url=f"sqlite:///{tmp_path / 'app.db'}")
    for engine in (build_engine(settings), CVMDatabase(str(tmp_path / "writer.db"))._engine):
        try:
            with engine.connect() as first, engine.connect() as second:
                assert _pragmas(first) == _STANDARD_PRAGMAS
                assert _pragmas(second) == _STANDARD_PRAGMAS
        finally:
            engine.dispose()


def test_a_write_waits_out_a_write_lock_held_longer_than_five_seconds(tmp_path):
    # #761: the mart rebuild at the end of a data update holds the write lock for
    # 12-14 s; a heartbeat or analyst write meanwhile must wait, not fail at 5 s.
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'lock.db'}")
    with engine.begin() as conn:
        conn.exec_driver_sql("CREATE TABLE t (v INTEGER)")
    locked = threading.Event()

    def hold_write_lock() -> None:
        with engine.begin() as conn:
            conn.exec_driver_sql("INSERT INTO t VALUES (1)")
            locked.set()
            time.sleep(6)

    holder = threading.Thread(target=hold_write_lock)
    holder.start()
    try:
        assert locked.wait(5)
        with engine.begin() as conn:
            conn.exec_driver_sql("INSERT INTO t VALUES (2)")
    finally:
        holder.join()
    with engine.connect() as conn:
        assert conn.exec_driver_sql("SELECT COUNT(*) FROM t").scalar() == 2
    engine.dispose()
