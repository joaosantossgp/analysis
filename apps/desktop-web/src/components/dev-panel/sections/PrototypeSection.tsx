import { useState } from "react";
import { Link } from "react-router-dom";

import { Select } from "@/components/ui/Select";
import { choosePrototypeVariant, usePrototypeVariant } from "@/hooks/usePrototypeVariant";
import { PROTOTYPES } from "@/lib/prototypes";

import { SectionFrame } from "../SectionFrame";
import type { DevPanelSection } from "../sections";

const LINK = { color: "var(--color-id-link)", padding: "0 6px" };

function PrototypeControls() {
  const [id, setId] = useState(PROTOTYPES[0].id);
  const prototype = PROTOTYPES.find((p) => p.id === id) ?? PROTOTYPES[0];
  const { variants, route, screen } = prototype;
  const active = usePrototypeVariant(prototype.id) ?? variants[0];
  const step = (by: number) => variants[(variants.indexOf(active) + by + variants.length) % variants.length];

  function stepLink(by: number, glyph: string) {
    const key = step(by);
    return (
      <Link to={route} aria-label={`Show variant ${key}`} style={LINK} onClick={() => choosePrototypeVariant(prototype.id, key)}>
        {glyph}
      </Link>
    );
  }

  return (
    <>
      <div className="flex items-center gap-1.5 text-sm">
        <Select
          aria-label="Prototype to show"
          value={prototype.id}
          onChange={(event) => setId(event.target.value)}
          style={{ fontSize: "var(--text-sm)", padding: "3px 6px", minWidth: 0 }}
        >
          {PROTOTYPES.map((p) => (
            <option key={p.id} value={p.id}>
              {p.screen}
            </option>
          ))}
        </Select>
        {stepLink(-1, "‹")}
        <Link
          to={route}
          aria-label={`Open ${screen} on variant ${active}`}
          className="min-w-8 text-center"
          style={{ color: "var(--color-action-primary)" }}
        >
          {active}
        </Link>
        {stepLink(1, "›")}
      </div>
      <p className="text-sm" style={{ margin: 0, color: "var(--color-text-tertiary)" }}>
        {prototype.question}
      </p>
    </>
  );
}

function PrototypeSection() {
  return (
    <SectionFrame title="Prototype">
      {PROTOTYPES.length > 0 ? (
        <PrototypeControls />
      ) : (
        <p className="pt-1 text-sm" style={{ margin: 0, color: "var(--color-text-secondary)" }}>
          No prototype in this worktree. To add one, export <code>prototype</code> from a{" "}
          <code className="font-mono">&lt;Screen&gt;.prototype.ts</code> file next to the screen (docs/agents/skills.md).
        </p>
      )}
    </SectionFrame>
  );
}

export const section: DevPanelSection = { id: "prototype", order: 300, Component: PrototypeSection };
