import { Fragment, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";

import { StateBanner } from "@/components/feedback/StateBanner";
import { Button } from "@/components/ui/Button";
import { DEV_DATA_QUERY_KEY, fetchDevDataInfo, runDevDataActions } from "@/lib/api/devPanel";
import type { DevDataInfo, DevDataTarget, DevDataTargetInfo } from "@/lib/bridge/types.dev";

import { SectionFrame } from "../SectionFrame";
import type { DevPanelSection } from "../sections";
import { formatBytes, TARGET_LABEL } from "./DevDataSection";

/** One button of the row: the dev data action it runs and what the closing window says. */
type FreshStartAction = { label: string; operation: "backup" | "restore"; targets: DevDataTarget[]; closing: string };

const EMPTY_DATABASE: FreshStartAction = {
  label: "Empty database",
  operation: "backup",
  targets: ["db"],
  closing: "move the database to its backup",
};
const WITH_DOWNLOADS: FreshStartAction = {
  label: "+ downloaded files",
  operation: "backup",
  targets: ["db", "input"],
  closing: "move the database and the downloaded CVM files to their backups",
};

const TEXT = { color: "var(--color-text-secondary)", margin: 0 };
const WARN = { color: "var(--color-state-warn)", margin: 0 };

/** Backups a fresh start would delete: each target keeps a single backup slot. */
export function replacedBackups(info: DevDataInfo, targets: DevDataTarget[]): DevDataTargetInfo[] {
  return info.targets.filter((item) => targets.includes(item.target) && item.backup_exists);
}

/** "Database 15.2 MB · Downloaded CVM files 2.10 GB", each size kept on one line. */
function sizes(items: DevDataTargetInfo[], ofBackup = false) {
  return items.map((item, index) => (
    <Fragment key={item.target}>
      {index > 0 ? " · " : null}
      <span className="whitespace-nowrap">
        {`${TARGET_LABEL[item.target]} ${ofBackup ? formatBytes(item.backup_size_bytes) : item.exists ? formatBytes(item.size_bytes) : "none"}`}
      </span>
    </Fragment>
  ));
}

function sharedWarning(db: DevDataTargetInfo | undefined, input: DevDataTargetInfo | undefined): string | null {
  if (db?.shared) return "Shared dev data: other worktrees that use it start empty too.";
  if (input?.shared) return "Downloaded CVM files are in the shared folder: “+ downloaded files” moves them for every worktree.";
  return null;
}

function FreshStartControls({ info }: { info: DevDataInfo }) {
  const [confirming, setConfirming] = useState<FreshStartAction | null>(null);
  const action = useMutation({ mutationFn: (step: FreshStartAction) => runDevDataActions(step.operation, step.targets) });
  // After an accepted action the window closes; nothing else may start meanwhile.
  const blocked = action.isPending || action.isSuccess || !info.supervised;
  const db = info.targets.find((item) => item.target === "db");
  const input = info.targets.find((item) => item.target === "input");
  const current = [db, input].filter((item): item is DevDataTargetInfo => item !== undefined);
  const backups = info.targets.filter((item) => item.backup_exists);
  const warning = sharedWarning(db, input);
  const restore: FreshStartAction = {
    label: "Restore my data",
    operation: "restore",
    targets: backups.map((item) => item.target),
    closing: "restore your data",
  };

  function start(step: FreshStartAction) {
    if (replacedBackups(info, step.targets).length > 0) setConfirming(step);
    else action.mutate(step);
  }

  return (
    <>
      <p className="text-sm" style={{ color: "var(--color-text-primary)", margin: 0, fontVariantNumeric: "tabular-nums" }}>
        {sizes(current)}
      </p>
      {backups.length > 0 ? (
        <p className="text-xs" style={TEXT}>
          Backup: {sizes(backups, true)}
        </p>
      ) : null}
      {warning ? (
        <p className="text-xs" style={WARN}>
          ▲ {warning}
        </p>
      ) : null}
      {!info.supervised ? (
        <p className="text-xs" style={TEXT}>
          No dev supervisor: these actions need the app started with python -m desktop.app --dev.
        </p>
      ) : null}
      {confirming ? (
        <div role="group" aria-label="Replace the backup?" className="flex flex-wrap items-center gap-1.5">
          <span className="text-xs" style={WARN}>
            ▲ This replaces the current backup ({sizes(replacedBackups(info, confirming.targets), true)}); that copy is lost.
          </span>
          <Button size="xs" variant="ghost" autoFocus onClick={() => setConfirming(null)}>
            Cancel
          </Button>
          <Button
            size="xs"
            variant="primary"
            onClick={() => {
              setConfirming(null);
              action.mutate(confirming);
            }}
          >
            Replace backup
          </Button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-1.5">
          {backups.length > 0 ? (
            <Button
              size="xs"
              variant="primary"
              disabled={blocked}
              title="Puts every backup back; the current data of those targets is deleted."
              onClick={() => action.mutate(restore)}
            >
              {restore.label}
            </Button>
          ) : null}
          <Button
            size="xs"
            disabled={blocked || !db?.exists}
            title={db?.exists ? "Moves the database to its backup; downloaded CVM files stay." : "There is no database to move."}
            onClick={() => start(EMPTY_DATABASE)}
          >
            {EMPTY_DATABASE.label}
          </Button>
          <Button
            size="xs"
            disabled={blocked || !db?.exists || !input?.exists}
            title={
              !db?.exists
                ? "There is no database to move."
                : input?.exists
                  ? "Moves the database and the downloaded CVM files to their backups."
                  : "There are no downloaded CVM files to move."
            }
            onClick={() => start(WITH_DOWNLOADS)}
          >
            {WITH_DOWNLOADS.label}
          </Button>
        </div>
      )}
      {action.isSuccess ? (
        <p className="text-xs" role="status" style={TEXT}>
          ● The app is closing to {action.variables.closing}. It reopens when done; the Dev data row shows the outcome.
        </p>
      ) : null}
      {action.error ? (
        <p className="text-xs" role="alert" style={{ color: "var(--color-state-err)", margin: 0 }}>
          ! {action.error.message}
        </p>
      ) : null}
    </>
  );
}

/** Fresh-start test (GLOSSARY.md): run on an empty dev database, then get the data back. */
function FreshStartSection() {
  const info = useQuery({ queryKey: DEV_DATA_QUERY_KEY, queryFn: fetchDevDataInfo, staleTime: 0, retry: false });

  return (
    <SectionFrame title="Fresh start">
      {info.isPending ? (
        <StateBanner variant="loading" size="dense" title="Reading dev data…" />
      ) : info.isError ? (
        <StateBanner
          variant="error"
          size="dense"
          title="Dev data unavailable"
          message={info.error.message}
          onRetry={() => void info.refetch()}
        />
      ) : info.data.unavailable_reason ? (
        <p className="text-sm" style={TEXT}>
          {info.data.unavailable_reason}
        </p>
      ) : (
        <FreshStartControls info={info.data} />
      )}
    </SectionFrame>
  );
}

export const section: DevPanelSection = { id: "fresh-start", order: 200, Component: FreshStartSection };
