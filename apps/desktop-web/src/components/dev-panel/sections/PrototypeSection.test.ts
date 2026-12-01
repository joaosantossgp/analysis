import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { choosePrototypeVariant, usePrototypeVariant } from "@/hooks/usePrototypeVariant";
import type { Prototype } from "@/lib/prototypes";

import { section } from "./PrototypeSection";

const registry = vi.hoisted(() => ({ PROTOTYPES: [] as Prototype[] }));
vi.mock("@/lib/prototypes", () => registry);

const TABLE: Prototype = {
  id: "companies-density",
  screen: "Companies table",
  route: "/empresas",
  question: "Which row density reads best at laptop width?",
  variants: ["A", "B", "C"],
};
const SECTOR: Prototype = { id: "sector-header", screen: "Sector header", route: "/setores/energia", question: "Lead with drivers or KPIs?", variants: ["0", "1"] };

function render(): string {
  return renderToStaticMarkup(createElement(MemoryRouter, null, createElement(section.Component, { closePanel: () => {} })));
}

/** The `href` of the link labelled `label`. */
function href(html: string, label: string): string {
  const match = html.match(new RegExp(`<a[^>]*aria-label="${label}"[^>]*>`));
  if (!match) throw new Error(`no link "${label}"`);
  return match[0].match(/href="([^"]*)"/)?.[1] ?? "";
}

beforeEach(() => {
  const store = new Map<string, string>();
  const localStorage = { getItem: (key: string) => store.get(key) ?? null, setItem: (key: string, value: string) => void store.set(key, value) };
  vi.stubGlobal("window", Object.assign(new EventTarget(), { localStorage }));
  registry.PROTOTYPES = [TABLE, SECTOR];
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("dev panel prototype row", () => {
  it("is the Prototype row, after fresh start and before simulations", () => {
    expect(section.order).toBe(300);
    expect(render()).toContain('aria-label="Prototype"');
  });

  it("says how to register a prototype when the worktree has none", () => {
    registry.PROTOTYPES = [];
    const html = render();

    expect(html).toContain("No prototype in this worktree.");
    expect(html).toContain(".prototype.ts");
    expect(html).not.toContain("<select");
  });

  it("lists the registered prototypes with the first one's question and active variant", () => {
    const html = render();

    expect(html).toMatch(/<select[^>]*aria-label="Prototype to show"/);
    expect(html).toMatch(/<option value="companies-density" selected="">Companies table<\/option>/);
    expect(html).toContain('<option value="sector-header">Sector header</option>');
    expect(html).toContain(TABLE.question);
    expect(html).not.toContain(SECTOR.question);
    expect(html).toMatch(/aria-label="Open Companies table on variant A"[^>]*>A<\/a>/);
  });

  it("opens the prototype's route from every control, stepping through its variants with wraparound", () => {
    const html = render();

    expect(href(html, "Open Companies table on variant A")).toBe("/empresas");
    expect(href(html, "Show variant C")).toBe("/empresas");
    expect(href(html, "Show variant B")).toBe("/empresas");
  });

  it("steps from the chosen variant", () => {
    choosePrototypeVariant(TABLE.id, "C");
    const html = render();

    expect(html).toContain('aria-label="Open Companies table on variant C"');
    expect(html).toContain('aria-label="Show variant B"');
    expect(html).toContain('aria-label="Show variant A"');
  });
});

describe("prototype end to end", () => {
  it("registers from a file, opens from the row and reaches the screen on the chosen variant", async () => {
    const { prototypesFrom } = await vi.importActual<typeof import("@/lib/prototypes")>("@/lib/prototypes");
    registry.PROTOTYPES = prototypesFrom({ "/src/components/CompaniesTable.prototype.ts": { prototype: TABLE } });
    function Screen() {
      return createElement("span", null, `variant ${usePrototypeVariant(TABLE.id)}`);
    }

    expect(href(render(), "Show variant B")).toBe(TABLE.route);
    choosePrototypeVariant(TABLE.id, "B"); // what "Show variant B" does before it navigates
    expect(renderToStaticMarkup(createElement(Screen))).toBe("<span>variant B</span>");
    expect(render()).toContain('aria-label="Open Companies table on variant B"');
  });
});
