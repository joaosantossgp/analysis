import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { HomeStatus } from "./HomeStatus";

describe("HomeStatus", () => {
  it("shows completeness and gaps, each linked to its workspace", () => {
    const html = renderToStaticMarkup(
      createElement(MemoryRouter, null, createElement(HomeStatus, { completeness: "42.2%", gaps: "759" })),
    );
    expect(html).toContain("42.2%");
    expect(html).toContain("759");
    expect(html).toMatch(/href="\/settings\/cvm_financials"[^>]*>Completeness/);
    expect(html).toMatch(/href="\/empresas\/coverage\/prioritization"[^>]*>Gaps/);
  });
});
