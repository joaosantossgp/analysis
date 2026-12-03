import { Link } from "react-router-dom";

import { Button } from "@/components/ui/Button";

import { BoardFigure } from "./BoardFigure";
import { HomeStatus } from "./HomeHeader";

type Props = {
  completeness: string;
  gaps: string;
  onAddWidget: () => void;
  onLoadRecommended: () => void;
};

/**
 * Home with no widgets on a base that has statements: one centred group that fills the
 * screen, the words and commands beside the Board figure. It stacks when the window is narrow.
 */
export function HomeEmptyState({ completeness, gaps, onAddWidget, onLoadRecommended }: Props) {
  return (
    <div className="flex flex-1 flex-wrap items-center justify-center gap-x-10 gap-y-6 px-6 pb-8">
      <div className="max-w-[400px] shrink-0 space-y-5">
        <p className="font-mono text-2xs uppercase tracking-wider" style={{ color: "var(--color-text-tertiary)" }}>
          Home
        </p>
        <div className="space-y-2">
          <h2 className="text-3xl font-semibold" style={{ color: "var(--color-text-primary)" }}>Nothing on Home yet</h2>
          <p className="text-md" style={{ color: "var(--color-text-secondary)" }}>
            Add the widgets you want to check without opening each workspace.
          </p>
        </div>
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <Button variant="primary" size="md" onClick={onAddWidget}>Add widget</Button>
            <Button size="md" onClick={onLoadRecommended}>Use recommended layout</Button>
          </div>
          <Link to="/empresas" className="inline-block text-sm hover:underline" style={{ color: "var(--color-id-link)" }}>
            Open Companies →
          </Link>
        </div>
        <HomeStatus completeness={completeness} gaps={gaps} />
      </div>
      <BoardFigure className="min-w-[280px] max-w-[520px] flex-1" />
    </div>
  );
}
