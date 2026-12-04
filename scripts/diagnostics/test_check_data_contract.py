from __future__ import annotations

import importlib.util
import sqlite3
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]


def _load_check():
    spec = importlib.util.spec_from_file_location("check_data_contract", ROOT / "scripts/diagnostics/check_data_contract.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


check = _load_check()

GOOD = "CREATE TABLE companies (cd_cvm INTEGER PRIMARY KEY, name TEXT NOT NULL) STRICT"


def _violations(*ddl: str, json_columns: dict[str, list[str]] | None = None) -> set[tuple[str, str | None, str]]:
    conn = sqlite3.connect(":memory:")
    for statement in (GOOD, *ddl):
        conn.execute(statement)
    registry = {name: {"json_columns": cols} for name, cols in (json_columns or {}).items()}
    return check.violations(conn, registry)


def test_contract_shaped_tables_pass() -> None:
    assert _violations(
        "CREATE TABLE source_files (id INTEGER PRIMARY KEY, sha256 BLOB, size REAL) STRICT",
        "CREATE TABLE company_views (cd_cvm INTEGER PRIMARY KEY REFERENCES companies (cd_cvm),"
        " source_file_id INTEGER REFERENCES source_files (id)) STRICT",
    ) == set()


def test_name_not_lowercase_snake_case_fails() -> None:
    assert _violations("CREATE TABLE notes (id INTEGER PRIMARY KEY, \"CompanyName\" TEXT) STRICT") == {
        ("notes", "CompanyName", "naming")}
    assert ("Notes_", None, "naming") in _violations("CREATE TABLE \"Notes_\" (id INTEGER PRIMARY KEY) STRICT")


def test_singular_table_name_fails() -> None:
    assert _violations("CREATE TABLE company (id INTEGER PRIMARY KEY) STRICT") == {("company", None, "plural")}
    assert _violations("CREATE TABLE run_status (id INTEGER PRIMARY KEY) STRICT") == {("run_status", None, "plural")}


def test_table_without_strict_fails() -> None:
    assert _violations("CREATE TABLE notes (id INTEGER PRIMARY KEY)") == {("notes", None, "strict")}


def test_column_type_outside_mapping_fails() -> None:
    assert _violations("CREATE TABLE notes (id INTEGER PRIMARY KEY, body ANY) STRICT") == {("notes", "body", "type")}
    assert ("notes", "price", "type") in _violations("CREATE TABLE notes (id INTEGER PRIMARY KEY, price NUMERIC)")


def test_reference_without_foreign_key_fails() -> None:
    assert _violations(
        "CREATE TABLE notes (id INTEGER PRIMARY KEY, cd_cvm INTEGER, author_id INTEGER) STRICT"
    ) == {("notes", "cd_cvm", "foreign_key"), ("notes", "author_id", "foreign_key")}


def test_json_column_fails_unless_registry_allows_it() -> None:
    ddl = "CREATE TABLE notes (id INTEGER PRIMARY KEY, meta_json TEXT, tags TEXT NOT NULL DEFAULT '[]') STRICT"
    assert _violations(ddl) == {("notes", "meta_json", "json"), ("notes", "tags", "json")}
    assert _violations(ddl, json_columns={"notes": ["meta_json", "tags"]}) == set()


def test_registry_must_list_every_table_and_nothing_else() -> None:
    entry = {"class": "Reference", "zone": "published", "owner": "src/companies"}
    assert check.registry_errors({"companies": {"cd_cvm"}}, {"companies": entry}) == []
    assert check.registry_errors({"companies": {"cd_cvm"}, "notes": {"id"}}, {"companies": entry, "gone": entry}) == [
        "notes: table missing from the class registry",
        "gone: registry entry has no table",
    ]
    assert check.registry_errors({"companies": {"cd_cvm"}}, {"companies": {**entry, "zone": "local"}}) == [
        "companies: class Reference belongs in zone published, not local"]
    assert check.registry_errors({"companies": {"cd_cvm"}}, {"companies": {**entry, "json_columns": ["nope"]}}) == [
        "companies: json column nope does not exist"]
    assert check.registry_errors({"companies": {"cd_cvm"}}, {"companies": {**entry, "owner": ""}}) == [
        "companies: registry entry needs an owner"]


def test_listed_items_pass_new_ones_fail_and_fixed_ones_must_leave_the_list() -> None:
    found = {("notes", None, "strict"), ("notes", "cd_cvm", "foreign_key")}
    exceptions = [{"table": "notes", "rule": "strict", "issue": 1}]
    waivers = [{"table": "notes", "column": "cd_cvm", "rule": "foreign_key", "decision": "ADR 0012"},
               {"table": "notes", "column": "x_id", "rule": "foreign_key", "decision": "ADR 0012"}]
    assert check.compare(found, exceptions, waivers) == [
        "notes.x_id foreign_key: waived but no longer violates; remove it from waivers.json"]
    assert check.compare(found, [], waivers[:1]) == ["notes strict: new violation of ADR 0013"]


def test_entries_for_another_database_are_not_compared() -> None:
    other = [{"database": "energy_kpis.db", "table": "*", "rule": "all", "issue": 1}]
    assert check.compare(set(), other, []) == []


def test_list_entries_need_their_reference() -> None:
    with pytest.raises(ValueError, match="issue"):
        check.compare(set(), [{"table": "notes", "rule": "strict"}], [])
    with pytest.raises(ValueError, match="decision"):
        check.compare(set(), [], [{"table": "notes", "rule": "strict"}])
    with pytest.raises(ValueError, match="unknown rule"):
        check.compare(set(), [{"table": "notes", "rule": "foreign-key", "issue": 1}], [])


def test_migrated_cvm_financials_schema_meets_the_contract() -> None:
    assert check.main() == 0
