"""Schema version and migrations of cvm_financials.db (#720, ADR 0012 rule 8)."""
from __future__ import annotations

import re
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
    assert _has_table(engine, "financial_reports") and _has_table(engine, "coverage_universes")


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
        assert _version(engine) == LATEST_VERSION
        assert _applied(engine)[0] == (1, "baseline")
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
    "scripts/setup/setup_db.py": 4,
    "src/companies/b3_classification.py": 2,
    "src/companies/classification.py": 3,
    "src/companies/coverage.py": 5,
    "src/companies/entity_registry_schema.py": 14,  # withdrawn registry, never created at startup
    "src/companies/market_history.py": 1,
    "src/companies/universe.py": 2,
    "src/financials/excel_mapping.py": 6,
    "src/financials/marts.py": 5,
    "src/refresh/jobs.py": 5,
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
