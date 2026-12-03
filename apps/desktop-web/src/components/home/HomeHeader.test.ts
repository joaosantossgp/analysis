import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { HomeHeader } from "./HomeHeader";

const render = () =>
  renderToStaticMarkup(
    createElement(MemoryRouter, null, createElement(HomeHeader, { completeness: "42.2%", gaps: "759" })),
  );

describe("HomeHeader", () => {
  it("shows the title and the database status, and no command", () => {
    const html = render();
    expect(html).toContain(">Home</h2>");
    expect(html).toContain("42.2%");
    expect(html).toContain("759");
    expect(html).not.toContain("<button");
  });

  it("links completeness and gaps to their workspaces", () => {
    const html = render();
    expect(html).toMatch(/href="\/settings\/cvm_financials"[^>]*>Completeness/);
    expect(html).toMatch(/href="\/empresas\/coverage\/prioritization"[^>]*>Gaps/);
  });
});
