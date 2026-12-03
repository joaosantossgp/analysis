# Data Updates

How the desktop app fills and refreshes the **local database** with official
CVM filings. Decision of record: [ADR 0010](decisions/0010-shell-owned-data-updates.md).
Terms follow [GLOSSARY.md](../GLOSSARY.md). Bridge contract: `desktop/bridge.py`
and `desktop/bridge_api/`; typed mirror in `apps/desktop-web/src/lib/bridge/`.

## Ownership

The app shell owns the local database state and the data update. Settings keeps
preferences and maintenance only and is never a required step to see data.

| Surface | Role |
|---|---|
| Top-bar pill (`components/shell/DataIndicator.tsx`) | Local database state on every screen; opens the Data panel |
| Data panel | State, progress with ETA, the shared action, failures with retry, link to Data completeness |
| Home (`components/home/EmptyDatabaseHero.tsx`, `LocalDatabaseNotice.tsx`) | Leads with "Download CVM data" while the database has no statements; slim notice when Stale or Completed with failures |
| Empty states (`components/shell/LocalDataEmptyState.tsx`) | Companies, Sectors and sector detail offer the same action when the cause is an empty local database |
| Companies directory | Row status (Downloading, Queued, Failed) and the run phase during a data update |
| Company pages | "Update company" (one company); "Download now" when the company waits in a running data update; "Update market prices (external)" |
| `/settings/cvm_financials` | CVM statements row: History range (its Settings) and the Data completeness table |
| `/settings/storage` | Storage row: Rebuild database; Old database backup (after an upgrade) |
| `/settings` | Data sources: B3 sectors, market caps (Yahoo Finance, unofficial), ANEEL distribution, ONS system data, energy macro, CCEE plant files (manual import) |

Every label and behavior of the action comes from one component,
`components/shell/DataAction.tsx`: "Download CVM data" when the database has no
statements, "Update data" afterwards, "Try again" after a failed first run,
"View progress" (or "Cancel update" inside the panel) while a run is active,
disabled with a visible reason when offline. "Upgrade database" replaces it while
a legacy database waits for its [upgrade](#upgrade).

## Local database state

`get_local_database_state` (bridge) and `GET /local-database-state` (HTTP
adapter) return one derived answer, computed by
`src/refresh/local_database_state.py` from local files only (no network, no
writes):

| Field | Meaning |
|---|---|
| `state` | `empty`, `files`, `updating`, `current`, `stale`, `partial`, `failed` (`unknown` when local files cannot be read) |
| `has_statements` | Whether `financial_values` has any row (cheap existence check, through `compat_financial_reports`) |
| `last_full_update_at` | Finish time of the last successful or partial data update covering all active companies |
| `stale_reason` | `{label, due}` of the latest CVM deadline passed since then; label null when no full data update was ever recorded |
| `run` | Active run: scope, phase (`starting`, `files`, `companies`, `finalizing`), file and company counts, pace-based ETA (time since the company phase began ÷ companies processed × companies left), company ids, current company |
| `last_run` | Last finished data update or retry, with failures and error |
| `failures` | Companies whose last refresh failed, with company name and error |
| `upgrade` | `{required, backup}`: a legacy database waiting for its [upgrade](#upgrade), and the old file an upgrade kept (`path`, `exists`, `bytes`, `converted_at`, `deletable`); `{required: false, backup: null}` when neither applies |

**Stale** follows the CVM filing calendar: ITR deadlines on May 15, Aug 14 and
Nov 14, DFP on Mar 31. Company updates and retries never move
`last_full_update_at`. Offline comes from the browser connectivity flag and is
shown as a suffix that never hides another state.

## The data update

`start_data_update` has a fixed scope: every active company in the CVM catalog,
companies with a B3 ticker first, over the History range, official CVM sources
only. Presets, batch sizes and the market-cap ranking are not inputs. The
catalog is refreshed once before dispatch and the scraper reads the company
registry from that snapshot. Data updates honor the full History range (the
"missing" fast lane applies to other batches only).

The History range is stored through `get_data_update_settings` /
`save_data_update_settings` as a span of years and rolls forward each year
("Last 5 years", "Since 2010", ...).

Runs are explicit and logged. Nothing starts a data update automatically, on
launch or when the database is Stale.

### Completion

- A CVM file that cannot be downloaded or read fails the affected companies
  ("CVM files could not be downloaded: DFP 2024"). A 404 means the file is not
  published yet (for example the current year's DFP) and is not a failure.
- Failed companies are retried once inside the job.
- The job ends `success`, `partial` (some companies failed, "Completed with N
  failures"), `error` (all failed), or `cancelled`.
- When a job finishes, the job manager invalidates read caches and the Data
  completeness cache; the shell refreshes every data screen.
- Retries use `request_refresh` with `mode: "failed"` and `scope: "retry"`.

### Concurrency and job store

A data update and a company update may run in the same process; one writer per
yearly CVM ZIP prevents conflicting downloads. The desktop job manager saves each
run to `data_update_runs` and `data_update_run_log` (#726), writing progress at
most every 2 seconds, and loads the active runs plus the latest finished ones (50
in all); readers never rewrite them. A company update is a `company` run with one
`data_update_jobs` row (the worker queue).

## Company updates

A company update covers one company ("Update company"). See
[company-on-demand-updates.md](company-on-demand-updates.md).

## Rebuild

`reset_local_database` with `action: "recreate_local"` and the typed `REBUILD`
confirmation backs up and recreates the local database, keeps the analyst's
ignore flags, and starts nothing afterwards. It is blocked in dev+release-data
mode unless `CVMANALYTICS_ALLOW_RELEASE_DATA_WRITES=1`, and under a concurrent
lock (see [dev-runtime-and-data-paths.md](dev-runtime-and-data-paths.md)).

## Upgrade

Design in [ADR 0012](decisions/0012-financial-database-redesign.md) (#727 and
#728 notes). A legacy database has its financial data only in the tables of
earlier versions (`financial_reports` and the others the cutover drops); every
database of v0.31.x and earlier that holds statements is one. Start-up keeps it
whole: it applies the additive migrations (up to version 4) and holds back the
cutover migration, which would drop those tables. While it is open:

- the app states it (pill "UPGRADE NEEDED", Home, Settings -> Storage) and the
  shared data action becomes "Upgrade database" (local only, so offline too);
- financial screens read the new tables, so they show the empty-database state,
  never the old data; the company registry, coverage universes, classification
  and market data stay readable;
- no data update runs on it (`HeadlessRefreshService` refuses; a company update
  ends in that error);
- analyst work saved meanwhile (presets, coverage, classification edits, ignore
  flags) goes to the legacy file and is converted by the upgrade; an Excel mapping
  override cannot be saved or read until the upgrade (its table keeps the old
  shape there), and the per-company mapping workspace reports that error.

`upgrade_legacy_database` converts the analyst's work into a new database file
(every migration, so the new schema only), verifies the row count of every
copied table, and swaps the files; the old file stays beside it as
`cvm_financials.legacy-<time>.db`. A failure leaves the old file as it was. The
analyst then downloads the CVM data. Once a data update has finished and every
company with statements in the old file has data again, Settings -> Storage offers the backup for deletion
(`delete_legacy_database_backup`, confirmed by the analyst).

## Data completeness

`get_data_coverage` returns per-company rows with a status (`complete`,
`partial`, `no_financial`, `failed`, `unmapped`, `ignored`) and filter buckets.
The table lives under CVM statements (`/settings/cvm_financials`). Failed rows offer Retry; no-data rows offer
Open and Ignore. `set_company_ignored` excludes a company from completeness.

## Settings health summary

`get_settings_health_summary` is read-only and cheap: it never calls
`get_data_coverage`, never triggers updates, imports, integrity checks or
network calls. Each "Needs attention" item links to where it is fixed; an empty
CVM registry or statements link to Home.

## Development

In mock mode, pick a local database scenario with
`localStorage.setItem("cvm_mock_local_database", "<state>")` and reload
(`empty`, `files`, `updating`, `current`, `stale`, `partial`, `failed`).
