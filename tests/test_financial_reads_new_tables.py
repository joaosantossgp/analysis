"""Financial reads from the ADR 0012 tables, and marts built by a data update (#724; the only tables since #728)."""
from __future__ import annotations

import io
from pathlib import Path

import openpyxl
import pytest
from sqlalchemy import text

from src.companies.classification import set_user_classification, sync_curated_classification
from src.financials import marts
from src.financials.excel_exporter import SOURCE_OBSERVATION_COLUMNS
from src.financials.marts import MART_NAMES, refresh_financial_marts
from src.financials.read_service import CVMReadService
from src.financials.resolver import ModelResolver
from test_financial_tables import VALE_ROWS, _import, _write_zips, importer  # noqa: F401  (fixture)
from tests.financial_rows import insert_financial_rows


@pytest.fixture
def vale(importer):  # noqa: F811
    """Vale 2024 imported offline from its kept ZIPs."""
    _import(importer)
    return importer


def _with_model_lines(rows: list[dict]) -> list[dict]:
    """Vale 2024 plus the lines the default Model requires (BPA 1, BPP 2, DRE 3.05 and 3.11), cut from its DRE
    3.01 rows: 2024 becomes a complete package. Synthetic values in CVM's file shape."""
    extra = []
    for row in rows:
        if row["CD_CONTA"] != "3.01":
            continue
        for code, label in (("3.05", "Resultado Antes do Resultado Financeiro e dos Tributos"),
                            ("3.11", "Lucro/Prejuizo Consolidado do Periodo")):
            extra.append({**row, "CD_CONTA": code, "DS_CONTA": label, "VL_CONTA": f"{float(row['VL_CONTA']) / 4:.10f}"})
        if row["DT_INI_EXERC"].endswith("-01-01"):  # one balance per reporting date; balance files have no start
            stock = {key: value for key, value in row.items() if key != "DT_INI_EXERC"}
            for statement, code, label in (("BPA", "1", "Ativo Total"), ("BPP", "2", "Passivo Total")):
                extra.append({**stock, "SOURCE_FILE": row["SOURCE_FILE"].replace("DRE", statement),
                              "GRUPO_DFP": f"DF Consolidado - {label}", "CD_CONTA": code, "DS_CONTA": label,
                              "VL_CONTA": "500000000.0000000000"})
    return rows + extra


@pytest.fixture
def vale_model(importer):  # noqa: F811
    """``vale`` with a complete 2024, so the default export builds a Model; its first CSV is now a BPA file."""
    raw = Path(importer.raw_dir)
    for archive in raw.glob("*.zip"):
        archive.unlink()
    _write_zips(raw, _with_model_lines(VALE_ROWS))
    _import(importer)
    return importer


def _workbook(payload: bytes) -> dict[str, list]:
    """Sheet name -> rows of cell values, in sheet order; every sheet checked for merged cells."""
    book = openpyxl.load_workbook(io.BytesIO(payload))
    try:
        assert all(not sheet.merged_cells.ranges for sheet in book.worksheets)
        return {sheet.title: [[cell.value for cell in row] for row in sheet.iter_rows()] for sheet in book.worksheets}
    finally:
        book.close()


def _exports(service, cd_cvm: int, *, override: tuple[str, str] | None = None) -> dict[str, dict]:
    """The company workbooks the bridge builds: default scope, one statement, and the default scope with a saved
    mapping override (target, source code) for the latest annual year."""
    build = lambda **kwargs: _workbook(service.build_company_excel_export(cd_cvm, **kwargs)[1])  # noqa: E731
    workbooks = {"full": build(), "DFC": build(statement_type="DFC")}
    if override:
        period = str(service.get_available_years(cd_cvm)[-1])
        ModelResolver(service.engine).save_override(cd_cvm, override[0], period, override[1], "override")
        workbooks["override"] = build()
    return workbooks


def _builds(engine) -> dict[str, tuple]:
    with engine.connect() as conn:
        return {row[0]: tuple(row[1:]) for row in conn.execute(text(
            "SELECT mart_name, status, source_table, error_message FROM financial_mart_builds"))}


def test_vale_workbooks_hold_evidence_only_with_observation_columns_in_the_fixed_order(vale):
    """No balance sheet, so no complete period: the export holds evidence only. The first CSV the import read was
    a DRE file; the sheet keeps the fixed column order (#725)."""
    service = CVMReadService(settings=vale.settings)
    try:
        workbooks = _exports(service, 4170)
    finally:
        service.engine.dispose()

    full = workbooks["full"]
    assert "Model" not in full and "Financial evidence only" in full["README"][0][0]
    assert full["source_observations"][0] == list(SOURCE_OBSERVATION_COLUMNS)
    assert "raw_DFC" in workbooks["DFC"] and "raw_DRE" not in workbooks["DFC"]


def test_a_model_workbook_applies_a_saved_mapping_override(vale_model):
    service = CVMReadService(settings=vale_model.settings)
    try:
        workbooks = _exports(service, 4170, override=("DRE:3.01", "3.05"))
        payload = service.query_layer.get_statement_provenance(4170, [2024], "DRE")["source_observations"][0]
    finally:
        service.engine.dispose()

    full, override = workbooks["full"], workbooks["override"]
    assert list(full)[:2] == ["Model", "README"]
    assert list(payload) == list(SOURCE_OBSERVATION_COLUMNS)  # reads rebuild payloads in the fixed order
    assert override["Model"] != full["Model"]  # the saved override moved revenue to another source line
    assert "manual override applied for periods: 2024" in str(override["mapping_audit"])
    assert "manual override" not in str(full["mapping_audit"])


def test_reads_follow_the_classification_view(vale):
    engine = vale.db._engine
    sync_curated_classification(engine)
    set_user_classification(engine, 4170, "20106020")  # an analyst edit wins over curation
    with engine.begin() as conn:  # the copy on companies no longer counts
        conn.execute(text("UPDATE companies SET gics_sector = 'stale copy', gics_sector_slug = 'stale'"))
    service = CVMReadService(settings=vale.settings)

    info = service.get_company_info(4170, allow_catalog_lookup=False)

    assert (info.sector_name, info.gics_sector, info.gics_sector_slug) == ("Industrials", "Industrials", "industrials")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT origin, sector_slug FROM company_classification WHERE cd_cvm = 4170")
                            ).one() == ("user", "industrials")
    service.engine.dispose()


def test_company_classification_view_matches_the_materialized_columns(vale):
    engine = vale.db._engine
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO companies (cd_cvm, company_name, updated_at) VALUES (1, 'PENDING CO', 'x')"))
    with engine.connect() as conn:  # before the curated dataset loads, nothing is classified
        assert conn.execute(text("SELECT count(*) FROM company_classification WHERE origin IS NOT NULL")).scalar() == 0

    sync_curated_classification(engine)

    with engine.connect() as conn:
        view = conn.execute(text(
            "SELECT cd_cvm, origin, sector_name, sector_slug, industry_group_name, industry_name, sub_industry_name, "
            "sub_industry_code FROM company_classification ORDER BY cd_cvm")).all()
        copy = conn.execute(text(
            "SELECT cd_cvm, classification_origin, gics_sector, gics_sector_slug, gics_industry_group, gics_industry, "
            "gics_sub_industry, gics_sub_industry_code FROM companies ORDER BY cd_cvm")).all()
    assert view == copy
    assert ("pending", None) == tuple(view[0][1:3])


def test_an_import_marks_the_marts_stale_and_the_rebuild_records_its_source(vale):
    engine = vale.db._engine
    assert _builds(engine) == {}  # nothing was ever built

    assert refresh_financial_marts(engine)["status"] == "success"
    assert {status for status, *_ in _builds(engine).values()} == {"success"}
    assert {source for _, source, _ in _builds(engine).values()} == {"compat_financial_reports"}
    service = CVMReadService(settings=vale.settings)
    assert service.query_layer._is_financial_mart_ready(marts.PERIOD_MART_NAME)

    _import(vale)  # statement rows change: reads fall back until the next rebuild
    assert {status for status, *_ in _builds(engine).values()} == {"stale"}
    service.invalidate_read_caches()
    assert not service.query_layer._is_financial_mart_ready(marts.PERIOD_MART_NAME)

    assert refresh_financial_marts(engine)["status"] == "success"
    with engine.begin() as conn:  # a build recorded before #728 read financial_reports: not used
        conn.execute(text("UPDATE financial_mart_builds SET source_table = 'financial_reports'"))
    service.invalidate_read_caches()
    assert not service.query_layer._is_financial_mart_ready(marts.PERIOD_MART_NAME)
    service.engine.dispose()


def test_a_failed_mart_build_is_recorded_and_reads_fall_back(vale, monkeypatch):
    engine = vale.db._engine
    assert refresh_financial_marts(engine)["status"] == "success"
    service = CVMReadService(settings=vale.settings)
    assert service.query_layer._is_financial_mart_ready(marts.KPI_ACCOUNT_MART_NAME)

    def broken(*_args):
        raise RuntimeError("disk full")

    monkeypatch.setattr(marts, "_rebuild_kpi_account_mart", broken)
    result = refresh_financial_marts(engine)

    assert result["status"] == "failed" and "disk full" in result["error"]
    builds = _builds(engine)
    assert {name: builds[name][0] for name in MART_NAMES} == dict.fromkeys(MART_NAMES, "failed")
    assert all("disk full" in builds[name][2] for name in MART_NAMES)
    service.invalidate_read_caches()
    assert not any(service.query_layer._is_financial_mart_ready(name) for name in MART_NAMES)
    assert service.get_available_years(4170) == [2024]
    service.engine.dispose()


def test_marts_list_a_year_whose_annual_cells_are_all_unavailable_like_raw_reads(tmp_path, monkeypatch):
    """Pre-existing: the period mart dropped unavailable rows, so a year read raw was missing from mart reads."""
    from src.financials.database import init_db_tables
    from src.platform.db import build_engine
    from src.platform.settings import build_settings

    monkeypatch.delenv("DATABASE_URL", raising=False)
    settings = build_settings(project_root=tmp_path)
    settings.paths.db_path.parent.mkdir(parents=True)
    engine = build_engine(settings)
    init_db_tables(engine)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO companies (cd_cvm, company_name, updated_at) VALUES (7, 'SEVEN', 'x')"))
        insert_financial_rows(conn, [
            dict(CD_CVM=7, STATEMENT_TYPE=statement, PERIOD_LABEL=str(year), LINE_ID_BASE="1", CD_CONTA="1",
                 DS_CONTA="Total", QA_CONFLICT=conflict, VL_CONTA=value)
            for year, conflict, value in ((2023, True, None), (2024, False, 10.0))
            for statement in ("BPA", "BPP", "DRE", "DFC")])
    assert refresh_financial_marts(engine)["status"] == "success"
    raw = CVMReadService(settings=settings)
    raw.query_layer._is_financial_mart_ready = lambda _name: False
    mart = CVMReadService(settings=settings)

    assert raw.get_available_years(7) == [2023, 2024]
    assert mart.get_available_years(7) == raw.get_available_years(7)
    assert mart.query_layer.get_company_years_map([7]) == raw.query_layer.get_company_years_map([7])
    assert (mart.get_company_info(7, allow_catalog_lookup=False).readable_years_count
            == raw.get_company_info(7, allow_catalog_lookup=False).readable_years_count == 2)
    assert (mart.get_company_info(7, allow_catalog_lookup=False).latest_financial_period_label
            == raw.get_company_info(7, allow_catalog_lookup=False).latest_financial_period_label == "2024")
    for service in (raw, mart):
        service.engine.dispose()
    engine.dispose()
