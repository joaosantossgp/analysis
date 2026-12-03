import { useEffect, useRef } from "react";
import type { CSSProperties } from "react";

import HL from "@/lib/hairline/kernel.js";

import board from "./board.figure.js";

// The app's tokens in place of the kernel's own dark palette; the action orange is the one highlight.
const PALETTE = {
  "--hairline-plate": "var(--color-surface-1)",
  "--hairline-hi": "var(--color-action-primary)",
  "--hairline-edge": "var(--color-text-tertiary)",
  "--hairline-mid": "var(--color-text-disabled)",
  "--hairline-lo": "var(--color-border-strong)",
} as CSSProperties;

/**
 * Home's empty-state figure: a bare board of sockets with one loose tile that follows the
 * pointer. Decorative, so it carries a label and nothing depends on it. The kernel lands
 * motion at once under reduced motion and stops its loop while the figure is offscreen.
 */
export function BoardFigure({ className }: { className?: string }) {
  const stageRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const stage = stageRef.current;
    if (!stage) return;
    HL.inject(document);
    const svg = HL.mk("svg", { viewBox: "0 0 400 320", "aria-hidden": "true" }, stage);
    const figure = board.mount({ stage, svg, read: { textContent: null } }, board.range[1]);
    return () => {
      figure.destroy();
      svg.remove();
    };
  }, []);

  return (
    <div className={className}>
      <div
        ref={stageRef}
        data-hairline="board"
        role="img"
        aria-label="An empty board of sockets with one loose tile hovering over it"
        style={PALETTE}
      />
    </div>
  );
}
