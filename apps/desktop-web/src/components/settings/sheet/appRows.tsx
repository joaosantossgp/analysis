import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { DataAction } from "@/components/shell/DataAction";
import { Button } from "@/components/ui/Button";
import { Select } from "@/components/ui/Select";
import {
  fetchAppStatus,
  fetchStoredUpdateCheck,
  fetchUpdateChannel,
  saveUpdateChannel,
  triggerCheckUpdate,
  UPDATE_CHECK_KEY,
} from "@/lib/api/appStatus";
import { saveFigureMotion, useFigureMotion, type FigureMotion } from "@/lib/figureMotion";
import { fetchEnergyMartStatus, startEnergyMartRebuild } from "@/lib/api/energyKpis";
import { LOCAL_DATABASE_STATE_KEY, useLocalDatabaseState, useOnline } from "@/lib/api/localDatabase";
import { fetchStorageInventory, startStorageInventoryScan, type StorageInventoryResult } from "@/lib/api/storageInventory";
import { deleteLegacyDatabaseBackup, resetLocalDatabase } from "@/lib/api/updateBase";
import type {
  AppRuntimeStatus,
  LocalPathInfo,
  SettingsHealthSummary,
  StorageInventory,
  UpdateChannel,
  UpdateCheckResult,
} from "@/lib/bridge/types";

import { Facts, FolderButtons, Issues, Muted } from "./atoms";
import {
  errorText,
  formatAge,
  formatBytes,
  formatCount,
  formatDate,
  queryState,
  secondsSince,
  type SettingRow,
  type Tone,
} from "./model";

type ReadState = { state: string; tone: Tone } | null;

// ---------- App updates

export function checkLabel(check: UpdateCheckResult): string {
  switch (check.status) {
    case "available":
      return "Update available";
    case "available_cached":
      return "Update available (found before the last failed check)";
    case "up_to_date":
      return "Up to date";
    case "check_failed":
      return "Update check failed";
    case "asset_missing":
      return "Publication package missing";
    case "no_release":
      return "No publication for this channel";
    case "snoozed":
      return "Update postponed";
    default:
      return "Not checked yet";
  }
}

export function newestLabel(check: UpdateCheckResult): string {
  if (!check.latest_version) return "unknown";
  return check.publication_kind ? `${check.latest_version} (${check.publication_kind})` : check.latest_version;
}

export type UpdatesInput = {
  read: ReadState;
  channel: UpdateChannel | null;
  check: UpdateCheckResult | null;
  runtime: AppRuntimeStatus | null;
  busy: boolean;
  error: string | null;
  onChannel: (channel: UpdateChannel) => void;
  onCheck: () => void;
};

export function updatesRow({ read, channel, check, runtime, busy, error, onChannel, onCheck }: UpdatesInput): SettingRow {
  const version = check?.current_version ?? runtime?.version ?? "—";
  const git = check?.status === "managed_by_git";
  const status: { state: string; tone: Tone } =
    read ??
    (git
      ? { state: "Dev mode runs the current Git checkout; app updates do not apply.", tone: "idle" }
      : error
        ? { state: error, tone: "err" }
        : !check || !check.status || check.status === "not_checked"
          ? { state: `v${version} · not checked yet`, tone: "idle" }
          : check.status === "up_to_date"
            ? { state: `v${version} · up to date`, tone: "ok" }
            : check.available
              ? { state: `${newestLabel(check)} available · you run v${version}. Install it with Update in the top bar.`, tone: "info" }
              : { state: `v${version} · ${checkLabel(check)}${check.error ? `: ${check.error}` : ""}`, tone: check.status === "snoozed" ? "info" : "warn" });
  const live = !read && !git && channel !== null;
  return {
    id: "app-updates",
    group: "App",
    label: "App updates",
    meta: "GitHub Releases",
    help: "Which publications this app accepts as updates, and whether a newer one exists. Your data is never touched by an update.",
    ...status,
    updated: formatAge(secondsSince(check?.checked_at)),
    control: live ? (
      <Select
        block={false}
        aria-label="Update channel"
        value={channel}
        disabled={busy}
        onChange={(event) => onChannel(event.target.value as UpdateChannel)}
        style={SMALL_SELECT}
      >
        <option value="releases">Releases only</option>
        <option value="prereleases">Pre-releases too</option>
      </Select>
    ) : undefined,
    action: live ? (
      <Button size="xs" variant="secondary" loading={busy} onClick={onCheck}>
        Check now
      </Button>
    ) : undefined,
    sections: [
      {
        title: "Installed",
        body: (
          <Facts
            items={[
              ["Version", `v${version}`],
              ["Build", runtime?.build_commit?.slice(0, 7) ?? "—"],
              ["Built", formatDate(runtime?.build_time)],
            ]}
          />
        ),
      },
      {
        title: "Last check",
        body: (
          <Facts
            items={[
              ["Checked", check?.checked_at ? formatDate(check.checked_at) : "Not checked yet"],
              ["Newest", check ? newestLabel(check) : "—"],
              ["Result", check ? checkLabel(check) : "—"],
            ]}
          />
        ),
      },
      {
        title: "Channel",
        body: (
          <Muted>
            Releases only: publications offered to every installed app. Pre-releases too: features sooner, possibly less
            stable. Switching back never downgrades; the app keeps its version until a newer release.
          </Muted>
        ),
      },
    ],
  };
}

// ---------- Storage

export type StorageInput = {
  read: ReadState;
  inventory: StorageInventory | null;
  paths: LocalPathInfo[];
  desktop: boolean;
  scanning: boolean;
  scanError: string | null;
  onRescan: () => void;
};

export function storageRow({ read, inventory, paths, desktop, scanning, scanError, onRescan }: StorageInput): SettingRow {
  const volume = inventory?.volumes[0] ?? null;
  const measured = Boolean(inventory?.scanned_at);
  const scanFailed = inventory?.scan_status.status === "failed";
  const status: { state: string; tone: Tone } =
    read ??
    (scanError
      ? { state: `Could not start the scan: ${scanError}`, tone: "err" }
      : !measured
        ? { state: scanning ? "Scanning…" : "Not measured yet. Rescan to measure local data.", tone: "idle" }
        : {
            state: [
              `${formatBytes(inventory?.logical_bytes_total)} of local data`,
              `${formatBytes(volume?.free_bytes)} free on disk`,
              scanning ? "scanning…" : "",
              scanFailed ? `last scan failed (${inventory?.scan_status.error || "no reason given"}), showing the previous measurement` : "",
            ]
              .filter(Boolean)
              .join(" · "),
            tone: volume?.status === "critical" ? "err" : scanFailed || inventory?.is_stale || volume?.status === "degraded" ? "warn" : "ok",
          });
  return {
    id: "storage",
    group: "App",
    label: "Storage",
    meta: "This computer",
    help: "Space CVMAnalytics data takes on this computer, where it lives, and maintenance. Measured only when you rescan.",
    ...status,
    updated: measured ? formatAge(inventory?.scan_age_seconds) : "never",
    action: (
      <Button size="xs" variant="secondary" disabled={!desktop || scanning} loading={scanning} onClick={onRescan}>
        Rescan
      </Button>
    ),
    sections: [
      {
        title: "Usage",
        body: measured ? (
          <>
            <Facts
              items={[
                ["Local data", formatBytes(inventory?.logical_bytes_total)],
                ["Free on disk", formatBytes(volume?.free_bytes)],
                ["Files", formatCount(inventory?.file_count)],
                ["Measured", formatDate(inventory?.scanned_at)],
              ]}
            />
            <Muted>Logical file sizes, not allocated disk space.</Muted>
          </>
        ) : (
          <Muted>Not measured yet.</Muted>
        ),
      },
      {
        title: "Databases",
        body: inventory?.databases.length ? (
          <Facts
            items={inventory.databases.map((db) => [
              db.label,
              <span key={db.id} title={db.path}>
                {db.exists ? `${formatBytes(db.logical_bytes)}${db.wal_bytes ? ` · WAL ${formatBytes(db.wal_bytes)}` : ""}` : "missing"}
              </span>,
            ])}
          />
        ) : (
          <Muted>No databases measured yet.</Muted>
        ),
      },
      { title: "Folders", body: <FolderButtons paths={paths} kinds={["data", "database", "output"]} /> },
      {
        title: "Breakdown",
        body: inventory?.categories.length ? (
          <div className="space-y-1">
            {inventory.categories.slice(0, 5).map((row) => (
              <div key={row.id} className="grid grid-cols-[7rem_minmax(0,1fr)_4.5rem] items-center gap-2">
                <span className="truncate" style={{ color: "var(--color-text-secondary)" }}>{row.label}</span>
                <span className="h-1.5 overflow-hidden rounded" style={{ background: "var(--color-surface-3)" }}>
                  <span
                    className="block h-full"
                    style={{ width: `${Math.max(1, Math.min(100, row.percentage_of_total ?? 0))}%`, background: "var(--color-chart-1)" }}
                  />
                </span>
                <span className="text-right font-mono" style={{ color: "var(--color-text-primary)" }}>{formatBytes(row.logical_bytes)}</span>
              </div>
            ))}
          </div>
        ) : (
          <Muted>Not measured yet.</Muted>
        ),
      },
      { title: "Maintenance", body: <StorageMaintenance desktop={desktop} /> },
    ],
  };
}

const REBUILD_CONFIRMATION = "REBUILD";

/** The energy KPI mart rebuild and the database rebuild. Mounted only while the Storage fold is open. */
function StorageMaintenance({ desktop }: { desktop: boolean }) {
  const queryClient = useQueryClient();
  const martQuery = useQuery({
    queryKey: ["energy-mart-status"],
    queryFn: fetchEnergyMartStatus,
    enabled: desktop,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
    refetchInterval: (query) => {
      const mart = query.state.data?.mode === "desktop" ? query.state.data.status : null;
      return mart?.rebuild?.status === "running" ? 2000 : false;
    },
  });
  const martRebuild = useMutation({
    mutationFn: startEnergyMartRebuild,
    onSuccess: () => void queryClient.invalidateQueries({ queryKey: ["energy-mart-status"] }),
  });
  const [confirming, setConfirming] = useState(false);
  const [typed, setTyped] = useState("");
  const rebuild = useMutation({
    mutationFn: resetLocalDatabase,
    onSuccess: () => {
      setConfirming(false);
      setTyped("");
    },
    // Every screen reads the database that was just replaced.
    onSettled: () => void queryClient.invalidateQueries(),
  });

  const mart = martQuery.data?.mode === "desktop" ? martQuery.data.status : null;
  const month = mart?.recommended_daily_rebuild_month ?? mart?.source?.latest_reference_month ?? null;
  const martRunning = martRebuild.isPending || mart?.rebuild?.status === "running";
  const martBlocked = mart?.write_mode === "read-only";

  return (
    <div className="space-y-3">
      <div className="space-y-1">
        <p style={{ color: "var(--color-text-primary)" }}>Indicator caches</p>
        {!desktop ? (
          <Muted>Needs the desktop app.</Muted>
        ) : martQuery.isLoading ? (
          <Muted>Loading…</Muted>
        ) : martQuery.isError ? (
          <p style={{ color: "var(--color-state-err)" }}>Could not read: {errorText(martQuery.error)}</p>
        ) : (
          <>
            <Muted>
              Rebuilds the daily energy KPI marts for the latest source month. Raw hourly data stays intact.
              {mart?.marts?.plant_parcel_daily_generation_mart?.is_current_for_latest_source_month ? " Current for the latest month." : ""}
            </Muted>
            <Button
              size="xs"
              variant="secondary"
              disabled={!month || martBlocked || martRunning}
              loading={martRunning}
              onClick={() => month && martRebuild.mutate({ reference_month: month, rebuild_daily: true, rebuild_preview: false })}
            >
              {month ? `Rebuild daily ${month}` : "No source month yet"}
            </Button>
            {martBlocked ? <Muted>Write actions are blocked in this runtime mode.</Muted> : null}
            <Issues
              errors={[mart?.rebuild?.error, martRebuild.error ? errorText(martRebuild.error) : null].filter((e): e is string => Boolean(e))}
              warnings={[]}
            />
          </>
        )}
      </div>

      <LegacyDatabaseBackup />

      <div className="space-y-1">
        <p style={{ color: "var(--color-text-primary)" }}>Rebuild database</p>
        <Muted>
          Backs up the database, then recreates it empty. Ignore flags and History range are kept. Nothing downloads until
          the next data update.
        </Muted>
        {confirming ? (
          <div className="space-y-1.5">
            <label className="block" style={{ color: "var(--color-text-secondary)" }}>
              Type <span className="font-mono">{REBUILD_CONFIRMATION}</span> to confirm.
              <input
                value={typed}
                onChange={(event) => setTyped(event.target.value)}
                aria-label="Type REBUILD to confirm"
                autoFocus
                className="mt-1 block w-40 rounded border px-2 py-1 font-mono text-xs"
                style={{ borderColor: "var(--color-border-default)", background: "var(--color-surface-1)", color: "var(--color-text-primary)" }}
              />
            </label>
            <div className="flex gap-2">
              <Button
                size="xs"
                variant="danger"
                disabled={typed !== REBUILD_CONFIRMATION}
                loading={rebuild.isPending}
                onClick={() => rebuild.mutate({ action: "recreate_local", confirm: typed })}
              >
                Back up and rebuild
              </Button>
              <Button
                size="xs"
                variant="ghost"
                disabled={rebuild.isPending}
                onClick={() => {
                  setConfirming(false);
                  setTyped("");
                }}
              >
                Cancel
              </Button>
            </div>
          </div>
        ) : (
          <Button size="xs" variant="danger" disabled={!desktop || rebuild.isPending} onClick={() => setConfirming(true)}>
            Rebuild database…
          </Button>
        )}
        {rebuild.data ? (
          <p style={{ color: "var(--color-state-ok)" }}>
            Database rebuilt.{rebuild.data.backup_path ? ` Backup: ${rebuild.data.backup_path}` : ""}
          </p>
        ) : null}
        {rebuild.error ? <p style={{ color: "var(--color-state-err)" }}>Could not rebuild: {errorText(rebuild.error)}</p> : null}
      </div>
    </div>
  );
}

/**
 * The old database a legacy upgrade keeps (ADR 0012, #727): kept until a data update brings back every company
 * with statements in it, then
 * deleted only by the analyst. Renders nothing when there is no upgrade to run and no backup.
 */
export function LegacyDatabaseBackup() {
  const queryClient = useQueryClient();
  const { data } = useLocalDatabaseState();
  const online = useOnline();
  const [confirming, setConfirming] = useState(false);
  const remove = useMutation({
    mutationFn: deleteLegacyDatabaseBackup,
    onSuccess: () => setConfirming(false),
    onSettled: () => void queryClient.invalidateQueries({ queryKey: LOCAL_DATABASE_STATE_KEY }),
  });
  const upgrade = data?.upgrade;
  const backup = upgrade?.backup ?? null;
  if (!upgrade?.required && !backup && !remove.data) return null;
  const fileName = backup?.path.split(/[\\/]/).pop() ?? "";

  return (
    <div className="space-y-1">
      <p style={{ color: "var(--color-text-primary)" }}>Old database backup</p>
      {upgrade?.required && data ? (
        <>
          <Muted>
            This database is in the old format. The upgrade converts your work into a new database, keeps the old file
            here as a backup, and then the financial data is downloaded again.
          </Muted>
          <DataAction state={data} online={online} context="inline" size="xs" />
        </>
      ) : backup ? (
        <>
          <Facts
            items={[
              ["File", <span key="file" title={backup.path}>{fileName}</span>],
              ["Size", backup.exists ? formatBytes(backup.bytes) : "missing"],
              ["Upgraded", formatDate(backup.converted_at)],
            ]}
          />
          {!backup.exists ? (
            <p style={{ color: "var(--color-state-err)" }}>The backup file is missing: {backup.path}</p>
          ) : !backup.deletable ? (
            <Muted>Kept as the rollback copy until a data update brings back every company it holds.</Muted>
          ) : confirming ? (
            <div className="space-y-1.5">
              <p style={{ color: "var(--color-text-secondary)" }}>Deletes {fileName} permanently. This cannot be undone.</p>
              <div className="flex gap-2">
                <Button size="xs" variant="danger" loading={remove.isPending} onClick={() => remove.mutate()}>
                  Delete permanently
                </Button>
                <Button size="xs" variant="ghost" disabled={remove.isPending} onClick={() => setConfirming(false)}>
                  Cancel
                </Button>
              </div>
            </div>
          ) : (
            <Button size="xs" variant="danger" onClick={() => setConfirming(true)}>
              Delete backup…
            </Button>
          )}
        </>
      ) : null}
      {remove.data ? <p style={{ color: "var(--color-state-ok)" }}>Backup deleted.</p> : null}
      {remove.error ? <p style={{ color: "var(--color-state-err)" }}>Could not delete: {errorText(remove.error)}</p> : null}
    </div>
  );
}

// ---------- Diagnostics

export function diagnosticsRow({
  read,
  summary,
  paths,
}: {
  read: ReadState;
  summary: SettingsHealthSummary | null;
  paths: LocalPathInfo[];
}): SettingRow {
  const runtime = summary?.runtime ?? null;
  const errors = summary?.errors ?? [];
  const warnings = summary?.warnings ?? [];
  const status: { state: string; tone: Tone } =
    read ??
    (!summary
      ? { state: "Loading…", tone: "idle" }
      : {
          state: [
            runtime?.bridge_status === "ready" ? "Desktop app" : `Bridge ${runtime?.bridge_status ?? "unknown"}`,
            runtime?.write_mode ?? "unknown write mode",
            `${errors.length} error${errors.length === 1 ? "" : "s"}`,
            `${warnings.length} warning${warnings.length === 1 ? "" : "s"}`,
          ].join(" · "),
          tone: errors.length ? "err" : warnings.length || runtime?.write_mode === "read-only" ? "warn" : "ok",
        });
  const issue = (item: { segment_id: string; message: string }) => `${item.segment_id}: ${item.message}`;
  return {
    id: "diagnostics",
    group: "App",
    label: "Diagnostics",
    meta: "Runtime and logs",
    help: "What to send when something breaks: runtime facts, problems the app detected, and its logs.",
    ...status,
    updated: formatAge(secondsSince(summary?.generated_at)),
    sections: [
      {
        title: "Runtime",
        body: runtime ? (
          <Facts
            items={[
              ["Version", `v${runtime.version}`],
              ["Mode", runtime.runtime_mode],
              ["Shell", runtime.desktop_shell ?? "—"],
              ["Bridge", runtime.bridge_status || "unknown"],
              ["Write mode", runtime.write_mode ?? "unknown"],
              ["Data folder", runtime.using_release_data_dir ? "Shared Documents data" : "App-managed data"],
              ["Lock", runtime.lock_status?.status ?? "unknown"],
              ["Packaged", runtime.frozen ? "Yes" : "No (dev)"],
            ]}
          />
        ) : (
          <Muted>Not reported.</Muted>
        ),
      },
      {
        title: "Problems",
        body: summary ? (
          <Issues errors={errors.map(issue)} warnings={warnings.map(issue)} empty="No errors or warnings." />
        ) : (
          <Muted>Not reported.</Muted>
        ),
      },
      { title: "Probes", body: <RuntimeProbes /> },
      { title: "Logs", body: <FolderButtons paths={paths} kinds={["logs"]} /> },
    ],
  };
}

/** .NET, WebView2, pythonnet and SQLite probes plus the recent log tail. Read only while Diagnostics is open. */
function RuntimeProbes() {
  const status = useQuery({ queryKey: ["app-status"], queryFn: fetchAppStatus, staleTime: 30_000, refetchOnWindowFocus: false });
  const pending = queryState(status, true);
  if (pending) return <Muted>{pending.state}</Muted>;
  const diagnostics = status.data!.diagnostics;
  const recent = status.data!.recent.slice(0, 5);
  return (
    <>
      <Facts
        items={[
          [".NET", diagnostics.dotnet_status ?? "unknown"],
          ["WebView2", diagnostics.webview2_version ?? "not detected"],
          ["pythonnet", diagnostics.pythonnet_status ?? "unknown"],
          ["SQLite", diagnostics.sqlite_status ?? "unknown"],
        ]}
      />
      <Issues errors={diagnostics.errors} warnings={diagnostics.warnings} />
      {recent.length ? (
        <ul className="mt-1.5 space-y-0.5" aria-label="Recent log entries">
          {recent.map((entry, index) => (
            <li key={index} className="truncate" title={entry.message} style={{ color: "var(--color-text-secondary)" }}>
              <span style={{ color: entry.severity === "error" ? "var(--color-state-err)" : "var(--color-text-tertiary)" }}>
                {entry.timestamp ? formatDate(entry.timestamp) : entry.source}
              </span>{" "}
              {entry.message}
            </li>
          ))}
        </ul>
      ) : null}
    </>
  );
}

// ---------- the hook that wires the reads and actions

export function useAppRows({
  summary,
  summaryRead,
  bridgeReady,
}: {
  summary: SettingsHealthSummary | null;
  /** Loading / failed / browser state of the health summary, or null once it has data. */
  summaryRead: ReadState;
  bridgeReady: boolean;
}): SettingRow[] {
  const queryClient = useQueryClient();
  const figureMotion = useFigureMotion();

  const channelQuery = useQuery({ queryKey: ["update-channel"], queryFn: fetchUpdateChannel, enabled: bridgeReady, refetchOnWindowFocus: false });
  const desktopUpdates = channelQuery.data?.mode === "desktop";
  // Reads the stored result of the last check; it does not contact GitHub.
  const checkQuery = useQuery({ queryKey: UPDATE_CHECK_KEY, queryFn: fetchStoredUpdateCheck, enabled: desktopUpdates, refetchOnWindowFocus: false });
  const check = useMutation({
    mutationFn: () => triggerCheckUpdate({ force: true }),
    onSuccess: (result) => queryClient.setQueryData(UPDATE_CHECK_KEY, result),
  });
  const save = useMutation({
    mutationFn: saveUpdateChannel,
    onSuccess: (channel) => {
      queryClient.setQueryData(["update-channel"], { mode: "desktop", channel });
      // Saving already checked the new channel: read that stored result.
      void queryClient.invalidateQueries({ queryKey: UPDATE_CHECK_KEY });
    },
  });

  const inventoryQuery = useQuery({
    queryKey: ["storage-inventory"],
    queryFn: fetchStorageInventory,
    enabled: bridgeReady,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
    refetchInterval: (query) => (query.state.data?.inventory?.scan_status?.status === "running" ? 1500 : false),
  });
  const scan = useMutation({
    mutationFn: startStorageInventoryScan,
    onMutate: () => queryClient.cancelQueries({ queryKey: ["storage-inventory"] }),
    onSuccess: (result) => {
      // Keep one current status; the mutation's initial running response never advances.
      queryClient.setQueryData<StorageInventoryResult>(["storage-inventory"], (current) =>
        current ? { ...current, inventory: { ...current.inventory, scan_status: result.scan_status } } : current,
      );
      void queryClient.invalidateQueries({ queryKey: ["storage-inventory"] });
      void queryClient.invalidateQueries({ queryKey: ["settings-health-summary"] });
    },
  });

  const paths = summary ? (Object.values(summary.storage).filter(Boolean) as LocalPathInfo[]) : [];
  const inventory = inventoryQuery.data?.mode === "browser" ? null : inventoryQuery.data?.inventory ?? null;
  const updateError = save.error ? `Could not save the channel: ${errorText(save.error)}` : check.error ? `Could not check: ${errorText(check.error)}` : null;

  return [
    updatesRow({
      read: queryState(channelQuery, bridgeReady) ?? (desktopUpdates ? queryState(checkQuery, true) : null),
      channel: channelQuery.data?.mode === "desktop" ? channelQuery.data.channel : null,
      check: checkQuery.data ?? null,
      runtime: summary?.runtime ?? null,
      busy: check.isPending || save.isPending,
      error: updateError,
      onChannel: (channel) => save.mutate(channel),
      onCheck: () => check.mutate(),
    }),
    storageRow({
      read: queryState(inventoryQuery, bridgeReady),
      inventory,
      paths,
      desktop: summary?.runtime.bridge_status === "ready",
      scanning: scan.isPending || inventory?.scan_status.status === "running",
      scanError: scan.error ? errorText(scan.error) : null,
      onRescan: () => scan.mutate(),
    }),
    diagnosticsRow({ read: summaryRead, summary, paths }),
    figuresRow(figureMotion),
  ];
}

// ---------- Figure animations

export function figuresRow(motion: FigureMotion): SettingRow {
  return {
    id: "figure-animations",
    group: "App",
    label: "Figure animations",
    meta: "This computer",
    help: "Whether the line figures on empty screens move. By default they follow your system's animation setting.",
    state: motion === "always" ? "Always animated" : "Following the system setting",
    tone: "idle",
    updated: "—",
    control: (
      <Select
        block={false}
        aria-label="Figure animations"
        value={motion}
        onChange={(event) => saveFigureMotion(event.target.value as FigureMotion)}
        style={SMALL_SELECT}
      >
        <option value="system">Follow system</option>
        <option value="always">Always animate</option>
      </Select>
    ),
    sections: [],
  };
}

const SMALL_SELECT = { fontSize: "var(--text-sm)", padding: "3px 8px" };
