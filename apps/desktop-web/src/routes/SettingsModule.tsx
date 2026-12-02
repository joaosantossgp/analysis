import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";

import { StateBanner } from "@/components/feedback/StateBanner";
import { queryState } from "@/components/settings/sheet/model";
import { SettingsSheetScreen } from "@/components/settings/sheet/SettingsSheetScreen";
import { fetchSettingsHealthSummary } from "@/lib/api/settingsHealth";
import { whenBridgeReady } from "@/lib/bridge/adapter";

/** Settings (#701): one sheet of data sources and the app, fed by the settings health summary. */
export function SettingsModule() {
  const [bridgeReady, setBridgeReady] = useState(false);

  useEffect(() => {
    let cancelled = false;
    whenBridgeReady().then(() => {
      if (!cancelled) setBridgeReady(true);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const summaryQuery = useQuery({
    queryKey: ["settings-health-summary"],
    queryFn: fetchSettingsHealthSummary,
    enabled: bridgeReady,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });

  const result = summaryQuery.data;
  const browserReason = result?.mode === "browser" ? result.reason : null;

  return (
    <SettingsSheetScreen
      summary={result?.summary ?? null}
      summaryRead={queryState(summaryQuery, bridgeReady)}
      bridgeReady={bridgeReady}
      banners={
        <>
          {browserReason ? <StateBanner variant="browser-only" message={browserReason} /> : null}
          {summaryQuery.isError ? (
            <StateBanner
              variant="error"
              title="Could not load Settings health"
              message={summaryQuery.error instanceof Error ? summaryQuery.error.message : String(summaryQuery.error)}
              onRetry={() => { void summaryQuery.refetch(); }}
            />
          ) : null}
        </>
      }
    />
  );
}
