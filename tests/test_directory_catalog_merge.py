from __future__ import annotations


from src.companies.catalog import CompanyCatalogEntry
from src.financials.read_service import CVMReadService
from src.platform.settings import build_settings
from tests.financial_rows import seed_database

LOCAL_COUNT = 120  # above the old 100-company switch to local-only rows


class _Catalog:
    def __init__(self, entries):
        self._entries = tuple(entries)

    def list_entries(self):
        return self._entries

    def lookup_company(self, cd_cvm: int):
        return next((e for e in self._entries if e.cd_cvm == cd_cvm), None)

    def search_companies(self, *, q: str, limit: int, exclude_codes=None):
        return ()


def _entry(cd_cvm: int, name: str, active: bool = True) -> CompanyCatalogEntry:
    return CompanyCatalogEntry(cd_cvm, name, None, None, None, None, active)


def _service(tmp_path, catalog_entries):
    settings = build_settings(project_root=tmp_path)
    settings.paths.db_path.parent.mkdir(parents=True, exist_ok=True)
    seed_database(settings.paths.db_path, companies=[
        dict(cd_cvm=code, company_name=f"LOCAL {code}", is_active=1, updated_at="2026")
        for code in range(1, LOCAL_COUNT + 1)])
    service = CVMReadService(settings=settings)
    service._company_catalog = _Catalog(catalog_entries)
    return service


def _directory_codes(service) -> set[int]:
    page = service.list_companies(search="", sector_slug=None, page=1, page_size=1000)
    return {int(item.cd_cvm) for item in page.items}


def test_directory_keeps_active_catalog_companies_beyond_100_local_rows(tmp_path):
    catalog = [_entry(code, f"LOCAL {code}") for code in range(1, LOCAL_COUNT + 1)]
    catalog.append(_entry(999, "NOT DOWNLOADED YET"))
    service = _service(tmp_path, catalog)
    assert 999 in _directory_codes(service)


def test_directory_omits_inactive_catalog_companies(tmp_path):
    catalog = [_entry(code, f"LOCAL {code}") for code in range(1, LOCAL_COUNT + 1)]
    catalog.append(_entry(998, "CANCELLED REGISTRATION", active=False))
    service = _service(tmp_path, catalog)
    assert 998 not in _directory_codes(service)
