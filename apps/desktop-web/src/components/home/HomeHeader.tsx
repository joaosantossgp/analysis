import { Link } from "react-router-dom";

type Props = {
  /** Completeness of the local base, already formatted; an em dash while unknown. */
  completeness: string;
  /** Count of missing cells, already formatted; an em dash while unknown. */
  gaps: string;
};

/** Completeness and Gaps of the local base, each linking to the workspace that explains it. */
export function HomeStatus({ completeness, gaps }: Props) {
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

/** Home's header while the download hero leads: the title and the base status. */
export function HomeHeader({ completeness, gaps }: Props) {
  return (
    <header className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
      <h2 className="text-lg font-semibold" style={{ color: "var(--color-text-primary)" }}>Home</h2>
      <HomeStatus completeness={completeness} gaps={gaps} />
    </header>
  );
}
