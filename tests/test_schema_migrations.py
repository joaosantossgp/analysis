"""Schema version and migrations of cvm_financials.db (#720, ADR 0012 rule 8)."""
from __future__ import annotations

import re
import sqlite3
from contextlib import closing
from dataclasses import replace
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text

from src.financials import migrations
from src.financials.database import init_db_tables
from src.financials.migrations import LATEST_VERSION, SchemaVersionError
from src.platform.db import create_sqlite_engine
from src.platform.settings import build_settings
from src.platform.startup import collect_startup_report
from tests.financial_rows import load_v0_31_0_database

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def engine(tmp_path):
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'cvm.db'}")
    yield engine
    engine.dispose()


def _version(engine) -> int:
    with engine.connect() as conn:
        return conn.exec_driver_sql("PRAGMA user_version").scalar()


def _applied(engine) -> list[tuple[int, str]]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.exec_driver_sql("SELECT version, name FROM schema_migrations ORDER BY version")]


def _has_table(engine, name: str) -> bool:
    with engine.connect() as conn:
        return inspect(conn).has_table(name)


def _dump(engine) -> dict[str, list[str]]:
    with engine.connect() as conn:
        tables = [row[0] for row in conn.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' AND name != 'schema_migrations'"
        )]
        return {table: sorted(map(repr, conn.exec_driver_sql(f'SELECT * FROM "{table}"'))) for table in tables}


def test_a_fresh_database_gets_every_migration(engine):
    init_db_tables(engine)

    assert _version(engine) == LATEST_VERSION
    assert _applied(engine)[0] == (1, "baseline")
    assert [version for version, _ in _applied(engine)] == list(range(1, LATEST_VERSION + 1))
    assert _has_table(engine, "financial_values") and _has_table(engine, "coverage_universes")
    assert not _has_table(engine, "financial_reports")  # created by the baseline, dropped by the cutover (#728)
    with engine.connect() as conn:
        views = {row[0] for row in conn.exec_driver_sql("SELECT name FROM sqlite_master WHERE type = 'view'")}
        overrides = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(excel_mapping_overrides)")}
    assert views == {"compat_financial_reports", "company_classification", "compat_refresh_jobs",
                     "compat_company_refresh_status"}
    assert {"cd_cvm", "fiscal_year", "period"} <= overrides


def test_an_existing_database_is_adopted_without_data_change(tmp_path):
    path = tmp_path / "legacy.db"
    legacy = create_engine(f"sqlite:///{path}")
    with legacy.begin() as conn:  # what init_db_tables left before versioning: tables, data, user_version 0
        migrations._baseline(conn)
        conn.execute(text(
            "INSERT INTO companies (cd_cvm, company_name, cnpj, ticker_b3, updated_at) "
            "VALUES (9512, 'PETROBRAS', '33000167000101', 'PETR4', '2026-01-01T00:00:00')"
        ))
        conn.execute(text(
            'INSERT INTO financial_reports ("CD_CVM", "STATEMENT_TYPE", "REPORT_YEAR", "PERIOD_LABEL", '
            '"LINE_ID_BASE", "VL_CONTA") VALUES (9512, \'DRE\', 2024, \'2024\', \'3.01\', 100.5)'
        ))
        conn.execute(text("INSERT INTO app_settings (key, value, updated_at) VALUES ('theme', '\"dark\"', '2026-01-01')"))
    before = _dump(legacy)
    assert _version(legacy) == 0
    legacy.dispose()

    engine = create_sqlite_engine(f"sqlite:///{path}")
    try:
        init_db_tables(engine)

        after = _dump(engine)
        assert {table: after[table] for table in before} == before
        assert not any(after[table] for table in after.keys() - before.keys())  # later migrations add empty tables
        # Its statements are only in financial_reports: a legacy database, so the cutover is held back (#728).
        assert _version(engine) == 4 == LATEST_VERSION - 1
        assert _applied(engine)[0] == (1, "baseline")
    finally:
        engine.dispose()


def _on_the_new_tables(path: Path) -> None:
    """The v0.31.0 database after a start-up (version 4) plus one value in the new tables: not legacy (a
    dev-flag dual write before #728), so the next start-up applies the cutover."""
    load_v0_31_0_database(path)
    engine = create_sqlite_engine(f"sqlite:///{path}")
    init_db_tables(engine)
    engine.dispose()
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("INSERT INTO accounts VALUES (1, 'DRE', '3.01', 'Receita', 'receita')")
        conn.execute("INSERT INTO data_update_runs (id, kind, state, requested_at) "
                     "VALUES (1, 'company_import', 'success', 'x')")
        conn.execute("INSERT INTO financial_values (cd_cvm, basis, statement, fiscal_year, period, line_id, "
                     "account_id, status, import_run_id) "
                     "VALUES (1234, 'consolidated', 'DRE', 2024, 'FY', '3.01', 1, 'unavailable', 1)")


def test_the_cutover_keeps_the_analyst_work_of_a_database_on_the_new_tables(tmp_path):
    path = tmp_path / "cvm.db"
    _on_the_new_tables(path)
    engine = create_sqlite_engine(f"sqlite:///{path}")
    try:
        before = _dump(engine)
        overrides = before["excel_mapping_overrides"]

        init_db_tables(engine)

        after = _dump(engine)
        assert _version(engine) == LATEST_VERSION
        dropped = ("financial_reports", "qa_logs", "financial_source_observations", "financial_value_lineage",
                   "refresh_jobs", "refresh_job_enqueue_counter", "company_refresh_status")
        assert not set(dropped) & set(after)
        kept = set(before) - set(dropped) - {"excel_mapping_overrides", "company_data_status", "companies"}
        assert {table: after[table] for table in kept} == {table: before[table] for table in kept}
        assert len(after["excel_mapping_overrides"]) == len(overrides) == 4  # every row, in the new shape
        with engine.connect() as conn:
            assert conn.exec_driver_sql("SELECT cd_cvm, fiscal_year, period FROM excel_mapping_overrides "
                                        "ORDER BY cd_cvm, fiscal_year, period").all() == [
                (1234, None, None), (1234, 2024, "FY"), (1234, 2024, "Q3"), (5678, 2025, "Q1")]
            assert conn.exec_driver_sql("SELECT cd_cvm, ignored, ignored_reason FROM company_data_status").all() == [
                (9512, 1, "Delisted")]  # the ignore flag of the dropped status table
            assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []
    finally:
        engine.dispose()


def test_a_cutover_that_cannot_keep_a_mapping_row_changes_nothing(tmp_path):
    path = tmp_path / "cvm.db"
    _on_the_new_tables(path)
    with closing(sqlite3.connect(path)) as conn, conn:  # an override of a company the declared keys reject
        conn.execute("UPDATE excel_mapping_overrides SET company_id = 9999 WHERE company_id = 5678")
    engine = create_sqlite_engine(f"sqlite:///{path}")
    try:
        before = _dump(engine)

        with pytest.raises(ValueError, match="excel_mapping_overrides"):
            init_db_tables(engine)

        assert _version(engine) == 4
        assert _dump(engine) == before
    finally:
        engine.dispose()


def test_startup_is_idempotent(engine):
    init_db_tables(engine)
    init_db_tables(engine)

    assert [version for version, _ in _applied(engine)] == list(range(1, LATEST_VERSION + 1))


def test_pending_migrations_apply_in_order_and_a_failed_one_rolls_back(engine, monkeypatch):
    init_db_tables(engine)

    def added(conn):
        conn.exec_driver_sql("CREATE TABLE added_later (id INTEGER PRIMARY KEY)")

    def broken(conn):
        conn.exec_driver_sql("CREATE TABLE half_done (id INTEGER PRIMARY KEY)")
        raise RuntimeError("boom")

    monkeypatch.setattr(migrations, "MIGRATIONS", (
        *migrations.MIGRATIONS, (LATEST_VERSION + 1, "added", added), (LATEST_VERSION + 2, "broken", broken),
    ))
    monkeypatch.setattr(migrations, "LATEST_VERSION", LATEST_VERSION + 2)

    with pytest.raises(RuntimeError, match="boom"):
        migrations.migrate_schema(engine)

    assert _version(engine) == LATEST_VERSION + 1
    assert _applied(engine)[-1] == (LATEST_VERSION + 1, "added")
    assert _has_table(engine, "added_later")
    assert not _has_table(engine, "half_done")


def _newer_database(path: Path) -> None:
    engine = create_sqlite_engine(f"sqlite:///{path}")
    try:
        with engine.connect() as conn:
            conn.exec_driver_sql(f"PRAGMA user_version = {LATEST_VERSION + 1}")
    finally:
        engine.dispose()


def test_a_database_newer_than_the_app_is_an_explicit_error_and_left_untouched(tmp_path):
    path = tmp_path / "cvm.db"
    _newer_database(path)
    engine = create_sqlite_engine(f"sqlite:///{path}")
    try:
        with pytest.raises(SchemaVersionError, match="newer than this app"):
            init_db_tables(engine)

        assert _version(engine) == LATEST_VERSION + 1
        assert not _has_table(engine, "schema_migrations")
        assert not _has_table(engine, "financial_reports")
    finally:
        engine.dispose()


def test_health_reports_a_database_newer_than_the_app(tmp_path):
    path = tmp_path / "cvm.db"
    _newer_database(path)
    settings = replace(build_settings(project_root=tmp_path), database_url=f"sqlite:///{path}")

    report = collect_startup_report(settings, require_database=True, warn_on_legacy_data=False)

    assert "database-schema-newer" in {issue.code for issue in report.errors}


# Files that still create or alter cvm_financials.db tables outside src/financials/migrations.py,
# with their statement count. Left for a later slice of #717: this list may only shrink.
_LEGACY_DDL = {
    "desktop/app.py": 1,  # app_settings, before a background read
    "scripts/release/publication_decision.py": 1,  # the words in a comment, not DDL
    "src/companies/b3_classification.py": 2,
    "src/companies/classification.py": 3,
    "src/companies/coverage.py": 5,
    "src/companies/entity_registry_schema.py": 14,  # withdrawn registry, never created at startup
    "src/companies/market_history.py": 1,
    "src/companies/universe.py": 2,
    "src/financials/marts.py": 5,
}
# Modules that write other databases (energy_kpis.db), out of scope here.
_OTHER_DATABASES = {
    "scripts/data/compact_energy_db_without_hourly.py",
    "scripts/data/smoke_ccee_hourly_managed_ingestion.py",
    "scripts/diagnostics/phase5_ceg_hourly_mart_prototype.py",
}
# A TEMP table lives only in its connection, so it is not schema.
_DDL = re.compile(r"\b(?:CREATE\s+(?:VIRTUAL\s+)?TABLE|ALTER\s+TABLE)\b", re.I)


def test_financial_tables_are_created_and_altered_only_in_migrations():
    found = {}
    for root in ("src", "desktop", "apps/api/app", "scripts"):
        for path in (REPO_ROOT / root).rglob("*.py"):
            relative = path.relative_to(REPO_ROOT).as_posix()
            if (
                relative.startswith(("src/energy_kpi/", "src/news/"))
                or path.name.startswith("test_")
                or relative in _OTHER_DATABASES
                or relative == "src/financials/migrations.py"
            ):
                continue
            count = len(_DDL.findall(path.read_text(encoding="utf-8", errors="replace")))
            if count > _LEGACY_DDL.get(relative, 0):
                found[relative] = count

    assert found == {}, "add a migration to MIGRATIONS in src/financials/migrations.py instead"
