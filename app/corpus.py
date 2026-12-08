"""Load documents from the curated corpus into the analysis pipeline.

The corpus stores one canonical text per source plus a structural index whose
nodes carry character offsets into that text. This module turns a corpus entry
into the same ``IngestedDocument`` the live ingestion path produces, so the
structure, clause, statutory mapping, and reporting stages do not care where a
document came from.

Paragraphs inside each indexed section are emitted as individual
``DocumentBlock`` values with exact offsets into ``content.md``, matching the
block granularity of live URL and PDF ingestion.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from fastapi import HTTPException

from app.domain import BlockKind
from app.ingestion import DocumentBlock, IngestedDocument, extract_effective_date

DEFAULT_CORPUS_ROOT = Path(__file__).resolve().parents[1] / "corpus"
PARAGRAPH_SPLIT_RE = re.compile(r"\n\n+")
TOC_HEADING_RE = re.compile(r"^#{1,6}\s+(?:contents|table of contents)\s*$", re.IGNORECASE)


@dataclass(frozen=True)
class CorpusEntry:
    slug: str
    kind: str
    title: str
    publisher: str
    source_url: str
    text_path: Path
    structure_path: Path
    metadata_path: Path


def _load_metadata(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def list_entries(root: Path = DEFAULT_CORPUS_ROOT) -> list[CorpusEntry]:
    """Return every source in the corpus manifest, in manifest order."""
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        raise HTTPException(status_code=500, detail="Corpus manifest is missing")

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    entries: list[CorpusEntry] = []
    for item in manifest.get("sources", []):
        slug = item["slug"]
        kind = item["kind"]
        directory = root / kind / slug
        entries.append(
            CorpusEntry(
                slug=slug,
                kind=kind,
                title=item["title"],
                publisher=item["publisher"],
                source_url=item["source_url"],
                text_path=directory / "text" / "content.md",
                structure_path=directory / "structure" / "index.json",
                metadata_path=directory / "metadata.json",
            )
        )
    return entries


def get_entry(slug: str, root: Path = DEFAULT_CORPUS_ROOT) -> CorpusEntry:
    for entry in list_entries(root):
        if entry.slug == slug:
            return entry
    raise HTTPException(status_code=404, detail=f"Unknown corpus source: {slug}")


def _flatten_structure(structure: dict) -> list[dict]:
    """Return leaf-level nodes in document order, with their heading path."""
    flat: list[dict] = []

    def walk(nodes: list[dict], path: list[str]) -> None:
        for node in nodes:
            title = node.get("title") or ""
            current_path = [*path, title] if title else path
            children = node.get("children") or []
            if children:
                walk(children, current_path)
            else:
                flat.append({**node, "path": current_path})

    if "chapters" in structure:
        walk(structure["chapters"], [])
    else:
        walk(structure.get("headings", []), [])
    return flat


def _heading_level_from_node(node: dict, first_line: str) -> int:
    kind = str(node.get("kind") or "").lower()
    if len(kind) == 2 and kind[0] == "h" and kind[1].isdigit():
        return int(kind[1])
    if kind == "chapter":
        return 1
    if kind == "section":
        return 2
    stripped = first_line.lstrip()
    if stripped.startswith("#"):
        return min(len(stripped) - len(stripped.lstrip("#")), 6)
    return 2
def _append_paragraph_blocks(
    blocks: list[DocumentBlock],
    text: str,
    region_start: int,
    region_end: int,
    section: str | None,
) -> None:
    """Split a text slice on blank lines into exact-offset paragraph blocks."""
    cursor = region_start
    in_toc = False
    while cursor < region_end:
        match = PARAGRAPH_SPLIT_RE.search(text, cursor, region_end)
        chunk_end = match.start() if match else region_end
        raw_chunk = text[cursor:chunk_end]
        stripped = raw_chunk.strip()
        if stripped:
            if TOC_HEADING_RE.match(stripped):
                in_toc = True
            elif in_toc and len(stripped) < 90 and not any(p in stripped for p in (".", "!", "?")):
                pass
            else:
                in_toc = False
                is_heading = stripped.lstrip().startswith("#")
                heading_level = (
                    min(len(stripped) - len(stripped.lstrip("#")), 6) if is_heading else None
                )
                leading = len(raw_chunk) - len(raw_chunk.lstrip())
                start = cursor + leading
                end = start + len(stripped)
                blocks.append(
                    DocumentBlock(
                        text=stripped,
                        start=start,
                        end=end,
                        section=section,
                        is_heading=is_heading,
                        block_kind=BlockKind.HEADING if is_heading else BlockKind.PARAGRAPH,
                        heading_level=heading_level,
                    )
                )
        if match is None:
            break
        cursor = match.end()


def _append_intro_blocks(
    blocks: list[DocumentBlock],
    text: str,
    first_node_start: int,
    title: str,
) -> None:
    """Capture substantive pre-heading policy intro paragraphs while skipping nav chrome."""
    if first_node_start <= 0:
        return
    cursor = 0
    while cursor < first_node_start:
        match = PARAGRAPH_SPLIT_RE.search(text, cursor, first_node_start)
        chunk_end = match.start() if match else first_node_start
        raw_chunk = text[cursor:chunk_end]
        stripped = raw_chunk.strip()
        # Keep genuine prose sentences (containing sentence punctuation) and skip
        # heading-only chrome or navigation link bars.
        if (
            stripped
            and not stripped.lstrip().startswith("#")
            and len(stripped) >= 40
            and any(punct in stripped for punct in (".", "!", "?"))
        ):
            leading = len(raw_chunk) - len(raw_chunk.lstrip())
            start = cursor + leading
            end = start + len(stripped)
            blocks.append(
                DocumentBlock(
                    text=stripped,
                    start=start,
                    end=end,
                    section=title,
                    is_heading=False,
                    block_kind=BlockKind.PARAGRAPH,
                )
            )
        if match is None:
            break
        cursor = match.end()


def load_document(slug: str, root: Path = DEFAULT_CORPUS_ROOT) -> IngestedDocument:
    """Build an ``IngestedDocument`` from a corpus entry."""
    entry = get_entry(slug, root)
    if not entry.text_path.is_file():
        raise HTTPException(status_code=500, detail=f"Corpus text is missing for {slug}")

    text = entry.text_path.read_text(encoding="utf-8")
    structure = json.loads(entry.structure_path.read_text(encoding="utf-8"))
    metadata = _load_metadata(entry.metadata_path) if entry.metadata_path.is_file() else {}

    leaf_nodes = _flatten_structure(structure)
    blocks: list[DocumentBlock] = []

    if entry.kind == "policies" and leaf_nodes:
        _append_intro_blocks(blocks, text, leaf_nodes[0]["start"], entry.title)

    for node in leaf_nodes:
        start, end = node["start"], node["end"]
        raw = text[start:end]
        if not raw.strip():
            continue

        path = node.get("path") or []
        section = path[-1] if path else None
        first_line, _, _ = raw.partition("\n")

        if first_line.lstrip().startswith("#") or node.get("kind") in {
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "chapter",
        }:
            heading_body = first_line.strip()
            if heading_body:
                leading = len(raw) - len(raw.lstrip())
                blocks.append(
                    DocumentBlock(
                        text=heading_body,
                        start=start + leading,
                        end=start + leading + len(heading_body),
                        section=section,
                        is_heading=True,
                        block_kind=BlockKind.HEADING,
                        heading_level=_heading_level_from_node(node, first_line),
                    )
                )
            body_start = start + len(first_line) + (1 if "\n" in raw else 0)
        else:
            body_start = start

        if body_start < end:
            _append_paragraph_blocks(blocks, text, body_start, end, section)

    warnings: list[str] = []
    scope_note = metadata.get("scope_note")
    if isinstance(scope_note, str) and scope_note.strip():
        warnings.append(scope_note.strip())

    return IngestedDocument(
        text=text,
        blocks=blocks,
        source_type=f"corpus_{entry.kind}",
        source_url=entry.source_url,
        retrieved_at=metadata.get("retrieved_at", ""),
        title=entry.title,
        publisher=entry.publisher,
        effective_date=extract_effective_date(text),
        content_sha256=(metadata.get("files") or {}).get("text_sha256", ""),
        page_count=None,
        warnings=warnings,
    )
