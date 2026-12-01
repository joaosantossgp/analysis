import { useActiveDevFlags } from "@/hooks/useDevFlag";
import { SIMULATIONS, useActiveSimulations } from "@/lib/bridge/simulations";

/** Active dev overrides, one entry per kind, each naming what is on. A new kind joins as one more entry here. */
export function useDevOverrides(): { kind: string; names: string[] }[] {
  const simulations = useActiveSimulations();
  const flags = useActiveDevFlags();
  return [
    { kind: "Simulating", names: SIMULATIONS.filter((s) => simulations.includes(s.id)).map((s) => s.label) },
    { kind: "Dev flags", names: flags.map((flag) => flag.label) },
  ].filter((override) => override.names.length > 0);
}

/** Status strip badge (dev builds only) so a simulated state or an unfinished feature is never taken for the real app. */
export function DevOverridesBadge() {
  const overrides = useDevOverrides();
  if (overrides.length === 0) return null;
  return (
    <span style={{ color: "var(--color-state-warn)" }}>
      <span aria-hidden="true">▲</span> {overrides.map((o) => `${o.kind}: ${o.names.join(", ")}`).join(" · ")}
    </span>
  );
}
