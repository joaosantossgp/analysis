"""One store for data update runs, jobs and per-company status (#726, ADR 0012; the only one since #728).

- the persistent worker queue is ``data_update_jobs`` (``DataUpdateJobRepository``); each single-company
  request is a ``company`` run with one job, and its public job id is the run id;
- batch runs of ``BatchRefreshJobManager`` persist to ``data_update_runs`` and ``data_update_run_log``
  (``BatchRunStore``);
- per-company results and ignore flags are in ``company_data_status``.

Readers use the migration-4 views ``compat_company_refresh_status`` and ``compat_refresh_jobs``, which
present these tables in the columns of the per-company status and job payloads.
"""
from __future__ import annotations

import hashlib
import json
import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import bindparam, create_engine, text
from sqlalchemy.exc import IntegrityError

from src.refresh.jobs import (
    JOB_STAGE_PLANNING,
    JOB_STAGE_QUEUED,
    JOB_STATE_ERROR,
    JOB_STATE_SUCCESS,
    PLANNING_MESSAGE,
    QUEUED_MESSAGE,
    STALE_FAILED_MESSAGE,
    STALE_REQUEUED_MESSAGE,
    CompanyReadModelSnapshot,
    RefreshJobRecord,
    utc_now,
    utc_now_iso,
)
from src.refresh.local_database_state import job_scope

logger = logging.getLogger(__name__)

BATCH_KINDS = ("data_update", "retry", "batch")
_ACTIVE = ("queued", "running")


# --- per-company durable status ---------------------------------------------------------------

_STATUS_UPSERT = """
    INSERT INTO company_data_status (
        cd_cvm, last_attempt_at, last_success_at, last_status, last_error, last_start_year, last_end_year,
        last_rows_inserted, read_model_updated_at, last_run_id, updated_at
    ) VALUES (
        :cd_cvm, :last_attempt_at, :last_success_at, :last_status, :last_error, :last_start_year, :last_end_year,
        :last_rows_inserted, :read_model_updated_at, :last_run_id, :updated_at
    )
    ON CONFLICT(cd_cvm) DO UPDATE SET
        last_attempt_at = excluded.last_attempt_at,
        last_success_at = COALESCE(excluded.last_success_at, company_data_status.last_success_at),
        last_status = excluded.last_status,
        last_error = excluded.last_error,
        last_start_year = excluded.last_start_year,
        last_end_year = excluded.last_end_year,
        last_rows_inserted = {rows},
        read_model_updated_at = {read_model},
        last_run_id = excluded.last_run_id,
        updated_at = excluded.updated_at
"""
# Worker results keep the previous value when none is given; batch results only replace it on success
# (the rules of the pre-#728 worker store and of HeadlessRefreshService.sync_refresh_status).
_WORKER_RESULT = text(_STATUS_UPSERT.format(
    rows="COALESCE(excluded.last_rows_inserted, company_data_status.last_rows_inserted)",
    read_model="COALESCE(excluded.read_model_updated_at, company_data_status.read_model_updated_at)",
))
_BATCH_RESULT = text(_STATUS_UPSERT.format(
    rows="CASE WHEN excluded.last_status = 'success' THEN excluded.last_rows_inserted "
         "ELSE company_data_status.last_rows_inserted END",
    read_model="CASE WHEN excluded.last_status = 'success' THEN COALESCE(excluded.read_model_updated_at, "
               "company_data_status.read_model_updated_at) ELSE company_data_status.read_model_updated_at END",
))


def write_company_results(conn, rows: list[dict[str, Any]], *, run_id: int | None) -> None:
    """Batch results of ``HeadlessRefreshService.sync_refresh_status``; ``run_id`` is the batch run, if recorded."""
    keys = ("cd_cvm", "last_attempt_at", "last_success_at", "last_status", "last_error", "last_start_year",
            "last_end_year", "last_rows_inserted", "read_model_updated_at", "updated_at")
    conn.execute(_BATCH_RESULT, [{**{key: row[key] for key in keys}, "last_run_id": run_id} for row in rows])


def set_ignored(conn, *, cd_cvm: int, ignored: bool, ignored_at: str | None, reason: str | None,
                updated_at: str) -> None:
    """The analyst's ignore flag; a company never updated gets a status row with only the flag."""
    conn.execute(text("""
        INSERT INTO company_data_status (cd_cvm, ignored, ignored_at, ignored_reason, updated_at)
        VALUES (:cd_cvm, :ignored, :ignored_at, :reason, :updated_at)
        ON CONFLICT(cd_cvm) DO UPDATE SET
            ignored = excluded.ignored,
            ignored_at = excluded.ignored_at,
            ignored_reason = excluded.ignored_reason,
            updated_at = excluded.updated_at
    """), {"cd_cvm": int(cd_cvm), "ignored": int(bool(ignored)), "ignored_at": ignored_at, "reason": reason,
           "updated_at": updated_at})


def read_ignored(conn) -> list[dict[str, Any]]:
    """Ignored companies; on a legacy file (not yet upgraded, #728) also those of its old status table."""
    sql = "SELECT cd_cvm, ignored_at, ignored_reason FROM company_data_status WHERE ignored = 1"
    if conn.exec_driver_sql("SELECT 1 FROM sqlite_master WHERE name = 'company_refresh_status'").first():
        sql += (" UNION SELECT cd_cvm, ignored_at, ignored_reason FROM company_refresh_status WHERE ignored = 1 "
                "AND cd_cvm NOT IN (SELECT cd_cvm FROM company_data_status WHERE ignored = 1)")
    return [dict(row) for row in conn.execute(text(sql)).mappings()]


# The upgrade (#727) copies the analyst's ignore flags from a legacy database attached as ``legacy``: they
# are user decisions, not refresh results, so nothing else of its status rows is copied. A legacy file opened
# by this app also keeps flags set before the upgrade in company_data_status (migration 4): ignored in either
# table is ignored, and company_data_status's own values win (it is copied last).
_IGNORED_FROM_LEGACY = {
    "company_refresh_status": "COALESCE(updated_at, ignored_at, :converted_at)",
    "company_data_status": "updated_at",
}
IGNORED_FROM_LEGACY_SQL = """
    INSERT INTO company_data_status (cd_cvm, ignored, ignored_at, ignored_reason, updated_at)
    SELECT cd_cvm, 1, ignored_at, ignored_reason, {updated_at}
    FROM legacy.{table}
    WHERE ignored = 1
    ON CONFLICT(cd_cvm) DO UPDATE SET
        ignored = 1,
        ignored_at = excluded.ignored_at,
        ignored_reason = excluded.ignored_reason
"""


def copy_ignored_from_legacy(conn, *, converted_at: str) -> int:
    """Run ``IGNORED_FROM_LEGACY_SQL`` for each status table the attached ``legacy`` database has; returns the
    number of distinct companies ignored there, which the upgrade checks against the copy."""
    present = [table for table in _IGNORED_FROM_LEGACY if conn.exec_driver_sql(
        "SELECT 1 FROM legacy.sqlite_master WHERE type = 'table' AND name = ?", (table,)).first()]
    for table in present:
        conn.execute(text(IGNORED_FROM_LEGACY_SQL.format(table=table, updated_at=_IGNORED_FROM_LEGACY[table])),
                     {"converted_at": converted_at})
    if not present:
        return 0
    return int(conn.exec_driver_sql("SELECT COUNT(*) FROM (" + " UNION ".join(
        f"SELECT cd_cvm FROM legacy.{table} WHERE ignored = 1" for table in present) + ")").scalar())


# --- worker queue ------------------------------------------------------------------------------

class DataUpdateJobRepository:
    """The persistent per-company worker queue on ``data_update_jobs``: claims, leases, heartbeats, retries.

    Reads go through ``compat_refresh_jobs``; a job's ``id`` is its run id. Heartbeats and progress touch
    only the job row: the status view reads them from there. Migration 4 creates the tables.
    """

    _JOBS = "compat_refresh_jobs"

    def __init__(self, engine):
        self.engine = engine

    def ensure_schema(self) -> None:
        """Migration 4 creates the tables (``init_db_tables``); nothing to create lazily."""

    def get_active_job_for_company(self, cd_cvm: int) -> RefreshJobRecord | None:
        with self.engine.connect() as conn:
            row = self._get_active_job_row(conn, cd_cvm=cd_cvm)
        return RefreshJobRecord.from_row(row) if row else None

    def enqueue_job(self, *, cd_cvm: int, company_name: str, source_scope: str, start_year: int,
                    end_year: int) -> RefreshJobRecord | None:
        now_iso = utc_now_iso()
        try:
            with self.engine.begin() as conn:
                if self._get_active_job_row(conn, cd_cvm=cd_cvm) is not None:
                    return None
                baseline = self._load_read_model_snapshot(conn, cd_cvm=cd_cvm)
                run_id = self._insert_run(conn, source_scope=source_scope, start_year=start_year,
                                          end_year=end_year, state="queued", at=now_iso)
                # The partial unique index refuses a second active job for the company (IntegrityError):
                # leaving the block by exception rolls the run row back too.
                conn.execute(text("""
                    INSERT INTO data_update_jobs (
                        run_id, cd_cvm, state, stage, progress_current, progress_total, progress_message,
                        baseline_read_model_fingerprint, baseline_readable_years_count, baseline_latest_readable_year
                    ) VALUES (:run_id, :cd_cvm, 'queued', :stage, 0, 1, :message, :fingerprint, :years, :latest)
                """), {"run_id": run_id, "cd_cvm": int(cd_cvm), "stage": JOB_STAGE_QUEUED, "message": QUEUED_MESSAGE,
                       "fingerprint": baseline.fingerprint, "years": baseline.readable_years_count,
                       "latest": baseline.latest_readable_year})
                conn.execute(text("""
                    INSERT INTO company_data_status (cd_cvm, last_run_id, updated_at) VALUES (:cd_cvm, :run_id, :now)
                    ON CONFLICT(cd_cvm) DO UPDATE SET last_run_id = excluded.last_run_id, updated_at = excluded.updated_at
                """), {"cd_cvm": int(cd_cvm), "run_id": run_id, "now": now_iso})
                return RefreshJobRecord.from_row(self._get_job_row(conn, job_id=str(run_id)))
        except IntegrityError:
            return None

    def mark_already_current(self, *, cd_cvm: int, company_name: str, source_scope: str, start_year: int,
                             end_year: int, message: str) -> dict[str, Any]:
        """A request with nothing to do: a finished run whose job never entered the queue."""
        now_iso = utc_now_iso()
        with self.engine.begin() as conn:
            existing = self._status_row(conn, cd_cvm)
            run_id = self._insert_run(conn, source_scope=source_scope, start_year=start_year, end_year=end_year,
                                      state=JOB_STATE_SUCCESS, at=now_iso, finished=True)
            conn.execute(text("""
                INSERT INTO data_update_jobs (run_id, cd_cvm, state, progress_current, progress_total,
                    progress_message, finished_at)
                VALUES (:run_id, :cd_cvm, 'already_current', 1, 1, :message, :now)
            """), {"run_id": run_id, "cd_cvm": int(cd_cvm), "message": str(message), "now": now_iso})
            conn.execute(_WORKER_RESULT, {
                "cd_cvm": int(cd_cvm), "last_attempt_at": now_iso,
                "last_success_at": (existing or {}).get("last_success_at") or now_iso,
                "last_status": JOB_STATE_SUCCESS, "last_error": None, "last_start_year": int(start_year),
                "last_end_year": int(end_year), "last_rows_inserted": None,
                "read_model_updated_at": self._resolve_read_model_updated_at(conn, cd_cvm=cd_cvm, existing_row=existing),
                "last_run_id": run_id, "updated_at": now_iso,
            })
        return {"accepted_at": now_iso, "message": str(message)}

    def peek_next_job(self) -> RefreshJobRecord | None:
        """Observe FIFO admission without claiming."""
        with self.engine.connect() as conn:
            row = self._next_queued_row(conn)
        return RefreshJobRecord.from_row(row) if row else None

    def claim_next_job(self, *, worker_id: str) -> RefreshJobRecord | None:
        now_iso = utc_now_iso()
        with self.engine.begin() as conn:
            queued = self._next_queued_row(conn)
            if queued is None:
                return None
            # Conditional update: of two workers that saw the same queued job, only one claims it.
            claimed = conn.execute(text("""
                UPDATE data_update_jobs
                SET state = 'running', stage = :stage, started_at = COALESCE(started_at, :now), heartbeat_at = :now,
                    worker_id = :worker_id, attempt_count = attempt_count + 1, progress_current = 0,
                    progress_total = 1, progress_message = :message, error_message = NULL
                WHERE id = :id AND state = 'queued'
            """), {"id": int(queued["enqueue_sequence"]), "now": now_iso, "worker_id": str(worker_id),
                   "stage": JOB_STAGE_PLANNING, "message": PLANNING_MESSAGE})
            if int(claimed.rowcount or 0) <= 0:
                return None
            self._set_run_state(conn, queued["id"], "running", now_iso, started=True)
            return RefreshJobRecord.from_row(self._get_job_row(conn, job_id=queued["id"]))

    def heartbeat(self, *, job_id: str) -> None:
        with self.engine.begin() as conn:
            conn.execute(text(
                "UPDATE data_update_jobs SET heartbeat_at = :now WHERE run_id = :run_id AND state = 'running'"
            ), {"now": utc_now_iso(), "run_id": _run_id(job_id)})

    def update_progress(self, *, job_id: str, stage: str, current: int, total: int,
                        message: str) -> RefreshJobRecord | None:
        now_iso = utc_now_iso()
        with self.engine.begin() as conn:
            conn.execute(text("""
                UPDATE data_update_jobs
                SET state = 'running', stage = :stage, progress_current = :current, progress_total = :total,
                    progress_message = :message, heartbeat_at = :now, started_at = COALESCE(started_at, :now)
                WHERE run_id = :run_id
            """), {"run_id": _run_id(job_id), "stage": str(stage), "current": int(current), "total": max(1, int(total)),
                   "message": str(message), "now": now_iso})
            row = self._get_job_row(conn, job_id=job_id)
        return RefreshJobRecord.from_row(row) if row else None

    def complete_job(self, *, job_id: str, final_state: str, message: str, error_message: str | None = None,
                     last_rows_inserted: int | None = None,
                     read_model_updated_at: str | None = None) -> RefreshJobRecord | None:
        now_iso = utc_now_iso()
        with self.engine.begin() as conn:
            conn.execute(text("""
                UPDATE data_update_jobs
                SET state = :state, stage = NULL, heartbeat_at = :now, finished_at = :now, error_message = :error,
                    progress_message = :message, progress_current = COALESCE(progress_total, progress_current, 1),
                    progress_total = COALESCE(progress_total, 1)
                WHERE run_id = :run_id
            """), {"run_id": _run_id(job_id), "state": str(final_state), "now": now_iso,
                   "error": str(error_message) if error_message is not None else None, "message": str(message)})
            row = self._get_job_row(conn, job_id=job_id)
            if row is None:
                return None
            success = final_state == JOB_STATE_SUCCESS
            self._finish(conn, row, final_state, now_iso,
                         last_error=str(error_message) if final_state == JOB_STATE_ERROR and error_message else None,
                         last_rows_inserted=int(last_rows_inserted) if success and last_rows_inserted is not None else None,
                         read_model_updated_at=(str(read_model_updated_at) if read_model_updated_at is not None
                                                else (now_iso if success else None)))
        return RefreshJobRecord.from_row(row)

    def recover_stale_jobs(self, *, lease_seconds: int, max_attempts: int) -> int:
        cutoff_iso = (utc_now() - timedelta(seconds=max(1, int(lease_seconds)))).isoformat()
        with self.engine.begin() as conn:
            rows = conn.execute(text(f"""
                SELECT * FROM {self._JOBS}
                WHERE state = 'running' AND COALESCE(heartbeat_at, started_at, requested_at) < :cutoff
                ORDER BY requested_at ASC, enqueue_sequence ASC
            """), {"cutoff": cutoff_iso}).mappings().all()
            for row in rows:
                now_iso = utc_now_iso()
                if int(row["attempt_count"] or 0) >= int(max_attempts):
                    conn.execute(text("""
                        UPDATE data_update_jobs
                        SET state = 'error', stage = NULL, finished_at = :now, heartbeat_at = :now,
                            error_message = :message, progress_message = :message
                        WHERE id = :id
                    """), {"id": int(row["enqueue_sequence"]), "now": now_iso, "message": STALE_FAILED_MESSAGE})
                    self._finish(conn, dict(row), JOB_STATE_ERROR, now_iso, last_error=STALE_FAILED_MESSAGE,
                                 last_rows_inserted=None, read_model_updated_at=None)
                    continue
                conn.execute(text("""
                    UPDATE data_update_jobs
                    SET state = 'queued', stage = :stage, started_at = NULL, heartbeat_at = NULL, worker_id = NULL,
                        error_message = NULL, progress_current = 0, progress_total = 1, progress_message = :message
                    WHERE id = :id
                """), {"id": int(row["enqueue_sequence"]), "stage": JOB_STAGE_QUEUED, "message": STALE_REQUEUED_MESSAGE})
                self._set_run_state(conn, row["id"], "queued", now_iso)
        return len(rows)

    # helpers

    def load_read_model_snapshot(self, *, cd_cvm: int) -> CompanyReadModelSnapshot:
        with self.engine.connect() as conn:
            return self._load_read_model_snapshot(conn, cd_cvm=cd_cvm)

    def _load_read_model_snapshot(
        self,
        conn,
        *,
        cd_cvm: int,
    ) -> CompanyReadModelSnapshot:
        readable_year_rows = conn.execute(
            text(
                """
                SELECT DISTINCT "REPORT_YEAR" AS report_year
                FROM compat_financial_reports
                WHERE "CD_CVM" = :cd_cvm
                  AND "PERIOD_LABEL" = CAST("REPORT_YEAR" AS TEXT)
                ORDER BY "REPORT_YEAR" ASC
                """
            ),
            {"cd_cvm": int(cd_cvm)},
        ).mappings().all()
        readable_years = tuple(
            int(row["report_year"])
            for row in readable_year_rows
            if row.get("report_year") is not None
        )
        if not readable_years:
            return CompanyReadModelSnapshot(
                cd_cvm=int(cd_cvm),
                readable_years=(),
                readable_years_count=0,
                latest_readable_year=None,
                fingerprint="empty",
            )

        data_rows = conn.execute(
            text(
                """
                SELECT
                    "REPORT_YEAR" AS report_year,
                    "STATEMENT_TYPE" AS statement_type,
                    "PERIOD_LABEL" AS period_label,
                    "LINE_ID_BASE" AS line_id_base,
                    "CD_CONTA" AS cd_conta,
                    "DS_CONTA" AS ds_conta,
                    "STANDARD_NAME" AS standard_name,
                    "QA_CONFLICT" AS qa_conflict,
                    "VL_CONTA" AS vl_conta
                FROM compat_financial_reports
                WHERE "CD_CVM" = :cd_cvm
                  AND "REPORT_YEAR" IN :report_years
                ORDER BY
                    "REPORT_YEAR" ASC,
                    "STATEMENT_TYPE" ASC,
                    "PERIOD_LABEL" ASC,
                    "LINE_ID_BASE" ASC
                """
            ).bindparams(bindparam("report_years", expanding=True)),
            {
                "cd_cvm": int(cd_cvm),
                "report_years": list(readable_years),
            },
        ).mappings().all()

        hasher = hashlib.sha256()
        hasher.update(f"cd_cvm:{int(cd_cvm)}".encode("utf-8"))
        for report_year in readable_years:
            hasher.update(f"|year:{int(report_year)}".encode("utf-8"))
        for row in data_rows:
            normalized_row = {
                "report_year": int(row["report_year"]),
                "statement_type": row.get("statement_type"),
                "period_label": row.get("period_label"),
                "line_id_base": row.get("line_id_base"),
                "cd_conta": row.get("cd_conta"),
                "ds_conta": row.get("ds_conta"),
                "standard_name": row.get("standard_name"),
                "qa_conflict": row.get("qa_conflict"),
                "vl_conta": row.get("vl_conta"),
            }
            hasher.update(
                json.dumps(
                    normalized_row,
                    ensure_ascii=True,
                    sort_keys=True,
                    separators=(",", ":"),
                    default=str,
                ).encode("utf-8")
            )
            hasher.update(b"\n")
        return CompanyReadModelSnapshot(
            cd_cvm=int(cd_cvm),
            readable_years=readable_years,
            readable_years_count=len(readable_years),
            latest_readable_year=readable_years[-1],
            fingerprint=hasher.hexdigest(),
        )

    def _resolve_read_model_updated_at(
        self,
        conn,
        *,
        cd_cvm: int,
        existing_row: dict[str, Any] | None,
    ) -> str | None:
        existing_value = (
            str(existing_row["read_model_updated_at"])
            if existing_row is not None
            and existing_row.get("read_model_updated_at") is not None
            else None
        )
        if existing_value:
            return existing_value

        snapshot = self._load_read_model_snapshot(conn, cd_cvm=cd_cvm)
        if snapshot.readable_years_count <= 0:
            return None

        company_updated_at = conn.execute(
            text(
                """
                SELECT updated_at
                FROM companies
                WHERE cd_cvm = :cd_cvm
                """
            ),
            {"cd_cvm": int(cd_cvm)},
        ).scalar()
        return str(company_updated_at) if company_updated_at is not None else None

    def _finish(self, conn, job: dict[str, Any], final_state: str, now_iso: str, *, last_error: str | None,
                last_rows_inserted: int | None, read_model_updated_at: str | None) -> None:
        """Close the job's run and record the company's result."""
        conn.execute(text("""
            UPDATE data_update_runs
            SET state = :state, finished_at = :now, updated_at = :now, error_message = :error, companies_done = 1
            WHERE id = :id
        """), {"id": _run_id(job["id"]), "now": now_iso, "error": last_error,
               "state": JOB_STATE_ERROR if final_state == JOB_STATE_ERROR else JOB_STATE_SUCCESS})
        conn.execute(_WORKER_RESULT, {
            "cd_cvm": int(job["cd_cvm"]), "last_attempt_at": str(job["requested_at"]),
            "last_success_at": now_iso if final_state == JOB_STATE_SUCCESS else None,
            "last_status": str(final_state), "last_error": last_error,
            "last_start_year": int(job["start_year"]), "last_end_year": int(job["end_year"]),
            "last_rows_inserted": last_rows_inserted, "read_model_updated_at": read_model_updated_at,
            "last_run_id": _run_id(job["id"]), "updated_at": now_iso,
        })

    @staticmethod
    def _insert_run(conn, *, source_scope: str, start_year: int, end_year: int, state: str, at: str,
                    finished: bool = False) -> int:
        return int(conn.execute(text("""
            INSERT INTO data_update_runs (kind, source_scope, start_year, end_year, state, requested_at, finished_at,
                updated_at, companies_total, companies_done)
            VALUES ('company', :scope, :start, :end, :state, :at, :finished_at, :at, 1, :done)
        """), {"scope": str(source_scope), "start": int(start_year), "end": int(end_year), "state": state, "at": at,
               "finished_at": at if finished else None, "done": 1 if finished else 0}).lastrowid)

    @staticmethod
    def _set_run_state(conn, job_id: str, state: str, now_iso: str, *, started: bool = False) -> None:
        conn.execute(text(
            "UPDATE data_update_runs SET state = :state, updated_at = :now"
            + (", started_at = COALESCE(started_at, :now)" if started else "")
            + " WHERE id = :id"
        ), {"id": _run_id(job_id), "state": state, "now": now_iso})

    def _next_queued_row(self, conn) -> dict[str, Any] | None:
        row = conn.execute(text(f"""
            SELECT * FROM {self._JOBS} WHERE state = 'queued'
            ORDER BY requested_at ASC, enqueue_sequence ASC LIMIT 1
        """)).mappings().fetchone()
        return dict(row) if row is not None else None

    @classmethod
    def _get_job_row(cls, conn, *, job_id: str) -> dict[str, Any] | None:
        row = conn.execute(text(f"SELECT * FROM {cls._JOBS} WHERE id = :id"), {"id": str(job_id)}).mappings().fetchone()
        return dict(row) if row is not None else None

    @classmethod
    def _get_active_job_row(cls, conn, *, cd_cvm: int) -> dict[str, Any] | None:
        row = conn.execute(text(
            f"SELECT * FROM {cls._JOBS} WHERE cd_cvm = :cd_cvm AND state IN ('queued', 'running')"
        ), {"cd_cvm": int(cd_cvm)}).mappings().fetchone()
        return dict(row) if row is not None else None

    @staticmethod
    def _status_row(conn, cd_cvm: int) -> dict[str, Any] | None:
        row = conn.execute(text("SELECT * FROM company_data_status WHERE cd_cvm = :cd_cvm"),
                           {"cd_cvm": int(cd_cvm)}).mappings().fetchone()
        return dict(row) if row is not None else None


def _run_id(job_id: Any) -> int | None:
    """Public job ids are run ids; anything else (an old uuid) matches no row."""
    text_id = str(job_id or "")
    return int(text_id) if text_id.isdigit() else None


# --- batch runs ---------------------------------------------------------------------------------

def _run_row(job: dict[str, Any]) -> dict[str, Any]:
    """A batch job dict as a ``data_update_runs`` row (without its id and log)."""
    scope = job_scope(job)
    request = job.get("request") or {}

    def _int(value):
        return int(value) if value is not None else None

    return {
        "kind": scope if scope in ("data_update", "retry") else "batch",
        "mode": job.get("mode"),
        "start_year": _int(request.get("start_year")),
        "end_year": _int(request.get("end_year")),
        "state": job.get("state"),
        "requested_at": job.get("accepted_at") or job.get("created_at"),
        "started_at": job.get("started_at"),
        "finished_at": job.get("finished_at"),
        "updated_at": job.get("updated_at"),
        "error_message": job.get("error"),
        "companies_total": int(job.get("queued") or 0),
        "companies_done": int(job.get("processed") or 0),
        "companies_failed": int(job.get("failures") or 0),
        "current_cd_cvm": _int(job.get("current_cvm")),
        "stage": job.get("stage"),
        "progress_current": _int(job.get("progress_current")),
        "progress_total": _int(job.get("progress_total")),
        "companies_started_at": job.get("companies_started_at"),
    }


def _run_job(row: dict[str, Any], log_lines: list[str]) -> dict[str, Any]:
    """The persisted job dict a ``data_update_runs`` row stands for."""
    scope = row["kind"] if row["kind"] != "batch" else None
    return {
        "job_id": str(row["id"]),
        "state": row["state"],
        "status": row["state"],
        "mode": row["mode"],
        "accepted_at": row["requested_at"],
        "created_at": row["requested_at"],
        "updated_at": row["updated_at"],
        "started_at": row["started_at"],
        "finished_at": row["finished_at"],
        "queued": int(row["companies_total"] or 0),
        "processed": int(row["companies_done"] or 0),
        "failures": int(row["companies_failed"] or 0),
        "current_cvm": row["current_cd_cvm"],
        "stage": row["stage"],
        "progress_current": row["progress_current"],
        "progress_total": row["progress_total"],
        "companies_started_at": row["companies_started_at"],
        "log_lines": log_lines,
        # The company list of a finished run is not kept: no surface reads it once the run stops.
        "params": {"scope": scope} if scope else {},
        "scope": scope,
        "request": {"companies": [], "start_year": row["start_year"], "end_year": row["end_year"]},
        "error": row["error_message"],
        "result": None,
    }


def load_batch_runs(engine, *, limit: int) -> dict[str, dict[str, Any]]:
    """Batch runs as job dicts: every active one plus the latest finished, ``limit`` in all (the file's rule)."""
    with engine.connect() as conn:
        rows = [dict(row) for row in conn.execute(text(
            "SELECT * FROM data_update_runs WHERE kind IN :kinds ORDER BY requested_at DESC, id DESC"
        ).bindparams(bindparam("kinds", expanding=True)), {"kinds": list(BATCH_KINDS)}).mappings()]
        active = [row for row in rows if row["state"] in _ACTIVE]
        kept = active + [row for row in rows if row["state"] not in _ACTIVE][: max(0, limit - len(active))]
        logs: dict[int, list[str]] = {row["id"]: [] for row in kept}
        if kept:
            for run_id, message in conn.execute(text(
                "SELECT run_id, message FROM data_update_run_log WHERE run_id IN :ids ORDER BY run_id, position"
            ).bindparams(bindparam("ids", expanding=True)), {"ids": list(logs)}):
                logs[run_id].append(message)
    kept.sort(key=lambda row: str(row["requested_at"] or ""), reverse=True)
    return {str(row["id"]): _run_job(row, logs[row["id"]]) for row in kept}


def read_batch_runs(db_path: Path, *, limit: int) -> list[dict[str, Any]]:
    """Read-only load for surfaces with no job manager in this process; never writes the database."""
    if not Path(db_path).exists():
        return []
    engine = create_engine(f"sqlite:///file:{Path(db_path).as_posix()}?mode=ro&uri=true")
    try:
        return list(load_batch_runs(engine, limit=limit).values())
    except Exception:
        logger.exception("could not read data update runs")
        return []
    finally:
        engine.dispose()


class BatchRunStore:
    """Persistence of ``BatchRefreshJobManager`` jobs in ``data_update_runs`` (before #726, a JSON file).

    The manager's in-memory jobs stay the live source; this keeps what the file kept. It owns its
    engine and closes its connections after each call, so a database reset can delete the file.
    """

    def __init__(self, engine) -> None:
        self.engine = engine
        self._saved: dict[str, tuple] = {}

    def load(self, *, limit: int) -> dict[str, dict[str, Any]]:
        try:
            jobs = load_batch_runs(self.engine, limit=limit)
        finally:
            self.engine.dispose()
        self._saved = {job_id: self._signature(job) for job_id, job in jobs.items()}
        return jobs

    def insert(self, job: dict[str, Any]) -> str:
        """Records a new run and returns its id, the job's public id."""
        row = _run_row(job)
        try:
            with self.engine.begin() as conn:
                run_id = conn.execute(text(
                    f"INSERT INTO data_update_runs ({', '.join(row)}) VALUES ({', '.join(':' + key for key in row)})"
                ), row).lastrowid
                self._write_log(conn, run_id, job)
        finally:
            self.engine.dispose()
        self._saved[str(run_id)] = self._signature(job)
        return str(run_id)

    def save(self, jobs: list[dict[str, Any]]) -> None:
        """Writes the jobs that changed since the last save. A failed write is logged, not raised: the
        in-memory job keeps running and the next save retries it."""
        changed = [job for job in jobs if self._saved.get(str(job.get("job_id"))) != self._signature(job)]
        if not changed:
            return
        try:
            with self.engine.begin() as conn:
                for job in changed:
                    row = _run_row(job)
                    conn.execute(text(
                        f"UPDATE data_update_runs SET {', '.join(f'{key} = :{key}' for key in row)} WHERE id = :id"
                    ), {**row, "id": int(job["job_id"])})
                    self._write_log(conn, int(job["job_id"]), job)
        except Exception:
            logger.exception("could not save data update runs")
            return
        finally:
            self.engine.dispose()
        self._saved.update({str(job["job_id"]): self._signature(job) for job in changed})

    @staticmethod
    def _write_log(conn, run_id: int, job: dict[str, Any]) -> None:
        conn.execute(text("DELETE FROM data_update_run_log WHERE run_id = :run_id"), {"run_id": run_id})
        lines = [{"run_id": run_id, "position": index, "message": str(line)}
                 for index, line in enumerate(job.get("log_lines") or [])]
        if lines:
            conn.execute(text(
                "INSERT INTO data_update_run_log (run_id, position, message) VALUES (:run_id, :position, :message)"
            ), lines)

    @staticmethod
    def _signature(job: dict[str, Any]) -> tuple:
        return tuple(_run_row(job).items()), tuple(map(str, job.get("log_lines") or []))
