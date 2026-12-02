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


_CHECK_BASIS = "CHECK (basis IN ('consolidated', 'individual'))"
_CHECK_STATEMENT = "CHECK (statement IN ('BPA', 'BPP', 'DRE', 'DFC'))"
_CHECK_PERIOD = "CHECK (period IN ('Q1', 'Q2', 'Q3', 'Q4', 'FY'))"
_FINANCIAL_TABLES = (
    """CREATE TABLE gics_sub_industries (
        code                TEXT PRIMARY KEY,
        name                TEXT NOT NULL,
        industry_code       TEXT NOT NULL,
        industry_name       TEXT NOT NULL,
        industry_group_code TEXT NOT NULL,
        industry_group_name TEXT NOT NULL,
        sector_code         TEXT NOT NULL,
        sector_name         TEXT NOT NULL,
        sector_slug         TEXT NOT NULL,
        gics_version        TEXT NOT NULL
    ) STRICT""",
    """CREATE TABLE source_files (
        id                           INTEGER PRIMARY KEY,
        filing_kind                  TEXT NOT NULL CHECK (filing_kind IN ('DFP', 'ITR')),
        fiscal_year                  INTEGER NOT NULL,
        member_name                  TEXT NOT NULL,
        zip_name                     TEXT NOT NULL,
        source_url                   TEXT NOT NULL,
        zip_sha256                   TEXT NOT NULL,
        zip_size_bytes               INTEGER NOT NULL,
        downloaded_at                TEXT NOT NULL,
        downloaded_at_is_import_time INTEGER NOT NULL CHECK (downloaded_at_is_import_time IN (0, 1)),
        UNIQUE (member_name, zip_sha256)
    ) STRICT""",
    f"""CREATE TABLE accounts (
        id               INTEGER PRIMARY KEY,
        statement        TEXT NOT NULL {_CHECK_STATEMENT},
        cd_conta         TEXT NOT NULL,
        description      TEXT NOT NULL,
        description_norm TEXT NOT NULL,
        UNIQUE (statement, cd_conta, description)
    ) STRICT""",
    """CREATE TABLE data_update_runs (
        id              INTEGER PRIMARY KEY,
        kind            TEXT NOT NULL CHECK (kind IN ('company_import')),
        source_scope    TEXT,
        start_year      INTEGER,
        end_year        INTEGER,
        state           TEXT NOT NULL CHECK (state IN ('running', 'succeeded', 'failed')),
        requested_at    TEXT NOT NULL,
        started_at      TEXT,
        finished_at     TEXT,
        error_message   TEXT,
        companies_total INTEGER,
        companies_done  INTEGER
    ) STRICT""",
    f"""CREATE TABLE source_observations (
        id                INTEGER PRIMARY KEY,
        content_hash      BLOB NOT NULL UNIQUE CHECK (length(content_hash) = 32),
        cd_cvm            INTEGER NOT NULL REFERENCES companies (cd_cvm),
        source_file_id    INTEGER NOT NULL REFERENCES source_files (id),
        account_id        INTEGER NOT NULL REFERENCES accounts (id),
        basis             TEXT NOT NULL {_CHECK_BASIS},
        filing_version    INTEGER NOT NULL,
        reference_date    TEXT NOT NULL,
        period_start      TEXT,
        period_end        TEXT NOT NULL,
        fiscal_year       INTEGER NOT NULL,
        raw_value         TEXT NOT NULL,
        value             REAL,
        currency          TEXT,
        scale             TEXT,
        group_label       TEXT,
        is_fixed          INTEGER CHECK (is_fixed IN (0, 1)),
        first_imported_at TEXT NOT NULL
    ) STRICT""",
    "CREATE INDEX idx_source_observations_company ON source_observations (cd_cvm, fiscal_year, account_id)",
    f"""CREATE TABLE financial_values (
        id                    INTEGER PRIMARY KEY,
        cd_cvm                INTEGER NOT NULL REFERENCES companies (cd_cvm),
        basis                 TEXT NOT NULL {_CHECK_BASIS},
        statement             TEXT NOT NULL {_CHECK_STATEMENT},
        fiscal_year           INTEGER NOT NULL,
        period                TEXT NOT NULL {_CHECK_PERIOD},
        line_id               TEXT NOT NULL,
        account_id            INTEGER NOT NULL REFERENCES accounts (id),
        standard_name         TEXT,
        value                 REAL,
        unit                  TEXT,
        status                TEXT NOT NULL CHECK (status IN ('reported', 'calculated', 'unavailable')),
        formula               TEXT,
        source_observation_id INTEGER REFERENCES source_observations (id),
        import_run_id         INTEGER NOT NULL REFERENCES data_update_runs (id),
        UNIQUE (cd_cvm, basis, statement, fiscal_year, period, line_id),
        CHECK ((status = 'unavailable') = (value IS NULL)),
        CHECK ((status = 'reported') = (source_observation_id IS NOT NULL)),
        CHECK ((status = 'calculated') = (formula IS NOT NULL)),
        CHECK (status = 'unavailable' OR unit IS NOT NULL)
    ) STRICT""",
    "CREATE INDEX idx_financial_values_period ON financial_values (cd_cvm, basis, fiscal_year, period)",
    """CREATE TABLE financial_value_inputs (
        value_id       INTEGER NOT NULL REFERENCES financial_values (id) ON DELETE CASCADE,
        position       INTEGER NOT NULL,
        observation_id INTEGER NOT NULL REFERENCES source_observations (id),
        PRIMARY KEY (value_id, position)
    ) STRICT, WITHOUT ROWID""",
    f"""CREATE TABLE qa_events (
        id            INTEGER PRIMARY KEY,
        cd_cvm        INTEGER NOT NULL REFERENCES companies (cd_cvm),
        basis         TEXT NOT NULL {_CHECK_BASIS},
        statement     TEXT NOT NULL {_CHECK_STATEMENT},
        type          TEXT NOT NULL CHECK (type IN (
            'ACCOUNT_IDENTITY_AMBIGUOUS', 'UNIT_UNAVAILABLE', 'SOURCE_OBSERVATION_AMBIGUOUS',
            'MISSING_OBSERVATION', 'NON_ADDITIVE_PERIOD', 'MISSING_PREDECESSOR', 'DFC_VALIDATION_FAILED')),
        line_id       TEXT,
        account_id    INTEGER REFERENCES accounts (id),
        unit          TEXT,
        expected      REAL,
        actual        REAL,
        difference    REAL,
        import_run_id INTEGER NOT NULL REFERENCES data_update_runs (id)
    ) STRICT""",
    # A re-import deletes QA by company, basis and statement-year.
    "CREATE INDEX idx_qa_events_scope ON qa_events (cd_cvm, basis, statement)",
    f"""CREATE TABLE qa_event_periods (
        event_id      INTEGER NOT NULL REFERENCES qa_events (id) ON DELETE CASCADE,
        fiscal_year   INTEGER NOT NULL,
        period        TEXT NOT NULL {_CHECK_PERIOD},
        missing_input TEXT,
        PRIMARY KEY (event_id, fiscal_year, period)
    ) STRICT, WITHOUT ROWID""",
    """CREATE TABLE qa_event_inputs (
        event_id       INTEGER NOT NULL REFERENCES qa_events (id) ON DELETE CASCADE,
        position       INTEGER NOT NULL,
        observation_id INTEGER NOT NULL REFERENCES source_observations (id),
        PRIMARY KEY (event_id, position)
    ) STRICT, WITHOUT ROWID""",
)


def _financial_tables(conn) -> None:
    """Version 2: ADR 0012 reference, evidence, analytical and run tables (#723).

    Additive: no existing table changes. Only the dev-flagged import writes them
    (``src/financials/financial_tables.py``); nothing reads them yet (#724).
    ``gics_sub_industries`` stays empty until the classification load moves to it.
    """
    for ddl in _FINANCIAL_TABLES:
        conn.exec_driver_sql(ddl)


_READ_VIEWS = (
    # financial_reports rows rebuilt from financial_values: same columns, labels and flag (#724).
    # Account and company columns are scalar subqueries, not joins: SQLite skips them when a
    # query does not use the column (a join was not skipped, EXPLAIN QUERY PLAN). The company
    # name and type come from companies, which owns them (ADR 0012).
    """CREATE VIEW compat_financial_reports AS
    SELECT
        v.id AS id,
        (SELECT company_name FROM companies WHERE cd_cvm = v.cd_cvm) AS "COMPANY_NAME",
        v.cd_cvm AS "CD_CVM",
        (SELECT company_type FROM companies WHERE cd_cvm = v.cd_cvm) AS "COMPANY_TYPE",
        v.statement AS "STATEMENT_TYPE",
        v.fiscal_year AS "REPORT_YEAR",
        CASE v.period WHEN 'FY' THEN CAST(v.fiscal_year AS TEXT)
            ELSE substr(v.period, 2, 1) || 'Q' || substr(CAST(v.fiscal_year AS TEXT), 3, 2) END AS "PERIOD_LABEL",
        v.line_id AS "LINE_ID_BASE",
        (SELECT cd_conta FROM accounts WHERE id = v.account_id) AS "CD_CONTA",
        (SELECT description FROM accounts WHERE id = v.account_id) AS "DS_CONTA",
        v.standard_name AS "STANDARD_NAME",
        v.status = 'unavailable' AS "QA_CONFLICT",
        v.value AS "VL_CONTA"
    FROM financial_values v""",
    # Created lazily by src/companies/classification.py until now; same columns. The view needs them.
    """CREATE TABLE IF NOT EXISTS company_classification_curated (
        cd_cvm              INTEGER PRIMARY KEY,
        sub_industry_code   TEXT,
        unclassified_reason TEXT,
        basis               TEXT,
        confidence          TEXT,
        rationale           TEXT,
        evidence_url        TEXT,
        review_status       TEXT,
        reviewer            TEXT,
        review_date         TEXT,
        proposed_by         TEXT,
        gics_version        TEXT,
        dataset_sha256      TEXT NOT NULL,
        loaded_at           TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS company_classification_user (
        cd_cvm               INTEGER PRIMARY KEY,
        sub_industry_code    TEXT NOT NULL,
        curated_code_at_edit TEXT,
        edited_at            TEXT NOT NULL
    )""",
    # One row per company: the analyst's edit over the curated row, with the GICS path.
    # Same rule as classification._columns_for; origin is null until the curated dataset is loaded.
    """CREATE VIEW company_classification AS
    SELECT
        c.cd_cvm AS cd_cvm,
        CASE
            WHEN NOT EXISTS (SELECT 1 FROM company_classification_curated) AND u.cd_cvm IS NULL THEN NULL
            WHEN ug.code IS NOT NULL THEN 'user'
            WHEN cur.cd_cvm IS NULL THEN 'pending'
            WHEN COALESCE(cur.sub_industry_code, '') = '' THEN 'unclassified'
            WHEN cg.code IS NOT NULL THEN 'curated'
            ELSE 'pending'
        END AS origin,
        COALESCE(ug.code, cg.code) AS sub_industry_code,
        COALESCE(ug.name, cg.name) AS sub_industry_name,
        COALESCE(ug.industry_code, cg.industry_code) AS industry_code,
        COALESCE(ug.industry_name, cg.industry_name) AS industry_name,
        COALESCE(ug.industry_group_code, cg.industry_group_code) AS industry_group_code,
        COALESCE(ug.industry_group_name, cg.industry_group_name) AS industry_group_name,
        COALESCE(ug.sector_code, cg.sector_code) AS sector_code,
        COALESCE(ug.sector_name, cg.sector_name) AS sector_name,
        COALESCE(ug.sector_slug, cg.sector_slug) AS sector_slug,
        COALESCE(ug.gics_version, cg.gics_version) AS gics_version
    FROM companies c
    LEFT JOIN company_classification_user u ON u.cd_cvm = c.cd_cvm
    LEFT JOIN gics_sub_industries ug ON ug.code = u.sub_industry_code
    LEFT JOIN company_classification_curated cur ON cur.cd_cvm = c.cd_cvm
    LEFT JOIN gics_sub_industries cg ON cg.code = cur.sub_industry_code""",
    # Index of the QA row in its import, so reads keep the order of qa_logs ids. Null for rows
    # written before migration 3 (dev-flag data only); those read in event order.
    "ALTER TABLE qa_event_periods ADD COLUMN import_position INTEGER",
)


def _read_views(conn) -> None:
    """Version 3: views the dev-flagged readers use to read the ADR 0012 tables (#724).

    Additive: no table of the current schema changes. ``compat_financial_reports``
    presents ``financial_values`` in the shape of ``financial_reports``;
    ``company_classification`` replaces the classification copies on ``companies``.
    """
    for ddl in _READ_VIEWS:
        conn.exec_driver_sql(ddl)


MIGRATIONS = (
    (1, "baseline", _baseline),
    (2, "financial_tables", _financial_tables),
    (3, "read_views", _read_views),
)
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
