import type { ReactNode } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";

import { StateBanner } from "@/components/feedback/StateBanner";
import { Checkbox } from "@/components/ui/Checkbox";
import { IconButton } from "@/components/ui/IconButton";
import { DEV_CONTEXT_QUERY_KEY, restartDevApp, setDevAutoRestart } from "@/lib/api/devPanel";
import type { DevContext, DevDataMode } from "@/lib/bridge/types.dev";

import { useDevContext } from "./useDevContext";

const DATA_MODE_LABEL: Record<DevDataMode, string> = {
  shared: "Shared dev data",
  isolated: "Isolated dev data (own databases, shared downloads)",
  "full-copy": "Isolated dev data (full copy)",
  "installed-app": "Installed-app data (Documents\\analytics_data)",
  custom: "Custom data directory (CVM_DATA_DIR)",
};

/** Header chip; `warn` marks modes where an action here does not touch shared dev data. */
const DATA_CHIP: Record<DevDataMode, { label: string; warn: boolean }> = {
  shared: { label: "Shared data", warn: false },
  isolated: { label: "Isolated data", warn: true },
  "full-copy": { label: "Isolated data", warn: true },
  "installed-app": { label: "Installed-app data", warn: true },
  custom: { label: "Custom data", warn: false },
};

const MISSING = "—";

function autoRestartNote(context: DevContext, applying: boolean): string {
  if (applying) return "Applying…";
  if (!context.supervised) return "No dev supervisor: restart controls are unavailable.";
  if (context.auto_restart === null) return "Automatic restart: —";
  return context.auto_restart
    ? "Automatic restart is on: the app restarts when a Python file under desktop/ or src/ changes."
    : "Automatic restart is off: the window stays as it is until you restart. A new --dev launch turns it back on.";
}

function Detail({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt style={{ color: "var(--color-text-tertiary)" }}>{label}</dt>
      <dd className="font-mono" style={{ margin: 0, minWidth: 0, overflowWrap: "anywhere", color: "var(--color-text-primary)" }}>
        {children}
      </dd>
    </>
  );
}

/** The control sheet's first line: which worktree, branch and data the window runs, with restart and close. */
export function ContextHeader({ closePanel }: { closePanel: () => void }) {
  const context = useDevContext();
  const data = context.data;
  const queryClient = useQueryClient();
  const restart = useMutation({ mutationFn: restartDevApp });
  const autoRestart = useMutation({
    mutationFn: setDevAutoRestart,
    onSuccess: (enabled) =>
      queryClient.setQueryData<DevContext>(DEV_CONTEXT_QUERY_KEY, (current) =>
        current ? { ...current, auto_restart: enabled } : current,
      ),
  });
  const unsupervised = data?.supervised === false;
  const restarting = restart.isPending || restart.isSuccess;
  const pending = data?.pending_changes ?? 0;
  const error = restart.error ?? autoRestart.error;
  const chip = data ? DATA_CHIP[data.data_mode] : null;
  const hover = data ? [`Commit ${data.commit ?? MISSING}`, data.worktree_path, data.data_path].join("\n") : undefined;

  return (
    <header className="flex flex-col gap-1.5 px-3 pb-2 pt-2.5">
      <div className="flex items-center gap-2">
        <div className="min-w-0 flex-1" title={hover}>
          <h2 className="truncate text-base font-semibold" style={{ margin: 0, color: "var(--color-text-primary)" }}>
            {data?.worktree ?? (context.isPending ? "Reading dev context…" : "Dev panel")}
          </h2>
          {data ? (
            <div className="truncate text-sm" style={{ color: "var(--color-text-secondary)" }}>
              {data.branch ?? (data.git_error ? MISSING : "Detached HEAD")}
              {data.dirty ? <span style={{ color: "var(--color-state-warn)" }}> · uncommitted changes</span> : null}
            </div>
          ) : null}
        </div>
        {chip ? (
          <span
            className="shrink-0 rounded-full px-2 text-xs"
            style={{
              lineHeight: "18px",
              border: `1px solid ${chip.warn ? "var(--color-state-warn)" : "var(--color-border-strong)"}`,
              color: chip.warn ? "var(--color-state-warn)" : "var(--color-text-secondary)",
            }}
          >
            {chip.label}
          </span>
        ) : null}
        <IconButton
          aria-label="Restart app"
          title={unsupervised ? "No dev supervisor: restart is unavailable." : "Restart app"}
          disabled={unsupervised || restarting}
          onClick={() => restart.mutate()}
        >
          ↻
        </IconButton>
        <IconButton aria-label="Close dev panel" title="Close (Esc)" onClick={closePanel}>
          ×
        </IconButton>
      </div>
      {restart.isSuccess ? (
        <p className="text-sm" role="status" style={{ margin: 0, color: "var(--color-text-secondary)" }}>
          Restarting…
        </p>
      ) : pending > 0 && !unsupervised ? (
        <button
          type="button"
          onClick={() => restart.mutate()}
          disabled={restarting}
          className="self-start text-sm"
          style={{ background: "none", border: "none", padding: 0, cursor: "pointer", color: "var(--color-state-warn)" }}
        >
          ● {pending} changed Python {pending === 1 ? "file" : "files"} not loaded · Restart
        </button>
      ) : null}
      {context.isError ? (
        <StateBanner
          variant="error"
          size="dense"
          title="Dev context unavailable"
          message={context.error.message}
          onRetry={() => void context.refetch()}
        />
      ) : null}
      {data?.git_error ? <StateBanner variant="warning" size="dense" title="Git state unavailable" message={data.git_error} /> : null}
      {error ? (
        <p className="text-sm" role="alert" style={{ margin: 0, color: "var(--color-state-err)" }}>
          ! {error.message}
        </p>
      ) : null}
      {data ? (
        <details>
          <summary className="cursor-pointer text-sm" style={{ color: "var(--color-text-tertiary)" }}>
            Details
          </summary>
          <div className="mt-1.5 flex flex-col gap-1.5">
            <dl
              className="grid items-baseline gap-x-3 gap-y-0.5 text-sm"
              style={{ gridTemplateColumns: "max-content minmax(0, 1fr)", margin: 0 }}
            >
              <Detail label="Commit">{data.commit ?? MISSING}</Detail>
              <Detail label="Worktree">
                {data.worktree_path}
                {data.is_main_checkout ? " (Main checkout)" : ""}
              </Detail>
              <Detail label="Data">{DATA_MODE_LABEL[data.data_mode]}</Detail>
              <Detail label="Data path">{data.data_path}</Detail>
            </dl>
            <Checkbox
              label="Restart automatically"
              checked={data.auto_restart === true}
              disabled={typeof data.auto_restart !== "boolean" || autoRestart.isPending}
              onChange={(event) => autoRestart.mutate(event.target.checked)}
            />
            <p className="text-sm" role="status" style={{ margin: 0, color: "var(--color-text-secondary)" }}>
              {autoRestartNote(data, autoRestart.isPending)}
            </p>
          </div>
        </details>
      ) : null}
    </header>
  );
}
