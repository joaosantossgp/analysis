import { useEffect, useState } from "react";

import { whenBridgeReady } from "@/lib/bridge/adapter";
import { StateBanner } from "@/components/feedback/StateBanner";
import { useWorkspaceStatus } from "@/lib/api/updateBase";
import { useLocalDatabaseState } from "@/lib/api/localDatabase";
import { EmptyDatabaseHero } from "@/components/home/EmptyDatabaseHero";
import { HomeEmptyState } from "@/components/home/HomeEmptyState";
import { HomeHeader } from "@/components/home/HomeHeader";
import { showsHomeHero } from "@/lib/localDatabase/runStatus";
import { LocalDatabaseNotice } from "@/components/home/LocalDatabaseNotice";

/**
 * Home has no widgets until they are rebuilt (#750). Layouts saved before that stay in local
 * storage (`cvm:home:workspace:items:v4`, `cvm:home:workspace:config:v4`): nothing here reads or writes them.
 */
export function HomePage() {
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

  const { health, browserReason } = useWorkspaceStatus(bridgeReady);
  const localDatabase = useLocalDatabaseState();
  const databaseEmpty = showsHomeHero(localDatabase.data);
  const completeness = health && !databaseEmpty ? `${health.pct.toFixed(1)}%` : "—";
  const gaps = health && !databaseEmpty ? String(health.missing_cells) : "—";

  return (
    <section className="flex min-h-full flex-col gap-4">
      {browserReason ? (
        <StateBanner variant="browser-only" message={browserReason} />
      ) : null}

      {databaseEmpty ? <HomeHeader completeness={completeness} gaps={gaps} /> : null}

      <LocalDatabaseNotice />

      {/* The download hero leads on a database without statements; otherwise the landing fills the screen. */}
      {databaseEmpty ? <EmptyDatabaseHero /> : <HomeEmptyState completeness={completeness} gaps={gaps} />}
    </section>
  );
}
