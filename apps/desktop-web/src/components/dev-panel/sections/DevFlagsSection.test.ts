import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { setDevFlag } from "@/hooks/useDevFlag";
import type { DevFlag } from "@/lib/devFlags";

import { section } from "./DevFlagsSection";

const registry = vi.hoisted(() => ({ DEV_FLAGS: [] as DevFlag[] }));
vi.mock("@/lib/devFlags", () => registry);

const FLAG: DevFlag = { id: "sector-drivers", label: "Sector drivers", issue: 1234 };
const OTHER: DevFlag = { id: "thesis-export", label: "Thesis export", issue: 1235 };

function render(): string {
  return renderToStaticMarkup(createElement(section.Component, { closePanel: () => {} }));
}

beforeEach(() => {
  const store = new Map<string, string>();
  const localStorage = {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => void store.set(key, value),
    removeItem: (key: string) => void store.delete(key),
  };
  vi.stubGlobal("window", Object.assign(new EventTarget(), { localStorage }));
  registry.DEV_FLAGS = [FLAG, OTHER];
});

afterEach(() => {
  for (const flag of registry.DEV_FLAGS) setDevFlag(flag.id, false);
  vi.unstubAllGlobals();
});

describe("dev panel Dev flags row", () => {
  it("is the row at order 500, after Simulate", () => {
    expect(section).toMatchObject({ id: "dev-flags", order: 500 });
    expect(render()).toContain('aria-label="Dev flags"');
  });

  it("says how to declare a flag when none is declared", () => {
    registry.DEV_FLAGS = [];
    const html = render();

    expect(html).toContain("No dev flag declared.");
    expect(html).toContain("src/lib/devFlags.ts");
    expect(html).not.toContain("<button");
  });

  it("offers one toggle chip per declared flag, naming its owning issue", () => {
    const html = render();

    for (const flag of [FLAG, OTHER]) {
      expect(html).toContain(`title="Owning issue #${flag.issue}"`);
      expect(html).toContain(`>${flag.label}</button>`);
    }
    expect(html.match(/aria-pressed="false"/g)).toHaveLength(2);
  });

  it("shows which flags are on as they toggle", () => {
    setDevFlag(OTHER.id, true);
    expect(render()).toMatch(/aria-pressed="true"[^>]*>Thesis export</);
    expect(render()).toMatch(/aria-pressed="false"[^>]*>Sector drivers</);

    setDevFlag(OTHER.id, false);
    expect(render().match(/aria-pressed="false"/g)).toHaveLength(2);
  });
});
