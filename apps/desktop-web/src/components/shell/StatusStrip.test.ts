import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { setSimulation, SIMULATIONS } from "@/lib/bridge/simulations";

import { StatusStrip } from "./StatusStrip";

afterEach(() => {
  for (const simulation of SIMULATIONS) setSimulation(simulation.id, false);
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
