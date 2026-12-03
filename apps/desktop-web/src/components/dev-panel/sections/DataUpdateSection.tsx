import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";

import { StateBanner } from "@/components/feedback/StateBanner";
import { Button } from "@/components/ui/Button";
import { Input } from "@/components/ui/Input";
import {
  devGetRawState,
  devResetJobs,
  devResetUniverse,
  devSimulateRefresh,
  devStartSmallSetup,
  type DevSimulateMode,
} from "@/lib/api/devTools";

import { SectionFrame } from "../SectionFrame";
import type { DevPanelSection } from "../sections";

export const DEV_RAW_STATE_QUERY_KEY = ["dev-raw-state"] as const;

/** How often the open job inspector reads the database again. */
const INSPECTOR_POLL_MS = 2000;

const OUTCOMES: Array<{ mode: DevSimulateMode; label: string; title: string }> = [
  { mode: "success", label: "Success", title: "Adds one finished job that succeeded" },
  { mode: "partial", label: "Partial", title: "Adds one job that succeeded and one that failed" },
  { mode: "fail", label: "Failed", title: "Adds one finished job that failed" },
  { mode: "slow", label: "Slow", title: "Adds one job that moves through every stage in about 14 seconds" },
];

type UpdateAction = DevSimulateMode | "reset-universe" | "reset-jobs" | "setup";

/** Runs one data action, refreshes the views it changes and says what it did. */
export async function runDataAction(action: UpdateAction, count: number, queryClient: QueryClient): Promise<string> {
  if (action === "reset-universe" || action === "reset-jobs") {
    await (action === "reset-universe" ? devResetUniverse() : devResetJobs());
    void queryClient.invalidateQueries();
    return action === "reset-universe" ? "Company universe reset." : "Refresh jobs reset.";
  }
  if (action === "setup") {
    const result = await devStartSmallSetup(count);
    void queryClient.invalidateQueries({ queryKey: ["refresh-jobs"] });
    return `Small setup with ${count} companies: ${result.status}${result.message ? ` (${result.message})` : ""}.`;
  }
  const jobId = await devSimulateRefresh(action);
  void queryClient.invalidateQueries({ queryKey: ["refresh-jobs"] });
  const label = OUTCOMES.find((outcome) => outcome.mode === action)?.label;
  return `Simulated data update (${label}) created${jobId ? `: job ${jobId}` : ""}.`;
}

const MUTED = { color: "var(--color-text-tertiary)" };

function text(value: unknown): string {
  return value === null || value === undefined || value === "" ? "—" : String(value);
}

function stateColor(state: unknown): string {
  if (state === "success") return "var(--color-state-ok)";
  if (state === "error") return "var(--color-state-err)";
  return "var(--color-text-primary)";
}

/** Recent refresh jobs and app settings, read again every 2 s while mounted (the fold is open). */
export function JobInspector() {
  const raw = useQuery({
    queryKey: DEV_RAW_STATE_QUERY_KEY,
    queryFn: devGetRawState,
    refetchInterval: INSPECTOR_POLL_MS,
    retry: false,
  });
  if (raw.isPending) return <StateBanner variant="loading" size="dense" title="Reading refresh jobs…" />;
  if (raw.isError) {
    return (
      <StateBanner
        variant="error"
        size="dense"
        title="Job inspector unavailable"
        message={raw.error.message}
        onRetry={() => void raw.refetch()}
      />
    );
  }
  const { refresh_jobs: jobs, app_settings: settings } = raw.data;
  return (
    <div className="flex flex-col gap-2">
      {jobs.length === 0 ? (
        <p className="text-sm" style={{ ...MUTED, margin: 0 }}>
          No refresh jobs.
        </p>
      ) : (
        <table className="w-full font-mono text-xs" style={{ borderCollapse: "collapse" }}>
          <caption className="pb-1 text-left font-sans text-xs" style={MUTED}>
            Last {jobs.length} refresh jobs, newest first
          </caption>
          <thead>
            <tr style={{ ...MUTED, textAlign: "left" }}>
              <th className="pb-1 font-normal">State</th>
              <th className="pb-1 font-normal">Stage</th>
              <th className="pb-1 font-normal">Company</th>
              <th className="pb-1 text-right font-normal">Progress</th>
            </tr>
          </thead>
          {jobs.map((job) => (
            <tbody
              key={String(job.id)}
              title={`Job ${text(job.id)}, requested ${text(job.requested_at)}`}
              style={{ borderTop: "1px solid var(--color-border-subtle)" }}
            >
              <tr>
                <td className="py-0.5" style={{ color: stateColor(job.state) }}>
                  {text(job.state)}
                </td>
                <td className="py-0.5" style={{ color: "var(--color-text-secondary)" }}>
                  {text(job.stage)}
                </td>
                <td className="py-0.5" style={{ color: "var(--color-text-primary)" }}>
                  {text(job.company_name ?? job.cd_cvm)}
                </td>
                <td className="py-0.5 text-right" style={{ color: "var(--color-text-secondary)" }}>
                  {job.progress_current == null ? "—" : `${job.progress_current}/${text(job.progress_total)}`}
                </td>
              </tr>
              {job.error_message ? (
                <tr>
                  <td colSpan={4} className="pb-0.5" style={{ color: "var(--color-state-err)", overflowWrap: "anywhere" }}>
                    {String(job.error_message)}
                  </td>
                </tr>
              ) : null}
            </tbody>
          ))}
        </table>
      )}
      {settings.length === 0 ? (
        <p className="text-sm" style={{ ...MUTED, margin: 0 }}>
          No app settings.
        </p>
      ) : (
        <dl
          className="grid gap-x-2 gap-y-0.5 text-xs"
          style={{ gridTemplateColumns: "max-content minmax(0, 1fr)", margin: 0 }}
          aria-label="App settings"
        >
          {settings.map((row) => (
            <div key={row.key} className="contents" title={`Updated ${text(row.updated_at)}`}>
              <dt className="font-mono" style={MUTED}>
                {row.key}
              </dt>
              <dd className="font-mono" style={{ margin: 0, overflowWrap: "anywhere", color: "var(--color-text-primary)" }}>
                {row.value ?? "null"}
              </dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}

function DataUpdateSection() {
  const queryClient = useQueryClient();
  const [count, setCount] = useState(5);
  const [inspecting, setInspecting] = useState(false);
  const action = useMutation({ mutationFn: (picked: UpdateAction) => runDataAction(picked, count, queryClient) });
  const button = (picked: UpdateAction) => ({
    size: "xs" as const,
    disabled: action.isPending,
    loading: action.isPending && action.variables === picked,
    onClick: () => action.mutate(picked),
  });

  return (
    <>
      <SectionFrame title="Data update">
        <div className="flex flex-wrap items-center gap-1">
          <span className="text-sm" style={MUTED}>
            Simulate:
          </span>
          {OUTCOMES.map((outcome) => (
            <Button key={outcome.mode} title={outcome.title} {...button(outcome.mode)}>
              {outcome.label}
            </Button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-1">
          <Button title="Deletes every company_universe row in this window's database" {...button("reset-universe")}>
            Reset universe
          </Button>
          <Button title="Deletes every data_update_jobs and company_data_status row in this window's database" {...button("reset-jobs")}>
            Reset jobs
          </Button>
          <span className="ml-1 flex items-center gap-1">
            <span className="text-sm" style={MUTED}>
              Setup
            </span>
            <Input
              mono
              block={false}
              aria-label="Companies for the small setup"
              type="number"
              min={1}
              max={10}
              value={count}
              onChange={(event) => setCount(Math.max(1, Math.min(10, Math.trunc(Number(event.target.value)) || 1)))}
              style={{ width: 44, padding: "1px 4px" }}
            />
            <Button
              aria-label={`Start a small setup with ${count} companies`}
              title="Refreshes missing data for the first N companies already in the local database"
              {...button("setup")}
            >
              Run
            </Button>
          </span>
        </div>
        {action.isSuccess ? (
          <p className="text-sm" role="status" style={{ color: "var(--color-text-secondary)", margin: 0 }}>
            ● {action.data}
          </p>
        ) : null}
        {action.error ? (
          <p className="text-sm" role="alert" style={{ color: "var(--color-state-err)", margin: 0 }}>
            ! {action.error.message}
          </p>
        ) : null}
      </SectionFrame>
      <SectionFrame title="Job inspector" wide>
        <details onToggle={(event) => setInspecting(event.currentTarget.open)}>
          <summary className="cursor-pointer text-sm" style={{ color: "var(--color-text-secondary)" }}>
            Job inspector
          </summary>
          {/* Mounted only while open, so the 2 s polling stops when the fold closes. */}
          <div className="mt-1.5">{inspecting ? <JobInspector /> : null}</div>
        </details>
      </SectionFrame>
    </>
  );
}

export const section: DevPanelSection = { id: "data-update", order: 600, Component: DataUpdateSection };
