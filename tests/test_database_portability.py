# -*- coding: utf-8 -*-
"""
Regression tests for SQLite write behavior in src/financials/database.py.
"""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import sys
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.financials.database import CVMDatabase


class _RecorderConn:
    def __init__(self, fail_on_execute: bool = False):
        self.fail_on_execute = fail_on_execute
        self.calls: list[tuple[str, dict | None]] = []

    def execute(self, statement, params=None):
        self.calls.append((str(statement), params))
        if self.fail_on_execute:
            raise RuntimeError("forced execute failure")
        return None

    def execution_options(self, **kwargs):
        return self


class _FakeEngine:
    def __init__(self, dialect_name: str):
        self.dialect = SimpleNamespace(name=dialect_name)


def _new_db_with_engine(engine):
    db = CVMDatabase.__new__(CVMDatabase)
    db._engine = engine
    return db


def test_scoped_qa_replacement_uses_an_index(tmp_path):
    """#582: each import deletes QA by company, basis and statement-year; without an index every delete scans."""
    from sqlalchemy import text

    db = CVMDatabase(str(tmp_path / "cvm.db"))
    with db._engine.connect() as conn:
        plan = conn.execute(text("EXPLAIN QUERY PLAN DELETE FROM qa_events WHERE cd_cvm = 1 "
                                 "AND basis = 'consolidated' AND statement = 'DRE'")).fetchall()
    db._engine.dispose()
    assert "SEARCH qa_events USING COVERING INDEX idx_qa_events_scope" in " ".join(row[3] for row in plan)


def test_upsert_company_metadata_uses_dialect_safe_sql():
    db = _new_db_with_engine(_FakeEngine("sqlite"))
    conn = _RecorderConn()

    db._upsert_company_metadata(
        conn,
        company_name="ACME S.A.",
        cvm_code=12345,
        company_type="comercial",
        setor_cvm="Energia",
        ticker_b3="ACME3.SA",
    )

    sql_joined = "\n".join(sql.lower() for sql, _ in conn.calls)
    assert "insert or ignore" not in sql_joined
    assert "strftime" not in sql_joined
    assert "where not exists" in sql_joined

    assert len(conn.calls) == 2
    insert_params = conn.calls[0][1]
    assert insert_params is not None
    assert isinstance(insert_params["updated_at"], str)
    assert "T" in insert_params["updated_at"]


def test_upsert_company_metadata_raises_on_failure():
    db = _new_db_with_engine(_FakeEngine("sqlite"))
    conn = _RecorderConn(fail_on_execute=True)

    with pytest.raises(RuntimeError):
        db._upsert_company_metadata(
            conn,
            company_name="BROKEN S.A.",
            cvm_code=999,
            company_type="comercial",
            setor_cvm=None,
            ticker_b3=None,
        )


