"""Upgrade of a legacy financial database (ADR 0012 upgrade path, #727).

Every database here is a file under tmp_path; never the analyst's data root.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from src.companies.b3_classification import _ensure_tables as ensure_b3_tables
from src.financials import legacy_upgrade
from src.financials.financial_tables import NEW_TABLES_FLAG
from src.financials.legacy_upgrade import (
    BACKUP_SETTING,
    LegacyUpgradeError,
    convert_legacy_database,
    delete_legacy_backup,
    is_legacy_database,
    legacy_backup_status,
)
from src.financials.migrations import LATEST_VERSION, migrate_schema, schema_version
from src.platform.db import create_sqlite_engine
from test_excel_mapping_upgrade import ADR_0012_DDL, TABLES as MAPPING_TABLES, _legacy as save_mappings

NOW = datetime(2026, 12, 3, 12, 0, tzinfo=timezone.utc)

# Reference, market and analyst-work rows of a legacy database, one statement per table.
LEGACY_ROWS = {
    "gics_sub_industries": "INSERT INTO gics_sub_industries VALUES ('55105010', 'Renewable Electricity', '551050', "
                           "'Independent Power', '5510', 'Utilities', '55', 'Utilities', 'utilities', '2023')",
    "company_classification_curated": "INSERT INTO company_classification_curated (cd_cvm, sub_industry_code, "
                                      "dataset_sha256, loaded_at) VALUES (1234, '55105010', 'sha', '2026-11-01')",
    "company_classification_user": "INSERT INTO company_classification_user VALUES (5678, '55105010', NULL, "
                                   "'2026-11-02')",
    "company_b3_classification": "INSERT INTO company_b3_classification VALUES (1234, 'Utilidade Pública', "
                                 "'Energia Elétrica', 'Energia Elétrica', 'raw', 'https://b3', '2026-11-01')",
    "b3_classification_refresh_log": "INSERT INTO b3_classification_refresh_log VALUES ('a', 'b', 2, 1, 0, 1, NULL)",
    "company_universe": "INSERT INTO company_universe VALUES (1234, 'MAPP3', 'MAPPING CO', 1.5e9, 1, 'yahoo', "
                        "'2026-11-01', 'all', 'x', 'x')",
    "market_history": "INSERT INTO market_history (cd_cvm, ticker, date, close) VALUES (1234, 'MAPP3', "
                      "'2026-11-01', 10.25)",
    "company_views": "INSERT INTO company_views VALUES (1234, 7, '2026-11-02')",
    "coverage_universes": "INSERT INTO coverage_universes VALUES ('u1', 'Utilities', 'Long book', 'fundamental', "
                          "NULL, 'active', '{\"wacc\": 0.11}', 'x', 'x')",
    "universe_companies": "INSERT INTO universe_companies VALUES ('u1', 1234, 'core', NULL, 'analyst', 0.0, 'x')",
    "coverage_checklists": "INSERT INTO coverage_checklists VALUES ('u1', 1234, 'model', 1, 'x', 'done')",
    "coverage_decision_history": "INSERT INTO coverage_decision_history (universe_id, cd_cvm, event_type, "
                                 "new_value, rationale, timestamp) VALUES ('u1', 1234, 'tier', 'core', 'why', 'x')",
    "coverage_capacity_scenarios": "INSERT INTO coverage_capacity_scenarios VALUES ('s1', 'u1', 'Base', 40.0, "
                                   "'{}', 1)",
}
COPIED = ("companies", *LEGACY_ROWS, *MAPPING_TABLES)
# CVM data and run state: downloaded or produced again, so they stay in the backup only.
OLD_DATA = (
    "INSERT INTO financial_reports (\"CD_CVM\", \"STATEMENT_TYPE\", \"REPORT_YEAR\", \"PERIOD_LABEL\", "
    "\"LINE_ID_BASE\", \"VL_CONTA\") VALUES (1234, 'DRE', 2024, '2024', '3.01', 100.0)",
    "INSERT INTO qa_logs (\"CD_CVM\", \"ERROR_TYPE\") VALUES (1234, 'MISSING_OBSERVATION')",
    "INSERT INTO company_refresh_status (cd_cvm, company_name, source_scope, updated_at, ignored, ignored_at, "
    "ignored_reason) VALUES (9512, 'DELISTED CO', 'local', 'x', 1, '2026-10-01', 'Delisted')",
    "INSERT INTO company_refresh_status (cd_cvm, company_name, source_scope, updated_at, last_status) "
    "VALUES (1234, 'MAPPING CO', 'local', 'x', 'success')",
    "INSERT INTO app_settings VALUES ('data_update_start_year', '2018', 'x')",
    "INSERT INTO app_settings VALUES ('refresh_worker_status', '\"idle\"', 'x')",
)


def _make_legacy(path: Path) -> None:
    """A database of the current app: statements in the old tables only, plus analyst work."""
    engine = create_sqlite_engine(f"sqlite:///{path}")
    migrate_schema(engine)
    with engine.begin() as conn:
        ensure_b3_tables(conn)
        conn.execute(text("INSERT INTO companies (cd_cvm, company_name, updated_at) "
                          "VALUES (1234, 'MAPPING CO', 'x'), (5678, 'OTHER CO', 'x')"))
        for statement in (*LEGACY_ROWS.values(), *OLD_DATA):
            conn.execute(text(statement))
    save_mappings(engine)
    engine.dispose()


def _rows(path: Path, sql: str) -> list[tuple]:
    engine = create_sqlite_engine(f"sqlite:///{path}")
    try:
        with engine.connect() as conn:
            return sorted((tuple(row) for row in conn.execute(text(sql))), key=repr)
    finally:
        engine.dispose()


def _table(path: Path, table: str) -> list[tuple]:
    return _rows(path, f"SELECT * FROM {table}")


def _snapshot(path: Path) -> dict[str, list[tuple]]:
    tables = [row[0] for row in _rows(path, "SELECT name FROM sqlite_master WHERE type = 'table' "
                                            "AND name NOT LIKE 'sqlite_%'")]
    return {table: _table(path, table) for table in tables}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _is_legacy(path: Path) -> bool:
    engine = create_sqlite_engine(f"sqlite:///{path}")
    try:
        with engine.connect() as conn:
            return is_legacy_database(conn)
    finally:
        engine.dispose()


@pytest.fixture
def legacy(tmp_path) -> Path:
    path = tmp_path / "db" / "cvm_financials.db"
    path.parent.mkdir()
    _make_legacy(path)
    return path


def test_a_legacy_database_has_financial_data_only_in_the_old_tables(legacy, tmp_path):
    fresh = tmp_path / "fresh.db"
    engine = create_sqlite_engine(f"sqlite:///{fresh}")
    migrate_schema(engine)
    engine.dispose()

    assert _is_legacy(legacy)
    assert not _is_legacy(fresh)  # nothing downloaded yet
    assert not _is_legacy(tmp_path / "unrelated.db")  # no financial tables at all

    # The new tables hold data (a dev-flag dual write): nothing to download again.
    engine = create_sqlite_engine(f"sqlite:///{legacy}")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO accounts VALUES (1, 'DRE', '3.01', 'Receita', 'receita')"))
        conn.execute(text("INSERT INTO data_update_runs (id, kind, state, requested_at) "
                          "VALUES (1, 'company_import', 'success', 'x')"))
        conn.execute(text("INSERT INTO financial_values (cd_cvm, basis, statement, fiscal_year, period, line_id, "
                          "account_id, status, import_run_id) "
                          "VALUES (1234, 'consolidated', 'DRE', 2024, 'FY', '3.01', 1, 'unavailable', 1)"))
    engine.dispose()
    assert not _is_legacy(legacy)


def test_conversion_copies_analyst_work_verifies_counts_and_keeps_the_old_file_as_backup(legacy):
    before = _snapshot(legacy)

    result = convert_legacy_database(legacy, now=NOW)

    backup = Path(result["backup_path"])
    assert backup.parent == legacy.parent and backup.name == "cvm_financials.legacy-20261203T120000Z.db"
    assert sorted(path.name for path in legacy.parent.iterdir()) == sorted([legacy.name, backup.name])
    assert _snapshot(backup) == before  # the old database, whole, as the rollback backup
    for table in COPIED:
        assert _table(legacy, table) == before[table], table
    assert result["copied"] == {
        **{table: len(before[table]) for table in COPIED},
        "app_settings": 1,  # refresh_worker_* keys are worker runtime state, not settings
        "ignored_companies": 1,
    }
    assert result["left_in_backup"] == {"financial_reports": 1, "qa_logs": 1, "company_refresh_status": 2}
    assert result["converted_at"] == "2026-12-03T12:00:00+00:00"

    assert _table(legacy, "financial_reports") == [] and _table(legacy, "qa_logs") == []
    assert _rows(legacy, "SELECT cd_cvm, ignored, ignored_at, ignored_reason FROM company_data_status") == [
        (9512, 1, "2026-10-01", "Delisted")]
    settings = dict(_rows(legacy, "SELECT key, value FROM app_settings"))
    assert settings.keys() == {"data_update_start_year", BACKUP_SETTING}
    assert json.loads(settings[BACKUP_SETTING]) == {
        "file": backup.name, "converted_at": result["converted_at"], "copied": result["copied"],
        "left_in_backup": result["left_in_backup"], "deleted_at": None}
    assert _rows(legacy, "PRAGMA foreign_key_check") == []
    engine = create_sqlite_engine(f"sqlite:///{legacy}")
    with engine.connect() as conn:
        assert schema_version(conn) == LATEST_VERSION
        assert not is_legacy_database(conn)
    engine.dispose()


def test_with_the_cutover_mapping_tables_the_override_periods_are_split(legacy, monkeypatch):
    def cutover(engine):  # what #728's migration will do to a new database
        migrate_schema(engine)
        with engine.begin() as conn:
            for table in MAPPING_TABLES:
                conn.execute(text(f"DROP TABLE {table}"))
            for statement in ADR_0012_DDL:
                conn.execute(text(statement))

    overrides = _table(legacy, "excel_mapping_overrides")
    monkeypatch.setattr(legacy_upgrade, "migrate_schema", cutover)

    result = convert_legacy_database(legacy, now=NOW)

    assert result["copied"]["excel_mapping_overrides"] == len(overrides) == 4
    assert _rows(legacy, "SELECT cd_cvm, fiscal_year, period FROM excel_mapping_overrides") == [
        (1234, 2024, "FY"), (1234, 2024, "Q3"), (1234, None, None), (5678, 2025, "Q1")]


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


@pytest.mark.parametrize("fail", [_fail_copy, _drop_a_table, _fail_swap])
def test_a_forced_failure_leaves_the_old_file_intact(legacy, monkeypatch, fail):
    before, sha = _snapshot(legacy), _sha(legacy)
    message = fail(monkeypatch)

    with pytest.raises(LegacyUpgradeError, match=message) as raised:
        convert_legacy_database(legacy, now=NOW)

    assert "The old database was not changed" in str(raised.value)
    monkeypatch.undo()
    assert {path.name for path in legacy.parent.iterdir()} <= {legacy.name, f"{legacy.name}-wal", f"{legacy.name}-shm"}
    assert _snapshot(legacy) == before
    if fail is not _fail_swap:  # the swap first folds the old file's WAL in: same rows, new header
        assert _sha(legacy) == sha
    assert _is_legacy(legacy)


def _job(scope: str, state: str, finished: datetime) -> dict:
    return {"scope": scope, "state": state, "finished_at": finished.isoformat()}


def _status(path: Path, jobs: list[dict]) -> dict | None:
    engine = create_sqlite_engine(f"sqlite:///{path}")
    try:
        with engine.connect() as conn:
            return legacy_backup_status(conn, path, jobs)
    finally:
        engine.dispose()


def test_the_backup_is_offered_for_deletion_only_after_a_full_data_update_succeeds(legacy):
    result = convert_legacy_database(legacy, now=NOW)
    backup, later = Path(result["backup_path"]), NOW + timedelta(hours=1)

    status = _status(legacy, [])
    assert status == {"path": str(backup), "exists": True, "bytes": backup.stat().st_size,
                      "converted_at": result["converted_at"], "deletable": False}
    for jobs in ([_job("data_update", "partial", later)],  # some companies are only in the backup
                 [_job("retry", "success", later)],
                 [_job("data_update", "success", NOW - timedelta(days=1))]):  # before the conversion
        assert _status(legacy, jobs)["deletable"] is False, jobs
    succeeded = [_job("data_update", "success", later)]
    assert _status(legacy, succeeded)["deletable"] is True

    engine = create_sqlite_engine(f"sqlite:///{legacy}")
    with pytest.raises(LegacyUpgradeError, match="until a full data update succeeds"):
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
    settings.paths.db_path.parent.mkdir(parents=True)
    _make_legacy(settings.paths.db_path)
    monkeypatch.setenv(NEW_TABLES_FLAG, "1")
    monkeypatch.setattr(CVMScraper, "run", lambda *_args, **_kwargs: pytest.fail("the scraper ran"))
    request = RefreshRequest(companies=("1234",), start_year=2024, end_year=2024,
                             policy=RefreshPolicy(skip_complete_company_years=False, enable_fast_lane=False,
                                                  force_refresh=True))

    with pytest.raises(LegacyUpgradeError, match="Upgrade the database"):
        HeadlessRefreshService(settings=settings).execute(request, persist_refresh_status=False)


@pytest.fixture
def sandbox_bridge(tmp_path, monkeypatch):
    """Bridge on a legacy database inside tmp_path, with the dev flag on."""
    import src.financials.read_service as read_service_module
    from desktop.bridge import CVMBridge
    from src.platform.settings import build_settings

    monkeypatch.delenv("CVMANALYTICS_USE_RELEASE_DATA", raising=False)
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv(NEW_TABLES_FLAG, "1")
    settings = build_settings(project_root=tmp_path)
    assert Path(settings.paths.db_path).is_relative_to(tmp_path)
    settings.paths.db_path.parent.mkdir(parents=True)
    _make_legacy(settings.paths.db_path)
    real_service = read_service_module.CVMReadService
    # The upgrade drops the bridge's service; the next one must stay in the sandbox.
    monkeypatch.setattr(read_service_module, "CVMReadService", lambda: real_service(settings=settings))
    bridge = CVMBridge()
    bridge._service = real_service(settings=settings)
    jobs: list[dict] = []
    manager = SimpleNamespace(get_refresh_status=lambda _params: {"items": []}, snapshot_jobs=lambda: jobs)
    bridge._refresh_manager = manager
    yield bridge, settings, jobs, manager
    bridge._reset_bridge_runtime()


def test_the_app_states_the_upgrade_and_waits_for_the_analyst(sandbox_bridge, monkeypatch):
    bridge, settings, jobs, manager = sandbox_bridge
    # The desktop refresh worker polls the file every 2 s through its own engine, also while the new file is
    # built; its pooled connection would block the swap (Windows cannot rename an open file).
    worker = bridge._refresh_worker_engine = create_sqlite_engine(f"sqlite:///{settings.paths.db_path}")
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
    assert upgraded["left_in_backup"]["financial_reports"] == 1
    bridge._refresh_manager = manager  # the upgrade drops the bridge's runtime, as a rebuild does
    backup = bridge.get_local_database_state({})["upgrade"]
    assert backup["required"] is False and backup["backup"]["exists"] is True
    assert backup["backup"]["deletable"] is False
    assert bridge.upgrade_legacy_database({})["ok"] is False  # nothing left to upgrade

    refused = bridge.delete_legacy_database_backup({"confirm": "DELETE"})
    assert refused["ok"] is False and "until a full data update succeeds" in refused["error"]

    jobs.append(_job("data_update", "success", datetime.now(timezone.utc) + timedelta(minutes=1)))
    assert bridge.get_local_database_state({})["upgrade"]["backup"]["deletable"] is True
    assert bridge.delete_legacy_database_backup({})["ok"] is False  # the analyst's explicit confirmation
    deleted = bridge.delete_legacy_database_backup({"confirm": "DELETE"})
    assert deleted["ok"], deleted
    assert not Path(deleted["deleted"]).exists()
    assert bridge.get_local_database_state({})["upgrade"] == {"required": False, "backup": None}


def test_without_the_dev_flag_there_is_no_upgrade(sandbox_bridge, monkeypatch):
    bridge, settings, _jobs, _manager = sandbox_bridge
    monkeypatch.delenv(NEW_TABLES_FLAG)
    before = _snapshot(settings.paths.db_path)

    assert bridge.get_local_database_state({})["upgrade"] == {"required": False, "backup": None}
    refused = bridge.upgrade_legacy_database({})

    assert refused["ok"] is False and "not available" in refused["error"]
    assert _snapshot(settings.paths.db_path) == before


def test_startup_report_states_the_upgrade(tmp_path, monkeypatch):
    from src.platform.settings import build_settings
    from src.platform.startup import collect_startup_report

    monkeypatch.delenv("DATABASE_URL", raising=False)
    settings = build_settings(project_root=tmp_path)
    settings.paths.db_path.parent.mkdir(parents=True)
    _make_legacy(settings.paths.db_path)

    def codes():
        report = collect_startup_report(settings, require_database=True, warn_on_legacy_data=False)
        return {issue.code for issue in report.warnings}

    assert "legacy-financial-database" not in codes()  # the flow is behind the dev flag (#728 ships it)
    monkeypatch.setenv(NEW_TABLES_FLAG, "1")
    assert "legacy-financial-database" in codes()
