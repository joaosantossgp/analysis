import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { ModuleNav } from "../components/shell/ModuleNav";
import { buildNavigationCommands } from "../components/command/commands/navigation";
import { HomePage, RECOMMENDED_LAYOUT, parseLayoutItems, parseCardConfigs } from "./HomePage";

const render = (node: React.ReactNode, path = "/") => renderToStaticMarkup(
  createElement(QueryClientProvider, { client: new QueryClient() },
    createElement(MemoryRouter, { initialEntries: [path] }, node)));

const renderWith = (state: unknown) => {
  const client = new QueryClient();
  client.setQueryData(["local-database-state"], state);
  return renderToStaticMarkup(
    createElement(QueryClientProvider, { client }, createElement(MemoryRouter, { initialEntries: ["/"] }, createElement(HomePage))),
  );
};

describe("company-focused shell", () => {
  it("keeps Home and analytical modules but retires standalone News/Coverage", () => {
    const html = render(createElement(ModuleNav));
    for (const route of ["/", "/empresas", "/setores", "/indicators", "/settings"]) expect(html).toContain(`href="${route}"`);
    expect(html).not.toContain('href="/news"');
    expect(html).not.toContain('href="/coverage"');
    expect(html).not.toContain("<details");
  });
  it("opens Coverage inside Companies and removes News palette commands", async () => {
    const navigate = vi.fn();
    const commands = buildNavigationCommands(navigate);
    await commands.find(command => command.id === "nav:coverage")?.run();
    expect(navigate).toHaveBeenCalledWith("/empresas/coverage");
    expect(commands.some(command => command.id.startsWith("nav:news"))).toBe(false);
  });
  it("recommends only the two analysis widgets", () => {
    expect(RECOMMENDED_LAYOUT.map(item => item.id)).toEqual(["watchlist", "market-price"]);
  });
  it("preserves saved optional widgets and their configuration, including an empty workspace", () => {
    const saved = ["top-news", "priority-queue", "database-status"].map((id, index) => ({ id, x: 0, y: index * 2, w: 2, h: 2, isMinimized: false, isCompact: true }));
    expect(parseLayoutItems(JSON.stringify(saved))).toEqual(saved);
    expect(parseLayoutItems("[]")).toEqual([]);
    expect(parseLayoutItems(null)).toEqual([]);
    expect(parseCardConfigs('{"priority-queue":{"universeId":"saved"},"top-news":{"source":"cvm"}}')).toMatchObject({ "priority-queue": { universeId: "saved" }, "top-news": { source: "cvm" } });
  });
  it("lets an empty Home open Companies without configuring widgets", () => {
    expect(render(createElement(HomePage))).toMatch(/href="\/empresas"[^>]*>Open Companies/);
  });
});

describe("Home with no widgets", () => {
  it("fills the screen with the Board empty state instead of a header row", async () => {
    const { MOCK_LOCAL_DATABASE_STATES } = await import("../lib/bridge/mockLocalDatabase");
    const html = renderWith(MOCK_LOCAL_DATABASE_STATES.current);
    expect(html).toContain("Nothing on Home yet");
    expect(html).toContain('data-hairline="board"');
    for (const command of ["Add widget", "Use recommended layout", "Open Companies"]) expect(html).toContain(command);
    expect(html).not.toContain("Edit layout");
    expect(html).not.toContain("Start with a company");
    expect(html).not.toContain("Analyst Workspace");
  });

  it("keeps the database notice above the empty state when the database is stale", async () => {
    const { MOCK_LOCAL_DATABASE_STATES } = await import("../lib/bridge/mockLocalDatabase");
    const html = renderWith(MOCK_LOCAL_DATABASE_STATES.stale);
    expect(html.indexOf('role="status"')).toBeGreaterThan(-1);
    expect(html.indexOf('role="status"')).toBeLessThan(html.indexOf("Nothing on Home yet"));
  });
});

describe("Home with a saved layout", () => {
  it("renders the widgets on the first render, without mounting the empty state", async () => {
    const { MOCK_LOCAL_DATABASE_STATES } = await import("../lib/bridge/mockLocalDatabase");
    vi.stubGlobal("localStorage", {
      getItem: (key: string) => (key === "cvm:home:workspace:items:v4" ? JSON.stringify(RECOMMENDED_LAYOUT) : null),
      setItem: () => {},
      removeItem: () => {},
    });
    try {
      const html = renderWith(MOCK_LOCAL_DATABASE_STATES.current);
      expect(html).not.toContain("Nothing on Home yet");
      expect(html).toContain("Edit layout");
      expect(html).toContain('data-card-id="watchlist"');
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("Home with an empty local database", () => {
  it("leads with the download under the header, without the empty state", async () => {
    const { MOCK_LOCAL_DATABASE_STATES } = await import("../lib/bridge/mockLocalDatabase");
    const html = renderWith(MOCK_LOCAL_DATABASE_STATES.empty);
    expect(html).toContain("No CVM data on this computer yet");
    expect(html).not.toContain("Nothing on Home yet");
    expect(html.indexOf(">Home</h2>")).toBeGreaterThan(-1);
    expect(html.indexOf(">Home</h2>")).toBeLessThan(html.indexOf("No CVM data on this computer yet"));
  });

  it("drops the MODE, SYNC TIME and JOB ACTIVE chips and renames COVERAGE", async () => {
    const { MOCK_LOCAL_DATABASE_STATES } = await import("../lib/bridge/mockLocalDatabase");
    const html = renderWith(MOCK_LOCAL_DATABASE_STATES.current);
    expect(html).not.toContain("MODE:");
    expect(html).not.toContain("SYNC TIME:");
    expect(html).not.toContain("COVERAGE:");
    expect(html).toContain("Completeness");
  });

  it("shows completeness and gaps as unknown on an empty database", async () => {
    const { MOCK_LOCAL_DATABASE_STATES } = await import("../lib/bridge/mockLocalDatabase");
    const html = renderWith(MOCK_LOCAL_DATABASE_STATES.empty);
    expect(html).toMatch(/Completeness <span[^>]*>—/);
    expect(html).toMatch(/Gaps <span[^>]*>—/);
  });
});
