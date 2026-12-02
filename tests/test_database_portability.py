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


class _FakeFrame:
    def __init__(self, columns: list[str]):
        self.columns = columns
        self.calls: list[dict] = []

    def to_sql(self, *args, **kwargs):
        self.calls.append(kwargs)
        return None


def test_startup_keeps_only_the_financial_reports_indexes_reads_use(tmp_path):
    from sqlalchemy import create_engine, text

    path = tmp_path / "legacy.db"
    CVMDatabase(str(path))._engine.dispose()
    legacy = create_engine(f"sqlite:///{path}")
    with legacy.begin() as conn:  # indexes created by versions before #586, which had no schema version
        conn.execute(text('CREATE INDEX idx_fr_cd_cvm ON financial_reports("CD_CVM")'))
        conn.execute(text('CREATE INDEX idx_fr_cd_conta_period_label ON financial_reports("CD_CONTA", "PERIOD_LABEL")'))
        conn.execute(text("DROP TABLE schema_migrations"))
        conn.execute(text("PRAGMA user_version = 0"))
    legacy.dispose()

    db = CVMDatabase(str(path))
    with db._engine.connect() as conn:
        names = {row[1] for row in conn.execute(text("PRAGMA index_list('financial_reports')"))}
    db._engine.dispose()
    assert names == {"sqlite_autoindex_financial_reports_1", "idx_fr_cd_cvm_stmt_year",
                     "idx_fr_cvm_year", "idx_fr_year_period"}


def test_scoped_qa_replacement_uses_an_index_on_a_legacy_database(tmp_path):
    from sqlalchemy import create_engine, text

    path = tmp_path / "legacy.db"
    legacy = create_engine(f"sqlite:///{path}")
    with legacy.begin() as conn:
        conn.execute(text('CREATE TABLE qa_logs (id INTEGER PRIMARY KEY, "CD_CVM" INTEGER, "STATEMENT_TYPE" TEXT)'))
    legacy.dispose()

    db = CVMDatabase(str(path))
    with db._engine.connect() as conn:
        plan = conn.execute(text('EXPLAIN QUERY PLAN DELETE FROM qa_logs WHERE "CD_CVM" = 1 '
                                 'AND "STATEMENT_TYPE" = \'DRE\' AND "REPORT_YEAR" = 2024')).fetchall()
    db._engine.dispose()
    assert "USING INDEX idx_qa_logs_scope" in " ".join(row[3] for row in plan)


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


def test_to_sql_with_retry_scales_chunksize_for_sqlite_variable_limit():
    db = _new_db_with_engine(_FakeEngine("sqlite"))
    frame = _FakeFrame(
        [
            "COMPANY_NAME", "CD_CVM", "COMPANY_TYPE", "STATEMENT_TYPE",
            "REPORT_YEAR", "PERIOD_LABEL", "LINE_ID_BASE", "CD_CONTA",
            "DS_CONTA", "STANDARD_NAME", "QA_CONFLICT", "VL_CONTA",
        ]
    )

    db._to_sql_with_retry("financial_reports", frame, _RecorderConn())

    assert len(frame.calls) == 1
    assert frame.calls[0]["chunksize"] == 75
