import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { ModuleNav } from "../components/shell/ModuleNav";
import { buildNavigationCommands } from "../components/command/commands/navigation";
import { HomePage } from "./HomePage";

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

/** Commands that only made sense while Home had widgets (#750). */
const WIDGET_COMMANDS = ["Add widget", "Use recommended layout", "Load recommended layout", "Choose widgets", "Edit layout", "Reset"];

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
});

describe("Home on a database with statements", () => {
  it("fills the screen with the Board figure and Open Companies as the one action", async () => {
    const { MOCK_LOCAL_DATABASE_STATES } = await import("../lib/bridge/mockLocalDatabase");
    const html = renderWith(MOCK_LOCAL_DATABASE_STATES.current);
    expect(html).toContain("Nothing on Home yet");
    expect(html).toContain('data-hairline="board"');
    expect(html).toMatch(/<button[^>]*>Open Companies<\/button>/);
    expect(html).toContain("Completeness");
    expect(html).not.toContain(">Home</h2>");
    for (const command of WIDGET_COMMANDS) expect(html).not.toContain(command);
  });

  it("keeps the database notice above the landing when the database is stale", async () => {
    const { MOCK_LOCAL_DATABASE_STATES } = await import("../lib/bridge/mockLocalDatabase");
    const html = renderWith(MOCK_LOCAL_DATABASE_STATES.stale);
    expect(html.indexOf('role="status"')).toBeGreaterThan(-1);
    expect(html.indexOf('role="status"')).toBeLessThan(html.indexOf("Nothing on Home yet"));
  });

  it("renders no widget from a layout saved before widgets were removed", async () => {
    const { MOCK_LOCAL_DATABASE_STATES } = await import("../lib/bridge/mockLocalDatabase");
    const saved = [{ id: "watchlist", x: 0, y: 0, w: 2, h: 2, isMinimized: false, isCompact: false }];
    vi.stubGlobal("localStorage", {
      getItem: (key: string) => (key === "cvm:home:workspace:items:v4" ? JSON.stringify(saved) : null),
      setItem: () => {},
      removeItem: () => {},
    });
    try {
      const html = renderWith(MOCK_LOCAL_DATABASE_STATES.current);
      expect(html).toContain("Nothing on Home yet");
      expect(html).not.toContain("data-card-id");
    } finally {
      vi.unstubAllGlobals();
    }
  });
});

describe("Home with an empty local database", () => {
  it("leads with the download under the header, without the landing or layout actions", async () => {
    const { MOCK_LOCAL_DATABASE_STATES } = await import("../lib/bridge/mockLocalDatabase");
    const html = renderWith(MOCK_LOCAL_DATABASE_STATES.empty);
    expect(html).toContain("No CVM data on this computer yet");
    expect(html).not.toContain("Nothing on Home yet");
    expect(html.indexOf(">Home</h2>")).toBeGreaterThan(-1);
    expect(html.indexOf(">Home</h2>")).toBeLessThan(html.indexOf("No CVM data on this computer yet"));
    for (const command of WIDGET_COMMANDS) expect(html).not.toContain(command);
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
