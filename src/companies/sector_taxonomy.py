from __future__ import annotations

import re
import unicodedata

from src.financials.financial_tables import new_tables_enabled

# companies classification columns -> company_classification view columns (migration 3, #724).
_CLASSIFICATION_VIEW_COLUMNS = {
    "gics_sector": "sector_name",
    "gics_sector_slug": "sector_slug",
    "gics_industry_group": "industry_group_name",
    "gics_industry": "industry_name",
    "gics_sub_industry": "sub_industry_name",
    "gics_sub_industry_code": "sub_industry_code",
    "classification_origin": "origin",
}


def company_classification_sql(column: str, table_alias: str | None = "c") -> str:
    """A ``companies`` classification column; with the dev flag on, read from the
    ``company_classification`` view instead of the copy on ``companies`` (#724)."""
    prefix = f"{table_alias}." if table_alias else ""
    if not new_tables_enabled():
        return f"{prefix}{column}"
    key = f"{table_alias}.cd_cvm" if table_alias else "companies.cd_cvm"
    return f"(SELECT cc.{_CLASSIFICATION_VIEW_COLUMNS[column]} FROM company_classification cc WHERE cc.cd_cvm = {key})"


def canonical_sector_name(primary: str | None, setor_cvm: str | None) -> str:
    for raw_value in (primary, setor_cvm):
        normalized = _normalize_label(raw_value)
        if normalized:
            return normalized
    return "Nao classificado"


def sector_slugify(sector_name: str | None) -> str:
    base = canonical_sector_name(sector_name, None)
    ascii_value = unicodedata.normalize("NFKD", base).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_value.lower()).strip("-")
    return slug or "nao-classificado"


def canonical_sector_sql(table_alias: str | None = "c") -> str:
    # The canonical sector is the materialized GICS sector; CVM labels are metadata only.
    return f"""
COALESCE(
    NULLIF(TRIM({company_classification_sql("gics_sector", table_alias)}), ''),
    'Nao classificado'
)
"""


def gics_sector_bucket_sql(
    company_columns: frozenset[str],
    *,
    table_alias: str | None = "c",
) -> str:
    if "gics_sector" in company_columns or new_tables_enabled():
        sector = company_classification_sql("gics_sector", table_alias)
        return f"COALESCE(NULLIF(TRIM({sector}), ''), 'Sem classificacao GICS')"
    return "'Sem classificacao GICS'"


def _normalize_label(raw_value: str | None) -> str | None:
    if raw_value is None:
        return None
    collapsed = re.sub(r"\s+", " ", str(raw_value)).strip()
    return collapsed or None
