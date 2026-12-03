"""Versioned schema of ``cvm_financials.db`` (ADR 0012 rule 8).

``PRAGMA user_version`` holds the applied version and ``schema_migrations`` logs
each migration. Migrations are forward-only: append to ``MIGRATIONS``, never edit
an applied one. Tables of this database are created and altered only here;
``tests/test_schema_migrations.py`` fails on new ``CREATE TABLE``/``ALTER TABLE``
elsewhere.
"""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine

from src.companies.coverage import ensure_coverage_tables_for_connection
from src.companies.market_history import ensure_market_history_tables_for_connection
from src.companies.universe import ensure_company_universe_tables_for_connection
from src.financials.excel_mapping import EXCEL_MAPPING_TABLES, copy_excel_mappings
from src.financials.marts import ensure_financial_mart_tables_for_connection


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
    _ensure_refresh_status_schema(conn)
    _ensure_refresh_jobs_schema(conn)
    ensure_company_universe_tables_for_connection(conn)
    ensure_coverage_tables_for_connection(conn)
    _baseline_excel_mapping_tables(conn)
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


# The baseline's tables of other modules, moved here unchanged when #728 removed them from those modules.

def _get_table_columns(conn, table_name: str) -> set[str]:
    inspector = inspect(conn, raiseerr=False)
    if inspector is None:
        bind = getattr(conn, "engine", None) or getattr(conn, "bind", None)
        inspector = inspect(bind, raiseerr=False) if bind is not None else None
    if inspector is None or not inspector.has_table(table_name):
        return set()
    return {
        str(column.get("name") or "").lower()
        for column in inspector.get_columns(table_name)
    }


def _ensure_refresh_status_schema(conn) -> None:
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS company_refresh_status (
                cd_cvm INTEGER PRIMARY KEY,
                company_name TEXT,
                source_scope TEXT NOT NULL DEFAULT 'local',
                last_attempt_at TEXT,
                last_success_at TEXT,
                last_status TEXT,
                last_error TEXT,
                last_start_year INTEGER,
                last_end_year INTEGER,
                last_rows_inserted INTEGER,
                updated_at TEXT,
                job_id TEXT,
                stage TEXT,
                queue_position INTEGER,
                progress_current INTEGER,
                progress_total INTEGER,
                progress_message TEXT,
                started_at TEXT,
                heartbeat_at TEXT,
                finished_at TEXT,
                read_model_updated_at TEXT
            )
            """
        )
    )

    columns = _get_table_columns(conn, "company_refresh_status")
    missing_columns = {
        "job_id": "TEXT",
        "stage": "TEXT",
        "queue_position": "INTEGER",
        "progress_current": "INTEGER",
        "progress_total": "INTEGER",
        "progress_message": "TEXT",
        "started_at": "TEXT",
        "heartbeat_at": "TEXT",
        "finished_at": "TEXT",
        "read_model_updated_at": "TEXT",
        # `ignored` flips a company out of the active Data Coverage view.
        # Additive non-null default — safe for existing rows.
        "ignored": "INTEGER NOT NULL DEFAULT 0",
        "ignored_at": "TEXT",
        "ignored_reason": "TEXT",
    }
    for name, ddl in missing_columns.items():
        if name not in columns:
            conn.execute(text(f"ALTER TABLE company_refresh_status ADD COLUMN {name} {ddl}"))

    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_crs_status
            ON company_refresh_status(last_status)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_crs_job_id
            ON company_refresh_status(job_id)
            """
        )
    )


def _ensure_refresh_jobs_schema(conn) -> None:
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS refresh_jobs (
                id TEXT PRIMARY KEY,
                cd_cvm INTEGER NOT NULL,
                company_name TEXT,
                source_scope TEXT NOT NULL DEFAULT 'on_demand',
                start_year INTEGER NOT NULL,
                end_year INTEGER NOT NULL,
                state TEXT NOT NULL,
                stage TEXT,
                requested_at TEXT NOT NULL,
                enqueue_sequence BIGINT NOT NULL DEFAULT 0,
                started_at TEXT,
                heartbeat_at TEXT,
                finished_at TEXT,
                attempt_count INTEGER NOT NULL DEFAULT 0,
                worker_id TEXT,
                error_message TEXT,
                progress_current INTEGER,
                progress_total INTEGER,
                progress_message TEXT,
                baseline_read_model_fingerprint TEXT,
                baseline_readable_years_count INTEGER,
                baseline_latest_readable_year INTEGER
            )
            """
        )
    )

    columns = _get_table_columns(conn, "refresh_jobs")
    missing_columns = {
        "company_name": "TEXT",
        "source_scope": "TEXT NOT NULL DEFAULT 'on_demand'",
        "stage": "TEXT",
        "enqueue_sequence": "BIGINT NOT NULL DEFAULT 0",
        "started_at": "TEXT",
        "heartbeat_at": "TEXT",
        "finished_at": "TEXT",
        "attempt_count": "INTEGER NOT NULL DEFAULT 0",
        "worker_id": "TEXT",
        "error_message": "TEXT",
        "progress_current": "INTEGER",
        "progress_total": "INTEGER",
        "progress_message": "TEXT",
        "baseline_read_model_fingerprint": "TEXT",
        "baseline_readable_years_count": "INTEGER",
        "baseline_latest_readable_year": "INTEGER",
    }
    for name, ddl in missing_columns.items():
        if name not in columns:
            conn.execute(text(f"ALTER TABLE refresh_jobs ADD COLUMN {name} {ddl}"))

    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS refresh_job_enqueue_counter (
                counter_key TEXT PRIMARY KEY,
                last_value BIGINT NOT NULL
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_refresh_jobs_state_requested_at
            ON refresh_jobs(state, requested_at)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_refresh_jobs_state_requested_at_sequence
            ON refresh_jobs(state, requested_at, enqueue_sequence, id)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_refresh_jobs_active_cd_cvm
            ON refresh_jobs(cd_cvm)
            WHERE state IN ('queued', 'running')
            """
        )
    )


def _baseline_excel_mapping_tables(conn) -> None:
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS excel_mapping_presets (
                preset_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT,
                origin TEXT NOT NULL,
                default_mapping_version TEXT NOT NULL,
                sector_tags TEXT NOT NULL DEFAULT '[]',
                notes TEXT,
                validation_status TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS excel_mapping_entries (
                preset_id TEXT NOT NULL,
                target_id TEXT NOT NULL,
                target_label TEXT NOT NULL,
                group_name TEXT NOT NULL,
                statement_type TEXT NOT NULL,
                display_order INTEGER NOT NULL,
                indent_level INTEGER NOT NULL DEFAULT 0,
                required INTEGER NOT NULL DEFAULT 0,
                operation TEXT NOT NULL,
                is_subtotal INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (preset_id, target_id)
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS excel_mapping_sources (
                preset_id TEXT NOT NULL,
                target_id TEXT NOT NULL,
                position INTEGER NOT NULL,
                statement_type TEXT NOT NULL,
                line_id_base TEXT NOT NULL,
                cd_conta TEXT,
                label_snapshot TEXT,
                sign INTEGER NOT NULL DEFAULT 1,
                PRIMARY KEY (preset_id, target_id, position)
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS excel_mapping_company_defaults (
                cd_cvm INTEGER PRIMARY KEY,
                preset_id TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_excel_mapping_presets_name
            ON excel_mapping_presets(name)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_excel_mapping_sources_line
            ON excel_mapping_sources(statement_type, line_id_base)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS excel_mapping_overrides (
                company_id INTEGER NOT NULL,
                target_id TEXT NOT NULL,
                period_label TEXT NOT NULL,
                source_code TEXT NOT NULL,
                source_desc TEXT,
                sign INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL,
                PRIMARY KEY (company_id, target_id, period_label)
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE TABLE IF NOT EXISTS excel_mapping_aliases (
                target_id TEXT NOT NULL,
                normalized_phrase TEXT NOT NULL,
                match_type TEXT NOT NULL,
                scope TEXT NOT NULL DEFAULT 'global',
                PRIMARY KEY (target_id, normalized_phrase)
            )
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_excel_mapping_overrides_company
            ON excel_mapping_overrides(company_id)
            """
        )
    )
    conn.execute(
        text(
            """
            CREATE INDEX IF NOT EXISTS idx_excel_mapping_aliases_target
            ON excel_mapping_aliases(target_id)
            """
        )
    )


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


_JOB_ACTIVE = "state IN ('queued', 'running')"
_DATA_UPDATE_STORE = (
    # SQLite cannot alter a CHECK, so data_update_runs is rebuilt with the same ids (financial_values and
    # qa_events keep their import_run_id). Its two migration-2 states take the job vocabulary.
    """CREATE TABLE data_update_runs_new (
        id                   INTEGER PRIMARY KEY,
        kind                 TEXT NOT NULL CHECK (kind IN ('company_import', 'company', 'data_update', 'retry', 'batch')),
        cd_cvm               INTEGER,
        mode                 TEXT CHECK (mode IN ('full', 'missing', 'outdated', 'failed')),
        source_scope         TEXT,
        start_year           INTEGER,
        end_year             INTEGER,
        state                TEXT NOT NULL CHECK (state IN (
            'queued', 'running', 'success', 'partial', 'error', 'cancelled', 'interrupted')),
        requested_at         TEXT NOT NULL,
        started_at           TEXT,
        finished_at          TEXT,
        updated_at           TEXT,
        error_message        TEXT,
        companies_total      INTEGER,
        companies_done       INTEGER,
        companies_failed     INTEGER,
        current_cd_cvm       INTEGER,
        stage                TEXT,
        progress_current     INTEGER,
        progress_total       INTEGER,
        companies_started_at TEXT
    ) STRICT""",
    """INSERT INTO data_update_runs_new (id, kind, source_scope, start_year, end_year, state, requested_at,
        started_at, finished_at, error_message, companies_total, companies_done)
    SELECT id, kind, source_scope, start_year, end_year,
        CASE state WHEN 'succeeded' THEN 'success' WHEN 'failed' THEN 'error' ELSE state END,
        requested_at, started_at, finished_at, error_message, companies_total, companies_done
    FROM data_update_runs""",
    "DROP TABLE data_update_runs",
    "ALTER TABLE data_update_runs_new RENAME TO data_update_runs",
    "CREATE INDEX idx_data_update_runs_kind ON data_update_runs (kind, requested_at)",
    # The worker queue: one company inside a run. The id gives FIFO order (was refresh_job_enqueue_counter).
    # cd_cvm has no foreign key here or below: catalog companies without a companies row are queued, failed
    # and ignored (a first import that fails rolls its companies row back).
    """CREATE TABLE data_update_jobs (
        id                              INTEGER PRIMARY KEY,
        run_id                          INTEGER NOT NULL REFERENCES data_update_runs (id) ON DELETE CASCADE,
        cd_cvm                          INTEGER NOT NULL,
        state                           TEXT NOT NULL CHECK (state IN (
            'queued', 'running', 'success', 'no_data', 'error', 'already_current')),
        stage                           TEXT,
        attempt_count                   INTEGER NOT NULL DEFAULT 0,
        worker_id                       TEXT,
        started_at                      TEXT,
        heartbeat_at                    TEXT,
        finished_at                     TEXT,
        error_message                   TEXT,
        progress_current                INTEGER,
        progress_total                  INTEGER,
        progress_message                TEXT,
        baseline_read_model_fingerprint TEXT,
        baseline_readable_years_count   INTEGER,
        baseline_latest_readable_year   INTEGER,
        UNIQUE (run_id, cd_cvm)
    ) STRICT""",
    f"CREATE UNIQUE INDEX idx_data_update_jobs_active_company ON data_update_jobs (cd_cvm) WHERE {_JOB_ACTIVE}",
    "CREATE INDEX idx_data_update_jobs_state ON data_update_jobs (state, id)",
    "CREATE INDEX idx_data_update_jobs_company ON data_update_jobs (cd_cvm, state)",  # the status view's lookup
    """CREATE TABLE data_update_run_log (
        run_id   INTEGER NOT NULL REFERENCES data_update_runs (id) ON DELETE CASCADE,
        position INTEGER NOT NULL,
        message  TEXT NOT NULL,
        PRIMARY KEY (run_id, position)
    ) STRICT, WITHOUT ROWID""",
    # Durable result per company; live progress is read from its run's job.
    """CREATE TABLE company_data_status (
        cd_cvm                INTEGER PRIMARY KEY,
        last_attempt_at       TEXT,
        last_success_at       TEXT,
        last_status           TEXT CHECK (last_status IN ('success', 'no_data', 'error')),
        last_error            TEXT,
        last_start_year       INTEGER,
        last_end_year         INTEGER,
        last_rows_inserted    INTEGER,
        read_model_updated_at TEXT,
        last_run_id           INTEGER REFERENCES data_update_runs (id),
        ignored               INTEGER NOT NULL DEFAULT 0 CHECK (ignored IN (0, 1)),
        ignored_at            TEXT,
        ignored_reason        TEXT,
        updated_at            TEXT NOT NULL
    ) STRICT""",
    # refresh_jobs rows rebuilt from the queue: same columns; the public job id is the run id.
    """CREATE VIEW compat_refresh_jobs AS
    SELECT
        CAST(j.run_id AS TEXT) AS id,
        j.cd_cvm AS cd_cvm,
        (SELECT company_name FROM companies WHERE cd_cvm = j.cd_cvm) AS company_name,
        r.source_scope AS source_scope,
        r.start_year AS start_year,
        r.end_year AS end_year,
        j.state AS state,
        j.stage AS stage,
        r.requested_at AS requested_at,
        j.id AS enqueue_sequence,
        j.started_at AS started_at,
        j.heartbeat_at AS heartbeat_at,
        j.finished_at AS finished_at,
        j.attempt_count AS attempt_count,
        j.worker_id AS worker_id,
        j.error_message AS error_message,
        j.progress_current AS progress_current,
        j.progress_total AS progress_total,
        j.progress_message AS progress_message,
        j.baseline_read_model_fingerprint AS baseline_read_model_fingerprint,
        j.baseline_readable_years_count AS baseline_readable_years_count,
        j.baseline_latest_readable_year AS baseline_latest_readable_year
    FROM data_update_jobs j
    JOIN data_update_runs r ON r.id = j.run_id
    WHERE j.state <> 'already_current'""",
    # company_refresh_status rows: the durable result, with the live columns of the company's running job,
    # else of its last run's job (none for a batch run: those columns are null, as the batch writer left them).
    # A queued job shows while it is the company's last run: a later batch result hides it until claimed,
    # as when the job was copied into company_refresh_status.
    f"""CREATE VIEW compat_company_refresh_status AS
    SELECT
        s.cd_cvm AS cd_cvm,
        COALESCE((SELECT company_name FROM companies WHERE cd_cvm = s.cd_cvm), CAST(s.cd_cvm AS TEXT)) AS company_name,
        CASE WHEN r.kind = 'company' THEN r.source_scope ELSE 'local' END AS source_scope,
        CASE WHEN j.{_JOB_ACTIVE} THEN r.requested_at ELSE s.last_attempt_at END AS last_attempt_at,
        s.last_success_at AS last_success_at,
        CASE WHEN j.{_JOB_ACTIVE} THEN j.state ELSE s.last_status END AS last_status,
        CASE WHEN j.{_JOB_ACTIVE} THEN NULL ELSE s.last_error END AS last_error,
        CASE WHEN j.{_JOB_ACTIVE} THEN r.start_year ELSE s.last_start_year END AS last_start_year,
        CASE WHEN j.{_JOB_ACTIVE} THEN r.end_year ELSE s.last_end_year END AS last_end_year,
        s.last_rows_inserted AS last_rows_inserted,
        s.updated_at AS updated_at,
        CASE WHEN j.state <> 'already_current' THEN CAST(j.run_id AS TEXT) END AS job_id,
        j.stage AS stage,
        CASE WHEN j.state = 'queued' THEN
            (SELECT COUNT(*) FROM data_update_jobs q WHERE q.state = 'queued' AND q.id < j.id) END AS queue_position,
        j.progress_current AS progress_current,
        j.progress_total AS progress_total,
        j.progress_message AS progress_message,
        j.started_at AS started_at,
        j.heartbeat_at AS heartbeat_at,
        CASE WHEN j.id IS NULL THEN s.last_attempt_at ELSE j.finished_at END AS finished_at,
        s.read_model_updated_at AS read_model_updated_at,
        s.ignored AS ignored,
        s.ignored_at AS ignored_at,
        s.ignored_reason AS ignored_reason
    FROM company_data_status s
    LEFT JOIN data_update_runs r ON r.id = COALESCE(
        (SELECT a.run_id FROM data_update_jobs a WHERE a.cd_cvm = s.cd_cvm AND a.state = 'running'), s.last_run_id)
    LEFT JOIN data_update_jobs j ON j.run_id = r.id AND j.cd_cvm = s.cd_cvm""",
)


def _data_update_store(conn) -> None:
    """Version 4: one store for data update runs, jobs and per-company status (#726).

    Additive for the current schema: ``refresh_jobs`` and ``company_refresh_status``
    are untouched. Rebuilds ``data_update_runs`` (dev-flag rows only) with wider
    CHECKs; ``migrate_schema`` runs it with foreign keys off and checks them after.
    Only the dev-flagged job store writes these tables.
    """
    for ddl in _DATA_UPDATE_STORE:
        conn.exec_driver_sql(ddl)


# The Excel mapping tables (analyst work) in their ADR 0012 shape: STRICT, declared keys, overrides keyed by
# cd_cvm with the period label split (a null year and period is GLOBAL: every period). Aliases and overrides
# name a model target that may exist only in code (the system default mapping), so target_id has no key.
_EXCEL_MAPPING_DDL = (
    """CREATE TABLE excel_mapping_presets (
        preset_id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        description TEXT,
        origin TEXT NOT NULL,
        default_mapping_version TEXT NOT NULL,
        sector_tags TEXT NOT NULL DEFAULT '[]',
        notes TEXT,
        validation_status TEXT,
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    ) STRICT""",
    """CREATE TABLE excel_mapping_entries (
        preset_id TEXT NOT NULL REFERENCES excel_mapping_presets (preset_id) ON DELETE CASCADE,
        target_id TEXT NOT NULL,
        target_label TEXT NOT NULL,
        group_name TEXT NOT NULL,
        statement_type TEXT NOT NULL,
        display_order INTEGER NOT NULL,
        indent_level INTEGER NOT NULL DEFAULT 0,
        required INTEGER NOT NULL DEFAULT 0 CHECK (required IN (0, 1)),
        operation TEXT NOT NULL,
        is_subtotal INTEGER NOT NULL DEFAULT 0 CHECK (is_subtotal IN (0, 1)),
        PRIMARY KEY (preset_id, target_id)
    ) STRICT""",
    """CREATE TABLE excel_mapping_sources (
        preset_id TEXT NOT NULL,
        target_id TEXT NOT NULL,
        position INTEGER NOT NULL,
        statement_type TEXT NOT NULL,
        line_id_base TEXT NOT NULL,
        cd_conta TEXT,
        label_snapshot TEXT,
        sign INTEGER NOT NULL DEFAULT 1 CHECK (sign IN (-1, 1)),
        PRIMARY KEY (preset_id, target_id, position),
        FOREIGN KEY (preset_id, target_id)
            REFERENCES excel_mapping_entries (preset_id, target_id) ON DELETE CASCADE
    ) STRICT""",
    """CREATE TABLE excel_mapping_company_defaults (
        cd_cvm INTEGER PRIMARY KEY REFERENCES companies (cd_cvm),
        preset_id TEXT NOT NULL REFERENCES excel_mapping_presets (preset_id),
        updated_at TEXT NOT NULL
    ) STRICT""",
    """CREATE TABLE excel_mapping_aliases (
        target_id TEXT NOT NULL,
        normalized_phrase TEXT NOT NULL,
        match_type TEXT NOT NULL,
        scope TEXT NOT NULL DEFAULT 'global',
        PRIMARY KEY (target_id, normalized_phrase)
    ) STRICT""",
    """CREATE TABLE excel_mapping_overrides (
        cd_cvm INTEGER NOT NULL REFERENCES companies (cd_cvm),
        target_id TEXT NOT NULL,
        fiscal_year INTEGER,
        period TEXT CHECK (period IN ('Q1', 'Q2', 'Q3', 'Q4', 'FY')),
        source_code TEXT NOT NULL,
        source_desc TEXT,
        sign INTEGER NOT NULL DEFAULT 1,
        updated_at TEXT NOT NULL,
        CHECK ((fiscal_year IS NULL) = (period IS NULL))
    ) STRICT""",
    # One override per company, target and period; STRICT keys cannot hold the null of GLOBAL.
    """CREATE UNIQUE INDEX idx_excel_mapping_overrides_company
        ON excel_mapping_overrides (cd_cvm, target_id, ifnull(fiscal_year, 0), ifnull(period, ''))""",
    "CREATE INDEX idx_excel_mapping_presets_name ON excel_mapping_presets (name)",
    "CREATE INDEX idx_excel_mapping_sources_line ON excel_mapping_sources (statement_type, line_id_base)",
    "CREATE INDEX idx_excel_mapping_aliases_target ON excel_mapping_aliases (target_id)",
)
_OLD_MAPPING_INDEXES = ("idx_excel_mapping_presets_name", "idx_excel_mapping_sources_line",
                        "idx_excel_mapping_overrides_company", "idx_excel_mapping_aliases_target")
# Replaced by financial_values, source_observations and qa_events (#723), and by data_update_jobs and
# company_data_status (#726). The compat_* views of migrations 3 and 4 stay: readers use them.
_OLD_TABLES = ("financial_reports", "qa_logs", "financial_source_observations", "financial_value_lineage",
               "refresh_jobs", "refresh_job_enqueue_counter", "company_refresh_status")
# The analyst's ignore flags are the only analyst work in the dropped tables; an ignore flag already in
# company_data_status (set by the new store) is kept as it is.
_IGNORED_FROM_OLD_STATUS = """
    INSERT INTO company_data_status (cd_cvm, ignored, ignored_at, ignored_reason, updated_at)
    SELECT cd_cvm, 1, ignored_at, ignored_reason, COALESCE(updated_at, ignored_at, :now)
    FROM company_refresh_status
    WHERE ignored = 1 AND cd_cvm NOT IN (SELECT cd_cvm FROM company_data_status WHERE ignored = 1)
    ON CONFLICT(cd_cvm) DO UPDATE SET
        ignored = 1, ignored_at = excluded.ignored_at, ignored_reason = excluded.ignored_reason
"""


def _cutover(conn) -> None:
    """Version 5: the new schema is the only one (#728).

    Drops the old financial and job tables and gives the Excel mapping tables their ADR 0012 shape. The
    analyst work they hold is kept: every mapping row (``copy_excel_mappings``, which raises for a row the
    new tables cannot hold, so the migration rolls back) and the ignore flags. ``migrate_schema`` never
    applies it to a legacy database (``is_legacy_database``): the upgrade copies that one into a new file.
    """
    conn.execute(text(_IGNORED_FROM_OLD_STATUS), {"now": datetime.now(timezone.utc).replace(microsecond=0).isoformat()})
    for index in _OLD_MAPPING_INDEXES:
        conn.exec_driver_sql(f"DROP INDEX IF EXISTS {index}")
    for table in EXCEL_MAPPING_TABLES:
        conn.exec_driver_sql(f"ALTER TABLE {table} RENAME TO old_{table}")
    for ddl in _EXCEL_MAPPING_DDL:
        conn.exec_driver_sql(ddl)
    copy_excel_mappings(conn, "old_{}")
    for table in (*(f"old_{table}" for table in EXCEL_MAPPING_TABLES), *_OLD_TABLES):
        conn.exec_driver_sql(f"DROP TABLE {table}")


MIGRATIONS = (
    (1, "baseline", _baseline),
    (2, "financial_tables", _financial_tables),
    (3, "read_views", _read_views),
    (4, "data_update_store", _data_update_store),
    (5, "cutover", _cutover),
)
LATEST_VERSION = MIGRATIONS[-1][0]
# Versions that rebuild a table other tables reference: SQLite would delete the children's parent
# rows on DROP TABLE, so they run with foreign keys off and these child tables are checked after.
_REBUILT_PARENTS = {4: ("financial_values", "qa_events")}
# Versions that drop the old financial tables: never applied to a legacy database (ADR 0012 upgrade path).
_DROPS_OLD_TABLES = {5}


def is_legacy_database(conn) -> bool:
    """Financial data is only in the old tables, so it must be downloaded again into the new ones.

    Reads only table names and two ``EXISTS``, on any schema version.
    """
    tables = {row[0] for row in conn.exec_driver_sql("SELECT name FROM sqlite_master WHERE type = 'table'")}
    if "financial_reports" not in tables:
        return False
    old = conn.exec_driver_sql("SELECT EXISTS (SELECT 1 FROM financial_reports)").scalar()
    new = "financial_values" in tables and conn.exec_driver_sql(
        "SELECT EXISTS (SELECT 1 FROM financial_values)").scalar()
    return bool(old) and not new


def schema_version(conn) -> int:
    """Applied schema version; raises SchemaVersionError when it is newer than this app."""
    version = int(conn.exec_driver_sql("PRAGMA user_version").scalar() or 0)
    if version > LATEST_VERSION:
        raise SchemaVersionError(
            f"cvm_financials.db schema version {version} is newer than this app supports "
            f"({LATEST_VERSION}); install the newer CVMAnalytics. The database was not changed."
        )
    return version


@contextmanager
def _transaction(conn, *, foreign_keys: bool):
    """One transaction on ``conn``; ``foreign_keys=False`` turns enforcement off around it (a no-op inside one)."""
    if foreign_keys:
        with conn.begin():
            yield
        return
    conn.exec_driver_sql("PRAGMA foreign_keys = OFF")
    conn.commit()
    try:
        with conn.begin():
            yield
    finally:
        conn.exec_driver_sql("PRAGMA foreign_keys = ON")
        conn.commit()


def migrate_schema(engine: Engine) -> None:
    """Apply pending migrations in order, each in its own transaction.

    A legacy database (``is_legacy_database``) stops before the version that drops the old tables: the
    additive versions apply, its data stays, and the app states the upgrade (``legacy_upgrade.py``).
    """
    with engine.connect() as conn:
        if schema_version(conn) == LATEST_VERSION:
            return
    for version, name, apply in MIGRATIONS:
        with engine.connect() as conn, _transaction(conn, foreign_keys=version not in _REBUILT_PARENTS):
            # pysqlite opens no transaction before DDL, so each statement would commit alone.
            # IMMEDIATE takes the write lock first: two starting processes cannot both apply a version.
            conn.exec_driver_sql("BEGIN IMMEDIATE")
            if schema_version(conn) >= version:
                continue
            if version in _DROPS_OLD_TABLES and is_legacy_database(conn):
                # Same transaction as the drop would be: the file keeps every row until the analyst upgrades it.
                return
            conn.exec_driver_sql(
                "CREATE TABLE IF NOT EXISTS schema_migrations "
                "(version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
            )
            apply(conn)
            for child in _REBUILT_PARENTS.get(version, ()):
                if conn.exec_driver_sql(f"PRAGMA foreign_key_check({child})").first() is not None:
                    raise RuntimeError(f"migration {version} ({name}) left {child} rows without their parent")
            conn.execute(
                text("INSERT INTO schema_migrations (version, name, applied_at) VALUES (:version, :name, :applied_at)"),
                {"version": version, "name": name,
                 "applied_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat()},
            )
            conn.exec_driver_sql(f"PRAGMA user_version = {int(version)}")
