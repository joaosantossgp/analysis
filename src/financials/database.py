import os
import re
import math
import time
import logging
import json
from datetime import datetime, timezone
import pandas as pd
from sqlalchemy import inspect, text, Engine
from sqlalchemy.exc import OperationalError

from src.companies.gics_manual_mapping import resolve_gics_classification
from src.energy_kpi.schema import get_energy_kpi_engine
from src.financials.financial_tables import new_tables_enabled, record_failed_import, write_financial_tables
from src.financials.marts import mark_financial_marts_stale
from src.financials.migrations import migrate_schema
from src.platform.db import create_sqlite_engine

logger = logging.getLogger(__name__)

SQLITE_WRITE_MAX_RETRIES = 3


def init_db_tables(engine: Engine) -> None:
    """Bring the database to the latest schema version, then backfill company metadata.

    Safe to call multiple times. Used by CVMDatabase on init and by app and API
    startup. Raises SchemaVersionError for a database newer than this app.
    """
    migrate_schema(engine)
    logger.info("init_db_tables completed")
    _backfill_companies_metadata(engine)


def init_entity_registry_schema(engine: Engine) -> None:
    """Explicitly create the registry foundation for a fresh or sandbox database.

    This is intentionally not called by ordinary financial-database startup.
    Installed-database migration, legacy backfill, and cutover require the
    separately approved catalog/copy/swap runner.
    """
    from src.companies.entity_registry_schema import ensure_entity_registry_schema

    ensure_entity_registry_schema(engine)


def _backfill_companies_metadata(engine: Engine) -> None:
    """Idempotently backfills missing CNPJ or ticker_b3 values for existing companies in the database locally.

    Accepts a SQLAlchemy Engine or compatible connection object.
    """
    try:
        # Check if companies table exists and has rows with NULL cnpj or ticker_b3
        with engine.connect() as conn:
            inspector = inspect(conn)
            if not inspector.has_table("companies"):
                return
            
            rows = conn.execute(
                text("SELECT cd_cvm, cnpj, ticker_b3 FROM companies")
            ).fetchall()
            
        if not rows:
            return
            
        logger.info("Running automatic local metadata backfill for %d companies...", len(rows))
        from src.companies.identity import CompanyIdentityResolver
        from src.companies.cnpj import validate_cnpj
        
        resolver = CompanyIdentityResolver()
        updates_list = []
        
        for row in rows:
            cd_cvm = row[0]
            cnpj = row[1]
            ticker_b3 = row[2]
            
            updates = {}
            if cnpj:
                cleaned_cnpj = "".join(c for c in str(cnpj) if c.isdigit())
                if cleaned_cnpj != cnpj and validate_cnpj(cleaned_cnpj):
                    updates["cnpj"] = cleaned_cnpj
            else:
                identity = resolver.resolve(int(cd_cvm))
                if identity and identity.cnpj:
                    updates["cnpj"] = identity.cnpj

            if not ticker_b3:
                identity = resolver.resolve(int(cd_cvm))
                raw_ticker = identity.ticker_b3 if identity else None
                if raw_ticker:
                    clean_ticker = raw_ticker.strip().upper()
                    if clean_ticker.endswith(".SA"):
                        clean_ticker = clean_ticker[:-3]
                    updates["ticker_b3"] = clean_ticker
            
            if updates:
                updates_list.append((cd_cvm, updates))
        
        if updates_list:
            with engine.begin() as conn:
                for cd_cvm, updates in updates_list:
                    set_clause = ", ".join([f"{k} = :{k}" for k in updates.keys()])
                    updates["cd_cvm"] = cd_cvm
                    conn.execute(
                        text(f"UPDATE companies SET {set_clause} WHERE cd_cvm = :cd_cvm"),
                        updates
                    )
            logger.info("Local metadata backfill completed. Normalized/Updated %d companies.", len(updates_list))
    except Exception as exc:
        logger.debug("Bypassing local metadata backfill (inspection not supported or other database constraint): %s", exc)



SQLITE_WRITE_BACKOFF_SECONDS = 0.6
DEFAULT_TO_SQL_CHUNKSIZE = 2000
SQLITE_SAFE_MAX_VARIABLES = 900


class CVMDatabase:
    """Manages the database for CVM financial reports.

    SQLite only. ``DATABASE_URL`` may point at another SQLite file (#682).
    """

    def __init__(self, db_path="data/db/cvm_financials.db"):
        self._engine = self._build_engine(db_path)
        self._init_db()

    @staticmethod
    def _build_engine(db_path: str) -> Engine:
        url = os.getenv("DATABASE_URL", "")
        if not url:
            abs_path = os.path.abspath(db_path)
            os.makedirs(os.path.dirname(abs_path), exist_ok=True)
            url = f"sqlite:///{abs_path}"
        return create_sqlite_engine(url)

    def _init_db(self):
        """Applies pending schema migrations."""
        init_db_tables(self._engine)

    def _upsert_company_metadata(self, conn, company_name: str, cvm_code: int,
                                 company_type: str, setor_cvm: str | None = None,
                                 ticker_b3: str | None = None,
                                 cnpj: str | None = None) -> None:
        """Persiste metadados na tabela companies (se existir). Idempotente."""
        updated_at = datetime.utcnow().replace(microsecond=0).isoformat()

        if ticker_b3 and ticker_b3.endswith(".SA"):
            ticker_b3 = ticker_b3[:-3]

        # Resolve ticker_b3 and cnpj if not provided
        if not ticker_b3 or not cnpj:
            resolver = getattr(self, "_identity_resolver", None)
            if resolver is None:
                from src.companies.identity import CompanyIdentityResolver
                resolver = CompanyIdentityResolver()
                self._identity_resolver = resolver
            identity = resolver.resolve(int(cvm_code))
            if identity:
                if not ticker_b3 and identity.ticker_b3:
                    ticker_b3 = identity.ticker_b3
                    if ticker_b3.endswith(".SA"):
                        ticker_b3 = ticker_b3[:-3]
                if not cnpj and identity.cnpj:
                    cnpj = identity.cnpj

        if cnpj:
            from src.companies.cnpj import validate_cnpj
            if validate_cnpj(cnpj):
                cnpj = "".join(c for c in str(cnpj) if c.isdigit())
            else:
                cnpj = None

        gics = resolve_gics_classification(
            sector_name=setor_cvm,
            setor_cvm=setor_cvm,
        )
        params = {
            "cd": int(cvm_code),
            "name": company_name,
            "ctype": company_type or "comercial",
            "setor": setor_cvm,
            "ticker": ticker_b3,
            "cnpj": cnpj,
            "updated_at": updated_at,
            "gics_sector": gics.gics_sector if gics else None,
            "gics_sector_slug": gics.gics_sector_slug if gics else None,
            "gics_industry_group": gics.gics_industry_group if gics else None,
            "gics_industry": gics.gics_industry if gics else None,
            "gics_sub_industry": gics.gics_sub_industry if gics else None,
        }

        conn.execute(text("""
            INSERT INTO companies
                (
                    cd_cvm, company_name, company_type, setor_cvm, ticker_b3, cnpj,
                    gics_sector, gics_sector_slug, gics_industry_group,
                    gics_industry, gics_sub_industry, updated_at
                )
            SELECT
                :cd, :name, :ctype, :setor, :ticker, :cnpj,
                :gics_sector, :gics_sector_slug, :gics_industry_group,
                :gics_industry, :gics_sub_industry, :updated_at
            WHERE NOT EXISTS (
                SELECT 1 FROM companies WHERE cd_cvm = :cd
            )
        """), params)
        conn.execute(text("""
            UPDATE companies
            SET company_name = :name,
                company_type = :ctype,
                setor_cvm    = COALESCE(:setor, setor_cvm),
                ticker_b3    = COALESCE(:ticker, ticker_b3),
                cnpj         = COALESCE(:cnpj, cnpj),
                gics_sector  = COALESCE(:gics_sector, gics_sector),
                gics_sector_slug = COALESCE(:gics_sector_slug, gics_sector_slug),
                gics_industry_group = COALESCE(:gics_industry_group, gics_industry_group),
                gics_industry = COALESCE(:gics_industry, gics_industry),
                gics_sub_industry = COALESCE(:gics_sub_industry, gics_sub_industry),
                updated_at   = :updated_at
            WHERE cd_cvm = :cd
        """), params)
        # The curated classification is canonical once loaded; it overrides any label written above.
        from src.companies.classification import materialize_company
        materialize_company(conn, int(cvm_code))

    def _to_sql_with_retry(self, table_name: str, df: pd.DataFrame, conn) -> None:
        """Retry writes for transient SQLite lock errors without masking final failures."""
        if isinstance(df, pd.DataFrame):
            self._bulk_insert_with_retry(table_name, df, conn)
            return
        max_retries = SQLITE_WRITE_MAX_RETRIES
        chunksize = self._resolve_to_sql_chunksize(df)
        attempt = 0
        while True:
            attempt += 1
            try:
                df.to_sql(
                    table_name,
                    conn,
                    if_exists='append',
                    index=False,
                    method='multi',
                    chunksize=chunksize,
                )
                return
            except OperationalError as exc:
                if attempt >= max_retries:
                    raise
                sleep_s = SQLITE_WRITE_BACKOFF_SECONDS * attempt
                logger.warning(
                    "Transient DB write failure for table=%s attempt=%s/%s error=%s",
                    table_name,
                    attempt,
                    max_retries,
                    exc,
                )
                time.sleep(sleep_s)

    @staticmethod
    def _clean_db_scalar(value):
        if value is None or value is pd.NA or value is pd.NaT:
            return None
        if isinstance(value, float):
            return None if math.isnan(value) else value
        if isinstance(value, (str, int, bool)):
            return value
        return None if pd.isna(value) else value

    def _bulk_insert_with_retry(self, table_name: str, df: pd.DataFrame, conn) -> None:
        """Insert DataFrame rows via one parameterized executemany (avoids pandas multi-row SQL compilation)."""
        if df.empty:
            return
        cols = list(df.columns)
        quoted_cols = ", ".join(f'"{col}"' for col in cols)
        placeholders = ", ".join(f":c{idx}" for idx in range(len(cols)))
        stmt = text(f"INSERT INTO {table_name} ({quoted_cols}) VALUES ({placeholders})")
        col_keys = [f"c{idx}" for idx in range(len(cols))]
        col_lists = [df[col].tolist() for col in cols]
        clean = self._clean_db_scalar
        records = [
            {k: clean(v) for k, v in zip(col_keys, row_vals)}
            for row_vals in zip(*col_lists)
        ]

        max_retries = SQLITE_WRITE_MAX_RETRIES
        attempt = 0
        while True:
            attempt += 1
            try:
                conn.execute(stmt, records)
                return
            except OperationalError as exc:
                if attempt >= max_retries:
                    raise
                sleep_s = SQLITE_WRITE_BACKOFF_SECONDS * attempt
                logger.warning(
                    "Transient DB write failure for table=%s attempt=%s/%s error=%s",
                    table_name,
                    attempt,
                    max_retries,
                    exc,
                )
                time.sleep(sleep_s)

    def _resolve_to_sql_chunksize(self, df: pd.DataFrame) -> int:
        """Keep SQLite inserts below the engine parameter limit for multi-row writes."""
        column_count = max(1, len(getattr(df, "columns", [])))
        safe_chunksize = SQLITE_SAFE_MAX_VARIABLES // column_count
        return max(1, min(DEFAULT_TO_SQL_CHUNKSIZE, safe_chunksize))

    @staticmethod
    def _qa_year(period):
        label = str(period or '')
        if re.fullmatch(r'\d{4}', label):
            return int(label)
        if re.fullmatch(r'[1-4]Q\d{2}', label):
            return 2000 + int(label[2:])
        return None

    @staticmethod
    def _import_scopes(processed_reports: dict) -> set[tuple[str, int]]:
        """The (statement, year) pairs an import replaces."""
        scopes = set()
        for statement, frame in processed_reports.items():
            if frame is None:
                continue
            for col in frame.columns:
                label = str(col)
                if re.fullmatch(r"\d{4}", label):
                    scopes.add((statement, int(label)))
                elif re.fullmatch(r"[1-4]Q\d{2}", label):
                    scopes.add((statement, 2000 + int(label[2:])))
        return scopes

    def insert_company_data(self, company_name: str, cvm_code: int, company_type: str,
                            processed_reports: dict, qa_logs: list, *metadata, **named_metadata):
        """
        Melts wide dataframes into long format and inserts them into the database.
        Replace only imported statement-years, preserving source observations.
        Financial rows, lineage and QA are committed in one transaction.
        With the dev flag on, the ADR 0012 tables are written in the same transaction;
        ``source_files`` then maps each CSV member to its ZIP provenance, and an import
        that rolls back is recorded as an ``error`` run (#726).
        """
        try:
            return self._insert_company_data(company_name, cvm_code, company_type, processed_reports, qa_logs,
                                             *metadata, **named_metadata)
        except Exception as exc:
            if new_tables_enabled():
                try:
                    record_failed_import(self._engine, int(cvm_code), sorted(self._import_scopes(processed_reports)),
                                         exc)
                except Exception:  # never hide the import's own error
                    logger.exception("could not record the failed import of cd_cvm=%s", cvm_code)
            raise

    def _insert_company_data(self, company_name: str, cvm_code: int, company_type: str,
                             processed_reports: dict, qa_logs: list,
                             setor_cvm: str | None = None,
                             ticker_b3: str | None = None,
                             cnpj: str | None = None,
                             source_files: dict | None = None):
        with self._engine.begin() as conn:
            # 0. Persistir metadados na tabela companies
            # Nested transaction so a metadata failure doesn't abort the main data writes.
            try:
                with conn.begin_nested():
                    self._upsert_company_metadata(
                        conn, company_name, cvm_code, company_type, setor_cvm, ticker_b3, cnpj
                    )
            except Exception as exc:
                logger.warning(
                    "Non-fatal company metadata upsert failure "
                    "(table may not exist or schema may differ): cd_cvm=%s company_name=%r error_type=%s error=%s",
                    cvm_code,
                    company_name,
                    exc.__class__.__name__,
                    exc,
                )

            # Scope replacements to explicitly imported statement-years.
            scopes = self._import_scopes(processed_reports)
            for statement, year in scopes:
                params = {"cvm": int(cvm_code), "stmt": statement, "year": year}
                for table in ("financial_reports", "qa_logs"):
                    conn.execute(text(f'DELETE FROM {table} WHERE "CD_CVM" = :cvm '
                                      'AND "STATEMENT_TYPE" = :stmt AND "REPORT_YEAR" = :year'), params)
                conn.execute(text('DELETE FROM financial_value_lineage WHERE cd_cvm = :cvm '
                                  'AND statement_type = :stmt AND report_year = :year'), params)
            # The marts no longer match once this commits; the data update rebuilds them at its end (#724).
            mark_financial_marts_stale(conn)
            imported_at = datetime.now(timezone.utc).isoformat()
            observation_rows, lineage_rows = [], []
            for statement, frame in processed_reports.items():
                if frame is None:
                    continue
                for observation in frame.attrs.get('source_observations', []):
                    end = observation.get('DT_FIM_EXERC') or observation.get('DT_REFER') or ''
                    year = int(str(end)[:4]) if str(end)[:4].isdigit() else None
                    observation_rows.append(dict(
                        id=observation['observation_id'], cvm=int(cvm_code), stmt=statement, year=year,
                        payload=json.dumps(observation, ensure_ascii=False, default=str, allow_nan=False),
                        imported=imported_at))
                for cell in frame.attrs.get('value_lineage', []):
                    lineage_rows.append(dict(cvm=int(cvm_code), stmt=statement, year=cell['year'], period=cell['period'],
                                             line=cell['line_id_base'], payload=json.dumps(cell, ensure_ascii=False)))
            # One executemany per table instead of one statement per row (#585).
            if observation_rows:
                conn.execute(text('''
                    INSERT INTO financial_source_observations
                    (observation_id, cd_cvm, statement_type, report_year, payload_json, imported_at)
                    VALUES (:id, :cvm, :stmt, :year, :payload, :imported)
                    ON CONFLICT (observation_id) DO NOTHING
                '''), observation_rows)
            if lineage_rows:
                conn.execute(text('''
                    INSERT INTO financial_value_lineage
                    (cd_cvm, statement_type, report_year, period_label, line_id_base, payload_json)
                    VALUES (:cvm, :stmt, :year, :period, :line, :payload)
                '''), lineage_rows)

            # 2. Insert QA Logs
            if qa_logs:
                df_qa = pd.DataFrame(qa_logs)
                df_qa['COMPANY_NAME'] = company_name
                df_qa['CD_CVM'] = int(cvm_code)
                df_qa['REPORT_YEAR'] = [event.get('year') or self._qa_year(event.get('period')) for event in qa_logs]
                df_qa['DETAILS_JSON'] = [json.dumps(event, ensure_ascii=False, default=str, allow_nan=False) for event in qa_logs]

                col_map = {
                    'type': 'ERROR_TYPE',
                    'statement': 'STATEMENT_TYPE',
                    'period': 'PERIOD',
                    'line_id_base': 'LINE_ID_BASE',
                    'cd_conta': 'CD_CONTA',
                    'description': 'DESCRIPTION',
                    'action': 'ACTION',
                }

                db_cols = {k: v for k, v in col_map.items() if k in df_qa.columns}
                if db_cols:
                    df_qa = df_qa.rename(columns=db_cols)
                    db_schema_cols = [
                        'COMPANY_NAME', 'CD_CVM', 'ERROR_TYPE', 'STATEMENT_TYPE',
                        'PERIOD', 'LINE_ID_BASE', 'CD_CONTA', 'DESCRIPTION', 'ACTION', 'REPORT_YEAR', 'DETAILS_JSON',
                    ]
                    df_to_insert = df_qa[[c for c in db_schema_cols if c in df_qa.columns]]
                    self._to_sql_with_retry('qa_logs', df_to_insert, conn)

            # 2b. Dev flag (#723): ADR 0012 tables beside the current ones; nothing reads them yet.
            if new_tables_enabled():
                write_financial_tables(conn, int(cvm_code), processed_reports, qa_logs or [], scopes=sorted(scopes),
                                       source_files=source_files or {}, imported_at=imported_at)

            # 3. Melt and Insert Financial Reports
            all_long_dfs = []

            for statement_type, df_wide in processed_reports.items():
                if df_wide.empty:
                    continue

                metadata_cols = [
                    'LINE_ID_BASE', 'CD_CONTA', 'DS_CONTA', 'DS_CONTA_norm',
                    'QA_CONFLICT', 'STANDARD_NAME', 'COMPANY_TYPE',
                ]
                id_vars    = [c for c in metadata_cols if c in df_wide.columns]
                value_vars = []
                for c in df_wide.columns:
                    if c in id_vars:
                        continue
                    col = str(c)
                    if col.isdigit() and len(col) == 4:
                        value_vars.append(c)
                        continue
                    if re.match(r'^\dQ(\d{2})$', col):
                        value_vars.append(c)

                if not value_vars:
                    continue

                # Audit attrs are persisted above; detach around melt so pandas does not deep-copy them.
                value_lineage = df_wide.attrs.get('value_lineage')
                saved_attrs = dict(df_wide.attrs)
                df_wide.attrs.clear()
                try:
                    df_long = pd.DataFrame(df_wide, copy=True).melt(
                        id_vars=id_vars,
                        value_vars=value_vars,
                        var_name='PERIOD_LABEL',
                        value_name='VL_CONTA',
                    )
                finally:
                    df_wide.attrs.update(saved_attrs)
                if not value_lineage:
                    df_long = df_long.dropna(subset=['VL_CONTA'])

                if df_long.empty:
                    continue

                df_long['COMPANY_NAME']   = company_name
                df_long['CD_CVM']         = int(cvm_code)
                df_long['COMPANY_TYPE']   = company_type
                df_long['STATEMENT_TYPE'] = statement_type

                                # Vectorized extract_year
                df_long['REPORT_YEAR'] = None
                labels = df_long['PERIOD_LABEL'].astype(str)
                # Annual: 2024
                mask_ann = labels.str.match(r'^\d{4}$')
                df_long.loc[mask_ann, 'REPORT_YEAR'] = labels[mask_ann].astype(int)
                # Quarterly: 1Q24
                mask_qtr = labels.str.match(r'^\dQ(\d{2})$')
                if mask_qtr.any():
                    yy = labels[mask_qtr].str.extract(r'\dQ(\d{2})')[0].astype(int)
                    df_long.loc[mask_qtr, 'REPORT_YEAR'] = 2000 + yy

                if 'CD_CONTA' not in df_long.columns:
                    df_long['CD_CONTA'] = None
                if 'STANDARD_NAME' not in df_long.columns:
                    df_long['STANDARD_NAME'] = None
                if 'QA_CONFLICT' not in df_long.columns:
                    df_long['QA_CONFLICT'] = False

                cells = {(cell['line_id_base'], cell['period']): cell for cell in df_wide.attrs.get('value_lineage', [])}
                if cells:
                    df_long['QA_CONFLICT'] = [cells.get((row.LINE_ID_BASE, row.PERIOD_LABEL), {}).get('status', 'unavailable') not in {'reported', 'calculated'} for row in df_long.itertuples()]
                    df_long['DS_CONTA'] = [cells.get((row.LINE_ID_BASE, row.PERIOD_LABEL), {}).get('description', row.DS_CONTA) for row in df_long.itertuples()]

                final_cols = [
                    'COMPANY_NAME', 'CD_CVM', 'COMPANY_TYPE', 'STATEMENT_TYPE',
                    'REPORT_YEAR', 'PERIOD_LABEL', 'LINE_ID_BASE', 'CD_CONTA',
                    'DS_CONTA', 'STANDARD_NAME', 'QA_CONFLICT', 'VL_CONTA',
                ]
                all_long_dfs.append(df_long[final_cols])

            if all_long_dfs:
                final_df = pd.concat(all_long_dfs, ignore_index=True)
                unique_key_cols = ["CD_CVM", "STATEMENT_TYPE", "PERIOD_LABEL", "LINE_ID_BASE"]
                before_dedupe = len(final_df)
                final_df = final_df.drop_duplicates(subset=unique_key_cols, keep="last").reset_index(drop=True)
                removed = before_dedupe - len(final_df)
                if removed > 0:
                    logger.warning(
                        "Deduplicated %s financial_reports rows before insert "
                        "for cd_cvm=%s company_name=%r",
                        removed,
                        cvm_code,
                        company_name,
                    )
                self._to_sql_with_retry('financial_reports', final_df, conn)
                return len(final_df)

            return 0


def init_energy_kpi_db(settings) -> None:
    """Ensure the energy KPI database and all its tables exist.

    Uses a separate SQLite file (energy_kpis.db) independent of
    cvm_financials.db so macro KPI data can be refreshed and shipped
    independently with zero migration risk.
    """
    get_energy_kpi_engine(settings)
