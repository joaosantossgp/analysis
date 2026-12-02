"""Compare every public financial read and company workbook with the dev flag off and on, and
mart-backed with raw (#724, #725).

For a database whose companies were imported with CVMANALYTICS_DEV_NEW_FINANCIAL_TABLES=1
(both the current and the ADR 0012 tables hold them):

    python scripts/diagnostics/compare_financial_reads.py <data root> [--cd-cvm N ...] [--timings]

``<data root>`` is the project root whose ``data/db/cvm_financials.db`` is read. The
script REBUILDS THE FINANCIAL MARTS of that database (once per source), so run it on a
copy; each company's override workbook also saves and deletes one Excel mapping override. It
reads each output four ways -- flag off / on, raw reads / marts -- and reports every difference
from flag off with raw reads, which is the behavior before #724. Workbooks are compared cell by
cell (values, formulas, number formats, sheet order and state), except the export time.
Exits 1 when a difference is found.
"""
from __future__ import annotations

import argparse
import dataclasses
import json
import math
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from sqlalchemy import text  # noqa: E402

from src.financials.financial_tables import NEW_TABLES_FLAG  # noqa: E402

STATEMENTS = ("BPA", "BPP", "DRE", "DFC")
MODES = (("off", "raw"), ("off", "marts"), ("on", "raw"), ("on", "marts"))


def _plain(value):
    """DTOs, frames and tuples as JSON-able values; NaN stays distinct from null."""
    import pandas as pd

    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return _plain(dataclasses.asdict(value))
    if isinstance(value, pd.DataFrame):
        return {"columns": [str(c) for c in value.columns], "rows": _plain(value.to_dict(orient="records"))}
    if isinstance(value, pd.Series):
        return _plain(value.to_dict())
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        items = [_plain(v) for v in value]
        return sorted(items, key=repr) if isinstance(value, (set, frozenset)) else items
    if isinstance(value, float) and math.isnan(value):
        return "NaN"
    if hasattr(value, "item") and not isinstance(value, (str, bytes)):
        return _plain(value.item())
    return value


def _first_difference(a, b, path="") -> str:
    if type(a) is not type(b):
        return f"{path}: {a!r} != {b!r}"
    if isinstance(a, dict):
        for key in list(a) + [k for k in b if k not in a]:
            if a.get(key, "<missing>") != b.get(key, "<missing>"):
                return _first_difference(a.get(key, "<missing>"), b.get(key, "<missing>"), f"{path}.{key}")
    if isinstance(a, list):
        if len(a) != len(b):
            return f"{path}: {len(a)} items != {len(b)}"
        for i, (x, y) in enumerate(zip(a, b)):
            if x != y:
                return _first_difference(x, y, f"{path}[{i}]")
    return f"{path}: {a!r} != {b!r}"


def _set_flag(flag: str) -> None:
    if flag == "on":
        os.environ[NEW_TABLES_FLAG] = "1"
    else:
        os.environ.pop(NEW_TABLES_FLAG, None)


def _service(settings, flag: str, source: str):
    from src.financials.read_service import CVMReadService

    _set_flag(flag)
    service = CVMReadService(settings=settings)
    if source == "raw":
        service.query_layer._is_financial_mart_ready = lambda _name: False
    return service


def _reads(service, settings, cd_cvms: list[int], seconds: dict[str, float] | None = None) -> dict[str, object]:
    """Every public read of a financial fact and every company workbook, by name; ``seconds`` collects
    each read's time (a workbook's: its build)."""
    from src.financials.local_data_coverage import build_local_data_coverage_report
    from src.platform.contracts import RefreshRequest, default_incremental_refresh_policy
    from src.refresh.jobs import RefreshJobRepository
    from src.refresh.local_database_state import read_local_database_facts
    from src.refresh.service import HeadlessRefreshService

    out: dict[str, object] = {}
    seconds = {} if seconds is None else seconds

    def read(name, call):
        started = time.perf_counter()
        out[name] = call()
        seconds[name] = time.perf_counter() - started
        return out[name]

    def snapshot(cd):
        with service.engine.connect() as conn:
            return RefreshJobRepository(service.engine)._load_read_model_snapshot(conn, cd_cvm=cd)

    q = service.query_layer
    for cd in cd_cvms:
        years = sorted(set(service.get_available_years(cd)) | set(service.get_statement_years(cd)))
        read(f"{cd}.statement_years", lambda: service.get_statement_years(cd))
        read(f"{cd}.available_years", lambda: service.get_available_years(cd))
        read(f"{cd}.available_statements", lambda: service.get_available_statements(cd))
        read(f"{cd}.company_info", lambda: service.get_company_info(cd, allow_catalog_lookup=False))
        read(f"{cd}.readiness", lambda: service.get_company_financial_readiness(cd))
        read(f"{cd}.export_periods", lambda: q.get_available_export_periods(cd))
        read(f"{cd}.kpis", lambda: service.get_kpi_bundle(cd, years))
        read(f"{cd}.summary", lambda: service.get_statement_summary(cd, years))
        read(f"{cd}.historical_indicators", lambda: q.get_company_historical_indicator_metrics(cd))
        read(f"{cd}.read_model_snapshot", lambda: snapshot(cd))
        for stmt in STATEMENTS:
            read(f"{cd}.{stmt}.statement_years", lambda: service.get_statement_years(cd, stmt))
            for exclude in (True, False):
                read(f"{cd}.{stmt}.matrix.exclude_conflicts={exclude}",
                     lambda: service.get_statement_matrix(cd, years, stmt, exclude_conflicts=exclude))
            # Shared with the Excel export, whose audit sheets take their columns from key order:
            # QA events and lineage records must keep it too. Observation payloads are compared by
            # content: their stored key order followed the first CSV an import read (ADR 0012 note).
            qa = read(f"{cd}.{stmt}.qa", lambda: q.get_financial_qa(cd, years, stmt))
            provenance = read(f"{cd}.{stmt}.provenance", lambda: q.get_statement_provenance(cd, years, stmt))
            out[f"{cd}.{stmt}.qa_key_order"] = [list(event) for event in qa]
            out[f"{cd}.{stmt}.lineage_key_order"] = [list(record) for record in provenance["value_lineage"]]
        for name, export in _exports(service, cd).items():
            key = f"{cd}.workbook.{name}"
            read(key, export)  # times the build only, not the comparison below
            out[key] = _workbook(out[key])
    read("directory", lambda: service.list_companies(page_size=200))
    read("directory.search", lambda: service.list_companies(search="a", page_size=50))
    read("directory.light", lambda: q.get_companies_directory_light())
    read("directory.by_ids", lambda: q.get_companies_by_cvm_ids(cd_cvms))
    read("directory.top_viewed", lambda: q.get_top_viewed_companies(10))
    read("filters", lambda: service.get_company_filters())
    read("suggest", lambda: service.suggest_companies("", 20))
    read("suggest.ready", lambda: service.suggest_companies("a", 20, ready_only=True))
    sectors = read("sectors", lambda: service.list_sectors())
    for sector in _plain(sectors).get("items", []):
        slug = sector.get("sector_slug")
        if slug:
            read(f"sector.{slug}", lambda: service.get_sector_detail(slug))
    read("sector_metric_rows", lambda: q.get_sector_metric_rows())
    read("sector_years", lambda: q.get_sector_years_map.__wrapped__(q))
    start, end = min(_years_in(service)), max(_years_in(service))
    read("health", lambda: service.get_health_snapshot(start, end, force_refresh=True))
    read("refresh_status", lambda: service.list_refresh_status())
    for mode in ("missing", "outdated", "failed", "full"):
        read(f"refresh_selection.{mode}", lambda: service.resolve_batch_refresh_selection(
            {"start_year": start, "end_year": end}, mode=mode))
    read("refresh_plan", lambda: HeadlessRefreshService(settings=settings).build_company_year_plan(RefreshRequest(
        companies=tuple(str(cd) for cd in cd_cvms), start_year=start, end_year=end,
        policy=default_incremental_refresh_policy())))
    read("local_data_coverage", lambda: build_local_data_coverage_report(
        db_path=Path(settings.paths.db_path), universe=[{"cd_cvm": cd} for cd in cd_cvms],
        ticker_lookup=lambda _cd: None))
    read("local_database_facts", lambda: read_local_database_facts(service.engine))
    # Desktop-only readers that open the database file with sqlite3.
    from desktop.bridge import CVMBridge
    from desktop.services import IntelligentSelectorService

    bridge = CVMBridge()
    bridge._service = service
    read("bridge.database_diagnostics", lambda: bridge.get_database_diagnostics({}))
    read("bridge.settings_cvm_presence", lambda: bridge._settings_cvm_presence())
    selector = IntelligentSelectorService(settings=settings)
    read("selector.db_company_rows", selector._load_db_company_rows)
    read("selector.statement_presence", lambda: selector._load_statement_presence(start, end))
    read("selector.annual_statement_presence", lambda: selector._load_annual_statement_presence(start, end))
    read("selector.local_year_span", selector._load_local_year_span)
    return out


# Workbook export (#725): the export time is the only cell allowed to differ; an Excel error value or a
# merged cell would make Excel repair the file (docs/excel-exports.md).
_EXPORT_TIME_LABELS = {"Generated at", "Export timestamp"}
_EXCEL_ERRORS = ("#NUM!", "#REF!", "#VALUE!", "#DIV/0!", "#NAME?", "#N/A", "#NULL!")
OVERRIDE = ("DRE:3.01", "3.05")  # the harness override: revenue read from EBIT (a line every Model needs)


def _exports(service, cd: int) -> dict:
    """The company workbooks the bridge builds: default scope, full history, one statement, and the default
    scope with a saved mapping override for the latest annual year (or every period)."""
    from src.financials.resolver import ModelResolver

    def build(**kwargs):
        try:
            return service.build_company_excel_export(cd, **kwargs)[1]
        except ValueError as exc:  # the export's refusals (no evidence, invalid mapping) are outputs too
            return {"error": str(exc)}

    def with_override():
        years = service.get_available_years(cd)
        period = str(years[-1]) if years else "GLOBAL"
        resolver = ModelResolver(service.engine)
        resolver.save_override(cd, OVERRIDE[0], period, OVERRIDE[1], "override (compare_financial_reads)")
        try:
            return build()
        finally:
            resolver.delete_override(cd, OVERRIDE[0], period)

    return {"full": build, "full_history": lambda: build(period_scope="full_history"),
            "DFC": lambda: build(statement_type="DFC"), "override": with_override}


def _workbook(payload):
    """A workbook as data: sheets in order with state, panes, filter and merged ranges, and every cell's value
    (formulas as text) and number format, export time masked. ``problems``: merged cells and error values."""
    import io

    import openpyxl

    if not isinstance(payload, bytes):
        return payload
    book = openpyxl.load_workbook(io.BytesIO(payload))
    sheets, problems = [], []
    for ws in book.worksheets:
        merged = [str(cells) for cells in ws.merged_cells.ranges]
        problems += [f"{ws.title}!{cells} is merged" for cells in merged]
        rows = []
        for row in ws.iter_rows():
            problems += [f"{ws.title}!{c.coordinate} = {c.value}" for c in row
                         if isinstance(c.value, str) and c.value.startswith(_EXCEL_ERRORS)]
            values = [[c.value, c.number_format] for c in row]
            if any(value in _EXPORT_TIME_LABELS for value, _ in values):
                values = [[v if v is None or v in _EXPORT_TIME_LABELS else "<export time>", f] for v, f in values]
            rows.append(values)
        sheets.append({"name": ws.title, "state": ws.sheet_state, "freeze_panes": ws.freeze_panes,
                       "auto_filter": ws.auto_filter.ref, "merged": merged, "rows": rows})
    book.close()
    return {"sheets": sheets, "problems": problems}


def _years_in(service) -> list[int]:
    with service.engine.connect() as conn:
        return [int(y) for (y,) in conn.execute(text("SELECT DISTINCT fiscal_year FROM financial_values"))] or [2024]


# Fields that describe when a read ran, not the data it read.
_VOLATILE = ("generated_at", "checked_at", "computed_at", "as_of", "elapsed_ms", "db_size_bytes")


def _drop_volatile(value):
    if isinstance(value, dict):
        return {k: _drop_volatile(v) for k, v in value.items() if k not in _VOLATILE}
    if isinstance(value, list):
        return [_drop_volatile(v) for v in value]
    return value


def compare_financial_reads(settings, cd_cvms: list[int] | None = None, *, timings: bool = False) -> dict:
    """Read everything four ways; list each difference from (flag off, raw reads)."""
    from src.financials.marts import refresh_financial_marts
    from src.platform.db import build_engine

    from src.companies.classification import sync_curated_classification
    from src.financials.database import init_db_tables

    previous = os.environ.get(NEW_TABLES_FLAG)
    results, seconds, builds = {}, {}, {}
    try:
        engine = build_engine(settings)
        # What desktop startup does: pending migrations, then the curated classification.
        init_db_tables(engine)
        sync_curated_classification(engine)
        with engine.connect() as conn:
            known = [int(cd) for (cd,) in conn.execute(text(
                "SELECT DISTINCT cd_cvm FROM financial_values ORDER BY cd_cvm"))]
        cd_cvms = cd_cvms or known
        for flag, source in MODES:
            if source == "marts":
                _set_flag(flag)
                builds[flag] = refresh_financial_marts(engine)
            service = _service(settings, flag, source)
            per_read: dict[str, float] = {}
            reads = _reads(service, settings, cd_cvms, per_read)
            seconds[f"{flag}/{source}"] = per_read
            results[(flag, source)] = {name: _drop_volatile(_plain(value)) for name, value in reads.items()}
            service.engine.dispose()
        engine.dispose()
    finally:
        if previous is None:
            os.environ.pop(NEW_TABLES_FLAG, None)
        else:
            os.environ[NEW_TABLES_FLAG] = previous
    baseline = results[("off", "raw")]
    differences = []
    for mode in MODES[1:]:
        for name, value in results[mode].items():
            if value != baseline.get(name):
                differences.append(f"{'/'.join(mode)} {name} {_first_difference(baseline.get(name), value)}")
    workbooks = {f"{'/'.join(mode)} {name}": value for mode, reads in results.items()
                 for name, value in reads.items() if ".workbook." in name}
    report = {"companies": len(cd_cvms), "reads": len(baseline), "differences": differences,
              "workbooks": len(workbooks),
              "workbook_errors": sorted({value["error"] for value in workbooks.values() if "error" in value}),
              "workbook_problems": [f"{name}: {problem}" for name, value in workbooks.items()
                                    for problem in value.get("problems", [])],
              "mart_builds": {flag: {k: v for k, v in build.items() if k != "rebuilt_at"} for flag, build in builds.items()}}
    if timings:
        # Total per mode, and per read kind (company reads summed over companies).
        report["read_seconds"] = {mode: round(sum(per.values()), 2) for mode, per in seconds.items()}
        kinds: dict[str, dict[str, float]] = {}
        for mode, per in seconds.items():
            for name, value in per.items():
                kind = name.split(".", 1)[1] if name.split(".", 1)[0].isdigit() else name.split(".", 1)[0]
                kinds.setdefault(kind, {}).setdefault(mode, 0.0)
                kinds[kind][mode] += value
        report["read_seconds_by_kind"] = {kind: {m: round(v, 3) for m, v in modes.items()}
                                          for kind, modes in sorted(kinds.items())}
    return report


def main(argv: list[str] | None = None) -> int:
    from src.platform.settings import build_settings

    parser = argparse.ArgumentParser(description="Compare financial reads with the dev flag off and on.")
    parser.add_argument("data_root", type=Path)
    parser.add_argument("--cd-cvm", type=int, action="append")
    parser.add_argument("--timings", action="store_true")
    parser.add_argument("--out", type=Path, help="write the full report (every difference) to this JSON file")
    args = parser.parse_args(argv)
    os.environ.pop("DATABASE_URL", None)
    report = compare_financial_reads(build_settings(project_root=args.data_root), args.cd_cvm, timings=args.timings)
    if args.out:
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(json.dumps({**report, "differences": report["differences"][:50],
                      "difference_count": len(report["differences"])}, indent=2, ensure_ascii=True, default=str))
    return 1 if report["differences"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
