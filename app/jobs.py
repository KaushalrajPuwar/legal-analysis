"""Lightweight background job manager for live Stage 1-6 analysis progress.

Synchronous ``POST /v1/analyses/*`` endpoints remain untouched for scripts and
CLI users. Browser clients can submit ``POST /v1/jobs/*`` and poll
``GET /v1/jobs/{job_id}`` to display live Stage 1 -> 6 progress while Kev
evaluates a policy on local hardware.
"""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime

from fastapi import HTTPException

from app.decision import DecisionClient, DecisionServiceUnavailableError
from app.domain import AnalysisJobStatus
from app.ingestion import IngestedDocument
from app.service import analyse_document
from app.store import AnalysisStore

MAX_RETAINED_JOBS = 64


class AnalysisJobManager:
    """Thread-safe in-memory runner for asynchronous analysis jobs."""

    def __init__(self, max_workers: int = 2) -> None:
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="analysis-job")
        self._lock = threading.Lock()
        self._jobs: dict[str, AnalysisJobStatus] = {}

    def submit(
        self,
        *,
        source_label: str,
        loader: Callable[[], IngestedDocument],
        decision_client: DecisionClient,
        store: AnalysisStore,
        initial_detail: str = "Queued for Stage 1 ingestion",
    ) -> AnalysisJobStatus:
        now = datetime.now(UTC).isoformat()
        job_id = str(uuid.uuid4())
        initial = AnalysisJobStatus(
            job_id=job_id,
            status="queued",
            source_label=source_label,
            stage=1,
            stage_label="Document ingestion",
            detail=initial_detail,
            progress=0.04,
            created_at=now,
            updated_at=now,
        )
        with self._lock:
            self._prune_unlocked()
            self._jobs[job_id] = initial

        self._executor.submit(self._run_job, job_id, loader, decision_client, store)
        return initial

    def get(self, job_id: str) -> AnalysisJobStatus | None:
        with self._lock:
            return self._jobs.get(job_id)

    def shutdown(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=False)

    def _prune_unlocked(self) -> None:
        if len(self._jobs) < MAX_RETAINED_JOBS:
            return
        finished = [
            jid for jid, job in self._jobs.items() if job.status in {"completed", "failed"}
        ]
        for jid in finished[: max(1, len(self._jobs) - MAX_RETAINED_JOBS + 1)]:
            self._jobs.pop(jid, None)

    def _update(self, job_id: str, **fields) -> None:
        with self._lock:
            current = self._jobs.get(job_id)
            if current is None:
                return
            self._jobs[job_id] = current.model_copy(
                update={**fields, "updated_at": datetime.now(UTC).isoformat()}
            )

    def _run_job(
        self,
        job_id: str,
        loader: Callable[[], IngestedDocument],
        decision_client: DecisionClient,
        store: AnalysisStore,
    ) -> None:
        try:
            self._update(
                job_id,
                status="running",
                stage=1,
                stage_label="Document ingestion",
                detail="Loading and normalising document text",
                progress=0.08,
            )
            document = loader()
            self._update(
                job_id,
                stage=1,
                stage_label="Document ingestion",
                detail=f"Ingested {len(document.text):,} characters ({len(document.blocks)} blocks)",
                progress=0.11,
            )
            report = analyse_document(
                document,
                decision_client=decision_client,
                store=store,
                retention_hours=store.retention_hours,
                on_progress=lambda stage, label, detail, progress: self._update(
                    job_id,
                    status="running",
                    stage=stage,
                    stage_label=label,
                    detail=detail,
                    progress=round(progress, 4),
                ),
            )
            self._update(
                job_id,
                status="completed",
                stage=6,
                stage_label="Report ready",
                detail=(
                    f"Completed analysis with {len(report.clauses)} clauses "
                    f"and {len(report.clause_links)} DPDP links"
                ),
                progress=1.0,
                analysis_id=report.analysis_id,
            )
        except HTTPException as exc:
            self._update(
                job_id,
                status="failed",
                detail="Analysis failed during ingestion or validation",
                error=str(exc.detail),
                error_status_code=exc.status_code,
            )
        except DecisionServiceUnavailableError as exc:
            self._update(
                job_id,
                status="failed",
                detail="Kev decision server is unreachable",
                error=str(exc),
                error_status_code=503,
            )
        except Exception as exc:  # pragma: no cover - defensive fallback
            self._update(
                job_id,
                status="failed",
                detail="Unexpected error during analysis",
                error=str(exc),
                error_status_code=500,
            )
