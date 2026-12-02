import { expect, it } from "vitest";

import { createMockBridge } from "./mock";

// Settings reads that dev:mock must answer (#702).
it("answers the B3 classification status read", async () => {
  const status = await createMockBridge().get_b3_classification_status!();
  expect(status.ok).toBe(true);
  expect(status.last_run?.finished_at).toBeTruthy();
  expect(status.stored_companies).toBeGreaterThan(0);
});

it("reports every settings health segment the desktop bridge reports", async () => {
  const summary = await createMockBridge().get_settings_health_summary!();
  expect(summary.segments.map((s) => s.id).sort()).toEqual(
    ["cvm_financials", "cvm_registry", "distribution", "energy_macro", "market_data", "plant_parcels", "sin"],
  );
});
