"""Seed the ADR 0012 tables in tests from rows in the columns readers see (#728).

Readers read ``compat_financial_reports`` (over ``financial_values``), ``company_classification`` (GICS from
``gics_sub_industries`` and the classification rows) and ``compat_company_refresh_status`` (over
``company_data_status``). Tests that inserted ``financial_reports``, ``companies.gics_*`` or
``company_refresh_status`` rows seed these instead, on a database with every migration.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable

from sqlalchemy import text

from src.financials.database import init_db_tables
from src.financials.financial_tables import label_year, period_code
from src.platform.db import create_sqlite_engine

_GICS = ("gics_sector", "gics_sector_slug", "gics_industry_group", "gics_industry", "gics_sub_industry")


def insert_companies(conn, companies: Iterable[dict[str, Any]]) -> None:
    """``companies`` rows with any of its columns; GICS labels become the company's classification."""
    for company in companies:
        row = {"company_type": "comercial", "updated_at": "2026-01-01", **company}
        conn.execute(text(f"INSERT INTO companies ({', '.join(row)}) VALUES ({', '.join(':' + k for k in row)})"), row)
        if any(row.get(column) for column in _GICS):
            classify(conn, row["cd_cvm"], *(row.get(column) for column in _GICS))


def classify(conn, cd_cvm: int, sector: str | None, sector_slug: str | None, industry_group: str | None,
             industry: str | None, sub_industry: str | None) -> None:
    """A classification for one company with a GICS path made of these labels.

    Stored as an analyst edit, not a curated row: with no curated dataset loaded, unclassified companies read
    with no origin, as before the curated layer existed, instead of "pending".
    """
    labels = (sector or "", sector_slug or "", industry_group or "", industry or "", sub_industry or "")
    code = conn.execute(text(
        "SELECT code FROM gics_sub_industries WHERE sector_name = :s AND sector_slug = :slug "
        "AND industry_group_name = :g AND industry_name = :i AND name = :n"),
        dict(zip(("s", "slug", "g", "i", "n"), labels))).scalar()
    if code is None:
        code = f"{conn.execute(text('SELECT COUNT(*) FROM gics_sub_industries')).scalar() + 1:08d}"
        conn.execute(text(
            "INSERT INTO gics_sub_industries VALUES (:code, :n, :code, :i, :code, :g, :code, :s, :slug, 'test')"),
            {"code": code, **dict(zip(("s", "slug", "g", "i", "n"), labels))})
    conn.execute(text(
        "INSERT INTO company_classification_user (cd_cvm, sub_industry_code, edited_at) VALUES (:cd, :code, "
        "'2026-01-01') ON CONFLICT (cd_cvm) DO UPDATE SET sub_industry_code = :code"), {"cd": int(cd_cvm), "code": code})


def insert_financial_rows(conn, rows: Iterable[dict[str, Any]]) -> None:
    """``rows`` in the columns of ``compat_financial_reports``; absent ones default.

    A ``QA_CONFLICT`` row, or one with a null ``VL_CONTA``, is an unavailable cell; any other is a calculated
    cell (a fixture has no published observation to report from). A company without a ``companies`` row
    gets one named by ``COMPANY_NAME``.
    """
    rows = list(rows)
    if not rows:
        return
    run_id = conn.execute(text(
        "INSERT INTO data_update_runs (kind, state, requested_at) VALUES ('company_import', 'success', '2026-01-01')"
    )).lastrowid
    for row in rows:
        cd_cvm, statement = int(row["CD_CVM"]), row.get("STATEMENT_TYPE") or "DRE"
        label = str(row.get("PERIOD_LABEL") or row["REPORT_YEAR"])
        code = row.get("CD_CONTA") or row.get("LINE_ID_BASE") or "0"
        description = row.get("DS_CONTA") or code
        conn.execute(text(
            "INSERT INTO companies (cd_cvm, company_name, company_type, updated_at) "
            "VALUES (:cd, :name, :type, '2026-01-01') ON CONFLICT (cd_cvm) DO NOTHING"),
            {"cd": cd_cvm, "name": row.get("COMPANY_NAME") or str(cd_cvm), "type": row.get("COMPANY_TYPE") or "comercial"})
        conn.execute(text(
            "INSERT INTO accounts (statement, cd_conta, description, description_norm) VALUES (:s, :c, :d, lower(:d)) "
            "ON CONFLICT (statement, cd_conta, description) DO NOTHING"), {"s": statement, "c": code, "d": description})
        account = conn.execute(text("SELECT id FROM accounts WHERE statement = :s AND cd_conta = :c AND description = :d"),
                               {"s": statement, "c": code, "d": description}).scalar()
        value = row.get("VL_CONTA")
        unavailable = bool(row.get("QA_CONFLICT")) or value is None
        conn.execute(text(
            "INSERT INTO financial_values (cd_cvm, basis, statement, fiscal_year, period, line_id, account_id, "
            "standard_name, value, unit, status, formula, import_run_id) VALUES (:cd, 'consolidated', :s, :y, :p, "
            ":line, :account, :name, :value, :unit, :status, :formula, :run)"),
            {"cd": cd_cvm, "s": statement, "y": label_year(label), "p": period_code(label),
             "line": row.get("LINE_ID_BASE") or code, "account": account, "name": row.get("STANDARD_NAME"),
             "value": None if unavailable else float(value), "unit": None if unavailable else "BRL thousands",
             "status": "unavailable" if unavailable else "calculated",
             "formula": None if unavailable else "test fixture", "run": run_id})


def insert_status_rows(conn, rows: Iterable[dict[str, Any]]) -> None:
    """``company_data_status`` rows (inserted or updated) from the columns of ``compat_company_refresh_status``
    they hold; ``job_id`` names a job of ``insert_worker_job`` as the company's last run."""
    columns = ("cd_cvm", "last_attempt_at", "last_success_at", "last_status", "last_error", "last_start_year",
               "last_end_year", "last_rows_inserted", "read_model_updated_at", "ignored", "ignored_at",
               "ignored_reason", "updated_at")
    for row in rows:
        values = {column: row[column] for column in columns if column in row}
        values.setdefault("updated_at", row.get("last_attempt_at") or "2026-01-01")
        if row.get("job_id"):
            values["last_run_id"] = int(row["job_id"])
        conn.execute(text(
            f"INSERT INTO company_data_status ({', '.join(values)}) VALUES ({', '.join(':' + k for k in values)}) "
            f"ON CONFLICT (cd_cvm) DO UPDATE SET {', '.join(f'{k} = excluded.{k}' for k in values if k != 'cd_cvm')}"
        ), values)


def seed_database(path: Path, *, companies: Iterable[dict] = (), financial_rows: Iterable[dict] = (),
                  status_rows: Iterable[dict] = ()) -> None:
    """A database file at ``path`` with every migration and these rows."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    engine = create_sqlite_engine(f"sqlite:///{path}")
    try:
        init_db_tables(engine)
        with engine.begin() as conn:
            insert_companies(conn, companies)
            insert_financial_rows(conn, financial_rows)
            insert_status_rows(conn, status_rows)
    finally:
        engine.dispose()


def insert_worker_job(conn, cd_cvm: int, *, state: str, source_scope: str = "on_demand", start_year: int = 2010,
                      end_year: int = 2025, requested_at: str = "2026-01-01T00:00:00+00:00", **job: Any) -> str:
    """A single-company request: a ``company`` run with one ``data_update_jobs`` row; returns its public job id.

    ``job`` sets other ``data_update_jobs`` columns (stage, started_at, heartbeat_at, finished_at, progress_*,
    error_message). The company's status row points at the run, as ``DataUpdateJobRepository`` leaves it.
    """
    run_state = state if state in ("queued", "running", "error") else "success"
    run_id = conn.execute(text(
        "INSERT INTO data_update_runs (kind, source_scope, start_year, end_year, state, requested_at, updated_at, "
        "companies_total, companies_done) VALUES ('company', :scope, :start, :end, :state, :at, :at, 1, :done)"),
        {"scope": source_scope, "start": start_year, "end": end_year, "state": run_state, "at": requested_at,
         "done": 0 if state in ("queued", "running") else 1}).lastrowid
    values = {"run_id": run_id, "cd_cvm": int(cd_cvm), "state": state, **job}
    conn.execute(text(f"INSERT INTO data_update_jobs ({', '.join(values)}) VALUES ({', '.join(':' + k for k in values)})"),
                 values)
    conn.execute(text(
        "INSERT INTO company_data_status (cd_cvm, last_run_id, updated_at) VALUES (:cd, :run, :at) "
        "ON CONFLICT (cd_cvm) DO UPDATE SET last_run_id = excluded.last_run_id"),
        {"cd": int(cd_cvm), "run": run_id, "at": requested_at})
    return str(run_id)


def source_files_for(reports: dict) -> dict[str, dict]:
    """ZIP provenance for the CSV members behind ``reports`` frames, for tests that import without ZIPs.

    The scraper reads it from the ZIPs on disk (``CVMScraper._source_file_records``); the writer refuses an
    import without it. The hash is the member name's, so a member keeps one ``source_files`` row.
    """
    import hashlib  # noqa: PLC0415
    import re  # noqa: PLC0415

    members = {obs["SOURCE_FILE"] for frame in reports.values() if frame is not None
               for obs in frame.attrs.get("source_observations", [])}
    records = {}
    for member in members:
        year = re.search(r"(\d{4})", member)
        records[member] = {
            "filing_kind": "ITR" if member.lower().startswith("itr") else "DFP",
            "fiscal_year": int(year.group(1)) if year else 2024, "zip_name": f"{member}.zip",
            "source_url": f"https://dados.cvm.gov.br/test/{member}.zip",
            "zip_sha256": hashlib.sha256(member.encode()).hexdigest(), "zip_size_bytes": 0, "downloaded_at": None,
        }
    return records


def insert_qa_event(conn, cd_cvm: int, statement: str, label: str, kind: str) -> None:
    """One QA event of one period (``label``: ``2024``, ``2Q26``), with no source input."""
    run_id = conn.execute(text(
        "INSERT INTO data_update_runs (kind, state, requested_at) VALUES ('company_import', 'success', '2026-01-01')"
    )).lastrowid
    event_id = conn.execute(text(
        "INSERT INTO qa_events (cd_cvm, basis, statement, type, import_run_id) "
        "VALUES (:cd, 'consolidated', :s, :kind, :run)"),
        {"cd": int(cd_cvm), "s": statement, "kind": kind, "run": run_id}).lastrowid
    conn.execute(text("INSERT INTO qa_event_periods (event_id, fiscal_year, period, import_position) "
                      "VALUES (:event, :year, :period, 0)"),
                 {"event": event_id, "year": label_year(label), "period": period_code(label)})


V0_31_0_DATABASE = Path(__file__).parent / "fixtures" / "legacy_v0_31_0_database.sql"


def load_v0_31_0_database(path: Path) -> Path:
    """A ``cvm_financials.db`` as CVMAnalytics v0.31.0 wrote it (schema version 2): CVM data in the old tables
    only, plus analyst work (``V0_31_0_DATABASE``, made with that release's code)."""
    import sqlite3  # noqa: PLC0415
    from contextlib import closing  # noqa: PLC0415

    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(V0_31_0_DATABASE.read_text(encoding="utf-8"))
    return Path(path)


def classification_view_over_companies(conn) -> None:
    """A stand-in ``company_classification`` view over a hand-built ``companies`` table's GICS columns.

    For unit tests that build a small database by hand and give companies GICS labels directly; the real view
    (migration 3) reads ``gics_sub_industries`` and the classification tables.
    """
    columns = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info(companies)")}

    def col(name: str) -> str:
        return name if name in columns else "NULL"

    conn.exec_driver_sql(
        f"CREATE VIEW company_classification AS SELECT cd_cvm, {col('classification_origin')} AS origin, "
        f"{col('gics_sub_industry_code')} AS sub_industry_code, {col('gics_sub_industry')} AS sub_industry_name, "
        f"NULL AS industry_code, {col('gics_industry')} AS industry_name, NULL AS industry_group_code, "
        f"{col('gics_industry_group')} AS industry_group_name, NULL AS sector_code, {col('gics_sector')} AS sector_name, "
        f"{col('gics_sector_slug')} AS sector_slug, NULL AS gics_version FROM companies")
