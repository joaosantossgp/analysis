# Settings Module

Settings keeps data sources and the app's own maintenance only. It is never a
required step to see data; the app shell owns the local database state and the
data update ([ADR 0010](decisions/0010-shell-owned-data-updates.md),
[database-updates.md](database-updates.md)).

## One sheet (#701)

Settings is one screen with no tabs: a **control sheet** of two groups, **Data
sources** and **App**, one row per item (code: `apps/desktop-web/src/components/settings/sheet/`).
Every row has the same anatomy: name with `provider · source class` under it, a
status dot with a one-line state, when it was last updated, at most one main
action in place, and **Details**. Details opens a fold under the row, one at a
time: the row's help line, its titled sections, then its own heavy view if it has
one. The header counts the rows that need attention.

The route owns the open fold: `/settings/<row id>` opens that row.

| Row id | Group | Action | Details sections (and view) |
|--------|-------|--------|-----------------------------|
| `cvm_registry` | Data sources | Refresh (opens the Data panel) | Source, Status, Settings, Storage |
| `cvm_financials` | Data sources | Refresh (opens the Data panel) | Source, Status, Settings (History range), Storage; view: Companies by data completeness |
| `b3_sectors` | Data sources | Refresh | Source, Status, Settings, Storage |
| `market_caps` | Data sources | Fetch (Yahoo Finance, unofficial) | Source, Status, Settings, Storage |
| `aneel_distribution` | Data sources | Refresh | Source, Status, Settings, Storage; view: Distribution data health |
| `ons_system` | Data sources | Refresh | Source, Status, Settings, Storage |
| `energy_macro` | Data sources | Refresh | Source, Status, Settings, Storage |
| `ccee_plant_files` | Data sources | none (manual import) | Source, Status, Settings, Storage; view: Import files |
| `app-updates` | App | Update channel select, Check now | Installed, Last check, Channel |
| `storage` | App | Rescan | Usage, Databases, Folders (Data, Database, Exports), Breakdown, Maintenance (energy KPI mart rebuild, Rebuild database) |
| `diagnostics` | App | none | Runtime, Problems, Probes (.NET, WebView2, pythonnet, SQLite, recent log tail), Logs (Logs folder) |

Retired routes redirect to their row (`apps/desktop-web/src/lib/settingsNav.ts`):
`/settings/data`, `/settings/updates`, `/settings/health`, `/settings/coverage`,
`/atualizar-base`, `/company-universe` and `/data-coverage` go to
`/settings/cvm_financials`; `/settings/imports` to `/settings/ccee_plant_files`;
`/settings/indicator-sources` to `/settings/aneel_distribution`; `/settings/app`
to `/settings/app-updates`; `/settings/sources` to `/settings`; `/status` to
`/settings/diagnostics`. `/settings/storage` and `/settings/diagnostics` are rows.

## Data sources: the source registry

Every data source is one entry in the source registry
(`components/settings/sheet/sources.tsx`): id, label, provider, source class
(official, external, unofficial, manual import; GLOSSARY "Source class"), what it
feeds, how it refreshes, the settings health segment that reports it, and the
storage-inventory segment its files are measured under. Each entry gets the same
four sections:

- **Source:** provider, class, refresh, feeds.
- **Status:** what the health segment reported, last success and attempt,
  records, latest period, the six health checks, errors and warnings. B3 sectors,
  market caps, CVM statements and CCEE files map their own status reads onto the
  same fields.
- **Settings:** the source's own settings ("Nothing to set" otherwise). CVM
  statements holds the History range (Last 3 / 5 / 10 years or Since 2010).
- **Storage:** size and files of its storage-inventory segment.

A failed refresh becomes the row's state and first error; a run that started in
the background says so. Missing values show "—" or "never", never zero.
Connecting a new source means one registry entry plus its status read; its
credentials, scope or schedule go in its Settings section.

Data completeness (under CVM statements) is an audit surface, not an update
launcher: failed rows offer Retry, no-data rows offer Open and Ignore.

## App

- **App updates:** the update channel (releases only, or pre-releases too) and
  Check now; installing stays with Update in the top bar.
- **Storage:** local footprint, free space, files, when it was measured and an
  explicit Rescan; each database's size and WAL; the Data, Database and Exports
  folders; the category breakdown; the energy KPI mart rebuild; and Rebuild
  database (typed confirmation, backup first, keeps ignore flags and History
  range, starts nothing afterwards).
- **Diagnostics:** runtime facts, the errors and warnings the health summary
  reports, the runtime probes and recent log tail from `get_app_status` (read
  only while its Details are open), and the Logs folder. Each folder button
  appears in exactly one row.

## Health Status Semantics

Settings uses one vocabulary:

- `healthy`: required checks pass with enough evidence.
- `degraded`: data is usable, but freshness, coverage, quality, source, or last
  refresh needs attention.
- `critical`: a required database or runtime dependency is unreadable, locked, or
  has a blocking error.
- `updating`: a valid refresh/import job is running.
- `empty`: the segment is configured but has no usable local data yet.
- `unavailable`: the bridge or optional contract could not report the segment.
- `unknown`: evidence is insufficient or intentionally deferred.

Overall status is categorical, not a numeric score. Required CVM segments drive
critical/empty status. Optional segments do not make the overall state critical
unless they report an active blocking error.

## Segment Taxonomy

Required:

- Companies and CVM Registry
- CVM Financial Statements

Optional:

- Market Data
- Energy Macro Indicators
- SIN / ONS
- Generation Assets and CCEE Plant Data
- Distribution / ANEEL
- Manual/user-managed source files

Optional missing data is shown as `unknown` or `unavailable`, not `healthy`.
Row counts are displayed only as evidence and are never treated as proof of
freshness, completeness, integrity, or usability.

## Metric Provenance

The sheet calls `get_settings_health_summary`, an additive read-only bridge
method. It uses bounded checks only:

- runtime mode, write mode, and lock state from the desktop bridge/runtime;
- local paths from `src.platform.settings`;
- CVM table presence via SQLite table existence plus `SELECT 1 LIMIT 1`;
- active CVM refresh jobs from the light refresh status path;
- energy macro and SIN health from their existing compact health contracts;
- plant and distribution active refresh state only.

The summary does not call destructive update/import/reset methods,
network-backed source refreshes, or integrity, migration, vacuum, or repair
operations. Rows read their own local status contracts (data completeness, B3
status, market-cap status, CCEE source statuses, the cached storage inventory);
distribution source/count details load only when ANEEL distribution's Details
open. Every network-backed refresh is an explicit row action. The summary's
`action_route` values point at the row that fixes each segment.

## Storage Inventory

Settings also exposes the local data footprint through a separate storage
inventory contract. This is intentionally not part of the expensive work done by
`get_settings_health_summary`.

Bridge methods:

- `get_storage_inventory`: returns the latest cached inventory snapshot.
- `start_storage_inventory_scan`: starts one background scan when explicitly
  requested by the user.
- `get_storage_inventory_scan_status`: returns the active or last scan state.

Snapshot location:

- `${CVM_METADATA_DIR}/storage_inventory_v1.json`, normally
  `%USERPROFILE%/Documents/analytics_data/metadata/storage_inventory_v1.json`.

Measurement semantics:

- `logical_bytes` is the sum of filesystem file lengths.
- `allocated_bytes_total` is `null` unless a platform-specific reliable
  allocated-size measurement is added later.
- SQLite internal free-page bytes are estimated from `page_size *
  freelist_count`; this is reusable internal database capacity, not a cleanup
  amount.
- The scan does not read file contents, hash files, run `VACUUM`, checkpoint WAL
  files, mutate SQLite pragmas, or follow symlinks/junctions.

Storage roots come from resolved `AppPaths` values, including data, input/raw,
processed, output/reports, logs, cache, metadata, database directory, CVM
financial database, Energy KPI database, analytical stores, rollback backups,
and Energy raw source directory.
Physical roots are canonicalized and nested duplicates are excluded from
scanning to prevent double counting. Files are still classified using the most
specific known path owner, so scanning the data root can attribute nested files
to databases, analytical stores, rollback backups, raw sources, processed data,
cache, logs, exports, metadata, or uncategorized managed data.

Storage health uses categorical thresholds:

- critical free disk: less than 1 GiB free or less than 3% free on a managed
  volume;
- degraded free disk: less than 5 GiB free or less than 10% free;
- stale inventory: older than 7 days;
- large WAL warning: WAL file larger than 50% of its main SQLite database;
- skipped paths or scan errors: degraded or partial, depending on severity.

The Storage row shows the total logical footprint, main volume free space and
last measured time; its Details add each database, the folders, and the category
breakdown. Each source's Storage section shows its storage-inventory segment.

The inventory contract also reports largest items, growth,
`backup_candidates?: StorageBackupCandidate[]` (rollback backups with reclaimable
bytes and destructive confirmation flags) and
`managed_snapshot_history?: StorageManagedSnapshotHistory[]` (retained raw source
batches). Settings v2 does not show these (#701, out of scope); they stay
diagnostic-only contracts with no delete or move action.

## Known Limits

- The metric provenance and status definition tables of the retired Advanced
  tab are not shown in Settings v2; the vocabulary above remains the contract.
- Distribution detail health can include full fact-table counts and source logs,
  so it remains deferred.
- Browser preview cannot inspect local data and reports an explicit unavailable
  state.
- Mock mode uses fixture data and should not be used to validate local database
  behavior.
- Storage inventory does not estimate deduplication or compression. It reports
  measured rollback backup candidates as reclaimable only after explicit
  validation; it does not clean them up automatically.
