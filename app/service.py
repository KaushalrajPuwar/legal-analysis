"""Application service: compose a document into a validated, optionally persisted report."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from app.clauses import ClauseConfig, count_by_scope, extract_clauses, make_summary
from app.decision import DecisionClient, KevHttpClient
from app.domain import AnalysisReport, DocumentMetadata
from app.ingestion import IngestedDocument
from app.store import AnalysisStore
from app.structure import build_structure

LIMITATIONS = [
    (
        "Stage 3 forms logical clauses and tags scope using a System One decision model (Kev); "
        "accuracy depends on the configured checkpoint."
    ),
    "The DPDP Act 2023 statutory tree is indexed, but Stage 5 policy-clause-to-statute mapping is not connected yet.",
    "Scanned PDFs are not OCR processed; pages without embedded text are reported as warnings.",
    (
        "No compliance verdict is issued; every clause carries legal_mapping_status 'not_available' "
        "until official DPDP linking exists."
    ),
]


def analyse_document(
    document: IngestedDocument,
    decision_client: DecisionClient | None = None,
    store: AnalysisStore | None = None,
    retention_hours: int = 24,
    clause_config: ClauseConfig | None = None,
) -> AnalysisReport:
    created_at = datetime.now(UTC)
    structured = build_structure(document)
    client = decision_client or KevHttpClient.from_environment()
    clauses = extract_clauses(structured, client=client, config=clause_config)

    report = AnalysisReport(
        analysis_id=str(uuid.uuid4()),
        created_at=created_at.isoformat(),
        expires_at=(created_at + timedelta(hours=retention_hours)).isoformat(),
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
            warnings=[*document.warnings, *structured.warnings],
        ),
        summary=make_summary(structured.document_kind, clauses),
        clauses=clauses,
        clause_counts_by_scope=count_by_scope(clauses),
        limitations=LIMITATIONS,
    )

    _assert_spans_resolve(report, document.text)
    if store is not None:
        store.save(report)
    return report


def _assert_spans_resolve(report: AnalysisReport, text: str) -> None:
    """Guarantee the core invariant before anything is returned or persisted."""
    for clause in report.clauses:
        if not clause.source_span.matches(text):
            raise ValueError(
                f"Source span does not match the document for {clause.clause_id}"
            )
