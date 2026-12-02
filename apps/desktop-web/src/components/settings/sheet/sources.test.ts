import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import { saveDataUpdateSettings } from "@/lib/api/updateBase";
import type { DataCoverageSummary, SettingsHealthSegment } from "@/lib/bridge/types";
import { openDataPanel } from "@/lib/localDatabase/panel";

import { useHistoryRange } from "./historyRange";
import { pendingRead, segmentRead, sourceRow, SOURCES, statementsRead } from "./sources";

vi.mock("@/lib/localDatabase/panel", () => ({ openDataPanel: vi.fn() }));
vi.mock("@/lib/api/updateBase", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/updateBase")>()),
  saveDataUpdateSettings: vi.fn(async (settings: unknown) => settings),
}));

afterEach(() => vi.clearAllMocks());

const segment: SettingsHealthSegment = {
  id: "cvm_registry", name: "Companies and CVM Registry", required: true, status: "healthy",
  reason: "Registry is readable.", owner: "cvm_financials.db", provider: "CVM/B3 metadata",
  record_count: null, latest_reference: null, last_successful_update: null, last_attempted_update: null,
  dimensions: { availability: "healthy", freshness: "unknown", coverage: "deferred", integrity: "unknown", last_refresh: "unknown", source: "unknown" },
  warnings: ["late filing"], errors: [], action_route: "/settings/data",
};

const coverageOf = (summary: Partial<DataCoverageSummary>) => ({
  isLoading: false, isError: false, error: null,
  data: {
    mode: "desktop" as const,
    data: {
      generated_at: null, stale_cutoff_year: 2024, filter_counts: {}, rows: [],
      summary: { total: 10, complete: 10, partial: 0, no_financial: 0, failed: 0, stale: 0, unmapped: 0, ignored: 0, ...summary },
    },
  },
});

describe("source registry", () => {
  it.each(SOURCES.map((spec) => [spec.id, spec] as const))("%s gets the standard row and the four sections", (_id, spec) => {
    const row = sourceRow(spec, segmentRead(segment, null), { bridgeReady: true });
    expect(row.group).toBe("Data sources");
    expect(row.meta).toBe(`${spec.provider} · ${spec.cls.toLowerCase()}`);
    expect(row.sections.map((s) => s.title)).toEqual(["Source", "Status", "Settings", "Storage"]);
  });

  it("keeps missing segment values missing, never zero", () => {
    const read = segmentRead(segment, null);
    expect(read.updated).toBe("never");
    expect(Object.fromEntries(read.status.filter(([, v]) => typeof v === "string"))).toMatchObject({
      Records: "—", "Last success": "—", "Latest period": "—",
    });
    expect(read.warnings).toEqual(["late filing"]);
  });

  it("says when the app does not report a source, and passes the summary's own state through", () => {
    expect(segmentRead(null, null)).toMatchObject({ state: "Not reported by the app", tone: "idle" });
    expect(segmentRead(segment, { state: "Loading…", tone: "idle" }).state).toBe("Loading…");
  });

  it("Refresh on a CVM source opens the Data panel", () => {
    const row = sourceRow(SOURCES[0], pendingRead("x"), { bridgeReady: true });
    (row.action as ReactElement<{ onClick: () => void }>).props.onClick();
    expect(openDataPanel).toHaveBeenCalled();
  });
});

describe("CVM statements", () => {
  const base = segmentRead({ ...segment, id: "cvm_financials" }, null);

  it.each([
    [{ failed: 2, complete: 7, partial: 1 }, "10 companies: 2 failed · 1 partial", "err"],
    [{ stale: 3, complete: 7 }, "10 companies: 3 stale", "warn"],
    [{}, "All 10 companies complete", "ok"],
    [{ total: 0, complete: 0 }, "No companies in the local database yet", "idle"],
  ])("%j reads %s", (summary, state, tone) => {
    const read = statementsRead(base, coverageOf(summary), true);
    expect(read.state).toContain(state);
    expect(read.tone).toBe(tone);
  });

  it("shows a failed completeness read as a problem", () => {
    const read = statementsRead(base, { isLoading: false, isError: true, error: new Error("db locked") }, true);
    expect(read).toMatchObject({ state: "Data completeness: Could not read: db locked", tone: "err" });
  });

  it("saves a new History range as the years the next data update fetches", async () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["data-update-settings"], { mode: "desktop", settings: { start_year: 2022, end_year: 2026, include_itr: true } });
    let history: ReturnType<typeof useHistoryRange> | null = null;
    function Capture() {
      history = useHistoryRange(true);
      return null;
    }
    renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement(Capture)));
    history!.onChange("10");
    const endYear = new Date().getFullYear();
    await vi.waitFor(() =>
      expect(vi.mocked(saveDataUpdateSettings).mock.calls[0]?.[0]).toMatchObject({ start_year: endYear - 9, end_year: endYear }),
    );
  });
});
