from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from app.clauses import count_by_scope, extract_clauses, make_summary
from app.decision import StubDecisionClient
from app.domain import AnalysisReport, DocumentMetadata
from app.ingestion import IngestedDocument
from app.service import analyse_document
from app.store import AnalysisStore
from app.structure import build_structure


def _report(document: IngestedDocument, expires_at: str) -> AnalysisReport:
    structured = build_structure(document)
    clauses = extract_clauses(structured, client=StubDecisionClient())
    return AnalysisReport(
        analysis_id="analysis-1",
        created_at=datetime.now(UTC).isoformat(),
        expires_at=expires_at,
        metadata=DocumentMetadata(
            source_type=document.source_type,
            source_url=document.source_url,
            retrieved_at=document.retrieved_at,
            title=document.title,
            publisher=document.publisher,
            effective_date=document.effective_date,
            content_sha256=document.content_sha256,
            document_kind=structured.document_kind,
            page_count=document.page_count,
        ),
        summary=make_summary(structured.document_kind, clauses),
        clauses=clauses,
        clause_counts_by_scope=count_by_scope(clauses),
        limitations=[],
    )


def test_save_get_and_delete(tmp_path: Path, sample_document: IngestedDocument) -> None:
    store = AnalysisStore(tmp_path / "db.sqlite3")
    report = _report(sample_document, (datetime.now(UTC) + timedelta(hours=1)).isoformat())

    store.save(report)
    loaded = store.get(report.analysis_id)

    assert loaded is not None
    assert loaded.analysis_id == report.analysis_id
    assert loaded.clauses

    assert store.delete(report.analysis_id) is True
    assert store.get(report.analysis_id) is None
    assert store.delete(report.analysis_id) is False


def test_expired_reports_are_not_returned_or_purged_twice(
    tmp_path: Path, sample_document: IngestedDocument
) -> None:
    store = AnalysisStore(tmp_path / "db.sqlite3")
    expired = _report(sample_document, (datetime.now(UTC) - timedelta(minutes=1)).isoformat())

    store.save(expired)
    assert store.get(expired.analysis_id) is None
    assert store.purge_expired() == 1
    assert store.purge_expired() == 0


def test_expiry_is_derived_from_retention(tmp_path: Path) -> None:
    store = AnalysisStore(tmp_path / "db.sqlite3", retention_hours=6)
    created = datetime(2026, 1, 1, tzinfo=UTC)

    assert store.expiry_for(created) == "2026-01-01T06:00:00+00:00"


def test_retention_must_be_positive(tmp_path: Path) -> None:
    with pytest.raises(ValueError):
        AnalysisStore(tmp_path / "db.sqlite3", retention_hours=0)


def test_service_persists_and_returns_traceable_report(
    store: AnalysisStore,
    sample_document: IngestedDocument,
    decision_client: StubDecisionClient,
) -> None:
    report = analyse_document(
        sample_document,
        decision_client=decision_client,
        store=store,
    )

    assert store.get(report.analysis_id) is not None
    assert report.expires_at > report.created_at
    for clause in report.clauses:
        assert clause.source_span.matches(sample_document.text)


def test_list_recent_returns_non_expired_newest_first(
    tmp_path: Path, sample_document: IngestedDocument
) -> None:
    store = AnalysisStore(tmp_path / "db.sqlite3")
    now = datetime.now(UTC)
    older = _report(sample_document, (now + timedelta(hours=1)).isoformat()).model_copy(
        update={"analysis_id": "older-1", "created_at": (now - timedelta(minutes=5)).isoformat()}
    )
    newer = _report(sample_document, (now + timedelta(hours=1)).isoformat()).model_copy(
        update={"analysis_id": "newer-2", "created_at": now.isoformat()}
    )
    expired = _report(sample_document, (now - timedelta(minutes=1)).isoformat()).model_copy(
        update={"analysis_id": "expired-3", "created_at": (now + timedelta(seconds=5)).isoformat()}
    )

    store.save(older)
    store.save(newer)
    store.save(expired)

    recent = store.list_recent(limit=10, now=now)
    assert [row.analysis_id for row in recent] == ["newer-2", "older-1"]
    assert recent[0].clause_count == len(newer.clauses)
