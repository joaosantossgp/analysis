import { useEffect, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { StateBanner } from "@/components/feedback/StateBanner";
import { Button } from "@/components/ui/Button";
import { Select } from "@/components/ui/Select";
import { DEV_WORKTREES_QUERY_KEY, fetchDevWorktrees, switchDevWorktree } from "@/lib/api/devPanel";
import type { DevInstallProgress, DevNoticeDetail, DevWorktree } from "@/lib/bridge/types.dev";

import { SectionFrame } from "../SectionFrame";
import type { DevPanelSection } from "../sections";

export const INSTALL_DURATION = "about 1-2 minutes";

/** How often the list is read again while an install runs, for its current step. */
const INSTALL_POLL_MS = 1000;

/** `m:ss`. */
export function formatElapsed(seconds: number): string {
  return `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
}

/** Whole seconds since `startedAt` (Unix seconds), counted every second. */
function useElapsedSeconds(startedAt: number): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return Math.max(0, Math.floor(now / 1000 - startedAt));
}

/** One option of the worktree select: name, branch and what sets it apart. */
function optionLabel(worktree: DevWorktree): string {
  const flags = [
    worktree.isolated_data ? "isolated data" : null,
    worktree.dependency_differences.length > 0 ? "dependencies differ" : null,
  ].filter(Boolean);
  return `${worktree.name} — ${worktree.branch ?? "Detached HEAD"}${flags.length > 0 ? ` (${flags.join(", ")})` : ""}`;
}

/** What switching to the chosen worktree means: its data and its dependencies. */
function switchNote(worktree: DevWorktree): string | null {
  const differences = worktree.dependency_differences;
  const notes = [
    worktree.isolated_data ? "Runs on isolated dev data." : null,
    differences.length > 0
      ? `${
          worktree.installs_needed.length > 0
            ? `Switching installs its own dependencies first (${INSTALL_DURATION}).`
            : "Runs on its own installed dependencies."
        } Differs: ${differences.join(", ")}.`
      : null,
  ].filter(Boolean);
  return notes.length > 0 ? notes.join(" ") : null;
}

type PickerProps = {
  others: DevWorktree[];
  supervised: boolean;
  /** A switch or install is under way: no second one. */
  busy: boolean;
  onSwitch: (worktree: DevWorktree) => void;
};

function WorktreePicker({ others, supervised, busy, onSwitch }: PickerProps) {
  const [picked, setPicked] = useState<string | null>(null);
  const chosen = others.find((worktree) => worktree.path === picked) ?? others[0];
  const installs = chosen.installs_needed;
  const installing = installs.length > 0;
  const note = switchNote(chosen);
  return (
    <>
      <div className="flex items-center gap-1.5">
        <Select
          aria-label="Worktree to switch to"
          value={chosen.path}
          disabled={busy}
          onChange={(event) => setPicked(event.target.value)}
          style={{ fontSize: "var(--text-sm)", padding: "3px 6px", minWidth: 0 }}
        >
          {others.map((worktree) => (
            <option key={worktree.path} value={worktree.path}>
              {optionLabel(worktree)}
            </option>
          ))}
        </Select>
        <Button
          variant="primary"
          disabled={!supervised || busy}
          title={
            !supervised
              ? "No dev supervisor: switching is unavailable."
              : installing
                ? `Installs ${installs.join(" and ")} for ${chosen.name} (${INSTALL_DURATION}), then reopens the window on it`
                : `Reopen the window running ${chosen.name}`
          }
          aria-label={installing ? `Install dependencies and switch to ${chosen.name}` : `Switch to ${chosen.name}`}
          onClick={() => onSwitch(chosen)}
          style={{ flexShrink: 0 }}
        >
          {installing ? "Install & switch" : "Switch"}
        </Button>
      </div>
      {note ? (
        <p className="text-sm" style={{ margin: 0, color: "var(--color-text-secondary)" }}>
          {note}
        </p>
      ) : null}
    </>
  );
}

/** The install a switch is waiting for: its step and elapsed time, so the panel never looks frozen. */
function InstallProgress({ install, current }: { install: DevInstallProgress; current: string | undefined }) {
  const elapsed = useElapsedSeconds(install.started_at);
  return (
    <StateBanner variant="loading" size="dense" title={`Installing dependencies for ${install.name}`}>
      <p className="text-xs" style={{ margin: 0, color: "var(--color-text-primary)" }}>
        {install.step}…{" "}
        <span className="font-mono" aria-live="off" style={{ color: "var(--color-text-secondary)" }}>
          {formatElapsed(elapsed)} elapsed
        </span>
      </p>
      <p className="text-2xs" style={{ margin: 0, color: "var(--color-text-secondary)" }}>
        Usually {INSTALL_DURATION}. The window stays on {current ?? "this worktree"} and reopens on {install.name} once
        the install is done.
      </p>
    </StateBanner>
  );
}

/** The failed command of a failed install and the end of its output. */
function FailedCommand({ detail }: { detail: DevNoticeDetail }) {
  return (
    <>
      {detail.command ? (
        <p className="text-xs" style={{ margin: 0, color: "var(--color-text-secondary)" }}>
          Command:{" "}
          <code className="font-mono" style={{ color: "var(--color-text-primary)", overflowWrap: "anywhere" }}>
            {detail.command}
          </code>
          {detail.exit_code !== null ? ` (exit code ${detail.exit_code})` : null}
        </p>
      ) : null}
      <pre
        tabIndex={0}
        aria-label="Output of the failed install"
        className="font-mono text-2xs"
        style={{
          margin: 0,
          maxHeight: 160,
          overflow: "auto",
          whiteSpace: "pre-wrap",
          overflowWrap: "anywhere",
          color: "var(--color-text-secondary)",
          background: "var(--color-surface-1)",
          border: "1px solid var(--color-border-subtle)",
          borderRadius: "var(--radius-sm)",
          padding: "6px 8px",
        }}
      >
        {detail.output}
      </pre>
    </>
  );
}

function WorktreesSection() {
  const list = useQuery({
    queryKey: DEV_WORKTREES_QUERY_KEY,
    queryFn: fetchDevWorktrees,
    staleTime: 0,
    retry: false,
    refetchInterval: (query) => (query.state.data?.install ? INSTALL_POLL_MS : false),
  });
  const switching = useMutation({
    mutationFn: (worktree: DevWorktree) => switchDevWorktree(worktree.path),
    // Resolve only once the list shows the install, so the panel never claims the window is reopening.
    onSuccess: (result) => (result.installing ? list.refetch() : undefined),
  });
  const target = switching.variables?.name;
  const install = list.data?.install ?? null;
  // The window closes right away, or once the install it waited for is done (an install that failed leaves a detail).
  const reopening =
    switching.isSuccess && (!switching.data.installing || (install === null && !list.data?.notice_detail));
  const current = list.data?.worktrees.find((worktree) => worktree.active)?.name;
  const others = list.data?.worktrees.filter((worktree) => !worktree.active) ?? [];

  return (
    <SectionFrame title="Worktree">
      {list.isPending ? (
        <StateBanner variant="loading" size="dense" title="Listing worktrees…" />
      ) : list.isError ? (
        <StateBanner
          variant="error"
          size="dense"
          title="Worktrees unavailable"
          message={list.error.message}
          onRetry={() => void list.refetch()}
        />
      ) : (
        <>
          {install ? <InstallProgress install={install} current={current} /> : null}
          {list.data.notice ? (
            <StateBanner
              variant={list.data.notice_detail ? "error" : "warning"}
              size="dense"
              title="Last worktree switch"
              message={list.data.notice}
            >
              {list.data.notice_detail ? <FailedCommand detail={list.data.notice_detail} /> : null}
            </StateBanner>
          ) : null}
          {list.data.worktrees.length === 0 ? (
            <StateBanner variant="empty" size="dense" title="Git listed no worktrees." />
          ) : others.length === 0 ? (
            <p className="pt-1 text-sm" style={{ margin: 0, color: "var(--color-text-secondary)" }}>
              No other worktree.
            </p>
          ) : (
            <WorktreePicker
              others={others}
              supervised={list.data.supervised}
              busy={switching.isPending || install !== null || reopening}
              onSwitch={(chosen) => switching.mutate(chosen)}
            />
          )}
          {!list.data.supervised ? (
            <p className="text-sm" style={{ margin: 0, color: "var(--color-text-secondary)" }}>
              No dev supervisor: switching is unavailable.
            </p>
          ) : null}
        </>
      )}
      {switching.isPending || reopening ? (
        <p className="text-sm" role="status" style={{ color: "var(--color-text-secondary)", margin: 0 }}>
          {switching.isPending ? `Switching to ${target}…` : `Switching to ${target}: the window reopens there.`}
        </p>
      ) : null}
      {switching.error ? (
        <p className="text-sm" role="alert" style={{ color: "var(--color-state-err)", margin: 0 }}>
          ! {switching.error.message}
        </p>
      ) : null}
    </SectionFrame>
  );
}

export const section: DevPanelSection = { id: "worktrees", order: 100, Component: WorktreesSection };
