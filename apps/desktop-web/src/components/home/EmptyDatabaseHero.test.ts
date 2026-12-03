import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { MOCK_LOCAL_DATABASE_STATES as S } from "@/lib/bridge/mockLocalDatabase";

import { EmptyDatabaseHero } from "./EmptyDatabaseHero";

function render(state: unknown) {
  const client = new QueryClient();
  client.setQueryData(["local-database-state"], state);
  return renderToStaticMarkup(
    createElement(QueryClientProvider, { client },
      createElement(MemoryRouter, null, createElement(EmptyDatabaseHero, { completeness: "—", gaps: "—" }))),
  );
}

describe("EmptyDatabaseHero", () => {
  it("offers the first download on an empty database", () => {
    expect(render(S.empty)).toContain("No CVM data on this computer yet");
  });

  it("draws one figure per state", () => {
    const upgrade = { ...S.empty, upgrade: { required: true, backup: null } };
    expect(render(S.empty)).toContain('data-hairline="shelf"');
    expect(render(S.files)).toContain('data-hairline="belt"');
    expect(render(S.failed)).toContain('data-hairline="jam"');
    expect(render(upgrade)).toContain('data-hairline="mould"');
  });

  it("names the download's source everywhere but on the upgrade", () => {
    const upgrade = { ...S.empty, upgrade: { required: true, backup: null } };
    expect(render(S.empty)).toContain("Official CVM");
    expect(render(upgrade)).not.toContain("Official CVM");
  });

  it("shows completeness and gaps in the block", () => {
    expect(render(S.empty)).toMatch(/Completeness <span[^>]*>—/);
  });

  // #750: Home has no widgets, so the hero offers the data action alone.
  it("offers no layout action", () => {
    const html = render(S.empty);
    expect(html).not.toContain("Load recommended layout");
    expect(html).not.toContain("Choose widgets");
  });

  // #579: the first companies land long before the first full run ends.
  it("stays during the first data update after statements start landing", () => {
    const firstRun = { ...S.updating, has_statements: true, last_full_update_at: null, last_run: null };
    const html = render(firstRun);
    expect(html).toContain("Getting CVM data");
    expect(html).toContain("162 of 438");
  });

  it("is absent during later data updates and on a populated database", () => {
    expect(render(S.updating)).toBe("");
    expect(render(S.current)).toBe("");
  });
});
