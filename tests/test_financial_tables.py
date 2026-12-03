"""ADR 0012 financial tables written beside the current ones behind a dev flag (#723)."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest
from sqlalchemy import text

from scripts.diagnostics.compare_financial_tables import compare_financial_tables
from src.financials import financial_tables
from src.financials.financial_tables import NEW_TABLES_FLAG, new_tables_enabled
from src.financials.scraper import CVMScraper
from src.financials.standardizer import AccountStandardizer
from src.platform.settings import build_settings

REPO = Path(__file__).resolve().parents[1]
NEW_TABLES = ("gics_sub_industries", "source_files", "accounts", "source_observations", "financial_values",
              "financial_value_inputs", "qa_events", "qa_event_periods", "qa_event_inputs", "data_update_runs")
OLD_TABLES = ("financial_reports", "financial_source_observations", "financial_value_lineage", "qa_logs")
VALE_ROWS = json.loads((REPO / "tests/fixtures/vale_2024_financial_qa.json").read_text(encoding="utf8"))["rows"]


def _write_zips(raw_dir: Path, rows: list[dict]) -> None:
    """Write source rows back into CVM-shaped yearly ZIPs: one CSV member per source file."""
    members: dict[str, list[dict]] = {}
    for row in rows:
        members.setdefault(row["SOURCE_FILE"], []).append(
            {k: v for k, v in row.items() if k not in ("SOURCE_FILE", "SOURCE_CSV_LINE_END")})
    for member, member_rows in members.items():
        buffer = io.StringIO(newline="")
        writer = csv.DictWriter(buffer, fieldnames=list(member_rows[0]), delimiter=";")
        writer.writeheader()
        writer.writerows(member_rows)
        doc, year = member.split("_")[0], member.rsplit("_", 1)[1][:4]
        with zipfile.ZipFile(raw_dir / f"{doc}_cia_aberta_{year}.zip", "a") as archive:
            archive.writestr(member, buffer.getvalue().encode("latin1"))


@pytest.fixture
def importer(tmp_path, monkeypatch):
    """The real reader and writer on the Vale 2024 rows, offline, in a temporary data root."""
    monkeypatch.delenv(NEW_TABLES_FLAG, raising=False)
    monkeypatch.setattr("src.companies.identity.CompanyIdentityResolver.resolve", lambda *_: None)
    scraper = CVMScraper(settings=build_settings(project_root=tmp_path), data_dir=str(tmp_path / "data"))
    scraper.standardizer = AccountStandardizer(str(REPO / "data/import/canonical_accounts.csv"))
    _write_zips(Path(scraper.raw_dir), VALE_ROWS)
    yield scraper
    scraper.db._engine.dispose()


@pytest.fixture
def flag_on(monkeypatch):
    monkeypatch.setenv(NEW_TABLES_FLAG, "1")


def _import(scraper, years=(2024,)) -> int:
    reports, qa = scraper.process_all_reports(scraper.process_data(4170, list(years)))
    return scraper.persist_reports("VALE", 4170, reports, qa)


def _rows(db, sql: str, **params) -> list[str]:
    with db._engine.connect() as conn:
        return sorted(map(repr, conn.execute(text(sql), params)))


def _counts(db, tables) -> dict[str, int]:
    with db._engine.connect() as conn:
        return {table: conn.execute(text(f"SELECT count(*) FROM {table}")).scalar() for table in tables}


def _old_tables(db) -> dict[str, list[str]]:
    """Current tables without their autoincrement ids, which a re-import renews."""
    with db._engine.connect() as conn:
        return {table: sorted(repr({k: v for k, v in row._mapping.items() if k != "id"})
                              for row in conn.execute(text(f"SELECT * FROM {table}")))
                for table in OLD_TABLES}


def _new_tables(db, year: int | None = None) -> dict[str, list[str]]:
    """New-table content keyed by natural keys, so rewritten rows compare equal."""
    scoped = {
        "values": "SELECT cd_cvm, basis, statement, fiscal_year, period, line_id, account_id, standard_name, value, "
                  "unit, status, formula, source_observation_id FROM financial_values WHERE :y IS NULL OR fiscal_year = :y",
        "value_inputs": "SELECT v.statement, v.fiscal_year, v.period, v.line_id, i.position, i.observation_id "
                        "FROM financial_value_inputs i JOIN financial_values v ON v.id = i.value_id "
                        "WHERE :y IS NULL OR v.fiscal_year = :y",
        "qa": "SELECT e.cd_cvm, e.basis, e.statement, e.type, e.line_id, e.account_id, e.unit, e.expected, e.actual, "
              "e.difference, p.fiscal_year, p.period, p.missing_input, (SELECT group_concat(observation_id) FROM "
              "(SELECT observation_id FROM qa_event_inputs WHERE event_id = e.id ORDER BY position)) "
              "FROM qa_events e JOIN qa_event_periods p ON p.event_id = e.id WHERE :y IS NULL OR p.fiscal_year = :y",
        "observations": "SELECT * FROM source_observations WHERE :y IS NULL OR fiscal_year = :y",
    }
    snapshot = {name: _rows(db, sql, y=year) for name, sql in scoped.items()}
    if year is None:
        snapshot.update(accounts=_rows(db, "SELECT * FROM accounts"), files=_rows(db, "SELECT * FROM source_files"))
    return snapshot


def _failed_import_runs(db) -> list[tuple]:
    with db._engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT cd_cvm, start_year, end_year, state, companies_done, error_message FROM data_update_runs "
            "WHERE kind = 'company_import' AND state = 'error'")).all()
    assert all("Error: " in row[-1] for row in rows)
    return [tuple(row[:-1]) for row in rows]


def _compare(db) -> dict:
    with db._engine.connect() as conn:
        return compare_financial_tables(conn)


def test_flag_is_off_by_default_and_never_on_in_the_packaged_app(monkeypatch):
    monkeypatch.delenv(NEW_TABLES_FLAG, raising=False)
    assert not new_tables_enabled()
    monkeypatch.setenv(NEW_TABLES_FLAG, "1")
    assert new_tables_enabled()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    assert not new_tables_enabled()


def test_migration_creates_strict_tables_with_declared_keys(importer):
    with importer.db._engine.connect() as conn:
        strict = {row[1]: row[5] for row in conn.exec_driver_sql("PRAGMA table_list") if row[1] in NEW_TABLES}
        parents = {table: {row[2] for row in conn.exec_driver_sql(f"PRAGMA foreign_key_list({table})")}
                   for table in NEW_TABLES}
    assert strict == dict.fromkeys(NEW_TABLES, 1)
    assert parents == {
        "gics_sub_industries": set(), "source_files": set(), "accounts": set(), "data_update_runs": set(),
        "source_observations": {"companies", "source_files", "accounts"},
        "financial_values": {"companies", "accounts", "source_observations", "data_update_runs"},
        "financial_value_inputs": {"financial_values", "source_observations"},
        "qa_events": {"companies", "accounts", "data_update_runs"},
        "qa_event_periods": {"qa_events"},
        "qa_event_inputs": {"qa_events", "source_observations"},
    }


def test_flag_off_writes_no_new_rows(importer):
    assert _import(importer) > 0
    assert set(_counts(importer.db, NEW_TABLES).values()) == {0}


def test_new_tables_reproduce_the_vale_import(importer, flag_on):
    assert _import(importer) > 0

    report = _compare(importer.db)
    assert report["mismatches"] == []
    counts = report["counts"]
    assert counts["financial_values"] == counts["financial_reports"] > 0
    assert counts["source_observations"] == counts["financial_source_observations"] > 0
    # One event per problem: the per-period copies of ACCOUNT_IDENTITY_AMBIGUOUS collapse.
    assert counts["qa_event_periods"] == counts["qa_logs"] > counts["qa_events"] > 0
    assert report["not_stored"] == {"CNPJ_CIA": counts["source_observations"],
                                    "COMPANY_TYPE": counts["source_observations"]}

    db = importer.db
    eps = "SELECT v.period, v.value, v.unit, v.status FROM financial_values v JOIN accounts a ON a.id = v.account_id " \
          "WHERE a.cd_conta = '3.99.01.02' AND v.period IN ('Q3', 'Q4')"
    assert _rows(db, eps) == sorted(map(repr, [("Q3", 3.14, "BRL/share", "reported"),
                                               ("Q4", None, "BRL/share", "unavailable")]))
    raw = "SELECT o.raw_value FROM source_observations o JOIN accounts a ON a.id = o.account_id " \
          "WHERE a.cd_conta = '3.99.01.02' AND o.period_end = '2024-09-30'"
    assert _rows(db, raw) == sorted(map(repr, [("8.4800000000",), ("3.1400000000",)]))
    assert _rows(db, "SELECT DISTINCT standard_name FROM financial_values v JOIN accounts a ON a.id = v.account_id "
                     "WHERE a.cd_conta = '3.01'") == [repr(("Receita de Venda de Bens e/ou Serviços",))]
    zip_path = Path(importer.raw_dir) / "dfp_cia_aberta_2024.zip"
    assert _rows(db, "SELECT zip_name, source_url, zip_sha256, zip_size_bytes, downloaded_at_is_import_time "
                     "FROM source_files WHERE member_name = 'dfp_cia_aberta_DRE_con_2024.csv'") == [repr((
        "dfp_cia_aberta_2024.zip", f"{importer.base_url}/DFP/DADOS/dfp_cia_aberta_2024.zip",
        hashlib.sha256(zip_path.read_bytes()).hexdigest(), zip_path.stat().st_size, 1))]


def test_cells_without_lineage_duplicate_sources_and_stocks_are_kept(importer, flag_on):
    revenue = next(r for r in VALE_ROWS if r["CD_CONTA"] == "3.01" and r["SOURCE_FILE"].startswith("dfp"))
    revenue_2023 = {k: str(v).replace("2024", "2023") if k.startswith(("DT_", "SOURCE")) else v
                    for k, v in revenue.items()}
    assets = {k: v for k, v in revenue_2023.items() if k != "DT_INI_EXERC"}
    assets.update(SOURCE_FILE="dfp_cia_aberta_BPA_con_2023.csv", GRUPO_DFP="DF Consolidado - Balanço Patrimonial Ativo",
                  CD_CONTA="1", DS_CONTA="Ativo Total", VL_CONTA="100.0000000000")
    _write_zips(Path(importer.raw_dir), [revenue_2023, revenue_2023, assets])  # the same CSV row twice

    _import(importer, years=(2023, 2024))

    report = _compare(importer.db)
    assert report["mismatches"] == []
    # 2024-only lines have 2023 cells in financial_reports (null, QA_CONFLICT) but no lineage record.
    assert report["cells_without_lineage"] > 0
    db = importer.db
    assert _rows(db, "SELECT DISTINCT status, value, unit FROM financial_values v WHERE fiscal_year = 2023 AND "
                     "NOT EXISTS (SELECT 1 FROM financial_value_inputs i WHERE i.value_id = v.id) AND unit IS NULL"
                 ) == [repr(("unavailable", None, None))]
    duplicate = "SELECT v.status, count(i.position) FROM financial_values v JOIN accounts a ON a.id = v.account_id " \
                "JOIN financial_value_inputs i ON i.value_id = v.id WHERE a.cd_conta = '3.01' AND v.fiscal_year = 2023 " \
                "AND v.period = 'FY' GROUP BY v.id"
    assert _rows(db, duplicate) == [repr(("reported", 2))]
    assert _rows(db, "SELECT o.period_start, o.period_end, v.value, v.status FROM source_observations o "
                     "JOIN accounts a ON a.id = o.account_id JOIN financial_values v ON v.source_observation_id = o.id "
                     "WHERE a.statement = 'BPA'") == [repr((None, "2023-12-31", 100.0, "reported"))]


def test_evidence_the_new_tables_cannot_hold_fails_the_whole_import(importer, flag_on):
    plain = pd.DataFrame([{"LINE_ID_BASE": "6.01", "CD_CONTA": "6.01", "DS_CONTA": "Cash", "2024": 10.0}])
    with pytest.raises(ValueError, match="no periodization evidence"):
        importer.db.insert_company_data("VALE", 4170, "comercial", {"DFC": plain}, [])
    counts = _counts(importer.db, OLD_TABLES + NEW_TABLES)
    assert counts.pop("data_update_runs") == 1  # the failed import is recorded (#726)
    assert set(counts.values()) == {0}
    assert _failed_import_runs(importer.db) == [(4170, 2024, 2024, "error", 0)]


def test_comparison_reports_a_changed_value(importer, flag_on):
    _import(importer)
    with importer.db._engine.begin() as conn:
        conn.execute(text("UPDATE financial_values SET value = value + 1 WHERE status = 'reported' "
                          "AND id = (SELECT min(id) FROM financial_values WHERE status = 'reported')"))
    assert any("VL_CONTA" in mismatch for mismatch in _compare(importer.db)["mismatches"])


def test_dual_write_leaves_the_current_tables_as_they_are(importer, monkeypatch):
    _import(importer)
    without_flag = _old_tables(importer.db)
    monkeypatch.setenv(NEW_TABLES_FLAG, "1")
    _import(importer)
    assert _old_tables(importer.db) == without_flag


def test_reimport_is_idempotent(importer, flag_on):
    _import(importer)
    first = _new_tables(importer.db)
    _import(importer)
    assert _new_tables(importer.db) == first
    assert _counts(importer.db, ["data_update_runs"]) == {"data_update_runs": 2}
    assert _compare(importer.db)["mismatches"] == []


def test_importing_another_year_keeps_earlier_years(importer, flag_on):
    _import(importer)
    year_2024 = _new_tables(importer.db, 2024)
    row = next(r for r in VALE_ROWS if r["SOURCE_FILE"].startswith("itr") and "DFC" in r["SOURCE_FILE"])
    _write_zips(Path(importer.raw_dir), [
        {k: str(v).replace("2024", "2025") if k in ("DT_REFER", "DT_INI_EXERC", "DT_FIM_EXERC", "SOURCE_FILE") else v
         for k, v in row.items()}])

    _import(importer, years=(2025,))

    assert _new_tables(importer.db, 2024) == year_2024
    assert _rows(importer.db, "SELECT DISTINCT fiscal_year FROM financial_values") == [repr((2024,)), repr((2025,))]
    assert _compare(importer.db)["mismatches"] == []


@pytest.mark.parametrize("failing", ["financial_reports", "new_qa"])
def test_a_failed_write_rolls_back_current_and_new_tables(importer, flag_on, monkeypatch, failing):
    _import(importer)
    old, new, runs = _old_tables(importer.db), _new_tables(importer.db), _counts(importer.db, ["data_update_runs"])
    if failing == "financial_reports":
        write = importer.db._to_sql_with_retry

        def fail(table, frame, conn):
            if table == "financial_reports":
                raise RuntimeError("injected failure")
            return write(table, frame, conn)

        monkeypatch.setattr(importer.db, "_to_sql_with_retry", fail)
    else:
        def fail(*_args, **_kwargs):
            raise RuntimeError("injected failure")

        monkeypatch.setattr(financial_tables, "_write_qa_events", fail)

    with pytest.raises(RuntimeError, match="injected failure"):
        _import(importer)

    assert _old_tables(importer.db) == old
    assert _new_tables(importer.db) == new
    # Rolled back with its rows, then recorded on its own as a failed import (#726).
    assert _counts(importer.db, ["data_update_runs"]) == {"data_update_runs": runs["data_update_runs"] + 1}
    assert _failed_import_runs(importer.db) == [(4170, 2024, 2024, "error", 0)]


def test_a_zip_downloaded_by_this_process_keeps_its_download_time(importer):
    zip_path = Path(importer.raw_dir) / "dfp_cia_aberta_2024.zip"
    payload = zip_path.read_bytes()
    zip_path.unlink()
    response = MagicMock(status_code=200)
    response.iter_content = lambda chunk_size: iter([payload])
    with patch("requests.get", return_value=response):
        assert importer.download_and_extract(2024, "DFP") is True

    reports, _ = importer.process_all_reports(importer.process_data(4170, [2024]))
    records = importer._source_file_records(reports)

    assert records["dfp_cia_aberta_DRE_con_2024.csv"]["downloaded_at"].endswith("+00:00")
    # Kept from before this process: the download time is unknown, so the import time stands in.
    assert records["itr_cia_aberta_DRE_con_2024.csv"]["downloaded_at"] is None
