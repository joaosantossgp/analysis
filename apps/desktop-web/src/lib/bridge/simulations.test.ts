import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { fetchStoredUpdateCheck, triggerApplyUpdate, triggerCheckUpdate } from "@/lib/api/appStatus";
import { fetchLocalDatabaseState } from "@/lib/api/localDatabase";
import { startDataUpdate } from "@/lib/api/updateBase";
import { showsHomeHero } from "@/lib/localDatabase/runStatus";

import { MOCK_LOCAL_DATABASE_STATES } from "./mockLocalDatabase";
import { MOCK_UPDATE_CHECKS } from "./mock.status";
import { activeSimulations, setSimulation, SIMULATIONS, subscribeSimulations } from "./simulations";
import type { LocalDatabaseState } from "./types.localDatabase";

const REAL_STATE: LocalDatabaseState = MOCK_LOCAL_DATABASE_STATES.current;
const REAL_CHECK = MOCK_UPDATE_CHECKS.releases;

type Api = Record<string, ReturnType<typeof vi.fn>>;

/** A desktop bridge whose methods answer with "real" data, to tell them from simulated answers. */
function installDesktopBridge(): Api {
  const api: Api = {
    ping: vi.fn(async () => ({ ok: true })),
    get_local_database_state: vi.fn(async () => REAL_STATE),
    start_data_update: vi.fn(async () => ({ status: "accepted", job_id: "real-job" })),
    check_update: vi.fn(async () => REAL_CHECK),
    apply_update: vi.fn(async () => ({ started: true })),
    snooze_update: vi.fn(async () => ({ ok: true })),
    refresh_news_sources: vi.fn(async () => ({ status: "running" })),
  };
  const testWindow = Object.assign(new EventTarget(), { pywebview: { api }, setInterval, clearInterval, setTimeout, clearTimeout });
  vi.stubGlobal("window", testWindow);
  // The browser's flag lives on Navigator.prototype; the Offline simulation shadows it.
  vi.stubGlobal("navigator", Object.create({ onLine: true }));
  return api;
}

let api: Api;

beforeEach(() => {
  api = installDesktopBridge();
});

afterEach(() => {
  for (const simulation of SIMULATIONS) setSimulation(simulation.id, false);
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe("state simulations at the bridge adapter", () => {
  it("lets every call reach the bridge while no simulation is on", async () => {
    await expect(fetchLocalDatabaseState()).resolves.toEqual(REAL_STATE);
    await expect(fetchStoredUpdateCheck()).resolves.toEqual(REAL_CHECK);
    expect(api.get_local_database_state).toHaveBeenCalledTimes(1);
    expect(api.check_update).toHaveBeenCalledTimes(1);
  });

  it("starts with every simulation off, so an app restart clears them", async () => {
    setSimulation("offline", true);
    vi.resetModules();

    const fresh = await import("./simulations");
    expect(fresh.activeSimulations()).toEqual([]);
  });

  it("tells subscribers when a simulation turns on or off", () => {
    const listener = vi.fn();
    const unsubscribe = subscribeSimulations(listener);

    setSimulation("stale", true);
    expect(activeSimulations()).toEqual(["stale"]);
    setSimulation("stale", false);
    unsubscribe();
    setSimulation("stale", true);

    expect(listener).toHaveBeenCalledTimes(2);
  });

  it("Offline: the browser reads offline and external sources fail without reaching the bridge", async () => {
    const onOffline = vi.fn();
    window.addEventListener("offline", onOffline);

    setSimulation("offline", true);

    expect(navigator.onLine).toBe(false);
    expect(onOffline).toHaveBeenCalledTimes(1);
    await expect(triggerCheckUpdate({ force: true })).rejects.toThrow(/Simulated offline/);
    await expect(startDataUpdate({ mode: "missing" })).rejects.toThrow(/Simulated offline/);
    expect(api.check_update).not.toHaveBeenCalled();
    expect(api.start_data_update).not.toHaveBeenCalled();
    // Local reads still reach the bridge: only the network is simulated away.
    await expect(fetchStoredUpdateCheck()).resolves.toEqual(REAL_CHECK);
    await expect(fetchLocalDatabaseState()).resolves.toEqual(REAL_STATE);

    setSimulation("offline", false);
    expect(navigator.onLine).toBe(true);
  });

  it("Data update fails: the next data update ends as Failed and no real update starts", async () => {
    setSimulation("update-failed", true);
    await expect(fetchLocalDatabaseState()).resolves.toEqual(REAL_STATE);

    await expect(startDataUpdate({ mode: "missing" })).resolves.toMatchObject({ status: "accepted" });
    const state = await fetchLocalDatabaseState();

    expect(api.start_data_update).not.toHaveBeenCalled();
    expect(state).toMatchObject({ state: "failed", run: null, has_statements: REAL_STATE.has_statements });
    expect(state?.last_run).toMatchObject({ state: "error", scope: "data_update" });
    expect(state?.last_run?.error).toMatch(/Simulated/);

    setSimulation("update-failed", false);
    await expect(fetchLocalDatabaseState()).resolves.toEqual(REAL_STATE);
    setSimulation("update-failed", true);
    await expect(fetchLocalDatabaseState()).resolves.toEqual(REAL_STATE);
  });

  it("App update available: the shell reads an offered update that cannot be installed", async () => {
    setSimulation("app-update", true);

    const check = await fetchStoredUpdateCheck();
    expect(check).toMatchObject({ available: true, status: "available", version: "simulated" });
    expect(check?.current_version).toBe(REAL_CHECK.current_version);
    await expect(triggerApplyUpdate()).resolves.toMatchObject({ started: false, error: expect.stringMatching(/Simulated/) });
    expect(api.apply_update).not.toHaveBeenCalled();
  });

  it("First run: Home reads an empty database and the download is refused", async () => {
    setSimulation("first-run", true);

    const state = await fetchLocalDatabaseState();
    expect(state).toMatchObject({ state: "empty", has_statements: false, last_full_update_at: null, run: null });
    expect(showsHomeHero(state)).toBe(true);
    await expect(startDataUpdate({ mode: "missing" })).rejects.toThrow(/Simulated first run/);
    expect(api.start_data_update).not.toHaveBeenCalled();
  });

  it("Stale data: local data reads as stale and keeps its real last update", async () => {
    setSimulation("stale", true);

    const state = await fetchLocalDatabaseState();
    expect(state).toMatchObject({ state: "stale", last_full_update_at: REAL_STATE.last_full_update_at });
    expect(state?.stale_reason?.label).toBe("Simulated");
  });

  it("Stale data: the simulated deadline is today's local date, also late in the evening", async () => {
    vi.useFakeTimers({ toFake: ["Date"] });
    vi.setSystemTime(new Date(2026, 11, 1, 23, 30));
    setSimulation("stale", true);

    const state = await fetchLocalDatabaseState();
    vi.useRealTimers();

    expect(state?.stale_reason?.due).toBe("2026-12-01");
  });

  it("Stale data: a running data update still shows its progress", async () => {
    const updating = MOCK_LOCAL_DATABASE_STATES.updating;
    api.get_local_database_state.mockResolvedValue(updating);
    setSimulation("stale", true);

    await expect(fetchLocalDatabaseState()).resolves.toEqual(updating);
  });

  it("is compiled out of a production build: calls reach the bridge whatever is on", async () => {
    vi.stubEnv("DEV", false);
    vi.resetModules();
    const simulations = await import("./simulations");
    const { fetchLocalDatabaseState: prodFetch } = await import("@/lib/api/localDatabase");

    simulations.setSimulation("first-run", true);

    await expect(prodFetch()).resolves.toEqual(REAL_STATE);
    expect(api.get_local_database_state).toHaveBeenCalledTimes(1);
  });
});
