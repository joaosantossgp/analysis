"""ADR 0012 financial tables, written beside the current ones behind a dev flag (#723).

``CVMDatabase.insert_company_data`` calls ``write_financial_tables`` in its own
transaction when ``new_tables_enabled()``, so the current and the new tables
commit or roll back together. Nothing reads the new tables yet (#724);
``scripts/diagnostics/compare_financial_tables.py`` checks them against the
current ones.
"""
from __future__ import annotations

import math
import os
import re
import sys

from sqlalchemy import bindparam, text

from src.financials.periodization import QA_ACTION

NEW_TABLES_FLAG = "CVMANALYTICS_DEV_NEW_FINANCIAL_TABLES"
_CHUNK = 900  # SQLite bound-parameter budget used elsewhere in this package
_FIXED = {"S": 1, "N": 0, None: None}
_QA_FIELDS = {"type", "statement", "cd_cvm", "line_id_base", "cd_conta", "description", "year", "period", "unit",
              "source_ids", "action", "missing_inputs", "expected", "actual", "diff"}


def new_tables_enabled() -> bool:
    """Dev flag: honored only when run from source, so the packaged (frozen) app never writes the new tables."""
    return os.environ.get(NEW_TABLES_FLAG) == "1" and not getattr(sys, "frozen", False)


def period_code(label: str) -> str:
    """``2024`` -> ``FY``, ``3Q24`` -> ``Q3``."""
    return "FY" if label.isdigit() else f"Q{label[0]}"


def period_label(year: int, period: str) -> str:
    """Inverse of ``period_code`` given the fiscal year: ``(2024, 'Q3')`` -> ``3Q24``."""
    return str(year) if period == "FY" else f"{period[1]}Q{year % 100:02}"


def label_year(label: str) -> int:
    # The rule financial_reports.REPORT_YEAR uses.
    return int(label) if label.isdigit() else 2000 + int(label[2:])


def write_financial_tables(conn, cd_cvm: int, reports: dict, qa_events: list[dict], *, scopes, source_files: dict,
                           imported_at: str) -> int:
    """Write one company import into the new tables; returns its ``data_update_runs`` id.

    ``scopes`` are the (statement, year) pairs this import replaces; ``source_files``
    maps each CSV member name to its ZIP provenance (``CVMScraper._source_file_records``).
    Raises instead of storing evidence it cannot represent.
    """
    frames = {statement: frame for statement, frame in reports.items() if frame is not None and not frame.empty}
    basis = _basis_by_statement(frames)
    observations = [obs for frame in frames.values() for obs in frame.attrs["source_observations"]]
    run_id = conn.execute(text(
        "INSERT INTO data_update_runs (kind, start_year, end_year, state, requested_at, started_at, finished_at, "
        "companies_total, companies_done) VALUES ('company_import', :start, :end, 'succeeded', :at, :at, :at, 1, 1)"
    ), {"start": min((y for _, y in scopes), default=None), "end": max((y for _, y in scopes), default=None),
        "at": imported_at}).lastrowid
    file_ids = _source_file_ids(conn, observations, source_files, imported_at)
    account_ids = _account_ids(conn, observations)
    observation_ids = _observation_ids(conn, cd_cvm, observations, file_ids, account_ids, imported_at)
    for statement, year in scopes:
        params = {"cvm": cd_cvm, "basis": basis[statement], "stmt": statement, "year": year}
        conn.execute(text("DELETE FROM financial_values WHERE cd_cvm = :cvm AND basis = :basis "
                          "AND statement = :stmt AND fiscal_year = :year"), params)
        # One QA event can span years: drop this year's periods, then events left without any.
        conn.execute(text("DELETE FROM qa_event_periods WHERE fiscal_year = :year AND event_id IN "
                          "(SELECT id FROM qa_events WHERE cd_cvm = :cvm AND basis = :basis AND statement = :stmt)"),
                     params)
        conn.execute(text("DELETE FROM qa_events WHERE cd_cvm = :cvm AND basis = :basis AND statement = :stmt "
                          "AND NOT EXISTS (SELECT 1 FROM qa_event_periods p WHERE p.event_id = qa_events.id)"), params)
    _write_values(conn, cd_cvm, frames, basis, account_ids, observation_ids, run_id)
    _write_qa_events(conn, cd_cvm, qa_events, basis, account_ids, observation_ids, run_id)
    return run_id


def _basis_by_statement(frames: dict) -> dict[str, str]:
    basis = {}
    for statement, frame in frames.items():
        if "value_lineage" not in frame.attrs:
            raise ValueError(f"{statement} rows carry no periodization evidence; the new tables need it")
        kinds = {obs.get("REPORT_TYPE") for obs in frame.attrs["source_observations"]}
        if len(kinds) != 1:
            raise ValueError(f"{statement} observations need one consolidated/individual basis, got {sorted(map(str, kinds))}")
        basis[statement] = kinds.pop()
    return basis


def _chunks(items: list) -> list[list]:
    return [items[i:i + _CHUNK] for i in range(0, len(items), _CHUNK)]


def _source_file_ids(conn, observations, source_files, imported_at) -> dict[str, int]:
    members = sorted({obs["SOURCE_FILE"] for obs in observations})
    missing = [member for member in members if member not in source_files]
    if missing:
        raise ValueError(f"no ZIP provenance for source files {missing}")
    rows = []
    for member in members:
        record = source_files[member]
        known = record.get("downloaded_at") is not None
        rows.append({**record, "member_name": member, "downloaded_at": record["downloaded_at"] if known else imported_at,
                     "import_time": 0 if known else 1})
    if rows:
        conn.execute(text(
            "INSERT INTO source_files (filing_kind, fiscal_year, member_name, zip_name, source_url, zip_sha256, "
            "zip_size_bytes, downloaded_at, downloaded_at_is_import_time) VALUES (:filing_kind, :fiscal_year, "
            ":member_name, :zip_name, :source_url, :zip_sha256, :zip_size_bytes, :downloaded_at, :import_time) "
            "ON CONFLICT (member_name, zip_sha256) DO NOTHING"), rows)
    stored = conn.execute(text("SELECT id, member_name, zip_sha256 FROM source_files WHERE member_name IN :members")
                          .bindparams(bindparam("members", expanding=True)), {"members": members}) if members else []
    return {member: file_id for file_id, member, sha in stored if sha == source_files[member]["zip_sha256"]}


def _account_ids(conn, observations) -> dict[tuple[str, str, str], int]:
    accounts = {(obs["STATEMENT_TYPE"], obs["CD_CONTA"], obs["DS_CONTA"]): obs["DS_CONTA_norm"] for obs in observations}
    if accounts:
        conn.execute(text(
            "INSERT INTO accounts (statement, cd_conta, description, description_norm) "
            "VALUES (:statement, :code, :description, :norm) ON CONFLICT (statement, cd_conta, description) DO NOTHING"
        ), [{"statement": s, "code": c, "description": d, "norm": n} for (s, c, d), n in accounts.items()])
    select = text("SELECT id, statement, cd_conta, description FROM accounts "
                  "WHERE statement = :statement AND cd_conta IN :codes").bindparams(bindparam("codes", expanding=True))
    ids = {}
    for statement in sorted({s for s, _, _ in accounts}):
        codes = sorted({c for s, c, _ in accounts if s == statement})
        for chunk in _chunks(codes):
            for account_id, *key in conn.execute(select, {"statement": statement, "codes": chunk}):
                ids[tuple(key)] = account_id
    return ids


def _observation_ids(conn, cd_cvm, observations, file_ids, account_ids, imported_at) -> dict[str, int]:
    """Append-only by content identity: an observation already stored keeps its first row."""
    rows = []
    for obs in observations:
        end = obs.get("DT_FIM_EXERC") or obs.get("DT_REFER")  # the year rule of financial_source_observations
        rows.append({
            "hash": bytes.fromhex(obs["observation_id"]), "cvm": cd_cvm, "file": file_ids[obs["SOURCE_FILE"]],
            "account": account_ids[(obs["STATEMENT_TYPE"], obs["CD_CONTA"], obs["DS_CONTA"])],
            "basis": obs["REPORT_TYPE"], "version": int(obs["VERSAO"]), "reference": obs["DT_REFER"],
            "start": obs.get("DT_INI_EXERC"), "end": obs["DT_FIM_EXERC"], "year": int(str(end)[:4]),
            "raw": obs["RAW_VL_CONTA"], "value": obs.get("VL_CONTA"), "currency": obs.get("MOEDA"),
            "scale": obs.get("ESCALA_MOEDA"), "group": obs.get("GRUPO_DFP"), "fixed": _FIXED[obs.get("ST_CONTA_FIXA")],
            "at": imported_at,
        })
    if not rows:
        return {}
    conn.execute(text(
        "INSERT INTO source_observations (content_hash, cd_cvm, source_file_id, account_id, basis, filing_version, "
        "reference_date, period_start, period_end, fiscal_year, raw_value, value, currency, scale, group_label, "
        "is_fixed, first_imported_at) VALUES (:hash, :cvm, :file, :account, :basis, :version, :reference, :start, "
        ":end, :year, :raw, :value, :currency, :scale, :group, :fixed, :at) ON CONFLICT (content_hash) DO NOTHING"
    ), rows)
    years = [row["year"] for row in rows]
    stored = conn.execute(text("SELECT id, content_hash FROM source_observations WHERE cd_cvm = :cvm "
                               "AND fiscal_year BETWEEN :low AND :high"),
                          {"cvm": cd_cvm, "low": min(years), "high": max(years)})
    return {content_hash.hex(): observation_id for observation_id, content_hash in stored}


def _frame_columns(frame) -> dict[str, list]:
    attrs = dict(frame.attrs)
    frame.attrs.clear()  # pandas deep-copies attrs into every column it hands out
    try:
        return {str(column): frame[column].tolist() for column in frame.columns}
    finally:
        frame.attrs.update(attrs)


def _clean(value):
    return None if value is None or (isinstance(value, float) and math.isnan(value)) else value


def _write_values(conn, cd_cvm, frames, basis, account_ids, observation_ids, run_id) -> None:
    """One row per cell the current writer puts in financial_reports, lineage as typed columns."""
    next_id = conn.execute(text("SELECT COALESCE(MAX(id), 0) + 1 FROM financial_values")).scalar()
    values, inputs = [], []
    for statement, frame in frames.items():
        cells = {(cell["line_id_base"], cell["period"]): cell for cell in frame.attrs["value_lineage"]}
        columns = _frame_columns(frame)
        labels = [c for c in columns if re.fullmatch(r"\d{4}|\dQ\d{2}", c)]  # the period columns the melt keeps
        names = columns.get("STANDARD_NAME", [None] * len(columns["LINE_ID_BASE"]))
        for i, line in enumerate(columns["LINE_ID_BASE"]):
            for label in labels:
                # A line with no observation in a year still gets that year's cells in
                # financial_reports (null, QA_CONFLICT) but no lineage: stored with no unit.
                cell = cells.get((line, label), {})
                status = cell.get("status", "unavailable")
                source_ids = [observation_ids[source_id] for source_id in cell.get("source_ids", [])]
                reported = source_ids[0] if status == "reported" else None
                values.append({
                    "id": next_id, "cvm": cd_cvm, "basis": basis[statement], "statement": statement,
                    "year": label_year(label), "period": period_code(label), "line": line,
                    "account": account_ids[(statement, columns["CD_CONTA"][i],
                                            cell.get("description", columns["DS_CONTA"][i]))],
                    "name": _clean(names[i]), "value": _clean(columns[label][i]), "unit": cell.get("unit"),
                    "status": status, "formula": cell.get("formula"), "source": reported, "run": run_id,
                })
                # A reported cell keeps its single source on the row; any other list goes to inputs.
                if source_ids != ([reported] if reported else []):
                    inputs += [{"value": next_id, "position": p, "observation": o} for p, o in enumerate(source_ids)]
                next_id += 1
    if values:
        conn.execute(text(
            "INSERT INTO financial_values (id, cd_cvm, basis, statement, fiscal_year, period, line_id, account_id, "
            "standard_name, value, unit, status, formula, source_observation_id, import_run_id) VALUES (:id, :cvm, "
            ":basis, :statement, :year, :period, :line, :account, :name, :value, :unit, :status, :formula, :source, "
            ":run)"), values)
    if inputs:
        conn.execute(text("INSERT INTO financial_value_inputs (value_id, position, observation_id) "
                          "VALUES (:value, :position, :observation)"), inputs)


def _write_qa_events(conn, cd_cvm, qa_events, basis, account_ids, observation_ids, run_id) -> None:
    """One event per problem; the periods it applies to and its source inputs are child rows."""
    groups: dict[tuple, list[tuple]] = {}
    for event in qa_events:
        unknown = set(event) - _QA_FIELDS
        if unknown or event.get("action") != QA_ACTION:
            raise ValueError(f"QA event fields {sorted(unknown)} or action {event.get('action')!r} have no column")
        missing = event.get("missing_inputs")
        if missing is not None and len(missing) != 1:
            raise ValueError(f"QA event lists {len(missing)} missing inputs; one per period is stored")
        key = (event["statement"], event["type"], event.get("line_id_base"), event.get("cd_conta"),
               event.get("description"), event.get("unit"), tuple(event.get("source_ids", ())),
               event.get("expected"), event.get("actual"), event.get("diff"))
        year = event.get("year") or label_year(event["period"])
        groups.setdefault(key, []).append((year, period_code(event["period"]), missing[0] if missing else None))
    next_id = conn.execute(text("SELECT COALESCE(MAX(id), 0) + 1 FROM qa_events")).scalar()
    events, periods, inputs = [], [], []
    for (statement, kind, line, code, description, unit, source_ids, expected, actual, diff), event_periods in groups.items():
        events.append({
            "id": next_id, "cvm": cd_cvm, "basis": basis[statement], "statement": statement, "type": kind,
            "line": line, "account": account_ids[(statement, code, description)] if code is not None else None,
            "unit": unit, "expected": expected, "actual": actual, "difference": diff, "run": run_id,
        })
        periods += [{"event": next_id, "year": y, "period": p, "missing": m} for y, p, m in event_periods]
        inputs += [{"event": next_id, "position": p, "observation": observation_ids[source_id]}
                   for p, source_id in enumerate(source_ids)]
        next_id += 1
    if events:
        conn.execute(text(
            "INSERT INTO qa_events (id, cd_cvm, basis, statement, type, line_id, account_id, unit, expected, actual, "
            "difference, import_run_id) VALUES (:id, :cvm, :basis, :statement, :type, :line, :account, :unit, "
            ":expected, :actual, :difference, :run)"), events)
        conn.execute(text("INSERT INTO qa_event_periods (event_id, fiscal_year, period, missing_input) "
                          "VALUES (:event, :year, :period, :missing)"), periods)
    if inputs:
        conn.execute(text("INSERT INTO qa_event_inputs (event_id, position, observation_id) "
                          "VALUES (:event, :position, :observation)"), inputs)
