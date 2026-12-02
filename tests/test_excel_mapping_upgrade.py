"""Excel mapping tables (analyst work) in their ADR 0012 shape, and the copy the upgrade runs (#725, for #727)."""
from __future__ import annotations

import pytest
from sqlalchemy import exc, text

from src.financials import excel_mapping
from src.financials.database import init_db_tables
from src.financials.excel_mapping import (
    EXCEL_MAPPING_TABLES_ADR_0012,
    ExcelMappingRepository,
    ModelMappingDefinition,
    ModelMappingEntry,
    ModelMappingSource,
    copy_excel_mappings,
)
from src.financials.financial_tables import period_label
from src.financials.resolver import ModelResolver
from src.platform.db import build_engine
from src.platform.settings import build_settings

TABLES = ("excel_mapping_presets", "excel_mapping_entries", "excel_mapping_sources",
          "excel_mapping_company_defaults", "excel_mapping_aliases", "excel_mapping_overrides")


@pytest.fixture
def engines(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    made = []

    def engine(name: str):
        settings = build_settings(project_root=tmp_path / name)
        settings.paths.db_path.parent.mkdir(parents=True)
        made.append(build_engine(settings))
        init_db_tables(made[-1])
        with made[-1].begin() as conn:
            conn.execute(text("INSERT INTO companies (cd_cvm, company_name, updated_at) "
                              "VALUES (1234, 'MAPPING CO', 'x'), (5678, 'OTHER CO', 'x')"))
        return made[-1]

    yield engine
    for made_engine in made:
        made_engine.dispose()


def _mapping(name: str, sign: int = -1) -> ModelMappingDefinition:
    revenue = ModelMappingEntry(
        target_id="DRE:3.01", target_label="Net revenue", group="Income Statement", statement_type="DRE",
        display_order=0, operation="sum_with_sign", required=True,
        sources=(ModelMappingSource("DRE", "3.01", "3.01", "Receita", 1, 0),
                 ModelMappingSource("DRE", "3.02", "3.02", "Custo", sign, 1)))
    assets = ModelMappingEntry(
        target_id="BPA:1", target_label="Total assets", group="Balance Sheet", statement_type="BPA",
        display_order=1, operation="direct", is_subtotal=True, sources=(ModelMappingSource("BPA", "1"),))
    return ModelMappingDefinition(preset_id="", name=name, description=None, origin="user",
                                  default_mapping_version="model-mapping-v1", notes="analyst note",
                                  sector_tags=("Utilities",), entries=(revenue, assets))


def _legacy(engine) -> dict[str, str]:
    """Analyst work as the current app writes it; returns the saved preset ids."""
    repository = ExcelMappingRepository(engine)
    first = repository.save_preset(_mapping("First")).preset_id
    second = repository.save_preset(_mapping("Second", sign=1)).preset_id
    repository.set_company_default_preset(1234, first)
    resolver = ModelResolver(engine)
    for period, code in (("2024", "3.03"), ("3Q24", "3.05"), ("GLOBAL", "3.01")):
        resolver.save_override(1234, "DRE:3.01", period, code, "label", -1 if period == "3Q24" else 1)
    resolver.save_override(5678, "BPA:1", "1Q25", "1.01")
    resolver.add_alias("DRE:3.01", "Receita Liquida")
    resolver.add_alias("DRE:3.01", "Receita Financeira", match_type="negative")
    return {"first": first, "second": second}


def _target(engine):
    """What the cutover migration does (#728): the current mapping tables replaced by their ADR 0012 shape."""
    with engine.begin() as conn:
        for table in TABLES:
            conn.execute(text(f"DROP TABLE {table}"))
        for statement in EXCEL_MAPPING_TABLES_ADR_0012:
            conn.execute(text(statement))
    return engine


def _rows(engine, table: str) -> list[tuple]:
    with engine.connect() as conn:
        return sorted((tuple(row) for row in conn.execute(text(f"SELECT * FROM {table}"))), key=repr)


def test_copy_keeps_every_analyst_row_with_the_override_period_split(engines):
    legacy = engines("legacy")
    _legacy(legacy)
    target = _target(engines("target"))

    with legacy.connect() as source, target.begin() as conn:
        counts = copy_excel_mappings(source, conn)

    assert counts == {table: len(_rows(legacy, table)) for table in TABLES}
    assert counts["excel_mapping_overrides"] == 4 and counts["excel_mapping_sources"] == 6
    for table in TABLES[:-1]:  # same columns: every row as it was
        assert _rows(target, table) == _rows(legacy, table), table
    copied = {(cd, target_id, "GLOBAL" if year is None else period_label(year, period), *rest)
              for cd, target_id, year, period, *rest in _rows(target, "excel_mapping_overrides")}
    assert copied == set(_rows(legacy, "excel_mapping_overrides"))
    with target.connect() as conn:
        assert conn.execute(text(
            "SELECT fiscal_year, period FROM excel_mapping_overrides ORDER BY cd_cvm, fiscal_year, period")).all() == [
            (None, None), (2024, "FY"), (2024, "Q3"), (2025, "Q1")]
        assert conn.execute(text("PRAGMA foreign_key_check")).all() == []


def test_declared_keys_cascade_entries_and_protect_company_defaults(engines, monkeypatch):
    legacy = engines("legacy")
    ids = _legacy(legacy)
    target = _target(engines("target"))
    with legacy.connect() as source, target.begin() as conn:
        copy_excel_mappings(source, conn)
    # The cutover replaces the lazy CREATE TABLE IF NOT EXISTS with the migration.
    monkeypatch.setattr(excel_mapping, "ensure_excel_mapping_tables_for_connection", lambda _conn: None)
    repository = ExcelMappingRepository(target)

    saved = repository.save_preset(ModelMappingDefinition.from_payload(
        {**repository.load_preset(ids["first"]).to_dict(), "name": "First, renamed"}))

    assert saved.name == "First, renamed" and len(saved.entries) == 2
    assert repository.get_company_default_preset_id(1234) == ids["first"]
    with pytest.raises(exc.IntegrityError), target.begin() as conn:  # still some company's default
        conn.execute(text("DELETE FROM excel_mapping_presets WHERE preset_id = :id"), {"id": ids["first"]})
    with target.begin() as conn:
        conn.execute(text("DELETE FROM excel_mapping_presets WHERE preset_id = :id"), {"id": ids["second"]})
    assert {row[0] for row in _rows(target, "excel_mapping_entries")} == {ids["first"]}
    assert {row[0] for row in _rows(target, "excel_mapping_sources")} == {ids["first"]}


@pytest.mark.parametrize("problem, message", [
    ("UPDATE excel_mapping_overrides SET period_label = 'FY2024' WHERE period_label = '2024'", "'FY2024'"),
    ("UPDATE excel_mapping_company_defaults SET cd_cvm = 9999", "excel_mapping_company_defaults"),
    ("DELETE FROM excel_mapping_entries WHERE target_id = 'BPA:1'", "excel_mapping_sources"),
])
def test_a_row_the_new_tables_cannot_hold_refuses_the_whole_copy(engines, problem, message):
    legacy = engines("legacy")
    _legacy(legacy)
    with legacy.begin() as conn:
        conn.execute(text(problem))
    target = _target(engines("target"))

    with pytest.raises(ValueError, match=message), legacy.connect() as source, target.begin() as conn:
        copy_excel_mappings(source, conn)

    assert all(_rows(target, table) == [] for table in TABLES)
