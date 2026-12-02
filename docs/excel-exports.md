# Excel Exports

## Scope

This document covers the financial-statement Excel exports produced by
`src/financials/excel_exporter.py` and related export entry points exposed
through the desktop bridge. Other exports exist for market history, coverage,
country KPIs, and distribution modules; they should follow the same modeling
standards where feasible, but their exact workbook structures differ.

## Active Financial Workbook

Verified implementation:

- `desktop/bridge_api/companies.py::export_company_excel` writes workbooks into
  the resolved output directory and avoids overwriting existing files.
- `src/financials/read_service.py::build_company_excel_export` prepares company
  data, period scope, mapping preset, and payload.
- `src/financials/excel_exporter.py` creates the workbook with xlsxwriter and
  re-opens full exports with openpyxl to reject Excel error strings and merged
  cells.
- Tests in `tests/test_excel_exporter.py`, `tests/test_excel_mapping.py`, and
  `tests/test_period_scope.py` cover sheet order, hidden raw sheets, no merged
  cells, formulas, period scope, and metadata.

Visible sheets in the full company workbook:

- `Model`: analyst-facing model with statement sections, KPIs, checks, and
  source/data-quality blocks.
- `README`: workbook map, conventions, and period-policy notes.

Hidden/audit sheets:

- `raw_DRE`, `raw_BPA`, `raw_BPP`, `raw_DFC` (DMPL is not persisted, so there is no DMPL sheet; #589);
- `raw_KPIs`;
- `metadata`;
- `mapping_audit`.

When imported financial evidence exists, `source_observations` and
`value_lineage` are additional hidden audit sheets. `financial_qa` is visible
when events exist, including missing inputs and excluded ambiguous accounts.
The source sheet preserves both accumulated and standalone durations, original
value text, filing version, currency/scale and source identity. The lineage
sheet distinguishes reported, calculated and unavailable cells. Refresh does
not write workbooks; every workbook comes from this on-demand export.

Audit sheet columns. Every cell is text, exactly as stored; a field a record
does not have is blank.

- `source_observations` has a fixed column list,
  `SOURCE_OBSERVATION_COLUMNS` in `src/financials/excel_exporter.py` (#725):
  `CNPJ_CIA`, `DT_REFER`, `VERSAO`, `CD_CVM`, `GRUPO_DFP`, `MOEDA`,
  `ESCALA_MOEDA`, `ORDEM_EXERC`, `DT_FIM_EXERC`, `CD_CONTA`, `DS_CONTA`,
  `VL_CONTA`, `ST_CONTA_FIXA`, `DS_CONTA_norm`, `LINE_ID_BASE`,
  `RAW_VL_CONTA`, `PERIOD_TYPE`, `STMT_TYPE_INTERNAL`, `REPORT_TYPE`,
  `SOURCE_FILE`, `COMPANY_TYPE`, `DT_INI_EXERC`, `STATEMENT_TYPE`, `UNIT`,
  `observation_id`, `imported_at`. This is the order an import stores when the
  first CSV it reads is a balance-sheet file, which is the usual case. Before
  #725 the columns followed the stored order, so an import whose first CSV was
  a DRE or DFC file put `DT_INI_EXERC` after `ORDEM_EXERC`. A field outside
  the list (records of older imports) follows it, in first-seen order.
- `financial_qa` and `value_lineage` take their columns from the records, in
  first-seen field order; `financial_qa` lists source observation ids in
  `source_ids`.

With the Python dev flag `CVMANALYTICS_DEV_NEW_FINANCIAL_TABLES=1` (source runs
only), every workbook is built from the [ADR 0012](decisions/0012-financial-database-redesign.md)
tables through the same read layer, with the same sheets, columns and values
(#725). `scripts/diagnostics/compare_financial_reads.py` builds each company's
workbooks with the flag off and on and compares them cell by cell, except the
export time.

Single-statement scoped exports contain the relevant raw sheet plus metadata.
They also include available source/lineage and QA evidence. Metadata marks
legacy source evidence as unavailable rather than implying a clean QA result.

Export year discovery includes local source and QA evidence even when no
complete financial period exists. Named scopes retain their selected annual
window and include newer partial evidence; with no complete periods, they use
the last N evidence years. Full history includes all evidence years. The scope
label identifies added partial years; coverage/readiness is unchanged.

When a complete-period scope exists, the full company's analytical raw sheets,
KPIs and `Model` retain that scope. Additional partial years appear in the
QA/source/lineage audit, without expanding the model's required input years.
Metadata lists analytical years and evidence years separately. Legacy partial
periods without source evidence remain unknown; discovery does not fabricate
source records. Single-statement exports can include the partial raw periods.

When no complete-period scope exists, or its required analytical inputs are
unresolved, an export with partial evidence contains a visible `README` headed
**Financial evidence only**, available raw statements and audit sheets. It omits
`Model` and explains the unresolved input. Invalid mapping definitions still
block export. Adding later partial evidence never removes an already usable
historical `Model`.

## Required Standards

Financial workbooks must preserve these standards:

- no merged cells;
- use Center Across Selection if a visual header span is needed;
- clear separation between inputs/source-linked values, calculations, and
  outputs;
- formulas trace back to raw sheets or explicitly calculated rows;
- standardized dates, units, currencies, and scale;
- historical and projected periods separated; current financial exports do not
  implement forecast periods unless explicitly added and documented;
- clear hierarchy and subtotals;
- balance sheet, cash flow, net income, debt, and source/data-quality checks;
- negatives shown in parentheses;
- zeros shown as `-`;
- generated files must open without Excel repair.

The current financial exporter implements no-merge validation, linked/calculated
formatting conventions, hidden raw sheets, README/metadata, and check blocks.
Manual Excel-open validation is still required before a release.

## Period And Data Semantics

Financial statement exports must distinguish:

- annual DFP periods from quarterly ITR periods;
- consolidated vs individual report type;
- reported source rows from standardized model labels;
- unavailable source lines from actual zero values;
- CVM-reported values from CVMAnalytics-calculated KPIs/checks;
- official CVM statement values from external market data.

DRE `3.99` per-share values remain BRL/share for REAL filings and display decimal
precision on raw sheets. They are not scaled as BRL thousands or derived by
subtracting accumulated EPS. Unavailable analytical values remain blank; the
QA and source audit sheets explain the exclusion. These raw analytical sheets
contain selected/derived periods; `source_observations` contains the published
observations before period selection.

The current model period scope supports selected export scopes such as recent
history and full history through the bridge/API layer. The workbook README and
metadata include the selected scope label.

## Validation

Use the narrowest relevant validation:

```powershell
pytest tests/test_excel_exporter.py -q
pytest tests/test_excel_mapping.py -q
pytest tests/test_period_scope.py -q
pytest tests/test_financial_reads_new_tables.py -q  # workbooks equal with the dev flag off and on
```

For release candidates, also validate:

- export from the packaged app;
- open the generated `.xlsx` in Excel without repair prompts;
- inspect formulas and hidden raw sheets;
- verify no merged cells;
- verify negative/zero formats;
- verify data-quality/check rows for the selected company.

## Known Gaps

- Source inspection and unit tests do not prove Microsoft Excel will open every
  generated workbook on every user machine.
- Non-financial exports have their own workbook structures and should be
  audited separately before claiming full compliance with the financial model
  standard.
- Forecast/projected-period modeling is not documented as implemented in the
  active financial exporter.

## Coverage Universe Excel Export

The coverage universe export produces a comprehensive, audit-grade workbook with 7 sheets:

- **Summary**: High-level universe parameters, company counts, and overall capacity metrics.
- **Priorities**: The priority list of all companies in the universe, including their score, owner, score status, and any missing data flags. Blocked scores are exported as the string `"Blocked"` (never `0.0`), and partial scores as `"Partial"`. Missing numbers are exported as `"-"`.
- **Priority Factors**: Granular breakdown mapping each company against every priority scoring factor (raw value, weight, contribution, and missing flags).
- **Work Queue**: Active data-quality, checklist, and owner assignment tasks.
- **Capacity**: Tier load breakdown, hours by analyst owner, and scenario assumptions.
- **Decision History**: Audit trail of analyst assignments, score overrides, and manager decisions.
- **Methodology**: Documentation of prioritization scoring rules, weights, capacity multipliers, and caveats.

All sheets are generated with autofilters, frozen top rows, and no merged cells, ensuring they are fully database-compatible and readable by external analysis scripts.

