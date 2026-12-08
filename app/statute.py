"""Stage 4: Official DPDP Act, 2023 statutory tree extraction, enrichment and runtime loader.

Input:
    Official Gazette of India PDF (``corpus/legal/dpdp-act-2023/raw/dpdp-act-2023.pdf``).

Pipeline (100% deterministic — zero LLM calls):
    1. Geometry-aware Gazette PDF extraction separates the central statutory body column
       from left/right marginal notes and running page headers, recovering all 44 official
       section titles and stitching cross-page sentence breaks cleanly.
    2. Statutory AST parser builds the exact parliamentary tree:
       ``Act -> Chapter -> Section -> Sub-section -> Clause -> Sub-clause -> Item``,
       attaching ``Explanation``, ``Illustration``, and ``The Schedule`` penalty entries
       with verbatim ``[start, end]`` offsets into canonical ``content.md``.
    3. Enrichment pass attaches:
       - inherited stem/tail ``resolved_text`` for grammatical completeness,
       - ``obligation_kind`` polarity and ``is_mappable_leaf`` markers (Chapters II-IV),
       - Section 2 defined terms linked to every leaf that uses them,
       - resolved internal Act cross-references (filtering out external Act citations),
       - ``depends_on_rules`` flags + reverse-linked Section 40(2) rulemaking clauses,
       - official maximum monetary penalties from The Schedule (Section 33(1)).

Output:
    ``StatuteTree`` persisted at ``corpus/legal/dpdp-act-2023/structure/statute_tree.json``
    and loadable at runtime with hard verbatim-span verification.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Any

import pymupdf
from pydantic import BaseModel, ConfigDict, Field

DEFAULT_CORPUS_ROOT = Path(__file__).resolve().parents[1] / "corpus"
DPDP_SLUG = "dpdp-act-2023"

# Gazette of India (Part II, Sec. 1) column geometry in points (A4: 595 x 842 pt).
BODY_X_MIN = 114.0
BODY_X_MAX = 482.0
LEFT_MARGIN_X_MAX = 115.0
RIGHT_MARGIN_X_MIN = 480.0
HEADER_Y_MAX = 85.0
PAGE1_BODY_Y_MIN = 510.0
SCHEDULE_FOOTER_Y_MAX = 630.0

ROMAN_NUMERALS = {
    "I": 1,
    "II": 2,
    "III": 3,
    "IV": 4,
    "V": 5,
    "VI": 6,
    "VII": 7,
    "VIII": 8,
    "IX": 9,
}

MARGIN_CITATION_RE = re.compile(r"^\d+\s+of\s+\d{4}\.?$")
CHAPTER_RE = re.compile(r"^CHAPTER\s+([IVXLC]+)$")
SECTION_START_RE = re.compile(r"^(\d{1,2})\.\s+(.*)$")
SUBSECTION_START_RE = re.compile(r"^\((\d{1,2})\)\s+(.*)$")
CLAUSE_START_RE = re.compile(r"^\(([a-z]{1,2})\)\s+(.*)$")
SUBCLAUSE_START_RE = re.compile(r"^\((i|ii|iii|iv|v|vi|vii|viii|ix|x)\)\s+(.*)$")
ITEM_START_RE = re.compile(r"^\(([A-Z])\)\s+(.*)$")
ILLUSTRATION_HEADER_RE = re.compile(r"^Illustrations?\.$")
ILLUSTRATION_ITEM_RE = re.compile(r"^\(([IVX]+)\)\s+(.*)$")
EXPLANATION_RE = re.compile(r"^Explanation\.—(.*)$")
DEFINITION_HEAD_RE = re.compile(r"^\(([a-z]{1,2})\)\s+[“\"]([^”\"]+)[”\"]\s+(?:means|includes|in relation)")

# Concluding "sandwich" tails in Indian legislative drafting that complete an ancestor clause.
SANDWICH_TAIL_PREFIXES = (
    "in such manner and as may be prescribed",
    "subject to standards followed for processing",
    "the Data Fiduciary processing such personal data shall ensure",
    "for such time period as may be prescribed",
    "after giving an opportunity of being heard",
)

# Section 40(2) cross-references are parsed automatically; also detect delegated rules text.
PRESCRIBED_RE = re.compile(r"\bprescribed\b", re.IGNORECASE)

# Schedule monetary penalty amounts in exact INR (from The Schedule, DPDP Act 2023).
SCHEDULE_PENALTY_INR: dict[int, int | None] = {
    1: 2_500_000_000,  # 250 crore rupees — Sec 8(5)
    2: 2_000_000_000,  # 200 crore rupees — Sec 8(6)
    3: 2_000_000_000,  # 200 crore rupees — Sec 9
    4: 1_500_000_000,  # 150 crore rupees — Sec 10
    5: 10_000,  # 10,000 rupees — Sec 15
    6: None,  # Up to the extent applicable for the underlying breach — Sec 32
    7: 500_000_000,  # 50 crore rupees — residual breach of any other provision
}


class StatuteNodeKind(StrEnum):
    ACT = "act"
    CHAPTER = "chapter"
    SECTION = "section"
    SUBSECTION = "subsection"
    CLAUSE = "clause"
    SUBCLAUSE = "subclause"
    ITEM = "item"
    EXPLANATION = "explanation"
    ILLUSTRATION = "illustration"
    SCHEDULE = "schedule"
    SCHEDULE_ENTRY = "schedule_entry"


class ObligationKind(StrEnum):
    MANDATORY_FIDUCIARY = "mandatory_fiduciary_obligation"
    CONDITIONAL_SDF = "conditional_sdf_obligation"
    PERMISSIVE_OR_EXEMPTION = "permissive_ground_or_exemption"
    USER_DUTY = "user_duty"
    PROCEDURAL_OR_INSTITUTIONAL = "procedural_or_institutional"
    DEFINITION = "definition"
    APPLICABILITY_SCOPE = "applicability_scope"
    PENALTY_SCHEDULE = "penalty_schedule"


class CrossReference(BaseModel):
    model_config = ConfigDict(frozen=True)

    target_id: str
    target_citation: str
    raw_mention: str
    target_summary: str


class SchedulePenalty(BaseModel):
    model_config = ConfigDict(frozen=True)

    entry_number: int = Field(ge=1)
    citation: str
    description: str
    penalty_text: str
    max_penalty_inr: int | None = None
    is_residual: bool = False


class DefinedTerm(BaseModel):
    model_config = ConfigDict(frozen=True)

    term: str
    node_id: str
    citation: str
    definition: str


class StatuteNode(BaseModel):
    node_id: str
    kind: StatuteNodeKind
    label: str
    citation: str
    title: str | None = None
    tree_path: list[str] = Field(default_factory=list)
    page_start: int = Field(ge=1)
    page_end: int = Field(ge=1)
    start: int = Field(ge=0)
    end: int = Field(gt=0)
    quote: str = Field(min_length=1)
    resolved_text: str = Field(min_length=1)
    obligation_kind: ObligationKind
    is_mappable_leaf: bool = False
    depends_on_rules: bool = False
    rule_authority_ids: list[str] = Field(default_factory=list)
    cross_references: list[CrossReference] = Field(default_factory=list)
    defined_terms: list[str] = Field(default_factory=list)
    schedule_penalty: SchedulePenalty | None = None
    children: list[StatuteNode] = Field(default_factory=list)

    def matches(self, canonical_text: str) -> bool:
        return canonical_text[self.start : self.end] == self.quote


class StatuteTree(BaseModel):
    schema_version: str = "1.0"
    slug: str = DPDP_SLUG
    title: str
    short_title: str = "DPDP Act, 2023"
    act_number: str = "No. 22 of 2023"
    jurisdiction: str = "India"
    authority: str = "Parliament of India"
    assent_date: str = "2023-08-11"
    status: str = "in force, partly commenced"
    source_url: str
    raw_sha256: str
    text_sha256: str
    root: StatuteNode
    definitions: dict[str, DefinedTerm] = Field(default_factory=dict)
    schedule: list[SchedulePenalty] = Field(default_factory=list)
    mappable_leaf_ids: list[str] = Field(default_factory=list)
    stats: dict[str, int] = Field(default_factory=dict)

    def iter_nodes(self) -> list[StatuteNode]:
        result: list[StatuteNode] = []

        def walk(node: StatuteNode) -> None:
            result.append(node)
            for child in node.children:
                walk(child)

        walk(self.root)
        return result

    def node_index(self) -> dict[str, StatuteNode]:
        return {node.node_id: node for node in self.iter_nodes()}

    def get_node(self, node_id: str) -> StatuteNode | None:
        return self.node_index().get(node_id)

    def mappable_leaves(self) -> list[StatuteNode]:
        index = self.node_index()
        return [index[leaf_id] for leaf_id in self.mappable_leaf_ids if leaf_id in index]

    def leaves_by_obligation_kind(self, kind: ObligationKind) -> list[StatuteNode]:
        return [leaf for leaf in self.mappable_leaves() if leaf.obligation_kind is kind]

    def mappable_sections(self) -> list[tuple[StatuteNode, list[StatuteNode]]]:
        """Return each statutory section that owns mappable leaves, paired with those leaves."""
        grouped: list[tuple[StatuteNode, list[StatuteNode]]] = []

        def _collect_leaves(node: StatuteNode, out: list[StatuteNode]) -> None:
            if node.is_mappable_leaf:
                out.append(node)
            for child in node.children:
                _collect_leaves(child, out)

        for ch in self.root.children:
            if ch.kind is not StatuteNodeKind.CHAPTER:
                continue
            for sec in ch.children:
                if sec.kind is not StatuteNodeKind.SECTION:
                    continue
                leaves: list[StatuteNode] = []
                _collect_leaves(sec, leaves)
                if leaves:
                    grouped.append((sec, leaves))
        return grouped

    def verify_spans(self, canonical_text: str) -> None:
        """Guarantee every single statutory node quotes ``canonical_text`` verbatim."""
        for node in self.iter_nodes():
            if not node.matches(canonical_text):
                raise ValueError(
                    f"Statute span mismatch for {node.node_id} ({node.citation}): "
                    f"offsets [{node.start}:{node.end}] do not match quote"
                )


# ---------------------------------------------------------------------------
# Explicit, auditable Chapter II-IV mappable leaf specification
# ---------------------------------------------------------------------------
# Every entry maps a canonical DPDP node_id to its ObligationKind.
# Keeping this table explicit and small (~60 entries covering Sections 4-17)
# ensures zero orphaned fragments, zero institutional noise, and clear polarity
# distinguishing mandatory obligations, conditional SDF rules, permissive
# grounds/exemptions, and user duties.

MAPPABLE_LEAF_POLARITY: dict[str, ObligationKind] = {
    # Section 4: Grounds for processing personal data
    "dpdp:s4(1)": ObligationKind.MANDATORY_FIDUCIARY,
    # Section 5: Notice
    "dpdp:s5(1)(i)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s5(1)(ii)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s5(1)(iii)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s5(2)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s5(3)": ObligationKind.MANDATORY_FIDUCIARY,
    # Section 6: Consent
    "dpdp:s6(1)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s6(2)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s6(3)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s6(4)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s6(5)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s6(6)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s6(7)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    # Section 7: Certain legitimate uses (permissive legal bases)
    "dpdp:s7(a)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s7(b)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s7(c)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s7(d)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s7(e)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s7(f)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s7(g)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s7(h)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s7(i)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    # Section 8: General obligations of Data Fiduciary
    "dpdp:s8(1)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s8(2)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s8(3)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s8(4)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s8(5)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s8(6)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s8(7)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s8(8)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s8(9)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s8(10)": ObligationKind.MANDATORY_FIDUCIARY,
    # Section 9: Processing of personal data of children
    "dpdp:s9(1)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s9(2)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s9(3)": ObligationKind.MANDATORY_FIDUCIARY,
    # Section 10: Additional obligations of Significant Data Fiduciary (conditional)
    "dpdp:s10(2)(a)": ObligationKind.CONDITIONAL_SDF,
    "dpdp:s10(2)(b)": ObligationKind.CONDITIONAL_SDF,
    "dpdp:s10(2)(c)": ObligationKind.CONDITIONAL_SDF,
    # Section 11: Right to access information about personal data
    "dpdp:s11(1)(a)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s11(1)(b)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s11(1)(c)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s11(2)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    # Section 12: Right to correction and erasure of personal data
    "dpdp:s12(2)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s12(3)": ObligationKind.MANDATORY_FIDUCIARY,
    # Section 13: Right of grievance redressal
    "dpdp:s13(1)": ObligationKind.MANDATORY_FIDUCIARY,
    "dpdp:s13(2)": ObligationKind.MANDATORY_FIDUCIARY,
    # Section 14: Right to nominate
    "dpdp:s14(1)": ObligationKind.MANDATORY_FIDUCIARY,
    # Section 15: Duties of Data Principal
    "dpdp:s15(a)": ObligationKind.USER_DUTY,
    "dpdp:s15(b)": ObligationKind.USER_DUTY,
    "dpdp:s15(c)": ObligationKind.USER_DUTY,
    "dpdp:s15(d)": ObligationKind.USER_DUTY,
    "dpdp:s15(e)": ObligationKind.USER_DUTY,
    # Section 16: Processing of personal data outside India
    "dpdp:s16(1)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s16(2)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    # Section 17: Exemptions
    "dpdp:s17(1)(a)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s17(1)(b)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s17(1)(c)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s17(1)(d)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s17(1)(e)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s17(1)(f)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s17(2)(a)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
    "dpdp:s17(2)(b)": ObligationKind.PERMISSIVE_OR_EXEMPTION,
}


# ---------------------------------------------------------------------------
# Step 4A: Geometry-aware Gazette PDF extraction
# ---------------------------------------------------------------------------


@dataclass
class _PdfLine:
    page: int
    y0: float
    y1: float
    x0: float
    x1: float
    text: str


@dataclass
class _Paragraph:
    text: str
    page_start: int
    page_end: int
    start: int = 0
    end: int = 0
    is_centered: bool = False


@dataclass
class ExtractedGazette:
    canonical_text: str
    paragraphs: list[_Paragraph]
    section_titles: dict[int, str]
    schedule_rows: list[SchedulePenalty]


def _is_structural_opener(line: _PdfLine, *, prev_line: _PdfLine | None) -> bool:
    """Return True when ``line`` begins a distinct Gazette paragraph or statutory item."""
    txt = line.text
    if (
        CHAPTER_RE.match(txt)
        or ILLUSTRATION_HEADER_RE.match(txt)
        or EXPLANATION_RE.match(txt)
        or txt in {"THE SCHEDULE", "[See section 33 (1)]"}
        or txt.startswith(("THE DIGITAL PERSONAL", "(NO. 22 OF", "[11th August", "BE it enacted"))
        or SECTION_START_RE.match(txt)
        or SUBSECTION_START_RE.match(txt)
        or CLAUSE_START_RE.match(txt)
        or SUBCLAUSE_START_RE.match(txt)
        or ITEM_START_RE.match(txt)
        or ILLUSTRATION_ITEM_RE.match(txt)
        or txt.startswith(("“(i)", "“(j)"))
    ):
        return True

    if any(txt.startswith(prefix) for prefix in SANDWICH_TAIL_PREFIXES):
        return True

    # Centered all-caps chapter title immediately after "CHAPTER X"
    if prev_line is not None and CHAPTER_RE.match(prev_line.text) and txt.isupper():
        return True

    # Centered headings / act header lines (x0 > 190 and short)
    if line.x0 > 190 and len(txt) < 70:
        return True

    if prev_line is None:
        return True

    # Same-page paragraph gap (normal line-leading inside a paragraph is ~3-6pt;
    # paragraph breaks are >= 7pt OR after a centered heading / terminal punctuation).
    if prev_line.page == line.page:
        if prev_line.x0 > 190:
            return True
        gap = line.y0 - prev_line.y1
        prev_ends_unit = prev_line.text.endswith((".", ";", ":", "—", "–", "; and", "; or", '”.'))
        if gap >= 5.5 and prev_ends_unit:
            return True
        if gap >= 7.5 and line.x0 >= 138 and prev_line.x0 < 130:
            return True
    else:
        # Cross-page boundary: only break if previous line ended a complete unit.
        if prev_line.text.endswith((".", ";", ":", "—", "–", "; and", "; or", '”.')):
            return True

    return False


def _extract_schedule_rows(page: pymupdf.Page) -> list[SchedulePenalty]:
    """Parse Page 21's 3-column Schedule table cleanly by x-coordinate bands."""
    col1: list[tuple[float, str]] = []
    col2: list[tuple[float, float, str]] = []
    col3: list[tuple[float, float, str]] = []

    for blk in page.get_text("dict")["blocks"]:
        if blk["type"] != 0:
            continue
        for line in blk["lines"]:
            x0, y0, x1, _y1 = line["bbox"]
            txt = " ".join("".join(s["text"] for s in line["spans"]).split())
            if not txt or y0 < 190.0 or y0 > 555.0:
                continue
            if x1 < 155.0 and re.match(r"^\d+\.$", txt):
                col1.append((y0, txt))
            elif 155.0 <= x0 < 395.0:
                col2.append((round(y0, 1), x0, txt))
            elif x0 >= 395.0:
                col3.append((round(y0, 1), x0, txt))

    col1.sort()
    col2.sort()
    col3.sort()

    def _group_by_rows(items: list[tuple[float, float, str]], anchors: list[float]) -> list[str]:
        buckets: list[list[str]] = [[] for _ in anchors]
        for y0, _x0, txt in items:
            # Find the latest row anchor whose y0 is <= y0 + 4pt.
            row_idx = 0
            for i, ay in enumerate(anchors):
                if y0 >= ay - 4.0:
                    row_idx = i
            buckets[row_idx].append(txt)
        return [" ".join(b) for b in buckets]

    anchors = [y for y, _ in col1]
    descriptions = _group_by_rows(col2, anchors)
    penalties = _group_by_rows(col3, anchors)

    rows: list[SchedulePenalty] = []
    for idx, (_y, num_txt) in enumerate(col1):
        entry_num = int(num_txt.rstrip("."))
        rows.append(
            SchedulePenalty(
                entry_number=entry_num,
                citation=f"The Schedule, Sl. No. {entry_num}",
                description=descriptions[idx],
                penalty_text=penalties[idx],
                max_penalty_inr=SCHEDULE_PENALTY_INR.get(entry_num),
                is_residual=(entry_num == 7),
            )
        )
    return rows


def extract_dpdp_gazette_pdf(pdf_path: Path) -> ExtractedGazette:
    """Extract spotless canonical markdown, page ranges, 44 official titles, and Schedule."""
    doc = pymupdf.open(pdf_path)
    try:
        body_lines: list[_PdfLine] = []
        margin_notes: list[dict[str, Any]] = []
        schedule_rows: list[SchedulePenalty] = []

        for pno, page in enumerate(doc, 1):
            if pno == len(doc):
                schedule_rows = _extract_schedule_rows(page)
                continue

            left_lines: list[tuple[float, float, str]] = []
            right_lines: list[tuple[float, float, str]] = []
            page_body: list[_PdfLine] = []

            for blk in page.get_text("dict")["blocks"]:
                if blk["type"] != 0:
                    continue
                for line in blk["lines"]:
                    x0, y0, x1, y1 = line["bbox"]
                    txt = " ".join("".join(s["text"] for s in line["spans"]).split())
                    if not txt:
                        continue
                    if pno == 1 and y0 < PAGE1_BODY_Y_MIN:
                        continue
                    if pno > 1 and y0 < HEADER_Y_MAX:
                        continue

                    if x1 < LEFT_MARGIN_X_MAX:
                        left_lines.append((y0, y1, txt))
                    elif x0 > RIGHT_MARGIN_X_MIN:
                        right_lines.append((y0, y1, txt))
                    elif BODY_X_MIN <= x0 and x1 <= BODY_X_MAX:
                        page_body.append(_PdfLine(pno, y0, y1, x0, x1, txt))

            # Group multi-line margin notes (line-to-line gap inside a note is ~0.8pt;
            # between distinct notes it is >= 8pt or the previous note ended with '.').
            for mlines in (left_lines, right_lines):
                mlines.sort()
                current: dict[str, Any] | None = None
                for y0, y1, txt in mlines:
                    if (
                        current is None
                        or y0 - current["y1"] > 6.0
                        or current["text"].endswith(".")
                    ):
                        if current is not None:
                            margin_notes.append(current)
                        current = {"page": pno, "y0": y0, "y1": y1, "text": txt}
                    else:
                        current["y1"] = max(current["y1"], y1)
                        current["text"] = f"{current['text']} {txt}"
                if current is not None:
                    margin_notes.append(current)

            page_body.sort(key=lambda item: (item.y0, item.x0))
            body_lines.extend(page_body)

        title_notes = [m for m in margin_notes if not MARGIN_CITATION_RE.match(m["text"])]

        # Match each section 1..44 to its exact marginal title by (page, y0).
        section_titles: dict[int, str] = {}
        expected_section = 1
        for line in body_lines:
            match = SECTION_START_RE.match(line.text)
            if match and int(match.group(1)) == expected_section:
                candidates = [t for t in title_notes if t["page"] == line.page]
                if candidates:
                    best = min(candidates, key=lambda t: abs(t["y0"] - line.y0))
                    section_titles[expected_section] = best["text"].rstrip(".")
                expected_section += 1

        # Assemble paragraphs from body lines, stitching mid-sentence breaks across lines/pages.
        paragraphs: list[_Paragraph] = []
        buf_text: list[str] = []
        buf_page_start = 1
        buf_page_end = 1
        buf_centered = False
        prev_line: _PdfLine | None = None

        def flush() -> None:
            if not buf_text:
                return
            joined = " ".join(buf_text)
            # Clean any accidental double spaces
            joined = re.sub(r"\s{2,}", " ", joined).strip()
            paragraphs.append(
                _Paragraph(
                    text=joined,
                    page_start=buf_page_start,
                    page_end=buf_page_end,
                    is_centered=buf_centered,
                )
            )
            buf_text.clear()

        for line in body_lines:
            # Special case: Page 1 title header & preamble ("An Act to provide...")
            if line.page == 1 and line.text.startswith("An Act to provide"):
                flush()
                buf_text.append(line.text)
                buf_page_start = line.page
                buf_page_end = line.page
                buf_centered = False
                prev_line = line
                continue
            if line.page == 1 and prev_line is not None and prev_line.text.startswith("An Act to provide"):
                buf_text.append(line.text)
                buf_page_end = line.page
                prev_line = line
                continue

            if _is_structural_opener(line, prev_line=prev_line):
                flush()
                buf_text.append(line.text)
                buf_page_start = line.page
                buf_page_end = line.page
                buf_centered = line.x0 > 190
            else:
                buf_text.append(line.text)
                buf_page_end = line.page
            prev_line = line
        flush()

        # Format headings cleanly in canonical markdown so Stage 2 & corpus loader also read it cleanly.
        formatted_paragraphs: list[_Paragraph] = []
        idx = 0
        while idx < len(paragraphs):
            para = paragraphs[idx]
            if para.text == "THE DIGITAL PERSONAL DATA PROTECTION ACT, 2023":
                formatted_paragraphs.append(
                    _Paragraph(f"# {para.text}", para.page_start, para.page_end, is_centered=True)
                )
            elif CHAPTER_RE.match(para.text):
                formatted_paragraphs.append(
                    _Paragraph(f"### {para.text}", para.page_start, para.page_end, is_centered=True)
                )
                if idx + 1 < len(paragraphs) and paragraphs[idx + 1].text.isupper():
                    nxt = paragraphs[idx + 1]
                    formatted_paragraphs.append(
                        _Paragraph(f"### {nxt.text}", nxt.page_start, nxt.page_end, is_centered=True)
                    )
                    idx += 2
                    continue
            else:
                formatted_paragraphs.append(para)
            idx += 1

        # Append The Schedule as clean structured paragraphs at the end (Page 21).
        schedule_page = len(doc)
        if schedule_rows:
            formatted_paragraphs.append(
                _Paragraph("### THE SCHEDULE", schedule_page, schedule_page, is_centered=True)
            )
            formatted_paragraphs.append(
                _Paragraph("[See section 33 (1)]", schedule_page, schedule_page, is_centered=True)
            )
            for row in schedule_rows:
                formatted_paragraphs.append(
                    _Paragraph(
                        f"{row.entry_number}. {row.description} — {row.penalty_text}",
                        schedule_page,
                        schedule_page,
                    )
                )

        # Join with "\n\n" and record exact [start, end] offsets for every paragraph.
        parts: list[str] = []
        cursor = 0
        for para in formatted_paragraphs:
            if parts:
                parts.append("\n\n")
                cursor += 2
            para.start = cursor
            parts.append(para.text)
            cursor += len(para.text)
            para.end = cursor
        parts.append("\n")
        canonical_text = "".join(parts)

        return ExtractedGazette(
            canonical_text=canonical_text,
            paragraphs=formatted_paragraphs,
            section_titles=section_titles,
            schedule_rows=schedule_rows,
        )
    finally:
        doc.close()


# ---------------------------------------------------------------------------
# Step 4B: Deterministic Statutory AST Parser
# ---------------------------------------------------------------------------


@dataclass
class _RawNode:
    node_id: str
    kind: StatuteNodeKind
    label: str
    citation: str
    title: str | None
    tree_path: list[str]
    page_start: int
    page_end: int
    start: int
    end: int
    stem_text: str = ""
    tail_text: str = ""
    children: list[_RawNode] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.children is None:
            self.children = []


def _extend_ancestors(ancestors: list[_RawNode], para: _Paragraph) -> None:
    for node in ancestors:
        node.end = max(node.end, para.end)
        node.page_end = max(node.page_end, para.page_end)


def _default_obligation_kind(section_num: int | None, kind: StatuteNodeKind) -> ObligationKind:
    if kind in {StatuteNodeKind.SCHEDULE, StatuteNodeKind.SCHEDULE_ENTRY}:
        return ObligationKind.PENALTY_SCHEDULE
    if section_num is None:
        return ObligationKind.PROCEDURAL_OR_INSTITUTIONAL
    if section_num == 2:
        return ObligationKind.DEFINITION
    if section_num == 3:
        return ObligationKind.APPLICABILITY_SCOPE
    if section_num == 15:
        return ObligationKind.USER_DUTY
    if section_num == 10:
        return ObligationKind.CONDITIONAL_SDF
    if section_num in {7, 16, 17}:
        return ObligationKind.PERMISSIVE_OR_EXEMPTION
    if section_num in {4, 5, 6, 8, 9, 11, 12, 13, 14}:
        return ObligationKind.MANDATORY_FIDUCIARY
    return ObligationKind.PROCEDURAL_OR_INSTITUTIONAL


def _parse_section_children(
    sec_num: int,
    sec_node: _RawNode,
    sec_paras: list[_Paragraph],
) -> None:
    """Parse subsections, clauses, subclauses, items, explanations & illustrations inside a section."""
    current_sub: _RawNode | None = None
    current_clause: _RawNode | None = None
    current_subclause: _RawNode | None = None
    current_item: _RawNode | None = None
    in_illustrations_for: _RawNode | None = None
    ill_counter: dict[str, int] = {}

    def _deepest_provision() -> _RawNode:
        return current_item or current_subclause or current_clause or current_sub or sec_node

    def _add_illustration(owner: _RawNode, para: _Paragraph, label_override: str | None = None) -> None:
        count = ill_counter.get(owner.node_id, 0) + 1
        ill_counter[owner.node_id] = count
        label = label_override or f"Illustration {count}"
        ill = _RawNode(
            node_id=f"{owner.node_id}:ill{count}",
            kind=StatuteNodeKind.ILLUSTRATION,
            label=label,
            citation=f"{owner.citation} ({label})",
            title=None,
            tree_path=[*owner.tree_path, label],
            page_start=para.page_start,
            page_end=para.page_end,
            start=para.start,
            end=para.end,
            stem_text=para.text,
        )
        owner.children.append(ill)

    for idx, para in enumerate(sec_paras):
        txt = para.text
        _extend_ancestors([sec_node], para)

        # First paragraph of section starts with "N. ..."
        if idx == 0:
            sec_match = SECTION_START_RE.match(txt)
            body = sec_match.group(2) if sec_match else txt
            sub_match = SUBSECTION_START_RE.match(body)
            if sub_match:
                sub_num = sub_match.group(1)
                sub_start = para.start + txt.index(f"({sub_num})")
                current_sub = _RawNode(
                    node_id=f"dpdp:s{sec_num}({sub_num})",
                    kind=StatuteNodeKind.SUBSECTION,
                    label=f"({sub_num})",
                    citation=f"Section {sec_num}({sub_num})",
                    title=None,
                    tree_path=[*sec_node.tree_path, f"Sub-section ({sub_num})"],
                    page_start=para.page_start,
                    page_end=para.page_end,
                    start=sub_start,
                    end=para.end,
                    stem_text=body,
                )
                sec_node.children.append(current_sub)
            else:
                sec_node.stem_text = txt
            continue

        # Illustration heading ("Illustration." or "Illustrations.")
        if ILLUSTRATION_HEADER_RE.match(txt):
            # Illustrations after 8(7)(a)-(b) belong to 8(7), not 8(7)(b); after 5(1)(i)-(iii) belong to 5(1);
            # after 3(c)(ii)(A)-(B) belong to 3(c)(ii); after 7(a) belong to 7(a); after 17(1)(f) belong to 17(1)(f).
            if sec_num == 8 and current_sub is not None and current_sub.label == "(7)":
                in_illustrations_for = current_sub
            elif sec_num == 5 and current_sub is not None:
                in_illustrations_for = current_sub
            elif sec_num == 3 and current_subclause is not None:
                in_illustrations_for = current_subclause
            elif current_clause is not None and sec_num in {7, 17}:
                in_illustrations_for = current_clause
            else:
                in_illustrations_for = current_sub or sec_node
            _extend_ancestors([in_illustrations_for], para)
            continue

        # Illustration body (single or numbered (I), (II))
        if in_illustrations_for is not None:
            ill_item = ILLUSTRATION_ITEM_RE.match(txt)
            if ill_item:
                _add_illustration(in_illustrations_for, para, f"Illustration ({ill_item.group(1)})")
                _extend_ancestors([n for n in (current_sub, in_illustrations_for) if n], para)
                continue
            if not (
                SUBSECTION_START_RE.match(txt)
                or CLAUSE_START_RE.match(txt)
                or SUBCLAUSE_START_RE.match(txt)
                or EXPLANATION_RE.match(txt)
            ):
                _add_illustration(in_illustrations_for, para)
                _extend_ancestors([n for n in (current_sub, in_illustrations_for) if n], para)
                # Single "Illustration." finishes after one paragraph
                in_illustrations_for = None
                continue
            in_illustrations_for = None

        # Explanation paragraph
        if EXPLANATION_RE.match(txt):
            owner = current_clause or current_sub or sec_node
            exp = _RawNode(
                node_id=f"{owner.node_id}:exp",
                kind=StatuteNodeKind.EXPLANATION,
                label="Explanation",
                citation=f"{owner.citation} (Explanation)",
                title=None,
                tree_path=[*owner.tree_path, "Explanation"],
                page_start=para.page_start,
                page_end=para.page_end,
                start=para.start,
                end=para.end,
                stem_text=txt,
            )
            owner.children.append(exp)
            _extend_ancestors([n for n in (current_sub, owner) if n], para)
            continue

        # Sandwich concluding tail completing an ancestor stem (NOT a child clause)
        if any(txt.startswith(prefix) for prefix in SANDWICH_TAIL_PREFIXES):
            if txt.startswith("in such manner") and current_clause is not None and sec_num == 5:
                tail_owner = current_clause
            elif txt.startswith("subject to standards") and current_clause is not None:
                tail_owner = current_clause
            else:
                tail_owner = current_sub or sec_node
            tail_owner.tail_text = f"{tail_owner.tail_text} {txt}".strip()
            _extend_ancestors([n for n in (current_sub, tail_owner) if n], para)
            continue

        # Quoted statutory amendment text inside Section 44 (not a structural subclause)
        if txt.startswith(("“(i)", "“(j)")) or (
            sec_num == 44
            and current_sub is not None
            and current_sub.label == "(1)"
            and not SUBSECTION_START_RE.match(txt)
        ):
            owner = current_sub or sec_node
            owner.tail_text = f"{owner.tail_text}\n{txt}".strip()
            _extend_ancestors([owner], para)
            continue

        # Sub-section: (1), (2), ...
        sub_match = SUBSECTION_START_RE.match(txt)
        if sub_match:
            sub_num = sub_match.group(1)
            current_sub = _RawNode(
                node_id=f"dpdp:s{sec_num}({sub_num})",
                kind=StatuteNodeKind.SUBSECTION,
                label=f"({sub_num})",
                citation=f"Section {sec_num}({sub_num})",
                title=None,
                tree_path=[*sec_node.tree_path, f"Sub-section ({sub_num})"],
                page_start=para.page_start,
                page_end=para.page_end,
                start=para.start,
                end=para.end,
                stem_text=txt,
            )
            sec_node.children.append(current_sub)
            current_clause = None
            current_subclause = None
            current_item = None
            continue

        # Item: (A), (B)
        item_match = ITEM_START_RE.match(txt)
        if item_match and current_subclause is not None:
            letter = item_match.group(1)
            current_item = _RawNode(
                node_id=f"{current_subclause.node_id}({letter})",
                kind=StatuteNodeKind.ITEM,
                label=f"({letter})",
                citation=f"{current_subclause.citation}({letter})",
                title=None,
                tree_path=[*current_subclause.tree_path, f"Item ({letter})"],
                page_start=para.page_start,
                page_end=para.page_end,
                start=para.start,
                end=para.end,
                stem_text=txt,
            )
            current_subclause.children.append(current_item)
            _extend_ancestors([n for n in (current_sub, current_clause, current_subclause) if n], para)
            continue

        # Disambiguate Roman sub-clause "(i)", "(ii)", "(v)" vs alphabetical clause "(i)" in Section 2 & 7!
        # In Section 2, "(i)" follows "(h)"; in Section 7, "(i)" follows "(h)".
        # Everywhere else (or inside a clause like 2(j)(i), 5(1)(i), 10(2)(a)(i)), "(i)" is a sub-clause.
        subclause_match = SUBCLAUSE_START_RE.match(txt)
        clause_match = CLAUSE_START_RE.match(txt)

        is_alpha_clause = False
        if clause_match:
            lbl = clause_match.group(1)
            if lbl == "i" and current_clause is not None and current_clause.label == "(h)":
                is_alpha_clause = True
            elif lbl == "v" and current_clause is not None and current_clause.label == "(u)":
                is_alpha_clause = True
            elif lbl == "x" and current_clause is not None and current_clause.label == "(w)":
                is_alpha_clause = True
            elif not subclause_match:
                is_alpha_clause = True

        if subclause_match and not is_alpha_clause:
            roman = subclause_match.group(1)
            parent = current_clause or current_sub or sec_node
            current_subclause = _RawNode(
                node_id=f"{parent.node_id}({roman})",
                kind=StatuteNodeKind.SUBCLAUSE,
                label=f"({roman})",
                citation=f"{parent.citation}({roman})",
                title=None,
                tree_path=[*parent.tree_path, f"Sub-clause ({roman})"],
                page_start=para.page_start,
                page_end=para.page_end,
                start=para.start,
                end=para.end,
                stem_text=txt,
            )
            parent.children.append(current_subclause)
            current_item = None
            _extend_ancestors([n for n in (current_sub, current_clause) if n], para)
            continue

        if clause_match:
            letter = clause_match.group(1)
            parent = current_sub or sec_node
            current_clause = _RawNode(
                node_id=f"{parent.node_id}({letter})",
                kind=StatuteNodeKind.CLAUSE,
                label=f"({letter})",
                citation=f"{parent.citation}({letter})",
                title=None,
                tree_path=[*parent.tree_path, f"Clause ({letter})"],
                page_start=para.page_start,
                page_end=para.page_end,
                start=para.start,
                end=para.end,
                stem_text=txt,
            )
            parent.children.append(current_clause)
            current_subclause = None
            current_item = None
            _extend_ancestors([n for n in (current_sub,) if n], para)
            continue

        # Fallback: continuation paragraph inside deepest active node
        target = _deepest_provision()
        target.tail_text = f"{target.tail_text} {txt}".strip()
        _extend_ancestors([n for n in (current_sub, current_clause, current_subclause, target) if n], para)


# ---------------------------------------------------------------------------
# Step 4C: Enrichment (stems, definitions, cross-references, Section 40, penalties)
# ---------------------------------------------------------------------------


def _extract_definitions(root: StatuteNode) -> dict[str, DefinedTerm]:
    """Extract all 28 official defined terms from Section 2."""
    sec2 = next(
        (
            sec
            for ch in root.children
            if ch.kind is StatuteNodeKind.CHAPTER
            for sec in ch.children
            if sec.node_id == "dpdp:s2"
        ),
        None,
    )
    if sec2 is None:
        return {}

    defs: dict[str, DefinedTerm] = {}
    for clause in sec2.children:
        if clause.kind is not StatuteNodeKind.CLAUSE:
            continue
        match = DEFINITION_HEAD_RE.match(clause.quote)
        if not match:
            continue
        term = match.group(2).strip()
        defs[term] = DefinedTerm(
            term=term,
            node_id=clause.node_id,
            citation=clause.citation,
            definition=clause.quote,
        )
    return defs


def _match_defined_terms(text: str, definitions: dict[str, DefinedTerm]) -> list[str]:
    """Return Section 2 defined terms appearing in ``text`` (excluding generic pronoun 'she')."""
    found: list[str] = []
    for term in definitions:
        if term in {"she", "data", "person", "state"}:
            # Skip ultra-generic tokens that fire everywhere unless exact capitalized legal term
            if term == "State" and re.search(r"\bState\b", text):
                found.append(term)
            continue
        if term == "State":
            if re.search(r"\bState\b", text):
                found.append(term)
            continue
        if term == "Board":
            if re.search(r"\bBoard\b(?!\s+of\s+Directors)", text):
                found.append(term)
            continue
        flags = 0 if term[0].isupper() else re.IGNORECASE
        # Match singular and simple plural ("child"/"children", "Data Fiduciary"/"Data Fiduciaries")
        if term == "child":
            pattern = r"\bchild(?:ren)?\b"
        elif term.endswith("y"):
            pattern = rf"\b{re.escape(term[:-1])}(?:y|ies)\b"
        else:
            pattern = rf"\b{re.escape(term)}s?\b"
        if re.search(pattern, text, flags):
            found.append(term)
    return found


# External statute phrases immediately following a section mention mean it is NOT a DPDP section.
EXTERNAL_ACT_FOLLOW_RE = re.compile(
    r"^\s+of\s+the\s+(?:Telecom|Disaster|Insolvency|Information\s+Technology|Right\s+to\s+Information|"
    r"Indian\s+Penal|Code\s+of\s+Civil|Constitution|Patents|Airports)",
    re.IGNORECASE,
)

# Ordered from most specific to least specific internal citation patterns.
XREF_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "subclause_clause_sub_sec",
        re.compile(
            r"sub-clause\s+\(([ivx]+)\)\s+of\s+clause\s+\(([a-z]{1,2})\)\s+"
            r"of\s+sub-section\s+\((\d{1,2})\)\s+of\s+section\s+(\d{1,2})",
            re.IGNORECASE,
        ),
    ),
    (
        "clause_sub_sec",
        re.compile(
            r"clause\s+\(([a-z]{1,2})\)\s+of\s+sub-section\s+\((\d{1,2})\)\s+of\s+section\s+(\d{1,2})",
            re.IGNORECASE,
        ),
    ),
    (
        "clause_sec",
        re.compile(r"clause\s+\(([a-z]{1,2})\)\s+of\s+section\s+(\d{1,2})", re.IGNORECASE),
    ),
    (
        "multi_sub_sec",
        re.compile(
            r"sub-sections\s+\((\d{1,2})\)\s+(?:and|or)\s+\((\d{1,2})\)\s+of\s+section\s+(\d{1,2})",
            re.IGNORECASE,
        ),
    ),
    (
        "sub_sec",
        re.compile(r"sub-section\s+\((\d{1,2})\)\s+of\s+section\s+(\d{1,2})", re.IGNORECASE),
    ),
    (
        "multi_sec",
        re.compile(r"sections\s+(\d{1,2})\s+and\s+(\d{1,2})", re.IGNORECASE),
    ),
    (
        "sec_only",
        re.compile(r"\bsection\s+(\d{1,2})\b", re.IGNORECASE),
    ),
    (
        "rel_multi_clause_sub",
        re.compile(
            r"clause\s+\(([a-z]{1,2})\)\s+(?:and|or)\s+clause\s+\(([a-z]{1,2})\)\s+"
            r"of\s+sub-section\s+\((\d{1,2})\)(?!\s+of\s+section)",
            re.IGNORECASE,
        ),
    ),
    (
        "rel_clause_sub",
        re.compile(r"clause\s+\(([a-z]{1,2})\)\s+of\s+sub-section\s+\((\d{1,2})\)(?!\s+of\s+section)", re.IGNORECASE),
    ),
    (
        "rel_multi_sub",
        re.compile(r"sub-sections\s+\((\d{1,2})\)\s+(?:and|or)\s+\((\d{1,2})\)(?!\s+of\s+section)", re.IGNORECASE),
    ),
    (
        "rel_sub",
        re.compile(r"sub-section\s+\((\d{1,2})\)(?!\s+of\s+section)", re.IGNORECASE),
    ),
]


def _section_number_from_id(node_id: str) -> int | None:
    match = re.match(r"^dpdp:s(\d{1,2})\b", node_id)
    return int(match.group(1)) if match else None


def _short_summary(node: StatuteNode) -> str:
    if node.title:
        return f"{node.citation}: {node.title}"
    snippet = node.quote.replace("\n", " ").strip()
    return snippet if len(snippet) <= 110 else snippet[:107].rstrip() + "..."


def _extract_cross_references(
    node: StatuteNode,
    index: dict[str, StatuteNode],
) -> list[CrossReference]:
    """Parse internal DPDP Act citations in ``node.quote`` and resolve them to target nodes."""
    # Section 44 amends other Acts (TRAI, IT Act, RTI Act) — its section mentions are external.
    cur_sec = _section_number_from_id(node.node_id)
    if cur_sec == 44:
        return []

    text = node.quote
    occupied: list[tuple[int, int]] = []
    seen_targets: set[str] = set()
    refs: list[CrossReference] = []

    def overlaps(start: int, end: int) -> bool:
        return any(not (end <= s or start >= e) for s, e in occupied)

    for kind, pattern in XREF_PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span()
            if overlaps(start, end):
                continue
            if EXTERNAL_ACT_FOLLOW_RE.match(text[end:]):
                occupied.append((start, end))
                continue

            target_ids: list[str] = []
            groups = match.groups()
            if kind == "subclause_clause_sub_sec":
                subc, cl, sub, sec = groups
                target_ids.append(f"dpdp:s{sec}({sub})({cl})({subc})")
            elif kind == "clause_sub_sec":
                cl, sub, sec = groups
                target_ids.append(f"dpdp:s{sec}({sub})({cl})")
            elif kind == "clause_sec":
                cl, sec = groups
                target_ids.append(f"dpdp:s{sec}({cl})")
            elif kind == "multi_sub_sec":
                s1, s2, sec = groups
                target_ids.extend([f"dpdp:s{sec}({s1})", f"dpdp:s{sec}({s2})"])
            elif kind == "sub_sec":
                sub, sec = groups
                target_ids.append(f"dpdp:s{sec}({sub})")
            elif kind == "multi_sec":
                sec1, sec2 = groups
                target_ids.extend([f"dpdp:s{sec1}", f"dpdp:s{sec2}"])
            elif kind == "sec_only":
                (sec,) = groups
                target_ids.append(f"dpdp:s{sec}")
            elif kind == "rel_clause_sub" and cur_sec is not None:
                cl, sub = groups
                target_ids.append(f"dpdp:s{cur_sec}({sub})({cl})")
            elif kind == "rel_multi_clause_sub" and cur_sec is not None:
                c1, c2, sub = groups
                target_ids.extend([f"dpdp:s{cur_sec}({sub})({c1})", f"dpdp:s{cur_sec}({sub})({c2})"])
            elif kind == "rel_multi_sub" and cur_sec is not None:
                s1, s2 = groups
                target_ids.extend([f"dpdp:s{cur_sec}({s1})", f"dpdp:s{cur_sec}({s2})"])
            elif kind == "rel_sub" and cur_sec is not None:
                (sub,) = groups
                target_ids.append(f"dpdp:s{cur_sec}({sub})")

            valid_added = False
            for tid in target_ids:
                if tid == node.node_id or tid in seen_targets:
                    continue
                target = index.get(tid)
                if target is None:
                    continue
                seen_targets.add(tid)
                refs.append(
                    CrossReference(
                        target_id=tid,
                        target_citation=target.citation,
                        raw_mention=match.group(0),
                        target_summary=_short_summary(target),
                    )
                )
                valid_added = True
            if valid_added:
                occupied.append((start, end))

    return refs


def _schedule_penalty_for_node(
    node: StatuteNode,
    schedule_by_num: dict[int, SchedulePenalty],
) -> SchedulePenalty | None:
    """Attach Parliament's official Schedule penalty cap to Chapters II-IV obligation/duty nodes."""
    sec_num = _section_number_from_id(node.node_id)
    if sec_num is None:
        return None
    if node.node_id == "dpdp:s8(5)" or node.node_id.startswith("dpdp:s8(5)("):
        return schedule_by_num.get(1)
    if node.node_id == "dpdp:s8(6)" or node.node_id.startswith("dpdp:s8(6)("):
        return schedule_by_num.get(2)
    if sec_num == 9 and node.obligation_kind is ObligationKind.MANDATORY_FIDUCIARY:
        return schedule_by_num.get(3)
    if sec_num == 10 and node.obligation_kind is ObligationKind.CONDITIONAL_SDF:
        return schedule_by_num.get(4)
    if sec_num == 15 and node.obligation_kind is ObligationKind.USER_DUTY:
        return schedule_by_num.get(5)
    if sec_num == 32:
        return schedule_by_num.get(6)
    if node.obligation_kind in {ObligationKind.MANDATORY_FIDUCIARY, ObligationKind.CONDITIONAL_SDF}:
        return schedule_by_num.get(7)
    return None


def build_dpdp_statute_tree(
    pdf_path: Path,
    *,
    source_url: str,
    assent_date: str = "2023-08-11",
    status: str = "in force, partly commenced",
) -> tuple[str, StatuteTree]:
    """Extract clean Gazette text and build the full enriched ``StatuteTree``."""
    extracted = extract_dpdp_gazette_pdf(pdf_path)
    text = extracted.canonical_text
    paragraphs = extracted.paragraphs

    # Partition paragraphs into preamble, chapters, sections, and schedule.
    chapters_raw: list[tuple[_RawNode, list[tuple[int, _RawNode, list[_Paragraph]]]]] = []
    schedule_paras: list[_Paragraph] = []
    in_schedule = False
    current_chapter: _RawNode | None = None
    current_chapter_secs: list[tuple[int, _RawNode, list[_Paragraph]]] = []
    current_sec_entry: tuple[int, _RawNode, list[_Paragraph]] | None = None
    expected_section = 1

    i = 0
    while i < len(paragraphs):
        para = paragraphs[i]
        stripped = para.text.lstrip("# ").strip()

        if stripped == "THE SCHEDULE":
            in_schedule = True
            schedule_paras.append(para)
            i += 1
            continue

        if in_schedule:
            schedule_paras.append(para)
            i += 1
            continue

        ch_match = CHAPTER_RE.match(stripped)
        if para.text.startswith("### ") and ch_match:
            roman = ch_match.group(1)
            ch_num = ROMAN_NUMERALS[roman]
            ch_title = ""
            ch_end = para.end
            ch_page_end = para.page_end
            if i + 1 < len(paragraphs) and paragraphs[i + 1].text.startswith("### "):
                ch_title = paragraphs[i + 1].text.lstrip("# ").strip().title()
                ch_end = paragraphs[i + 1].end
                ch_page_end = paragraphs[i + 1].page_end
                i += 1
            current_chapter = _RawNode(
                node_id=f"dpdp:ch{ch_num}",
                kind=StatuteNodeKind.CHAPTER,
                label=roman,
                citation=f"Chapter {roman}",
                title=ch_title,
                tree_path=[f"Chapter {roman}: {ch_title}"],
                page_start=para.page_start,
                page_end=ch_page_end,
                start=para.start,
                end=ch_end,
            )
            current_chapter_secs = []
            chapters_raw.append((current_chapter, current_chapter_secs))
            current_sec_entry = None
            i += 1
            continue

        sec_match = SECTION_START_RE.match(para.text)
        if sec_match and int(sec_match.group(1)) == expected_section and current_chapter is not None:
            sec_num = expected_section
            sec_title = extracted.section_titles.get(sec_num)
            sec_label = f"Section {sec_num}: {sec_title}" if sec_title else f"Section {sec_num}"
            sec_node = _RawNode(
                node_id=f"dpdp:s{sec_num}",
                kind=StatuteNodeKind.SECTION,
                label=str(sec_num),
                citation=f"Section {sec_num}",
                title=sec_title,
                tree_path=[*current_chapter.tree_path, sec_label],
                page_start=para.page_start,
                page_end=para.page_end,
                start=para.start,
                end=para.end,
            )
            current_sec_entry = (sec_num, sec_node, [para])
            current_chapter_secs.append(current_sec_entry)
            expected_section += 1
            i += 1
            continue

        if current_sec_entry is not None:
            current_sec_entry[2].append(para)

        i += 1

    # Parse every section's children and close chapter spans.
    chapter_nodes: list[_RawNode] = []
    for ch_node, sec_entries in chapters_raw:
        for sec_num, sec_node, sec_paras in sec_entries:
            _parse_section_children(sec_num, sec_node, sec_paras)
            ch_node.children.append(sec_node)
            ch_node.end = max(ch_node.end, sec_node.end)
            ch_node.page_end = max(ch_node.page_end, sec_node.page_end)
        chapter_nodes.append(ch_node)

    # Build The Schedule subtree.
    schedule_node: _RawNode | None = None
    if schedule_paras:
        schedule_node = _RawNode(
            node_id="dpdp:schedule",
            kind=StatuteNodeKind.SCHEDULE,
            label="THE SCHEDULE",
            citation="The Schedule",
            title="Penalties [See section 33(1)]",
            tree_path=["The Schedule: Penalties [See section 33(1)]"],
            page_start=schedule_paras[0].page_start,
            page_end=schedule_paras[-1].page_end,
            start=schedule_paras[0].start,
            end=schedule_paras[-1].end,
        )
        for para in schedule_paras:
            row_match = re.match(r"^(\d+)\.\s+", para.text)
            if row_match:
                num = int(row_match.group(1))
                schedule_node.children.append(
                    _RawNode(
                        node_id=f"dpdp:schedule:{num}",
                        kind=StatuteNodeKind.SCHEDULE_ENTRY,
                        label=str(num),
                        citation=f"The Schedule, Sl. No. {num}",
                        title=None,
                        tree_path=[*schedule_node.tree_path, f"Sl. No. {num}"],
                        page_start=para.page_start,
                        page_end=para.page_end,
                        start=para.start,
                        end=para.end,
                        stem_text=para.text,
                    )
                )

    root_children = [*chapter_nodes, *([schedule_node] if schedule_node else [])]
    root_raw = _RawNode(
        node_id="dpdp:act",
        kind=StatuteNodeKind.ACT,
        label="22 of 2023",
        citation="DPDP Act, 2023",
        title="The Digital Personal Data Protection Act, 2023 (No. 22 of 2023)",
        tree_path=["The Digital Personal Data Protection Act, 2023"],
        page_start=paragraphs[0].page_start,
        page_end=paragraphs[-1].page_end,
        start=paragraphs[0].start,
        end=paragraphs[-1].end,
        children=root_children,
    )

    # Convert _RawNode tree into StatuteNode tree with inherited stems & tails in resolved_text.
    def _materialize(raw: _RawNode, ancestor_stems: list[str], ancestor_tails: list[str]) -> StatuteNode:
        quote = text[raw.start : raw.end]
        sec_num = _section_number_from_id(raw.node_id)
        is_leaf = raw.node_id in MAPPABLE_LEAF_POLARITY
        obligation = MAPPABLE_LEAF_POLARITY.get(raw.node_id)
        if obligation is None:
            if sec_num in {4, 5, 6, 8, 9, 10, 11, 12, 13, 14} and raw.kind in {
                StatuteNodeKind.SUBSECTION,
                StatuteNodeKind.CLAUSE,
                StatuteNodeKind.SUBCLAUSE,
            }:
                # Explicit procedural/institutional sub-provisions inside Chapters II-III
                if raw.node_id in {
                    "dpdp:s6(8)",
                    "dpdp:s6(9)",
                    "dpdp:s6(10)",
                    "dpdp:s9(4)",
                    "dpdp:s9(5)",
                    "dpdp:s10(1)",
                    "dpdp:s13(3)",
                }:
                    obligation = ObligationKind.PROCEDURAL_OR_INSTITUTIONAL
                elif raw.node_id in {"dpdp:s8(11)", "dpdp:s4(2)", "dpdp:s14(2)"}:
                    obligation = ObligationKind.DEFINITION
                else:
                    obligation = _default_obligation_kind(sec_num, raw.kind)
            elif sec_num == 17 and raw.node_id in {"dpdp:s17(3)", "dpdp:s17(4)", "dpdp:s17(5)"}:
                obligation = ObligationKind.PROCEDURAL_OR_INSTITUTIONAL
            else:
                obligation = _default_obligation_kind(sec_num, raw.kind)

        # Build self-contained resolved_text for clauses/subclauses nested under a stem.
        if raw.kind in {StatuteNodeKind.CLAUSE, StatuteNodeKind.SUBCLAUSE, StatuteNodeKind.ITEM} and ancestor_stems:
            parts = [*ancestor_stems, quote, *reversed(ancestor_tails)]
            resolved = " ".join(p.strip() for p in parts if p.strip())
        else:
            resolved = quote

        next_stems = [*ancestor_stems, raw.stem_text] if raw.stem_text and raw.children else ancestor_stems
        next_tails = [*ancestor_tails, raw.tail_text] if raw.tail_text and raw.children else ancestor_tails

        children = [_materialize(child, next_stems, next_tails) for child in raw.children]
        return StatuteNode(
            node_id=raw.node_id,
            kind=raw.kind,
            label=raw.label,
            citation=raw.citation,
            title=raw.title,
            tree_path=raw.tree_path,
            page_start=raw.page_start,
            page_end=raw.page_end,
            start=raw.start,
            end=raw.end,
            quote=quote,
            resolved_text=resolved,
            obligation_kind=obligation,
            is_mappable_leaf=is_leaf,
            depends_on_rules=bool(PRESCRIBED_RE.search(resolved)),
            children=children,
        )

    root_node = _materialize(root_raw, [], [])
    definitions = _extract_definitions(root_node)

    # Second pass over materialized tree: resolve cross-references, defined terms, Section 40(2)
    # rulemaking back-links, and official Schedule penalties.
    all_nodes: list[StatuteNode] = []

    def _collect(node: StatuteNode) -> None:
        all_nodes.append(node)
        for child in node.children:
            _collect(child)

    _collect(root_node)
    index = {n.node_id: n for n in all_nodes}
    schedule_by_num = {row.entry_number: row for row in extracted.schedule_rows}

    for node in all_nodes:
        if node.kind not in {StatuteNodeKind.ACT, StatuteNodeKind.CHAPTER, StatuteNodeKind.SCHEDULE}:
            node.cross_references = _extract_cross_references(node, index)
        if node.kind not in {StatuteNodeKind.ACT, StatuteNodeKind.CHAPTER, StatuteNodeKind.SCHEDULE}:
            if _section_number_from_id(node.node_id) != 2:
                node.defined_terms = _match_defined_terms(node.resolved_text, definitions)
        node.schedule_penalty = _schedule_penalty_for_node(node, schedule_by_num)

    # Reverse-link Section 40(2)(a)-(y) rulemaking clauses back to every provision they govern.
    parent_by_id: dict[str, StatuteNode] = {}
    for node in all_nodes:
        for child in node.children:
            parent_by_id[child.node_id] = node

    sec40_2 = index.get("dpdp:s40(2)")
    if sec40_2 is not None:
        for rule_clause in sec40_2.children:
            for xref in rule_clause.cross_references:
                target = index.get(xref.target_id)
                if target is None:
                    continue
                if rule_clause.node_id not in target.rule_authority_ids:
                    target.rule_authority_ids.append(rule_clause.node_id)
                    target.depends_on_rules = True
                # Propagate down to direct mappable leaf children (e.g. 5(1) -> 5(1)(i)-(iii))
                for child in target.children:
                    if child.is_mappable_leaf and rule_clause.node_id not in child.rule_authority_ids:
                        child.rule_authority_ids.append(rule_clause.node_id)
                        child.depends_on_rules = True
                # Propagate up to enclosing mappable leaf ancestor (e.g. 10(2)(c)(i) -> 10(2)(c))
                anc = parent_by_id.get(target.node_id)
                while anc is not None:
                    if anc.is_mappable_leaf and rule_clause.node_id not in anc.rule_authority_ids:
                        anc.rule_authority_ids.append(rule_clause.node_id)
                        anc.depends_on_rules = True
                    anc = parent_by_id.get(anc.node_id)

    mappable_leaf_ids = [node.node_id for node in all_nodes if node.is_mappable_leaf]
    missing_from_tree = [lid for lid in MAPPABLE_LEAF_POLARITY if lid not in index]
    if missing_from_tree:
        raise ValueError(f"Expected DPDP mappable leaves missing from parsed tree: {missing_from_tree}")

    stats = {
        "chapters": sum(1 for n in all_nodes if n.kind is StatuteNodeKind.CHAPTER),
        "sections": sum(1 for n in all_nodes if n.kind is StatuteNodeKind.SECTION),
        "total_nodes": len(all_nodes),
        "mappable_leaves": len(mappable_leaf_ids),
        "mandatory_leaves": sum(
            1 for lid in mappable_leaf_ids if index[lid].obligation_kind is ObligationKind.MANDATORY_FIDUCIARY
        ),
        "conditional_sdf_leaves": sum(
            1 for lid in mappable_leaf_ids if index[lid].obligation_kind is ObligationKind.CONDITIONAL_SDF
        ),
        "permissive_leaves": sum(
            1 for lid in mappable_leaf_ids if index[lid].obligation_kind is ObligationKind.PERMISSIVE_OR_EXEMPTION
        ),
        "user_duty_leaves": sum(
            1 for lid in mappable_leaf_ids if index[lid].obligation_kind is ObligationKind.USER_DUTY
        ),
        "definitions": len(definitions),
        "schedule_entries": len(extracted.schedule_rows),
        "cross_references": sum(len(n.cross_references) for n in all_nodes),
    }

    tree = StatuteTree(
        title="The Digital Personal Data Protection Act, 2023 (No. 22 of 2023)",
        source_url=source_url,
        raw_sha256=hashlib.sha256(pdf_path.read_bytes()).hexdigest(),
        text_sha256=hashlib.sha256(text.encode("utf-8")).hexdigest(),
        root=root_node,
        definitions=definitions,
        schedule=extracted.schedule_rows,
        mappable_leaf_ids=mappable_leaf_ids,
        stats=stats,
    )
    tree.verify_spans(text)
    return text, tree


def build_legacy_act_index(tree: StatuteTree) -> dict[str, Any]:
    """Emit the backwards-compatible ``chapter > section`` index with resolved official titles."""
    chapters_out: list[dict[str, Any]] = []
    section_count = 0
    found_nums: set[int] = set()

    for ch in tree.root.children:
        if ch.kind is not StatuteNodeKind.CHAPTER:
            continue
        sec_children: list[dict[str, Any]] = []
        for sec in ch.children:
            if sec.kind is not StatuteNodeKind.SECTION:
                continue
            section_count += 1
            found_nums.add(int(sec.label))
            sec_children.append(
                {
                    "kind": "section",
                    "label": sec.label,
                    "title": sec.title,
                    "start": sec.start,
                    "end": sec.end,
                }
            )
        chapters_out.append(
            {
                "kind": "chapter",
                "label": ch.label,
                "title": ch.title,
                "start": ch.start,
                "end": ch.end,
                "children": sec_children,
            }
        )

    return {
        "document": "The Digital Personal Data Protection Act, 2023",
        "jurisdiction": tree.jurisdiction,
        "structure": "chapter > section",
        "chapter_count": len(chapters_out),
        "section_count": section_count,
        "missing_sections": [n for n in range(1, 45) if n not in found_nums],
        "chapters": chapters_out,
        "title_status": "resolved",
        "title_note": (
            "Official section headings recovered directly from Gazette PDF marginal notes "
            "using column geometry; full sub-provision tree is stored in statute_tree.json."
        ),
    }


# ---------------------------------------------------------------------------
# Runtime loader
# ---------------------------------------------------------------------------


def load_statute_tree(
    slug: str = DPDP_SLUG,
    corpus_root: Path = DEFAULT_CORPUS_ROOT,
    *,
    verify: bool = True,
) -> StatuteTree:
    """Load a built ``StatuteTree`` from the corpus and verify verbatim offsets."""
    directory = corpus_root / "legal" / slug
    tree_path = directory / "structure" / "statute_tree.json"
    text_path = directory / "text" / "content.md"
    if not tree_path.is_file():
        raise FileNotFoundError(f"Statutory tree not found at {tree_path}. Run scripts/build_corpus.py.")
    tree = StatuteTree.model_validate_json(tree_path.read_text(encoding="utf-8"))
    if verify:
        if not text_path.is_file():
            raise FileNotFoundError(f"Canonical statute text not found at {text_path}")
        tree.verify_spans(text_path.read_text(encoding="utf-8"))
    return tree


@lru_cache(maxsize=4)
def get_dpdp_tree(corpus_root: Path = DEFAULT_CORPUS_ROOT) -> StatuteTree:
    """Cached runtime accessor for the official DPDP Act, 2023 statutory tree."""
    return load_statute_tree(DPDP_SLUG, corpus_root=corpus_root, verify=True)


def write_statute_tree(tree: StatuteTree, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(tree.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
