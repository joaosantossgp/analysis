/**
 * Retired routes and the Settings row each one opens now. Settings is one sheet
 * (#701): `/settings/<row id>` opens that row's Details. Data updates stay in
 * the shell's Data panel (ADR 0010).
 */
export const SETTINGS_REDIRECTS: Record<string, string> = {
  "/settings/data": "/settings/cvm_financials",
  "/settings/updates": "/settings/cvm_financials",
  "/settings/health": "/settings/cvm_financials",
  "/settings/coverage": "/settings/cvm_financials",
  "/settings/sources": "/settings",
  "/settings/imports": "/settings/ccee_plant_files",
  "/settings/indicator-sources": "/settings/aneel_distribution",
  "/settings/app": "/settings/app-updates",
  "/atualizar-base": "/settings/cvm_financials",
  "/company-universe": "/settings/cvm_financials",
  "/data-coverage": "/settings/cvm_financials",
  "/status": "/settings/diagnostics",
};
