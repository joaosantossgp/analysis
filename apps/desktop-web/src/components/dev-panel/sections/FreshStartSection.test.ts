import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import { DEV_DATA_QUERY_KEY, fetchDevDataInfo, runDevDataActions } from "@/lib/api/devPanel";
import { MOCK_DEV_DATA } from "@/lib/bridge/mock.dev";
import type { DevDataInfo, DevDataTargetInfo } from "@/lib/bridge/types.dev";

import { replacedBackups, section } from "./FreshStartSection";

function render(queryClient: QueryClient): string {
  return renderToStaticMarkup(
    createElement(QueryClientProvider, { client: queryClient }, createElement(section.Component, { closePanel: () => {} })),
  );
}

function renderWith(data: DevDataInfo): string {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  queryClient.setQueryData(DEV_DATA_QUERY_KEY, data);
  return render(queryClient);
}

/** `data` with some targets changed, e.g. `{ db: { exists: false } }`. */
function withTargets(data: DevDataInfo, changes: Partial<Record<string, Partial<DevDataTargetInfo>>>): DevDataInfo {
  return { ...data, targets: data.targets.map((item) => ({ ...item, ...changes[item.target] })) };
}

/** The opening tag of the button with this label, or null. */
function button(html: string, label: string): string | null {
  return html.match(new RegExp(`<button[^>]*>${label}<`))?.[0] ?? null;
}

const NO_BACKUPS = { db: { backup_exists: false, backup_size_bytes: null } };
const SHARED_WARNING = "Shared dev data: other worktrees that use it start empty too.";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("dev panel fresh start row", () => {
  it("is the row after the worktree row", () => {
    expect(section.order).toBe(200);
  });

  it("shows the database and downloaded file sizes with both fresh-start actions", () => {
    const html = renderWith(withTargets(MOCK_DEV_DATA.shared, NO_BACKUPS));

    expect(html).toContain('aria-label="Fresh start"');
    expect(html).toMatch(/>Database 15.2 MB<\/span> · <span[^>]*>Downloaded CVM files 2.10 GB</);
    expect(button(html, "Empty database")).not.toContain("disabled");
    expect(button(html, "\\+ downloaded files")).not.toContain("disabled");
    expect(button(html, "Restore my data")).toBeNull();
  });

  it("warns on shared dev data that other worktrees start empty too", () => {
    expect(renderWith(MOCK_DEV_DATA.shared)).toContain(SHARED_WARNING);
  });

  it("warns on isolated dev data only that the downloads are shared", () => {
    const html = renderWith(MOCK_DEV_DATA.isolated);

    expect(html).not.toContain(SHARED_WARNING);
    expect(html).toContain("Downloaded CVM files are in the shared folder");
  });

  it("offers Restore my data while any backup exists, and names the backups", () => {
    const html = renderWith(withTargets(MOCK_DEV_DATA.isolated, { input: { backup_exists: true, backup_size_bytes: 2150 * 1024 * 1024 } }));

    expect(button(html, "Restore my data")).not.toContain("disabled");
    expect(html).toMatch(/Backup: <span[^>]*>Downloaded CVM files 2.10 GB</);
  });

  it("disables an action with nothing to move, and says why", () => {
    const noDatabase = renderWith(withTargets(MOCK_DEV_DATA.shared, { db: { exists: false, size_bytes: null } }));
    expect(noDatabase).toContain(">Database none<");
    expect(button(noDatabase, "Empty database")).toContain("disabled");
    expect(button(noDatabase, "\\+ downloaded files")).toContain("disabled");

    const noFiles = renderWith(withTargets(MOCK_DEV_DATA.shared, { input: { exists: false, size_bytes: null } }));
    expect(button(noFiles, "Empty database")).not.toContain("disabled");
    expect(button(noFiles, "\\+ downloaded files")).toContain('title="There are no downloaded CVM files to move."');
  });

  it("refuses with the reason on installed-app or custom data", () => {
    const html = renderWith(MOCK_DEV_DATA.unavailable);

    expect(html).toContain("CVMANALYTICS_USE_RELEASE_DATA");
    expect(html).not.toContain("<button");
  });

  it("disables every action without the dev supervisor, and says why", () => {
    const html = renderWith({ ...MOCK_DEV_DATA.shared, supervised: false });

    expect(html).toContain("No dev supervisor");
    for (const label of ["Empty database", "\\+ downloaded files", "Restore my data"]) {
      expect(button(html, label)).toContain("disabled");
    }
  });

  it("shows a loading state before the dev data arrives", () => {
    expect(render(new QueryClient())).toContain("Reading dev data…");
  });
});

describe("backups a fresh start replaces", () => {
  it("lists the targets whose single backup slot is already taken", () => {
    const shared = MOCK_DEV_DATA.shared; // a 14.8 MB database backup exists

    expect(replacedBackups(shared, ["db"]).map((item) => item.target)).toEqual(["db"]);
    expect(replacedBackups(shared, ["db", "input"]).map((item) => item.target)).toEqual(["db"]);
    expect(replacedBackups(withTargets(shared, NO_BACKUPS), ["db", "input"])).toEqual([]);
  });
});

describe("fresh start bridge facade", () => {
  it("moves and restores the database and downloads together through the mock bridge", async () => {
    vi.stubEnv("VITE_MOCK_BRIDGE", "1");
    vi.stubGlobal("window", {});

    await runDevDataActions("backup", ["db", "input"]);
    const moved = await fetchDevDataInfo();
    expect(moved.targets.slice(0, 2).map((item) => [item.exists, item.backup_exists])).toEqual([
      [false, true],
      [false, true],
    ]);
    expect(moved.last_action).toMatchObject({ operation: "backup", targets: ["db", "input"], ok: true });

    await runDevDataActions("restore", ["db", "input"]);
    const restored = await fetchDevDataInfo();
    expect(restored.targets.slice(0, 2).map((item) => [item.exists, item.backup_exists])).toEqual([
      [true, false],
      [true, false],
    ]);
  });

  it("sends the targets in one bridge call and turns a refusal into an error", async () => {
    const refusal = { ok: false, error: "There is no Database backup." };
    const api = { ping: vi.fn(), dev_restore_data_backup: vi.fn(async () => refusal) };
    vi.stubGlobal("window", { pywebview: { api } });

    await expect(runDevDataActions("restore", ["db", "input"])).rejects.toThrow("no Database backup");
    expect(api.dev_restore_data_backup).toHaveBeenCalledWith({ targets: ["db", "input"] });
  });
});
