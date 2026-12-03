# -*- coding: utf-8 -*-
from __future__ import annotations


from src.companies.gics_manual_mapping import GICS_11_SECTORS
from src.financials.read_service import CVMReadService, resolve_refresh_year_range
from src.platform.settings import build_settings
from tests.financial_rows import seed_database
from src.financials.utils import current_reporting_year_cap


def test_resolve_refresh_year_range_defaults_through_current_year():
    start_year, end_year = resolve_refresh_year_range({}, default_start_year=2010)
    assert start_year == 2010
    assert end_year == current_reporting_year_cap()


def test_resolve_refresh_year_range_respects_explicit_end_year():
    start_year, end_year = resolve_refresh_year_range(
        {"end_year": current_reporting_year_cap()},
        default_start_year=2010,
    )
    assert end_year == current_reporting_year_cap()


def test_resolve_refresh_range_defaults_end_to_current_year(tmp_path):
    service = CVMReadService(settings=build_settings(project_root=tmp_path))
    start_year, end_year = service._resolve_refresh_range(start_year=2010, end_year=None)
    assert start_year == 2010
    assert end_year == current_reporting_year_cap()


class _EmptyCompanyCatalog:
    def lookup_company(self, cd_cvm: int):
        return None

    def list_entries(self):
        return ()

    def search_companies(self, *, q: str, limit: int, exclude_codes=None):
        return ()


def test_list_refresh_status_returns_stable_dto_contract(tmp_path):
    settings = build_settings(project_root=tmp_path)
    seed_database(settings.paths.db_path, companies=[dict(cd_cvm=9512, company_name="PETROBRAS")], status_rows=[dict(
        cd_cvm=9512, last_attempt_at="2026-04-07T10:00:00", last_success_at="2026-04-07T10:01:00",
        last_status="success", last_start_year=2024, last_end_year=2025, last_rows_inserted=120,
        updated_at="2026-04-07T10:01:00")])

    service = CVMReadService(settings=settings)
    rows = service.list_refresh_status()

    assert len(rows) == 1
    dto = rows[0]
    assert dto.cd_cvm == 9512
    assert dto.company_name == "PETROBRAS"
    assert dto.last_status == "success"
    assert dto.last_rows_inserted == 120
    assert dto.to_dict()["source_scope"] == "local"


def _seed_sector_read_service(tmp_path):
    settings = build_settings(project_root=tmp_path)
    settings.paths.db_path.parent.mkdir(parents=True, exist_ok=True)

    company_columns = ("cd_cvm", "company_name", "nome_comercial", "cnpj", "setor_cvm", "gics_sector",
                       "gics_sector_slug", "gics_industry_group", "gics_industry", "gics_sub_industry",
                       "company_type", "ticker_b3", "coverage_rank", "is_active", "updated_at")
    financial_columns = ("COMPANY_NAME", "CD_CVM", "STATEMENT_TYPE", "REPORT_YEAR", "PERIOD_LABEL", "LINE_ID_BASE",
                         "CD_CONTA", "DS_CONTA", "STANDARD_NAME", "QA_CONFLICT", "VL_CONTA")
    companies = [
        (
            9512,
            "PETROBRAS",
            "Petrobras",
            "33",
            "Energia",
            "Energy",
            "energy",
            "Energy",
            "Oil, Gas & Consumable Fuels",
            "Integrated Oil & Gas",
            "comercial",
            "PETR4",
            1,
            1,
            "2026",
        ),
        (
            11223,
            "SABESP",
            "Sabesp",
            "43",
            "Saneamento",
            "Utilities",
            "utilities",
            "Utilities",
            "Water Utilities",
            "Water Utilities",
            "comercial",
            "SBSP3",
            3,
            1,
            "2026",
        ),
    ]
    financial_rows = [
        ("PETROBRAS", 9512, "BPP", 2023, "2023", "bpp-1", "2.03", "Patrimonio Liquido", "Patrimonio Liquido", 0, 300.0),
        ("PETROBRAS", 9512, "DRE", 2023, "2023", "dre-1", "3.01", "Receita", "Receita", 0, 1000.0),
        ("PETROBRAS", 9512, "DRE", 2023, "2023", "dre-2", "3.05", "EBIT", "EBIT", 0, 200.0),
        ("PETROBRAS", 9512, "DRE", 2023, "2023", "dre-3", "3.11", "Lucro", "Lucro_Liq", 0, 150.0),
        ("PETROBRAS", 9512, "BPP", 2024, "2024", "bpp-2", "2.03", "Patrimonio Liquido", "Patrimonio Liquido", 0, 380.0),
        ("PETROBRAS", 9512, "DRE", 2024, "2024", "dre-4", "3.01", "Receita", "Receita", 0, 1100.0),
        ("PETROBRAS", 9512, "DRE", 2024, "2024", "dre-5", "3.05", "EBIT", "EBIT", 0, 240.0),
        ("PETROBRAS", 9512, "DRE", 2024, "2024", "dre-6", "3.11", "Lucro", "Lucro_Liq", 0, 180.0),
        ("SABESP", 11223, "DRE", 2024, "2024", "dre-7", "3.01", "Receita", "Receita", 0, 420.0),
    ]
    seed_database(settings.paths.db_path, companies=[dict(zip(company_columns, row)) for row in companies],
                  financial_rows=[dict(zip(financial_columns, row)) for row in financial_rows])

    service = CVMReadService(settings=settings)
    service._company_catalog = _EmptyCompanyCatalog()
    return service


def test_list_sectors_hub_counts_sum_matches_full_universe(tmp_path):
    """Sector hub totals must equal companies that resolve to a GICS hub (unpaged directory)."""
    service = _seed_sector_read_service(tmp_path)
    all_rows, _ = service.query_layer.get_companies_directory_page(
        search="",
        sector_name=None,
        page=1,
        page_size=None,
    )
    items = service._build_company_results(all_rows)
    classified = sum(
        1 for item in items if item.gics_sector and item.gics_sector in GICS_11_SECTORS
    )
    dto = service.list_sectors()
    hub_sum = sum(row.company_count for row in dto.items if row.group_type == "sector")
    assert hub_sum == classified


def test_list_sectors_returns_stable_snapshot_contract(tmp_path):
    service = _seed_sector_read_service(tmp_path)

    dto = service.list_sectors()

    names = [row.sector_name for row in dto.items]
    assert "Energy" in names
    assert "Utilities" in names

    energia = next(row for row in dto.items if row.sector_name == "Energy")
    saneamento = next(row for row in dto.items if row.sector_name == "Utilities")
    assert energia.latest_year == 2024
    assert energia.sub_industries == ("Integrated Oil & Gas",)
    assert round(energia.snapshot.roe or 0.0, 6) == round(180.0 / 380.0, 6)
    assert saneamento.latest_year == 2024
    assert saneamento.snapshot.roe is None


def test_get_sector_detail_defaults_to_latest_year_and_keeps_null_metrics(tmp_path):
    service = _seed_sector_read_service(tmp_path)

    detail = service.get_sector_detail("utilities")

    assert detail is not None
    assert detail.selected_year == 2024
    assert detail.available_years == (2024,)
    assert detail.companies[0].company_name == "SABESP"
    assert detail.companies[0].roe is None


def test_list_sectors_by_group_by(tmp_path):
    service = _seed_sector_read_service(tmp_path)

    # test sub_sector grouping
    dto_sub = service.list_sectors(group_by="sub_sector")
    names_sub = [row.sector_name for row in dto_sub.items]
    assert "Integrated Oil & Gas" in names_sub
    assert "Water Utilities" in names_sub
    sub_row = next(row for row in dto_sub.items if row.sector_name == "Integrated Oil & Gas")
    assert sub_row.group_type == "sub_sector"
    assert sub_row.parent_sector_name == "Energy"

    # test cvm_sector grouping
    dto_cvm = service.list_sectors(group_by="cvm_sector")
    names_cvm = [row.sector_name for row in dto_cvm.items]
    assert "Energia" in names_cvm
    assert "Saneamento" in names_cvm
    cvm_row = next(row for row in dto_cvm.items if row.sector_name == "Energia")
    assert cvm_row.group_type == "cvm_sector"


