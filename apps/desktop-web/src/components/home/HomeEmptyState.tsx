import { useNavigate } from "react-router-dom";

import { Button } from "@/components/ui/Button";

import { BoardFigure } from "./BoardFigure";
import { HomeStatus } from "./HomeHeader";

type Props = {
  completeness: string;
  gaps: string;
};

/**
 * Home on a database that has statements: one centred group that fills the screen, the words
 * and the way into Companies beside the Board figure. It stacks when the window is narrow.
 */
export function HomeEmptyState({ completeness, gaps }: Props) {
  const navigate = useNavigate();
  return (
    <div className="flex flex-1 flex-wrap items-center justify-center gap-x-10 gap-y-6 px-6 pb-8">
      <div className="max-w-[400px] shrink-0 space-y-5">
        <p className="font-mono text-2xs uppercase tracking-wider" style={{ color: "var(--color-text-tertiary)" }}>
          Home
        </p>
        <div className="space-y-2">
          <h2 className="text-3xl font-semibold" style={{ color: "var(--color-text-primary)" }}>Nothing on Home yet</h2>
          <p className="text-md" style={{ color: "var(--color-text-secondary)" }}>
            Open Companies to find a company and work on it.
          </p>
        </div>
        <Button variant="primary" size="md" onClick={() => navigate("/empresas")}>Open Companies</Button>
        <HomeStatus completeness={completeness} gaps={gaps} />
      </div>
      <BoardFigure className="min-w-[280px] max-w-[520px] flex-1" />
    </div>
  );
}
