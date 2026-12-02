import { callBridge, getBridgeMode, whenBridgeReady } from "../bridge/adapter";
import type {
  AppStatusPayload,
  OpenStatusPathResult,
  UpdateChannel,
  UpdateCheckResult,
  UpdateProgressStatus,
} from "../bridge/types";

const BROWSER_REASON =
  "Running in browser preview: pywebview bridge is unavailable. Launch with python -m desktop.app --vite or CVMAnalytics.exe --vite for local diagnostics.";

export type StatusPathKind = "data" | "database" | "output" | "logs" | "cache";

/** Runtime probes and the recent log tail; null in browser preview. Never forces an update check. */
export async function fetchAppStatus(): Promise<AppStatusPayload | null> {
  if (getBridgeMode() === "browser") return null;
  return callBridge("get_app_status", { force_update_check: false });
}

export async function openStatusPath(
  kind: StatusPathKind,
): Promise<OpenStatusPathResult> {
  if (getBridgeMode() === "browser") {
    throw new Error("Opening local folders is available only in Vite desktop mode.");
  }
  const response = await callBridge("open_status_path", { kind });
  if (!response.ok) {
    throw new Error(response.error || `Could not open ${kind} path.`);
  }
  return response;
}

export const UPDATE_CHECK_KEY = ["update-check"] as const;

/**
 * Stored result of the last update check (startup, "Check now" or a channel
 * change). Never contacts GitHub, so the shell may read and poll it. Waits for
 * pywebview's injection first; null in browser preview.
 */
export async function fetchStoredUpdateCheck(): Promise<UpdateCheckResult | null> {
  if ((await whenBridgeReady()) === "browser") return null;
  return callBridge("check_update", { force: false });
}

/** Last known update status; `force` asks GitHub again (an explicit refresh). */
export async function triggerCheckUpdate(params?: { force?: boolean }): Promise<UpdateCheckResult> {
  if (getBridgeMode() === "browser") {
    return { available: false, error: "Unavailable in browser preview mode." };
  }
  return callBridge("check_update", { force: params?.force ?? false });
}

export type UpdateChannelResult =
  | { mode: "desktop"; channel: UpdateChannel }
  | { mode: "browser"; channel: UpdateChannel; reason: string };

export async function fetchUpdateChannel(): Promise<UpdateChannelResult> {
  if (getBridgeMode() === "browser") {
    return { mode: "browser", channel: "releases", reason: BROWSER_REASON };
  }
  const { channel } = await callBridge("get_update_channel", {});
  return { mode: "desktop", channel };
}

export async function saveUpdateChannel(channel: UpdateChannel): Promise<UpdateChannel> {
  const response = await callBridge("set_update_channel", { channel });
  if (!response.ok) {
    throw new Error(response.error || "The update channel was not saved.");
  }
  return response.channel;
}

export async function triggerApplyUpdate(): Promise<{ started: boolean; error?: string }> {
  if (getBridgeMode() === "browser") {
    return { started: false, error: "Unavailable in browser preview mode." };
  }
  return callBridge("apply_update", {});
}

export async function fetchUpdateProgress(): Promise<UpdateProgressStatus> {
  if (getBridgeMode() === "browser") {
    return { status: "idle", percent: 0, error: null };
  }
  return callBridge("get_update_progress", {});
}

export async function triggerSnoozeUpdate(): Promise<{ ok: boolean; error?: string }> {
  if (getBridgeMode() === "browser") {
    return { ok: false, error: "Unavailable in browser preview mode." };
  }
  return callBridge("snooze_update", {});
}
