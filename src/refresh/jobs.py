from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.engine import Engine

JOB_STATE_QUEUED = "queued"
JOB_STATE_RUNNING = "running"
JOB_STATE_SUCCESS = "success"
JOB_STATE_NO_DATA = "no_data"
JOB_STATE_ERROR = "error"
ACTIVE_JOB_STATES = (JOB_STATE_QUEUED, JOB_STATE_RUNNING)

JOB_STAGE_QUEUED = "queued"
JOB_STAGE_PLANNING = "planning"
JOB_STAGE_DOWNLOAD_EXTRACT = "download_extract"
JOB_STAGE_PROCESS_DATA = "process_data"
JOB_STAGE_PERSIST_REPORTS = "persist_reports"
JOB_STAGE_FINALIZING = "finalizing"

REFRESH_STAGE_WEIGHTS = {
    JOB_STAGE_PLANNING: 5.0,
    JOB_STAGE_DOWNLOAD_EXTRACT: 45.0,
    JOB_STAGE_PROCESS_DATA: 20.0,
    JOB_STAGE_PERSIST_REPORTS: 25.0,
    JOB_STAGE_FINALIZING: 5.0,
}
REFRESH_STAGE_ORDER = (
    JOB_STAGE_PLANNING,
    JOB_STAGE_DOWNLOAD_EXTRACT,
    JOB_STAGE_PROCESS_DATA,
    JOB_STAGE_PERSIST_REPORTS,
    JOB_STAGE_FINALIZING,
)
QUEUED_MESSAGE = "Request queued for internal processing."
PLANNING_MESSAGE = "Planning the internal refresh."
STALE_REQUEUED_MESSAGE = "The previous run expired and the request went back to the queue."
STALE_FAILED_MESSAGE = "The run expired repeatedly and was stopped."


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().isoformat()


@dataclass(frozen=True)
class RefreshJobRecord:
    id: str
    cd_cvm: int
    company_name: str | None
    source_scope: str
    start_year: int
    end_year: int
    state: str
    stage: str | None
    requested_at: str
    started_at: str | None
    heartbeat_at: str | None
    finished_at: str | None
    attempt_count: int
    worker_id: str | None
    error_message: str | None
    progress_current: int | None
    progress_total: int | None
    progress_message: str | None
    baseline_read_model_fingerprint: str | None
    baseline_readable_years_count: int | None
    baseline_latest_readable_year: int | None

    @classmethod
    def from_row(cls, row: dict[str, Any]) -> "RefreshJobRecord":
        return cls(
            id=str(row["id"]),
            cd_cvm=int(row["cd_cvm"]),
            company_name=(
                str(row["company_name"])
                if row.get("company_name") is not None
                else None
            ),
            source_scope=str(row.get("source_scope") or "on_demand"),
            start_year=int(row["start_year"]),
            end_year=int(row["end_year"]),
            state=str(row["state"]),
            stage=(
                str(row["stage"])
                if row.get("stage") is not None
                else None
            ),
            requested_at=str(row["requested_at"]),
            started_at=row.get("started_at"),
            heartbeat_at=row.get("heartbeat_at"),
            finished_at=row.get("finished_at"),
            attempt_count=int(row.get("attempt_count") or 0),
            worker_id=(
                str(row["worker_id"])
                if row.get("worker_id") is not None
                else None
            ),
            error_message=(
                str(row["error_message"])
                if row.get("error_message") is not None
                else None
            ),
            progress_current=(
                int(row["progress_current"])
                if row.get("progress_current") is not None
                else None
            ),
            progress_total=(
                int(row["progress_total"])
                if row.get("progress_total") is not None
                else None
            ),
            progress_message=(
                str(row["progress_message"])
                if row.get("progress_message") is not None
                else None
            ),
            baseline_read_model_fingerprint=(
                str(row["baseline_read_model_fingerprint"])
                if row.get("baseline_read_model_fingerprint") is not None
                else None
            ),
            baseline_readable_years_count=(
                int(row["baseline_readable_years_count"])
                if row.get("baseline_readable_years_count") is not None
                else None
            ),
            baseline_latest_readable_year=(
                int(row["baseline_latest_readable_year"])
                if row.get("baseline_latest_readable_year") is not None
                else None
            ),
        )


@dataclass(frozen=True)
class CompanyReadModelSnapshot:
    cd_cvm: int
    readable_years: tuple[int, ...]
    readable_years_count: int
    latest_readable_year: int | None
    fingerprint: str


def open_job_repository(engine: Engine):
    """The worker queue: ``data_update_jobs`` (``DataUpdateJobRepository``, #726)."""
    from src.refresh.data_update_store import DataUpdateJobRepository  # noqa: PLC0415

    return DataUpdateJobRepository(engine)
