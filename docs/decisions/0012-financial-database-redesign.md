# 0012: Financial database redesign

Status: Accepted (2026-12-02). The owner approved the direction and told the
agent to proceed to implementation in chat on 2026-12-02 (goal #717).
Implemented in code by #720-#728 (2026-12-03; the cutover is #728, see
[Implementation notes](#implementation-notes)). Validated in a packaged build
on 2026-12-03 (see the #728 note): the upgrade of a copy of the owner's database
and a full first data update. Still open, owned by the owner: an installed
v0.31.x updated in place by the in-app updater. Not done by these slices: the `companies` reshape and the
market table renames of the target schema, dropping `companies.coverage_rank`,
and the removal of the withdrawn entity-registry code (see "Removed"). It complements
[ADR 0007](0007-local-analytical-storage.md) and
[ADR 0008](0008-database-alignment-before-app-development.md); it does not
replace them.

## Context

`cvm_financials.db` grew table by table. Measured on 2026-12-02 (`main` at
`4a14a5d`, packaged data root, 436 companies with statements, 2022-2026):

| Fact | Evidence |
|---|---|
| The database is 5.4 GB for 2.37M financial rows | `db/cvm_financials.db`; source ZIPs are 203 MB, extracted CSVs 981 MB |
| About 75% of it is JSON text | Average payload per row: `financial_source_observations.payload_json` 803 bytes, `financial_value_lineage.payload_json` 473 bytes, `qa_logs.DETAILS_JSON` 1,364 bytes (dev database, 50,000-row samples) |
| Typed columns store the same source observations in about a fifth of the space | 200,000-row sample: 224 MB as stored today, 47 MB with typed columns, integer keys and two small dictionaries |
| Unit, filing version and consolidated/individual basis are not columns | `financial_reports` has 13 columns; these three exist only inside JSON |
| The key cannot hold consolidated and individual together | `UNIQUE(CD_CVM, STATEMENT_TYPE, PERIOD_LABEL, LINE_ID_BASE)` |
| Relationships are not declared | 5 of 29 tables declare a foreign key; none of the four financial tables does |
| The same fact is stored many times | Company name on every `financial_reports`, `qa_logs`, `refresh_jobs` and `company_refresh_status` row; GICS names on every `companies` row and again via `company_classification_curated` |
| QA is multiplied by period | 84% of QA events are `ACCOUNT_IDENTITY_AMBIGUOUS`, about 20 per account (one per period), each repeating the same source id list |
| 72% of lineage rows say only "reported" | They point one-to-one at a source observation |
| Marts are never built by the app | `financial_mart_builds` has 0 rows in the dev and packaged databases; only `scripts/data/rebuild_cvm_financial_marts.py` builds them, so every read uses the raw-table fallback in `query_layer.py` |
| There is no schema version | `CREATE TABLE IF NOT EXISTS` plus 9 ad hoc `ALTER TABLE`; `PRAGMA user_version` is never written |
| Two engine factories set different pragmas | `src/platform/db.py` and `CVMDatabase._build_engine`; writes end up with `synchronous = OFF` (#716) |
| Data update jobs live in two stores | `refresh_jobs` table and `refresh_jobs.json`; live progress is also copied into `company_refresh_status` |
| Naming is mixed | Uppercase CVM-style columns in two tables, lowercase elsewhere; `company_id` and `cd_cvm` for the same key; Portuguese and English column names |

Not measured: read latency, and per-table size from SQLite itself (`dbstat` is
not available in the bundled SQLite; sizes above come from average row payload).

## Decision

Rebuild `cvm_financials.db` on one standard. SQLite stays. Owner decisions of
2026-12-02:

- **Scope:** the financial database first. `energy_kpis.db` is aligned to the
  same rules in a later goal.
- **Raw files:** keep the source ZIPs in `input/raw`; delete extracted CSVs
  after a successful import.
- **News:** remove `news.db` and the retained News backend.
- **Upgrade:** CVM data is downloaded again into the new format. Analyst work is
  converted and preserved.
- **Size:** no storage budget is an acceptance criterion of this work. The
  owner evaluates size as data is added. The ADR 0007 guardrail script stays as
  it is.

### Rules

1. **One owner per fact.** A value is stored in exactly one table. Other tables
   reference it by key. Anything derived is either a view or a rebuildable mart.
2. **Declared relationships.** Every reference is a foreign key, enforced
   (`PRAGMA foreign_keys = ON` on every connection).
3. **Typed columns for anything a query filters, joins, labels or audits.** JSON
   is allowed only for free-form settings (`app_settings.value`,
   `coverage_universes.assumptions_json`, mart build metadata).
4. **One naming standard.** Lowercase `snake_case`, English, plural table
   names (the current majority). The company key is always `cd_cvm`. CVM terms
   stay only where they are the published identifier (`cd_cvm`, `cd_conta`).
5. **One type standard.** `STRICT` tables. Dates are ISO `YYYY-MM-DD` text;
   timestamps are UTC ISO-8601 text; booleans are `INTEGER` 0/1 with a `CHECK`;
   enumerations are text with a `CHECK`; surrogate keys are `INTEGER PRIMARY KEY`.
6. **Every table belongs to one class** (below), which fixes who may write it
   and whether a data update may delete it.
7. **One engine factory** sets the pragmas: `journal_mode = WAL`,
   `synchronous = NORMAL`, `foreign_keys = ON`, `busy_timeout = 30000`
   (raised from 5000 by #761 so writers outlast the mart rebuild).
8. **Versioned schema.** `PRAGMA user_version` plus ordered, forward-only
   migrations recorded in `schema_migrations`. No `CREATE TABLE IF NOT EXISTS`
   or `ALTER TABLE` outside a migration.

### Table classes

| Class | Written by | A data update may replace it | Source class (`data-sources.md`) |
|---|---|---|---|
| Reference | Catalog refresh, bundled datasets | Yes, by key | Official reported, curated |
| Evidence | CVM import | Append only; never rewritten | Official reported |
| Analytical | CVM import | Yes, per company and statement-year, in one transaction | Calculated |
| Market | Explicit market refresh | Yes, by key | External/unofficial |
| Analyst work | The analyst, through the app | Never | User |
| Operations | The app | Yes | App state |
| Mart | Rebuild at the end of a data update | Always rebuildable | Calculated |

### Target schema

`PK` primary key, `FK` foreign key, `UQ` unique. Columns not listed keep their
current name and meaning.

#### Reference

**`companies`**: official CVM registry only.

| Column | Type | Notes |
|---|---|---|
| `cd_cvm` | INTEGER PK | |
| `legal_name` | TEXT NOT NULL | was `company_name` |
| `trade_name` | TEXT | was `nome_comercial` |
| `cnpj` | TEXT | |
| `cvm_sector` | TEXT | was `setor_cvm`; published label |
| `company_type` | TEXT NOT NULL | `CHECK` on the known types |
| `ticker_b3` | TEXT | |
| `is_active` | INTEGER NOT NULL | 0/1 |
| `registry_updated_at` | TEXT NOT NULL | was `updated_at` |

Removed from `companies`: the six `gics_*` columns and
`classification_origin` (owned by the classification tables, read through the
`company_classification` view), and `coverage_rank` (derived; moves to
`company_directory_mart`).

**`gics_sub_industries`**: loaded from `data/reference/gics_structure.csv`.
`code` TEXT PK, `name`, `industry_code`, `industry_name`,
`industry_group_code`, `industry_group_name`, `sector_code`, `sector_name`,
`sector_slug`, `gics_version`, all NOT NULL. Created empty by migration 2;
loaded with the `company_classification` view.

**`company_classification_curated`** and **`company_classification_user`**:
unchanged columns; add FK `cd_cvm -> companies`, FK `sub_industry_code ->
gics_sub_industries`. The user table is analyst work.

**`company_classification`** (view): one row per company with the effective
sub-industry (`user` over `curated`), its origin, and the GICS names joined
from `gics_sub_industries`. Replaces the copies on `companies`.

**`company_b3_classification`**: unchanged columns; add FK `cd_cvm`.

**`source_files`**: one row per CVM CSV member imported.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | |
| `filing_kind` | TEXT NOT NULL | `DFP` or `ITR` |
| `fiscal_year` | INTEGER NOT NULL | |
| `member_name` | TEXT NOT NULL | e.g. `dfp_cia_aberta_BPA_con_2024.csv` |
| `zip_name` | TEXT NOT NULL | file kept in `input/raw` |
| `source_url` | TEXT NOT NULL | |
| `zip_sha256` | TEXT NOT NULL | |
| `zip_size_bytes` | INTEGER NOT NULL | |
| `downloaded_at` | TEXT NOT NULL | known only when this process downloaded the ZIP; otherwise the import time, flagged by `downloaded_at_is_import_time` |
| `downloaded_at_is_import_time` | INTEGER NOT NULL | 0/1 |

`UQ(member_name, zip_sha256)`: a re-published file is a new row.

**`accounts`**: published account identities, shared by all companies.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | |
| `statement` | TEXT NOT NULL | `BPA`, `BPP`, `DRE`, `DFC` |
| `cd_conta` | TEXT NOT NULL | as published |
| `description` | TEXT NOT NULL | `DS_CONTA` as published |
| `description_norm` | TEXT NOT NULL | `DS_CONTA_norm` rule from `CONTEXT.md` |

`UQ(statement, cd_conta, description)`. Different descriptions for one code are
different rows, which is what the ambiguity rule needs. `is_fixed` moved to
`source_observations` and `standard_name` to `financial_values` (notes below).

#### Evidence

**`source_observations`**: one published CSV row for one company. Append only.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | |
| `content_hash` | BLOB NOT NULL UQ | today's `observation_id` (SHA-256) as 32 bytes |
| `cd_cvm` | INTEGER NOT NULL FK | |
| `source_file_id` | INTEGER NOT NULL FK | |
| `account_id` | INTEGER NOT NULL FK | |
| `basis` | TEXT NOT NULL | `consolidated` or `individual` |
| `filing_version` | INTEGER NOT NULL | `VERSAO` |
| `reference_date` | TEXT NOT NULL | `DT_REFER` |
| `period_start` | TEXT | `DT_INI_EXERC`; null for balance-sheet stocks |
| `period_end` | TEXT NOT NULL | `DT_FIM_EXERC` |
| `fiscal_year` | INTEGER NOT NULL | |
| `raw_value` | TEXT NOT NULL | value text exactly as published |
| `value` | REAL | parsed value; null when not parseable |
| `currency` | TEXT | `MOEDA` |
| `scale` | TEXT | `ESCALA_MOEDA` |
| `group_label` | TEXT | `GRUPO_DFP` as published |
| `is_fixed` | INTEGER | `ST_CONTA_FIXA` (`S` 1, `N` 0); null when not published |
| `first_imported_at` | TEXT NOT NULL | local ingestion time, not a download claim |

Index: `(cd_cvm, fiscal_year, account_id)`. Fields dropped because another
table owns them or they are derivable: `CNPJ_CIA`, `COMPANY_TYPE`,
`STATEMENT_TYPE`/`STMT_TYPE_INTERNAL`, `SOURCE_FILE`, `PERIOD_TYPE`,
`REPORT_TYPE`, `LINE_ID_BASE`, `DS_CONTA_norm`, `UNIT`, `ORDEM_EXERC` (always
`ULTIMO` after the import filter). `value` is the import's normalized value
(today's `VL_CONTA`: BRL thousands, per-share amounts unscaled).

#### Analytical

**`financial_values`**: one analytical cell. Replaces `financial_reports` and
the `reported` rows of `financial_value_lineage`.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | |
| `cd_cvm` | INTEGER NOT NULL FK | |
| `basis` | TEXT NOT NULL | `consolidated` or `individual` |
| `statement` | TEXT NOT NULL | |
| `fiscal_year` | INTEGER NOT NULL | |
| `period` | TEXT NOT NULL | `Q1`, `Q2`, `Q3`, `Q4`, `FY`; the label `1Q25` is formatted on read |
| `line_id` | TEXT NOT NULL | `LINE_ID_BASE` |
| `account_id` | INTEGER NOT NULL FK | label shown for the line |
| `standard_name` | TEXT | canonical dictionary name the import gave the line |
| `value` | REAL | null when unavailable; never zero-filled |
| `unit` | TEXT | e.g. `BRL thousands`, `BRL/share`; null only for a cell with no observation (notes) |
| `status` | TEXT NOT NULL | `reported`, `calculated`, `unavailable` |
| `formula` | TEXT | set when `calculated` |
| `source_observation_id` | INTEGER FK | set when `reported` |
| `import_run_id` | INTEGER NOT NULL FK | `data_update_runs` |

`UQ(cd_cvm, basis, statement, fiscal_year, period, line_id)`. Today's
`QA_CONFLICT` flag is `status = 'unavailable'` (validated, notes below).
`CHECK`s: a null `value` exactly when `unavailable`, `source_observation_id`
exactly when `reported`, `formula` exactly when `calculated`, a `unit` unless
`unavailable`. Index: `(cd_cvm, basis, fiscal_year, period)`; further indexes
only with a query plan that needs them.

**`financial_value_inputs`**: inputs of `calculated` and `unavailable` cells,
and the full list of a `reported` cell whose source list is not exactly its
`source_observation_id`. `value_id` FK (cascade), `observation_id` FK,
`position` INTEGER; PK `(value_id, position)`.

**`qa_events`**: one event per problem, not per period.

| Column | Type | Notes |
|---|---|---|
| `id` | INTEGER PK | |
| `cd_cvm` | INTEGER NOT NULL FK | |
| `basis` | TEXT NOT NULL | |
| `statement` | TEXT NOT NULL | |
| `type` | TEXT NOT NULL | `CHECK` on the known types |
| `line_id` | TEXT | |
| `account_id` | INTEGER FK | |
| `unit` | TEXT | |
| `expected` | REAL | reconciliation events |
| `actual` | REAL | |
| `difference` | REAL | |
| `import_run_id` | INTEGER NOT NULL FK | |

Index `(cd_cvm, basis, statement)` for the replacement by statement-year.
**`qa_event_periods`**: `event_id` FK (cascade), `fiscal_year`, `period`,
`missing_input` TEXT (the period input that was missing, e.g. `2Q24`); PK
`(event_id, fiscal_year, period)`. **`qa_event_inputs`**: `event_id` FK
(cascade), `position` INTEGER, `observation_id` FK; PK `(event_id, position)`.
The action text is derived from `type` in code. The read contract
(`qa_events`, `quality_evidence`, `source_inputs`, `evidence_status: missing`)
is unchanged.

#### Market

**`market_prices`** (was `market_history`): same columns; FK `cd_cvm`; `date`
renamed `trade_date`. **`market_cap_rankings`** (was `company_universe`): same
columns; FK `cd_cvm`; `company_name` removed.

#### Analyst work

Never deleted or rewritten by a data update. Converted on upgrade.

| Target | From | Change |
|---|---|---|
| `coverage_universes` | same | none |
| `coverage_universe_companies` | `universe_companies` | rename; FK `cd_cvm` |
| `coverage_checklists` | same | FK to the renamed table |
| `coverage_decision_history` | same | `timestamp` renamed `decided_at`; FK `cd_cvm` |
| `coverage_capacity_scenarios` | same | none |
| `excel_mapping_presets`, `_entries`, `_sources`, `_aliases` | same | FKs between them declared |
| `excel_mapping_company_defaults` | same | FK `cd_cvm`, FK `preset_id` |
| `excel_mapping_overrides` | same | `company_id` renamed `cd_cvm`; FK; `period_label` split into `fiscal_year` and `period` |
| `company_classification_user` | same | FKs (above) |
| `company_views` | same | none |
| `app_settings` | same | worker runtime keys (`refresh_worker_*`) move to Operations |

#### Operations

**`schema_migrations`**: `version` INTEGER PK, `name`, `applied_at`.

**`data_update_runs`**: one row per data update (a batch run or one
single-company request) and per company import. `id` PK, `kind`
(`data_update`, `retry`, `batch`, `company`, `company_import`), `cd_cvm` (of a
`company_import`), `mode`, `source_scope`, `start_year`, `end_year`, `state`,
`requested_at`, `started_at`, `finished_at`, `updated_at`, `error_message`,
`companies_total`, `companies_done`, `companies_failed`, and the live progress
of a batch run (`current_cd_cvm`, `stage`, `progress_current`,
`progress_total`, `companies_started_at`). **`data_update_run_log`**: a batch
run's log lines (`run_id` FK, `position`, `message`). A failed company import is
recorded as an `error` run after its rollback (#726).

**`data_update_jobs`**: one company inside a run; the persistent worker queue.
Replaces `refresh_jobs`, `refresh_job_enqueue_counter` and the progress
columns of `company_refresh_status`; batch runs replace `refresh_jobs.json`.
`id` PK (FIFO order), `run_id` FK, `cd_cvm`, `state`, `stage`,
`attempt_count`, `worker_id`, `started_at`, `heartbeat_at`, `finished_at`,
`error_message`, `progress_current`, `progress_total`, `progress_message`, and
the read-model baseline the worker compares at the end. Traced in the #726 note
below.

**`company_data_status`** (was `company_refresh_status`): durable result only.
`cd_cvm` PK, `last_attempt_at`, `last_success_at`, `last_status`,
`last_error`, `last_start_year`, `last_end_year`, `last_rows_inserted`,
`read_model_updated_at`, `last_run_id` FK, `ignored`, `ignored_at`,
`ignored_reason`, `updated_at`.

**`b3_classification_refresh_log`**: unchanged, plus an `id` PK.

#### Marts

`company_directory_mart`, `company_period_mart`, `company_kpi_account_mart`
and `mart_builds`, rebuilt from `financial_values` as the last step of every
data update, inside the run. The raw-table fallback in the read layer stays for
a failed or missing build and reports that state.

#### Removed

| Removed | Reason |
|---|---|
| `financial_reports`, `financial_source_observations`, `financial_value_lineage`, `qa_logs` | Replaced above |
| `refresh_jobs`, `refresh_job_enqueue_counter`, `refresh_jobs.json` | Replaced by `data_update_*` |
| `news.db`, `src/news/`, the News bridge, News dev server and News mocks | Owner decision |
| `input/processed/*.csv` after import | Owner decision; rebuilt from the ZIP when an import needs it |
| `entity_registry_*` tables and `src/companies/entity_*.py` | **Needs owner confirmation.** The plan was withdrawn on 2026-10-29 and the tables are never created at startup, but the code is still in the tree |

### Lineage after the change

```text
financial_values (number, unit, status, formula, entity, period)
  -> source_observation_id            (reported)
  -> financial_value_inputs           (calculated, unavailable)
     -> source_observations (raw value text, filing version, dates, currency, scale)
        -> source_files (URL, ZIP hash, download time)
           -> input/raw/<zip>
```

This keeps `number -> formula -> source -> entity -> period -> unit ->
timestamp` (`AGENTS.md` section 4). Excel audit sheets (`financial_qa`,
`source_observations`, `value_lineage`) are produced from these tables with the
same columns as today.

### Upgrade path

- A database whose financial data is only in the old tables is a legacy database
  (as implemented by #727; first written as `user_version = 0`, see the note).
- The app does not convert silently. On first launch after the update it states
  that the financial data must be downloaded again (network, about 17 minutes
  measured in dev for the default scope) and waits for the analyst to start it.
  Until then the financial views show the empty-database state, not stale data.
- Conversion creates the new database beside the old one, copies analyst work,
  verifies row counts per table, then swaps. A failed conversion leaves the old
  file in place and reports the error.
- The old database is kept as a rollback backup until the first full data update
  succeeds, then offered for deletion in Settings -> Storage. It is never
  deleted without the analyst's action.
- Rollback: restore the backup file and reinstall the previous publication.

### Offline and failure behavior

- Reads stay offline and never trigger a download.
- Removing extracted CSVs means a re-import of an existing year reads the kept
  ZIP; a missing or changed ZIP is an explicit download step, logged in
  `data_update_runs`.
- A failed company import rolls back its statement-years and keeps earlier
  values, observations and QA, as today.

## Implementation notes

**2026-12-02, #723.** Migration 2 creates the reference, evidence, analytical
and run tables above as `STRICT` tables; no existing table changes. With the
dev flag `CVMANALYTICS_DEV_NEW_FINANCIAL_TABLES=1` in a source run, the CVM
import writes them in the transaction that writes the current tables. Nothing
reads them yet. `scripts/diagnostics/compare_financial_tables.py` rebuilds the
current tables from them. Changes against the schema as first accepted, from
the real files (2022-2026 consolidated BPA/BPP/DRE/DFC, 2,489,434 `ULTIMO` rows):

- **`standard_name` is not a property of an account.** The standardizer maps
  `LINE_ID_BASE` through `data/import/canonical_accounts.csv` filtered by
  statement, company type (`comercial`, `financeira`, `seguradora`) and
  consolidated/individual, with fallbacks; the description plays no part. 123
  of 484 statement-code pairs in the dictionary map to different names by
  company type or basis (`BPA 1.01` is "Ativo Circulante", or "Caixa e
  Equivalentes de Caixa" for a consolidated `financeira`). It is stored on
  `financial_values`, as the import computed it.
- **`ST_CONTA_FIXA` varies within one account identity.** 124 of 71,371
  `(statement, cd_conta, description)` identities carry both `S` and `N`, so
  `is_fixed` is on `source_observations`.
- **`QA_CONFLICT` is exactly the `unavailable` status.** In the import path the
  current writer sets it when the lineage status is not `reported` or
  `calculated`, or when a cell has no lineage record. Those cells, and only
  those, have a null value. A cell has no lineage record when its line has no
  observation in one imported year while other lines do: `financial_reports`
  holds it (null, `QA_CONFLICT`) with no lineage or QA. It is stored as
  `unavailable` with no unit and no inputs, which is what the comparison expects.
  The only other writer of the flag, `CVMScraper.coalesce_duplicate_line_ids`,
  is not called; frames without periodization evidence (tests only) are refused
  by the new writer.
- **Basis is known from the scraper's `report_type`.** It selects the `_con_` or
  `_ind_` CSV members and is copied to every observation as `REPORT_TYPE`
  (`GRUPO_DFP` also starts with `DF Consolidado`). The writer takes each
  statement's basis from its observations and refuses a statement that mixes them.
- **Missing QA inputs are period labels, not observations.** They are
  `qa_event_periods.missing_input`; `qa_event_inputs` keeps the source list in
  order (it may repeat an observation), so its key is `(event_id, position)`.
  An event groups the QA rows of one problem that differ only in year and period.
- **A reported cell can have more than one source id**: the same CSV row
  twice. Its full list goes to `financial_value_inputs`.
- **Not stored per observation:** `CNPJ_CIA` as printed in the CSV (the company
  CNPJ belongs to `companies`) and the import's `COMPANY_TYPE` guess (it also
  goes to `companies.company_type`).
- **`STRICT` needs SQLite 3.37.0.** The packaged build uses CPython 3.11.9
  (release build log), and every CPython 3.11 Windows build bundles SQLite
  3.39.4 or newer.
- **Sample, not a budget** (12 companies including 3 banks, 2022-2026, offline
  from kept ZIPs): the comparison found no difference in 68,114 cells, 64,230
  observations and 15,739 QA rows (2,438 events). After `VACUUM` the current
  tables take 163.1 MB and the new ones 33.8 MB. A company write took 0.26-0.53 s
  (median 0.34 s) and 0.41-1.01 s (median 0.58 s) with the dual write. 96% of
  the 250,782 `financial_value_inputs` rows belong to lines with
  `ACCOUNT_IDENTITY_AMBIGUOUS`: each unavailable cell of such a line lists all
  of the line's observations, as its lineage record does today.

**2026-12-02, #724.** Behind the same dev flag every financial read uses the new
tables, with unchanged bridge, API and DTO contracts; marts are rebuilt at the
end of every data update, with or without the flag. Decisions:

- **One switch, compatibility views.** Migration 3 adds the view
  `compat_financial_reports`: `financial_values` in the columns, labels (`1Q25`,
  `2024`) and `QA_CONFLICT` flag of `financial_reports`. `reports_table()` names
  the source of every `financial_reports` read; the readers keep their SQL. Account
  and company columns are scalar subqueries, not joins: SQLite kept both left
  joins even when a query used none of their columns (EXPLAIN QUERY PLAN), while
  an unused subquery costs nothing. A per-connection `TEMP` view shadowing
  `financial_reports` would have needed no reader change, but it hides which
  table a statement reads and makes every writer qualify `main.`; it was not
  used. The cutover can inline the view or keep it.
- **QA, provenance and evidence years are rebuilt in Python, not in views.**
  SQLite's `json_object` drops digits of REAL values (`0.30000000000000004`
  becomes `0.3`), and observation identity needs `generate_line_id_base` and
  `observation_unit`. `financial_tables.read_*` rebuild the same dicts.
- **QA order.** Reads return QA in `qa_logs` id order, which is the order an
  import produced the events. Migration 3 adds `qa_event_periods.import_position`
  (the row's index in its import); reads order by `import_run_id, import_position`.
  Rows written before migration 3 have none and read in event order: re-import
  them.
- **Observation payload key order is not kept.** Today it follows the column
  order of the first CSV member an import read (`DT_INI_EXERC` comes after
  `ORDEM_EXERC` when that was a DRE/DFC file, last otherwise). Reads rebuild the
  BPA-first order; content is equal. The statement screen does not depend on it;
  the hidden `source_observations` export sheet takes its column order from it,
  so #725 should give that sheet an explicit column list.
- **`CNPJ_CIA` comes from `companies.cnpj`.** Observations do not store it
  (#723). With the flag, the import fills `companies.cnpj` from the published
  CNPJ when it is empty, and refuses an import whose CSV prints another CNPJ than
  `companies` holds or one that does not print back as `00.000.000/0000-00`.
- **Cells with no lineage record stay out of lineage outputs** (decided here, as
  #723 asked): a lineage record exists exactly when `financial_values.unit` is
  set. Statement matrices take their `quality_evidence` years from that, without
  building the records (`get_lineage_years`; also faster with the flag off).
- **Ambiguous cells keep their own inputs.** Pointing them at their
  `ACCOUNT_IDENTITY_AMBIGUOUS` event would keep reads equal (both lists are all
  the line's observations) but needs a new column, a writer change and a second
  read path, to save about 3 MB of 34 MB on the 12-company sample. Not done.
- **Classification.** Migration 3 adds the view `company_classification` (user
  edit over curated row, GICS path from `gics_sub_industries`, origin null until
  the curated dataset is loaded, as on `companies` today) and creates the two
  classification tables it reads. The curated sync loads `gics_sub_industries`
  from `data/reference/gics_structure.csv`. Because the tables now exist in every
  database, `has_curated_layer` means "the dataset was loaded or an edit was
  saved", which is what table existence meant before. With the flag, GICS reads
  use the view through `company_classification_sql()`. One difference by design:
  the single-company catalog bootstrap writes manual-mapping GICS labels to
  `companies` without materializing the curated one; the view shows the curated
  one at once, `companies` only after the next start-up sync.
- **`coverage_rank` is not moved to a mart.** No code writes it, and it is null
  in every row of the dev database (287 companies) and of both samples; flag-on
  reads read null, so there is nothing to derive into the directory mart. The
  cutover drops it.
- **Marts at the end of every data update.** Each company import marks the marts
  stale in the transaction that writes its rows, and
  `HeadlessRefreshService.execute` ends with a full rebuild in one transaction
  (`refresh_financial_marts`); every path (data update, retry, single-company
  job, scripts) goes through it. Marking at the write, not at run start, keeps
  two overlapping runs honest: the first one's rebuild cannot hide rows the
  second writes later. Full, not per company: a run that dies after writing
  leaves the marts stale, and the next run's full rebuild repairs them without
  any bookkeeping. `financial_mart_builds.source_table`
  records the source; reads use a mart only after a successful build from the
  source they read. A failed rebuild rolls back, records each mart `failed` with
  its error, logs `refresh-marts` and adds a line to the update log; reads keep
  using the raw tables.
- **Pre-existing mart difference, fixed.** The period mart left out periods whose
  every cell is unavailable, so with marts a year read raw disappeared from
  available years, `get_company_years_map` and `readable_years_count`. Marts were
  never built by the app, so no screen showed it. The period mart now keeps those
  periods (not complete, no statement flags).
- **Cost of the view, measured** (500 companies, 2,626,508 cells, offline from
  kept ZIPs, median of 5 runs). A one-company read takes 0.8-3.4 ms instead of
  0.3-0.9 ms: the index `(cd_cvm, basis, fiscal_year, period)` narrows only by
  company, since reads do not name a basis. Scans of every company that keep
  annual periods compute the `1Q25`/`2024` label on each row: 175 to 716 ms,
  189 to 1,118 ms, 603 to 1,916 ms. With marts built, the directory read is
  1.1 s instead of 0.9 s; without them, 8.1 s instead of 1.0 s. Accepted for a
  dev flag; when the cutover inlines the view, readers should filter
  `period = 'FY'` instead of comparing labels. The one read that joined
  `financial_reports` with `LEFT JOIN` (top-viewed companies) made SQLite
  materialize the whole view (3.1 s); it now counts with a correlated subquery
  (0.02 s; 0.01 s instead of 1.7 s with the flag off).
- **Mart rebuild time.** A full rebuild took 3.3 s from `financial_reports` and
  9.8 s from the view on the 500-company sample, so about 2.9 s and 8.6 s for
  436 companies. It holds the write lock for that long: a concurrent company
  import waits `busy_timeout` (5 s) and then retries through the scraper's
  database-error retry. Measured later at 12.6-14.4 s on the full dev data;
  writers without a retry (worker heartbeat diagnostics, analyst edits) failed
  with `database is locked`, so `busy_timeout` is now 30 s (#761).
- **Sample, not a budget.** `scripts/diagnostics/compare_financial_reads.py`
  reads every public financial output four ways (flag off/on, raw/marts) and
  diffs it against flag off with raw reads: 0 differences on the Vale 2024
  fixture (pytest), on 12 companies including 3 banks (494 reads per mode), and
  on 500 companies (40 companies' per-company reads, every global read; 1,558
  reads per mode). The 12-company database has 17,259 unavailable cells, 1,636
  of them with no lineage record (in all 12 companies), and 1,179
  `ACCOUNT_IDENTITY_AMBIGUOUS` events. One company of 501 (cd_cvm 24228)
  imports nothing with or without the flag ("No supported statements found").

**2026-12-02, #725.** Behind the same dev flag, company workbooks come from the
new tables with the same sheets, columns and values. Decisions:

- **No export reader needed a switch.** `build_company_excel_export` and the
  bridge methods that call it (`download_company_excel`, `save_company_excel`,
  `export_company_excel`) read only through `CVMQueryLayer` and the read
  service, which #724 switched. Model mapping reads analyst work only
  (`excel_mapping_*`), and no other exporter reads the financial tables. Proof:
  flag-on workbooks are unchanged after the four current tables are emptied.
- **`source_observations` has a fixed column list**
  (`SOURCE_OBSERVATION_COLUMNS`, `docs/excel-exports.md`), used with the flag
  off and on: the stored order of a BPA-first import, then any field outside
  it in first-seen order. Before, the columns followed the stored payload order;
  the only difference found between the two paths was the place of
  `DT_INI_EXERC` when an import's first CSV was a DRE or DFC file (the Vale
  fixture). `financial_qa` and `value_lineage` keep record field order, which
  #724 already reproduces.
- **Equality.** `compare_financial_reads.py` also builds each company's
  workbooks (default scope, full history, DFC only, and the default scope with
  a saved mapping override) four ways and compares them cell by cell: sheet
  order and state, panes, filters, merged ranges, values, formulas as text and
  number formats; only the export time is masked. It reports merged cells and
  Excel error values as problems.
- **Sample, not a budget** (31 companies imported offline from kept ZIPs,
  2022-2026; 8 compared): 0 differences in 369 reads per mode and 128
  workbooks, no merged cell or error value. The 8 cover two banks, the most
  `ACCOUNT_IDENTITY_AMBIGUOUS` events of the sample (184), 2,582 unavailable
  cells in one company (350 with no lineage record), ITR-only years, a partial
  2026 (DRE and DFC only) and an evidence-only company (DRE and DFC only, every
  year); the last two were imported from a subset of their real rows. Every
  real import stored the fixed column order. One bank's (cd_cvm 19348) full
  export is refused with and without the flag ("Required model line Net Income
  is unresolved for period 1Q22"): the flag-off export path, which this slice
  does not change, refuses it. Building a full workbook took
  0.2-2.3 s with the flag off and 0-18% longer with it (median of 3); no query
  needed a fix, since an export reads one company.
- **Excel mapping tables (analyst work).** Additive only: no table changes
  shape in this slice. The target DDL is `ADR_0012_DDL` in
  `tests/test_excel_mapping_upgrade.py`, run there as the cutover migration
  will run it (DDL outside `migrations.py` may only shrink, and no migration
  may apply it yet): `STRICT`; entries
  reference presets and sources reference entries, both `ON DELETE CASCADE`;
  company defaults reference `companies` and presets (a preset in use cannot be
  deleted); overrides use `cd_cvm` (FK) and split `period_label` into
  `fiscal_year` and `period`, with both null for `GLOBAL` (every period), unique
  by an expression index because `STRICT` key columns cannot be null. Aliases
  and overrides keep `target_id` without a key: a target can exist only in code
  (the system default mapping). `ExcelMappingRepository.save_preset` now updates
  the preset row in place instead of deleting it, which declared keys need (a
  delete would fail or cascade into company defaults); output is unchanged.
- **What #727 must call.** In the new database, after migrations and after the
  `companies` rows are copied (the keys refuse a default or override of a
  missing company), with the cutover's mapping tables in place:
  `copy_excel_mappings(old_connection, new_connection)` inside the new
  database's transaction. It copies every row, returns the row count per table
  for the verification step, and raises `ValueError` before commit for a row
  the new tables cannot hold (an override label that is neither `GLOBAL` nor a
  period label, or a key violation, listed). #728 replaces
  `ensure_excel_mapping_tables_for_connection` with a migration that runs
  `ADR_0012_DDL` (moved into `migrations.py`), and switches `ModelResolver` override reads
  and writes to `cd_cvm`, `fiscal_year` and `period` (`period_label()` rebuilds
  the label). That migration drops the current mapping tables, so it may run
  only on the new, empty database: run on the analyst's database, it would
  delete the rows #727 has to copy.

**2026-12-02, #726.** Data update state was traced end to end before the store
moved. Five stores existed (S1-S5):

- **S1** `refresh_jobs` + `refresh_job_enqueue_counter` (`src/refresh/jobs.py`,
  `RefreshJobRepository`): the persistent per-company worker queue.
- **S2** `<data root>/refresh_jobs.json` (`BatchRefreshJobManager._save_jobs`,
  `src/refresh/batch_jobs.py`): history of the desktop batch runs.
- **S3** `company_refresh_status`: per-company result, the analyst's ignore
  flags, and a copy of the worker job's live progress.
- **S4** `app_settings` `refresh_worker_*`
  (`desktop/bridge_api/refresh.py::_record_refresh_worker_diagnostic`): worker
  liveness.
- **S5** `output/logs/refresh_runs.jsonl`
  (`HeadlessRefreshService._persist_refresh_log`): one line per
  `HeadlessRefreshService.execute`.

| Flow | Writes | Reads |
|---|---|---|
| Full data update from the shell (ADR 0010) | `start_data_update` -> `DesktopRefreshJobManager.request_refresh` -> `BatchRefreshJobManager._enqueue_batch_refresh` keeps the job in memory and writes S2 (every state change, progress at most every 2 s). Its thread (`_run_job`) runs `HeadlessRefreshService.execute`; `sync_refresh_status` writes the S3 results and nulls S3's progress columns. S5 is appended and the marts are rebuilt. Failed companies are retried once inside the run | `get_refresh_status` (live manager, or `_load_refresh_jobs_light` on S2 + S1); `get_local_database_state` (`_local_state_jobs` on the manager or S2, `read_local_database_facts` on S3 errors) |
| Single-company update | `request_refresh({cd_cvm})` -> `CVMReadService.request_company_refresh` (`refresh_commands.py`) -> `enqueue_job` or `mark_already_current`: S1 + S3. The desktop worker thread (`_start_refresh_worker` -> `RefreshJobWorker`) claims, heartbeats every 5 s, reports progress and completes: each call writes S1 and copies the job to S3. It runs `execute` with `persist_refresh_status=False` (S5 and marts only) and writes S4 | `list_refresh_status` (`read_service_coverage.py`: S3 + active S1) -> `RefreshStatusDTO`; the job list merges S1 (`job_projection.list_db_worker_jobs`) |
| HTTP adapter | `POST /companies/{cd}/request-refresh`: as the single-company row; it runs no worker, so the job waits for a desktop worker. `POST /refresh/batch`: `ApiRefreshJobManager`, in memory only (no S2); its results reach S3 through `sync_refresh_status` | `GET /refresh-status`: `list_refresh_status`. `/refresh/jobs*`: the API process's memory |
| App closed mid-run | A batch job left queued/running in S2 is rewritten `interrupted` by the next `BatchRefreshJobManager.__init__` (`_mark_unfinished_jobs_interrupted`). A worker job left `running` in S1 stays so until a worker's `recover_stale_jobs` requeues it after its 60 s lease (or fails it after 3 attempts) | Light readers show S2 jobs as interrupted without writing; S3 shows the worker job `stalled` (`_is_refresh_tracking_stalled`); `_refresh_worker_runtime_status` flags `stale` from S4's heartbeat age and S1's active count |
| Cancel | `cancel_refresh` sets the in-memory cancel event of a batch run, which ends `cancelled` in S2. Worker jobs cannot be cancelled ("Job nao esta em execucao") | as above |
| Failure | Batch: an exception ends the run `error`, failed companies make it `partial`, S3 holds each error; a run that cannot start is recorded by `record_failed_start` (S2). Worker: `complete_job(error)` (S1 + S3). A rolled-back import left no run row | as above |
| Retry | `start_data_update({mode: failed})` picks S3's failed companies (`resolve_refresh_batch_selection`); a new single-company request after an error is a new S1 job; a stale running job is requeued with its attempt count | as above |
| Stale detection | worker lease (`recover_stale_jobs`, S1 heartbeat); read-side `stalled` (S1 heartbeat or requested time, S3 queue position); worker liveness (S4 heartbeat older than 30 s with S1 active jobs); stale data for the shell (`derive_local_database_state`: last full update in S2 against CVM filing deadlines) | |

Other S3 readers: `query_layer` (company read-model time), `read_service_query`
(financial readiness, directory failed flags), `local_data_coverage`, the
desktop selector (`desktop/services.py`), diagnostics and cache fingerprints.
Other S3 writers: `set_company_ignored`, a database rebuild
(`_restore_ignored_companies`) and the dev tools (`dev_reset_jobs`,
`dev_simulate_refresh` writes S1).

**The two job paths are different features.** A batch run is one in-process
thread over many companies with run-level progress, a cancel event and a
history file, and no per-company queue. The worker is a durable per-company FIFO
queue with claims, leases, heartbeats and retries, and cannot be cancelled. S3
is shared by both. The store keeps them apart:

- **Every data update is a `data_update_runs` row.** A batch run is a
  `data_update`, `retry` or `batch` run; its live state stays in the manager's
  memory, as before, and is saved to the run row and `data_update_run_log`
  where the file was written. A single-company request is a `company` run with
  one `data_update_jobs` row, which is the worker queue. Its public job id is
  the run id, so batch and worker ids never collide. An already-current request
  is a finished `company` run whose job is `already_current` and never entered
  the queue.
- **Live progress is read, not copied.** `company_data_status` keeps the result
  and `last_run_id`. Migration 4 adds two views, `compat_company_refresh_status`
  and `compat_refresh_jobs`, in the columns of the tables they replace.
  `refresh_status_table()` and `refresh_jobs_table()`
  (`src/refresh/data_update_store.py`) name the source of every read. The
  status view takes the live columns from the company's running job, else from
  its last run's job: none for a batch run, which leaves them null as the batch
  writer did. Heartbeats and progress therefore touch one job row instead of two.
  As with the old copy, a batch result that lands while a worker job is still
  queued hides that job until it is claimed (the company then reads as idle and
  a new request is refused as already active). This is kept for equality and
  can be fixed on its own.
- **One seam per writer.** `open_job_repository()` returns
  `DataUpdateJobRepository` (same methods and records as
  `RefreshJobRepository`, same claim, FIFO, unique-active-job and lease rules)
  with the flag on. `BatchRefreshJobManager` saves through `BatchRunStore`
  instead of the file. `sync_refresh_status`, `set_company_ignored`, the
  database rebuild and the dev tools branch on the flag. A failed save of a
  batch run is logged, not raised: the in-memory run keeps going and the next
  save retries.
- **Failed imports are recorded.** With the flag, `CVMDatabase.insert_company_data`
  writes an `error` `company_import` run in its own transaction after a
  rollback; `company_import` rows now carry `cd_cvm`.
- **Schema (migration 4, additive).** SQLite cannot alter a CHECK, so
  `data_update_runs` is rebuilt: new table, copy, drop, rename, same ids. The
  migration runner runs this version with foreign keys off, because dropping
  the parent would otherwise delete the references of `financial_values` and
  `qa_events`. It then checks those tables with `PRAGMA foreign_key_check`,
  which fails the migration if any reference is broken, and turns foreign keys
  back on. Existing rows are dev-flag rows only (packaged databases have none).
  The two migration-2 states take the job vocabulary (`succeeded` -> `success`,
  `failed` -> `error`), so one state vocabulary serves runs, jobs and the
  public payloads.
- **Differences from the schema above as first written:**
  - `cd_cvm` has no foreign key in the three tables. Status and ignore flags are
    recorded for catalog companies that have no `companies` row: the Data
    Coverage universe is the catalog, and a first import that fails rolls back
    its `companies` row.
  - `stage` has no CHECK: stage names come from the scraper callbacks, and an
    unknown one must not fail a running job.
  - `company_data_status` keeps `last_rows_inserted`, `read_model_updated_at` and
    `updated_at`, which current readers need.
  - `company_name` and `source_scope` are not stored: they come from
    `companies` and the run. For a company never updated and absent from
    `companies`, the status name is its code instead of the name the UI passed
    when ignoring it.
- **Not moved:** S4 (worker liveness keys) and S5 (a log, not a store). The HTTP
  adapter's batch runs stay in that process's memory, as before. Persisting them
  would show another process's runs in the desktop history, and its start would
  mark the desktop's running run interrupted. Their company results reach
  `company_data_status` with no run.
- **Upgrade (#727).** The analyst's ignore flags are the only
  `company_refresh_status` content to convert. Attach the legacy database as
  `legacy` and call `copy_ignored_from_legacy(conn, converted_at=...)`. It runs
  `IGNORED_FROM_LEGACY_SQL`, which copies `ignored = 1` rows with their
  `ignored_at` and `ignored_reason`, and is idempotent. Results and progress are
  not converted: the data is downloaded again.
- **Equality.** `tests/test_data_update_store_equality.py` scripts each
  scenario twice, flag off and on, in fresh data roots. The scenarios are a
  worker success, already current, two queued jobs and a refused duplicate
  (bridge and HTTP), failure, no data, a batch failure retry, a retry after
  failure, a data update cancelled mid-run with a single-company request made
  while it runs, a partial data update, a running job with progress, a stale
  job after a restart and its recovery, a batch run live mid-run then
  interrupted by a restart (without and with a job manager), ignored
  companies, a start that failed and the flags a database rebuild keeps. After
  each step it compares every public output, ignoring ids and timestamps:
  `get_refresh_status` (list and by job), `list_refresh_status`,
  `get_local_database_state`, `get_data_coverage`, `get_data_update_settings`,
  database diagnostics, worker status, the failed-company selection and
  `GET /refresh-status`. The two runs show no difference. With the flag on,
  `refresh_jobs`, `refresh_job_enqueue_counter` and `company_refresh_status`
  stay empty and no `refresh_jobs.json` is written.

**2026-12-03, #727.** The upgrade flow, behind the same dev flag
(`src/financials/legacy_upgrade.py`). Decisions:

- **What is legacy.** `financial_reports` has rows and `financial_values` has
  none. Not `user_version = 0`: migration 1 ships with #720 (`ships:pre`), so a
  packaged database can carry a version before the cutover. A database the dual write of #723
  filled is not legacy (its new tables hold the data). Before the cutover, start-up
  still applies the additive migrations to a legacy file; #728 must detect before
  its migration drops the current Excel mapping tables (the check reads only table
  names and two `EXISTS`, on any version).
- **The app states it and waits.** `get_local_database_state` (and
  `GET /local-database-state`) returns `upgrade: {required, backup}`. With the
  flag, financial views read the new tables, so a legacy database shows the empty
  state, never the old data; the pill reads "UPGRADE NEEDED" and the shared data
  action becomes "Upgrade database" (local only, so offline too). Start-up writes
  a `recovery.log` line and `collect_startup_report` a `legacy-financial-database`
  warning. `HeadlessRefreshService.execute` refuses to run on a legacy database,
  so no path (data update, retry, company update, scripts) writes into it.
- **What is converted.** `upgrade_legacy_database` (bridge) builds
  `<stem>.upgrade-<time>.tmp` with every migration and copies, in one transaction
  that attaches the old file read-only: `companies`, the reference and market
  data no data update downloads again (`gics_sub_industries`,
  `company_classification_curated`, `company_b3_classification` and its log,
  `company_universe`, `market_history`), the analyst work of the table above
  (classification edits, company views, the five coverage tables, the six Excel
  mapping tables), `app_settings` without the `refresh_worker_*` keys, and the
  ignore flags (`copy_ignored_from_legacy`). The mapping tables are copied with
  their columns today; once the new database has the cutover shape (`cd_cvm` in
  `excel_mapping_overrides`), `copy_excel_mappings` copies them (tested with
  `ADR_0012_DDL`). A column the new table lacks refuses the copy instead of
  dropping it. Everything else (CVM data, run state, the old status rows) stays
  in the backup, listed with its row count in `left_in_backup`.
- **Verification.** Inside that transaction (one snapshot of the old file): the
  row count of every copied table against the old one, then
  `PRAGMA foreign_key_check`. Any difference fails the upgrade.
- **Swap without a copy.** The old file is the backup itself; a 5.4 GB copy is
  not made. The new file is closed in journal mode `DELETE` (one file); the old
  file's WAL is folded in (`journal_mode = DELETE`, same rows), which fails while
  another connection holds it. Then the old file is renamed
  `<stem>.legacy-<time>.db` and the new one takes its name; if that second rename
  fails, the first is undone. Every failure before it leaves the old file as it
  was and deletes the new one. The bridge refuses while a data update runs and
  closes its connections (its services and the refresh worker's engine) before
  the build and again right before the swap: Windows cannot rename an open file,
  and the worker polls every 2 s, so a pooled connection it reopened during the
  build would block the swap (reproduced in the test).
- **Backup.** `app_settings` key `legacy_database_backup` in the new database
  records the file, the conversion time, the counts and `deleted_at`. The backup
  is deletable once a `data_update` run finished `success` after the conversion;
  a partial run is not enough (its failed companies have data only in the
  backup). Changed by #728, see its packaged validation note. Settings -> Storage shows it ("Old database backup"); deleting needs
  the analyst's confirmation and `delete_legacy_database_backup({confirm:
  "DELETE"})`, which the bridge refuses before that success.
- **Not handled.** A process killed between the two renames leaves no file at
  the database path: start-up then creates an empty database, and the old one is
  the `.legacy-<time>.db` file beside it (the new one the `.tmp`). Ignore flags a
  dev-flag run stored in the old database's `company_data_status` are not copied
  (#726 converts `company_refresh_status` only). Validated with fixtures only, not
  on a packaged database.

**2026-12-03, #728.** The cutover: the new schema is the only one. Decisions:

- **Removed.** The dev flag `CVMANALYTICS_DEV_NEW_FINANCIAL_TABLES` and every old
  path: the importer's writes to `financial_reports`, `qa_logs`,
  `financial_source_observations` and `financial_value_lineage` (and its retry
  helpers), the read switches `reports_table()`, `refresh_status_table()` and
  `refresh_jobs_table()` (readers name the views), the old job store
  (`RefreshJobRepository`, `refresh_jobs`, `refresh_job_enqueue_counter`,
  `company_refresh_status` writers, the lazy DDL in `src/refresh/jobs.py` and
  `src/financials/excel_mapping.py`), `refresh_jobs.json` (the desktop job manager
  persists to `data_update_runs` only; a rebuild still deletes a file older
  versions left), `scripts/setup/setup_db.py` (it created and filled old tables;
  the schema comes from the migrations) and the old-vs-new comparisons
  (`compare_financial_tables.py`, `compare_financial_reads.py`, the flag on/off
  equality tests). The baseline DDL of the old tables moved, unchanged, into
  `migrations.py`, which migration 1 still runs.
- **The views stay.** `compat_financial_reports`, `compat_refresh_jobs` and
  `compat_company_refresh_status` are the read path; they are not inlined. Readers
  keep the SQL and contracts the #724-#726 equality runs proved, at the read cost
  measured in the #724 note (directory 8.1 s instead of 1.0 s on 500 companies
  without marts). Marts are stale while a data update imports (each company
  marks them), so the first full data update is the case to watch.
- **Migration 5 (`cutover`).** Copies the ignore flags of `company_refresh_status`
  to `company_data_status` (a flag already set there wins), renames the six Excel
  mapping tables, creates them in the shape of the #725 note (the DDL that was
  `ADR_0012_DDL` in the test, now in `migrations.py`), copies every row with
  `copy_excel_mappings(conn, "old_{}")` (overrides keyed by `cd_cvm`, period
  split; a row the new keys reject fails the migration, which rolls back and
  leaves the file at version 4), then drops the old tables. It applies to a new
  install (the baseline creates the old tables, version 5 drops them) and to a
  database already on the new tables (a dev-flag database, or one upgraded before
  #728). `ModelResolver` reads and writes overrides by `cd_cvm`, `fiscal_year`
  and `period` (labels outside `GLOBAL`/`2024`/`3Q24` are refused).
  `copy_excel_mappings(conn, source)` now reads the old tables through `source`
  (`"legacy.{}"` in the upgrade, `"old_{}"` here), and is the upgrade's only
  mapping copy.
- **A legacy database never loses data.** `migrate_schema` checks
  `is_legacy_database` (moved to `migrations.py`) inside the `BEGIN IMMEDIATE`
  transaction that would apply migration 5 (`_DROPS_OLD_TABLES`) and stops there,
  so the drop and the check cannot interleave with another process. The
  additive migrations 3 and 4 still apply. The upgrade builds the new file with
  every migration (version 5) and copies from the old one attached read-only.
- **While a legacy file is open** (decided here): the app reads the new tables,
  so financial screens show the empty state, never the old data; the company
  registry, coverage, classification and market data read normally; the pill,
  Home and Settings -> Storage state the upgrade and offer it (local, works
  offline); `HeadlessRefreshService` refuses every data update, retry and company
  update. Analyst work saved meanwhile goes to the legacy file and is converted.
  Ignore flags this app stored in its `company_data_status` are now copied too
  (either table ignored wins; a company un-ignored in that time comes back
  ignored). Excel mapping overrides cannot be read or saved until the upgrade (the
  table keeps its old shape there); the per-company mapping workspace reports
  that error instead of crashing. A database rebuild keeps the ignore flags of
  both tables.
- **Rollback.** A legacy file opened by this version is at schema version 4
  (migrations 3 and 4 only add tables, views and a column). Checked once with the
  v0.31.0 tag's code: v0.31.0 refuses it (`SchemaVersionError`); after
  `PRAGMA user_version = 2` it opens it and reads its statements. So rolling back
  means restoring the backup, setting `user_version = 2`, and reinstalling
  v0.31.x. Not automated; the owner decides whether the app should offer it.
- **Kept on purpose.** `companies.gics_*` are still written by the import and the
  curated sync (the view is what reads use); `companies.coverage_rank` stays a
  column but reads it as null (nothing writes it), so the base-health ranked
  backlog is empty. `scripts/diagnostics/benchmark_read_paths.py` still benchmarks
  old-table SQL on its own synthetic table (historical, `docs/perf/`).
- **Contract changes.** `/health` reports `required_tables:
  ["financial_values", "companies"]`. Worker and desktop batch job ids are run ids
  (numeric strings) for everyone, as they were with the flag.
- **Tests.** `tests/fixtures/legacy_v0_31_0_database.sql` is a database written by
  the v0.31.0 tag's own code (schema version 2, old tables filled, analyst work):
  the start-up path keeps it whole (desktop start-up twice, every old row equal,
  version 4, recovery log and startup warning), the upgrade copies every
  analyst-work table with verified counts and splits the four overrides, forced
  failures (including an override the new keys reject) leave the file as it was
  and the next start-up still holds the cutover back, and the bridge serves the
  legacy state without errors. A new install and a database already on the new
  tables (migration 5 in place, and a rejected mapping row rolling it back) are
  covered in `tests/test_schema_migrations.py`. The Vale 2024 and financial QA
  tests pass against the new tables; their assertions are unchanged, except
  three tests of old-table-only behavior that were removed (a database with only
  `financial_reports`, QA rows with embedded legacy sources, the old observation
  table). Tests that seeded the old tables seed the new ones
  (`tests/financial_rows.py`).
- **Packaged validation (2026-12-03, agent).** A packaged build of the #728 branch
  (test version 0.99.0) ran on a copy of the owner's database (5.4 GB, schema
  version 0, last written before v0.31.0) in an isolated data folder
  (`CVMANALYTICS_DATA_DIR`), with a copy of the downloaded CVM ZIPs.
  - Start-up kept the file whole at version 4 and showed "UPGRADE NEEDED".
  - The first upgrade attempts failed with "still in use", the old file intact:
    the bridge reset left the process-wide engine (identity resolver), the batch
    run store's engine and connections dropped in reference cycles open, and the
    shell's once-a-second reads reopened the file between the release and the
    swap. Fixed: the reset disposes them all and collects, and the swap is tried
    again (20 x 0.25 s) while the file is in use, before anything moved
    (`tests/test_legacy_database_upgrade.py`). The rebuilt package upgraded it:
    436 companies, 163 GICS sub-industries and 655 curated classifications
    copied; the old CVM data (2,369,579 `financial_reports` rows) left in the
    backup, which is the old file renamed, not a copy.
  - The full first data update ("Download CVM data") ran 657 companies in
    14.5 minutes and ended `partial`: one failure (CVM 24228, "No supported
    statements found after processing"); 49 companies had no rows in the
    selected years, as in the old database. It wrote 2,370,234
    `financial_values` (old database: 2,369,579 rows) for the same 436
    companies, 2,194,183 `source_observations`, 88,909 `qa_events` and 49
    `source_files`. Petrobras revenue (DRE 3.01, 2024: 490,829,000) equals the
    old value; KPIs read; the Excel export (12 sheets, audit sheets included)
    opens. The new database size was not measured.
  - Because the run ended `partial`, the backup stayed not deletable: deletion
    needed a `success` run, and one company without supported statements fails
    every run. The owner decided (2026-12-03) that it should not block: the
    marker records the companies with statements in the old file
    (`companies_with_statements`), and the backup is deletable once a
    `data_update` run finished `success` or `partial` after the conversion and
    every one of them has `financial_values` again. A marker without that list
    still needs `success`.
  - Not done: an installed v0.31.x updated in place by the in-app updater.

## Alternatives considered

- **Compact the JSON in place (keep the tables).** Smaller change, but keeps
  undeclared relationships, the missing basis/unit columns and the mixed naming.
- **Convert existing CVM data instead of downloading again.** Avoids one
  download, at the cost of a single-use converter for 7M JSON rows that is hard
  to validate. The data is public and re-downloadable.
- **Keep no raw files.** Saves 203 MB more, but CVM replaces files when
  companies restate, so the exact source could not be re-fetched.
- **Move statements to DuckDB or Parquet.** 2.4M rows is small for SQLite; a
  second engine adds packaging and consistency cost without a measured need.

## Consequences

- Code that names the old tables changes. Files referencing each table today
  (application / tests): `financial_reports` 29 / 23, `companies` 67 / 46,
  `company_refresh_status` 15 / 11, `refresh_jobs` 11 / 9, `qa_logs` 5 / 3,
  `market_history` 6 / 5, `financial_source_observations` 3 / 1,
  `financial_value_lineage` 2 / 1.
- Consolidated and individual statements can be stored side by side. Importing
  individual statements is not part of this work.
- The public read contracts (bridge methods, `apps/api` responses, workbook
  sheets) do not change; the change is behind `src/financials/read_service.py`.
- `docs/CONTEXT.md`, `docs/data-sources.md`, `docs/architecture.md`,
  `docs/excel-exports.md` and `docs/reference/repository-map.md` are updated by
  the slice that changes what they describe.

## Delivery

Tickets are created under #717 after this record is approved. Parts that are not
finished stay unreachable in the app behind a dev flag until the cutover.

| Slice | Class |
|---|---|
| #716 writes run with `synchronous = OFF` | `ships:pre` (independent) |
| Single engine factory and `schema_migrations` on the current schema | `ships:pre` |
| Remove News storage and backend | `ships:pre` (independent) |
| Delete extracted CSVs after import; re-import reads the ZIP | `ships:pre` (independent) |
| New schema and importer writing the new tables | `ships:none` |
| Read service on the new tables, marts built at the end of a data update | `ships:none` |
| Excel export and audit sheets on the new tables | `ships:none` |
| One data update job store | `ships:none` |
| Upgrade flow: notice, analyst-work conversion, backup, swap | `ships:none` |
| Cutover, full first data update validated in the packaged app | `ships:release` |

## Validation required before the cutover

- The Vale 2024 fixture (`tests/fixtures/vale_2024_financial_qa.json`) and the
  existing financial QA tests pass unchanged against the new tables.
- For a fixed company set, statement matrices, KPIs and workbooks from the new
  database equal those from the old one, cell by cell, including unavailable
  cells and QA events.
- A legacy database with analyst work upgrades with every analyst-work row
  preserved; a forced failure leaves the old file intact.
- A full first data update completes in the packaged app (never done to
  completion so far, see `docs/STATUS.md`).
