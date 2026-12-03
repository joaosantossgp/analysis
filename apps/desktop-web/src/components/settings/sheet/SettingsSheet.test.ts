import { createElement, type ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import { saveUpdateChannel, triggerCheckUpdate, UPDATE_CHECK_KEY } from "@/lib/api/appStatus";
import { LOCAL_DATABASE_STATE_KEY } from "@/lib/api/localDatabase";
import { startStorageInventoryScan } from "@/lib/api/storageInventory";
import { MOCK_LOCAL_DATABASE_STATES } from "@/lib/bridge/mockLocalDatabase";
import { MOCK_UPDATE_CHECKS } from "@/lib/bridge/mock.status";
import type { LocalDatabaseUpgrade } from "@/lib/bridge/types.localDatabase";
import type { SettingsHealthSummary, StorageInventory } from "@/lib/bridge/types";

import {
  diagnosticsRow,
  LegacyDatabaseBackup,
  storageRow,
  updatesRow,
  useAppRows,
  type StorageInput,
  type UpdatesInput,
} from "./appRows";
import type { SettingRow } from "./model";
import { SettingsSheet } from "./SettingsSheet";

vi.mock("@/lib/api/appStatus", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/appStatus")>()),
  saveUpdateChannel: vi.fn(async (channel: string) => channel),
  triggerCheckUpdate: vi.fn(async () => ({ available: false, status: "up_to_date" })),
}));
vi.mock("@/lib/api/storageInventory", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api/storageInventory")>()),
  startStorageInventoryScan: vi.fn(async () => ({ started: true, scan_status: { status: "running" } })),
}));

afterEach(() => vi.clearAllMocks());

const runtime: SettingsHealthSummary["runtime"] = {
  version: "0.30.0", runtime_mode: "vite", bridge_status: "ready", frozen: true,
  desktop_shell: "pywebview/WebView2", local_first: true, write_mode: "read-write",
};
const summary: SettingsHealthSummary = {
  generated_at: "2026-01-01T00:00:00Z",
  overall_status: "healthy",
  summary: { title: "Local data", message: "ok" },
  segments: [], active_jobs: [], warnings: [], errors: [], provenance: [],
  storage: { logs: { kind: "logs", path: "C:/data/logs", exists: true, is_file: false, is_dir: true } },
  runtime,
};

function inventory(overrides: Partial<StorageInventory> = {}): StorageInventory {
  return {
    contract_version: 1, status: "healthy", generated_at: "2026-01-01T00:00:00Z", scanned_at: "2026-01-01T00:00:00Z",
    is_cached: true, is_stale: false, scan_age_seconds: 7200, scan_status: { status: "succeeded" },
    logical_bytes_total: 2 * 1024 ** 3, file_count: 10, directory_count: 2, skipped_count: 0,
    roots: [], excluded_roots: [], categories: [], segments: [], databases: [], largest_items: [],
    volumes: [{ id: "C:", path: "C:/", free_bytes: 50 * 1024 ** 3, status: "healthy" }],
    growth: { available: false }, warnings: [], errors: [], measurement_notes: [],
    ...overrides,
  };
}

const updates = (input: Partial<UpdatesInput>) =>
  updatesRow({ read: null, channel: "releases", check: null, runtime, busy: false, error: null, onChannel: () => {}, onCheck: () => {}, ...input });
const storage = (input: Partial<StorageInput>) =>
  storageRow({ read: null, inventory: inventory(), paths: [], desktop: true, scanning: false, scanError: null, onRescan: () => {}, ...input });

describe("Settings sheet", () => {
  const row = (id: string, tone: SettingRow["tone"]): SettingRow => ({
    id, group: "App", label: id, meta: "meta", help: `help of ${id}`, state: `state of ${id}`, tone, updated: "never",
    sections: [{ title: `section of ${id}`, body: null }],
  });

  it("shows every row, counts the ones that need attention, and opens only the routed fold", () => {
    const html = renderToStaticMarkup(
      createElement(SettingsSheet, { rows: [row("a", "ok"), row("b", "warn"), row("c", "err")], openId: "b", onToggle: () => {} }),
    );
    expect(html).toContain("2 items need attention");
    for (const id of ["a", "b", "c"]) expect(html).toContain(`state of ${id}`);
    expect(html).toContain("help of b");
    expect(html).toContain("section of b");
    expect(html).not.toContain("help of a");
    expect(html).not.toContain("help of c");
  });

  it("leaves a group with no rows out", () => {
    const html = renderToStaticMarkup(createElement(SettingsSheet, { rows: [row("a", "ok")], openId: null, onToggle: () => {} }));
    expect(html).toContain("Everything current");
    expect(html).not.toContain('aria-label="Data sources"');
    expect(html).toContain('aria-label="App"');
  });
});

describe("App updates row", () => {
  it.each([
    [{ read: { state: "Loading…", tone: "idle" as const } }, "Loading…", "idle"],
    [{ check: null }, "v0.30.0 · not checked yet", "idle"],
    [{ check: MOCK_UPDATE_CHECKS.releases }, "up to date", "ok"],
    [{ check: MOCK_UPDATE_CHECKS.prereleases }, "available", "info"],
    [{ check: MOCK_UPDATE_CHECKS.offline }, "Update check failed", "warn"],
    [{ error: "Could not save the channel: denied" }, "Could not save the channel: denied", "err"],
  ])("%j reads %s", (input, state, tone) => {
    const result = updates(input);
    expect(result.state).toContain(state);
    expect(result.tone).toBe(tone);
  });

  it("offers no channel or check in dev mode, where Git owns the version", () => {
    const result = updates({ check: { available: false, status: "managed_by_git" } });
    expect(result.control).toBeUndefined();
    expect(result.action).toBeUndefined();
  });
});

describe("Storage row", () => {
  it.each([
    [{ inventory: inventory({ scanned_at: null }) }, "Not measured yet", "idle", "never"],
    [{}, "2.00 GiB of local data · 50.0 GiB free on disk", "ok", "2 h ago"],
    [{ inventory: inventory({ volumes: [{ id: "C:", path: "C:/", free_bytes: 1, status: "critical" }] }) }, "free on disk", "err", "2 h ago"],
    [{ inventory: inventory({ scan_status: { status: "failed", error: "locked file" } }) }, "last scan failed (locked file)", "warn", "2 h ago"],
    [{ scanError: "bridge down" }, "Could not start the scan: bridge down", "err", "2 h ago"],
  ])("%j reads %s", (input, state, tone, updated) => {
    const result = storage(input);
    expect(result.state).toContain(state);
    expect(result.tone).toBe(tone);
    expect(result.updated).toBe(updated);
  });

  it("lists every database with its size and WAL", () => {
    const result = storage({
      inventory: inventory({
        databases: [{
          id: "cvm", label: "CVM financials", path: "C:/db/cvm.db", segment_id: "cvm_financials", segment_label: "CVM",
          exists: true, readable: true, logical_bytes: 1024 ** 3, wal_bytes: 2048, shm_bytes: 0, journal_bytes: 0, warnings: [],
        }],
      }),
    });
    const html = renderToStaticMarkup(createElement("div", null, result.sections.find((s) => s.title === "Databases")?.body));
    expect(html).toContain("CVM financials");
    expect(html).toContain("1.00 GiB · WAL 2.00 KiB");
  });
});

describe("Old database backup (legacy upgrade)", () => {
  const backup = {
    path: "C:/data/db/cvm_financials.legacy-20261203T120000Z.db", exists: true, bytes: 5 * 1024 ** 3,
    converted_at: "2026-12-03T12:00:00+00:00", deletable: false,
  };
  function renderBackup(upgrade: LocalDatabaseUpgrade | undefined) {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(LOCAL_DATABASE_STATE_KEY, { ...MOCK_LOCAL_DATABASE_STATES.empty, upgrade });
    return renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement(LegacyDatabaseBackup)));
  }

  it("renders nothing without an upgrade or a backup", () => {
    expect(renderBackup(undefined)).toBe("");
    expect(renderBackup({ required: false, backup: null })).toBe("");
  });

  it("offers the upgrade for a legacy database", () => {
    expect(renderBackup({ required: true, backup: null })).toContain("Upgrade database");
  });

  it("keeps the backup until a data update brings its companies back, then offers its deletion", () => {
    const kept = renderBackup({ required: false, backup });
    expect(kept).toContain("cvm_financials.legacy-20261203T120000Z.db");
    expect(kept).toContain("5.00 GiB");
    expect(kept).toContain("until a data update brings back every company it holds");
    expect(kept).not.toContain("Delete backup");
    expect(renderBackup({ required: false, backup: { ...backup, deletable: true } })).toContain("Delete backup…");
  });

  it("reports a missing backup file", () => {
    const html = renderBackup({ required: false, backup: { ...backup, exists: false, bytes: null } });
    expect(html).toContain("The backup file is missing");
    expect(html).not.toContain("Delete backup");
  });
});

describe("Diagnostics row", () => {
  const issue = { segment_id: "sin", severity: "warning", message: "late" };
  it.each([
    [summary, "0 errors · 0 warnings", "ok"],
    [{ ...summary, warnings: [issue] }, "1 warning", "warn"],
    [{ ...summary, errors: [{ ...issue, severity: "error" }] }, "1 error", "err"],
    [{ ...summary, runtime: { ...runtime, write_mode: "read-only" } }, "read-only", "warn"],
  ])("reads %#", (input, state, tone) => {
    const result = diagnosticsRow({ read: null, summary: input, paths: [] });
    expect(result.state).toContain(state);
    expect(result.tone).toBe(tone);
  });
});

describe("Diagnostics probes", () => {
  it("names the runtime probes and the recent log tail", () => {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["app-status"], {
      diagnostics: {
        ok: false, dotnet_status: "ok", webview2_version: null, pythonnet_status: "ok", sqlite_status: "ok",
        errors: ["WebView2 runtime missing"], warnings: [],
      },
      recent: [{ source: "app", severity: "error", timestamp: null, message: "Bridge call timed out" }],
    });
    const probes = diagnosticsRow({ read: null, summary, paths: [] }).sections.find((s) => s.title === "Probes")!.body;
    const html = renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement("div", null, probes)));
    expect(html).toContain("not detected");
    expect(html).toContain("WebView2 runtime missing");
    expect(html).toContain("Bridge call timed out");
  });
});

describe("App rows actions", () => {
  function captureRows(): SettingRow[] {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    client.setQueryData(["update-channel"], { mode: "desktop", channel: "releases" });
    client.setQueryData(UPDATE_CHECK_KEY, MOCK_UPDATE_CHECKS.releases);
    client.setQueryData(["storage-inventory"], { mode: "desktop", inventory: inventory() });
    let rows: SettingRow[] = [];
    function Capture() {
      rows = useAppRows({ summary, summaryRead: null, bridgeReady: true });
      return null;
    }
    renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement(Capture)));
    return rows;
  }

  it("Check now, the channel select and Rescan call their facades", async () => {
    const rows = captureRows();
    const byId = (id: string) => rows.find((row) => row.id === id)!;

    (byId("app-updates").action as ReactElement<{ onClick: () => void }>).props.onClick();
    (byId("app-updates").control as ReactElement<{ onChange: (e: { target: { value: string } }) => void }>).props.onChange({
      target: { value: "prereleases" },
    });
    (byId("storage").action as ReactElement<{ onClick: () => void }>).props.onClick();

    await vi.waitFor(() => {
      expect(triggerCheckUpdate).toHaveBeenCalledWith({ force: true });
      expect(vi.mocked(saveUpdateChannel).mock.calls[0]?.[0]).toBe("prereleases");
      expect(startStorageInventoryScan).toHaveBeenCalled();
    });
  });
});
