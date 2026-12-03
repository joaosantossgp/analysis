"""One data update job store (#726; the only one since #728): migration 4, the worker queue, batch runs, ignore flags."""
from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest
from sqlalchemy import text

from desktop.services import DesktopRefreshJobManager
from src.financials import migrations
from src.financials.database import init_db_tables
from src.platform.db import build_engine, create_sqlite_engine
from src.platform.settings import build_settings
from src.refresh.data_update_store import copy_ignored_from_legacy, set_ignored
from src.refresh.jobs import open_job_repository
from tests.financial_rows import load_v0_31_0_database

NEW_STORE = ("data_update_runs", "data_update_jobs", "data_update_run_log", "company_data_status")


@pytest.fixture
def engine(tmp_path):
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'cvm.db'}")
    init_db_tables(engine)
    yield engine
    engine.dispose()


def _rows(engine, sql: str, **params) -> list[tuple]:
    with engine.connect() as conn:
        return [tuple(row) for row in conn.execute(text(sql), params)]


def test_migration_creates_strict_tables_with_declared_keys(engine):
    with engine.connect() as conn:
        strict = {row[1]: row[5] for row in conn.exec_driver_sql("PRAGMA table_list") if row[1] in NEW_STORE}
        parents = {table: {row[2] for row in conn.exec_driver_sql(f"PRAGMA foreign_key_list({table})")}
                   for table in NEW_STORE}
        views = {row[0] for row in conn.exec_driver_sql("SELECT name FROM sqlite_master WHERE type = 'view'")}
    assert strict == dict.fromkeys(NEW_STORE, 1)
    assert parents == {"data_update_runs": set(), "data_update_jobs": {"data_update_runs"},
                       "data_update_run_log": {"data_update_runs"}, "company_data_status": {"data_update_runs"}}
    assert {"compat_refresh_jobs", "compat_company_refresh_status"} <= views


def test_migration_4_keeps_existing_runs_and_the_rows_that_reference_them(tmp_path, monkeypatch):
    """data_update_runs is rebuilt for its CHECKs: a version-3 database keeps every run, id and reference."""
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'v3.db'}")
    with monkeypatch.context() as patch:
        patch.setattr(migrations, "MIGRATIONS", migrations.MIGRATIONS[:3])
        patch.setattr(migrations, "LATEST_VERSION", 3)
        init_db_tables(engine)
    with engine.begin() as conn:  # what the #723 writer left: a company_import run that values and QA point at
        conn.exec_driver_sql("INSERT INTO companies (cd_cvm, company_name, updated_at) VALUES (4170, 'VALE', 'x')")
        conn.exec_driver_sql("INSERT INTO accounts (id, statement, cd_conta, description, description_norm) "
                             "VALUES (1, 'DRE', '3.01', 'Receita', 'receita')")
        conn.exec_driver_sql("INSERT INTO data_update_runs (id, kind, start_year, end_year, state, requested_at, "
                             "started_at, finished_at, companies_total, companies_done) VALUES "
                             "(7, 'company_import', 2024, 2024, 'succeeded', 't', 't', 't', 1, 1)")
        conn.exec_driver_sql("INSERT INTO financial_values (cd_cvm, basis, statement, fiscal_year, period, line_id, "
                             "account_id, status, import_run_id) VALUES (4170, 'consolidated', 'DRE', 2024, 'FY', "
                             "'3.01', 1, 'unavailable', 7)")
        conn.exec_driver_sql("INSERT INTO qa_events (cd_cvm, basis, statement, type, import_run_id) VALUES "
                             "(4170, 'consolidated', 'DRE', 'UNIT_UNAVAILABLE', 7)")

    migrations.migrate_schema(engine)

    assert _rows(engine, "SELECT id, kind, start_year, end_year, state, requested_at, started_at, finished_at, "
                         "companies_total, companies_done FROM data_update_runs") == [
        (7, "company_import", 2024, 2024, "success", "t", "t", "t", 1, 1)]
    assert _rows(engine, "SELECT import_run_id FROM financial_values UNION ALL SELECT import_run_id FROM qa_events") \
        == [(7,), (7,)]
    with engine.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").all() == []
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1  # turned back on
        assert conn.exec_driver_sql("PRAGMA user_version").scalar() == migrations.LATEST_VERSION
    engine.dispose()


def test_one_active_job_per_company_holds_across_connections(tmp_path):
    """Two processes enqueueing the same company at once: one job, and no orphan run."""
    path = tmp_path / "cvm.db"
    engines = [create_sqlite_engine(f"sqlite:///{path}") for _ in range(2)]
    init_db_tables(engines[0])
    barrier, results = threading.Barrier(2), []

    def enqueue(engine):
        repository = open_job_repository(engine)
        barrier.wait()
        results.append(repository.enqueue_job(cd_cvm=4170, company_name="VALE", source_scope="on_demand",
                                              start_year=2024, end_year=2024))

    threads = [threading.Thread(target=enqueue, args=(engine,)) for engine in engines]
    [thread.start() for thread in threads]
    [thread.join(10) for thread in threads]

    assert sorted(result is None for result in results) == [False, True]
    assert _rows(engines[0], "SELECT count(*) FROM data_update_jobs") == [(1,)]
    assert _rows(engines[0], "SELECT count(*) FROM data_update_runs") == [(1,)]
    [engine.dispose() for engine in engines]


def test_a_queued_job_is_claimed_once_by_concurrent_workers(tmp_path):
    path = tmp_path / "cvm.db"
    engines = [create_sqlite_engine(f"sqlite:///{path}") for _ in range(4)]
    init_db_tables(engines[0])
    queued = open_job_repository(engines[0]).enqueue_job(cd_cvm=4170, company_name="VALE", source_scope="on_demand",
                                                         start_year=2024, end_year=2024)
    barrier, claims = threading.Barrier(len(engines)), []

    def claim(index, engine):
        repository = open_job_repository(engine)
        barrier.wait()
        claims.append(repository.claim_next_job(worker_id=f"worker-{index}"))

    threads = [threading.Thread(target=claim, args=pair) for pair in enumerate(engines)]
    [thread.start() for thread in threads]
    [thread.join(10) for thread in threads]

    won = [job for job in claims if job is not None]
    assert [job.id for job in won] == [queued.id]
    assert _rows(engines[0], "SELECT state, attempt_count FROM data_update_jobs") == [("running", 1)]
    assert _rows(engines[0], "SELECT state FROM data_update_runs") == [("running",)]
    [engine.dispose() for engine in engines]


def test_batch_runs_persist_in_the_database_and_a_restart_marks_them_interrupted(tmp_path):
    settings = build_settings(project_root=tmp_path)
    settings.paths.db_path.parent.mkdir(parents=True)
    engine = build_engine(settings)
    init_db_tables(engine)

    class _Read:
        def list_companies(self, **_):
            return SimpleNamespace(items=(SimpleNamespace(cd_cvm=4170), SimpleNamespace(cd_cvm=9512)))

        def list_refresh_status(self):
            return ()

        def _load_complete_annual_years_map(self, cd_cvms, *, start_year, end_year):
            return {}

    def manager():
        return DesktopRefreshJobManager(settings=settings, read_service=_Read(), autostart=False)

    first = manager()
    dispatch = first.request_refresh({"mode": "missing", "scope": "data_update", "company_ids": [4170, 9512],
                                      "start_year": 2024, "end_year": 2024})
    failed = first.record_failed_start(scope="retry", error="Could not reach CVM.")

    assert dispatch["status"] == "queued" and dispatch["job_id"].isdigit()
    assert _rows(engine, "SELECT id, kind, mode, state, companies_total FROM data_update_runs ORDER BY id") == [
        (int(dispatch["job_id"]), "data_update", "missing", "queued", 2),
        (int(failed), "retry", "missing", "error", 0)]

    restarted = manager().get_refresh_status({"job_id": dispatch["job_id"]})

    assert restarted["state"] == "interrupted"
    assert restarted["log_lines"][-1] == "The app closed before the data update finished."
    assert _rows(engine, "SELECT state FROM data_update_runs WHERE id = :id", id=int(dispatch["job_id"])) == [
        ("interrupted",)]
    assert _rows(engine, "SELECT message FROM data_update_run_log WHERE run_id = :id ORDER BY position",
                 id=int(dispatch["job_id"]))[-1] == ("The app closed before the data update finished.",)
    assert not list(tmp_path.rglob("refresh_jobs.json"))  # no file store since #728
    engine.dispose()


def test_the_ignore_flags_the_upgrade_copies(tmp_path, engine):
    """#727 attaches the legacy database and runs IGNORED_FROM_LEGACY_SQL: only the analyst's flags move."""
    legacy_path = load_v0_31_0_database(tmp_path / "legacy.db")
    legacy = create_sqlite_engine(f"sqlite:///{legacy_path}")
    init_db_tables(legacy)  # what start-up does to a legacy file: up to migration 4, the old tables kept
    with legacy.begin() as conn:
        conn.exec_driver_sql(
            "INSERT INTO company_refresh_status (cd_cvm, company_name, last_status, last_error, updated_at, ignored, "
            "ignored_at, ignored_reason, job_id, progress_message) VALUES "
            "(1, 'A', 'error', 'boom', '2026-01-02', 1, '2026-01-01', 'not covered', 'j1', 'old progress'), "
            "(2, 'B', 'success', NULL, '2026-01-02', 0, NULL, NULL, NULL, NULL), "
            "(3, 'C', NULL, NULL, NULL, 1, '2026-01-03', NULL, NULL, NULL)")
        set_ignored(conn, cd_cvm=4, ignored=True, ignored_at="2026-01-04", reason="set before the upgrade",
                    updated_at="2026-01-04")  # by this app, while the legacy file was open
    legacy.dispose()
    with engine.begin() as conn:  # a flag already set in the new database is updated, not duplicated
        set_ignored(conn, cd_cvm=3, ignored=False, ignored_at=None, reason=None, updated_at="2026-02-01")

    for _ in range(2):  # idempotent
        with engine.connect() as conn:
            conn.exec_driver_sql("ATTACH DATABASE ? AS legacy", (str(legacy_path),))
            expected = copy_ignored_from_legacy(conn, converted_at="2026-03-01")
            conn.commit()
            conn.exec_driver_sql("DETACH DATABASE legacy")

    assert expected == 4  # 9512 of the fixture, 1, 3 and 4
    assert _rows(engine, "SELECT cd_cvm, ignored, ignored_at, ignored_reason, last_status, last_error, last_run_id "
                         "FROM company_data_status ORDER BY cd_cvm") == [
        (1, 1, "2026-01-01", "not covered", None, None, None),
        (3, 1, "2026-01-03", None, None, None, None),
        (4, 1, "2026-01-04", "set before the upgrade", None, None, None),
        (9512, 1, "2026-10-01", "Delisted", None, None, None)]


def test_a_database_rebuild_restores_the_ignore_flags_it_read(tmp_path):
    """``reset_local_database`` reads the flags, recreates the file, then writes them back (#726: company_data_status)."""
    from desktop.bridge import CVMBridge

    old, new = (create_sqlite_engine(f"sqlite:///{tmp_path / name}") for name in ("old.db", "new.db"))
    for engine in (old, new):
        init_db_tables(engine)
    with old.begin() as conn:
        set_ignored(conn, cd_cvm=2437, ignored=True, ignored_at="2026-01-01", reason="Not covered", updated_at="x")
        set_ignored(conn, cd_cvm=9512, ignored=False, ignored_at=None, reason=None, updated_at="x")

    kept = CVMBridge._read_ignored_companies(old)
    CVMBridge._restore_ignored_companies(new, kept)

    assert kept == [{"cd_cvm": 2437, "ignored_at": "2026-01-01", "ignored_reason": "Not covered"}]
    assert _rows(new, "SELECT cd_cvm, ignored, ignored_at, ignored_reason FROM company_data_status") == [
        (2437, 1, "2026-01-01", "Not covered")]
    old.dispose()
    new.dispose()


def test_dev_job_tools_use_the_new_store(tmp_path, monkeypatch):
    from desktop.bridge import CVMBridge
    from src.financials.read_service import CVMReadService

    settings = build_settings(project_root=tmp_path)
    settings.paths.db_path.parent.mkdir(parents=True)
    bridge = CVMBridge()
    bridge._service = CVMReadService(settings=settings)
    init_db_tables(bridge._service.engine)

    simulated = bridge.dev_simulate_refresh({"mode": "fail"})
    raw = bridge.dev_get_raw_state({})

    assert simulated["ok"] and simulated["job_id"].isdigit()
    assert [(job["id"], job["cd_cvm"], job["state"], job["error_message"]) for job in raw["refresh_jobs"]] == [
        (simulated["job_id"], 99999999, "error", "[dev_simulate] Simulated failure")]
    assert bridge.dev_reset_jobs({}) == {"ok": True}
    assert bridge.dev_get_raw_state({})["refresh_jobs"] == []
    assert _rows(bridge._service.engine, "SELECT count(*) FROM data_update_jobs") == [(0,)]
    bridge._service.engine.dispose()
