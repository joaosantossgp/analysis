import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { afterEach, describe, expect, it, vi } from "vitest";

import { activeSimulations, setSimulation, SIMULATIONS } from "@/lib/bridge/simulations";

import { section, toggleSimulation } from "./SimulateSection";

function render(): string {
  return renderToStaticMarkup(
    createElement(QueryClientProvider, { client: new QueryClient() }, createElement(section.Component, { closePanel: () => {} })),
  );
}

afterEach(() => {
  for (const simulation of SIMULATIONS) setSimulation(simulation.id, false);
});

describe("dev panel Simulate row", () => {
  it("is the row at order 400", () => {
    expect(section).toMatchObject({ id: "simulate", order: 400 });
  });

  it("offers one toggle chip per simulation, with its hint", () => {
    const html = render();

    expect(html).toContain('aria-label="Simulate"');
    for (const simulation of SIMULATIONS) {
      expect(html).toContain(`title="${simulation.hint}"`);
      expect(html).toContain(`>${simulation.label}</button>`);
    }
    expect(html.match(/aria-pressed="false"/g)).toHaveLength(SIMULATIONS.length);
  });

  it("shows which simulations are on", () => {
    setSimulation("stale", true);

    expect(render()).toMatch(/aria-pressed="true"[^>]*>Stale data</);
  });

  it("toggles a simulation and refreshes the queries so screens follow without a restart", () => {
    const client = new QueryClient();
    const invalidate = vi.spyOn(client, "invalidateQueries");

    toggleSimulation(client, "first-run");
    expect(activeSimulations()).toEqual(["first-run"]);
    toggleSimulation(client, "first-run");
    expect(activeSimulations()).toEqual([]);

    expect(invalidate).toHaveBeenCalledTimes(2);
  });
});
