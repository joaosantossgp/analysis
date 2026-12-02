"""Every data update surface shows the same with the dev flag off and on (#726).

The same scripted scenarios run twice, each in a fresh data root: on the current job store
(``refresh_jobs``, ``refresh_jobs.json``, ``company_refresh_status``) and, with
``CVMANALYTICS_DEV_NEW_FINANCIAL_TABLES=1``, on ``data_update_runs``, ``data_update_jobs`` and
``company_data_status``. The public DTOs of the bridge, the read service and the HTTP routes are
compared after each step, ignoring ids and timestamps. Offline: CVM imports are the Vale 2024
fixture through the real reader and writer; every other company outcome is scripted.
"""
from __future__ import annotations

import itertools
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from apps.api.app.dependencies import clear_api_ready_cache
from apps.api.app.main import create_app
from desktop.bridge import CVMBridge
from desktop.services import DesktopRefreshJobManager, IntelligentSelectorService
from src.companies.catalog import CompanyCatalogUnavailableError
from src.companies.universe import CompanyUniverseEntry, CompanyUniverseSelection
from src.financials.database import init_db_tables
from src.financials.financial_tables import NEW_TABLES_FLAG, new_tables_enabled
from src.financials.read_service import resolve_refresh_batch_selection
from src.financials.scraper import CVMScraper
from src.financials.standardizer import AccountStandardizer
from src.platform.contracts import RefreshProgressUpdate
from src.platform.db import build_engine
from src.platform.settings import build_settings, get_settings
from src.refresh.job_worker import RefreshJobWorker, RefreshWorkerConfig
from src.refresh.service import HeadlessRefreshService
from test_financial_tables import REPO, VALE_ROWS, _write_zips

COMPANIES = {4170: ("VALE", "VALE3"), 9512: ("PETROBRAS", "PETR4"), 1023: ("BANCO X", None),
             3000: ("TERCEIRA SA", None), 2437: ("IGNORADA SA", None)}
LEGACY_STORE = ("refresh_jobs", "refresh_job_enqueue_counter", "company_refresh_status")
NEW_STORE = ("data_update_runs", "data_update_jobs", "data_update_run_log", "company_data_status")
# Ids, timestamps, durations and the two data roots differ by construction.
_VOLATILE_KEY = re.compile(r"(^id$|_id$|_at$|seconds|_pct$|^generated|size_bytes|^updated$|^db_path$|^data_root$)")


def _plain(value, key=""):
    """Ids and timestamps by presence only; durations in messages blanked."""
    if isinstance(value, dict):
        return {k: _plain(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v, key) for v in value]
    if hasattr(value, "__dataclass_fields__"):
        return _plain(dict(vars(value)), key)
    if _VOLATILE_KEY.search(key):
        return value is not None
    if isinstance(value, str):
        return re.sub(r"[\d.]+ ms\b", "N ms", value)
    return value


def _sorted(items):
    return sorted(items, key=repr)


class World:
    """One data root, one store: drives the bridge, the worker and the HTTP adapter like the app does."""

    def __init__(self, root: Path, monkeypatch, flag: bool):
        self.root, self.monkeypatch = root, monkeypatch
        for name, path in {"CVM_DATA_DIR": root / "data", "CVM_OUTPUT_DIR": root / "output",
                           "CVM_LOG_DIR": root / "output" / "logs"}.items():
            monkeypatch.setenv(name, str(path))
        if flag:
            monkeypatch.setenv(NEW_TABLES_FLAG, "1")
        else:
            monkeypatch.delenv(NEW_TABLES_FLAG, raising=False)
        get_settings.cache_clear()  # the bridge reads its paths through it
        self.settings = build_settings()
        self.settings.paths.db_path.parent.mkdir(parents=True, exist_ok=True)
        engine = build_engine(self.settings)
        init_db_tables(engine)
        with engine.begin() as conn:
            for cd_cvm, (name, ticker) in COMPANIES.items():
                conn.execute(text("INSERT INTO companies (cd_cvm, company_name, ticker_b3, is_active, updated_at) "
                                  "VALUES (:cd, :name, :ticker, 1, '2026-01-01T00:00:00')"),
                             {"cd": cd_cvm, "name": name, "ticker": ticker})
        engine.dispose()
        self.importer = CVMScraper(settings=self.settings, data_dir=str(self.settings.paths.input_dir))
        self.importer.standardizer = AccountStandardizer(str(REPO / "data/import/canonical_accounts.csv"))
        _write_zips(Path(self.importer.raw_dir), VALE_ROWS)
        self.outcomes = {4170: "success", 9512: "error", 1023: "no_data", 3000: "no_data"}
        self.reached, self.release = threading.Event(), threading.Event()
        world = self

        class _Scraper:
            """CVMScraper.run for the refresh service: Vale is really imported, the rest is scripted."""

            def __init__(self, *_, **__):
                self.reuse_catalog_snapshot = False

            def run(self, companies, start_year, end_year, company_year_overrides=None, progress_callback=None,
                    stage_callback=None, should_cancel=None):
                return world._scripted_run(companies, progress_callback, stage_callback, should_cancel)

        monkeypatch.setattr("src.refresh.service.CVMScraper", _Scraper)
        # Batch jobs carry second-resolution times; a clock that ticks per call keeps runs in a stable order.
        clock = itertools.count()
        start = datetime.now(timezone.utc).replace(microsecond=0)
        monkeypatch.setattr("src.refresh.batch_jobs.now_iso_seconds",
                            lambda: (start + timedelta(seconds=next(clock))).isoformat())
        monkeypatch.setattr("src.companies.identity.CompanyIdentityResolver.resolve", lambda *_: None)
        monkeypatch.setattr(IntelligentSelectorService, "load_active_universe", lambda _self: [
            {"cd_cvm": cd_cvm, "company_name": name} for cd_cvm, (name, _) in COMPANIES.items()])
        self.bridges: list[CVMBridge] = []
        self.bridge = self.new_bridge()

    def _scripted_run(self, companies, progress_callback, stage_callback, should_cancel):
        payload = {}
        if stage_callback:
            stage_callback(RefreshProgressUpdate(stage="download_extract", current=1, total=1, message="Downloaded."))
        for index, code in enumerate(companies, 1):
            if should_cancel and should_cancel():
                break
            outcome = self.outcomes[int(code)]
            if outcome == "block":  # a run stopped mid-way by the test
                self.reached.set()
                self.release.wait(20)
                if should_cancel and should_cancel():
                    break
                outcome = "error"
            if progress_callback:
                progress_callback(index, len(companies), f"Processing {code}")
            if stage_callback:
                stage_callback(RefreshProgressUpdate(stage="persist_reports", current=index, total=len(companies),
                                                     message=f"Saved {code}."))
            rows = 0
            if outcome == "success":
                reports, qa = self.importer.process_all_reports(self.importer.process_data(4170, [2024]))
                rows = self.importer.persist_reports("VALE", 4170, reports, qa)
            payload[str(code)] = {
                "company_name": COMPANIES[int(code)][0], "cvm_code": int(code), "requested_years": [2024],
                "years_processed": [2024] if outcome == "success" else [], "rows_inserted": rows,
                "status": outcome, "attempts": 1, "error": "CVM returned HTTP 503" if outcome == "error" else None,
            }
        return payload

    def new_bridge(self, *, live_manager: bool = False) -> CVMBridge:
        """A new process: nothing in memory. ``live_manager`` builds a manager that does not start runs."""
        bridge = CVMBridge()
        entries = [CompanyUniverseEntry(cd_cvm=cd, ticker=ticker, company_name=name, market_cap=None,
                                        market_cap_rank=None, source="cvm_company_catalog", source_date=None)
                   for cd, (name, ticker) in COMPANIES.items() if cd != 2437]

        class _Onboarding:
            fail = False

            def get_company_universe_by_preset(self, preset, *, refresh_catalog=False):
                if self.fail:
                    raise CompanyCatalogUnavailableError("offline")
                return CompanyUniverseSelection(preset=preset, entries=tuple(entries), source="cvm_company_catalog",
                                                source_date=None)

        bridge._onboarding_service = _Onboarding()
        if live_manager:
            bridge._refresh_manager = DesktopRefreshJobManager(read_service=bridge._svc(), autostart=False,
                                                               on_job_finished=bridge._on_refresh_job_finished)
        self.bridges.append(bridge)
        return bridge

    def worker(self) -> RefreshJobWorker:
        svc = self.bridge._svc()
        return RefreshJobWorker(settings=svc.settings, repository=svc.refresh_job_repository,
                                refresh_service=HeadlessRefreshService(settings=svc.settings),
                                config=RefreshWorkerConfig(worker_id="worker", lease_seconds=60))

    def http(self, method: str, path: str):
        clear_api_ready_cache()
        with TestClient(create_app(settings=self.settings, read_service=self.bridge._svc())) as client:
            response = client.request(method, path)
        return {"status_code": response.status_code, "body": response.json()}

    def wait_terminal(self, bridge: CVMBridge, job_id: str) -> None:
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if bridge.get_refresh_status({"job_id": job_id})["state"] in DesktopRefreshJobManager.TERMINAL_STATES:
                return
            time.sleep(0.02)
        raise AssertionError(f"run {job_id} did not finish")

    def backdate_running_jobs(self) -> None:
        """The worker died: its running job's heartbeat is older than any lease."""
        table = "data_update_jobs" if new_tables_enabled() else "refresh_jobs"
        with self.bridge._svc().engine.begin() as conn:
            conn.execute(text(f"UPDATE {table} SET started_at = '2000-01-01T00:00:00+00:00', "
                              "heartbeat_at = '2000-01-01T00:00:00+00:00' WHERE state = 'running'"))

    def observe(self, bridge: CVMBridge, job_ids: dict[str, str]) -> dict:
        """Every surface that shows data update state. Never creates a job manager."""
        svc = bridge._svc()
        svc.invalidate_read_caches()
        bridge._clear_data_coverage_cache()
        jobs = bridge.get_refresh_status({})
        assert "items" in jobs, jobs.get("error")
        return {
            "get_refresh_status": _sorted(_plain(jobs)["items"]),
            "get_refresh_status.job": {label: _plain(bridge.get_refresh_status({"job_id": job_id}))
                                       for label, job_id in job_ids.items()},
            "list_refresh_status": _plain([item.to_dict() for item in svc.list_refresh_status()]),
            "get_local_database_state": _plain(bridge.get_local_database_state({})),
            "get_data_coverage": _plain(bridge.get_data_coverage({})),
            "get_data_update_settings": _plain(bridge.get_data_update_settings({})),
            "get_database_diagnostics": _plain(bridge.get_database_diagnostics({})),
            "refresh_worker": _plain(bridge._refresh_worker_runtime_status()),
            "failed_selection": _plain(resolve_refresh_batch_selection(
                svc, {"mode": "failed", "start_year": 2010, "end_year": 2026}, mode="failed", default_start_year=2010)),
            "http.refresh_status": _plain(self.http("GET", "/refresh-status")),
        }

    def close(self) -> None:
        get_settings.cache_clear()
        self.release.set()
        self.importer.db._engine.dispose()
        for bridge in self.bridges:
            if bridge._service is not None:
                bridge._service.engine.dispose()


def _scenarios(world: World) -> list[tuple[str, dict]]:
    """The scripted steps; each step records what its actions returned and what every surface shows after."""
    steps, ids = [], {}
    bridge = world.bridge

    def step(label, **returned):
        steps.append((label, {"returned": _plain(returned), "surfaces": world.observe(bridge, ids)}))

    # Single-company updates through the persistent worker queue.
    dispatch = bridge.request_refresh({"cd_cvm": 4170})
    ids["vale"] = dispatch["job_id"]
    step("worker.queued", dispatch=dispatch)
    step("worker.success", ran=world.worker().run_once())
    # No year of the range can be published yet: nothing is queued.
    step("worker.already_current", dispatch=bridge.request_refresh({"cd_cvm": 4170, "start_year": 2099,
                                                                    "end_year": 2099}))
    http_dispatch = world.http("POST", "/companies/9512/request-refresh")
    ids["petrobras"] = http_dispatch["body"]["job_id"]
    dispatch = bridge.request_refresh({"cd_cvm": 1023})
    ids["banco"] = dispatch["job_id"]
    step("worker.two_queued", http=http_dispatch, dispatch=dispatch,
         duplicate=bridge.request_refresh({"cd_cvm": 9512}), http_duplicate=world.http(
             "POST", "/companies/9512/request-refresh"))
    step("worker.failure", ran=world.worker().run_once())
    step("worker.no_data", ran=world.worker().run_once())

    # A failure retry as a batch run; it fails again.
    dispatch = bridge.start_data_update({"mode": "failed"})
    ids["retry_batch"] = dispatch["job_id"]
    world.wait_terminal(bridge, dispatch["job_id"])
    step("batch.retry_failed", dispatch=dispatch)

    world.outcomes[9512] = "no_data"
    dispatch = bridge.request_refresh({"cd_cvm": 9512})
    ids["petrobras_retry"] = dispatch["job_id"]
    step("worker.retry_after_failure", dispatch=dispatch, ran=world.worker().run_once())

    # A data update cancelled mid-run, with a single-company update requested while it runs.
    world.outcomes[1023] = "block"
    dispatch = bridge.start_data_update({})
    ids["cancelled_update"] = dispatch["job_id"]
    assert world.reached.wait(20)
    step("batch.running", dispatch=dispatch)
    dispatch = bridge.request_refresh({"cd_cvm": 3000})
    ids["terceira"] = dispatch["job_id"]
    step("batch.running_with_worker_job", dispatch=dispatch)
    cancel = bridge.cancel_refresh({"job_id": ids["cancelled_update"]})
    world.release.set()
    world.wait_terminal(bridge, ids["cancelled_update"])
    step("batch.cancelled", cancel=cancel, cancel_unknown=bridge.cancel_refresh({"job_id": ids["terceira"]}))
    step("worker.after_batch", ran=world.worker().run_once())

    # A full data update where one company keeps failing after the in-run retry; another company
    # has a queued single-company job when the data update records its result.
    world.outcomes[1023] = "error"
    dispatch = bridge.request_refresh({"cd_cvm": 3000})
    ids["terceira_queued"] = dispatch["job_id"]
    step("worker.queued_before_batch", dispatch=dispatch)
    dispatch = bridge.start_data_update({})
    ids["partial_update"] = dispatch["job_id"]
    world.wait_terminal(bridge, dispatch["job_id"])
    step("batch.partial", dispatch=dispatch)
    step("worker.queued_after_batch", ran=world.worker().run_once())

    # A running job with progress; then the worker dies, a restarted app shows it stalled and recovers it.
    dispatch = bridge.request_refresh({"cd_cvm": 3000})
    ids["terceira_stale"] = dispatch["job_id"]
    repository = bridge._svc().refresh_job_repository
    claimed = repository.claim_next_job(worker_id="dead-worker")
    repository.update_progress(job_id=claimed.id, stage="download_extract", current=2, total=10,
                               message="Downloaded DFP 2024.")
    step("worker.running", dispatch=dispatch)
    world.backdate_running_jobs()
    bridge = world.new_bridge()
    step("worker.stale_after_restart", claimed=claimed is not None)
    step("worker.recovered", ran=world.worker().run_once())

    # The app closes mid data update: the live run, then a restart without and with a job manager.
    live = world.new_bridge(live_manager=True)
    dispatch = live.start_data_update({})
    ids["interrupted_update"] = dispatch["job_id"]
    live._refresh_manager._update_job(dispatch["job_id"], state="running", status="running",
                                      started_at="2026-12-02T10:00:00+00:00", stage="process_data",
                                      companies_started_at="2026-12-02T10:00:05+00:00", processed=1,
                                      progress_current=1, progress_total=4, current_cvm=9512,
                                      log_line="Processing 9512")
    bridge = live
    step("batch.live_mid_run", dispatch=dispatch)
    bridge = world.new_bridge()
    step("restart.no_manager")
    bridge._refresh()
    step("restart.manager")

    # Ignored companies, one never updated and one with a result.
    ignored = [bridge.set_company_ignored({"cd_cvm": 2437, "ignored": True, "reason": "Not covered",
                                           "company_name": "IGNORADA SA"}),
               bridge.set_company_ignored({"cd_cvm": 9512, "ignored": True, "reason": "Duplicate listing"})]
    step("ignored", ignored=ignored)

    # A data update that could not start.
    bridge._onboarding_service.fail = True
    step("failed_start", dispatch=bridge.start_data_update({}))

    # What a database rebuild keeps: the analyst's ignore flags, read before and written after the new file.
    kept = bridge._read_ignored_companies(bridge._svc().engine)
    step("database_rebuild_keeps", kept=_sorted([{key: row[key] for key in ("cd_cvm", "ignored_at", "ignored_reason")}
                                                 for row in kept]))
    return steps


def _differences(left, right, path="") -> list[str]:
    if isinstance(left, dict) and isinstance(right, dict):
        return [diff for key in sorted(set(left) | set(right), key=str)
                for diff in _differences(left.get(key, "<missing>"), right.get(key, "<missing>"), f"{path}.{key}")]
    if isinstance(left, list) and isinstance(right, list) and len(left) == len(right):
        return [diff for index, (a, b) in enumerate(zip(left, right)) for diff in _differences(a, b, f"{path}[{index}]")]
    return [] if left == right else [f"{path}: off={left!r} on={right!r}"]


def _counts(world: World, tables) -> dict[str, int]:
    engine = build_engine(world.settings)
    try:
        with engine.connect() as conn:
            return {table: conn.execute(text(f"SELECT count(*) FROM {table}")).scalar() for table in tables}
    finally:
        engine.dispose()


@pytest.fixture
def run_both(tmp_path, monkeypatch):
    worlds = []

    def run(flag: bool):
        world = World(tmp_path / ("on" if flag else "off"), monkeypatch, flag)
        worlds.append(world)
        return world, _scenarios(world)

    yield run
    for world in worlds:
        world.close()


def test_every_data_update_surface_is_equal_with_the_flag_on(run_both):
    off_world, off = run_both(False)
    off_legacy, off_new = _counts(off_world, LEGACY_STORE), _counts(off_world, NEW_STORE)
    on_world, on = run_both(True)

    assert [label for label, _ in on] == [label for label, _ in off]
    differences = {label: diff for (label, a), (_, b) in zip(off, on) if (diff := _differences(a, b))}
    assert differences == {}

    # The scenarios reached every state the surfaces show.
    states = {item["state"] for _, step in off for item in step["surfaces"]["get_refresh_status"]}
    assert {"queued", "running", "success", "error", "cancelled", "partial", "interrupted"} <= states
    tracking = {row["tracking_state"] for _, step in off for row in step["surfaces"]["list_refresh_status"]}
    assert {"queued", "running", "stalled", "success", "no_data", "error"} <= tracking
    shell = {step["surfaces"]["get_local_database_state"]["state"] for _, step in off}
    assert {"updating", "partial", "failed"} <= shell
    surfaces = dict(off)
    assert surfaces["worker.stale_after_restart"]["surfaces"]["refresh_worker"]["stale"] is True
    assert surfaces["worker.already_current"]["returned"]["dispatch"]["status"] == "already_current"
    assert [row for row in surfaces["ignored"]["surfaces"]["get_data_coverage"]["rows"] if row.get("ignored")]

    # Each store wrote only its own tables; the flag-on run kept no job file.
    assert set(_counts(on_world, LEGACY_STORE).values()) == {0}
    assert not (on_world.settings.paths.data_dir / "refresh_jobs.json").exists()
    assert all(off_legacy.values()) and (off_world.settings.paths.data_dir / "refresh_jobs.json").exists()
    assert off_new == {"data_update_runs": 0, "data_update_jobs": 0, "data_update_run_log": 0, "company_data_status": 0}
    assert all(_counts(on_world, NEW_STORE).values())
