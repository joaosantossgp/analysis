import type { ReactNode } from "react";

type Props = {
  on: boolean;
  /** Shown on hover. */
  title: string;
  onClick: () => void;
  children: ReactNode;
};

/** An on/off chip of a dev panel row (Simulate, Dev flags): filled while on. */
export function ToggleChip({ on, title, onClick, children }: Props) {
  return (
    <button
      type="button"
      aria-pressed={on}
      title={title}
      onClick={onClick}
      className="rounded-full px-2.5 text-sm"
      style={{
        lineHeight: "22px",
        cursor: "pointer",
        border: `1px solid ${on ? "var(--color-action-primary)" : "var(--color-border-default)"}`,
        background: on ? "var(--color-action-primary)" : "transparent",
        color: on ? "var(--color-text-inverse)" : "var(--color-text-primary)",
      }}
    >
      {children}
    </button>
  );
}
