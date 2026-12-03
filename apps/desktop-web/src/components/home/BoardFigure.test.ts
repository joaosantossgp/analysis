import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { BoardFigure } from "./BoardFigure";

describe("BoardFigure", () => {
  it("renders a labelled stage for the figure", () => {
    const html = renderToStaticMarkup(createElement(BoardFigure));
    expect(html).toContain('data-hairline="board"');
    expect(html).toMatch(/role="img" aria-label="[^"]+"/);
  });

  it("loads the figure on the vendored kernel without a DOM", async () => {
    const { default: board } = await import("./board.figure.js");
    expect(typeof board.mount).toBe("function");
    expect(board.range).toHaveLength(3);
  });
});
