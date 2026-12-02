import { describe, expect, it } from "vitest";

import { historyRangeOf, historyRangeYears } from "@/components/settings/sheet/historyRange";
import { SOURCES } from "@/components/settings/sheet/sources";
import { subNavFor } from "@/components/shell/SubNav";
import { SETTINGS_REDIRECTS } from "@/lib/settingsNav";

const ROWS = new Set([...SOURCES.map((source) => source.id), "app-updates", "storage", "diagnostics"]);

describe("Settings routes", () => {
  it("has no tabs: Settings is one sheet", () => {
    for (const pathname of ["/settings", "/settings/cvm_financials", "/settings/diagnostics"]) {
      expect(subNavFor(pathname, {}, null)).toEqual([]);
    }
  });

  it.each([
    ["/settings/data", "/settings/cvm_financials"],
    ["/settings/updates", "/settings/cvm_financials"],
    ["/settings/health", "/settings/cvm_financials"],
    ["/settings/coverage", "/settings/cvm_financials"],
    ["/atualizar-base", "/settings/cvm_financials"],
    ["/company-universe", "/settings/cvm_financials"],
    ["/data-coverage", "/settings/cvm_financials"],
    ["/settings/sources", "/settings"],
    ["/settings/imports", "/settings/ccee_plant_files"],
    ["/settings/indicator-sources", "/settings/aneel_distribution"],
    ["/settings/app", "/settings/app-updates"],
    ["/status", "/settings/diagnostics"],
  ])("sends the retired route %s to %s", (from, to) => {
    expect(SETTINGS_REDIRECTS[from]).toBe(to);
  });

  it("only redirects to the sheet or one of its rows", () => {
    for (const to of Object.values(SETTINGS_REDIRECTS)) {
      const row = to.replace(/^\/settings\/?/, "");
      expect(row === "" || ROWS.has(row), to).toBe(true);
    }
  });

  it("keeps Storage and Diagnostics at their old addresses, which are now their rows", () => {
    expect(ROWS.has("storage")).toBe(true);
    expect(ROWS.has("diagnostics")).toBe(true);
  });
});

describe("History range", () => {
  it("maps each preference to the years the data update fetches", () => {
    expect(historyRangeYears("3", 2026)).toEqual({ start_year: 2024, end_year: 2026 });
    expect(historyRangeYears("5", 2026)).toEqual({ start_year: 2022, end_year: 2026 });
    expect(historyRangeYears("10", 2026)).toEqual({ start_year: 2017, end_year: 2026 });
    expect(historyRangeYears("2010", 2026)).toEqual({ start_year: 2010, end_year: 2026 });
  });

  it("recognizes stored ranges and keeps unknown ones visible as custom", () => {
    expect(historyRangeOf({ start_year: 2022, end_year: 2026 }, 2026)).toBe("5");
    expect(historyRangeOf({ start_year: 2010, end_year: 2026 }, 2026)).toBe("2010");
    expect(historyRangeOf({ start_year: 2015, end_year: 2020 }, 2026)).toBe("custom");
  });
});
