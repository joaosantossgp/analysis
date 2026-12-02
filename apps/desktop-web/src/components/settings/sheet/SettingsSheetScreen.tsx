import { useEffect, type ReactNode } from "react";
import { useNavigate, useParams } from "react-router-dom";

import type { SettingsHealthSummary } from "@/lib/bridge/types";

import { useAppRows } from "./appRows";
import type { Tone } from "./model";
import { SettingsSheet } from "./SettingsSheet";
import { useSourceRows } from "./sources";

// Today's Settings sections and the row each one lands on. `/settings/<row id>` covers every other row.
const SECTION_ROW: Record<string, string> = {
  data: "cvm_financials",
  storage: "storage",
  imports: "ccee_plant_files",
  "indicator-sources": "aneel_distribution",
  app: "app-updates",
  diagnostics: "diagnostics",
};

/** The row whose Details the route opens, or null for the plain sheet. */
export function settingsRowForRoute(section: string, item?: string): string | null {
  return item ?? SECTION_ROW[section] ?? null;
}

/** Settings v2 (#701): the control sheet, with the open fold owned by the route. */
export function SettingsSheetScreen({
  section,
  summary,
  summaryRead,
  bridgeReady,
  banners,
}: {
  section: string;
  summary: SettingsHealthSummary | null;
  summaryRead: { state: string; tone: Tone } | null;
  bridgeReady: boolean;
  banners?: ReactNode;
}) {
  const { item } = useParams();
  const navigate = useNavigate();
  const rows = [...useSourceRows({ summary, summaryRead, bridgeReady }), ...useAppRows({ summary, summaryRead, bridgeReady })];
  const openId = settingsRowForRoute(section, item);

  // A deep link (or a newly opened fold) brings its row into view.
  useEffect(() => {
    if (openId) document.getElementById(`settings-${openId}`)?.scrollIntoView({ block: "nearest" });
  }, [openId]);

  return (
    <SettingsSheet
      rows={rows}
      openId={openId}
      onToggle={(id) => navigate(id === openId ? "/settings" : `/settings/${id}`, { replace: true })}
      banners={banners}
    />
  );
}
