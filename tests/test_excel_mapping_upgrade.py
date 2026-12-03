"""Excel mapping tables (analyst work) in their ADR 0012 shape, and the copy from the old shape (#725, #728).

The old shape is the one CVMAnalytics v0.31.0 wrote (``tests/fixtures/legacy_v0_31_0_database.sql``): overrides
keyed by ``company_id`` and a period label. Every migrated database has the new shape (migration 5).
"""
from __future__ import annotations

import pytest
from sqlalchemy import exc, text

from src.financials.database import init_db_tables
from src.financials.excel_mapping import (
    EXCEL_MAPPING_TABLES as TABLES,
    ExcelMappingRepository,
    ModelMappingDefinition,
    copy_excel_mappings,
)
from src.financials.financial_tables import period_label
from src.platform.db import create_sqlite_engine
from tests.financial_rows import load_v0_31_0_database


@pytest.fixture
def legacy(tmp_path):
    """The v0.31.0 database: two presets, a company default, four overrides and two aliases."""
    path = load_v0_31_0_database(tmp_path / "legacy.db")
    engine = create_sqlite_engine(f"sqlite:///{path}")
    yield engine
    engine.dispose()


@pytest.fixture
def target(tmp_path):
    """A new database with every migration and the companies the mappings name."""
    engine = create_sqlite_engine(f"sqlite:///{tmp_path / 'target.db'}")
    init_db_tables(engine)
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO companies (cd_cvm, company_name, updated_at) "
                          "VALUES (1234, 'MAPPING CO', 'x'), (5678, 'OTHER CO', 'x')"))
    yield engine
    engine.dispose()


def _rows(engine, table: str) -> list[tuple]:
    with engine.connect() as conn:
        return sorted((tuple(row) for row in conn.execute(text(f"SELECT * FROM {table}"))), key=repr)


def _copy(legacy, target) -> dict[str, int]:
    """What the upgrade does: the legacy file attached as ``legacy``, copied inside the new database's transaction."""
    path = legacy.url.database
    with target.connect() as conn:
        conn.exec_driver_sql("ATTACH DATABASE ? AS legacy", (path,))
        conn.commit()
        try:
            with conn.begin():
                conn.exec_driver_sql("BEGIN IMMEDIATE")  # as the upgrade: one explicit transaction
                return copy_excel_mappings(conn, "legacy.{}")
        finally:
            conn.exec_driver_sql("DETACH DATABASE legacy")


def test_copy_keeps_every_analyst_row_with_the_override_period_split(legacy, target):
    counts = _copy(legacy, target)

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


def test_declared_keys_cascade_entries_and_protect_company_defaults(legacy, target):
    _copy(legacy, target)
    first, second = (row[0] for row in _rows(target, "excel_mapping_presets"))  # sorted: First's id, Second's id
    with target.connect() as conn:
        default = conn.execute(text("SELECT preset_id FROM excel_mapping_company_defaults")).scalar()
    other = second if default == first else first
    repository = ExcelMappingRepository(target)

    saved = repository.save_preset(ModelMappingDefinition.from_payload(
        {**repository.load_preset(default).to_dict(), "name": "Default, renamed"}))

    assert saved.name == "Default, renamed" and len(saved.entries) == 2
    assert repository.get_company_default_preset_id(1234) == default
    with pytest.raises(exc.IntegrityError), target.begin() as conn:  # still some company's default
        conn.execute(text("DELETE FROM excel_mapping_presets WHERE preset_id = :id"), {"id": default})
    with target.begin() as conn:
        conn.execute(text("DELETE FROM excel_mapping_presets WHERE preset_id = :id"), {"id": other})
    assert {row[0] for row in _rows(target, "excel_mapping_entries")} == {default}
    assert {row[0] for row in _rows(target, "excel_mapping_sources")} == {default}


@pytest.mark.parametrize("problem, message", [
    ("UPDATE excel_mapping_overrides SET period_label = 'FY2024' WHERE period_label = '2024'", "'FY2024'"),
    ("UPDATE excel_mapping_company_defaults SET cd_cvm = 9999", "excel_mapping_company_defaults"),
    ("DELETE FROM excel_mapping_entries WHERE target_id = 'BPA:1'", "excel_mapping_sources"),
])
def test_a_row_the_new_tables_cannot_hold_refuses_the_whole_copy(legacy, target, problem, message):
    with legacy.begin() as conn:
        conn.execute(text(problem))

    with pytest.raises(ValueError, match=message):
        _copy(legacy, target)

    assert all(_rows(target, table) == [] for table in TABLES)
