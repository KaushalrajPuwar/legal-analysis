"""Domain model for evidence-preserving policy clauses, statutory links and reports.

Every extracted clause is anchored to an exact verbatim ``SourceSpan`` in the
canonical document text (``document.text[start:end] == quote``). Stage 5 pins
applicable clauses many-to-many onto India's DPDP Act, 2023 statutory leaf tree
and records calibrated, non-conclusive coverage assessments — never legal
compliance verdicts.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class DocumentKind(StrEnum):
    PRIVACY_POLICY = "privacy_policy"
    TERMS = "terms"
    COMBINED = "combined"
    STATUTE = "statute"
    UNKNOWN = "unknown"


class BlockKind(StrEnum):
    HEADING = "heading"
    PARAGRAPH = "paragraph"
    LIST_ITEM = "list_item"
    TABLE_CELL = "table_cell"
    DEFINITION = "definition"


class ClauseScope(StrEnum):
    APPLICABLE = "applicable_disclosure"
    DEFINITION = "definition_or_glossary"
    FOREIGN_JURISDICTION = "foreign_jurisdiction_only"
    BOILERPLATE = "boilerplate_or_navigation"


class LeafCoverageStatus(StrEnum):
    """Evidence-backed posture for a DPDP statutory leaf — never a legal verdict."""

    ADDRESSED = "addressed"
    PARTIALLY_ADDRESSED = "partially_addressed"
    POTENTIAL_CONFLICT = "potential_conflict"
    UNCLEAR_ABSTAIN = "unclear_abstain"
    NOT_FOUND = "not_found_in_document"


class SectionRollupStatus(StrEnum):
    """Deterministic section-level roll-up posture across a DPDP section's leaves."""

    ADDRESSED = "addressed"
    PARTIALLY_ADDRESSED = "partially_addressed"
    POTENTIAL_CONFLICT = "potential_conflict"
    UNCLEAR_ABSTAIN = "unclear_abstain"
    NOT_FOUND = "not_found_in_document"
    REFERENCED = "referenced"
    NOT_REFERENCED = "not_referenced"


class SourceSpan(BaseModel):
    """A verbatim slice of the analysed document and where it came from."""

    model_config = ConfigDict(frozen=True)

    section: str | None = None
    section_path: list[str] = Field(default_factory=list)
    page: int | None = Field(default=None, ge=1)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1)

    def matches(self, document_text: str) -> bool:
        return document_text[self.start : self.end] == self.quote


class PolicyClause(BaseModel):
    """One logical, verbatim-anchored policy clause produced by Stage 3."""

    clause_id: str
    source_span: SourceSpan
    unit_count: int = Field(ge=1)
    merge_confidences: list[float] = Field(default_factory=list)
    scope: ClauseScope
    scope_confidence: float = Field(ge=0.0, le=1.0)
    extraction_method: str
    legal_mapping_status: str = "not_available"


class ClauseStatuteLink(BaseModel):
    """One verified many-to-many pin between a policy clause and a DPDP statutory leaf."""

    model_config = ConfigDict(frozen=True)

    clause_id: str
    statute_node_id: str
    statute_citation: str
    section_confidence: float = Field(ge=0.0, le=1.0)
    leaf_confidence: float = Field(ge=0.0, le=1.0)
    verified_confidence: float = Field(ge=0.0, le=1.0)


class StatuteLeafAssessment(BaseModel):
    """Leaf-centric Stage 5 assessment combining all policy clauses pinned to one DPDP leaf."""

    node_id: str
    citation: str
    section_title: str | None = None
    tree_path: list[str] = Field(default_factory=list)
    obligation_kind: str
    status: LeafCoverageStatus
    status_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    matched_clause_ids: list[str] = Field(default_factory=list)
    depends_on_rules: bool = False
    rule_authority_ids: list[str] = Field(default_factory=list)
    max_penalty_inr: int | None = None
    penalty_citation: str | None = None
    is_residual_penalty: bool = False


class MatchedClauseEvidence(BaseModel):
    """Hydrated verbatim policy quote linked to a statutory leaf in Stage 6."""

    model_config = ConfigDict(frozen=True)

    clause_id: str
    section: str | None = None
    section_path: list[str] = Field(default_factory=list)
    page: int | None = Field(default=None, ge=1)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1)
    verified_confidence: float = Field(ge=0.0, le=1.0)


class LeafEvidenceItem(BaseModel):
    """One DPDP statutory leaf hydrated with its verbatim statutory excerpt and matched policy quotes."""

    node_id: str
    citation: str
    section_title: str | None = None
    obligation_kind: str
    status: LeafCoverageStatus
    status_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    statute_excerpt: str
    depends_on_rules: bool = False
    rule_authority_ids: list[str] = Field(default_factory=list)
    max_penalty_inr: int | None = None
    penalty_citation: str | None = None
    is_residual_penalty: bool = False
    matched_clauses: list[MatchedClauseEvidence] = Field(default_factory=list)


class SectionRollup(BaseModel):
    """Rolled-up statutory section node containing its hydrated leaves."""

    section_id: str
    citation: str
    title: str | None = None
    status: SectionRollupStatus
    is_mandatory_section: bool = True
    counts_by_status: dict[str, int] = Field(default_factory=dict)
    max_penalty_inr: int | None = None
    leaves: list[LeafEvidenceItem] = Field(default_factory=list)


class ChapterRollup(BaseModel):
    """Rolled-up statutory chapter node (Chapters II, III, or IV)."""

    chapter_id: str
    citation: str
    title: str | None = None
    counts_by_status: dict[str, int] = Field(default_factory=dict)
    sections: list[SectionRollup] = Field(default_factory=list)


class PolarityBucketSummary(BaseModel):
    """Status counts scoped to one statutory obligation polarity (never blended into one score)."""

    obligation_kind: str
    total: int = Field(ge=0)
    addressed: int = Field(default=0, ge=0)
    partially_addressed: int = Field(default=0, ge=0)
    potential_conflict: int = Field(default=0, ge=0)
    unclear_abstain: int = Field(default=0, ge=0)
    not_found_in_document: int = Field(default=0, ge=0)


class ReviewHighlight(BaseModel):
    """One prioritised item for human review ranked by posture urgency and official Schedule weight."""

    priority_rank: int = Field(ge=1)
    category: str
    node_id: str
    citation: str
    section_title: str | None = None
    obligation_kind: str
    status: LeafCoverageStatus
    status_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    max_penalty_inr: int | None = None
    penalty_citation: str | None = None
    depends_on_rules: bool = False
    reason: str
    matched_clauses: list[MatchedClauseEvidence] = Field(default_factory=list)


class ReportRollup(BaseModel):
    """Stage 6 deterministic statutory tree roll-up, polarity summaries, and review highlights."""

    statute_slug: str
    statute_title: str
    mandatory: PolarityBucketSummary
    conditional_sdf: PolarityBucketSummary
    permissive_or_exemption: PolarityBucketSummary
    user_duty: PolarityBucketSummary
    chapters: list[ChapterRollup] = Field(default_factory=list)
    review_highlights: list[ReviewHighlight] = Field(default_factory=list)


class DocumentMetadata(BaseModel):
    source_type: str
    source_url: str | None = None
    retrieved_at: str
    title: str | None = None
    publisher: str | None = None
    effective_date: str | None = None
    content_sha256: str
    document_kind: DocumentKind
    page_count: int | None = Field(default=None, ge=1)
    warnings: list[str] = Field(default_factory=list)


class AnalysisReport(BaseModel):
    analysis_id: str
    created_at: str
    expires_at: str
    metadata: DocumentMetadata
    summary: str
    clauses: list[PolicyClause]
    clause_counts_by_scope: dict[str, int] = Field(default_factory=dict)
    statute_slug: str | None = None
    clause_links: list[ClauseStatuteLink] = Field(default_factory=list)
    leaf_assessments: list[StatuteLeafAssessment] = Field(default_factory=list)
    leaf_counts_by_status: dict[str, int] = Field(default_factory=dict)
    rollup: ReportRollup | None = None
    limitations: list[str]


class AnalysisSummary(BaseModel):
    """Lightweight summary row for recent-analyses listing without transferring full payloads."""

    analysis_id: str
    created_at: str
    expires_at: str
    title: str | None = None
    publisher: str | None = None
    source_type: str
    source_url: str | None = None
    document_kind: DocumentKind
    effective_date: str | None = None
    clause_count: int = Field(ge=0)
    applicable_clause_count: int = Field(ge=0)
    link_count: int = Field(ge=0)
    mandatory_addressed: int = Field(default=0, ge=0)
    mandatory_partial: int = Field(default=0, ge=0)
    mandatory_conflict: int = Field(default=0, ge=0)
    mandatory_not_found: int = Field(default=0, ge=0)
    mandatory_total: int = Field(default=0, ge=0)
    review_highlight_count: int = Field(default=0, ge=0)


class AnalysisJobStatus(BaseModel):
    """Live progress state for an asynchronous analysis job (Stages 1-6)."""

    job_id: str
    status: str  # "queued" | "running" | "completed" | "failed"
    source_label: str
    stage: int = Field(ge=1, le=6)
    stage_label: str
    detail: str
    progress: float = Field(ge=0.0, le=1.0)
    created_at: str
    updated_at: str
    analysis_id: str | None = None
    error: str | None = None
    error_status_code: int | None = None
