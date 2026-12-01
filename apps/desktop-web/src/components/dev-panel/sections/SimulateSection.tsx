import { useQueryClient, type QueryClient } from "@tanstack/react-query";

import { activeSimulations, setSimulation, SIMULATIONS, useActiveSimulations } from "@/lib/bridge/simulations";

import { SectionFrame } from "../SectionFrame";
import type { DevPanelSection } from "../sections";

/** Turns a state simulation on or off and refetches open screens, so they follow without a restart. */
export function toggleSimulation(client: QueryClient, id: string): void {
  setSimulation(id, !activeSimulations().includes(id));
  void client.invalidateQueries();
}

function SimulateSection() {
  const client = useQueryClient();
  const active = useActiveSimulations();
  return (
    <SectionFrame title="Simulate">
      <div className="flex flex-wrap gap-1">
        {SIMULATIONS.map((simulation) => {
          const on = active.includes(simulation.id);
          return (
            <button
              key={simulation.id}
              type="button"
              aria-pressed={on}
              title={simulation.hint}
              onClick={() => toggleSimulation(client, simulation.id)}
              className="rounded-full px-2.5 text-sm"
              style={{
                lineHeight: "22px",
                cursor: "pointer",
                border: `1px solid ${on ? "var(--color-action-primary)" : "var(--color-border-default)"}`,
                background: on ? "var(--color-action-primary)" : "transparent",
                color: on ? "var(--color-text-inverse)" : "var(--color-text-primary)",
              }}
            >
              {simulation.label}
            </button>
          );
        })}
      </div>
    </SectionFrame>
  );
}

export const section: DevPanelSection = { id: "simulate", order: 400, Component: SimulateSection };
