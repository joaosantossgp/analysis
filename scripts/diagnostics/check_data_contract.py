"""Fail on a new mechanical violation of ADR 0013 (the data contract) in ``cvm_financials.db``.

Builds an empty database in a temp directory by running the migrations (no network, no user
data), inspects it, and compares what it finds with the lists in ``data_contract/``:
``registry.json`` (every table: class, zone, owner, allowed JSON columns), ``exceptions.json``
(known violations, each with the issue that fixes it) and ``waivers.json`` (deliberate
deviations, each with the decision that allows it). A listed item that no longer violates
fails too, so both lists only shrink. Rules a script cannot judge are PR review items.
"""
from __future__ import annotations

import json
import re
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LISTS = Path(__file__).resolve().parent / "data_contract"
DATABASE = "cvm_financials.db"

RULES = ("naming", "plural", "strict", "type", "foreign_key", "json")
_NAME = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*")
# Singular words that end in "s"; the plural test is otherwise "the last word ends in s".
_SINGULAR_ENDING_S = {"status", "basis", "analysis"}
_TYPES = {"INTEGER", "TEXT", "REAL", "BLOB"}  # ADR 0013 logical types, SQLite column
_KEY_OWNERS = {"cd_cvm": "companies"}
_ZONE_BY_CLASS = {"Analyst work": "local", "Operations": "local", "Reference": "published",
                  "Evidence": "published", "Analytical": "published", "Market": "published", "Mart": "published"}


def _tables(conn: sqlite3.Connection) -> dict[str, bool]:
    """Table name -> is STRICT, for the main schema without SQLite's own tables."""
    return {name: bool(strict) for schema, name, kind, _n, _wr, strict in conn.execute("PRAGMA table_list")
            if schema == "main" and kind == "table" and not name.startswith("sqlite_")}


def _is_own_key(table: str, column: str, primary_key: set[str]) -> bool:
    if column in _KEY_OWNERS:
        return _KEY_OWNERS[column] == table
    return column in primary_key and table.rsplit("_", 1)[-1].rstrip("s") == column.removesuffix("_id")


def violations(conn: sqlite3.Connection, registry: dict[str, dict]) -> set[tuple[str, str | None, str]]:
    """Every (table, column or None, rule) the schema breaks."""
    found: set[tuple[str, str | None, str]] = set()
    for table, strict in _tables(conn).items():
        if not _NAME.fullmatch(table):
            found.add((table, None, "naming"))
        last = table.rsplit("_", 1)[-1]
        if not last.endswith("s") or last in _SINGULAR_ENDING_S:
            found.add((table, None, "plural"))
        if not strict:
            found.add((table, None, "strict"))
        quoted = table.replace('"', '""')
        columns = conn.execute(f'PRAGMA table_xinfo("{quoted}")').fetchall()
        references = {row[3] for row in conn.execute(f'PRAGMA foreign_key_list("{quoted}")')}
        primary_key = {name for _cid, name, _t, _nn, _d, pk, _h in columns if pk}
        allowed_json = set(registry.get(table, {}).get("json_columns", []))
        for _cid, column, declared, _notnull, default, _pk, _hidden in columns:
            if not _NAME.fullmatch(column):
                found.add((table, column, "naming"))
            if declared.upper() not in _TYPES:
                found.add((table, column, "type"))
            is_reference = column == "cd_cvm" or column.endswith("_id")
            if is_reference and column not in references and not _is_own_key(table, column, primary_key):
                found.add((table, column, "foreign_key"))
            is_json = column.endswith("_json") or default in ("'[]'", "'{}'")
            if is_json and column not in allowed_json:
                found.add((table, column, "json"))
    return found


def registry_errors(columns: dict[str, set[str]], registry: dict[str, dict]) -> list[str]:
    """``columns`` is table -> its column names."""
    errors = [f"{table}: table missing from the class registry" for table in sorted(columns.keys() - registry.keys())]
    errors += [f"{table}: registry entry has no table" for table in registry if table not in columns]
    for table, entry in registry.items():
        zone = _ZONE_BY_CLASS.get(entry.get("class"))
        if zone is None:
            errors.append(f"{table}: unknown class {entry.get('class')!r}")
        elif entry.get("zone") != zone:
            errors.append(f"{table}: class {entry['class']} belongs in zone {zone}, not {entry.get('zone')}")
        if not entry.get("owner"):
            errors.append(f"{table}: registry entry needs an owner")
        errors += [f"{table}: json column {column} does not exist"
                   for column in entry.get("json_columns", []) if table in columns and column not in columns[table]]
    return errors


def compare(found: set, exceptions: list[dict], waivers: list[dict]) -> list[str]:
    """Errors for new violations and for listed items that no longer violate."""
    listed: dict[tuple, str] = {}
    for name, entries, reference in (("exceptions.json", exceptions, "issue"), ("waivers.json", waivers, "decision")):
        for entry in entries:
            if not entry.get(reference):
                raise ValueError(f"{name}: {entry} needs its {reference}")
            if entry.get("database", DATABASE) != DATABASE:
                continue  # shortcut: other databases are not inspected yet, revisit when energy_kpis.db has migrations
            if entry.get("rule") not in RULES:
                raise ValueError(f"{name}: {entry} has unknown rule; use one of {RULES}")
            listed[(entry["table"], entry.get("column"), entry["rule"])] = name
    errors = [f"{_label(item)}: new violation of ADR 0013" for item in sorted(found - listed.keys(), key=str)]
    errors += [f"{_label(item)}: {'waived' if name == 'waivers.json' else 'listed'} but no longer violates; "
               f"remove it from {name}" for item, name in listed.items() if item not in found]
    return errors


def _label(item: tuple) -> str:
    table, column, rule = item
    return f"{table}.{column} {rule}" if column else f"{table} {rule}"


def _load(name: str):
    return json.loads((LISTS / name).read_text(encoding="utf-8"))


def _build_schema(path: Path) -> None:
    sys.path.insert(0, str(ROOT))
    from sqlalchemy import create_engine
    from src.financials.migrations import migrate_schema

    engine = create_engine(f"sqlite:///{path.as_posix()}")
    try:
        migrate_schema(engine)
    finally:
        engine.dispose()


def main() -> int:
    registry = {entry.pop("table"): entry for entry in _load("registry.json")}
    exceptions, waivers = _load("exceptions.json"), _load("waivers.json")
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / DATABASE
        _build_schema(path)
        conn = sqlite3.connect(path)
        try:
            columns = {table: {row[1] for row in conn.execute(f'PRAGMA table_xinfo("{table}")')} for table in _tables(conn)}
            errors = registry_errors(columns, registry)
            errors += compare(violations(conn, registry), exceptions, waivers)
        finally:
            conn.close()
    for error in errors:
        print(f"FAIL {error}")
    print(f"{DATABASE}: {len(columns)} tables, {len(exceptions)} exceptions, {len(waivers)} waivers, "
          f"{len(errors)} errors (ADR 0013, docs/decisions/0013-data-contract.md)")
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
