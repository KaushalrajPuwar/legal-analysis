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
    limitations: list[str]
