import type { ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/Button";
import { Select } from "@/components/ui/Select";
import { fetchB3ClassificationStatus, refreshB3Classification } from "@/lib/api/b3Classification";
import { fetchDataCoverage } from "@/lib/api/dataCoverage";
import { fetchStorageInventory } from "@/lib/api/storageInventory";
import { fetchMarketCapSnapshot, fetchMarketCapStatus } from "@/lib/api/updateBase";
import type {
  B3RefreshStatus,
  MarketCapStatus,
  SettingsHealthDimensionStatus,
  SettingsHealthSegment,
  SettingsHealthSummary,
} from "@/lib/bridge/types";
import { openDataPanel } from "@/lib/localDatabase/panel";
import { DataCoveragePage } from "@/routes/DataCoveragePage";

import { Dot, Facts, Issues, Muted } from "./atoms";
import { HISTORY_RANGE_OPTIONS, useHistoryRange, type HistoryRange } from "./historyRange";
import {
  errorText,
  formatAge,
  formatBytes,
  formatCount,
  formatDate,
  queryState,
  secondsSince,
  toneOf,
  type SettingRow,
  type Tone,
} from "./model";

/** GLOSSARY "Source class". */
export type SourceClass = "Official" | "External" | "Unofficial" | "Manual import";
type Refresh = "data-update" | "button" | "import";

/** One data source. Connecting a new source = one entry here plus its status read. */
export type SourceSpec = {
  id: string;
  label: string;
  provider: string;
  cls: SourceClass;
  /** Where the app uses it. */
  feeds: string;
  refresh: Refresh;
  /** The settings health segment that reports it. */
  segment?: string;
  /** The storage-inventory segment its files are measured under. */
  storage?: string;
  help: string;
};

// Display order. Class per AGENTS.md section 4: never mix classes without a label.
export const SOURCES: SourceSpec[] = [
  {
    id: "cvm_registry",
    label: "CVM company registry",
    provider: "CVM",
    cls: "Official",
    feeds: "Company directory",
    refresh: "data-update",
    segment: "cvm_registry",
    storage: "cvm_financials",
    help: "Registered companies, tickers and listing status, as published by CVM.",
  },
  {
    id: "cvm_financials",
    label: "CVM statements",
    provider: "CVM",
    cls: "Official",
    feeds: "Statements, models and exports",
    refresh: "data-update",
    segment: "cvm_financials",
    storage: "cvm_financials",
    help: "DFP and ITR filings in the local database. Companies missing, incomplete, stale or failed are listed below and can be retried.",
  },
  {
    id: "b3_sectors",
    label: "B3 sectors",
    provider: "B3",
    cls: "Official",
    feeds: "Sector filters and company pages (source metadata, not GICS)",
    refresh: "button",
    help: "Setor, subsetor and segmento as published by B3 for local companies. Source metadata only, never the GICS classification. Fetched only when you refresh.",
  },
  {
    id: "market_caps",
    label: "Market caps",
    provider: "Yahoo Finance",
    cls: "Unofficial",
    feeds: "Market-cap columns and sorting",
    refresh: "button",
    segment: "market_data",
    storage: "market_data",
    help: "Unofficial external market capitalizations. Never part of CVM statements; companies without one stay empty, never zero. Fetched only when you click.",
  },
];

const REFRESH_LABEL: Record<Refresh, string> = {
  "data-update": "With the data update (Data panel)",
  button: "From this row",
  import: "You import files",
};

/** A source's status mapped onto the standard row and Status section. */
export type SourceRead = {
  state: string;
  tone: Tone;
  updated: string;
  status: [string, ReactNode][];
  errors: string[];
  warnings: string[];
};

export function pendingRead(state: string, tone: Tone = "idle"): SourceRead {
  return { state, tone, updated: "—", status: [], errors: [], warnings: [] };
}

/** The standard read of a source reported by a settings health segment. */
export function segmentRead(
  segment: SettingsHealthSegment | null,
  summaryRead: { state: string; tone: Tone } | null,
): SourceRead {
  if (summaryRead) return pendingRead(summaryRead.state, summaryRead.tone);
  if (!segment) return pendingRead("Not reported by the app");
  return {
    state: segment.reason,
    tone: toneOf(segment.status),
    updated: formatAge(secondsSince(segment.last_successful_update)),
    status: [
      ["Reported", segment.reason],
      ["Last success", formatDate(segment.last_successful_update)],
      ["Last attempt", formatDate(segment.last_attempted_update)],
      ["Records", formatCount(segment.record_count)],
      ["Latest period", segment.latest_reference ? formatPeriod(segment.latest_reference) : "—"],
      ["Checks", <Checks key="checks" dims={segment.dimensions} />],
    ],
    errors: segment.errors,
    warnings: segment.warnings,
  };
}

/** One source → the standard row: Source, Status, Settings, Storage, then its own view. */
export function sourceRow(
  spec: SourceSpec,
  read: SourceRead,
  extras: { action?: ReactNode; settings?: ReactNode; view?: SettingRow["view"]; bridgeReady: boolean },
): SettingRow {
  return {
    id: spec.id,
    group: "Data sources",
    label: spec.label,
    meta: `${spec.provider} · ${spec.cls.toLowerCase()}`,
    help: spec.help,
    state: read.state,
    tone: read.tone,
    updated: read.updated,
    action:
      spec.refresh === "data-update" ? (
        <Button size="xs" variant="secondary" title="Opens the Data panel, where data updates run" onClick={openDataPanel}>
          Refresh
        </Button>
      ) : (
        extras.action
      ),
    sections: [
      {
        title: "Source",
        body: <Facts items={[["Provider", spec.provider], ["Class", spec.cls], ["Refresh", REFRESH_LABEL[spec.refresh]], ["Feeds", spec.feeds]]} />,
      },
      {
        title: "Status",
        body: (
          <>
            {read.status.length ? <Facts items={read.status} /> : <Muted>{read.state}</Muted>}
            <Issues errors={read.errors} warnings={read.warnings} />
          </>
        ),
      },
      { title: "Settings", body: extras.settings ?? <Muted>Nothing to set for this source.</Muted> },
      { title: "Storage", body: <SourceStorage segmentId={spec.storage} bridgeReady={extras.bridgeReady} /> },
    ],
    view: extras.view,
  };
}

export function useSourceRows({
  summary,
  summaryRead,
  bridgeReady,
}: {
  summary: SettingsHealthSummary | null;
  summaryRead: { state: string; tone: Tone } | null;
  bridgeReady: boolean;
}): SettingRow[] {
  const queryClient = useQueryClient();
  const coverage = useQuery({ queryKey: ["data-coverage"], queryFn: fetchDataCoverage, enabled: bridgeReady, staleTime: 30_000 });
  const b3 = useQuery({ queryKey: ["b3-classification-status"], queryFn: fetchB3ClassificationStatus, enabled: bridgeReady });
  const b3Refresh = useMutation({
    mutationFn: refreshB3Classification,
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["b3-classification-status"] });
      void queryClient.invalidateQueries({ queryKey: ["company-info"] });
    },
  });
  const caps = useQuery({ queryKey: ["market-cap-status"], queryFn: fetchMarketCapStatus, enabled: bridgeReady, refetchOnWindowFocus: false });
  const capsFetch = useMutation({
    mutationFn: fetchMarketCapSnapshot,
    onSettled: () => {
      void queryClient.invalidateQueries({ queryKey: ["market-cap-status"] });
      void queryClient.invalidateQueries({ queryKey: ["companies"] });
    },
  });
  const segmentOf = (id?: string) => (id ? summary?.segments.find((s) => s.id === id) ?? null : null);

  return SOURCES.map((spec) => {
    const base = segmentRead(segmentOf(spec.segment), summaryRead);
    if (spec.id === "cvm_financials") {
      return sourceRow(spec, statementsRead(base, coverage, bridgeReady), {
        bridgeReady,
        settings: <HistoryRangeSetting bridgeReady={bridgeReady} />,
        view: { label: "Companies by data completeness", render: () => <DataCoveragePage /> },
      });
    }
    if (spec.id === "b3_sectors") {
      return sourceRow(spec, b3Read(b3, bridgeReady, b3Refresh.error ? errorText(b3Refresh.error) : null), {
        bridgeReady,
        action: <RunButton label="Refresh" running={b3Refresh.isPending} disabled={!b3.data} onClick={() => b3Refresh.mutate()} />,
      });
    }
    if (spec.id === "market_caps") {
      return sourceRow(spec, capsRead(caps, bridgeReady, capsFetch.error ? errorText(capsFetch.error) : null), {
        bridgeReady,
        action: <RunButton label="Fetch" running={capsFetch.isPending} disabled={!caps.data} onClick={() => capsFetch.mutate()} />,
      });
    }
    return sourceRow(spec, base, { bridgeReady });
  });
}

function RunButton({ label, running, disabled, onClick }: { label: string; running: boolean; disabled: boolean; onClick: () => void }) {
  return (
    <Button size="xs" variant="secondary" disabled={disabled || running} loading={running} onClick={onClick}>
      {label}
    </Button>
  );
}

type Read<T> = { isLoading: boolean; isError: boolean; error: unknown; data?: T };

/** B3 sectors: the last refresh run, mapped onto the standard read. */
export function b3Read(query: Read<B3RefreshStatus | null>, bridgeReady: boolean, refreshError: string | null): SourceRead {
  const pending = queryState(query, bridgeReady);
  if (pending) return pendingRead(pending.state, pending.tone);
  const status = query.data!;
  const run = status.last_run;
  const runErrors = run?.errors ? (Array.isArray(run.errors) ? run.errors : [run.errors]) : [];
  return {
    state: refreshError
      ? `Refresh failed: ${refreshError}`
      : !run
        ? "Never refreshed. Company pages show no B3 sector until you refresh."
        : run.failed
          ? `${formatCount(run.failed)} of ${formatCount(run.requested)} failed in the last refresh`
          : status.stale
            ? `Older than ${status.stale_after_days} days`
            : `${formatCount(status.stored_companies)} companies with B3 sectors`,
    tone: refreshError ? "err" : !run ? "idle" : run.failed || status.stale ? "warn" : "ok",
    updated: formatAge(secondsSince(run?.finished_at)),
    status: [
      ["Last refresh", formatDate(run?.finished_at)],
      ["Requested", formatCount(run?.requested)],
      ["Succeeded", formatCount(run?.succeeded)],
      ["Not listed", formatCount(run?.not_listed)],
      ["Failed", formatCount(run?.failed)],
      ["Stored", `${formatCount(status.stored_companies)} companies`],
      ["Stale after", `${status.stale_after_days} days`],
    ],
    errors: refreshError ? [refreshError, ...runErrors] : runErrors,
    warnings: [],
  };
}

/** Market caps: the stored snapshot, mapped onto the standard read. Missing companies stay empty. */
export function capsRead(query: Read<MarketCapStatus | null>, bridgeReady: boolean, fetchError: string | null): SourceRead {
  const pending = queryState(query, bridgeReady);
  if (pending) return pendingRead(pending.state, pending.tone);
  const caps = query.data!;
  const errors = [...(fetchError ? [fetchError] : []), ...(caps.error ? [caps.error] : [])];
  if (!caps.available) {
    return {
      ...pendingRead(fetchError ? `Fetch failed: ${fetchError}` : "Not fetched. Market-cap columns stay empty until you fetch.", fetchError ? "err" : "idle"),
      updated: "never",
      errors,
      warnings: caps.warnings,
    };
  }
  return {
    state: fetchError
      ? `Fetch failed: ${fetchError}`
      : `${formatCount(caps.row_count)} ${caps.row_count === 1 ? "company" : "companies"} · as of ${caps.as_of_date ?? "unknown date"}`,
    tone: fetchError ? "err" : caps.error || caps.warnings.length ? "warn" : "ok",
    updated: formatAge(secondsSince(caps.downloaded_at)),
    status: [
      ["As of", caps.as_of_date ?? "—"],
      ["Downloaded", formatDate(caps.downloaded_at)],
      ["Companies", formatCount(caps.row_count)],
      ["Mapped", formatCount(caps.mapped_count)],
      ["Not mapped", formatCount(caps.unmapped_count)],
      ["Method", caps.method ?? "—"],
    ],
    errors,
    warnings: caps.warnings,
  };
}

/** CVM statements: the row states data completeness gaps; the health segment stays in Status. */
export function statementsRead(
  base: SourceRead,
  coverage: { isLoading: boolean; isError: boolean; error: unknown; data?: Awaited<ReturnType<typeof fetchDataCoverage>> },
  bridgeReady: boolean,
): SourceRead {
  const pending = queryState(coverage, bridgeReady);
  if (pending) return { ...base, ...pending, state: pending.tone === "err" ? `Data completeness: ${pending.state}` : pending.state };
  const cov = coverage.data?.data?.summary;
  if (!cov || cov.total === 0) {
    return { ...base, state: "No companies in the local database yet. Start a data update from the Data panel.", tone: "idle" };
  }
  const gaps = [
    cov.failed ? `${formatCount(cov.failed)} failed` : "",
    cov.stale ? `${formatCount(cov.stale)} stale` : "",
    cov.partial ? `${formatCount(cov.partial)} partial` : "",
    cov.no_financial ? `${formatCount(cov.no_financial)} without statements` : "",
  ].filter(Boolean);
  return {
    ...base,
    state: gaps.length ? `${formatCount(cov.total)} companies: ${gaps.join(" · ")}` : `All ${formatCount(cov.total)} companies complete`,
    tone: cov.failed ? "err" : gaps.length ? "warn" : "ok",
    status: [["Complete", `${formatCount(cov.complete)} of ${formatCount(cov.total)} companies`], ...base.status],
  };
}

function HistoryRangeSetting({ bridgeReady }: { bridgeReady: boolean }) {
  const history = useHistoryRange(bridgeReady);
  if (history.read) return <Muted>History range: {history.read.state}</Muted>;
  if (!history.settings || !history.current) return <Muted>History range not reported.</Muted>;
  return (
    <div className="space-y-1.5">
      <label className="block" style={{ color: "var(--color-text-tertiary)" }}>
        History range
        <Select
          block={false}
          aria-label="History range"
          value={history.current}
          disabled={history.saving}
          onChange={(event) => history.onChange(event.target.value as HistoryRange)}
          style={{ display: "block", marginTop: 4, fontSize: "var(--text-sm)", padding: "3px 8px" }}
        >
          {history.current === "custom" ? (
            <option value="custom" disabled>
              Custom ({history.settings.start_year}–{history.settings.end_year})
            </option>
          ) : null}
          {HISTORY_RANGE_OPTIONS.map((option) => (
            <option key={option.value} value={option.value}>{option.label}</option>
          ))}
        </Select>
      </label>
      <Muted>
        Fiscal years {history.settings.start_year}–{history.settings.end_year}. Applies to the next data update.
        {history.saving ? " Saving…" : history.saved ? " Saved." : ""}
      </Muted>
      {history.error ? <p style={{ color: "var(--color-state-err)" }}>Could not save: {history.error}</p> : null}
    </div>
  );
}

function SourceStorage({ segmentId, bridgeReady }: { segmentId?: string; bridgeReady: boolean }) {
  const inventory = useQuery({
    queryKey: ["storage-inventory"],
    queryFn: fetchStorageInventory,
    enabled: bridgeReady && Boolean(segmentId),
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });
  if (!segmentId) return <Muted>Not measured separately.</Muted>;
  const pending = queryState(inventory, bridgeReady);
  if (pending) return <Muted>{pending.state}</Muted>;
  const data = inventory.data?.inventory;
  if (!data?.scanned_at) return <Muted>Not measured yet. Rescan under App · Storage.</Muted>;
  const segment = data.segments.find((s) => s.id === segmentId);
  if (!segment) return <Muted>Not measured separately.</Muted>;
  return (
    <Facts
      items={[
        ["Size", formatBytes(segment.logical_bytes)],
        ["Files", formatCount(segment.file_count)],
        ["Measured as", segment.label],
        ["Measured", formatAge(data.scan_age_seconds)],
      ]}
    />
  );
}

function Checks({ dims }: { dims: Record<string, SettingsHealthDimensionStatus> }) {
  return (
    <span className="inline-flex items-center gap-1">
      {Object.entries(dims).map(([name, status]) => (
        <Dot key={name} tone={status === "deferred" ? "idle" : toneOf(status)} title={`${name.replace("_", " ")}: ${status}`} />
      ))}
    </span>
  );
}

/** latest_reference is a year ("2025"), a date or a timestamp, depending on the segment. */
function formatPeriod(value: string): string {
  return /^\d{4}(-\d{2}(-\d{2})?)?$/.test(value) ? value : formatDate(value);
}
