import { useEffect, type ReactNode } from "react";
import { useNavigate, useParams } from "react-router-dom";

import type { SettingsHealthSummary } from "@/lib/bridge/types";

import { useAppRows } from "./appRows";
import type { Tone } from "./model";
import { SettingsSheet } from "./SettingsSheet";
import { useSourceRows } from "./sources";

/** Settings (#701): the control sheet. The route owns the open fold: `/settings/<row id>`. */
export function SettingsSheetScreen({
  summary,
  summaryRead,
  bridgeReady,
  banners,
}: {
  summary: SettingsHealthSummary | null;
  summaryRead: { state: string; tone: Tone } | null;
  bridgeReady: boolean;
  banners?: ReactNode;
}) {
  const { item } = useParams();
  const navigate = useNavigate();
  const rows = [...useSourceRows({ summary, summaryRead, bridgeReady }), ...useAppRows({ summary, summaryRead, bridgeReady })];
  const openId = item ?? null;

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
