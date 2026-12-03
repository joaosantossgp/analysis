import { useEffect, useRef } from "react";
import type { CSSProperties } from "react";

import { useFigureMotion } from "@/lib/figureMotion";
import HL from "@/lib/hairline/kernel.js";
import type { HairlineFigure as Figure } from "@/lib/hairline/kernel.js";

import board from "./board.figure.js";

// The app's tokens in place of the kernel's own dark palette; the action orange is the one highlight.
const PALETTE = {
  "--hairline-plate": "var(--color-surface-1)",
  "--hairline-hi": "var(--color-action-primary)",
  "--hairline-edge": "var(--color-text-tertiary)",
  "--hairline-mid": "var(--color-text-disabled)",
  "--hairline-lo": "var(--color-border-strong)",
} as CSSProperties;

type Props = { figure: Figure; label: string; className?: string };

/**
 * One Hairline figure in the app's palette. Decorative, so it carries a label and nothing
 * depends on it. The kernel lands motion at once under reduced motion and stops its loop
 * while the figure is offscreen.
 */
export function HairlineFigure({ figure, label, className }: Props) {
  const stageRef = useRef<HTMLDivElement>(null);
  const motion = useFigureMotion();

  useEffect(() => {
    const stage = stageRef.current;
    if (!stage) return;
    HL.inject(document);
    const svg = HL.mk("svg", { viewBox: "0 0 400 320", "aria-hidden": "true" }, stage);
    const mounted = figure.mount({ stage, svg, read: { textContent: null } }, figure.range[1]);
    // The kernel reads the system setting when the figure registers; the app's own choice goes on top.
    HL.setReducedMotion(motion === "system" && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
    return () => {
      mounted.destroy();
      svg.remove();
    };
  }, [figure, motion]);

  return (
    <div className={className}>
      <div ref={stageRef} data-hairline={figure.name} role="img" aria-label={label} style={PALETTE} />
    </div>
  );
}

/** Home's empty-state figure: a bare board of sockets with one loose tile that follows the pointer. */
export function BoardFigure({ className }: { className?: string }) {
  return <HairlineFigure figure={board} label="An empty board of sockets with one loose tile hovering over it" className={className} />;
}
