# Project Status

Current snapshot, updated when active work or a major decision changes.
Keep detail in the owning contract or dated evidence. Last updated: 2026-12-04.

## Version and releases

- Versions are not recorded here (#686): the build-once workflow decides each
  number after merge, so any copy in this file goes stale. Current releases and
  pre-releases, with dates and notes, are on
  [GitHub Releases](https://github.com/joaosantossgp/analysis/releases)
  (`gh release list --limit 5`). Packaged evidence for the first ADR 0011
  publication: #633.
- The version is stamped into each publication at build time;
  `desktop/__version__.py` is the source-tree fallback only.
- Publishing follows [ADR 0011](decisions/0011-build-once-publications-and-update-channels.md)
  and the [release process](release-process.md): a merge to `main` publishes by
  shipping class through the build-once workflow, a low-risk pre-release with no
  approval and everything else after the owner's approval in
  `release-publication`; promotion, `Setup.exe` and pre-release retention are in
  place. Protection (`main` branch protection + `release-publication` required
  reviewer) re-verified 2026-11-27; see
  [remote publication protection](build-release.md#remote-publication-protection).

## Production and external writes

- The temporary production freeze was reverted on 2026-10-29. Release workflows
  remain defined.
- The external PostgreSQL path is retired (#682): Analytics runs on SQLite
  only, and the ingestion, refresh, backfill and catalog-seed workflows that wrote
  to the external database were removed with the GitHub-dispatched ranked
  backfill route (`POST /companies/request-refresh/top-ranked`). Data updates run
  in the app on the local database.

## Active work and direction

- Product rename (#744, #753): the first Analytics release requires the manual installer. It upgrades the existing installation in place. On launch, the app renames the former Documents data folder to `analytics_data`. If both folders exist it stops before opening the database.

- [GitHub Issues](https://github.com/joaosantossgp/analysis/issues) owns live work status.
- Team tool and shared data (owner decision, 2026-12-04): Analytics becomes the
  asset manager's team tool, keeping only per-user data and reading shared data
  (CVM, prices, portfolios) from the reach_panel PostgreSQL. First of five
  projects: one data contract for every database (goal #775).
  [ADR 0013](decisions/0013-data-contract.md) is accepted (rules, logical types,
  table classes, zones, package manifest, glossary). Here it is enforced by
  `scripts/diagnostics/check_data_contract.py` in CI and `pre_pr_check.py`
  (#777), with the class registry, exceptions (#779-#783) and waivers in
  `scripts/diagnostics/data_contract/`; the adoption in reach_panel is
  joaosantossgp/reach_panel#746. No database or user-visible change yet.
- Home has no widgets (owner decision, 2026-12-03, #750): the old widget set was
  removed and widgets will be rebuilt later; see the
  [Home contract](PRODUCT.md#primary-navigation-and-home).
- Evolve the existing app through scoped analyst improvements. Multi-window work,
  shell/storage migration and the withdrawn entity-registry plan are not approved;
  see [delivery direction](PRODUCT_DIRECTION.md#delivery-direction-2026-11-13).
- Financial database redesign (goal #717): the owner approved the direction on
  2026-12-02, as an exception to the storage-migration line above, for
  `cvm_financials.db` only. [ADR 0012](decisions/0012-financial-database-redesign.md)
  is accepted; tickets are under #717. Related bug: #716. #720 adds the single
  engine factory and schema versioning on the current schema
  ([Schema Versioning](architecture.md#schema-versioning)); modules that still
  create tables lazily are not yet moved into migrations. #723 adds the new
  tables (migration 2) and an import that also writes them behind the Python
  dev flag `CVMANALYTICS_DEV_NEW_FINANCIAL_TABLES`. #724 makes every financial
  read use them behind the same flag (migration 3 views, unchanged contracts)
  and rebuilds the financial marts as the last step of every data update, with
  or without the flag. #725 proves the company workbooks equal with the flag off
  and on (fixed `source_observations` columns) and adds the ADR 0012 shape of the
  Excel mapping tables with the copy the upgrade will run. #726 moves data
  update runs, worker jobs and per-company status to one store behind the same
  flag (migration 4); the ADR records the trace of the old stores. #727 adds the
  upgrade flow behind the same flag: a legacy database is stated and waits for
  the analyst, analyst work is converted with verified row counts, and the old
  file is kept as a backup until a data update brings back every company it
  holds (Settings -> Storage). #728 cuts over: the dev flag and the old tables, job store and
  `refresh_jobs.json` are gone (migration 5), the Excel mapping tables take
  their ADR 0012 shape, and the upgrade flow is always on. A database of v0.31.x
  or earlier that holds statements is kept whole at start-up (version 4, cutover
  held back) and waits for the analyst's upgrade. Packaged validation
  (2026-12-03, ADR 0012 #728 note): a copy of the owner's database upgraded, and
  the first full data update ran 657 companies in 14.5 minutes (`partial`, one
  company without supported statements; it no longer keeps the backup).
  Still open: an installed v0.31.x updated in place by the in-app updater. A
  legacy file opened by this version reads as schema version 4,
  so v0.31.0 refuses it until `PRAGMA user_version = 2` (ADR 0012 #728 note).
- The [maintenance audit](research/2026-11-16-documentation-architecture-governance-audit.md)
  records the first round (#509-#511). Later CI/refactoring recommendations remain proposals.
- Canonical company classification delivered (#516, #517-#525): one curated GICS
  sub-industry per active CVM company, local analyst edits, explicit B3 sector source,
  and `setor_analitico` removed. Decision: [ADR 0009](decisions/0009-curated-gics-classification.md);
  contract: [GICS classification](reference/gics-import.md). The curated dataset was
  accepted without row-by-row review (`accepted_without_review`); low-confidence rows are
  the first candidates for correction. Next proposed cycle: Excel mapping account tree
  and presets attached to GICS levels (not yet specified as issues).
- Shell-owned data updates (goal #539, closed 2026-11-26, [ADR 0010](decisions/0010-shell-owned-data-updates.md)):
  all sub-issues delivered. The [packaged validation](governance/2026-11-26-data-journey-packaged-validation.md)
  (#550) passed the first-launch, progressive download, cancel, Stale, offline-launch and
  update-check states on a partial run. It found six bugs (#575-#580). All are fixed and
  [passed a packaged re-check](governance/2026-11-26-data-journey-packaged-validation.md#packaged-re-check-after-the-fixes)
  (build `0378696`):
  - #575: bridge reads no longer pause on the browser `offline` event.
  - #576: the local database pill and empty-database hero appear in about 0.3 s, not 30 s.
  - #577: an open Companies directory follows a running data update.
  - #578: the run ETA uses the whole company phase (20 min shown vs 19 min measured).
  - #579: Home keeps the hero until the first full data update ends.
  - #580: a start that cannot reach CVM is a Failed data update on every surface.
  A full first run completed in a packaged build on 2026-12-03 (14.5 minutes, ADR 0012 #728 note).
- First data update cost (goal #574, #582-#587): QA log scope index, QA events stored as
  source observation ids, DMPL/DVA no longer read, batched evidence inserts, and five unused
  `financial_reports` indexes dropped. A full fresh first run (655 active companies,
  2022-2026, official CVM, dev runtime) now takes **17 minutes**, with a flat pace (about
  27 companies with statements per minute from start to end), and ends with a **5.4 GB**
  database (storage budget check passes). Before: well over 2 hours and 10.7 GB for the same
  436 companies with statements and the same 2.37M financial rows. The default scope
  (ADR 0010) stays unchanged. A full run was not done in the packaged app; the 5-minute
  packaged re-check of #575-#580 showed about 4 s per company early in the run (ETA about
  44 min), against about 2 s in the dev runtime at the same point. Decision (#589): DMPL is
  not persisted; its never-filled export, mapping and API paths were removed.

- Decided 2026-11-26: a dev-mode goal (#607, tasks #608-#614: auto-restart on
  Python changes, shared/isolated dev data, worktree switch, dev panel; #608-#610
  implemented, the dev panel shell in #610, dev data actions in #614, worktree switch in #611-#612).
- Publishing goal #623 delivered 2026-11-27: shipping classes, build-once
  publications, update channels, shell update notice, candidate test command,
  promotion, `Setup.exe` and pre-release retention (newest 10 keep their files).
  [ADR 0011](decisions/0011-build-once-publications-and-update-channels.md) is
  implemented; vocabulary: [GLOSSARY.md](../GLOSSARY.md). The packaged checks of
  the first publications (#633) found and fixed: the packaged app using an
  inherited `DATABASE_URL` (#667), the in-app update helper never starting on
  Windows 11 25H2 (#671; `v0.29.2` and `0.30.0`-`0.30.1` installs need
  `Setup.exe` once, see [troubleshooting](troubleshooting.md)), and two UI copy
  and layout defects (#669, #673). The static landing page (`apps/landing/`)
  and its GitHub Pages deploy were removed (#772): the site was last deployed on
  2026-06-08, Pages is not enabled, and downloads go through GitHub Releases. The
  repository homepage setting was cleared (#677).
- Settings v2 (goal #701, 2026-12-02): Settings is one control sheet instead of an
  Overview and six tabs. Data sources come from one source registry with the same
  row and Details sections (Source, Status, Settings, Storage); the App group holds
  App updates, Storage and Diagnostics with no repeated folders. Chosen through two
  prototype rounds (branch `prototype/settings-redesign`); contract:
  [settings-module.md](settings-module.md). The release ticket (#707) retires the
  old Settings and the Status page; not yet checked in a packaged build.

## Validation and historical evidence

- [Local-data evidence](research/2026-11-13-local-data-evidence-review.md) records
  delivered QA, refresh and packaged follow-ups with artifact-specific limits.
- [Company-focused UI evidence](governance/2026-11-12-company-focus-ui.md) records
  the accepted navigation/export changes. Waived packaged offline and fresh-sandbox
  update checks were not passed tests; no new release acceptance follows.
- [Previous status snapshot](https://github.com/joaosantossgp/analysis/blob/23c2f59d8a1e139db29390594f362834e7d33dcd/docs/STATUS.md)
  preserves completed-work details, measurements, decisions and owner waivers.

## Known documentation debt

- Portuguese remains in the API reference, on-demand release evidence and ADRs
  0001-0004/0006. Translate when touching them; all new documentation is English.
