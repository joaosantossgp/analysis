import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { Prototype } from "@/lib/prototypes";

const registry = vi.hoisted(() => ({ PROTOTYPES: [] as Prototype[] }));
vi.mock("@/lib/prototypes", () => registry);

const EXAMPLE: Prototype = {
  id: "companies-density",
  screen: "Companies table",
  route: "/empresas",
  question: "Which row density reads best at laptop width?",
  variants: ["A", "B", "C", "D"],
};

/** A window whose local storage outlives module reloads, like the app's across a reload. */
function stubWindow() {
  const store = new Map<string, string>();
  const localStorage = { getItem: vi.fn((key: string) => store.get(key) ?? null), setItem: vi.fn((key: string, value: string) => void store.set(key, value)) };
  vi.stubGlobal("window", Object.assign(new EventTarget(), { localStorage }));
  return localStorage;
}

async function hook() {
  return import("./usePrototypeVariant");
}

/** What a prototyped screen renders for its active variant. */
async function screenVariant(id = EXAMPLE.id): Promise<string> {
  const { usePrototypeVariant } = await hook();
  function Screen() {
    return createElement("span", null, usePrototypeVariant(id) ?? "none");
  }
  return renderToStaticMarkup(createElement(Screen)).replace(/<\/?span>/g, "");
}

beforeEach(() => {
  registry.PROTOTYPES = [EXAMPLE];
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("usePrototypeVariant", () => {
  it("starts on the first variant", async () => {
    stubWindow();

    expect(await screenVariant()).toBe("A");
  });

  it("reads the chosen variant, also after a reload", async () => {
    stubWindow();
    (await hook()).choosePrototypeVariant(EXAMPLE.id, "C");

    expect(await screenVariant()).toBe("C");
    vi.resetModules();
    expect(await screenVariant()).toBe("C");
  });

  it("falls back to the first variant when the stored key is no longer one of them", async () => {
    stubWindow();
    (await hook()).choosePrototypeVariant(EXAMPLE.id, "D");
    registry.PROTOTYPES = [{ ...EXAMPLE, variants: ["A", "B", "C"] }];

    expect(await screenVariant()).toBe("A");
  });

  it("has no variant for an unregistered prototype", async () => {
    stubWindow();

    expect(await screenVariant("not-registered")).toBe("none");
  });

  it("keeps each prototype's choice apart", async () => {
    stubWindow();
    registry.PROTOTYPES = [EXAMPLE, { ...EXAMPLE, id: "sector-header" }];
    (await hook()).choosePrototypeVariant("sector-header", "B");

    expect(await screenVariant()).toBe("A");
    expect(await screenVariant("sector-header")).toBe("B");
  });

  it("has no variant and reads no storage in a production build", async () => {
    const localStorage = stubWindow();
    (await hook()).choosePrototypeVariant(EXAMPLE.id, "C");
    localStorage.getItem.mockClear();
    vi.stubEnv("DEV", false);
    vi.resetModules();

    expect(await screenVariant()).toBe("none");
    expect(localStorage.getItem).not.toHaveBeenCalled();
  });
});
