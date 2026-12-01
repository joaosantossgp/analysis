/**
 * State simulations: dev-only overrides that make the app show a condition
 * that is not really happening (GLOSSARY "State simulation"). Toggled from the
 * dev panel's Simulate row and named by the status strip badge. `callBridge`
 * consults them only when `import.meta.env.DEV`, so a production build drops
 * this module. State lives in memory: an app restart turns every one off.
 */

import { useSyncExternalStore } from "react";

import type { BridgeApi } from "./types";
import type { LocalDatabaseState } from "./types.localDatabase";

type Result<K extends keyof BridgeApi> = Promise<Awaited<ReturnType<BridgeApi[K]>>>;

/** Answers one bridge method; `next` asks the next active simulation, then the bridge. */
type Override<K extends keyof BridgeApi> = (params: Parameters<BridgeApi[K]>[0], next: () => Result<K>) => Result<K>;

export type Simulation = {
  id: string;
  label: string;
  hint: string;
  /** The bridge methods it answers. */
  overrides: { [K in keyof BridgeApi]?: Override<K> };
  /** Runs when it turns on or off, for state the bridge does not hold. */
  toggled?: (on: boolean) => void;
};

function unreachable(method: string): never {
  throw new Error(`Simulated offline: ${method} did not reach the network.`);
}

/** A bridge failure stays visible: no simulation rewrites an unreadable state. */
function simulateState(real: LocalDatabaseState, patch: Partial<LocalDatabaseState>): LocalDatabaseState {
  return real.state === "unknown" ? real : { ...real, ...patch };
}

let failedUpdateAt: string | null = null;

export const SIMULATIONS: Simulation[] = [
  {
    id: "offline",
    label: "Offline",
    hint: "CVM and every external source look unreachable.",
    // Screens read the browser's connectivity flag (useOnline), not the bridge.
    toggled: (on) => {
      if (on) Object.defineProperty(navigator, "onLine", { configurable: true, get: () => false });
      else Reflect.deleteProperty(navigator, "onLine");
      window.dispatchEvent(new Event(on ? "offline" : "online"));
    },
    // The methods that contact CVM, B3, GitHub, news or energy sources.
    overrides: {
      // Without `force` the stored result of the last check is read locally.
      check_update: async (params, next) => (params?.force ? unreachable("check_update") : next()),
      start_data_update: async () => unreachable("start_data_update"),
      request_refresh: async () => unreachable("request_refresh"),
      apply_update: async () => unreachable("apply_update"),
      fetch_market_cap_snapshot: async () => unreachable("fetch_market_cap_snapshot"),
      refresh_company_market_history: async () => unreachable("refresh_company_market_history"),
      refresh_all_company_market_history: async () => unreachable("refresh_all_company_market_history"),
      refresh_b3_classification: async () => unreachable("refresh_b3_classification"),
      refresh_news_sources: async () => unreachable("refresh_news_sources"),
      backfill_news_article_content: async () => unreachable("backfill_news_article_content"),
      refresh_energy_kpis: async () => unreachable("refresh_energy_kpis"),
      refresh_sin_kpis: async () => unreachable("refresh_sin_kpis"),
      refresh_plant_parcel_source: async () => unreachable("refresh_plant_parcel_source"),
    },
  },
  {
    id: "update-failed",
    label: "Data update fails",
    hint: "The next data update ends as Failed.",
    toggled: () => {
      failedUpdateAt = null;
    },
    overrides: {
      // Nothing is downloaded: the update "ends" at once.
      start_data_update: async () => {
        failedUpdateAt = new Date().toISOString();
        return { status: "accepted", job_id: "simulated-failed-update" };
      },
      get_local_database_state: async (_params, next) => {
        if (!failedUpdateAt) return next();
        return simulateState(await next(), {
          state: "failed",
          run: null,
          last_run: {
            job_id: "simulated-failed-update",
            scope: "data_update",
            state: "error",
            finished_at: failedUpdateAt,
            queued: 0,
            processed: 0,
            failures: 0,
            error: "Simulated failure: the data update did not reach CVM.",
          },
        });
      },
    },
  },
  {
    id: "app-update",
    label: "App update available",
    hint: "The shell shows the update notice.",
    overrides: {
      check_update: async (_params, next) => ({
        ...(await next()),
        available: true,
        status: "available",
        error: null,
        version: "simulated",
        latest_version: "simulated",
        publication_kind: "release",
        release_url: null,
      }),
      apply_update: async () => ({ started: false, error: "Simulated update: there is nothing to download." }),
      snooze_update: async () => ({ ok: false, error: "Simulated update: turn it off in the dev panel." }),
    },
  },
  {
    id: "first-run",
    label: "First run",
    hint: "Home shows the empty-database hero.",
    overrides: {
      get_local_database_state: async (_params, next) =>
        simulateState(await next(), {
          state: "empty",
          has_statements: false,
          last_full_update_at: null,
          stale_reason: null,
          run: null,
          last_run: null,
          failures: [],
        }),
      start_data_update: async () => ({
        status: "blocked",
        job_id: null,
        status_reason_code: "simulated_first_run",
        status_reason_message: "Simulated first run: turn it off in the dev panel to download real data.",
      }),
    },
  },
  {
    id: "stale",
    label: "Stale data",
    hint: "Local data reads as older than the stale limit.",
    overrides: {
      get_local_database_state: async (_params, next) => {
        const real = await next();
        // A running data update keeps its progress visible.
        if (real.run) return real;
        // en-CA: today's local calendar date as YYYY-MM-DD (toISOString would give the UTC date).
        const today = new Date().toLocaleDateString("en-CA");
        return simulateState(real, { state: "stale", stale_reason: { label: "Simulated", due: today } });
      },
    },
  },
];

let active: readonly string[] = [];
const listeners = new Set<() => void>();

/** Ids of the simulations that are on, in list order. Same array until one toggles. */
export function activeSimulations(): readonly string[] {
  return active;
}

export function subscribeSimulations(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

export function useActiveSimulations(): readonly string[] {
  return useSyncExternalStore(subscribeSimulations, activeSimulations, activeSimulations);
}

export function setSimulation(id: string, on: boolean): void {
  if (active.includes(id) === on) return;
  active = SIMULATIONS.filter((s) => (s.id === id ? on : active.includes(s.id))).map((s) => s.id);
  SIMULATIONS.find((s) => s.id === id)?.toggled?.(on);
  listeners.forEach((listener) => listener());
}

/** Answers a bridge call through the active simulations, in list order; the last `next` is the bridge. */
export function simulate<K extends keyof BridgeApi>(
  method: K,
  params: Parameters<BridgeApi[K]>[0],
  bridge: () => Result<K>,
): Result<K> {
  return SIMULATIONS.filter((s) => active.includes(s.id)).reduceRight<() => Result<K>>((next, s) => {
    const override = s.overrides[method] as Override<K> | undefined;
    return override ? () => override(params, next) : next;
  }, bridge)();
}
