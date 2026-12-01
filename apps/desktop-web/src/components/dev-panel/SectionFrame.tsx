import type { ReactNode } from "react";

type Props = {
  title: string;
  /** Span the whole row with no label column, e.g. for folds and links. */
  wide?: boolean;
  children: ReactNode;
};

/** One row of the dev panel control sheet: a label column, then the row's state and actions. */
export function SectionFrame({ title, wide = false, children }: Props) {
  const border = { borderTop: "1px solid var(--color-border-subtle)" };
  if (wide) {
    return (
      <section aria-label={title} className="flex flex-col gap-1.5 px-3 py-2" style={border}>
        {children}
      </section>
    );
  }
  return (
    <section
      aria-label={title}
      className="grid items-start gap-x-3 px-3 py-2"
      style={{ ...border, gridTemplateColumns: "84px minmax(0, 1fr)" }}
    >
      <h3 className="pt-1 text-sm font-normal" style={{ margin: 0, color: "var(--color-text-secondary)" }}>
        {title}
      </h3>
      <div className="flex min-w-0 flex-col gap-1.5">{children}</div>
    </section>
  );
}
