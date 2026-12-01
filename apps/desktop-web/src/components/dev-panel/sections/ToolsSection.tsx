import { Link } from "react-router-dom";

import { DEV_DESIGN_SYSTEM_PATH } from "@/lib/keyboard/devDesignSystemShortcut";

import { SectionFrame } from "../SectionFrame";
import type { DevPanelSection, DevPanelSectionProps } from "../sections";

const LINK = { color: "var(--color-id-link)" };

function ToolsSection({ closePanel }: DevPanelSectionProps) {
  return (
    <SectionFrame title="Tools" wide>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
        <Link to={DEV_DESIGN_SYSTEM_PATH} style={LINK} onClick={closePanel}>
          Design system →
        </Link>
      </div>
    </SectionFrame>
  );
}

export const section: DevPanelSection = { id: "tools", order: 900, Component: ToolsSection };
