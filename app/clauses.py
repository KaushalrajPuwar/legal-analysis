"""Stage 3: Logical policy clause formation and scope classification via Kev.

Input:
    ``StructuredDocument`` from Stage 2 (canonical text, typed blocks,
    ``section_path`` breadcrumbs, ``document_kind``) + a ``DecisionClient``.

Pipeline:
    1. Deterministic atomic pre-splitting: split each non-heading block into
       abbreviation-safe sentence/list units with exact ``[start, end]`` offsets
       into ``document.text``. Never crosses section heading boundaries.
    2. Pass 3A (Clause formation via Kev): slide bounded windows across each
       section's atomic units and ask ``noul`` boundary decisions in a single
       forward pass per window. Adjacent units that continue the same legal
       rule merge by extending ``end`` offset (Rule D4: verbatim slicing only).
    3. Pass 3B (Scope classification via Kev): classify each formed clause
       (with its ``section_path`` breadcrumb) as ``applicable_disclosure``,
       ``definition_or_glossary``, ``foreign_jurisdiction_only``, or
       ``boilerplate_or_navigation`` with a calibrated probability.

Output:
    ``list[PolicyClause]`` ready for direct many-to-many mapping against the
    DPDP Act 2023 statutory tree.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass

from app.decision import DecisionClient, DecisionQuestion
from app.domain import BlockKind, ClauseScope, DocumentKind, PolicyClause, SourceSpan
from app.structure import StructuredDocument

DEFAULT_MERGE_THRESHOLD = 0.55
DEFAULT_MAX_UNITS = 8
DEFAULT_WINDOW_UNITS = 12
MIN_UNIT_CHARS = 15
EXTRACTION_METHOD = "kev_clauses_v1"

# Common English and Indian-legal abbreviations that must not trigger a split.
NON_TERMINAL_ABBREVS = {
    "e.g",
    "i.e",
    "etc",
    "vs",
    "v",
    "no",
    "nos",
    "sec",
    "art",
    "cl",
    "sub",
    "para",
    "pt",
    "pvt",
    "pte",
    "ltd",
    "inc",
    "co",
    "corp",
    "llc",
    "llp",
    "mr",
    "mrs",
    "ms",
    "dr",
    "prof",
    "st",
    "rs",
    "u.s",
    "u.k",
    "u.s.a",
    "a.m",
    "p.m",
    "jan",
    "feb",
    "mar",
    "apr",
    "jun",
    "jul",
    "aug",
    "sep",
    "sept",
    "oct",
    "nov",
    "dec",
    "approx",
    "fig",
    "vol",
    "ch",
    "ref",
}

MULTI_DOT_ABBREV_RE = re.compile(r"(?:^|[\s(\[\"'])(?:[A-Za-z]\.){1,4}[A-Za-z]$")
PUNCT_BOUNDARY_RE = re.compile(r"([.!?]+)([\"'”’\)\]]*)(?=\s|$)")

SCOPE_CRITERIA: dict[str, str] = {
    ClauseScope.FOREIGN_JURISDICTION.value: (
        "Jurisdiction-specific addendum or notice restricted to users in a country or region "
        "outside India (e.g., Australia, EU/EEA, UK, US states, Brazil, Japan), even if it states a rule."
    ),
    ClauseScope.DEFINITION.value: (
        "Glossary or key-terms entry defining what a word, phrase, or technical concept means."
    ),
    ClauseScope.BOILERPLATE.value: (
        "Navigation link, 'Learn more' pointer, UI prompt, or generic filler stating no substantive rule."
    ),
    ClauseScope.APPLICABLE.value: (
        "Substantive privacy or legal rule, data practice, consent requirement, or user right "
        "applying generally or to users in India."
    ),
}


@dataclass(frozen=True)
class ClauseConfig:
    merge_threshold: float = DEFAULT_MERGE_THRESHOLD
    max_units: int = DEFAULT_MAX_UNITS
    window_units: int = DEFAULT_WINDOW_UNITS

    @classmethod
    def from_environment(cls) -> ClauseConfig:
        threshold = float(os.getenv("CLAUSE_MERGE_THRESHOLD", str(DEFAULT_MERGE_THRESHOLD)))
        max_units = int(os.getenv("CLAUSE_MAX_UNITS", str(DEFAULT_MAX_UNITS)))
        window_units = int(os.getenv("CLAUSE_WINDOW_UNITS", str(DEFAULT_WINDOW_UNITS)))
        return cls(
            merge_threshold=min(max(threshold, 0.0), 1.0),
            max_units=max(max_units, 1),
            window_units=max(window_units, 2),
        )


@dataclass(frozen=True)
class AtomicUnit:
    start: int
    end: int
    text: str
    block_kind: BlockKind
    page: int | None
    section: str | None
    section_path: tuple[str, ...]


def _token_before_period(text: str, dot_index: int) -> str:
    """Return the lowercased word/abbreviation immediately preceding ``dot_index``."""
    cursor = dot_index - 1
    while cursor >= 0 and (text[cursor].isalpha() or text[cursor] == "."):
        cursor -= 1
    return text[cursor + 1 : dot_index].lower()


def _is_abbreviation_period(text: str, dot_index: int, closers: str, after_index: int) -> bool:
    """Return True when the period at ``dot_index`` ends an abbreviation, not a sentence."""
    token = _token_before_period(text, dot_index)
    if not token:
        return False

    if token in NON_TERMINAL_ABBREVS:
        # "etc.)" followed by lowercase or parenthetical continues the same sentence,
        # whereas "etc." followed by a capitalised new sentence ends the sentence.
        if token == "etc":
            rest = text[after_index:].lstrip()
            if not rest:
                return False
            first = rest[0]
            return first.islower() or first in "([“\"',;:"
        return True

    # Single initial letter ("A. Smith") or dotted acronym ("U.S.", "e.g.")
    if len(token) == 1 and token.isalpha():
        return True
    if MULTI_DOT_ABBREV_RE.search(text[:dot_index]):
        return True

    # Trailing closing paren after an abbreviation like "(e.g., foo, etc.)"
    if closers and token.rstrip(".") in NON_TERMINAL_ABBREVS:
        rest = text[after_index:].lstrip()
        return bool(rest) and (rest[0].islower() or rest[0] in "([“\"'")

    return False


def _sentence_spans(text: str) -> list[tuple[int, int]]:
    """Return trimmed ``(start, end)`` sentence offsets inside ``text`` without breaking abbreviations."""
    spans: list[tuple[int, int]] = []
    cursor = 0
    length = len(text)

    for match in PUNCT_BOUNDARY_RE.finditer(text):
        punct = match.group(1)
        closers = match.group(2)
        dot_index = match.start(1)
        boundary_end = match.end()

        if punct == "." and _is_abbreviation_period(text, dot_index, closers, boundary_end):
            continue

        raw = text[cursor:boundary_end]
        stripped = raw.strip()
        if stripped:
            leading = len(raw) - len(raw.lstrip())
            start = cursor + leading
            spans.append((start, start + len(stripped)))
        cursor = boundary_end

    if cursor < length:
        raw = text[cursor:length]
        stripped = raw.strip()
        if stripped:
            leading = len(raw) - len(raw.lstrip())
            start = cursor + leading
            spans.append((start, start + len(stripped)))

    return spans


def split_atomic_units(structured: StructuredDocument) -> list[list[AtomicUnit]]:
    """Produce section-grouped atomic units with exact offsets into ``document.text``.

    Non-heading blocks stay strictly grouped inside their ``section_path`` so
    clause merging never crosses a Stage 2 heading boundary.
    """
    document = structured.document
    sections: list[list[AtomicUnit]] = []
    current_group: list[AtomicUnit] = []
    current_path: tuple[str, ...] | None = None

    for block_index, block in enumerate(document.blocks):
        if block.is_heading:
            if current_group:
                sections.append(current_group)
                current_group = []
                current_path = None
            continue

        path = structured.block_paths.get(block_index, ())
        if current_group and path != current_path:
            sections.append(current_group)
            current_group = []

        current_path = path
        heading_norm = (block.section or "").strip().lower()

        for rel_start, rel_end in _sentence_spans(block.text):
            abs_start = block.start + rel_start
            abs_end = block.start + rel_end
            unit_text = document.text[abs_start:abs_end]
            if len(unit_text) < MIN_UNIT_CHARS:
                continue
            if heading_norm and unit_text.rstrip(".:;").strip().lower() == heading_norm:
                continue
            current_group.append(
                AtomicUnit(
                    start=abs_start,
                    end=abs_end,
                    text=unit_text,
                    block_kind=block.block_kind,
                    page=block.page,
                    section=block.section,
                    section_path=path,
                )
            )

    if current_group:
        sections.append(current_group)

    return sections


def _boundary_probabilities(
    units: list[AtomicUnit],
    client: DecisionClient,
    window_units: int,
) -> list[float]:
    """Ask Kev for calibrated ``P(continue_same_clause)`` at every adjacent pair in ``units``."""
    count = len(units)
    if count <= 1:
        return []

    probs: list[float] = [0.0] * (count - 1)
    step = max(window_units - 1, 1)
    section_label = " > ".join(units[0].section_path) if units[0].section_path else (units[0].section or "Document")

    start_idx = 0
    while start_idx < count - 1:
        end_idx = min(start_idx + window_units, count)
        window = units[start_idx:end_idx]

        lines = [f"Section: {section_label}", ""]
        for local_i, unit in enumerate(window):
            lines.append(f"[U{local_i}] {unit.text}")
        state = "\n".join(lines)

        questions: dict[str, DecisionQuestion] = {}
        for local_i in range(len(window) - 1):
            questions[f"b_{local_i}_{local_i + 1}"] = DecisionQuestion(
                type="noul",
                instructions=(
                    f"Does [U{local_i + 1}] continue the same legal rule, obligation, "
                    f"or data practice as [U{local_i}] (including an elaboration or bullet item "
                    f"continuing [U{local_i}]), rather than starting a distinct clause?"
                ),
                criteria={
                    "true": "Same legal rule, data practice, or direct elaboration/list item of the previous unit.",
                    "false": "Starts a separate rule, obligation, right, or distinct data-practice topic.",
                },
            )

        response = client.decide(state=state, questions=questions)
        for local_i in range(len(window) - 1):
            global_i = start_idx + local_i
            answer = response.answers[f"b_{local_i}_{local_i + 1}"]
            probs[global_i] = min(max(answer.calibrated_confidence, 0.0), 1.0)

        if end_idx >= count:
            break
        start_idx += step

    return probs


def _group_units_into_clauses(
    units: list[AtomicUnit],
    merge_probs: list[float],
    config: ClauseConfig,
) -> list[tuple[list[AtomicUnit], list[float]]]:
    """Merge consecutive units into logical clauses using boundary probabilities and safety caps."""
    if not units:
        return []

    grouped: list[tuple[list[AtomicUnit], list[float]]] = []
    current_units = [units[0]]
    current_probs: list[float] = []

    for index in range(len(units) - 1):
        prob = merge_probs[index]
        if prob >= config.merge_threshold and len(current_units) < config.max_units:
            current_units.append(units[index + 1])
            current_probs.append(round(prob, 4))
        else:
            grouped.append((current_units, current_probs))
            current_units = [units[index + 1]]
            current_probs = []

    grouped.append((current_units, current_probs))
    return grouped


def _classify_scope(
    structured: StructuredDocument,
    span: SourceSpan,
    client: DecisionClient,
) -> tuple[ClauseScope, float]:
    """Ask Kev to tag a formed clause's scope using its section breadcrumb and verbatim text."""
    title = structured.document.title or "Untitled document"
    section_label = " > ".join(span.section_path) if span.section_path else (span.section or "Document")
    state = (
        f"Document: {title} ({structured.document_kind.value})\n"
        f"Section: {section_label}\n\n"
        f"Clause:\n{span.quote}"
    )
    response = client.decide(
        state=state,
        questions={
            "scope": DecisionQuestion(
                type="choice",
                instructions=(
                    "Classify this clause into one mutually exclusive scope using both "
                    "its Section path and Clause text."
                ),
                criteria=SCOPE_CRITERIA,
            )
        },
    )
    answer = response.answers["scope"]
    try:
        scope = ClauseScope(answer.choice)
    except ValueError:
        scope = ClauseScope.APPLICABLE
    confidence = round(min(max(answer.calibrated_confidence, 0.0), 1.0), 4)
    return scope, confidence


def extract_clauses(
    structured: StructuredDocument,
    client: DecisionClient,
    config: ClauseConfig | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
) -> list[PolicyClause]:
    """Run Stage 3: form logical clauses (Pass 3A) and classify their scope (Pass 3B)."""
    cfg = config or ClauseConfig.from_environment()
    document = structured.document
    clauses: list[PolicyClause] = []
    counter = 1
    section_groups = split_atomic_units(structured)
    total_groups = max(len(section_groups), 1)

    for group_idx, section_units in enumerate(section_groups, start=1):
        if on_progress is not None:
            sec_name = section_units[0].section or f"Section {group_idx}"
            on_progress(
                group_idx - 1,
                total_groups,
                f"Segmenting & scope-tagging section {group_idx}/{len(section_groups)}: {sec_name[:48]}",
            )
        merge_probs = _boundary_probabilities(section_units, client, cfg.window_units)
        for unit_group, group_probs in _group_units_into_clauses(section_units, merge_probs, cfg):
            start = unit_group[0].start
            end = unit_group[-1].end
            # Rule D4: slice directly from canonical text — never concatenate strings.
            quote = document.text[start:end]
            first = unit_group[0]
            span = SourceSpan(
                section=first.section,
                section_path=list(first.section_path),
                page=first.page,
                start=start,
                end=end,
                quote=quote,
            )
            scope, scope_confidence = _classify_scope(structured, span, client)
            clauses.append(
                PolicyClause(
                    clause_id=f"clause-{counter:03d}",
                    source_span=span,
                    unit_count=len(unit_group),
                    merge_confidences=group_probs,
                    scope=scope,
                    scope_confidence=scope_confidence,
                    extraction_method=EXTRACTION_METHOD,
                )
            )
            counter += 1

    if on_progress is not None:
        on_progress(total_groups, total_groups, f"Extracted {len(clauses)} verbatim-anchored clauses")

    return clauses


def count_by_scope(clauses: list[PolicyClause]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for clause in clauses:
        key = clause.scope.value
        counts[key] = counts.get(key, 0) + 1
    return counts


def make_summary(kind: DocumentKind, clauses: list[PolicyClause]) -> str:
    label = kind.value.replace("_", " ")
    total = len(clauses)
    if total == 0:
        return (
            f"The document was classified as {label}. "
            "No logical clauses were extracted for review. "
            "That is not evidence that the document omits any obligation."
        )
    applicable = sum(1 for c in clauses if c.scope is ClauseScope.APPLICABLE)
    return (
        f"The document was classified as {label}. "
        f"Stage 3 formed {total} logical clauses ({applicable} marked applicable for review). "
        "Every clause quotes the analysed document verbatim; none is a legal verdict. "
        "Mapping against the DPDP Act 2023 statutory tree is the next milestone."
    )
