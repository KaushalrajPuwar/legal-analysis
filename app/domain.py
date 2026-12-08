"""Domain model for evidence-preserving policy clauses and analysis reports.

Every extracted clause is anchored to an exact verbatim ``SourceSpan`` in the
canonical document text (``document.text[start:end] == quote``). Legal mapping
against India's DPDP Act 2023 is explicit rather than implied: until the DPDP
statutory tree and clause-mapping stages are built, every clause carries
``legal_mapping_status: "not_available"``.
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
    limitations: list[str]
