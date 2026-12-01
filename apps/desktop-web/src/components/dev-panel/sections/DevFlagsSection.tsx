import { setDevFlag, useActiveDevFlags } from "@/hooks/useDevFlag";
import { DEV_FLAGS } from "@/lib/devFlags";

import { SectionFrame } from "../SectionFrame";
import type { DevPanelSection } from "../sections";
import { ToggleChip } from "../ToggleChip";

function DevFlagsSection() {
  const active = useActiveDevFlags();
  return (
    <SectionFrame title="Dev flags">
      {DEV_FLAGS.length > 0 ? (
        <div className="flex flex-wrap gap-1">
          {DEV_FLAGS.map((flag) => {
            const on = active.some((a) => a.id === flag.id);
            return (
              <ToggleChip key={flag.id} on={on} title={`Owning issue #${flag.issue}`} onClick={() => setDevFlag(flag.id, !on)}>
                {flag.label}
              </ToggleChip>
            );
          })}
        </div>
      ) : (
        <p className="pt-1 text-sm" style={{ margin: 0, color: "var(--color-text-secondary)" }}>
          No dev flag declared. To declare one, add it to <code>DEV_FLAGS</code> in{" "}
          <code className="font-mono">src/lib/devFlags.ts</code> and read it with <code>useDevFlag(id)</code>.
        </p>
      )}
    </SectionFrame>
  );
}

export const section: DevPanelSection = { id: "dev-flags", order: 500, Component: DevFlagsSection };
