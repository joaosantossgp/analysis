"""Explicit refresh commands; composed into the public CVMReadService facade."""
from __future__ import annotations

from sqlalchemy import text

from src.companies.catalog import CompanyCatalogUnavailableError
from src.companies.gics_manual_mapping import resolve_gics_classification
from src.platform.contracts import (
    RefreshDispatchDTO,
    RefreshRequest, default_incremental_refresh_policy,
)
from src.financials.read_service_refresh_selection import RefreshAlreadyActiveError
from src.companies.sector_taxonomy import canonical_sector_name
from src.financials.utils import now_iso_seconds


class RefreshCommandsMixin:
    def _ensure_company_catalog_metadata(self, cd_cvm: int) -> bool:
        if self.query_layer.get_company_info(cd_cvm):
            return False

        try:
            catalog_entry = self.company_catalog.lookup_company(cd_cvm)
        except CompanyCatalogUnavailableError:
            # This method is called only by the explicit single-company refresh command.
            self.company_catalog.refresh()
            catalog_entry = self.company_catalog.lookup_company(cd_cvm)
        if catalog_entry is None:
            return False

        now_iso = now_iso_seconds()
        gics = resolve_gics_classification(
            sector_name=canonical_sector_name(None, catalog_entry.setor_cvm),
            setor_cvm=catalog_entry.setor_cvm,
        )
        with self.engine.begin() as conn:
            conn.execute(
                text(
                    """
                    INSERT INTO companies (
                        cd_cvm,
                        company_name,
                        nome_comercial,
                        cnpj,
                        setor_cvm,
                        gics_sector,
                        gics_sector_slug,
                        gics_industry_group,
                        gics_industry,
                        gics_sub_industry,
                        company_type,
                        ticker_b3,
                        is_active,
                        updated_at
                    ) VALUES (
                        :cd_cvm,
                        :company_name,
                        :nome_comercial,
                        :cnpj,
                        :setor_cvm,
                        :gics_sector,
                        :gics_sector_slug,
                        :gics_industry_group,
                        :gics_industry,
                        :gics_sub_industry,
                        :company_type,
                        :ticker_b3,
                        :is_active,
                        :updated_at
                    )
                    ON CONFLICT(cd_cvm) DO UPDATE SET
                        company_name = excluded.company_name,
                        nome_comercial = COALESCE(excluded.nome_comercial, companies.nome_comercial),
                        cnpj = COALESCE(excluded.cnpj, companies.cnpj),
                        setor_cvm = COALESCE(excluded.setor_cvm, companies.setor_cvm),
                        gics_sector = COALESCE(excluded.gics_sector, companies.gics_sector),
                        gics_sector_slug = COALESCE(excluded.gics_sector_slug, companies.gics_sector_slug),
                        gics_industry_group = COALESCE(excluded.gics_industry_group, companies.gics_industry_group),
                        gics_industry = COALESCE(excluded.gics_industry, companies.gics_industry),
                        gics_sub_industry = COALESCE(excluded.gics_sub_industry, companies.gics_sub_industry),
                        company_type = COALESCE(excluded.company_type, companies.company_type),
                        ticker_b3 = COALESCE(excluded.ticker_b3, companies.ticker_b3),
                        is_active = excluded.is_active,
                        updated_at = excluded.updated_at
                    """
                ),
                {
                    "cd_cvm": int(catalog_entry.cd_cvm),
                    "company_name": catalog_entry.company_name,
                    "nome_comercial": catalog_entry.nome_comercial,
                    "cnpj": catalog_entry.cnpj,
                    "setor_cvm": catalog_entry.setor_cvm,
                    "gics_sector": gics.gics_sector if gics else None,
                    "gics_sector_slug": gics.gics_sector_slug if gics else None,
                    "gics_industry_group": gics.gics_industry_group if gics else None,
                    "gics_industry": gics.gics_industry if gics else None,
                    "gics_sub_industry": gics.gics_sub_industry if gics else None,
                    "company_type": "comercial",
                    "ticker_b3": catalog_entry.ticker_b3,
                    "is_active": 1 if catalog_entry.is_active else 0,
                    "updated_at": now_iso,
                },
            )
        return True

    def request_company_refresh(
        self,
        cd_cvm: int,
        *,
        start_year: int | None = None,
        end_year: int | None = None,
    ) -> RefreshDispatchDTO:
        """Enqueue internal on-demand ingest for one company.

        When ``start_year``/``end_year`` are omitted, falls back to the
        historical default window (2010..current). When provided, the
        caller can narrow the ingest to a specific period — the dispatch
        still flows through ``refresh_job_repository`` so that
        ``compat_company_refresh_status`` reflects the running job for polling.
        """
        from src.platform.api_errors import NotFoundError

        bootstrapped = self._ensure_company_catalog_metadata(cd_cvm)
        requested_start = int(start_year) if start_year is not None else 2010
        requested_end = int(end_year) if end_year is not None else None
        start_year, end_year = self._resolve_refresh_range(
            start_year=requested_start,
            end_year=requested_end,
        )
        company_info = self.get_company_info(cd_cvm)
        if company_info is None:
            raise NotFoundError(f"Company cd_cvm={cd_cvm} not found")

        source_scope = "on_demand_bootstrap" if bootstrapped else "on_demand"
        request = RefreshRequest(
            companies=(str(cd_cvm),),
            start_year=start_year,
            end_year=end_year,
            policy=default_incremental_refresh_policy(),
        )
        planned_companies, _, _ = self.refresh_service.build_company_year_plan(request)

        active_job = self.refresh_job_repository.get_active_job_for_company(cd_cvm)
        if active_job is not None:
            raise RefreshAlreadyActiveError(
                f"Refresh already active for cd_cvm={cd_cvm}"
            )

        if not planned_companies:
            projection = self.refresh_job_repository.mark_already_current(
                cd_cvm=cd_cvm,
                company_name=company_info.company_name,
                source_scope=source_scope,
                start_year=start_year,
                end_year=end_year,
                message=(
                    "Company already up to date for "
                    f"{start_year}-{end_year}."
                ),
            )
            return RefreshDispatchDTO(
                status="already_current",
                cd_cvm=int(cd_cvm),
                job_id=None,
                accepted_at=str(projection["accepted_at"]),
                message=str(projection["message"]),
                status_reason_code="already_current",
                status_reason_message=(
                    "This company was already up to date for the default window."
                ),
                is_retry_allowed=False,
            )

        job = self.refresh_job_repository.enqueue_job(
            cd_cvm=cd_cvm,
            company_name=company_info.company_name,
            source_scope=source_scope,
            start_year=start_year,
            end_year=end_year,
        )
        if job is None:
            raise RefreshAlreadyActiveError(
                f"Refresh already active for cd_cvm={cd_cvm}"
            )

        return RefreshDispatchDTO(
            status="queued",
            cd_cvm=int(cd_cvm),
            job_id=str(job.id),
            accepted_at=str(job.requested_at),
            message=str(
                job.progress_message
                or "Request queued for internal processing."
            ),
            status_reason_code="refresh_queued",
            status_reason_message=(
                "Request accepted and awaiting internal processing."
            ),
            is_retry_allowed=False,
        )
