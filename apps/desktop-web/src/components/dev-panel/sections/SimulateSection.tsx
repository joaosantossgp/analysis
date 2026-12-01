import { useQueryClient, type QueryClient } from "@tanstack/react-query";

import { activeSimulations, setSimulation, SIMULATIONS, useActiveSimulations } from "@/lib/bridge/simulations";

import { SectionFrame } from "../SectionFrame";
import type { DevPanelSection } from "../sections";
import { ToggleChip } from "../ToggleChip";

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
          return (
            <ToggleChip
              key={simulation.id}
              on={active.includes(simulation.id)}
              title={simulation.hint}
              onClick={() => toggleSimulation(client, simulation.id)}
            >
              {simulation.label}
            </ToggleChip>
          );
        })}
      </div>
    </SectionFrame>
  );
}

export const section: DevPanelSection = { id: "simulate", order: 400, Component: SimulateSection };
