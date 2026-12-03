import { Link } from "react-router-dom";

import { DataAction } from "@/components/shell/DataAction";
import { useLocalDatabaseState, useOnline } from "@/lib/api/localDatabase";
import type { HairlineFigure as Figure } from "@/lib/hairline/kernel.js";
import { describeLocalDatabaseState } from "@/lib/localDatabase/describe";
import { openDataPanel } from "@/lib/localDatabase/panel";
import { showsHomeHero } from "@/lib/localDatabase/runStatus";

import { HairlineFigure } from "./BoardFigure";
import { HomeStatus } from "./HomeStatus";
import belt from "./belt.figure.js";
import jam from "./jam.figure.js";
import mould from "./mould.figure.js";
import shelf from "./shelf.figure.js";

type Props = { completeness: string; gaps: string };

/**
 * Home while the local database has no statements, drawn like the landing: the words and the
 * data action on the left, one figure per state on the right. It stacks when the window is narrow.
 */
export function EmptyDatabaseHero({ completeness, gaps }: Props) {
  const { data } = useLocalDatabaseState();
  const online = useOnline();
  if (!data || !showsHomeHero(data)) return null;

  const d = describeLocalDatabaseState(data, { online });
  const running = data.state === "files" || data.state === "updating";
  const upgrade = !running && !!data.upgrade?.required;
  const failed = !running && !upgrade && data.state === "failed";
  const title = running
    ? "Getting CVM data"
    : upgrade
      ? "This database needs an upgrade"
      : failed
        ? "The download didn't finish"
        : "No CVM data on this computer yet";
  const [figure, label]: [Figure, string] = running
    ? [belt, "A conveyor carrying boxes from one hood to the next"]
    : upgrade
      ? [mould, "Round blocks taking turns to become square over a tray of square sockets"]
      : failed
        ? [jam, "A conveyor broken in two, with a box falling into the gap"]
        : [shelf, "Bare shelves under a cobweb, with a fly around them"];

  return (
    <div className="flex flex-1 flex-wrap items-center justify-center gap-x-10 gap-y-6 px-6 pb-8">
      <section aria-labelledby="empty-database-title" className="max-w-[400px] shrink-0 space-y-5">
        <p className="font-mono text-2xs uppercase tracking-wider" style={{ color: "var(--color-text-tertiary)" }}>
          Local database · {d.short.toLowerCase()}
        </p>
        <div className="space-y-2">
          <h2 id="empty-database-title" className="text-3xl font-semibold" style={{ color: "var(--color-text-primary)" }}>
            {title}
          </h2>
          {running ? (
            <p className="text-md" style={{ color: "var(--color-text-primary)" }}>{d.headline}</p>
          ) : null}
          <p className="text-md" style={{ color: "var(--color-text-secondary)" }}>{d.detail}</p>
        </div>
        {d.percent != null ? (
          <div aria-hidden="true" style={{ height: 6, background: "var(--color-surface-4)", borderRadius: 2, overflow: "hidden" }}>
            <div style={{ width: `${d.percent}%`, height: "100%", background: "var(--color-id-ticker)", transition: "width 180ms ease" }} />
          </div>
        ) : null}
        <div className="flex flex-wrap items-center gap-4">
          <DataAction state={data} online={online} context="inline" size="md" onViewProgress={openDataPanel} />
          {running ? (
            <Link to="/empresas" className="text-sm hover:underline" style={{ color: "var(--color-id-link)" }}>
              Open Companies to watch progress →
            </Link>
          ) : null}
        </div>
        {/* The source line describes the download, so the upgrade leaves it out. */}
        {upgrade ? null : (
          <p className="font-mono text-2xs" style={{ color: "var(--color-text-tertiary)" }}>
            Official CVM · DFP, ITR · every active company
          </p>
        )}
        <HomeStatus completeness={completeness} gaps={gaps} />
      </section>
      <HairlineFigure key={figure.name} figure={figure} label={label} className="min-w-[280px] max-w-[520px] flex-1" />
    </div>
  );
}
