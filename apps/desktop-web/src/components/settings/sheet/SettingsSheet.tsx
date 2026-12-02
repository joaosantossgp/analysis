import type { ReactNode } from "react";

import { PageHeader } from "@/components/PageHeader";

import { DetailBoundary, Dot } from "./atoms";
import { GROUPS, needsAttention, type SettingRow } from "./model";

/**
 * The Settings control sheet: one screen, one row per item, one Details fold
 * open at a time (`openId`, owned by the route). Layout only; rows come from
 * the row hooks.
 */
export function SettingsSheet({
  rows,
  openId,
  onToggle,
  banners,
}: {
  rows: SettingRow[];
  openId: string | null;
  onToggle: (id: string) => void;
  /** Screen-wide problems (browser mode, health summary failed), above the groups. */
  banners?: ReactNode;
}) {
  const attention = rows.filter(needsAttention).length;
  return (
    <section className="mx-auto max-w-[1180px] space-y-5">
      <PageHeader
        title="Settings"
        subtitle="Data sources and the app on this computer. Data updates run from the Data panel in the top bar."
        actions={
          <span className="text-xs" style={{ color: "var(--color-text-secondary)" }}>
            {attention === 0 ? "Everything current" : attention === 1 ? "1 item needs attention" : `${attention} items need attention`}
          </span>
        }
      />
      {banners}
      {GROUPS.map((group) => {
        const groupRows = rows.filter((row) => row.group === group);
        if (groupRows.length === 0) return null;
        return (
          <div key={group} role="group" aria-label={group}>
            <h3 className="mb-1 px-1 text-[11px] font-medium uppercase tracking-wide" style={{ color: "var(--color-text-tertiary)" }}>
              {group}
            </h3>
            <div className="rounded-md border" style={{ borderColor: "var(--color-border-subtle)", background: "var(--color-surface-1)" }}>
              {groupRows.map((row, index) => (
                <div key={row.id} id={`settings-${row.id}`} style={index ? { borderTop: "1px solid var(--color-border-subtle)" } : undefined}>
                  <div className="grid items-center gap-3 px-3 py-2 text-sm" style={{ gridTemplateColumns: "13rem minmax(0,1fr) 6rem auto" }}>
                    <div className="min-w-0">
                      <div className="truncate" style={{ color: "var(--color-text-primary)" }}>{row.label}</div>
                      <div className="truncate text-[11px]" style={{ color: "var(--color-text-tertiary)" }}>{row.meta}</div>
                    </div>
                    <div className="flex min-w-0 items-center gap-2" title={row.state}>
                      <Dot tone={row.tone} />
                      <span className="truncate text-xs" style={{ color: "var(--color-text-secondary)" }}>{row.state}</span>
                    </div>
                    <span className="text-right text-[11px]" style={{ color: "var(--color-text-tertiary)" }} title="Last updated">
                      {row.updated}
                    </span>
                    <div className="flex items-center justify-end gap-2">
                      {row.control}
                      {row.action}
                      <button
                        type="button"
                        aria-expanded={openId === row.id}
                        aria-controls={`settings-${row.id}-details`}
                        onClick={() => onToggle(row.id)}
                        className="whitespace-nowrap rounded px-1.5 py-0.5 text-xs"
                        style={{ color: openId === row.id ? "var(--color-action-primary)" : "var(--color-id-link)" }}
                      >
                        {openId === row.id ? "Hide ▴" : "Details ▾"}
                      </button>
                    </div>
                  </div>
                  {openId === row.id ? <Fold row={row} /> : null}
                </div>
              ))}
            </div>
          </div>
        );
      })}
    </section>
  );
}

/** The one fold: help line, the row's sections in a grid, then its own view if it has one. */
function Fold({ row }: { row: SettingRow }) {
  return (
    <div
      id={`settings-${row.id}-details`}
      className="space-y-3 px-3 pb-4 pt-3"
      style={{ borderTop: "1px dashed var(--color-border-subtle)", background: "var(--color-surface-2)" }}
    >
      <p className="text-xs" style={{ color: "var(--color-text-tertiary)" }}>{row.help}</p>
      <DetailBoundary>
        <div className="grid gap-x-6 gap-y-4 text-xs" style={{ gridTemplateColumns: "repeat(auto-fit, minmax(14rem, 1fr))" }}>
          {row.sections.map((section) => (
            <section key={section.title} className="min-w-0">
              <h4 className="mb-1.5 text-[10px] font-medium uppercase tracking-wide" style={{ color: "var(--color-text-tertiary)" }}>
                {section.title}
              </h4>
              {section.body}
            </section>
          ))}
        </div>
      </DetailBoundary>
      {row.view ? (
        <section className="space-y-2 pt-3" style={{ borderTop: "1px solid var(--color-border-subtle)" }}>
          <h4 className="text-[10px] font-medium uppercase tracking-wide" style={{ color: "var(--color-text-tertiary)" }}>{row.view.label}</h4>
          <DetailBoundary>{row.view.render()}</DetailBoundary>
        </section>
      ) : null}
    </div>
  );
}
