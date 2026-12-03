"""A legacy financial database: kept whole at start-up, then upgraded by the analyst (ADR 0012, #727, #728).

The legacy file is a database CVMAnalytics v0.31.0 wrote (schema version 2, ``V0_31_0_DATABASE``): CVM data
only in the old tables, plus analyst work. Every database here is a file under tmp_path; never the
analyst's data root.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timedelta, timezone
from os import environ
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import text

from src.financials import legacy_upgrade
from src.financials.legacy_upgrade import (
    BACKUP_SETTING,
    LegacyUpgradeError,
    convert_legacy_database,
    delete_legacy_backup,
    is_legacy_database,
    legacy_backup_status,
)
from src.financials.database import init_db_tables
from src.financials.migrations import LATEST_VERSION, migrate_schema, schema_version
from src.platform.db import create_sqlite_engine
from tests.financial_rows import insert_financial_rows, load_v0_31_0_database

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)
OLD_TABLES = ("financial_reports", "qa_logs", "financial_source_observations", "financial_value_lineage",
              "refresh_jobs", "refresh_job_enqueue_counter", "company_refresh_status")
# Reference, market and analyst work: copied into the new database with the same rows.
COPIED = (
    "companies", "gics_sub_industries", "company_classification_curated", "company_b3_classification",
    "b3_classification_refresh_log", "company_universe", "market_history", "company_classification_user",
    "company_views", "coverage_universes", "universe_companies", "coverage_checklists", "coverage_decision_history",
    "coverage_capacity_scenarios", "excel_mapping_presets", "excel_mapping_entries", "excel_mapping_sources",
    "excel_mapping_company_defaults", "excel_mapping_aliases",
)
# The start-up classification sync refreshes these from the shipped dataset, as v0.31.0 did at every start;
# schema_migrations records migrations 3 and 4.
REFRESHED_AT_START = ("companies", "company_classification_curated", "gics_sub_industries", "schema_migrations")


def _engine(path: Path):
    return create_sqlite_engine(f"sqlite:///{path}")


def _start(path: Path) -> None:
    """What every start-up does to the database: migrations (``init_db_tables``)."""
    engine = _engine(path)
    try:
        init_db_tables(engine)
    finally:
        engine.dispose()


def _rows(path: Path, sql: str) -> list[tuple]:
    with closing(sqlite3.connect(path)) as conn:
        return sorted((tuple(row) for row in conn.execute(sql)), key=repr)


def _table(path: Path, table: str) -> list[tuple]:
    return _rows(path, f'SELECT * FROM "{table}"')


def _snapshot(path: Path) -> dict[str, list[tuple]]:
    tables = [row[0] for row in _rows(path, "SELECT name FROM sqlite_master WHERE type = 'table' "
                                            "AND name NOT LIKE 'sqlite_%'")]
    return {table: _table(path, table) for table in tables}


def _version(path: Path) -> int:
    return _rows(path, "PRAGMA user_version")[0][0]


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_legacy(path: Path) -> bool:
    engine = _engine(path)
    try:
        with engine.connect() as conn:
            return is_legacy_database(conn)
    finally:
        engine.dispose()


@pytest.fixture
def legacy(tmp_path) -> Path:
    """The v0.31.0 database after this app's start-up: migrations 3 and 4 applied, the cutover held back."""
    path = load_v0_31_0_database(tmp_path / "db" / "cvm_financials.db")
    _start(path)
    return path


def test_a_legacy_database_has_financial_data_only_in_the_old_tables(tmp_path):
    v031 = load_v0_31_0_database(tmp_path / "v031.db")
    fresh = tmp_path / "fresh.db"
    _start(fresh)

    assert _is_legacy(v031)
    assert not _is_legacy(fresh)  # nothing downloaded yet, and no old tables at all
    assert not _is_legacy(tmp_path / "unrelated.db")

    # The new tables hold data (a dev-flag dual write before #728): nothing to download again.
    with closing(sqlite3.connect(v031)) as conn, conn:
        conn.execute("INSERT INTO accounts VALUES (1, 'DRE', '3.01', 'Receita', 'receita')")
        conn.execute("INSERT INTO data_update_runs (id, kind, state, requested_at) "
                     "VALUES (1, 'company_import', 'succeeded', 'x')")
        conn.execute("INSERT INTO financial_values (cd_cvm, basis, statement, fiscal_year, period, line_id, "
                     "account_id, status, import_run_id) "
                     "VALUES (1234, 'consolidated', 'DRE', 2024, 'FY', '3.01', 1, 'unavailable', 1)")
    assert not _is_legacy(v031)


def test_start_up_keeps_a_v0_31_0_database_whole_and_states_the_upgrade(tmp_path, monkeypatch):
    """The packaged start-up path on a v0.31.0 data folder: the cutover migration (#728) is held back, so not
    one row of the old file is lost; only the additive migrations 3 and 4 apply."""
    from desktop import app
    from src.platform.settings import build_settings
    from src.platform.startup import collect_startup_report

    data = tmp_path / "data"
    path = load_v0_31_0_database(data / "db" / "cvm_financials.db")
    before = _snapshot(path)
    assert _version(path) == 2 and all(before[table] for table in ("financial_reports", "qa_logs", "refresh_jobs"))
    monkeypatch.setattr(app.sys, "frozen", False, raising=False)

    for _ in range(2):  # every later start-up too
        with patch.dict(environ, {"USERPROFILE": str(tmp_path), "CVM_DATA_DIR": str(data)}, clear=True):
            app._configure_bundled_data_paths()
            app._ensure_db_initialized()
            app._ensure_classification_synced()
            report = collect_startup_report(build_settings(), require_database=True, warn_on_legacy_data=False)

        after = _snapshot(path)
        assert {table: after[table] for table in before if table not in REFRESHED_AT_START} == {
            table: rows for table, rows in before.items() if table not in REFRESHED_AT_START}
        assert len(after["companies"]) == len(before["companies"])
        assert _version(path) == 4 < LATEST_VERSION
        assert _is_legacy(path)
        assert "legacy-financial-database" in {issue.code for issue in report.warnings}
        assert "legacy financial database" in (data / "recovery.log").read_text(encoding="utf-8")


def test_conversion_copies_analyst_work_verifies_counts_and_keeps_the_old_file_as_backup(legacy):
    before = _snapshot(legacy)

    result = convert_legacy_database(legacy, now=NOW)

    backup = Path(result["backup_path"])
    assert backup.parent == legacy.parent and backup.name == "cvm_financials.legacy-20261203T120000Z.db"
    assert sorted(path.name for path in legacy.parent.iterdir()) == sorted([legacy.name, backup.name])
    assert _snapshot(backup) == before  # the old database, whole, as the rollback backup
    for table in COPIED:
        assert _table(legacy, table) == before[table], table
    overrides = _rows(legacy, "SELECT cd_cvm, target_id, fiscal_year, period, source_code, sign "
                              "FROM excel_mapping_overrides")
    assert overrides == [(1234, "DRE:3.01", 2024, "FY", "3.03", 1), (1234, "DRE:3.01", 2024, "Q3", "3.05", -1),
                         (1234, "DRE:3.01", None, None, "3.01", 1), (5678, "BPA:1", 2025, "Q1", "1.01", 1)]
    assert result["copied"] == {
        **{table: len(before[table]) for table in COPIED},
        "excel_mapping_overrides": 4,
        "app_settings": 1,  # refresh_worker_* keys are worker runtime state, not settings
        "ignored_companies": 1,
    }
    assert result["left_in_backup"] == {"financial_reports": 3, "qa_logs": 1, "financial_source_observations": 1,
                                        "financial_value_lineage": 1, "company_refresh_status": 2,
                                        "refresh_jobs": 1, "refresh_job_enqueue_counter": 1}
    assert result["converted_at"] == "2026-12-03T12:00:00+00:00"

    assert _version(legacy) == LATEST_VERSION and not _is_legacy(legacy)
    assert not set(OLD_TABLES) & set(_snapshot(legacy))  # the new file is on the new schema only
    assert _rows(legacy, "SELECT cd_cvm, ignored, ignored_at, ignored_reason FROM company_data_status") == [
        (9512, 1, "2026-10-01", "Delisted")]
    settings = dict(_rows(legacy, "SELECT key, value FROM app_settings"))
    assert settings.keys() == {"data_update_start_year", BACKUP_SETTING}
    assert json.loads(settings[BACKUP_SETTING]) == {
        "file": backup.name, "converted_at": result["converted_at"], "copied": result["copied"],
        "left_in_backup": result["left_in_backup"], "companies_with_statements": [1234], "deleted_at": None}
    assert _rows(legacy, "PRAGMA foreign_key_check") == []
    _start(legacy)  # the next start-up has nothing to do
    assert _version(legacy) == LATEST_VERSION and _table(legacy, "excel_mapping_overrides")


def test_an_ignore_flag_set_while_the_legacy_file_was_open_is_kept(legacy):
    with closing(sqlite3.connect(legacy)) as conn, conn:  # set_ignored writes company_data_status (#726)
        conn.execute("INSERT INTO company_data_status (cd_cvm, ignored, ignored_at, ignored_reason, updated_at) "
                     "VALUES (5678, 1, '2026-12-02', 'Not covered', '2026-12-02')")

    result = convert_legacy_database(legacy, now=NOW)

    assert result["copied"]["ignored_companies"] == 2
    assert _rows(legacy, "SELECT cd_cvm, ignored_reason FROM company_data_status WHERE ignored = 1") == [
        (5678, "Not covered"), (9512, "Delisted")]


def _fail_copy(monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("disk full")
    monkeypatch.setattr(legacy_upgrade, "copy_ignored_from_legacy", boom)
    return "disk full"


def _drop_a_table(monkeypatch):
    real = legacy_upgrade._copy_table
    monkeypatch.setattr(legacy_upgrade, "_copy_table",
                        lambda conn, table: None if table == "company_views" else real(conn, table))
    return "company_views: 1 rows in the old database, 0 in the new one"


def _fail_swap(monkeypatch):
    real, calls = legacy_upgrade.os.replace, []

    def replace(source, target):
        calls.append(source)
        if len(calls) == 2:  # the new file into place, after the old one became the backup
            raise PermissionError("the file is in use")
        real(source, target)
    monkeypatch.setattr(legacy_upgrade.os, "replace", replace)
    return "the file is in use"


def _orphan_override(monkeypatch):
    with closing(sqlite3.connect(monkeypatch.legacy_path)) as conn, conn:  # a company the new keys reject
        conn.execute("UPDATE excel_mapping_overrides SET company_id = 9999 WHERE company_id = 5678")
    return "excel_mapping_overrides"


@pytest.mark.parametrize("fail", [_fail_copy, _drop_a_table, _fail_swap, _orphan_override])
def test_a_forced_failure_leaves_the_old_file_intact(legacy, monkeypatch, fail):
    monkeypatch.legacy_path = legacy
    message = fail(monkeypatch)
    before, sha = _snapshot(legacy), _sha(legacy)

    with pytest.raises(LegacyUpgradeError, match=message) as raised:
        convert_legacy_database(legacy, now=NOW)

    assert "The old database was not changed" in str(raised.value)
    monkeypatch.undo()
    assert {path.name for path in legacy.parent.iterdir()} <= {legacy.name, f"{legacy.name}-wal", f"{legacy.name}-shm"}
    assert _snapshot(legacy) == before
    if fail is not _fail_swap:  # the swap first folds the old file's WAL in: same rows, new header
        assert _sha(legacy) == sha
    assert _is_legacy(legacy)
    _start(legacy)  # and the next start-up still holds the cutover back
    assert _version(legacy) == 4 and _snapshot(legacy) == before


def test_the_swap_waits_for_a_read_still_in_flight(legacy, monkeypatch):
    """Found in the packaged app (#728): the shell reads the database every second, also during the upgrade, so
    a read can reopen the file right after ``release``. The swap is tried again until the file is free."""
    monkeypatch.setattr(legacy_upgrade, "SWAP_WAIT_SECONDS", 0)
    held = sqlite3.connect(legacy)
    held.execute("SELECT COUNT(*) FROM companies").fetchone()
    releases: list[int] = []

    def release():
        releases.append(1)
        if len(releases) == 3:
            held.close()

    result = convert_legacy_database(legacy, now=NOW, release=release)

    assert len(releases) == 3
    assert Path(result["backup_path"]).is_file() and not _is_legacy(legacy)


def test_a_file_that_stays_in_use_leaves_the_old_file_intact(legacy, monkeypatch):
    monkeypatch.setattr(legacy_upgrade, "SWAP_WAIT_SECONDS", 0)
    before = _snapshot(legacy)
    with closing(sqlite3.connect(legacy)) as held:
        held.execute("SELECT COUNT(*) FROM companies").fetchone()
        with pytest.raises(LegacyUpgradeError, match="still in use"):
            convert_legacy_database(legacy, now=NOW)

    assert {path.name for path in legacy.parent.iterdir()} <= {legacy.name, f"{legacy.name}-wal", f"{legacy.name}-shm"}
    assert _snapshot(legacy) == before and _is_legacy(legacy)


def _job(scope: str, state: str, finished: datetime) -> dict:
    return {"scope": scope, "state": state, "finished_at": finished.isoformat()}


def _status(path: Path, jobs: list[dict]) -> dict | None:
    engine = _engine(path)
    try:
        with engine.connect() as conn:
            return legacy_backup_status(conn, path, jobs)
    finally:
        engine.dispose()


def test_the_backup_is_offered_for_deletion_once_a_data_update_brought_back_every_company_it_holds(legacy):
    """A ``partial`` run counts once the old file's companies have data again: in the packaged validation (#728)
    one company without supported statements failed every full update, which kept the backup forever."""
    result = convert_legacy_database(legacy, now=NOW)
    backup, later = Path(result["backup_path"]), NOW + timedelta(hours=1)

    status = _status(legacy, [])
    assert status == {"path": str(backup), "exists": True, "bytes": backup.stat().st_size,
                      "converted_at": result["converted_at"], "deletable": False}
    succeeded, partial = [_job("data_update", "success", later)], [_job("data_update", "partial", later)]
    assert _status(legacy, succeeded)["deletable"] is False  # company 1234 has data only in the backup
    engine = _engine(legacy)
    with engine.begin() as conn:
        insert_financial_rows(conn, [{"CD_CVM": 1234, "REPORT_YEAR": 2024, "CD_CONTA": "3.01", "VL_CONTA": 10.0}])
    engine.dispose()
    for jobs in ([_job("retry", "success", later)],
                 [_job("data_update", "failed", later)],
                 [_job("data_update", "success", NOW - timedelta(days=1))]):  # before the conversion
        assert _status(legacy, jobs)["deletable"] is False, jobs
    assert _status(legacy, partial)["deletable"] is True
    assert _status(legacy, succeeded)["deletable"] is True

    engine = _engine(legacy)
    with pytest.raises(LegacyUpgradeError, match="brings back every company"):
        delete_legacy_backup(engine, legacy, [], now=later)
    assert backup.exists()

    deleted = delete_legacy_backup(engine, legacy, succeeded, now=later)
    engine.dispose()

    assert deleted == {"deleted": str(backup)}
    assert not backup.exists()
    assert _status(legacy, succeeded) is None
    marker = json.loads(dict(_rows(legacy, "SELECT key, value FROM app_settings"))[BACKUP_SETTING])
    assert marker["deleted_at"] == later.replace(microsecond=0).isoformat()


def test_a_missing_backup_file_is_reported_and_never_deletable(legacy):
    result = convert_legacy_database(legacy, now=NOW)
    Path(result["backup_path"]).unlink()

    status = _status(legacy, [_job("data_update", "success", NOW + timedelta(hours=1))])

    assert (status["exists"], status["bytes"], status["deletable"]) == (False, None, False)


def test_a_data_update_never_writes_into_a_legacy_database(tmp_path, monkeypatch):
    from src.financials.scraper import CVMScraper
    from src.platform.contracts import RefreshPolicy, RefreshRequest
    from src.platform.settings import build_settings
    from src.refresh.service import HeadlessRefreshService

    settings = build_settings(project_root=tmp_path)
    load_v0_31_0_database(settings.paths.db_path)
    _start(settings.paths.db_path)
    monkeypatch.setattr(CVMScraper, "run", lambda *_args, **_kwargs: pytest.fail("the scraper ran"))
    request = RefreshRequest(companies=("1234",), start_year=2024, end_year=2024,
                             policy=RefreshPolicy(skip_complete_company_years=False, enable_fast_lane=False,
                                                  force_refresh=True))

    with pytest.raises(LegacyUpgradeError, match="Upgrade the database"):
        HeadlessRefreshService(settings=settings).execute(request, persist_refresh_status=False)


@pytest.fixture
def sandbox_bridge(tmp_path, monkeypatch):
    """Bridge on the v0.31.0 database after start-up, inside tmp_path."""
    import src.financials.read_service as read_service_module
    from desktop.bridge import CVMBridge
    from src.platform.settings import build_settings

    monkeypatch.delenv("CVMANALYTICS_USE_RELEASE_DATA", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    settings = build_settings(project_root=tmp_path)
    assert Path(settings.paths.db_path).is_relative_to(tmp_path)
    load_v0_31_0_database(settings.paths.db_path)
    _start(settings.paths.db_path)
    real_service = read_service_module.CVMReadService
    # The upgrade drops the bridge's service; the next one must stay in the sandbox.
    monkeypatch.setattr(read_service_module, "CVMReadService", lambda: real_service(settings=settings))
    bridge = CVMBridge()
    bridge._service = real_service(settings=settings)
    bridge._service._company_catalog = SimpleNamespace(  # offline: no CVM catalog download
        lookup_company=lambda _cd: None, list_entries=lambda: (), search_companies=lambda **_kw: ())
    jobs: list[dict] = []
    manager = SimpleNamespace(get_refresh_status=lambda _params: {"items": []}, snapshot_jobs=lambda: jobs)
    bridge._refresh_manager = manager
    yield bridge, settings, jobs, manager
    bridge._reset_bridge_runtime()


def test_while_the_legacy_file_is_open_the_app_shows_the_empty_state_and_never_the_old_data(sandbox_bridge):
    """What the app allows before the upgrade: reads of the new tables (empty), the upgrade action, Settings ->
    Storage and diagnostics. Nothing errors, and no read shows the old file's financial data."""
    bridge, settings, _jobs, _manager = sandbox_bridge
    before = _snapshot(settings.paths.db_path)

    state = bridge.get_local_database_state({})
    companies = bridge.get_companies({})
    statement = bridge.get_company_statement({"cd_cvm": 1234, "stmt": "DRE", "years": [2024]})
    diagnostics = bridge.get_database_diagnostics({})

    assert state["state"] == "empty" and state["upgrade"] == {"required": True, "backup": None}
    assert {item["cd_cvm"] for item in companies["items"]} == {1234, 5678}  # the registry, without statements
    assert [item["has_financial_data"] for item in companies["items"]] == [False, False]  # the old rows are not read
    assert "error" not in statement and statement["table"]["rows"] == []
    assert diagnostics["row_counts"]["financial_reports"] == 0  # the view over financial_values
    for result in (bridge.get_refresh_status({}), bridge.get_storage_inventory({}),
                   bridge.get_settings_health_summary({}), bridge.get_data_update_settings({})):
        assert "error" not in result, result
    assert bridge.set_company_ignored({"cd_cvm": 5678, "ignored": True, "reason": "Not covered"})["ok"]
    # A rebuild would keep the ignore flags of both status tables.
    assert {row["cd_cvm"] for row in bridge._read_ignored_companies(bridge._svc().engine)} == {5678, 9512}
    # Overrides keep their old shape until the upgrade: the mapping workspace reports it, it does not crash.
    workspace = bridge.get_excel_mapping_workspace({"cd_cvm": 5678})
    assert workspace["ok"] is False and "cd_cvm" in workspace["error"]
    after = _snapshot(settings.paths.db_path)
    assert {table: after[table] for table in OLD_TABLES} == {table: before[table] for table in OLD_TABLES}


def test_the_upgrade_frees_every_connection_the_app_holds(sandbox_bridge, monkeypatch):
    """Found in the packaged app (#728): start-up's identity backfill leaves the process-wide engine with a
    pooled connection, and a connection dropped in a reference cycle stays open until collected. Either one
    kept the file open, so every upgrade failed with "still in use"."""
    import gc

    from src.platform import db as platform_db

    bridge, settings, _jobs, _manager = sandbox_bridge
    monkeypatch.setattr(platform_db, "get_settings", lambda: settings)
    platform_db.get_engine.cache_clear()
    with platform_db.get_engine().connect() as conn:
        conn.exec_driver_sql("SELECT COUNT(*) FROM companies").scalar()
    gc.disable()
    try:
        abandoned = _engine(settings.paths.db_path).connect()
        abandoned.exec_driver_sql("SELECT 1").scalar()
        cycle: list = [abandoned]
        cycle.append(cycle)
        del abandoned, cycle

        upgraded = bridge.upgrade_legacy_database({})
    finally:
        gc.enable()
        platform_db.get_engine.cache_clear()

    assert upgraded["ok"], upgraded


def test_the_app_states_the_upgrade_and_waits_for_the_analyst(sandbox_bridge, monkeypatch):
    bridge, settings, jobs, manager = sandbox_bridge
    # The desktop refresh worker polls the file every 2 s through its own engine, also while the new file is
    # built; its pooled connection would block the swap (Windows cannot rename an open file).
    worker = bridge._refresh_worker_engine = _engine(settings.paths.db_path)
    real_build = legacy_upgrade._build

    def build_while_the_worker_polls(*args, **kwargs):
        result = real_build(*args, **kwargs)
        with worker.connect() as conn:
            conn.exec_driver_sql("SELECT COUNT(*) FROM companies").scalar()
        return result
    monkeypatch.setattr(legacy_upgrade, "_build", build_while_the_worker_polls)

    state = bridge.get_local_database_state({})

    assert state["state"] == "empty"  # financial views read the new tables: empty, never the old data
    assert state["upgrade"] == {"required": True, "backup": None}
    assert bridge.delete_legacy_database_backup({"confirm": "DELETE"})["ok"] is False

    upgraded = bridge.upgrade_legacy_database({})

    assert upgraded["ok"], upgraded
    assert upgraded["copied"]["coverage_universes"] == 1
    assert upgraded["left_in_backup"]["financial_reports"] == 3
    bridge._refresh_manager = manager  # the upgrade drops the bridge's runtime, as a rebuild does
    backup = bridge.get_local_database_state({})["upgrade"]
    assert backup["required"] is False and backup["backup"]["exists"] is True
    assert backup["backup"]["deletable"] is False
    assert bridge.upgrade_legacy_database({})["ok"] is False  # nothing left to upgrade

    refused = bridge.delete_legacy_database_backup({"confirm": "DELETE"})
    assert refused["ok"] is False and "brings back every company" in refused["error"]

    jobs.append(_job("data_update", "partial", datetime.now(timezone.utc) + timedelta(minutes=1)))
    with bridge._svc().engine.begin() as conn:  # the data update brought company 1234 back
        insert_financial_rows(conn, [{"CD_CVM": 1234, "REPORT_YEAR": 2024, "CD_CONTA": "3.01", "VL_CONTA": 10.0}])
    assert bridge.get_local_database_state({})["upgrade"]["backup"]["deletable"] is True
    assert bridge.delete_legacy_database_backup({})["ok"] is False  # the analyst's explicit confirmation
    deleted = bridge.delete_legacy_database_backup({"confirm": "DELETE"})
    assert deleted["ok"], deleted
    assert not Path(deleted["deleted"]).exists()
    assert bridge.get_local_database_state({})["upgrade"] == {"required": False, "backup": None}


def test_a_new_install_and_an_upgraded_database_need_no_upgrade(tmp_path):
    from src.platform.settings import build_settings
    from src.platform.startup import collect_startup_report

    settings = build_settings(project_root=tmp_path)
    settings.paths.db_path.parent.mkdir(parents=True)
    _start(settings.paths.db_path)  # an empty data folder: the first start-up creates the new schema

    report = collect_startup_report(settings, require_database=True, warn_on_legacy_data=False)

    assert "legacy-financial-database" not in {issue.code for issue in report.warnings}
    assert _version(settings.paths.db_path) == LATEST_VERSION
    assert not set(OLD_TABLES) & set(_snapshot(settings.paths.db_path))
    engine = _engine(settings.paths.db_path)
    with engine.connect() as conn:
        assert legacy_upgrade.upgrade_state(engine, settings.paths.db_path, []) == {"required": False, "backup": None}
        assert schema_version(conn) == LATEST_VERSION
    engine.dispose()
    migrate_schema(_engine(settings.paths.db_path))  # idempotent
