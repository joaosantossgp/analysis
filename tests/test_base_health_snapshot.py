# -*- coding: utf-8 -*-
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

from desktop.services import IntelligentSelectorService
from src.platform.db import create_sqlite_engine
from tests.financial_rows import insert_financial_rows, insert_status_rows, seed_database


def _init_db(db_path: Path) -> None:
    seed_database(db_path)


def _seed(db_path: Path, *, financial_rows=(), status_rows=()) -> None:
    engine = create_sqlite_engine(f"sqlite:///{db_path}")
    try:
        with engine.begin() as conn:
            insert_financial_rows(conn, financial_rows)
            insert_status_rows(conn, status_rows)
    finally:
        engine.dispose()


def _package(cd_cvm: int, name: str, year: int, statements=("BPA", "BPP", "DRE", "DFC")) -> list[dict]:
    return [dict(CD_CVM=cd_cvm, COMPANY_NAME=name, REPORT_YEAR=year, PERIOD_LABEL=str(year), STATEMENT_TYPE=statement,
                 VL_CONTA=1.0) for statement in statements]


def _status(cd_cvm: int, now: str, end_year: int) -> dict:
    return dict(cd_cvm=cd_cvm, last_attempt_at=now, last_success_at=now, last_status="success",
                last_start_year=2024, last_end_year=end_year, last_rows_inserted=1, updated_at=now)


def _seed_active_universe_cache(project_root: Path) -> None:
    cache_path = project_root / "data" / "cache" / "active_universe_cache.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "generated_at": datetime.now().isoformat(),
                "rows": [
                    {"cd_cvm": 9512, "company_name": "PETROBRAS", "sit": "ATIVA"},
                    {"cd_cvm": 4170, "company_name": "VALE", "sit": "ATIVA"},
                ],
            },
            ensure_ascii=True,
        ),
        encoding="utf-8",
    )


def test_base_health_snapshot_requires_full_package_per_company_year(tmp_path):
    project_root = tmp_path
    db_path = project_root / "data" / "db" / "cvm_financials.db"
    _init_db(db_path)
    _seed_active_universe_cache(project_root)

    now = datetime.now().replace(microsecond=0).isoformat()
    _seed(db_path, financial_rows=[
        *_package(9512, "PETROBRAS", 2024),
        # PETROBRAS 2025 is partial (no DFC): not covered.
        *_package(9512, "PETROBRAS", 2025, ("BPA", "BPP", "DRE")),
        *_package(4170, "VALE", 2024),
        *_package(4170, "VALE", 2025),
    ], status_rows=[_status(9512, now, 2025), _status(4170, now, 2025)])

    service = IntelligentSelectorService(project_root)
    snapshot = service.build_base_health_snapshot(2024, 2025, force_refresh=True)

    assert snapshot["global"]["total_cells"] == 4
    assert snapshot["global"]["completed_cells"] == 3
    assert snapshot["global"]["missing_cells"] == 1
    per_year = {row["year"]: row for row in snapshot["per_year"]}
    assert per_year[2024]["completed"] == 2
    assert per_year[2025]["completed"] == 1
    assert snapshot["top_lagging"][0]["company_name"] == "PETROBRAS"
    assert 2025 in snapshot["top_lagging"][0]["years_missing"]
    assert 0.0 <= float(snapshot["health_score"]) <= 100.0
    assert snapshot["health_status"] in {"critico", "atencao", "ok"}
    assert snapshot["risks_summary"]["total_companies"] == 2
    assert snapshot["risks_summary"]["high"] + snapshot["risks_summary"]["medium"] + snapshot["risks_summary"]["low"] == 2
    assert snapshot["prioritized_companies"][0]["company_name"] == "PETROBRAS"
    assert snapshot["progress_delta"]["has_previous"] is False


def test_base_health_snapshot_eta_unavailable_with_low_throughput_signal(tmp_path):
    project_root = tmp_path
    db_path = project_root / "data" / "db" / "cvm_financials.db"
    _init_db(db_path)
    _seed_active_universe_cache(project_root)

    # Only one recent success: below the minimum confidence.
    now = datetime.now().replace(microsecond=0).isoformat()
    _seed(db_path, financial_rows=_package(9512, "PETROBRAS", 2024), status_rows=[_status(9512, now, 2024)])

    service = IntelligentSelectorService(project_root)
    snapshot = service.build_base_health_snapshot(2024, 2025, force_refresh=True)
    assert snapshot["global"]["eta_hours"] is None


def test_base_health_snapshot_includes_progress_delta_when_previous_cache_exists(tmp_path):
    project_root = tmp_path
    db_path = project_root / "data" / "db" / "cvm_financials.db"
    _init_db(db_path)
    _seed_active_universe_cache(project_root)

    _seed(db_path, financial_rows=_package(9512, "PETROBRAS", 2024))

    cache_path = project_root / "data" / "cache" / "base_health_snapshot.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(
        json.dumps(
            {
                "generated_at": datetime.now().isoformat(),
                "start_year": 2024,
                "end_year": 2024,
                "global": {
                    "completed_cells": 0,
                    "missing_cells": 2,
                    "pct": 0.0,
                },
            },
            ensure_ascii=True,
        ),
        encoding="utf-8",
    )

    service = IntelligentSelectorService(project_root)
    snapshot = service.build_base_health_snapshot(2024, 2024, force_refresh=True)

    delta = snapshot["progress_delta"]
    assert delta["has_previous"] is True
    assert delta["delta_completed_cells"] == 1
    assert delta["delta_missing_cells"] == -1
    assert float(delta["delta_pct"]) > 0
    assert delta["trend"] == "melhora"


def test_coverage_and_health_do_not_depend_on_extracted_csvs(tmp_path):
    import shutil

    from src.financials.local_data_coverage import build_local_data_coverage_report

    project_root = tmp_path
    db_path = project_root / "data" / "db" / "cvm_financials.db"
    _init_db(db_path)
    _seed_active_universe_cache(project_root)
    _seed(db_path, financial_rows=_package(9512, "PETROBRAS", 2024))

    # Extracted CSVs left by an older version, including VALE rows that were never imported.
    processed = project_root / "data" / "input" / "processed"
    processed.mkdir(parents=True)
    header = "CD_CVM;DT_REFER;DT_INI_EXERC;DT_FIM_EXERC\n"
    rows = "".join(f"{code};2024-12-31;2024-01-01;2024-12-31\n" for code in (9512, 4170))
    for statement in ("BPA", "BPP", "DRE", "DFC_MD"):
        (processed / f"dfp_cia_aberta_{statement}_con_2024.csv").write_text(header + rows, encoding="latin1")

    service = IntelligentSelectorService(project_root)
    universe = service.load_active_universe()
    fixed_now = datetime(2026, 12, 2, 12, 0, 0)

    def outputs():
        snapshot = service.build_base_health_snapshot(2024, 2024, force_refresh=True)
        coverage = build_local_data_coverage_report(
            db_path=db_path, universe=universe, ticker_lookup=lambda _cd: None, now=fixed_now,
        )
        health = {key: snapshot[key] for key in (
            "global", "per_year", "companies", "top_lagging", "risks_summary",
            "prioritized_companies", "health_score", "health_status",
        )}
        return health, coverage

    with_csvs = outputs()
    assert processed.exists()  # reads never remove them; only the next data update does
    shutil.rmtree(processed)
    without_csvs = outputs()

    assert with_csvs == without_csvs
    assert with_csvs[0]["global"]["completed_cells"] == 1  # only the imported company counts
