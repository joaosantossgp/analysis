# Architecture

## Current Runtime

CVMAnalytics ships as a Windows desktop app built with PyInstaller and
pywebview. The active frontend is the Vite app in `apps/desktop-web`; the
desktop app serves the built static files and exposes Python methods to
JavaScript through `window.pywebview.api`.

Verified from:

- `desktop/build_desktop.ps1`: builds `apps/desktop-web`, injects version
  provenance, then runs PyInstaller.
- `desktop/app.spec`: bundles `apps/desktop-web/dist` as `desktop-web` and
  includes `desktop/update_helper.ps1` plus approved import CSVs.
- `desktop/app.py`: resolves launch mode, configures data paths, starts
  pywebview, and creates the window with `CVMBridge`.
- `apps/desktop-web/package.json`: Vite dev/build/typecheck scripts.
- `apps/desktop-web/src/App.tsx`: `HashRouter` route table.

## Boundaries

| Layer | Path | Responsibility |
|---|---|---|
| Desktop shell | `desktop/app.py` | Launch modes, pywebview window, runtime data path setup, lock handling, startup diagnostics |
| Bridge | `desktop/bridge.py`, `desktop/bridge_api/` | Public `window.pywebview.api` methods split by domain mixin |
| Bridge services | `desktop/services.py` | Bridge-facing business logic, refresh job orchestration, read-service access |
| Frontend | `apps/desktop-web/src` | React UI, routes, data facades, bridge adapter |
| Core data layer | `src/` | CVM ingestion, SQLite schema, read service, KPIs, Excel, source modules |
| HTTP API adapter | `apps/api` | Queries, exports and explicit refresh commands; single-worker deployment, not used by packaged desktop UI |
| Landing page | `apps/landing` | Static public download/marketing page; not product runtime |

## Bridge Pattern

Frontend components should not call `window.pywebview.api` directly.

```text
React route/component
  -> apps/desktop-web/src/lib/api/<domain>.ts
  -> apps/desktop-web/src/lib/bridge/adapter.ts
  -> window.pywebview.api
  -> desktop/bridge.py
  -> desktop/bridge_api/<domain>.py
  -> desktop/services.py and src/*
```

The typed frontend mirror is `apps/desktop-web/src/lib/bridge/types.ts`.

## Service and Coverage boundaries

`src/financials/read_service.py` keeps the public `CVMReadService` facade for
existing desktop/API consumers. Query, health/coverage and export implementations
remain in `read_service_query.py`, `read_service_coverage.py` and
`read_service_export.py`. Explicit refresh/catalog-bootstrap writes live in
`refresh_commands.py`; mapping preset/default/override writes live in
`mapping_commands.py`. The facade is not a read-only capability boundary:
repositories and query-cache initialization may still write local metadata.

Financial data lives only in the ADR 0012 tables (#728). The importer writes
them through `src/financials/financial_tables.py`. Statement reads select from
the migration-3 view `compat_financial_reports`, which presents
`financial_values` in the columns and `1Q25`/`2024` labels readers name; QA,
provenance and statement-year reads rebuild their payloads from the typed tables
(`read_*` in `financial_tables.py`); GICS reads use `company_classification_sql()`
in `src/companies/sector_taxonomy.py` (the `company_classification` view). The
view was kept, not inlined: readers keep their SQL and their read contracts, at
the read cost measured in the ADR 0012 #724 note.

The financial marts are rebuilt by `refresh_financial_marts` as the last step of
`HeadlessRefreshService.execute`, so every data update, retry and single-company
job ends with a full rebuild in one transaction; each company import marks them
stale in its own transaction. `CVMQueryLayer` uses a mart only when `financial_mart_builds` says its
last build succeeded from `compat_financial_reports`; any other state reads
the raw tables. `invalidate_read_caches()` clears that check.

Data update state has one store (#726, `src/refresh/data_update_store.py`). Two
features share it. A batch run (`BatchRefreshJobManager`: one thread over many
companies, cancellable) keeps its live state in memory; the desktop manager
saves it to `data_update_runs` and `data_update_run_log` (`BatchRunStore`). The
persistent worker queue is `data_update_jobs` (`DataUpdateJobRepository`, from
`open_job_repository()`), with claim, FIFO, one-active-job and lease rules. Each
single-company request is a `company` run with one job, and its public job id is
the run id. Per-company results and ignore flags go to `company_data_status`.
Readers use the migration-4 views `compat_company_refresh_status` and
`compat_refresh_jobs`, which present the store in the columns of the status and
job payloads. The HTTP adapter's batch runs stay in that process's memory. The
trace of the stores this replaced is in the ADR 0012 #726 note.

A legacy database (financial data only in the tables of earlier versions,
`is_legacy_database`) is never migrated past version 4: `migrate_schema` checks
it in the transaction that would drop those tables and stops, so the file keeps
every row. The app then reads the new tables (empty), states the upgrade, and
refuses data updates until the analyst runs it (`src/financials/legacy_upgrade.py`,
the ADR 0012 #727 and #728 notes).

`apps/desktop-web/src/routes/CoveragePage.tsx` owns universe selection,
navigation and composition inside Companies at `/empresas/coverage` and its
subsections. Components under `apps/desktop-web/src/components/coverage/` own
universe lifecycle, summary/recommendation, prioritization, work queue and
capacity. Existing query keys and API facades remain shared; component extraction
does not introduce new stores or change persistence.

The persistent `src/refresh/job_worker.py` worker gives each eligible job a
bounded annual source context, including standalone jobs. It may also admit the
next already-queued job when that job has no previous attempt and the same source
scope and year range. Its FIFO peek does not claim the second job. Each job
retains its own claim, heartbeat, planning, progress, persistence, completion and
retry lifecycle.
`src/financials/source_cache.py` retains only independently copied rows for those
companies, up to 128 MiB total; over-budget files are parsed without retention.
Entries are keyed on the kept yearly ZIP and its signature; statement CSVs are
read from the ZIP, so the context never depends on extracted files (#722).
The scraper does not also retain full market frames while this context exists.
This limit covers retained source data, not total process memory.

An admitted second job must start within 60 seconds of cohort admission to reuse
the context. A standalone job releases its context immediately on completion;
paired jobs release it when their cohort completes. Idle, stop, error,
cancellation, retry, forced refresh or incompatible configuration also releases
the context. Retried and forced jobs do not use this context.
New jobs cannot extend an existing cohort.
The legacy service cancellation callback remains supported; this optimization
does not introduce a public cancellation API for persistent jobs.

## Active Routes

Verified on 2026-11-16 against [App.tsx:105](../apps/desktop-web/src/App.tsx#L105),
[ModuleNav.tsx:16](../apps/desktop-web/src/components/shell/ModuleNav.tsx#L16) and
[SubNav.tsx:16](../apps/desktop-web/src/components/shell/SubNav.tsx#L16).
The HashRouter paths below appear after `#` in the desktop URL. Primary
navigation contains Home, Companies, Sectors, Indicators and Settings.

| Workspace / surface | Current routes | Purpose |
|---|---|---|
| Home | `/` | Analyst Home and optional saved widgets |
| Companies directory | `/empresas` | Company selection |
| Company analysis | `/empresas/:cdCvm`, `/empresas/:cdCvm/demonstrativos`, `/empresas/:cdCvm/coverage` | Overview, Financial Statements and company Coverage Status |
| Company Excel mapping | `/empresas/:cdCvm/model-mapping` | Model mapping, also available in the dedicated Excel Mapping window |
| Companies Coverage | `/empresas/coverage`, `/empresas/coverage/prioritization`, `/empresas/coverage/work-queue`, `/empresas/coverage/capacity` | Universes, prioritization, work queue and capacity |
| Companies Assets & Mapping | `/empresas/assets` | Company/asset mapping tools |
| Sectors | `/setores`, `/setores/:slug`, `/setores/:sectorSlug/:subSectorSlug` | Sector directory and detail |
| Indicators | `/indicators` | Indicator Library and Energy sections |
| Settings | `/settings`, `/settings/<row id>` | One sheet of data sources and the app ([settings-module.md](settings-module.md)) |

The Companies directory, Coverage and Assets & Mapping surfaces offer those
three tabs. Company detail instead offers Directory, Overview, Financial
Statements and Coverage Status. Coverage's Prioritization, Work Queue and
Capacity tabs appear when a universe is selected; direct links to those sections
return to Coverage overview if the universe query succeeds without an active
universe ([selection guard](../apps/desktop-web/src/routes/CoveragePage.tsx#L77)).
Data completeness (`/settings/cvm_financials`, under CVM statements) is a local-data audit surface; it is separate
from the analyst Coverage workflow under Companies. The data update itself is owned
by the app shell ([database-updates.md](database-updates.md)). Excel Mapping remains a registered
route and dedicated window, rather than a company sub-navigation tab
([window routing](../apps/desktop-web/src/App.tsx#L85)).

Assets & Mapping and Indicator Sources are exported from
[CountryKpisPage.tsx:109](../apps/desktop-web/src/routes/CountryKpisPage.tsx#L109),
but their owning workspaces are Companies and Settings, respectively.

Developer surfaces are outside primary navigation. The
[dev panel](dev-runtime-and-data-paths.md#dev-panel) is mounted at the app shell
in DEV builds only ([shell mount](../apps/desktop-web/src/components/dev-panel/index.ts))
and holds the data tools (simulated data updates, resets, small setup, job
inspector); `/dev/design-system` is registered only in DEV builds
([route registration](../apps/desktop-web/src/App.tsx#L153)).

### Compatibility routes

| Previous URL | Current behavior |
|---|---|
| `/coverage/*` | Redirects to the matching `/empresas/coverage/*` path, including the base `/coverage` route; preserves suffix, query and fragment |
| `/indicators?section=entities` (also `section=discover`) | Redirects to `/empresas/assets` |
| `/indicators?section=health` | Redirects to `/settings/aneel_distribution` |
| `/settings/updates`, `/settings/health`, `/settings/coverage`, `/atualizar-base`, `/company-universe`, `/data-coverage` | Redirect to `/settings/cvm_financials` |
| `/status` | Redirects to `/settings/diagnostics` |
| `/country-kpis` | Redirects to `/indicators` |
| `/empresas/:cdCvm/indicadores` | Redirects to that company's overview at `/empresas/:cdCvm` |

The [Coverage redirect](../apps/desktop-web/src/App.tsx#L189) preserves the full
location. [Indicator section redirects](../apps/desktop-web/src/routes/CountryKpisPage.tsx#L121)
remove `section` and preserve other query parameters, but not the fragment.
The remaining fixed-path redirects do not forward query parameters or fragments.

### Retired News UI

`/news/*`, including `/news` and `/news/latest`, renders
[RetiredNewsPage](../apps/desktop-web/src/routes/RetiredNewsPage.tsx#L4): a retirement
notice with links to Home and Companies, without loading news. It is not an active
News workspace or a redirect to a news feed.

Saved Home `top-news` widgets render
[RetiredNewsCard](../apps/desktop-web/src/components/home/widgets/RetiredNewsCard.tsx#L5),
which preserves the saved configuration, offers removal and does not query news.
The widget is no longer offered for new layouts. These two components are all
that remains of News: the backend, bridge methods, dev server, mocks and the
`news.db` database were removed (#721). A `news.db` left on disk by an earlier
version is never opened or deleted; Settings · Storage reports it as removable
([News Data](data-sources.md#news-data)).

## Local-First Model

The packaged app writes runtime data under
`%USERPROFILE%\Documents\CVMAnalytics` unless overridden. The install folder is
treated as application code/assets, not as mutable user data. Already-downloaded
data remains usable offline; refreshes, market-data updates and software update
checks require network access.

SQLite databases, source files, caches, logs, and Excel outputs are local
artifacts. The bridge exposes explicit loading, empty, error, and blocked states
instead of silently falling back to remote services.

## Schema Versioning

`cvm_financials.db` follows rules 7 and 8 of
[ADR 0012](decisions/0012-financial-database-redesign.md) (#720):

- **One engine factory.** `create_sqlite_engine` in `src/platform/db.py`
  (`build_engine` resolves the settings URL and calls it; `CVMDatabase` uses it
  too) sets `busy_timeout = 5000`, `journal_mode = WAL`, `synchronous = NORMAL`,
  `foreign_keys = ON`, `temp_store = MEMORY` and `cache_size` on every new
  connection. Exceptions: the read-only probe in `get_local_database_state`
  (`desktop/bridge_api/status.py`) cannot switch a database to WAL, and the
  background CNPJ enrichment in `desktop/app.py` uses raw `sqlite3`.
- **Versioned schema.** `src/financials/migrations.py` holds `MIGRATIONS`, an
  ordered, forward-only list. Migration 1 (`baseline`) is the schema
  `init_db_tables` created before versioning; it is idempotent, so it adopts an
  existing database (`user_version = 0`) without changing data. Migration 2
  (`financial_tables`, #723) adds the ADR 0012 reference, evidence, analytical
  and run tables as `STRICT` tables (SQLite 3.37+). Migration 3 (`read_views`,
  #724) adds the views `compat_financial_reports` and `company_classification`,
  creates the classification tables the view needs (`classification.py` still
  creates them at first use too) and adds `qa_event_periods.import_position`.
  Migration 4 (`data_update_store`, #726) adds the job store tables and their
  views and rebuilds `data_update_runs`, because SQLite cannot alter a CHECK. A
  migration that rebuilds a table other tables reference runs with foreign keys
  off and checks those tables after (`_REBUILT_PARENTS`). Migration 5 (`cutover`,
  #728) drops the tables of the earlier schema (`financial_reports`, `qa_logs`,
  `financial_source_observations`, `financial_value_lineage`, `refresh_jobs`,
  `refresh_job_enqueue_counter`, `company_refresh_status`) after copying their
  ignore flags to `company_data_status`, and rebuilds the Excel mapping tables
  in their ADR 0012 shape with every row (`copy_excel_mappings`; a row the new
  keys reject fails the migration, which rolls back). It is never applied to a
  legacy database (`_DROPS_OLD_TABLES`, above).
  `init_db_tables` runs `migrate_schema`, which applies each pending migration
  in one transaction and records it in `schema_migrations` and
  `PRAGMA user_version`.
- **To change the schema,** append a migration; never edit an applied one.
  `tests/test_schema_migrations.py` fails on a new `CREATE TABLE` or
  `ALTER TABLE` outside the migrations module. Modules that still create their
  tables lazily at first use are listed there and are removed by a later slice
  of the schema rebuild (#717).
- **A database newer than the app** (`user_version` above the latest
  migration) is never changed: `init_db_tables` raises `SchemaVersionError`,
  desktop startup writes `init_db_tables failed` to `recovery.log`, the HTTP
  API `/health` reports `database-schema-newer`, and a CVM import stops before
  writing.

## Legacy And Historical Areas

See "Historical / Non-Canonical" in
[`docs/reference/repository-map.md`](reference/repository-map.md).

## Open Questions

- The [multi-window workbench research](research/2026-11-04-multi-window-workbench.md)
  evaluates native windows and Home docking. Goal #464 and planning #466 were
  closed as not planned for now on 2026-11-13. The research is preserved for
  reference; [incremental app delivery](PRODUCT_DIRECTION.md#delivery-direction-2026-11-13)
  is the current direction.
- The [multi-window local-storage research](research/local-multi-window-storage.md)
  evaluates shared data ownership, SQLite/Parquet, DuckDB and DuckLake for future
  scale. It is a recommendation requiring benchmarks, not an accepted migration
  or a replacement for ADR 0007.
- Packaged runtime behavior must still be validated from the built executable
  before each release; source inspection alone does not prove WebView2,
  PyInstaller, updater, or filesystem behavior on a clean machine.
- Some source modules expose optional/experimental data surfaces. Document them
  as optional unless their route, bridge method, and persistence path are
  verified.
