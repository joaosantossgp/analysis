"""Upgrade of a legacy ``cvm_financials.db`` (ADR 0012 upgrade path, #727).

A legacy database holds its financial data only in the old tables. That data is never
converted: the analyst downloads it again. The upgrade builds a new database beside the
old one, copies the analyst's work and the reference and market data no data update
downloads again, checks the row count of every copied table, then swaps the files. The
old file is kept, whole, as the rollback backup; deleting it is offered once a full data
update has succeeded, and only the analyst does it.

Start-up never drops the old tables of a legacy file (``migrate_schema`` stops before the
cutover migration, #728), so its data stays until the analyst runs this upgrade.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable
from urllib.parse import quote

from sqlalchemy import text

from src.companies.b3_classification import _ensure_tables as ensure_b3_classification_tables
from src.financials.excel_mapping import copy_excel_mappings
from src.financials.migrations import is_legacy_database, migrate_schema
from src.platform.db import create_sqlite_engine
from src.refresh.data_update_store import copy_ignored_from_legacy
from src.refresh.local_database_state import job_scope

# app_settings key of the new database: the backup file and what the conversion copied.
BACKUP_SETTING = "legacy_database_backup"

# Copied with the same columns, in this order (parents first). Reference and market data are not CVM
# statements, and no data update downloads them again.
_REFERENCE_AND_MARKET = (
    "companies", "gics_sub_industries", "company_classification_curated",
    "company_b3_classification", "b3_classification_refresh_log", "company_universe", "market_history",
)
_ANALYST_WORK = (
    "company_classification_user", "company_views", "coverage_universes", "universe_companies",
    "coverage_checklists", "coverage_decision_history", "coverage_capacity_scenarios",
)
# Worker runtime keys move to Operations (ADR 0012): they describe the old database's worker.
_SETTINGS_SQL = "FROM {db}.app_settings WHERE key NOT LIKE 'refresh_worker_%'"


class LegacyUpgradeError(RuntimeError):
    """The upgrade or the backup deletion did not happen; the message says why."""


class _FileInUse(RuntimeError):
    """Another connection holds the old file; nothing moved, so the swap can be tried again."""


# The shell reads the database every second, also during the upgrade, so a read can reopen the file right after
# ``release``: the swap is tried again until the file is free (found in the packaged app, #728).
SWAP_ATTEMPTS = 20
SWAP_WAIT_SECONDS = 0.25


def convert_legacy_database(db_path: Path, *, now: datetime | None = None,
                            release: Callable[[], None] = lambda: None) -> dict[str, Any]:
    """Convert the legacy database at ``db_path``; the old file becomes the backup beside it.

    Raises LegacyUpgradeError, with the old file at ``db_path`` unchanged, when any step fails.
    ``release`` closes the caller's pooled connections to the file; it runs right before the swap,
    since Windows cannot rename an open file and a poller may reconnect while the new file is built.
    """
    db_path = Path(db_path)
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0)
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    work = db_path.with_name(f"{db_path.stem}.upgrade-{stamp}.tmp")
    backup = db_path.with_name(f"{db_path.stem}.legacy-{stamp}.db")
    try:
        if backup.exists():
            raise FileExistsError(f"{backup.name} already exists")
        result = _build(db_path, work, converted_at=now.isoformat(), backup_name=backup.name)
        for attempt in range(SWAP_ATTEMPTS):
            release()
            try:
                _swap(db_path, work, backup)
                break
            except _FileInUse:
                if attempt == SWAP_ATTEMPTS - 1:
                    raise
                time.sleep(SWAP_WAIT_SECONDS)
    except Exception as exc:
        for leftover in (work, *(work.with_name(work.name + suffix) for suffix in ("-wal", "-shm", "-journal"))):
            leftover.unlink(missing_ok=True)
        if isinstance(exc, LegacyUpgradeError):
            raise
        raise LegacyUpgradeError(f"The upgrade failed: {exc}. The old database was not changed.") from exc
    return {"backup_path": str(backup), **result}


def _build(legacy: Path, work: Path, *, converted_at: str, backup_name: str) -> dict[str, Any]:
    """The new database at ``work``: migrations, the copy, the checks, one self-contained file."""
    engine = create_sqlite_engine(f"sqlite:///file:{_uri_path(work)}?uri=true")
    try:
        migrate_schema(engine)
        with engine.connect() as conn:
            conn.exec_driver_sql("ATTACH DATABASE ? AS legacy", (f"file:{_uri_path(legacy)}?mode=ro",))
            conn.commit()
            with conn.begin():
                conn.exec_driver_sql("BEGIN IMMEDIATE")
                ensure_b3_classification_tables(conn)  # created on the first B3 refresh, not by a migration
                copied = _copy(conn, converted_at=converted_at)
                left = {table: rows for table in _tables(conn, "legacy")
                        if table not in copied and table != "schema_migrations"
                        and (rows := _count(conn, f"legacy.{table}"))}
                # The backup is deletable once these companies have data again (legacy_backup_status).
                with_statements = [row[0] for row in conn.exec_driver_sql(
                    'SELECT DISTINCT "CD_CVM" FROM legacy.financial_reports ORDER BY 1')]
                conn.execute(text("INSERT INTO app_settings (key, value, updated_at) VALUES (:key, :value, :at)"), {
                    "key": BACKUP_SETTING, "at": converted_at, "value": json.dumps({
                        "file": backup_name, "converted_at": converted_at, "copied": copied,
                        "left_in_backup": left, "companies_with_statements": with_statements,
                        "deleted_at": None})})
    finally:
        engine.dispose()
    _single_file(work)
    return {"converted_at": converted_at, "copied": copied, "left_in_backup": left}


def _copy(conn, *, converted_at: str) -> dict[str, int]:
    """Copy into ``main`` from the attached ``legacy``; row counts per table, each checked against the old one."""
    conn.exec_driver_sql("PRAGMA defer_foreign_keys = ON")  # parents and children land in one transaction
    present = set(_tables(conn, "legacy"))
    tables = [table for table in (*_REFERENCE_AND_MARKET, *_ANALYST_WORK) if table in present]
    for table in tables:
        _copy_table(conn, table)
    # The Excel mapping tables take the ADR 0012 shape: overrides keyed by cd_cvm, period split (#728).
    tables += list(copy_excel_mappings(conn, "legacy.{}"))
    copied = {table: _count(conn, f"main.{table}") for table in tables}
    expected = {table: _count(conn, f"legacy.{table}") if table in present else 0 for table in tables}

    conn.exec_driver_sql(f"INSERT INTO main.app_settings (key, value, updated_at) SELECT key, value, updated_at "
                         f"{_SETTINGS_SQL.format(db='legacy')}")
    copied["app_settings"] = _count(conn, "main.app_settings")
    expected["app_settings"] = conn.exec_driver_sql(f"SELECT COUNT(*) {_SETTINGS_SQL.format(db='legacy')}").scalar()
    expected["ignored_companies"] = copy_ignored_from_legacy(conn, converted_at=converted_at)
    copied["ignored_companies"] = _count(conn, "main.company_data_status", "ignored = 1")

    mismatches = [f"{table}: {expected[table]} rows in the old database, {rows} in the new one"
                  for table, rows in copied.items() if rows != expected[table]]
    if mismatches:
        raise ValueError("row counts differ (" + "; ".join(mismatches) + ")")
    violations = [row for table in copied if table != "ignored_companies"
                  for row in conn.exec_driver_sql(f"PRAGMA main.foreign_key_check({table})")]
    if violations:
        raise ValueError("rows without their parent (table, rowid, parent): "
                         + ", ".join(f"{table} {rowid} -> {parent}" for table, rowid, parent, _ in violations[:20]))
    return copied


def _copy_table(conn, table: str) -> None:
    columns = [row[1] for row in conn.exec_driver_sql(f"PRAGMA legacy.table_info({table})")]
    missing = set(columns) - {row[1] for row in conn.exec_driver_sql(f"PRAGMA main.table_info({table})")}
    if missing:
        raise ValueError(f"{table}: the new database has no column {', '.join(sorted(missing))}")
    names = ", ".join(f'"{column}"' for column in columns)
    conn.exec_driver_sql(f"INSERT INTO main.{table} ({names}) SELECT {names} FROM legacy.{table}")


def _swap(legacy: Path, work: Path, backup: Path) -> None:
    """The old file becomes the backup and the new one takes its place; undone if the second rename fails."""
    _single_file(legacy)  # fails while another connection holds the file, before anything moved
    try:
        os.replace(legacy, backup)
    except PermissionError as exc:  # Windows: a read opened the file after the check; nothing moved
        raise _FileInUse(f"{legacy.name} is still in use (another CVMAnalytics window or tool); "
                         "close it and retry") from exc
    try:
        os.replace(work, legacy)
    except Exception as exc:
        try:
            os.replace(backup, legacy)
        except Exception:
            raise LegacyUpgradeError(f"The upgrade failed: {exc}. The old database is now {backup}; "
                                     f"rename it back to {legacy.name} before starting the app.") from exc
        raise


def _single_file(path: Path) -> None:
    """Fold the WAL into the file (rows unchanged), so a rename moves the whole database."""
    in_use = f"{path.name} is still in use (another CVMAnalytics window or tool); close it and retry"
    try:
        with closing(sqlite3.connect(str(path), timeout=1)) as conn:
            mode = conn.execute("PRAGMA journal_mode = DELETE").fetchone()[0]
    except sqlite3.OperationalError as exc:  # "database is locked": another connection holds it
        raise _FileInUse(in_use) from exc
    if mode != "delete" or any(Path(f"{path}{suffix}").exists() for suffix in ("-wal", "-shm")):
        raise _FileInUse(in_use)


def upgrade_state(engine, db_path: Path, jobs: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """The ``upgrade`` field of the local database state."""
    if not Path(db_path).exists():
        return {"required": False, "backup": None}
    with engine.connect() as conn:
        return {"required": is_legacy_database(conn), "backup": legacy_backup_status(conn, db_path, jobs)}


def legacy_backup_status(conn, db_path: Path, jobs: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
    """The kept backup of an upgrade, or None when there is none (never upgraded, or deleted).

    ``jobs`` are the batch runs the local database state reads. The backup is deletable once a data update
    finished after the conversion and every company with statements in the old file has data again: a
    ``partial`` run counts then, since a company without supported statements fails every run and has
    nothing in the backup either (found in the packaged validation, #728).
    """
    marker = _marker(conn)
    if marker is None or marker.get("deleted_at"):
        return None
    path = Path(db_path).with_name(marker["file"])
    exists = path.is_file()
    converted = _parse(marker["converted_at"])
    companies = marker.get("companies_with_statements")
    finished_states = {"success"} if companies is None else {"success", "partial"}  # an older marker: success only
    finished = any(
        job_scope(job) == "data_update" and job.get("state") in finished_states
        and (at := _parse(job.get("finished_at"))) is not None and at > converted
        for job in jobs
    )
    missing = conn.execute(text(
        "SELECT COUNT(*) FROM json_each(:ids) AS old "
        "WHERE NOT EXISTS (SELECT 1 FROM financial_values AS v WHERE v.cd_cvm = old.value)"),
        {"ids": json.dumps(companies or [])}).scalar() if finished else None
    return {"path": str(path), "exists": exists, "bytes": path.stat().st_size if exists else None,
            "converted_at": marker["converted_at"], "deletable": exists and finished and not missing}


def delete_legacy_backup(engine, db_path: Path, jobs: Iterable[dict[str, Any]], *,
                         now: datetime | None = None) -> dict[str, str]:
    """Delete the kept backup (the analyst's action); refused until a data update brings its companies back."""
    with engine.connect() as conn:
        status = legacy_backup_status(conn, db_path, jobs)
    if status is None:
        raise LegacyUpgradeError("There is no backup of an old database to delete.")
    if not status["exists"]:
        raise LegacyUpgradeError(f"The backup file is missing: {status['path']}")
    if not status["deletable"]:
        raise LegacyUpgradeError("The old database is kept until a data update brings back every company "
                                 "it holds.")
    Path(status["path"]).unlink()
    deleted_at = (now or datetime.now(timezone.utc)).astimezone(timezone.utc).replace(microsecond=0).isoformat()
    with engine.begin() as conn:
        marker = {**_marker(conn), "deleted_at": deleted_at}
        conn.execute(text("UPDATE app_settings SET value = :value, updated_at = :at WHERE key = :key"),
                     {"key": BACKUP_SETTING, "value": json.dumps(marker), "at": deleted_at})
    return {"deleted": status["path"]}


def _marker(conn) -> dict[str, Any] | None:
    if not conn.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'app_settings'").first():
        return None
    value = conn.execute(text("SELECT value FROM app_settings WHERE key = :key"), {"key": BACKUP_SETTING}).scalar()
    return json.loads(value) if value else None


def _tables(conn, schema: str) -> list[str]:
    return [row[0] for row in conn.exec_driver_sql(
        f"SELECT name FROM {schema}.sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]


def _count(conn, table: str, where: str = "1") -> int:
    return int(conn.exec_driver_sql(f"SELECT COUNT(*) FROM {table} WHERE {where}").scalar())


def _parse(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _uri_path(path: Path) -> str:
    """A path for a SQLite URI filename: ``?``, ``#``, ``%`` and spaces escaped."""
    return quote(Path(path).resolve().as_posix(), safe="/:")
