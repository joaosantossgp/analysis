/** Local database state contract (bridge `get_local_database_state`). */

export type LocalDatabaseStateKey =
  | "empty"
  | "files"
  | "updating"
  | "current"
  | "stale"
  | "partial"
  | "failed"
  /** The bridge could not read local files; `error` says why. */
  | "unknown";

export type LocalDatabaseRun = {
  job_id: string | null;
  scope: string | null;
  phase: "starting" | "files" | "companies" | "finalizing";
  files_done: number | null;
  files_total: number | null;
  processed: number;
  queued: number;
  failures: number;
  started_at: string | null;
  eta_seconds: number | null;
  /** The run's companies in processing order. */
  company_ids: number[];
  current_cvm: number | null;
};

export type LocalDatabaseLastRun = {
  job_id: string | null;
  scope: string | null;
  state: string | null;
  finished_at: string | null;
  queued: number;
  processed: number;
  failures: number;
  error: string | null;
};

export type LocalDatabaseFailure = {
  cd_cvm: number;
  company_name: string | null;
  error: string;
};

/** ADR 0012 upgrade (#727): a legacy database, and the old file an upgrade keeps. */
export type LocalDatabaseUpgrade = {
  /** Financial data is only in the old format: the upgrade runs before any data update. */
  required: boolean;
  /** The old database kept as a backup after an upgrade; null when there is none. */
  backup: {
    path: string;
    exists: boolean;
    bytes: number | null;
    converted_at: string;
    /** A full data update succeeded after the upgrade, so the analyst may delete it. */
    deletable: boolean;
  } | null;
};

export type LocalDatabaseState = {
  state: LocalDatabaseStateKey;
  has_statements: boolean;
  last_full_update_at: string | null;
  /** label/due are null when no full data update was ever recorded. */
  stale_reason: { label: string | null; due: string | null } | null;
  run: LocalDatabaseRun | null;
  last_run: LocalDatabaseLastRun | null;
  failures: LocalDatabaseFailure[];
  generated_at: string;
  /** Always sent by the bridge; nothing to upgrade without the dev flag (#728 ships it). */
  upgrade?: LocalDatabaseUpgrade;
  error?: string;
};
