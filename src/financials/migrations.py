"""Versioned schema of ``cvm_financials.db`` (ADR 0012 rule 8).

``PRAGMA user_version`` holds the applied version and ``schema_migrations`` logs
each migration. Migrations are forward-only: append to ``MIGRATIONS``, never edit
an applied one. Tables of this database are created and altered only here;
``tests/test_schema_migrations.py`` fails on new ``CREATE TABLE``/``ALTER TABLE``
elsewhere.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from src.companies.coverage import ensure_coverage_tables_for_connection
from src.companies.market_history import ensure_market_history_tables_for_connection
from src.companies.universe import ensure_company_universe_tables_for_connection
from src.financials.excel_mapping import ensure_excel_mapping_tables_for_connection
from src.financials.marts import ensure_financial_mart_tables_for_connection
from src.refresh.jobs import ensure_refresh_runtime_tables_for_connection


class SchemaVersionError(RuntimeError):
    """The database was written by a newer CVMAnalytics; this app must not change it."""


def _baseline(conn) -> None:
    """Version 1: the schema ``init_db_tables`` created before versioning.

    Idempotent, so it also adopts a database created before versioning without
    changing its data. Never edit it: later changes are new migrations.
    """
    pk = "INTEGER PRIMARY KEY AUTOINCREMENT"
    real = "REAL"
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS financial_reports (
            id {pk},
            "COMPANY_NAME" TEXT,
            "CD_CVM" INTEGER,
            "COMPANY_TYPE" TEXT,
            "STATEMENT_TYPE" TEXT,
            "REPORT_YEAR" INTEGER,
            "PERIOD_LABEL" TEXT,
            "LINE_ID_BASE" TEXT,
            "CD_CONTA" TEXT,
            "DS_CONTA" TEXT,
            "STANDARD_NAME" TEXT,
            "QA_CONFLICT" BOOLEAN,
            "VL_CONTA" {real},
            UNIQUE("CD_CVM", "STATEMENT_TYPE", "PERIOD_LABEL", "LINE_ID_BASE")
        )
    """))
    conn.execute(text(f"""
        CREATE TABLE IF NOT EXISTS qa_logs (
            id {pk},
            "COMPANY_NAME" TEXT,
            "CD_CVM" INTEGER,
            "ERROR_TYPE" TEXT,
            "STATEMENT_TYPE" TEXT,
            "PERIOD" TEXT,
            "LINE_ID_BASE" TEXT,
            "CD_CONTA" TEXT,
            "DESCRIPTION" TEXT,
            "ACTION" TEXT
        )
    """))
    inspector = inspect(conn, raiseerr=False)
    if inspector is not None:
        columns = {column['name'] for column in inspector.get_columns('qa_logs')}
        for name, datatype in {'REPORT_YEAR': 'INTEGER', 'DETAILS_JSON': 'TEXT'}.items():
            if name not in columns:
                conn.execute(text(f'ALTER TABLE qa_logs ADD COLUMN "{name}" {datatype}'))
    conn.execute(text('''
        CREATE TABLE IF NOT EXISTS financial_source_observations (
            observation_id TEXT PRIMARY KEY,
            cd_cvm INTEGER NOT NULL,
            statement_type TEXT NOT NULL,
            report_year INTEGER,
            payload_json TEXT NOT NULL,
            imported_at TEXT NOT NULL
        )
    '''))
    conn.execute(text('''
        CREATE INDEX IF NOT EXISTS idx_financial_sources_company_year
        ON financial_source_observations(cd_cvm, report_year, statement_type)
    '''))
    conn.execute(text('''
        CREATE TABLE IF NOT EXISTS financial_value_lineage (
            cd_cvm INTEGER NOT NULL,
            statement_type TEXT NOT NULL,
            report_year INTEGER NOT NULL,
            period_label TEXT NOT NULL,
            line_id_base TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            PRIMARY KEY(cd_cvm, statement_type, period_label, line_id_base)
        )
    '''))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS companies (
            cd_cvm          INTEGER PRIMARY KEY,
            company_name    TEXT NOT NULL,
            nome_comercial  TEXT,
            cnpj            TEXT,
            setor_cvm       TEXT,
            gics_sector     TEXT,
            gics_sector_slug TEXT,
            gics_industry_group TEXT,
            gics_industry   TEXT,
            gics_sub_industry TEXT,
            company_type    TEXT NOT NULL DEFAULT 'comercial',
            ticker_b3       TEXT,
            coverage_rank   INTEGER,
            is_active       INTEGER NOT NULL DEFAULT 1,
            updated_at      TEXT NOT NULL
        )
    """))
    conn.execute(text("""
        CREATE TABLE IF NOT EXISTS company_views (
            cd_cvm         INTEGER PRIMARY KEY REFERENCES companies(cd_cvm) ON DELETE CASCADE,
            view_count     INTEGER NOT NULL DEFAULT 0,
            last_viewed_at TEXT NOT NULL
        )
    """))
    ensure_refresh_runtime_tables_for_connection(conn)
    ensure_company_universe_tables_for_connection(conn)
    ensure_coverage_tables_for_connection(conn)
    ensure_excel_mapping_tables_for_connection(conn)
    ensure_market_history_tables_for_connection(conn)
    ensure_financial_mart_tables_for_connection(conn)
    _ensure_company_columns(conn)

    _index_ddl = [
        'CREATE INDEX {c}IF NOT EXISTS idx_company_views_count ON company_views(view_count DESC)',
        'CREATE INDEX {c}IF NOT EXISTS idx_fr_cd_cvm_stmt_year ON financial_reports("CD_CVM", "STATEMENT_TYPE", "REPORT_YEAR")',
        'CREATE INDEX {c}IF NOT EXISTS idx_fr_cvm_year ON financial_reports("CD_CVM", "REPORT_YEAR", "PERIOD_LABEL")',
        "CREATE INDEX {c}IF NOT EXISTS idx_companies_ticker ON companies(ticker_b3)",
        # #582: each refresh deletes QA by this scope per statement-year; without it every delete scans qa_logs.
        'CREATE INDEX {c}IF NOT EXISTS idx_qa_logs_scope ON qa_logs("CD_CVM", "STATEMENT_TYPE", "REPORT_YEAR")',
        'CREATE INDEX {c}IF NOT EXISTS idx_fr_year_period ON financial_reports("REPORT_YEAR", "PERIOD_LABEL")',
        # #586: no read path uses these (EXPLAIN QUERY PLAN of every financial_reports reader on a
        # 436-company DB); each cost a write per inserted row. Reads use the unique key,
        # idx_fr_cd_cvm_stmt_year, idx_fr_cvm_year and idx_fr_year_period.
        'DROP INDEX {c}IF EXISTS idx_fr_cd_cvm',
        'DROP INDEX {c}IF EXISTS idx_fr_cd_conta',
        'DROP INDEX {c}IF EXISTS idx_fr_period_label',
        'DROP INDEX {c}IF EXISTS idx_fr_cd_cvm_period_label',
        'DROP INDEX {c}IF EXISTS idx_fr_cd_conta_period_label',
    ]
    for ddl in _index_ddl:
        conn.execute(text(ddl.format(c="")))


def _ensure_company_columns(conn) -> None:
    inspector = inspect(conn, raiseerr=False)
    if inspector is None:
        return
    
    existing = {
        str(column.get("name") or "").lower()
        for column in inspector.get_columns("companies")
    }

    # Add missing columns dynamically to support smooth database migrations/upgrades
    columns_to_ensure = {
        "nome_comercial": "TEXT",
        "cnpj": "TEXT",
        "setor_cvm": "TEXT",
        "gics_sector": "TEXT",
        "gics_sector_slug": "TEXT",
        "gics_industry_group": "TEXT",
        "gics_industry": "TEXT",
        "gics_sub_industry": "TEXT",
        "gics_sub_industry_code": "TEXT",
        "classification_origin": "TEXT",
        "company_type": "TEXT NOT NULL DEFAULT 'comercial'",
        "ticker_b3": "TEXT",
        "coverage_rank": "INTEGER",
        "is_active": "INTEGER NOT NULL DEFAULT 1",
        "updated_at": "TEXT NOT NULL DEFAULT ''"
    }

    for col_name, col_type in columns_to_ensure.items():
        if col_name.lower() not in existing:
            conn.execute(text(f"ALTER TABLE companies ADD COLUMN {col_name} {col_type}"))

    # #525: the legacy sector column was replaced by the canonical gics_* columns.
    # SQLite refuses DROP COLUMN on an indexed column, so drop its index first.
    if "setor_analitico" in existing:
        conn.execute(text("DROP INDEX IF EXISTS idx_companies_setor"))
        conn.execute(text("ALTER TABLE companies DROP COLUMN setor_analitico"))


MIGRATIONS = ((1, "baseline", _baseline),)
LATEST_VERSION = MIGRATIONS[-1][0]


def schema_version(conn) -> int:
    """Applied schema version; raises SchemaVersionError when it is newer than this app."""
    version = int(conn.exec_driver_sql("PRAGMA user_version").scalar() or 0)
    if version > LATEST_VERSION:
        raise SchemaVersionError(
            f"cvm_financials.db schema version {version} is newer than this app supports "
            f"({LATEST_VERSION}); install the newer CVMAnalytics. The database was not changed."
        )
    return version


def migrate_schema(engine: Engine) -> None:
    """Apply pending migrations in order, each in its own transaction."""
    with engine.connect() as conn:
        if schema_version(conn) == LATEST_VERSION:
            return
    for version, name, apply in MIGRATIONS:
        with engine.begin() as conn:
            # pysqlite opens no transaction before DDL, so each statement would commit alone.
            # IMMEDIATE takes the write lock first: two starting processes cannot both apply a version.
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            if schema_version(conn) >= version:
                continue
            conn.exec_driver_sql(
                "CREATE TABLE IF NOT EXISTS schema_migrations "
                "(version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
            )
            apply(conn)
            conn.execute(
                text("INSERT INTO schema_migrations (version, name, applied_at) VALUES (:version, :name, :applied_at)"),
                {"version": version, "name": name,
                 "applied_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat()},
            )
            conn.exec_driver_sql(f"PRAGMA user_version = {int(version)}")
