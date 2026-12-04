import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MemoryRouter } from "react-router-dom";
import { expect, it } from "vitest";

import { TopBar } from "./TopBar";

function render() {
  return renderToStaticMarkup(createElement(QueryClientProvider, { client: new QueryClient() },
    createElement(MemoryRouter, null, createElement(TopBar))));
}

it("shows the Ponte mark before the wordmark, as docs/BRAND.md draws it", () => {
  const html = render();
  const brand = html.slice(0, html.indexOf("ANALYTICS") + "ANALYTICS".length);

  // Ponte: the middle column floats from the top of the first (y=34) to the top of the third (y=10).
  expect(brand).toContain('<rect x="10" y="34" width="12" height="20" rx="2.5" fill="var(--color-text-primary)"></rect>');
  expect(brand).toContain('<rect x="26" y="10" width="12" height="24" rx="2.5" fill="var(--color-text-primary)"></rect>');
  expect(brand).toContain('<rect x="42" y="10" width="12" height="44" rx="2.5" fill="var(--color-action-primary)"></rect>');
  expect(brand).toMatch(/<svg[^>]*width="18"[^>]*height="18"[^>]*aria-hidden="true"/);
});

it("sets the wordmark in Inter SemiBold with the brand tracking, not in mono", () => {
  const html = render();
  const wordmark = html.match(/<span[^>]*>ANALYTICS<\/span>/)?.[0] ?? "";

  expect(wordmark).toContain("font-semibold");
  expect(wordmark).toContain("tracking-[0.13em]");
  expect(html.slice(0, html.indexOf("ANALYTICS"))).not.toContain("font-mono");
});
