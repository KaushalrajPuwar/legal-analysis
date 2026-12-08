"""Stage 2: Document structure, section hierarchy and document-kind classification.

Turns Stage 1's flat stream of ``DocumentBlock`` values into a nested
``SectionNode`` tree using universal heading depth (HTML h1-h6, Markdown #,
PDF font-size tiers) and attaches a full ``section_path`` breadcrumb to every
block. Documents without headings degrade gracefully to a single root node with
an explicit warning.

Semantic judgements (such as whether a section is a glossary or foreign annex)
are deliberately left out of Stage 2 so this layer stays publisher-agnostic and
deterministic; Stage 3 receives the full ``section_path`` context instead.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.domain import DocumentKind
from app.ingestion import IngestedDocument

MARKDOWN_PREFIX_RE = re.compile(r"^#{1,6}\s+")

STATUTE_STRONG_RE = re.compile(
    r"\bbe it enacted by parliament\b|\bthe gazette of india\b|\bshort title and commencement\b",
    re.I,
)
STATUTE_ACT_TITLE_RE = re.compile(r"\bact,\s*(?:19|20)\d{2}\b", re.I)
STATUTE_CHAPTER_RE = re.compile(r"\bchapter\s+[ivxlc]+\b", re.I)

PRIVACY_TITLE_RE = re.compile(
    r"\b(?:privacy policy|privacy notice|privacy statement|data protection policy)\b",
    re.I,
)
TERMS_TITLE_RE = re.compile(
    r"\b(?:terms and conditions|terms of service|terms of use|user agreement|"
    r"end user license agreement|eula)\b",
    re.I,
)

PRIVACY_HEADING_RE = re.compile(
    r"\b(?:information\b.{0,20}\bcollect|data\b.{0,20}\bcollect|how we use|"
    r"how we share|sharing your information|data retention|retaining your information|"
    r"your privacy controls|personal data|personal information)\b",
    re.I,
)
TERMS_HEADING_RE = re.compile(
    r"\b(?:terms and conditions|terms of service|terms of use|limitation of liability|"
    r"indemnification|governing law|dispute resolution|arbitration|acceptable use|"
    r"intellectual property rights|disclaimer of warranties)\b",
    re.I,
)

PRIVACY_BODY_TERMS = ("privacy policy", "privacy notice", "personal data", "personal information", "data we collect")
TERMS_BODY_TERMS = ("terms and conditions", "terms of service", "terms of use", "governing law")


@dataclass
class SectionNode:
    node_id: str
    level: int
    title: str
    path: tuple[str, ...]
    start: int
    end: int
    children: list[SectionNode] = field(default_factory=list)


@dataclass(frozen=True)
class StructuredDocument:
    document: IngestedDocument
    document_kind: DocumentKind
    sections: list[SectionNode]
    block_paths: dict[int, tuple[str, ...]]
    warnings: list[str]


def _clean_heading_title(raw: str) -> str:
    return MARKDOWN_PREFIX_RE.sub("", raw).strip()


def classify_document(
    text: str,
    title: str | None = None,
    headings: list[str] | None = None,
) -> DocumentKind:
    """Classify a document using title, heading structure and statutory cues.

    Passing body-text references (such as a privacy policy linking to "our Terms
    of Service") do not override primary title and heading signals.
    """
    opening = text[:2500]
    title_text = (title or "").strip()

    if STATUTE_STRONG_RE.search(opening) or (
        (STATUTE_ACT_TITLE_RE.search(title_text) or STATUTE_ACT_TITLE_RE.search(opening[:600]))
        and STATUTE_CHAPTER_RE.search(text)
    ):
        return DocumentKind.STATUTE

    heading_blob = "\n".join(headings or [])
    has_structure = bool(title_text or heading_blob)

    if has_structure:
        title_privacy = bool(PRIVACY_TITLE_RE.search(title_text))
        title_terms = bool(TERMS_TITLE_RE.search(title_text))
        heading_privacy = bool(PRIVACY_HEADING_RE.search(heading_blob)) or bool(
            PRIVACY_TITLE_RE.search(heading_blob)
        )
        heading_terms = bool(TERMS_HEADING_RE.search(heading_blob))

        if (title_privacy or heading_privacy) and (title_terms or heading_terms):
            return DocumentKind.COMBINED
        if title_privacy or heading_privacy:
            return DocumentKind.PRIVACY_POLICY
        if title_terms or heading_terms:
            return DocumentKind.TERMS

    # Fallback for short or heading-less text snippets.
    lower = text.lower()
    has_privacy = any(term in lower for term in PRIVACY_BODY_TERMS)
    has_terms = any(term in lower for term in TERMS_BODY_TERMS)
    if has_privacy and has_terms:
        return DocumentKind.COMBINED
    if has_privacy:
        return DocumentKind.PRIVACY_POLICY
    if has_terms:
        return DocumentKind.TERMS
    return DocumentKind.UNKNOWN


def build_structure(document: IngestedDocument) -> StructuredDocument:
    """Build a nested ``SectionNode`` tree and per-block breadcrumbs."""
    blocks = document.blocks
    warnings: list[str] = []
    heading_blocks = [block for block in blocks if block.is_heading]
    heading_titles = [_clean_heading_title(block.text) for block in heading_blocks]

    roots: list[SectionNode] = []
    block_paths: dict[int, tuple[str, ...]] = {}

    if not heading_blocks:
        if blocks:
            root_title = (document.title or "Document").strip() or "Document"
            root = SectionNode(
                node_id="sec-0",
                level=1,
                title=root_title,
                path=(root_title,),
                start=blocks[0].start,
                end=blocks[-1].end,
            )
            roots.append(root)
            for index in range(len(blocks)):
                block_paths[index] = root.path
        warnings.append("No section headings detected; using flat document structure.")
    else:
        stack: list[SectionNode] = []
        counter = 0

        for index, block in enumerate(blocks):
            if block.is_heading:
                level = block.heading_level if block.heading_level is not None else 2
                title = _clean_heading_title(block.text) or (block.section or "Untitled")

                while stack and stack[-1].level >= level:
                    stack.pop()

                path = (*(stack[-1].path if stack else ()), title)
                node = SectionNode(
                    node_id=f"sec-{counter}",
                    level=level,
                    title=title,
                    path=path,
                    start=block.start,
                    end=block.end,
                )
                counter += 1

                if stack:
                    stack[-1].children.append(node)
                    for ancestor in stack:
                        ancestor.end = max(ancestor.end, block.end)
                else:
                    roots.append(node)

                stack.append(node)
                block_paths[index] = path
            else:
                if stack:
                    block_paths[index] = stack[-1].path
                    for ancestor in stack:
                        ancestor.end = max(ancestor.end, block.end)
                else:
                    fallback = block.section or document.title or "Document"
                    block_paths[index] = (fallback,)

    kind = classify_document(
        document.text,
        title=document.title,
        headings=heading_titles,
    )
    return StructuredDocument(
        document=document,
        document_kind=kind,
        sections=roots,
        block_paths=block_paths,
        warnings=warnings,
    )
