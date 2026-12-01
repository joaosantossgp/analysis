import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import type { DevFlag } from "@/lib/devFlags";

const registry = vi.hoisted(() => ({ DEV_FLAGS: [] as DevFlag[] }));
vi.mock("@/lib/devFlags", () => registry);

const FLAG: DevFlag = { id: "sector-drivers", label: "Sector drivers", issue: 1234 };
const OTHER: DevFlag = { id: "thesis-export", label: "Thesis export", issue: 1235 };

/** A window whose local storage outlives module reloads, like the app's across a restart. */
function stubWindow() {
  const store = new Map<string, string>();
  const localStorage = {
    getItem: (key: string) => store.get(key) ?? null,
    setItem: (key: string, value: string) => void store.set(key, value),
    removeItem: (key: string) => void store.delete(key),
  };
  vi.stubGlobal("window", Object.assign(new EventTarget(), { localStorage }));
}

async function hook() {
  return import("./useDevFlag");
}

/** What a feature behind flag `id` renders. */
async function feature(id = FLAG.id): Promise<string> {
  const { useDevFlag } = await hook();
  function Feature() {
    return createElement("span", null, useDevFlag(id) ? "on" : "off");
  }
  return renderToStaticMarkup(createElement(Feature)).replace(/<\/?span>/g, "");
}

beforeEach(() => {
  registry.DEV_FLAGS = [FLAG, OTHER];
  stubWindow();
});

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("useDevFlag", () => {
  it("is off until turned on", async () => {
    expect(await feature()).toBe("off");
  });

  it("follows the flag on and off", async () => {
    const { setDevFlag } = await hook();

    setDevFlag(FLAG.id, true);
    expect(await feature()).toBe("on");
    expect(await feature(OTHER.id)).toBe("off");
    setDevFlag(FLAG.id, false);
    expect(await feature()).toBe("off");
  });

  it("stays on after an app restart until turned off", async () => {
    (await hook()).setDevFlag(FLAG.id, true);

    vi.resetModules();
    expect(await feature()).toBe("on");
  });

  it("is off for a flag that is no longer declared", async () => {
    (await hook()).setDevFlag(FLAG.id, true);
    registry.DEV_FLAGS = [OTHER];

    vi.resetModules();
    expect(await feature()).toBe("off");
  });

  it("is always off in a production build", async () => {
    (await hook()).setDevFlag(FLAG.id, true);
    vi.stubEnv("DEV", false);

    vi.resetModules();
    expect(await feature()).toBe("off");
  });
});

describe("useActiveDevFlags", () => {
  it("lists the declared flags that are on, in declaration order", async () => {
    const { setDevFlag, useActiveDevFlags } = await hook();
    setDevFlag(OTHER.id, true);
    setDevFlag(FLAG.id, true);
    function Labels() {
      return createElement("span", null, useActiveDevFlags().map((flag) => flag.label).join(", "));
    }

    expect(renderToStaticMarkup(createElement(Labels))).toBe("<span>Sector drivers, Thesis export</span>");
  });
});
