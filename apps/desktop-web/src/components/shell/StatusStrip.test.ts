import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setDevFlag } from "@/hooks/useDevFlag";
import { setSimulation, SIMULATIONS } from "@/lib/bridge/simulations";
import type { DevFlag } from "@/lib/devFlags";

import { StatusStrip } from "./StatusStrip";

const registry = vi.hoisted(() => ({ DEV_FLAGS: [] as DevFlag[] }));
vi.mock("@/lib/devFlags", () => registry);

const FLAG: DevFlag = { id: "sector-drivers", label: "Sector drivers", issue: 1234 };

function stubWindow() {
  const store = new Map<string, string>();
  const localStorage = {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => void store.set(key, value),
    removeItem: (key: string) => void store.delete(key),
  };
  vi.stubGlobal("window", Object.assign(new EventTarget(), { localStorage }));
}

afterEach(() => {
  for (const simulation of SIMULATIONS) setSimulation(simulation.id, false);
  if (registry.DEV_FLAGS.length > 0) setDevFlag(FLAG.id, false);
  registry.DEV_FLAGS = [];
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe("status strip dev overrides badge", () => {
  it("names every simulation that is on, so a simulated state is never taken for a real one", () => {
    setSimulation("stale", true);
    setSimulation("app-update", true);

    const text = renderToStaticMarkup(createElement(StatusStrip)).replace(/<[^>]+>/g, "");

    expect(text).toContain("▲ Simulating: App update available, Stale data");
  });

  it("names the dev flags that are on, after the simulations", () => {
    stubWindow();
    registry.DEV_FLAGS = [FLAG];
    setDevFlag(FLAG.id, true);
    setSimulation("stale", true);

    const text = renderToStaticMarkup(createElement(StatusStrip)).replace(/<[^>]+>/g, "");

    expect(text).toContain("▲ Simulating: Stale data · Dev flags: Sector drivers");
  });

  it("shows a dev flag on its own", () => {
    stubWindow();
    registry.DEV_FLAGS = [FLAG];
    setDevFlag(FLAG.id, true);

    const text = renderToStaticMarkup(createElement(StatusStrip)).replace(/<[^>]+>/g, "");

    expect(text).toContain("▲ Dev flags: Sector drivers");
    expect(text).not.toContain("Simulating");
  });

  it("shows nothing while no simulation is on", () => {
    expect(renderToStaticMarkup(createElement(StatusStrip))).not.toContain("Simulating");
  });

  it("is absent from a production build", async () => {
    vi.stubEnv("DEV", false);
    vi.resetModules();
    const simulations = await import("@/lib/bridge/simulations");
    const { StatusStrip: ProdStatusStrip } = await import("./StatusStrip");

    simulations.setSimulation("stale", true);

    expect(renderToStaticMarkup(createElement(ProdStatusStrip))).not.toContain("Simulating");
  });
});
