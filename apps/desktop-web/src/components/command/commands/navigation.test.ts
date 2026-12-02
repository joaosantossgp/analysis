import { describe, expect, it, vi } from "vitest";

import { buildNavigationCommands } from "./navigation";

describe("navigation commands", () => {
  it("opens Data completeness in the CVM statements row, not the retired Data Updates page", () => {
    const navigate = vi.fn();
    const commands = buildNavigationCommands(navigate);

    expect(commands.map((command) => command.label)).not.toContain("Data Updates");
    expect(commands.some((command) => command.secondary === "/settings/updates")).toBe(false);

    const command = commands.find((item) => item.label === "Data completeness");
    expect(command?.secondary).toBe("/settings/cvm_financials");
    command?.run();
    expect(navigate).toHaveBeenCalledWith("/settings/cvm_financials");
  });

  it("points every Settings command at the sheet or one of its rows", () => {
    const rows = new Set(["cvm_financials", "app-updates", "storage", "diagnostics"]);
    for (const command of buildNavigationCommands(vi.fn())) {
      if (!command.secondary?.startsWith("/settings")) continue;
      const row = command.secondary.replace(/^\/settings\/?/, "");
      expect(row === "" || rows.has(row), command.secondary).toBe(true);
    }
  });
});
