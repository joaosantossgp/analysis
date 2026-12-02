"""Regression for #716: no connection may run with ``synchronous = OFF``."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import text

from src.financials.database import CVMDatabase

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_financial_writer_connections_use_synchronous_normal(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    db = CVMDatabase(str(tmp_path / "cvm.db"))
    try:
        # init_db_tables returns its connection to the pool; later writes reuse it.
        for _ in range(3):
            with db._engine.begin() as conn:
                assert conn.execute(text("PRAGMA synchronous")).scalar() == 1
    finally:
        db._engine.dispose()


def test_no_source_sets_synchronous_off():
    offenders = [
        str(path.relative_to(REPO_ROOT))
        for root in ("src", "desktop", "apps/api/app")
        for path in (REPO_ROOT / root).rglob("*.py")
        if "synchronous = off" in path.read_text(encoding="utf-8").lower()
    ]
    assert offenders == []
