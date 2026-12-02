import type { ReactNode } from "react";

import type { SettingsHealthStatus } from "@/lib/bridge/types";

/**
 * Settings v2 (#701): one screen of rows. Every item, source or not, is a
 * `SettingRow` with the same anatomy; Details opens a fold of titled sections.
 */
export type Tone = "ok" | "info" | "warn" | "err" | "idle";

export type Group = "Data sources" | "App";
export const GROUPS: Group[] = ["Data sources", "App"];

/** One titled block of the standard fold. */
export type Section = { title: string; body: ReactNode };

export type SettingRow = {
  /** Also the route: `/settings/<id>` opens this row's Details. */
  id: string;
  group: Group;
  label: string;
  /** Second line under the label: provider · class for sources. */
  meta: string;
  /** One sentence for an analyst who does not know the app's internals; top of the fold. */
  help: string;
  state: string;
  tone: Tone;
  /** When this was last refreshed, checked or measured. */
  updated: string;
  /** Inline preference control (only rows that are a preference). */
  control?: ReactNode;
  /** The row's one main action. */
  action?: ReactNode;
  sections: Section[];
  /** A heavy view of its own, under the sections (completeness table, import page). */
  view?: { label: string; render: () => ReactNode };
};

export function needsAttention(row: SettingRow): boolean {
  return row.tone === "warn" || row.tone === "err" || row.tone === "info";
}

export function toneOf(status: SettingsHealthStatus | string): Tone {
  if (status === "healthy") return "ok";
  if (status === "critical") return "err";
  if (status === "degraded" || status === "empty" || status === "updating") return "warn";
  return "idle";
}

type QueryLike = { isLoading: boolean; isError: boolean; error: unknown; data?: unknown };

/** The loading / failed / browser-mode state of a read, or null when it has data to show. */
export function queryState(query: QueryLike, bridgeReady: boolean): { state: string; tone: Tone } | null {
  if (!bridgeReady || query.isLoading) return { state: "Loading…", tone: "idle" };
  if (query.isError) return { state: `Could not read: ${errorText(query.error)}`, tone: "err" };
  const data = query.data as { mode?: string } | null | undefined;
  if (data === null || data?.mode === "browser") return { state: "Needs the desktop app", tone: "idle" };
  return null;
}

export function errorText(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}

export function formatCount(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : new Intl.NumberFormat("en-US").format(value);
}

export function formatBytes(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const units = ["B", "KiB", "MiB", "GiB", "TiB"];
  let size = value;
  let unit = 0;
  while (size >= 1024 && unit < units.length - 1) {
    size /= 1024;
    unit += 1;
  }
  return `${unit === 0 ? Math.round(size) : size.toFixed(size >= 10 ? 1 : 2)} ${units[unit]}`;
}

export function secondsSince(value: string | null | undefined, now = Date.now()): number | null {
  if (!value) return null;
  const time = new Date(value).getTime();
  return Number.isNaN(time) ? null : Math.max(0, (now - time) / 1000);
}

/** "3 h ago"; "never" when there is no timestamp. */
export function formatAge(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "never";
  if (seconds < 3600) return `${Math.max(1, Math.round(seconds / 60))} min ago`;
  if (seconds < 86400) return `${Math.round(seconds / 3600)} h ago`;
  return `${Math.round(seconds / 86400)} d ago`;
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const parsed = new Date(value);
  return Number.isNaN(parsed.getTime())
    ? value
    : parsed.toLocaleString("en-US", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
}
