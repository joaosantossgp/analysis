import { Link } from "react-router-dom";

import { Button } from "@/components/ui/Button";

type StatusProps = {
  /** Completeness of the local base, already formatted; an em dash while unknown. */
  completeness: string;
  /** Count of missing cells, already formatted; an em dash while unknown. */
  gaps: string;
};

/** Completeness and Gaps of the local base, each linking to the workspace that explains it. */
export function HomeStatus({ completeness, gaps }: StatusProps) {
  return (
    <span className="flex items-center gap-3 text-xs" style={{ color: "var(--color-text-tertiary)" }}>
      <Link to="/settings/cvm_financials" className="hover:underline">
        Completeness <span className="font-mono" style={{ color: "var(--color-text-secondary)" }}>{completeness}</span>
      </Link>
      <Link to="/empresas/coverage/prioritization" className="hover:underline">
        Gaps <span className="font-mono" style={{ color: "var(--color-text-secondary)" }}>{gaps}</span>
      </Link>
    </span>
  );
}

type Props = StatusProps & {
  hasWidgets: boolean;
  isEditMode: boolean;
  onAddWidget: () => void;
  onToggleEdit: () => void;
  onReset: () => void;
};

/** Home's header: the title, the base status, and the layout commands once there is a layout to change. */
export function HomeHeader({ completeness, gaps, hasWidgets, isEditMode, onAddWidget, onToggleEdit, onReset }: Props) {
  return (
    <header className="flex flex-wrap items-center justify-between gap-3">
      <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
        <h2 className="text-lg font-semibold" style={{ color: "var(--color-text-primary)" }}>Home</h2>
        <HomeStatus completeness={completeness} gaps={gaps} />
      </div>
      {hasWidgets ? (
        <div className="flex flex-wrap items-center gap-2">
          {isEditMode ? (
            <>
              <span className="text-xs" style={{ color: "var(--color-text-tertiary)" }}>
                Drag a header to move · drag an edge to resize
              </span>
              <Button variant="ghost" onClick={onReset}>Reset</Button>
            </>
          ) : null}
          <Button onClick={onAddWidget}>Add widget</Button>
          <Button variant={isEditMode ? "primary" : "secondary"} onClick={onToggleEdit}>
            {isEditMode ? "Done" : "Edit layout"}
          </Button>
        </div>
      ) : null}
    </header>
  );
}
