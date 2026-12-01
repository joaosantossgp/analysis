import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import { devGetRawState } from "@/lib/api/devTools";

import { DEV_RAW_STATE_QUERY_KEY, JobInspector, runDataAction, section } from "./DataUpdateSection";

function client(): QueryClient {
  return new QueryClient({ defaultOptions: { queries: { retry: false, retryOnMount: false } } });
}

function render(queryClient: QueryClient, component = section.Component): string {
  return renderToStaticMarkup(
    createElement(QueryClientProvider, { client: queryClient }, createElement(component, { closePanel: () => {} })),
  );
}

/** A bridge whose dev methods answer with `responses`, keyed by method name. */
function stubBridge(responses: Record<string, unknown>) {
  const api = Object.fromEntries(Object.entries(responses).map(([name, response]) => [name, vi.fn(async () => response)]));
  vi.stubGlobal("window", { pywebview: { api: { ping: vi.fn(), ...api } } });
  return api;
}

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe("dev panel data update row", () => {
  it("sits between the reserved dev flags row and the dev data fold", () => {
    expect(section.order).toBe(600);
  });

  it("offers every simulated outcome, both resets and a small setup of 1-10 companies", () => {
    const html = render(client());

    expect(html).toContain("Data update");
    for (const outcome of ["Success", "Partial", "Failed", "Slow"]) {
      expect(html).toMatch(new RegExp(`<button[^>]*>${outcome}</button>`));
    }
    expect(html).toMatch(/<button[^>]*>Reset universe<\/button>/);
    expect(html).toMatch(/<button[^>]*>Reset jobs<\/button>/);
    expect(html).toMatch(/<input[^>]*aria-label="Companies for the small setup"[^>]*>/);
    expect(html).toMatch(/<input[^>]*min="1"[^>]*max="10"[^>]*value="5"/);
    expect(html).toMatch(/<button[^>]*aria-label="Start a small setup with 5 companies"[^>]*>/);
  });

  it("keeps the job inspector folded and reads nothing until it is opened", () => {
    const queryClient = client();
    const html = render(queryClient);

    expect(html).toMatch(/<summary[^>]*>Job inspector<\/summary>/);
    expect(queryClient.getQueryCache().find({ queryKey: DEV_RAW_STATE_QUERY_KEY })).toBeUndefined();
  });
});

describe("job inspector", () => {
  const RAW = {
    app_settings: [{ key: "refresh_policy", value: '{"mode":"missing"}', updated_at: "2026-12-01 10:00:00" }],
    refresh_jobs: [
      { id: "j1", cd_cvm: 9512, company_name: "PETROBRAS", state: "error", stage: null, progress_current: 3, progress_total: 10, error_message: "[dev_simulate] Simulated partial failure", requested_at: "2026-12-01T10:00:00" },
      { id: "j2", cd_cvm: 99999999, company_name: null, state: "running", stage: "process_data", progress_current: null, progress_total: null, error_message: null, requested_at: "2026-12-01T09:59:00" },
    ],
  };

  function renderInspector(data: unknown): string {
    const queryClient = client();
    queryClient.setQueryData(DEV_RAW_STATE_QUERY_KEY, data);
    return render(queryClient, JobInspector);
  }

  it("lists refresh jobs with their failure and the app settings", () => {
    const html = renderInspector(RAW);

    expect(html).toContain("PETROBRAS");
    expect(html).toContain("3/10");
    expect(html).toContain("[dev_simulate] Simulated partial failure");
    expect(html).toContain("99999999");
    expect(html).toContain("process_data");
    expect(html).toContain("refresh_policy");
    expect(html).toContain("{&quot;mode&quot;:&quot;missing&quot;}");
  });

  it("says when there are no jobs or settings", () => {
    const html = renderInspector({ app_settings: [], refresh_jobs: [] });

    expect(html).toContain("No refresh jobs.");
    expect(html).toContain("No app settings.");
  });

  it("shows a loading state, then the bridge error with a retry", async () => {
    expect(render(client(), JobInspector)).toContain("Reading refresh jobs…");

    const failed = client();
    await failed.prefetchQuery({ queryKey: DEV_RAW_STATE_QUERY_KEY, queryFn: () => Promise.reject(new Error("no such table: refresh_jobs")) });
    const html = render(failed, JobInspector);

    expect(html).toContain("Job inspector unavailable");
    expect(html).toContain("no such table: refresh_jobs");
    expect(html).toContain("retry");
  });

  it("turns the bridge's error answer into an error", async () => {
    stubBridge({ dev_get_raw_state: { error: "database is locked" } });

    await expect(devGetRawState()).rejects.toThrow("database is locked");
  });
});

describe("data update actions", () => {
  it("say what they did and refresh the same views as before", async () => {
    const api = stubBridge({
      dev_simulate_refresh: { ok: true, mode: "partial", job_id: "abc" },
      dev_reset_universe: { ok: true },
      dev_reset_jobs: { ok: true },
      dev_start_small_setup: { status: "queued", message: "3 companies queued" },
    });
    const queryClient = client();
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");

    expect(await runDataAction("partial", 5, queryClient)).toBe("Simulated data update (Partial) created: job abc.");
    expect(api.dev_simulate_refresh).toHaveBeenCalledWith({ mode: "partial" });
    expect(invalidate).toHaveBeenLastCalledWith({ queryKey: ["refresh-jobs"] });

    expect(await runDataAction("reset-universe", 5, queryClient)).toBe("Company universe reset.");
    expect(invalidate).toHaveBeenLastCalledWith();
    expect(await runDataAction("reset-jobs", 5, queryClient)).toBe("Refresh jobs reset.");
    expect(invalidate).toHaveBeenLastCalledWith();

    expect(await runDataAction("setup", 3, queryClient)).toBe("Small setup with 3 companies: queued (3 companies queued).");
    expect(api.dev_start_small_setup).toHaveBeenCalledWith({ count: 3 });
    expect(invalidate).toHaveBeenLastCalledWith({ queryKey: ["refresh-jobs"] });
  });

  it("fail with the bridge's message, including a blocked write", async () => {
    stubBridge({
      dev_simulate_refresh: { ok: false, status: "blocked", error: "Write blocked: dev mode is using the release data directory." },
      dev_reset_jobs: { ok: false, error: "database is locked" },
      dev_start_small_setup: { ok: false, status: "blocked", error: "Write blocked: release data directory is in use." },
    });
    const queryClient = client();

    await expect(runDataAction("slow", 5, queryClient)).rejects.toThrow("Write blocked: dev mode");
    await expect(runDataAction("reset-jobs", 5, queryClient)).rejects.toThrow("database is locked");
    await expect(runDataAction("setup", 5, queryClient)).rejects.toThrow("Write blocked: release data directory is in use.");
  });

  it("refuse outside the desktop app", async () => {
    vi.stubGlobal("window", {});

    await expect(runDataAction("reset-universe", 5, client())).rejects.toThrow("pywebview bridge unavailable");
  });
});
