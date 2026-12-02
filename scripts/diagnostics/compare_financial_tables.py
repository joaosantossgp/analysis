"""Compare the current financial tables with the ADR 0012 tables written beside them (#723).

For a database imported with the dev flag CVMANALYTICS_DEV_NEW_FINANCIAL_TABLES=1:

    python scripts/diagnostics/compare_financial_tables.py <cvm_financials.db> [--cd-cvm N]

Rebuilds every financial_reports cell, lineage record, source observation payload
and QA event from the new tables and lists each difference. Read-only; exits 1
when a difference is found. ``compare_financial_reads.py`` compares the public
reads built on them (#724).
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import pandas as pd  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from src.financials.financial_tables import period_label  # noqa: E402
from src.financials.periodization import QA_ACTION, observation_unit  # noqa: E402
from src.financials.utils import generate_line_id_base  # noqa: E402

# Old observation payload fields the new tables do not store per observation:
# the company CNPJ as printed in the CSV and the import's company-type guess.
NOT_STORED = ("CNPJ_CIA", "COMPANY_TYPE")
_COUNTED = {
    "financial_reports": '"CD_CVM"', "financial_source_observations": "cd_cvm", "financial_value_lineage": "cd_cvm",
    "qa_logs": '"CD_CVM"', "source_observations": "cd_cvm", "financial_values": "cd_cvm", "qa_events": "cd_cvm",
    "financial_value_inputs": None, "qa_event_periods": None, "qa_event_inputs": None, "accounts": None,
    "source_files": None, "data_update_runs": None,
}


def compare_financial_tables(conn, cd_cvm: int | None = None) -> dict:
    """Row counts and every difference between the current and the new tables (one company or all)."""
    params = {"cvm": cd_cvm}
    counts = {table: conn.execute(text(
        f"SELECT count(*) FROM {table}" + (f" WHERE :cvm IS NULL OR {column} = :cvm" if column else "")
    ), params).scalar() for table, column in _COUNTED.items()}
    hashes = dict(conn.execute(text("SELECT id, lower(hex(content_hash)) FROM source_observations "
                                    "WHERE :cvm IS NULL OR cd_cvm = :cvm"), params).all())
    mismatches: list[str] = []
    not_stored = _compare_observations(conn, params, mismatches)
    cells_without_lineage = _compare_values(conn, params, hashes, mismatches)
    _compare_qa(conn, params, hashes, mismatches)
    return {"counts": counts, "mismatches": mismatches, "cells_without_lineage": cells_without_lineage,
            "not_stored": dict(not_stored)}


def _rebuilt_observation(row) -> dict:
    statement = row["statement"]
    rebuilt = {
        "observation_id": row["hash"], "CD_CVM": row["cd_cvm"], "DT_REFER": row["reference_date"],
        "VERSAO": str(row["filing_version"]), "GRUPO_DFP": row["group_label"], "MOEDA": row["currency"],
        "ESCALA_MOEDA": row["scale"], "ORDEM_EXERC": "ÚLTIMO", "DT_INI_EXERC": row["period_start"],
        "DT_FIM_EXERC": row["period_end"], "CD_CONTA": row["cd_conta"], "DS_CONTA": row["description"],
        "VL_CONTA": row["value"], "RAW_VL_CONTA": row["raw_value"], "ST_CONTA_FIXA": {1: "S", 0: "N"}.get(row["is_fixed"]),
        "DS_CONTA_norm": row["description_norm"], "SOURCE_FILE": row["member_name"], "PERIOD_TYPE": row["filing_kind"],
        "REPORT_TYPE": row["basis"], "STATEMENT_TYPE": statement, "STMT_TYPE_INTERNAL": statement,
        "LINE_ID_BASE": generate_line_id_base(
            pd.Series({"CD_CONTA": row["cd_conta"], "DS_CONTA_norm": row["description_norm"]}), statement),
    }
    rebuilt["UNIT"] = observation_unit(rebuilt, statement)
    return rebuilt


def _compare_observations(conn, params, mismatches) -> Counter:
    old = {row.observation_id: row for row in conn.execute(text(
        "SELECT observation_id, cd_cvm, statement_type, report_year, payload_json, imported_at "
        "FROM financial_source_observations WHERE :cvm IS NULL OR cd_cvm = :cvm"), params)}
    new = {row.hash: row._mapping for row in conn.execute(text(
        "SELECT lower(hex(o.content_hash)) AS hash, o.*, a.statement, a.cd_conta, a.description, a.description_norm, "
        "f.member_name, f.filing_kind FROM source_observations o JOIN accounts a ON a.id = o.account_id "
        "JOIN source_files f ON f.id = o.source_file_id WHERE :cvm IS NULL OR o.cd_cvm = :cvm"), params)}
    mismatches += [f"observation {key}: missing from source_observations" for key in sorted(old.keys() - new.keys())]
    mismatches += [f"observation {key}: not in financial_source_observations" for key in sorted(new.keys() - old.keys())]
    not_stored = Counter()
    for key in sorted(old.keys() & new.keys()):
        row, stored = old[key], new[key]
        rebuilt = _rebuilt_observation(stored)
        for field, value in json.loads(row.payload_json).items():
            if field in NOT_STORED:
                not_stored[field] += 1
            elif field not in rebuilt:
                mismatches.append(f"observation {key}: field {field} has no column")
            elif rebuilt[field] != value:
                mismatches.append(f"observation {key}: {field} {value!r} != {rebuilt[field]!r}")
        for name, before, after in (("cd_cvm", row.cd_cvm, stored["cd_cvm"]),
                                    ("statement", row.statement_type, stored["statement"]),
                                    ("year", row.report_year, stored["fiscal_year"]),
                                    ("imported_at", row.imported_at, stored["first_imported_at"])):
            if before != after:
                mismatches.append(f"observation {key}: {name} {before!r} != {after!r}")
    return not_stored


def _compare_values(conn, params, hashes, mismatches) -> int:
    """financial_reports cells and lineage records against financial_values; returns cells with no lineage."""
    reports = {tuple(row[:4]): row for row in conn.execute(text(
        'SELECT "CD_CVM", "STATEMENT_TYPE", "PERIOD_LABEL", "LINE_ID_BASE", "REPORT_YEAR", "CD_CONTA", "DS_CONTA", '
        '"STANDARD_NAME", "QA_CONFLICT", "VL_CONTA", "COMPANY_NAME", "COMPANY_TYPE" FROM financial_reports '
        'WHERE :cvm IS NULL OR "CD_CVM" = :cvm'), params)}
    lineage = {tuple(row[:4]): json.loads(row[4]) for row in conn.execute(text(
        "SELECT cd_cvm, statement_type, period_label, line_id_base, payload_json FROM financial_value_lineage "
        "WHERE :cvm IS NULL OR cd_cvm = :cvm"), params)}
    companies = {row[0]: tuple(row[1:]) for row in conn.execute(text(
        "SELECT cd_cvm, company_name, company_type FROM companies"))}
    inputs = defaultdict(list)
    for value_id, observation_id in conn.execute(text(
            "SELECT i.value_id, i.observation_id FROM financial_value_inputs i JOIN financial_values v "
            "ON v.id = i.value_id WHERE :cvm IS NULL OR v.cd_cvm = :cvm ORDER BY i.value_id, i.position"), params):
        inputs[value_id].append(hashes[observation_id])
    cells = {}
    for row in conn.execute(text(
            "SELECT v.*, a.cd_conta, a.description FROM financial_values v JOIN accounts a ON a.id = v.account_id "
            "WHERE :cvm IS NULL OR v.cd_cvm = :cvm"), params):
        key = (row.cd_cvm, row.statement, period_label(row.fiscal_year, row.period), row.line_id)
        if key in cells:
            mismatches.append(f"cell {key}: stored for more than one basis; financial_reports holds one")
        cells[key] = row
    mismatches += [f"cell {key}: missing from financial_values" for key in sorted(reports.keys() - cells.keys())]
    mismatches += [f"cell {key}: not in financial_reports" for key in sorted(cells.keys() - reports.keys())]
    mismatches += [f"lineage {key}: no financial_values cell" for key in sorted(lineage.keys() - cells.keys())]
    without_lineage = 0
    for key in sorted(reports.keys() & cells.keys()):
        old, cell = reports[key], cells[key]
        name, company_type = companies.get(cell.cd_cvm, (None, None))
        rebuilt = {"REPORT_YEAR": cell.fiscal_year, "CD_CONTA": cell.cd_conta, "DS_CONTA": cell.description,
                   "STANDARD_NAME": cell.standard_name, "QA_CONFLICT": cell.status == "unavailable",
                   "VL_CONTA": cell.value, "COMPANY_NAME": name, "COMPANY_TYPE": company_type}
        stored = dict(zip(rebuilt, old[4:]))
        stored["QA_CONFLICT"] = None if stored["QA_CONFLICT"] is None else bool(stored["QA_CONFLICT"])
        mismatches += [f"cell {key}: {field} {stored[field]!r} != {value!r}"
                       for field, value in rebuilt.items() if stored[field] != value]
        source_ids = inputs.get(cell.id) or ([hashes[cell.source_observation_id]] if cell.source_observation_id else [])
        record = lineage.get(key)
        if record is None:
            # The current writer stores these cells in financial_reports only (null, QA_CONFLICT).
            if (cell.status, cell.value, cell.unit, source_ids) == ("unavailable", None, None, []):
                without_lineage += 1
            else:
                mismatches.append(f"cell {key}: no lineage record, yet stored as {cell.status} with unit {cell.unit!r}")
            continue
        rebuilt_record = {"line_id_base": cell.line_id, "period": key[2], "year": cell.fiscal_year,
                          "statement": cell.statement, "unit": cell.unit, "status": cell.status,
                          "formula": cell.formula, "description": cell.description, "source_ids": source_ids}
        if rebuilt_record != record:
            fields = sorted(k for k in record.keys() | rebuilt_record.keys() if record.get(k) != rebuilt_record.get(k))
            mismatches.append(f"lineage {key}: {fields} differ")
    return without_lineage


def _canonical(event: dict) -> str:
    return json.dumps(event, sort_keys=True, ensure_ascii=False, default=str)


def _compare_qa(conn, params, hashes, mismatches) -> None:
    old = Counter(_canonical(json.loads(details)) if details else "<no DETAILS_JSON>" for (details,) in conn.execute(
        text('SELECT "DETAILS_JSON" FROM qa_logs WHERE :cvm IS NULL OR "CD_CVM" = :cvm'), params))
    periods, inputs = defaultdict(list), defaultdict(list)
    company = "JOIN qa_events e ON e.id = c.event_id WHERE :cvm IS NULL OR e.cd_cvm = :cvm"
    for event_id, *period in conn.execute(text(
            f"SELECT c.event_id, c.fiscal_year, c.period, c.missing_input FROM qa_event_periods c {company}"), params):
        periods[event_id].append(period)
    for event_id, observation_id in conn.execute(text(
            f"SELECT c.event_id, c.observation_id FROM qa_event_inputs c {company} ORDER BY c.event_id, c.position"),
            params):
        inputs[event_id].append(hashes[observation_id])
    new = Counter()
    for row in conn.execute(text(
            "SELECT e.*, a.cd_conta, a.description FROM qa_events e LEFT JOIN accounts a ON a.id = e.account_id "
            "WHERE :cvm IS NULL OR e.cd_cvm = :cvm"), params):
        base = {"type": row.type, "statement": row.statement, "cd_cvm": row.cd_cvm, "line_id_base": row.line_id,
                "cd_conta": row.cd_conta, "description": row.description, "unit": row.unit,
                "source_ids": inputs.get(row.id, []), "action": QA_ACTION}
        base.update({field: value for field, value in (("expected", row.expected), ("actual", row.actual),
                                                       ("diff", row.difference)) if value is not None})
        for year, period, missing in periods.get(row.id, []):
            event = {**base, "year": year, "period": period_label(year, period)}
            if missing is not None:
                event["missing_inputs"] = [missing]
            new[_canonical(event)] += 1
    mismatches += [f"qa_logs event not rebuilt from qa_events ({count}x): {event}" for event, count in (old - new).items()]
    mismatches += [f"qa_events event not in qa_logs ({count}x): {event}" for event, count in (new - old).items()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare the current financial tables with the ADR 0012 tables.")
    parser.add_argument("database", type=Path)
    parser.add_argument("--cd-cvm", type=int)
    args = parser.parse_args(argv)
    engine = create_engine(f"sqlite:///file:{args.database.resolve().as_posix()}?mode=ro&uri=true")
    try:
        with engine.connect() as conn:
            report = compare_financial_tables(conn, args.cd_cvm)
    finally:
        engine.dispose()
    print(json.dumps({**report, "mismatches": report["mismatches"][:50], "mismatch_count": len(report["mismatches"])},
                     indent=2, ensure_ascii=False))
    return 1 if report["mismatches"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
