"""ADR 0012 financial tables, written beside the current ones behind a dev flag (#723).

``CVMDatabase.insert_company_data`` calls ``write_financial_tables`` in its own
transaction when ``new_tables_enabled()``, so the current and the new tables
commit or roll back together. With the flag on, readers use them too (#724):
``financial_reports`` reads go through ``reports_table()``; QA and provenance
reads rebuild the current payloads with the ``read_*`` functions below.
``scripts/diagnostics/compare_financial_tables.py`` checks the tables against
the current ones.
"""
from __future__ import annotations

import math
import os
import re
import sys
from datetime import datetime, timezone

from sqlalchemy import bindparam, text

# periodization imports pandas; the dev flag and reports_table() are read on light paths.

NEW_TABLES_FLAG = "CVMANALYTICS_DEV_NEW_FINANCIAL_TABLES"
_CHUNK = 900  # SQLite bound-parameter budget used elsewhere in this package
_FIXED = {"S": 1, "N": 0, None: None}
_QA_FIELDS = {"type", "statement", "cd_cvm", "line_id_base", "cd_conta", "description", "year", "period", "unit",
              "source_ids", "action", "missing_inputs", "expected", "actual", "diff"}


def new_tables_enabled() -> bool:
    """Dev flag: honored only when run from source, so the packaged (frozen) app never uses the new tables."""
    return os.environ.get(NEW_TABLES_FLAG) == "1" and not getattr(sys, "frozen", False)


def reports_table() -> str:
    """The one switch for ``financial_reports`` reads: with the dev flag on, the migration-3 view
    ``compat_financial_reports`` over ``financial_values`` (#724). Writers keep naming the table."""
    return "compat_financial_reports" if new_tables_enabled() else "financial_reports"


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
    run_id = _insert_import_run(conn, cd_cvm, scopes, imported_at, error=None)
    file_ids = _source_file_ids(conn, observations, source_files, imported_at)
    account_ids = _account_ids(conn, observations)
    observation_ids = _observation_ids(conn, cd_cvm, observations, file_ids, account_ids, imported_at)
    _company_cnpj(conn, cd_cvm, observations)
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


def _insert_import_run(conn, cd_cvm: int, scopes, at: str, *, error: str | None) -> int:
    years = [year for _, year in scopes]
    return conn.execute(text(
        "INSERT INTO data_update_runs (kind, cd_cvm, start_year, end_year, state, requested_at, started_at, "
        "finished_at, updated_at, error_message, companies_total, companies_done) VALUES ('company_import', :cvm, "
        ":start, :end, :state, :at, :at, :at, :at, :error, 1, :done)"
    ), {"cvm": int(cd_cvm), "start": min(years, default=None), "end": max(years, default=None), "at": at,
        "state": "error" if error else "success", "error": error, "done": 0 if error else 1}).lastrowid


def record_failed_import(engine, cd_cvm: int, scopes, error: BaseException) -> None:
    """An import that rolled back leaves one ``error`` run, in its own transaction (#726)."""
    at = datetime.now(timezone.utc).isoformat()
    with engine.begin() as conn:
        _insert_import_run(conn, cd_cvm, scopes, at, error=f"{error.__class__.__name__}: {error}")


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


def _company_cnpj(conn, cd_cvm, observations) -> None:
    """Observations keep no ``CNPJ_CIA`` (#723); reads print it from ``companies.cnpj`` (#724), so it must be there."""
    printed = {obs.get("CNPJ_CIA") for obs in observations} - {None}
    if not printed:
        return
    if len(printed) > 1:
        raise ValueError(f"observations of cd_cvm {cd_cvm} print {len(printed)} CNPJs; companies holds one")
    cnpj = printed.pop()
    digits = re.sub(r"\D", "", cnpj)
    if _cnpj_as_published(digits) != cnpj:
        raise ValueError(f"CNPJ_CIA {cnpj!r} is not printed as 00.000.000/0000-00; it would not read back")
    stored = conn.execute(text("SELECT cnpj FROM companies WHERE cd_cvm = :cvm"), {"cvm": cd_cvm}).scalar()
    if stored is None:
        conn.execute(text("UPDATE companies SET cnpj = :cnpj WHERE cd_cvm = :cvm"), {"cnpj": digits, "cvm": cd_cvm})
    elif re.sub(r"\D", "", stored) != digits:
        raise ValueError(f"CNPJ_CIA {cnpj!r} differs from companies.cnpj {stored!r} for cd_cvm {cd_cvm}")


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
    from src.financials.periodization import QA_ACTION
    groups: dict[tuple, list[tuple]] = {}
    for index, event in enumerate(qa_events):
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
        groups.setdefault(key, []).append((year, period_code(event["period"]), missing[0] if missing else None, index))
    next_id = conn.execute(text("SELECT COALESCE(MAX(id), 0) + 1 FROM qa_events")).scalar()
    events, periods, inputs = [], [], []
    for (statement, kind, line, code, description, unit, source_ids, expected, actual, diff), event_periods in groups.items():
        events.append({
            "id": next_id, "cvm": cd_cvm, "basis": basis[statement], "statement": statement, "type": kind,
            "line": line, "account": account_ids[(statement, code, description)] if code is not None else None,
            "unit": unit, "expected": expected, "actual": actual, "difference": diff, "run": run_id,
        })
        # import_position keeps the order qa_logs rows had (their id), which reads return (#724).
        periods += [{"event": next_id, "year": y, "period": p, "missing": m, "position": i}
                    for y, p, m, i in event_periods]
        inputs += [{"event": next_id, "position": p, "observation": observation_ids[source_id]}
                   for p, source_id in enumerate(source_ids)]
        next_id += 1
    if events:
        conn.execute(text(
            "INSERT INTO qa_events (id, cd_cvm, basis, statement, type, line_id, account_id, unit, expected, actual, "
            "difference, import_run_id) VALUES (:id, :cvm, :basis, :statement, :type, :line, :account, :unit, "
            ":expected, :actual, :difference, :run)"), events)
        conn.execute(text("INSERT INTO qa_event_periods (event_id, fiscal_year, period, missing_input, "
                          "import_position) VALUES (:event, :year, :period, :missing, :position)"), periods)
    if inputs:
        conn.execute(text("INSERT INTO qa_event_inputs (event_id, position, observation_id) "
                          "VALUES (:event, :position, :observation)"), inputs)


# Reads (#724): the same payloads the current tables return, rebuilt from typed columns.

_EVENT_DETAILS = (("expected", "expected"), ("actual", "actual"), ("diff", "difference"))
_OBSERVATION_SQL = (
    "SELECT o.id, lower(hex(o.content_hash)) AS hash, o.cd_cvm, o.basis, o.filing_version, o.reference_date, "
    "o.period_start, o.period_end, o.fiscal_year, o.raw_value, o.value, o.currency, o.scale, o.group_label, "
    "o.is_fixed, o.first_imported_at, a.statement, a.cd_conta, a.description, a.description_norm, f.member_name, "
    "f.filing_kind, c.cnpj, c.company_type FROM source_observations o JOIN accounts a ON a.id = o.account_id "
    "JOIN source_files f ON f.id = o.source_file_id LEFT JOIN companies c ON c.cd_cvm = o.cd_cvm"
)


def _cnpj_as_published(cnpj):
    """``companies.cnpj`` holds digits; the CSV prints ``00.000.000/0000-00``."""
    digits = str(cnpj or "")
    if len(digits) != 14 or not digits.isdigit():
        return cnpj
    return f"{digits[:2]}.{digits[2:5]}.{digits[5:8]}/{digits[8:12]}-{digits[12:]}"


def observation_payload(row) -> dict:
    """A ``financial_source_observations.payload_json`` rebuilt from ``source_observations``, in its key order.

    ``CNPJ_CIA`` and ``COMPANY_TYPE`` are not stored per observation (#723): they come from ``companies``.
    """
    from src.financials.periodization import observation_unit
    from src.financials.utils import generate_line_id_base
    import pandas as pd

    statement = row["statement"]
    code = row["cd_conta"]
    line_id = code.strip() if code and code.strip() else generate_line_id_base(
        pd.Series({"CD_CONTA": code, "DS_CONTA_norm": row["description_norm"]}), statement)
    payload = {
        "CNPJ_CIA": _cnpj_as_published(row["cnpj"]), "DT_REFER": row["reference_date"],
        "VERSAO": str(row["filing_version"]), "CD_CVM": row["cd_cvm"], "GRUPO_DFP": row["group_label"],
        "MOEDA": row["currency"], "ESCALA_MOEDA": row["scale"], "ORDEM_EXERC": "ÚLTIMO",
        "DT_FIM_EXERC": row["period_end"], "CD_CONTA": row["cd_conta"], "DS_CONTA": row["description"],
        "VL_CONTA": row["value"], "ST_CONTA_FIXA": {1: "S", 0: "N"}.get(row["is_fixed"]),
        "DS_CONTA_norm": row["description_norm"],
        "LINE_ID_BASE": line_id,
        "RAW_VL_CONTA": row["raw_value"], "PERIOD_TYPE": row["filing_kind"], "STMT_TYPE_INTERNAL": statement,
        "REPORT_TYPE": row["basis"], "SOURCE_FILE": row["member_name"], "COMPANY_TYPE": row["company_type"],
        "DT_INI_EXERC": row["period_start"], "STATEMENT_TYPE": statement,
    }
    payload["UNIT"] = observation_unit(payload, statement)
    payload["observation_id"] = row["hash"]
    return payload


def read_observation_payloads(conn, hashes) -> dict[str, dict]:
    """Payloads by observation id (hex); an id with no stored observation is left out."""
    found = {}
    keys = sorted(set(hashes))
    for chunk in _chunks(keys):
        rows = conn.execute(text(f"{_OBSERVATION_SQL} WHERE o.content_hash IN :hashes")
                            .bindparams(bindparam("hashes", expanding=True)),
                            {"hashes": [bytes.fromhex(key) for key in chunk]}).mappings()
        found.update((row["hash"], observation_payload(row)) for row in rows)
    return found


def read_qa_events(conn, cd_cvm: int, statement: str, years) -> list[dict]:
    """``qa_logs`` events of one statement and these years, as ``DETAILS_JSON`` held them, in qa_logs order."""
    from src.financials.periodization import QA_ACTION
    rows = conn.execute(text(
        "SELECT e.id, e.cd_cvm, e.statement, e.type, e.line_id, e.unit, e.expected, e.actual, e.difference, "
        "a.cd_conta, a.description, p.fiscal_year, p.period, p.missing_input FROM qa_events e "
        "JOIN qa_event_periods p ON p.event_id = e.id LEFT JOIN accounts a ON a.id = e.account_id "
        "WHERE e.cd_cvm = :cvm AND e.statement = :stmt AND p.fiscal_year IN :years "
        "ORDER BY e.import_run_id, p.import_position IS NULL, p.import_position, e.id, p.fiscal_year, p.period"
    ).bindparams(bindparam("years", expanding=True)),
        {"cvm": int(cd_cvm), "stmt": statement, "years": [int(y) for y in years]}).mappings().all()
    inputs: dict[int, list[str]] = {}
    event_ids = sorted({row["id"] for row in rows})
    for chunk in _chunks(event_ids):
        for event_id, observation in conn.execute(text(
                "SELECT i.event_id, lower(hex(o.content_hash)) FROM qa_event_inputs i JOIN source_observations o "
                "ON o.id = i.observation_id WHERE i.event_id IN :ids ORDER BY i.event_id, i.position"
        ).bindparams(bindparam("ids", expanding=True)), {"ids": chunk}):
            inputs.setdefault(event_id, []).append(observation)
    events = []
    for row in rows:
        # The key order periodization.build_statement gives an event.
        event = {"type": row["type"], "statement": row["statement"], "cd_cvm": row["cd_cvm"],
                 "line_id_base": row["line_id"], "cd_conta": row["cd_conta"], "description": row["description"],
                 "year": row["fiscal_year"], "period": period_label(row["fiscal_year"], row["period"]),
                 "unit": row["unit"], "source_ids": inputs.get(row["id"], []), "action": QA_ACTION}
        if row["missing_input"] is not None:
            event["missing_inputs"] = [row["missing_input"]]
        for key, column in _EVENT_DETAILS:
            if row[column] is not None:
                event[key] = row[column]
        events.append(event)
    return events


def read_statement_provenance(conn, cd_cvm: int, statement: str, years) -> dict:
    """``financial_source_observations`` payloads and ``financial_value_lineage`` records, in the order
    the current tables return them. A cell with no observation in its year has no lineage record (#723)."""
    params = {"cvm": int(cd_cvm), "stmt": statement, "years": [int(y) for y in years]}
    observations = [
        dict(observation_payload(row), imported_at=row["first_imported_at"])
        for row in conn.execute(text(
            f"{_OBSERVATION_SQL} WHERE o.cd_cvm = :cvm AND a.statement = :stmt AND o.fiscal_year IN :years "
            "ORDER BY o.fiscal_year, o.id").bindparams(bindparam("years", expanding=True)), params).mappings()
    ]
    cells = conn.execute(text(
        "SELECT v.id, v.line_id, v.fiscal_year, v.period, v.statement, v.unit, v.status, v.formula, "
        "v.source_observation_id, a.description FROM financial_values v JOIN accounts a ON a.id = v.account_id "
        "WHERE v.cd_cvm = :cvm AND v.statement = :stmt AND v.fiscal_year IN :years AND v.unit IS NOT NULL"
    ).bindparams(bindparam("years", expanding=True)), params).mappings().all()
    hashes = dict(conn.execute(text(
        "SELECT o.id, lower(hex(o.content_hash)) FROM source_observations o WHERE o.cd_cvm = :cvm"), params).all())
    inputs: dict[int, list[str]] = {}
    for chunk in _chunks([cell["id"] for cell in cells]):
        for value_id, observation_id in conn.execute(text(
                "SELECT value_id, observation_id FROM financial_value_inputs WHERE value_id IN :ids "
                "ORDER BY value_id, position").bindparams(bindparam("ids", expanding=True)), {"ids": chunk}):
            inputs.setdefault(value_id, []).append(hashes[observation_id])
    lineage = []
    for cell in cells:
        source = cell["source_observation_id"]
        lineage.append({
            "line_id_base": cell["line_id"], "period": period_label(cell["fiscal_year"], cell["period"]),
            "year": cell["fiscal_year"], "statement": cell["statement"], "unit": cell["unit"],
            "status": cell["status"], "formula": cell["formula"], "description": cell["description"],
            "source_ids": inputs.get(cell["id"]) or ([hashes[source]] if source is not None else []),
        })
    # financial_value_lineage is read through its key (cd_cvm, statement_type, period_label, line_id_base).
    lineage.sort(key=lambda record: (record["period"], record["line_id_base"]))
    return {"source_observations": observations, "value_lineage": lineage}


def read_lineage_years(conn, cd_cvm: int, statement: str, years) -> set[int]:
    """Years of ``read_statement_provenance`` lineage records, without building them."""
    return {int(y) for (y,) in conn.execute(text(
        "SELECT DISTINCT fiscal_year FROM financial_values WHERE cd_cvm = :cvm AND statement = :stmt "
        "AND fiscal_year IN :years AND unit IS NOT NULL").bindparams(bindparam("years", expanding=True)),
        {"cvm": int(cd_cvm), "stmt": statement, "years": [int(y) for y in years]})}


def read_evidence_years(conn, cd_cvm: int, statement: str | None = None) -> list[int]:
    """Years with values, observations or QA of a company (one statement or all)."""
    scope = "AND {} = :stmt" if statement else ""
    rows = conn.execute(text(
        f"SELECT fiscal_year FROM financial_values WHERE cd_cvm = :cvm {scope.format('statement')} "
        f"UNION SELECT o.fiscal_year FROM source_observations o JOIN accounts a ON a.id = o.account_id "
        f"WHERE o.cd_cvm = :cvm {scope.format('a.statement')} "
        f"UNION SELECT p.fiscal_year FROM qa_event_periods p JOIN qa_events e ON e.id = p.event_id "
        f"WHERE e.cd_cvm = :cvm {scope.format('e.statement')} ORDER BY 1"
    ), {"cvm": int(cd_cvm), "stmt": statement})
    return [int(row[0]) for row in rows]
