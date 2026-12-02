import { Component, type ReactNode } from "react";
import { useMutation } from "@tanstack/react-query";

import { StateBanner } from "@/components/feedback/StateBanner";
import { Button } from "@/components/ui/Button";
import { openStatusPath, type StatusPathKind } from "@/lib/api/appStatus";
import type { LocalPathInfo } from "@/lib/bridge/types";

import { errorText, type Tone } from "./model";

export const TONE_COLOR: Record<Tone, string> = {
  ok: "var(--color-state-ok)",
  info: "var(--color-state-info)",
  warn: "var(--color-state-warn)",
  err: "var(--color-state-err)",
  idle: "var(--color-text-disabled)",
};

export function Dot({ tone, title }: { tone: Tone; title?: string }) {
  return (
    <span
      aria-hidden={title ? undefined : true}
      title={title}
      className="inline-block h-2 w-2 shrink-0 rounded-full"
      style={{ background: TONE_COLOR[tone] }}
    />
  );
}

/** Label / value pairs of a fold section. */
export function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="grid grid-cols-[7rem_minmax(0,1fr)] gap-x-2 gap-y-0.5">
      {items.map(([label, value]) => (
        <div key={label} className="contents">
          <dt style={{ color: "var(--color-text-tertiary)" }}>{label}</dt>
          <dd
            className="min-w-0 truncate"
            style={{ color: "var(--color-text-primary)" }}
            title={typeof value === "string" ? value : undefined}
          >
            {value}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/** Errors, then warnings, each with its own dot. Nothing (or `empty`) when there are none. */
export function Issues({ errors, warnings, empty }: { errors: string[]; warnings: string[]; empty?: string }) {
  const items = [...errors.map((text) => ["err", text] as const), ...warnings.map((text) => ["warn", text] as const)];
  if (items.length === 0) return empty ? <Muted>{empty}</Muted> : null;
  return (
    <ul className="mt-1.5 space-y-0.5">
      {items.map(([tone, text], index) => (
        <li key={index} className="flex items-start gap-1.5" style={{ color: "var(--color-text-secondary)" }}>
          <span className="mt-1">
            <Dot tone={tone} />
          </span>
          <span className="min-w-0">{text}</span>
        </li>
      ))}
    </ul>
  );
}

export function Muted({ children }: { children: ReactNode }) {
  return <p style={{ color: "var(--color-text-tertiary)" }}>{children}</p>;
}

const FOLDER_LABEL: Record<string, string> = { data: "Data", database: "Database", output: "Exports", logs: "Logs" };

/** Open-folder buttons for the given path kinds, each with its path; a missing folder stays visible. */
export function FolderButtons({ paths, kinds }: { paths: LocalPathInfo[]; kinds: string[] }) {
  const open = useMutation({ mutationFn: openStatusPath });
  const shown = paths.filter((p) => kinds.includes(p.kind));
  if (shown.length === 0) return <Muted>No folders reported. Folder paths need the desktop app.</Muted>;
  return (
    <div className="space-y-1">
      {shown.map((p) => (
        <div key={p.kind} className="flex min-w-0 items-center gap-2">
          <Button
            size="xs"
            variant="ghost"
            disabled={!p.exists}
            loading={open.isPending && open.variables === p.kind}
            onClick={() => open.mutate(p.kind as StatusPathKind)}
          >
            {FOLDER_LABEL[p.kind] ?? p.kind}
          </Button>
          <span
            className="min-w-0 truncate font-mono text-[11px]"
            title={p.path}
            style={{ color: p.exists ? "var(--color-text-tertiary)" : "var(--color-state-warn)" }}
          >
            {p.exists ? p.path : `Missing: ${p.path}`}
          </span>
        </div>
      ))}
      {open.error ? <p style={{ color: "var(--color-state-err)" }}>Could not open the folder: {errorText(open.error)}</p> : null}
    </div>
  );
}

/** Keeps a failing section or embedded page's error inside its own fold instead of blanking Settings. */
export class DetailBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  render() {
    return this.state.error ? (
      <StateBanner variant="error" title="This section failed to render" message={this.state.error.message} size="dense" />
    ) : (
      this.props.children
    );
  }
}
