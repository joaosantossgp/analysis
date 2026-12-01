import { SIMULATIONS, useActiveSimulations } from "@/lib/bridge/simulations";

/**
 * Active dev overrides, one entry per kind, each naming what is on. A new
 * kind (dev flags, #693) joins as one more entry here.
 */
export function useDevOverrides(): { kind: string; names: string[] }[] {
  const simulations = useActiveSimulations();
  return [
    { kind: "Simulating", names: SIMULATIONS.filter((s) => simulations.includes(s.id)).map((s) => s.label) },
  ].filter((override) => override.names.length > 0);
}

/** Status strip badge (dev builds only) so a simulated state is never taken for a real one. */
export function DevOverridesBadge() {
  const overrides = useDevOverrides();
  if (overrides.length === 0) return null;
  return (
    <span style={{ color: "var(--color-state-warn)" }}>
      <span aria-hidden="true">▲</span> {overrides.map((o) => `${o.kind}: ${o.names.join(", ")}`).join(" · ")}
    </span>
  );
}
