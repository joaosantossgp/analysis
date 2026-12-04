# 0013: Data contract for every database

Status: Accepted (2026-12-04). The owner approved the design in chat on
2026-12-04 (goal #775, this record #776). It applies to the Analytics SQLite
databases (this repository) and to the reach_panel PostgreSQL
(`joaosantossgp/reach_panel`), which adopts it by link and pinned commit in its
own decision record. [ADR 0012](0012-financial-database-redesign.md) is the
application of this contract to `cvm_financials.db`; nothing here changes it.

## Context

Analytics is becoming the asset manager's team tool: each colleague runs the
app on their own computer, the app keeps only what is personal to each user,
and reads shared data (CVM, market prices, fund portfolios) from a central base
that the owner updates. The central base is the reach_panel PostgreSQL, served
by its Data API on the office network. Git is not used to distribute data.

The two systems grew apart:

| Fact | Evidence |
|---|---|
| Analytics stores everything in one local SQLite file per install | `cvm_financials.db`; rebuilt on one standard by ADR 0012 (#720-#728) |
| reach_panel names are Portuguese and use one schema for everything | `tratado` schema (`docs/data/tratado-schema.md` there); its ADR 0006 "one area, `tratado`" |
| Both fetch market prices and curate GICS separately | Analytics `market_history`, `company_classification_curated`; reach_panel `mercado_cotacao`, `ativo_classificacao` |
| The same concept has different names | Asset key `ativo_id`, fund key `fundo_id`, price date `data` (reach_panel); price date `date`, renamed `trade_date` by ADR 0012 (Analytics) |
| Relationships are declared in some tables only | reach_panel declares most, but not for example `retorno_fundo.fundo_id` or `mercado_ticker.ativo_id`; Analytics' `market_history` and `company_universe` declare none |

Joining the two without one standard would mean another rewrite. This record
is that standard. It is the first of five projects, in this order: (1) this
contract; (2) a single asset register (`cd_cvm` <-> CNPJ <-> ISIN <-> ticker <->
`asset_id`) and one owner for prices and GICS; (3) reorganize reach_panel to
the contract; (4) split Analytics into a per-user database and a synced
read-only copy of the shared packages; (5) updater access once this repository
is private.

## Decision

One written contract, enforced by an automatic check in each repository
(owner decision, 2026-12-04):

- **Analytics:** the check runs in CI and in `scripts/diagnostics/pre_pr_check.py`
  (#777).
- **reach_panel:** the check runs as a local gate in its local verification,
  callable from its existing `pre-push` hook, because its governance forbids
  GitHub Actions from running PR code (joaosantossgp/reach_panel#746). Its
  governance is not changed.

Out of the contract: reach_panel's legacy `public` schema (decided in project
3) and every personal Work area. `energy_kpis.db` is in the contract but listed
as an exception until its own goal (ADR 0012 scope).

### Rules

1. **One owner per fact.** A value is stored in one table of one system.
   Everything else references it by key, or is a view or a rebuildable mart.
   Across the two systems, a fact has one owning system; the other reads it
   from a published package.
2. **Declared relationships.** Inside one database every reference is an
   enforced foreign key (SQLite: `PRAGMA foreign_keys = ON` on every
   connection). A reference to a fact another system owns cannot be a foreign
   key; it uses a glossary key (`cd_cvm`, `asset_id`, `fund_id`) and is checked
   when the package is built.
3. **Typed columns** for anything a query filters, joins, labels or audits.
   JSON only for free-form settings and build metadata, and only in columns
   the class registry allows.
4. **Naming.** English, lowercase ASCII `snake_case`, plural table names.
   Published identifiers keep their published name (`cd_cvm`, `cd_conta`,
   `cnpj`, `isin`). One name per concept across both systems: the
   [glossary](#glossary). Conventions for new columns: timestamps end in `_at`,
   dates in `_date` or are `period_start` / `period_end`, booleans start with
   `is_` or `has_`, foreign keys are `<referenced singular>_id` unless the key
   is a glossary identifier.
5. **Logical types**, with a fixed mapping per engine (below).
6. **Every table has a class** (below), which fixes who writes it and whether a
   data update may replace it.
7. **Versioned schema, forward-only migrations.** SQLite: `PRAGMA user_version`
   plus ordered migrations recorded in `schema_migrations`. PostgreSQL:
   Alembic revisions. No DDL outside a migration. A merged migration does not
   authorize applying it to a shared database: reach_panel's governance
   decides that.
8. **Provenance on outside data.** Every Evidence, Market and Reference row
   that comes from outside the system records its source, its retrieval
   timestamp (UTC) and a link to the stored source file or capture, either as
   columns on the row or through a foreign key to a row that holds them
   (`source_observations.source_file_id -> source_files` in ADR 0012).

Rules a script cannot judge (one owner per fact, the right class, what a
provenance column means) are review items.

### Logical types

| Logical type | SQLite (`STRICT` table) | PostgreSQL |
|---|---|---|
| integer | `INTEGER` | `INTEGER` or `BIGINT` |
| text | `TEXT` | `TEXT` |
| date | `TEXT`, ISO `YYYY-MM-DD` | `DATE` |
| timestamp (UTC) | `TEXT`, ISO-8601 UTC | `TIMESTAMPTZ` |
| boolean | `INTEGER` 0/1 with a `CHECK` | `BOOLEAN` |
| enumeration | `TEXT` with a `CHECK` on the values | `TEXT` with a `CHECK` on the values |
| money / quantity | `REAL`, or `TEXT` decimal for a value kept exactly as published, as ADR 0012 does per table | `NUMERIC` |
| surrogate key | `INTEGER PRIMARY KEY` | `BIGINT` identity or `UUID` |
| UUID | `TEXT`, lowercase canonical form | `UUID` |
| bytes / hash | `BLOB`, or `TEXT` lowercase hex | `BYTEA`, or `TEXT` lowercase hex |
| JSON (rule 3 only) | `TEXT` | `JSONB` |

A value moved between engines keeps its logical type (a money value is `REAL`
in SQLite and `NUMERIC` in PostgreSQL); the conversion is the package
builder's or reader's, never a silent change of meaning.

### Table classes

The seven classes of ADR 0012, for both engines.

| Class | Written by | A data update may replace it | Source class ([data sources](../data-sources.md)) |
|---|---|---|---|
| Reference | Catalog refresh, bundled or curated datasets | Yes, by key | Official reported, curated |
| Evidence | Import of received files and rows | Append only; never rewritten | Official reported, internal, user import |
| Analytical | Import or curation | Yes, per declared unit, in one transaction | Calculated |
| Market | Explicit market refresh | Yes, by key | External/unofficial |
| Analyst work | The user, through the app | Never | User |
| Operations | The application | Yes | App state |
| Mart | Rebuild after the tables it reads change | Always rebuildable | Calculated |

### Zones

The central base has four zones.

| Zone | Holds | Who writes | Rules that apply |
|---|---|---|---|
| Received | Files and rows as they arrived (portfolios, CVM files, quotes) | Ingestion | 4, 5, 6 (class Evidence), 7, 8 |
| Core | Clean, organized facts, one owner each | Ingestion, curation | All |
| Published | Data packages for Analytics and the `/api/v1` read models | The publication step only; never edited by hand | All, plus the [package manifest](#data-packages) |
| Work | One area per person | That person | None. Applications never read it |

- In PostgreSQL a zone is a schema: `received`, `core`, `published`, and one
  schema per Work area. Until project 3 reorganizes reach_panel, its current
  `tratado` tables are registered as zone Core; ADR 0006 there stays a standing
  exception, superseded by project 3.
- Data leaves a Work area only by an explicit promotion into Core, under the
  contract. No application, package or `/api/v1` read model reads a Work area.
- No table name is used in two zones.
- In Analytics' SQLite, the zones map to files in project 4: the per-user
  database holds Analyst work and Operations; the synced read-only copy holds
  Published packages. Until then the class registry records each Analytics
  table with zone `local` (per-user: Analyst work, Operations) or `published`
  (data project 4 moves to the synced copy: Reference, Evidence, Analytical,
  Market, Mart). This record only reserves that mapping.

### Data packages

A package is one shared dataset with its own version and cadence, built in the
Published zone. Initial packages:

| Package | Cadence | Source class |
|---|---|---|
| `cvm` | When new filings exist | Official reported |
| `market_prices` | Two or three times a day | External/unofficial |
| `portfolios` | Daily | Internal |

More can be added. Every package version carries a manifest that validates
against [`0013-data-package-manifest.schema.json`](0013-data-package-manifest.schema.json):

| Field | Meaning |
|---|---|
| `package` | Package name (snake_case) |
| `schema_version` | Integer; a change that breaks a reader bumps it |
| `data_version` | UTC instant the build read its sources; identifies this build and increases with each build |
| `built_at` | UTC instant the build finished; not earlier than `data_version` |
| `source_class` | Source class of the package's data, in snake_case (`official_reported`, `external_unofficial`, `internal`, ...) |
| `tables[]` | Per table: `name` (unique in the manifest; the builder checks it), `row_count`, `content_hash` (lowercase hex SHA-256) |
| `coverage` | `entity_kind` (company, fund, asset), `entity_count`, `first_date`, `last_date`, optional `notes` |
| `status` | `state` (`complete`, `partial`, `failed`) and `reason`, required unless complete |

A reader shows a `partial` or `failed` package, and one older than its cadence,
as such: it never presents it as complete or current (`AGENTS.md` section 4).
The content hash is taken over the table's rows in primary-key order; the exact
byte encoding is fixed with the transport (API pull or synced folder) in
project 4 and recorded here then.

### Exceptions and waivers

Each repository keeps two checked-in lists beside its check (file names and
format: #777 here, reach_panel#746 there).

- **Exceptions:** known violations that will be fixed. Each entry names the
  table (and column, when it applies), the check it fails, and the issue that
  fixes it. The check passes for listed items, fails for anything new, and
  fails when a listed item no longer violates, so the list only shrinks.
- **Waivers:** permanent, deliberate deviations. Each entry names the table
  (and column), the check, and the decision that allows it (an ADR section).
  They need no fixing issue; adding one is a review item.

Known on 2026-12-04, to be entered when the lists are created:

| List | Item | Check | Allowed or fixed by |
|---|---|---|---|
| Exception | `energy_kpis.db` (every table) | All | Its own goal, deferred by ADR 0012 |
| Exception | `companies` shape (`gics_*`, `classification_origin`, `coverage_rank`, Portuguese column names) | Naming, types | The ADR 0012 `companies` reshape (not yet done) |
| Exception | `market_history`, `company_universe` (names, `date`, no foreign key, not `STRICT`) | Naming, types, foreign keys | The ADR 0012 market renames to `market_prices`, `market_cap_rankings` (not yet done) |
| Exception | Tables still created outside migrations by `src/companies/` modules and `src/financials/marts.py` | Rule 7 | ADR 0012 follow-up (`docs/STATUS.md`) |
| Exception | reach_panel `tratado` (Portuguese names, references without foreign keys) | Naming, foreign keys | Project 3 |
| Waiver | `cd_cvm` without a foreign key in `data_update_runs`, `data_update_jobs`, `company_data_status` | Foreign keys | ADR 0012, #726 note |
| Waiver | `target_id` without a foreign key in `excel_mapping_aliases`, `excel_mapping_overrides` | Foreign keys | ADR 0012, #725 note |
| Waiver | Non-plural names set by ADR 0012: `company_data_status`, `data_update_run_log`, `company_b3_classification`, `b3_classification_refresh_log`, `company_classification_curated`, `company_classification_user`, the `*_mart` tables | Naming | ADR 0012, target schema |

The check, its fixtures and the issues for each exception are #777's to create.
Here they are `scripts/diagnostics/data_contract/` (`registry.json`,
`exceptions.json`, `waivers.json`), read by
`scripts/diagnostics/check_data_contract.py` (#777).

### Glossary

One name per concept for new tables in both systems and for project 3's
renames. Names already set by ADR 0012 are kept. "reach_panel today" is the
current `tratado` name.

| Concept | Name | Analytics today | reach_panel today |
|---|---|---|---|
| CVM company code | `cd_cvm` | `cd_cvm` | none |
| CVM account code | `cd_conta` | `cd_conta` | none |
| Brazilian tax id (company or fund) | `cnpj` | `companies.cnpj` | `fundo.cnpj`, `arquivo_serie.cnpj` |
| Security ISIN | `isin` | none | `ativo.isin`, `posicao.isin` |
| B3 trading code | `ticker_b3` | `companies.ticker_b3` | none |
| Market data provider symbol | `yahoo_symbol` | `market_history.ticker` (`PETR4.SA`; kept as `ticker` by ADR 0012) | `simbolo_yahoo` |
| Asset (instrument) key | `asset_id` | none | `ativo_id` |
| Asset register table | `assets` | none | `ativo` |
| Fund key | `fund_id` | none | `fundo_id` |
| Fund table | `funds` | none | `fundo` |
| Benchmark key | `benchmark_id` | none | `benchmark_id` |
| Date of a price or quote | `trade_date` | `market_history.date` (renamed by ADR 0012) | `mercado_cotacao.data`, `benchmark_cotacao.data` |
| Date reported content refers to (filing, portfolio, indicator) | `reference_date` | `source_observations.reference_date` | `posicao.data`, `fundo_dia.data`, `data_referencia` |
| Fiscal year, period | `fiscal_year`, `period` | same | none |
| Validity window | `valid_from`, `valid_to` | none | `valido_de` / `valido_ate`, `vigente_desde` / `vigente_ate` |
| Legal name, display name | `legal_name`, `name` | `companies.legal_name` (target) | `nome_legal`, `nome` |
| Fund NAV per share | `nav_per_share` | none | `cota` |
| Fund net assets | `net_assets` | none | `pl` |
| Share of net assets | `pct_net_assets` | none | `pct_pl` |
| Position quantity, unit price, value | `quantity`, `unit_price`, `market_value` | none | `quantidade`, `preco_unitario`, `valor` |
| Issuer, counterparty, maturity | `issuer`, `counterparty`, `maturity_date` | none | `emissor`, `contraparte`, `vencimento` |
| Close, adjusted close, volume | `close`, `adjusted_close`, `volume` | same | `fechamento`, `fechamento_ajustado`, `volume` |
| Currency, exchange | `currency`, `exchange` | `source_observations.currency` | `moeda`, `bolsa` |
| GICS sub-industry | `sub_industry_code` | same | none (`ativo_classificacao` holds sector and group) |
| GICS sector, industry group | `sector_code`, `industry_group_code` | `gics_sub_industries.sector_code`, `industry_group_code` | `gics_setor_codigo`, `gics_grupo_codigo` |
| The manager's own sector list | `internal_sector_code` | none | `setor_reach_codigo` |
| Asset type, geography | `asset_type_code`, `geography` | none | `tipo_codigo`, `geografia` |
| Stored source file | `source_files`, `source_file_id` | same | `arquivo`, `arquivo_sha256` |
| SHA-256 of a file | `sha256` | `source_files.zip_sha256` | `arquivo.sha256` |
| Hash identifying a row's content | `content_hash` | `source_observations.content_hash` | `digest`, `digest_registro` |
| Data source | `source` | `market_history.source` | `fonte` |
| Retrieval time (rule 8) | `retrieved_at` | `source_files.downloaded_at` (kept) | `conhecido_em` |
| Arrival time of a received file | `received_at` | none | `arquivo.chegou_em` |
| Created, updated, calculated time | `created_at`, `updated_at`, `calculated_at` | same | `criado_em`, `atualizado_em`, `calculado_em` |
| Methodology of a calculation | `methodology` | none | `metodologia` |
| Quality status of a value | `status` | `financial_values.status` | `estado` (on facts) |
| Lifecycle state of a run, job or open item | `state` | `data_update_runs.state` | `estado` (on items), `situacao` |
| Reason for a manual change or state | `reason` | `ignored_reason` | `motivo` |

## Alternatives considered

- **Document only.** Fast, but relies on discipline; it is how the mixed naming
  and undeclared relationships appeared before ADR 0012.
- **Contract as shared code** in a third repository installed in both.
  Versioning, private install authentication and bundling into the desktop
  build cost more than two repositories justify.
- **Canonical text in reach_panel.** That repository is private and governed
  for operations; the contract also covers the desktop app's own databases.

## Consequences

- Schema work in either repository reads this record first (`AGENTS.md`
  section 1 here; the adoption record there).
- No database changes, no data moves and nothing user-visible ships with this
  record. Renames happen in project 3 (reach_panel) and in the remaining ADR 0012
  slices (Analytics).
- Known cross-system duplicates, prices and GICS, are not exceptions (rule 1 is
  a review item): project 2 decides their single owner.
- The manager's data never enters this repository, its fixtures or its CI logs;
  the reach_panel check reads SQLAlchemy metadata offline, with no connection
  or credentials.

## Delivery

| Ticket | Class |
|---|---|
| #776 this record, glossary, manifest JSON Schema | `ships:none` |
| #777 Analytics check, class registry, exceptions and waivers lists, wired into CI and `pre_pr_check.py` | `ships:none` |
| joaosantossgp/reach_panel#746 adoption record, local check, its lists | `ships:none` equivalent |
