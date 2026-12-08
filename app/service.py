"""Application service: compose a document into a validated, optionally persisted report."""

from __future__ import annotations

import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from app.clauses import ClauseConfig, count_by_scope, extract_clauses, make_summary
from app.decision import DecisionClient, KevHttpClient
from app.domain import (
    AnalysisReport,
    ClauseScope,
    DocumentKind,
    DocumentMetadata,
    LeafCoverageStatus,
    PolicyClause,
    ReportRollup,
)
from app.ingestion import IngestedDocument
from app.mapping import MappingConfig, MappingResult, map_clauses_to_statute
from app.reporting import build_report_rollup
from app.statute import StatuteTree, get_dpdp_tree
from app.store import AnalysisStore
from app.structure import build_structure

LIMITATIONS = [
    (
        "Stages 3 and 5 use a System One decision model (Kev) for clause formation, scope tagging, "
        "and DPDP leaf mapping; accuracy depends on the configured checkpoint."
    ),
    (
        "A leaf marked 'not_found_in_document' means no matching policy clause was detected — "
        "not proof that the company omits or violates a statutory obligation."
    ),
    (
        "Provisions marked 'depends_on_rules: true' defer operational details (formats, timelines, "
        "verification mechanisms) to rules notified under Section 40 of the DPDP Act, 2023."
    ),
    "Scanned PDFs are not OCR processed; pages without embedded text are reported as warnings.",
    "No legal verdict is issued; every clause and link quotes its source text verbatim.",
]


def _build_report_summary(
    kind: DocumentKind,
    clauses: list[PolicyClause],
    mapping: MappingResult | None,
    rollup: ReportRollup | None = None,
) -> str:
    if mapping is None or not mapping.leaf_assessments:
        return make_summary(kind, clauses)
    label = kind.value.replace("_", " ")
    total_clauses = len(clauses)
    applicable = sum(1 for c in clauses if c.scope is ClauseScope.APPLICABLE)
    matched_leaves = sum(
        1 for a in mapping.leaf_assessments if a.status is not LeafCoverageStatus.NOT_FOUND
    )
    total_leaves = len(mapping.leaf_assessments)
    mandatory_note = ""
    if rollup is not None:
        m = rollup.mandatory
        mandatory_matched = m.total - m.not_found_in_document
        mandatory_note = (
            f" Across the {m.total} mandatory Data Fiduciary provisions, {mandatory_matched} had matched "
            f"policy clauses ({m.addressed} addressed, {m.partially_addressed} partial, "
            f"{m.potential_conflict} potential conflict, {m.unclear_abstain} unclear) and "
            f"{m.not_found_in_document} had no matching clause detected."
        )
    return (
        f"The document was classified as {label}. "
        f"Stage 3 formed {total_clauses} logical clauses ({applicable} marked applicable for review). "
        f"Stage 5 linked {len(mapping.clause_links)} clause-to-statute pins across "
        f"{matched_leaves} of {total_leaves} DPDP Act 2023 statutory leaves.{mandatory_note} "
        "Every clause quotes the analysed document verbatim; none is a legal verdict."
    )


ProgressCallback = Callable[[int, str, str, float], None]


def analyse_document(
    document: IngestedDocument,
    decision_client: DecisionClient | None = None,
    store: AnalysisStore | None = None,
    retention_hours: int = 24,
    clause_config: ClauseConfig | None = None,
    mapping_config: MappingConfig | None = None,
    statute_tree: StatuteTree | None = None,
    enable_statutory_mapping: bool = True,
    on_progress: ProgressCallback | None = None,
) -> AnalysisReport:
    def _emit(stage: int, label: str, detail: str, progress: float) -> None:
        if on_progress is not None:
            on_progress(stage, label, detail, min(max(progress, 0.0), 1.0))

    created_at = datetime.now(UTC)
    _emit(2, "Structure extraction", "Building document heading tree and breadcrumbs", 0.12)
    structured = build_structure(document)
    _emit(
        2,
        "Structure extraction",
        f"Parsed {len(document.blocks)} blocks ({structured.document_kind.value.replace('_', ' ')})",
        0.18,
    )

    client = decision_client or KevHttpClient.from_environment()
    _emit(3, "Clause formation & scope", "Running Kev Pass 3A/3B across policy sections", 0.20)
    clauses = extract_clauses(
        structured,
        client=client,
        config=clause_config,
        on_progress=(
            lambda done, total, msg: _emit(
                3,
                "Clause formation & scope",
                msg,
                0.20 + 0.30 * (done / max(total, 1)),
            )
            if on_progress is not None
            else None
        ),
    )

    mapping_result: MappingResult | None = None
    active_tree: StatuteTree | None = None
    if enable_statutory_mapping:
        _emit(4, "Statutory tree", "Loading official DPDP Act, 2023 statutory tree (62 leaves)", 0.52)
        active_tree = statute_tree or get_dpdp_tree()
        _emit(5, "DPDP tree mapping", "Running hierarchical Pass 5A/5B/5C against DPDP Act, 2023", 0.55)
        mapping_result = map_clauses_to_statute(
            clauses,
            active_tree,
            client,
            document_kind=structured.document_kind,
            document_title=document.title,
            config=mapping_config,
            on_progress=(
                lambda done, total, msg: _emit(
                    5,
                    "DPDP tree mapping",
                    msg,
                    0.55 + 0.35 * (done / max(total, 1)),
                )
                if on_progress is not None
                else None
            ),
        )
        clauses = mapping_result.clauses

    rollup: ReportRollup | None = None
    if mapping_result is not None and active_tree is not None and mapping_result.leaf_assessments:
        _emit(6, "Tree roll-up & highlights", "Computing polarity roll-up and Schedule review highlights", 0.94)
        rollup = build_report_rollup(
            clauses,
            mapping_result.clause_links,
            mapping_result.leaf_assessments,
            active_tree,
        )

    expires_at = (
        store.expiry_for(created_at)
        if store is not None
        else (created_at + timedelta(hours=retention_hours)).isoformat()
    )

    report = AnalysisReport(
        analysis_id=str(uuid.uuid4()),
        created_at=created_at.isoformat(),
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
            warnings=[*document.warnings, *structured.warnings],
        ),
        summary=_build_report_summary(structured.document_kind, clauses, mapping_result, rollup),
        clauses=clauses,
        clause_counts_by_scope=count_by_scope(clauses),
        statute_slug=mapping_result.statute_slug if mapping_result else None,
        clause_links=mapping_result.clause_links if mapping_result else [],
        leaf_assessments=mapping_result.leaf_assessments if mapping_result else [],
        leaf_counts_by_status=mapping_result.leaf_counts_by_status if mapping_result else {},
        rollup=rollup,
        limitations=LIMITATIONS,
    )

    _assert_spans_resolve(report, document.text)
    if mapping_result is not None and active_tree is not None and mapping_result.leaf_assessments:
        _assert_mapping_integrity(report, active_tree)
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


def _assert_mapping_integrity(report: AnalysisReport, tree: StatuteTree) -> None:
    """Guarantee referential integrity between clauses, links, and DPDP statutory leaves."""
    valid_clauses = {clause.clause_id for clause in report.clauses}
    valid_leaves = set(tree.mappable_leaf_ids)
    links_by_leaf: dict[str, list[str]] = {}

    for link in report.clause_links:
        if link.clause_id not in valid_clauses:
            raise ValueError(f"ClauseStatuteLink references unknown clause_id {link.clause_id!r}")
        if link.statute_node_id not in valid_leaves:
            raise ValueError(f"ClauseStatuteLink references unknown leaf {link.statute_node_id!r}")
        links_by_leaf.setdefault(link.statute_node_id, []).append(link.clause_id)

    for assessment in report.leaf_assessments:
        if assessment.node_id not in valid_leaves:
            raise ValueError(f"StatuteLeafAssessment references unknown leaf {assessment.node_id!r}")
        for cid in assessment.matched_clause_ids:
            if cid not in valid_clauses:
                raise ValueError(f"StatuteLeafAssessment references unknown clause_id {cid!r}")
        if assessment.status is LeafCoverageStatus.NOT_FOUND:
            if assessment.matched_clause_ids or assessment.status_confidence is not None:
                raise ValueError(f"NOT_FOUND leaf {assessment.node_id!r} must carry no matched clauses")
        elif assessment.matched_clause_ids != links_by_leaf.get(assessment.node_id, []):
            raise ValueError(f"Matched clause mismatch between links and assessment for {assessment.node_id!r}")
