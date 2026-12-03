from __future__ import annotations

import threading
from types import SimpleNamespace

from desktop.bridge import CVMBridge
from desktop.services import DesktopRefreshJobManager
from src.companies.universe import CompanyUniverseEntry, CompanyUniverseSelection
from src.financials.read_service import resolve_refresh_batch_selection
from src.platform.contracts import RefreshResult
from src.platform.settings import build_settings
from tests.financial_rows import seed_database


def _entry(cd_cvm, name, ticker):
    return CompanyUniverseEntry(
        cd_cvm=cd_cvm, ticker=ticker, company_name=name, market_cap=None,
        market_cap_rank=None, source="cvm_company_catalog", source_date=None,
    )


class _Onboarding:
    def __init__(self, entries):
        self.entries = entries
        self.calls = []

    def get_company_universe_by_preset(self, preset, *, refresh_catalog=False):
        self.calls.append((preset, refresh_catalog))
        return CompanyUniverseSelection(preset=preset, entries=tuple(self.entries), source="cvm_company_catalog", source_date=None)


class _Manager:
    def __init__(self):
        self.params = None

    def request_refresh(self, params):
        self.params = params
        return {"status": "running", "job_id": "job-1", "queued": len(params["company_ids"])}


def _bridge(tmp_path, entries):
    bridge = CVMBridge()
    bridge._onboarding_service = _Onboarding(entries)
    bridge._refresh_manager = _Manager()
    bridge._service = SimpleNamespace(settings=build_settings(project_root=tmp_path), invalidate_read_caches=lambda: None)
    bridge._resolve_data_update_settings = lambda: {
        "universe_preset": "top_200", "batch_size": 100, "retry_failed": True,
        "recompute_coverage": True, "start_year": 2022, "end_year": 2026,
    }
    return bridge


def test_data_update_targets_all_active_companies_with_tickers_first(tmp_path):
    entries = [_entry(1, "ZETA SA", "ZETA3"), _entry(2, "ALFA SA", None), _entry(3, "BETA SA", "BETA3"), _entry(4, "AURA SA", None)]
    bridge = _bridge(tmp_path, entries)

    response = bridge.start_data_update({})

    assert bridge._onboarding_service.calls == [("all", True)]
    params = bridge._refresh_manager.params
    assert params["company_ids"] == [3, 1, 2, 4]
    assert "limit" not in params
    assert params["scope"] == "data_update"
    assert (params["start_year"], params["end_year"]) == (2022, 2026)
    assert response["status"] == "running"


def test_data_update_ignores_legacy_preset_and_batch_inputs(tmp_path):
    entries = [_entry(index, f"CO {index:03d}", None) for index in range(1, 701)]
    bridge = _bridge(tmp_path, entries)

    bridge.start_data_update({"universe_preset": "top_200", "batch_size": 50})

    params = bridge._refresh_manager.params
    assert len(params["company_ids"]) == 700
    assert bridge._onboarding_service.calls == [("all", True)]


def test_batch_selection_keeps_requested_company_order():
    class _Read:
        def list_companies(self, **_):
            return SimpleNamespace(items=tuple(SimpleNamespace(cd_cvm=code) for code in (1, 2, 3)))

        def list_refresh_status(self):
            return ()

        def _load_complete_annual_years_map(self, cd_cvms, *, start_year, end_year):
            return {}

    selection = resolve_refresh_batch_selection(
        _Read(), {"company_ids": [3, 1, 2], "start_year": 2022, "end_year": 2026}, mode="full", default_start_year=2010,
    )
    assert selection.companies == ("3", "1", "2")


class _CapturingRefresh:
    def __init__(self):
        self.request = None

    def execute(self, request, **_):
        self.request = request
        return RefreshResult(request=request, companies=(), planning_stats={})


def _run_job_with_scope(tmp_path, scope):
    settings = build_settings(project_root=tmp_path)
    seed_database(settings.paths.db_path)  # the job manager stores its runs there (#726)
    refresh = _CapturingRefresh()

    class _Read:
        def list_companies(self, **_):
            return SimpleNamespace(items=(SimpleNamespace(cd_cvm=9512),))

        def list_refresh_status(self):
            return ()

        def _load_complete_annual_years_map(self, cd_cvms, *, start_year, end_year):
            return {}

    manager = DesktopRefreshJobManager(
        settings=settings, read_service=_Read(), refresh_service=refresh, autostart=False,
    )
    dispatch = manager.request_refresh({"mode": "missing", "scope": scope, "company_ids": [9512], "start_year": 2022, "end_year": 2026})
    manager._run_job(dispatch["job_id"], threading.Event())
    return refresh.request


def test_data_update_honors_the_history_range(tmp_path):
    request = _run_job_with_scope(tmp_path, "data_update")
    assert request.policy.enable_fast_lane is False
    assert request.policy.reuse_catalog_snapshot is True
    assert (request.start_year, request.end_year) == (2022, 2026)


def test_other_missing_mode_batches_keep_the_fast_lane(tmp_path):
    request = _run_job_with_scope(tmp_path, None)
    assert request.policy.enable_fast_lane is True


from src.platform.contracts import CompanyRefreshResult


def _company(code, status):
    return CompanyRefreshResult(
        company_name=f"CO {code}", cvm_code=code, requested_years=(2024,), years_processed=(),
        rows_inserted=0, status=status, attempts=1, error=None if status == "success" else "boom",
    )


class _ScriptedRefresh:
    """Returns one scripted result per execute call, recording requested companies."""

    def __init__(self, *rounds):
        self.rounds = list(rounds)
        self.calls = []

    def execute(self, request, **_):
        self.calls.append(tuple(request.companies))
        statuses = self.rounds.pop(0)
        companies = tuple(_company(int(code), statuses.get(int(code), "success")) for code in request.companies)
        return RefreshResult(request=request, companies=companies, planning_stats={})


def _manager(tmp_path, refresh, finished=None):
    class _Read:
        def list_companies(self, **_):
            return SimpleNamespace(items=tuple(SimpleNamespace(cd_cvm=code) for code in (1, 2, 3)))

        def list_refresh_status(self):
            return ()

        def _load_complete_annual_years_map(self, cd_cvms, *, start_year, end_year):
            return {}

    settings = build_settings(project_root=tmp_path)
    if not settings.paths.db_path.exists():
        seed_database(settings.paths.db_path)  # the job manager stores its runs there (#726)
    return DesktopRefreshJobManager(
        settings=settings, read_service=_Read(), refresh_service=refresh, autostart=False, on_job_finished=finished,
    )


def _run(manager, scope="data_update"):
    dispatch = manager.request_refresh({"mode": "missing", "scope": scope, "company_ids": [1, 2, 3], "start_year": 2024, "end_year": 2024})
    manager._run_job(dispatch["job_id"], threading.Event())
    return manager.snapshot_jobs()[0]


def test_failed_companies_are_retried_once_inside_the_data_update(tmp_path):
    refresh = _ScriptedRefresh({2: "error"}, {})
    job = _run(_manager(tmp_path, refresh))
    assert refresh.calls == [("1", "2", "3"), ("2",)]
    assert job["state"] == "success"
    assert job["failures"] == 0


def test_a_run_with_some_failed_companies_ends_partial(tmp_path):
    refresh = _ScriptedRefresh({2: "error"}, {2: "error"})
    job = _run(_manager(tmp_path, refresh))
    assert job["state"] == "partial"
    assert job["failures"] == 1


def test_a_run_where_every_company_failed_ends_in_error(tmp_path):
    refresh = _ScriptedRefresh({1: "error", 2: "error", 3: "error"}, {1: "error", 2: "error", 3: "error"})
    assert _run(_manager(tmp_path, refresh))["state"] == "error"


def test_the_job_refreshes_reads_when_it_finishes(tmp_path):
    finished = []
    _run(_manager(tmp_path, _ScriptedRefresh({}), finished=lambda job_id: finished.append(job_id)))
    assert len(finished) == 1


def test_job_store_keeps_only_recent_finished_jobs(tmp_path):
    manager = _manager(tmp_path, _ScriptedRefresh(*([{}] * 60)))
    for _ in range(60):
        _run(manager, scope="retry")
    assert len(manager.snapshot_jobs()) <= DesktopRefreshJobManager.MAX_STORED_JOBS
    restarted = _manager(tmp_path, _ScriptedRefresh())  # loads the latest runs of data_update_runs (#726)
    assert len(restarted.snapshot_jobs()) == DesktopRefreshJobManager.MAX_STORED_JOBS


def test_light_job_reader_never_rewrites_the_store(tmp_path, monkeypatch):
    import sqlite3

    from src.platform.db import create_sqlite_engine
    from src.refresh.data_update_store import BatchRunStore

    bridge = CVMBridge()
    settings = build_settings(project_root=tmp_path)
    bridge._service = SimpleNamespace(settings=settings)
    seed_database(settings.paths.db_path)
    engine = create_sqlite_engine(f"sqlite:///{settings.paths.db_path}")
    run_id = BatchRunStore(engine).insert({"state": "running", "created_at": "2026", "scope": "data_update"})
    engine.dispose()
    monkeypatch.setattr("src.platform.settings.get_settings", lambda: settings)

    jobs = bridge._load_refresh_jobs_light()

    assert jobs[run_id]["state"] == "interrupted"  # no job manager in this process: nothing runs here
    with sqlite3.connect(settings.paths.db_path) as conn:
        assert conn.execute("SELECT state FROM data_update_runs WHERE id = ?", (int(run_id),)).fetchone() == ("running",)


def test_eta_uses_the_whole_company_phase_not_the_current_stage(tmp_path, monkeypatch):
    # #578: the stage alternates process_data <-> persist_reports for every company.
    from datetime import datetime, timezone

    from src.platform.contracts import RefreshProgressUpdate
    from src.refresh.local_database_state import derive_local_database_state

    clock = {"now": "2026-11-25T12:00:00+00:00"}
    monkeypatch.setattr(DesktopRefreshJobManager, "_now_iso", staticmethod(lambda: clock["now"]))
    manager = _manager(tmp_path, _ScriptedRefresh())
    job_id = manager.request_refresh(
        {"mode": "missing", "scope": "data_update", "company_ids": [1, 2, 3], "start_year": 2024, "end_year": 2024}
    )["job_id"]
    for minute, stage in ((0, "download_extract"), (10, "process_data"), (20, "persist_reports"), (30, "process_data"), (40, "persist_reports")):
        clock["now"] = f"2026-11-25T12:{minute:02d}:00+00:00"
        manager._handle_stage(job_id, RefreshProgressUpdate(stage=stage, current=1, total=1, message=stage))
    manager._update_job(job_id, state="running", processed=1, queued=3)

    state = derive_local_database_state(
        has_statements=False, jobs=manager.snapshot_jobs(), now=datetime(2026, 11, 25, 13, 0, tzinfo=timezone.utc)
    )

    # Company phase began 12:10: 1 company in 3000 s, 2 left -> 6000 s (not 2400 s from the 12:40 stage).
    assert state["run"]["eta_seconds"] == 6000


def test_unreachable_cvm_on_start_is_a_failed_data_update(tmp_path):
    # #580: CVM unreachable before any company is queued must read as Failed everywhere, not Empty.
    from src.companies.catalog import CompanyCatalogUnavailableError

    class _UnreachableOnboarding:
        def get_company_universe_by_preset(self, preset, *, refresh_catalog=False):
            raise CompanyCatalogUnavailableError("Catalog refresh failed. The previous local snapshot has been preserved.")

    bridge = _bridge(tmp_path, [])
    bridge._onboarding_service = _UnreachableOnboarding()
    bridge._refresh_manager = _manager(tmp_path, _ScriptedRefresh())

    response = bridge.start_data_update({})
    state = bridge.get_local_database_state({})

    expected = "Could not reach CVM to get the company list. Nothing was downloaded."
    assert response["status"] == "error"
    assert response["message"] == expected
    assert state["state"] == "failed"
    assert state["last_run"]["error"] == expected
    assert state["last_run"]["scope"] == "data_update"
