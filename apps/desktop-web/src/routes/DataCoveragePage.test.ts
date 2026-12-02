import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { expect, it } from "vitest";

import { createMockBridge } from "@/lib/bridge/mock";
import { DataCoveragePage } from "./DataCoveragePage";

it("renders the completeness table from the dev mock fixture (#702)", async () => {
  const data = await createMockBridge().get_data_coverage!({});
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  client.setQueryData(["data-coverage"], { mode: "desktop", data });

  const html = renderToStaticMarkup(
    createElement(QueryClientProvider, { client }, createElement(MemoryRouter, {}, createElement(DataCoveragePage))),
  );

  // The default "All issues" filter lists every company that is not complete.
  const issues = data.rows.filter((row) => row.status !== "complete");
  expect(issues.length).toBeGreaterThan(0);
  for (const row of issues) expect(html).toContain(row.company_name);
  client.clear();
});
