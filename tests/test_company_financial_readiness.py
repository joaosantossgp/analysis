from __future__ import annotations

from desktop.bridge import CVMBridge
from src.financials.read_service import CVMReadService
from src.platform.settings import build_settings
from tests.financial_rows import seed_database


class _ExplodingCatalog:
    def lookup_company(self, cd_cvm: int):
        raise AssertionError("financial readiness must not use a catalog lookup")


def _seed_financial_readiness_service(tmp_path):
    settings = build_settings(project_root=tmp_path)
    db_path = settings.paths.db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)

    seed_database(
        db_path,
        companies=[dict(cd_cvm=cd, company_name=name, is_active=1, updated_at="2026-06-10T09:00:00Z")
                   for cd, name in ((9512, "READY S.A."), (4170, "PARTIAL S.A."), (11223, "MISSING S.A."),
                                    (9999, "STALE S.A."))],
        financial_rows=[
            *(dict(CD_CVM=9512, STATEMENT_TYPE=statement, PERIOD_LABEL="2025", VL_CONTA=1.0)
              for statement in ("BPA", "BPP", "DRE", "DFC")),
            dict(CD_CVM=4170, STATEMENT_TYPE="DRE", PERIOD_LABEL="2025", VL_CONTA=1.0),
            *(dict(CD_CVM=9999, STATEMENT_TYPE=statement, PERIOD_LABEL="2025", VL_CONTA=1.0)
              for statement in ("BPA", "BPP", "DRE", "DFC")),
        ],
        status_rows=[
            dict(cd_cvm=9512, last_attempt_at="2026-06-12T10:00:00Z", last_success_at="2026-06-12T10:05:00Z",
                 last_status="success"),
            dict(cd_cvm=11223, last_attempt_at="2026-06-12T10:00:00Z", last_status="error",
                 last_error="CVM download failed"),
            dict(cd_cvm=9999, last_attempt_at="2026-06-12T10:00:00Z", last_success_at="2026-06-12T10:05:00Z",
                 last_status="no_data"),
        ],
    )

    service = CVMReadService(settings=settings)
    service._company_catalog = _ExplodingCatalog()
    return service


def test_financial_readiness_reports_local_financial_states_without_catalog_lookup(tmp_path):
    service = _seed_financial_readiness_service(tmp_path)

    ready = service.get_company_financial_readiness(9512)
    partial = service.get_company_financial_readiness(4170)
    missing = service.get_company_financial_readiness(11223)
    stale = service.get_company_financial_readiness(9999)

    assert ready.source_class == "official_reported"
    assert ready.source_label == "CVM DFP/ITR filings"
    assert ready.availability_state == "ready"
    assert ready.freshness_state == "fresh"
    assert ready.refresh_state == "successful"
    assert ready.financial_export_eligible is True
    assert ready.available_periods[0].period_label == "2025"
    assert ready.latest_local_evidence_at == "2026-06-12T10:05:00Z"

    assert partial.availability_state == "partial"
    assert partial.financial_export_eligible is False
    assert partial.available_periods == ()

    assert missing.availability_state == "missing"
    assert missing.refresh_state == "failed"
    assert missing.last_refresh_error == "CVM download failed"

    assert stale.availability_state == "ready"
    assert stale.freshness_state == "stale"
    assert stale.refresh_state == "no_data"


def test_financial_readiness_bridge_is_additive_and_reports_refresh_availability(tmp_path):
    bridge = CVMBridge()
    bridge._service = _seed_financial_readiness_service(tmp_path)

    payload = bridge.get_company_financial_readiness({"cd_cvm": 9512})

    assert payload["cd_cvm"] == 9512
    assert payload["availability_state"] == "ready"
    assert payload["refresh_available"] is True
    assert payload["financial_export_eligible"] is True
