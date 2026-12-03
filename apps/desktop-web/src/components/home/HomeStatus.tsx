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
