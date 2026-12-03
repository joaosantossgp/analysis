import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";

import { HomeHeader } from "./HomeHeader";

type Props = Parameters<typeof HomeHeader>[0];

const render = (props: Partial<Props> = {}) =>
  renderToStaticMarkup(
    createElement(
      MemoryRouter,
      null,
      createElement(HomeHeader, {
        completeness: "42.2%",
        gaps: "759",
        hasWidgets: true,
        isEditMode: false,
        onAddWidget: () => {},
        onToggleEdit: () => {},
        onReset: () => {},
        ...props,
      }),
    ),
  );

describe("HomeHeader", () => {
  it("offers the layout commands once Home has widgets", () => {
    const html = render();
    expect(html).toContain("Add widget");
    expect(html).toContain("Edit layout");
    expect(html).not.toContain("Reset");
  });

  it("shows Reset and the drag hint only while editing", () => {
    const html = render({ isEditMode: true });
    expect(html).toContain("Reset");
    expect(html).toContain("Done");
    expect(html).toContain("drag an edge to resize");
    expect(html).not.toContain("Edit layout");
  });

  it("keeps only the title and the status links when Home has no widgets", () => {
    const html = render({ hasWidgets: false });
    expect(html).toContain(">Home</h2>");
    expect(html).toContain("42.2%");
    expect(html).not.toContain("Add widget");
  });

  it("links completeness and gaps to their workspaces", () => {
    const html = render();
    expect(html).toMatch(/href="\/settings\/cvm_financials"[^>]*>Completeness/);
    expect(html).toMatch(/href="\/empresas\/coverage\/prioritization"[^>]*>Gaps/);
  });
});
