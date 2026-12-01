import { Link } from "react-router-dom";

import { DEV_DESIGN_SYSTEM_PATH } from "@/lib/keyboard/devDesignSystemShortcut";

import { SectionFrame } from "../SectionFrame";
import type { DevPanelSection, DevPanelSectionProps } from "../sections";

export const DATA_OPS_PATH = "/dev/data-ops";

const LINK = { color: "var(--color-id-link)" };

function ToolsSection({ closePanel }: DevPanelSectionProps) {
  return (
    <SectionFrame title="Tools" wide>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm">
        <Link to={DEV_DESIGN_SYSTEM_PATH} style={LINK} onClick={closePanel}>
          Design system →
        </Link>
        <Link
          to={DATA_OPS_PATH}
          style={LINK}
          title="Reset the company universe or refresh jobs, simulate refresh outcomes, inspect raw state."
          onClick={() => {
            // The page stays hidden without this flag; opening it from the dev panel is the opt-in.
            window.localStorage?.setItem("cvm_dev_tools", "1");
            closePanel();
          }}
        >
          Data ops page →
        </Link>
      </div>
    </SectionFrame>
  );
}

export const section: DevPanelSection = { id: "tools", order: 900, Component: ToolsSection };
