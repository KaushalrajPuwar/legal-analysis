"""Document ingestion for public URLs, PDF uploads and pasted plain text.

Every ingested document is normalised into one canonical text string (blocks
separated by ``\\n\\n``) plus a list of ``DocumentBlock`` values. Each block
carries its exact character range in the canonical text, its semantic
``BlockKind`` (heading, paragraph, list item, table cell, definition) and,
where available, its page and nearest section heading.

The canonical text is the single offset space used by every downstream span.
"""

from __future__ import annotations

import hashlib
import ipaddress
import re
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit

import httpx
import pymupdf
import trafilatura
from bs4 import BeautifulSoup, Tag
from fastapi import HTTPException, UploadFile
from lxml import etree

from app.domain import BlockKind
from app.security import validate_public_http_url

MAX_DOCUMENT_BYTES = 12 * 1024 * 1024
MAX_PDF_PAGES = 250
MAX_REDIRECTS = 4
FETCH_TIMEOUT_SECONDS = 15.0
HTML_CONTENT_TYPES = {"text/html", "application/xhtml+xml"}
PDF_CONTENT_TYPE = "application/pdf"

HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
TEXT_TAGS = ["h1", "h2", "h3", "h4", "h5", "h6", "p", "li", "dt", "dd", "td", "th"]
CONTAINER_TAGS = {"li", "td", "th", "dd"}
NESTED_STRUCTURAL_TAGS = {"ul", "ol", "table", "h1", "h2", "h3", "h4", "h5", "h6"}
BOILERPLATE_TAGS = ["script", "style", "noscript", "svg", "nav", "footer", "header", "aside", "form"]
BOILERPLATE_ROLES = {"navigation", "banner", "contentinfo", "complementary", "dialog"}
COOKIE_ATTR_RE = re.compile(r"\b(?:cookie[-_ ]?(?:banner|consent|notice|modal)|onetrust|cc-banner)\b", re.I)

BOLD_FLAG = 16
HEADING_SIZE_RATIO = 1.15
MAX_HEADING_WORDS = 14
TERMINAL_PUNCTUATION = (".", ":", ";")
BLOCK_SEPARATOR = "\n\n"

ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\ufeff\u00ad]")
BULLET_RE = re.compile(r"^(?:[•▪◦‣●○■□◆◇]\s*|[-–—*]\s+|\([a-z0-9]{1,3}\)\s+|\d{1,2}[.)]\s+)")
MARKDOWN_HEADING_RE = re.compile(r"^(#{1,6})\s+(.*\S)\s*$")
PAGE_NUMBER_RE = re.compile(
    r"^(?:page\s+\d+(?:\s*(?:of|/)\s*\d+)?|\d{1,4}|[-–—]\s*\d{1,4}\s*[-–—])$",
    re.I,
)
SPA_SHELL_RE = re.compile(
    r'id=["\'](?:root|__next|app|__nuxt)["\']|enable javascript|javascript is required',
    re.I,
)

MONTH_NAMES = (
    r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|"
    r"Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
)
DATE_VALUE = (
    rf"(?:{MONTH_NAMES}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}"
    rf"|\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTH_NAMES}\.?,?\s+\d{{4}}"
    rf"|\d{{4}}-\d{{2}}-\d{{2}}"
    rf"|\d{{1,2}}[./-]\d{{1,2}}[./-]\d{{2,4}})"
)
EFFECTIVE_DATE_RE = re.compile(
    rf"(?:last\s+updated|last\s+modified|effective(?:\s+date)?|updated(?:\s+on)?)"
    rf"(?:\s+(?:on|date|from|as\s+of))?\s*[:\-–—]?\s*({DATE_VALUE})",
    re.I,
)


@dataclass(frozen=True)
class DocumentBlock:
    text: str
    start: int
    end: int
    page: int | None = None
    section: str | None = None
    is_heading: bool = False
    block_kind: BlockKind = BlockKind.PARAGRAPH
    heading_level: int | None = None


@dataclass(frozen=True)
class IngestedDocument:
    text: str
    blocks: list[DocumentBlock]
    source_type: str
    source_url: str | None
    retrieved_at: str
    title: str | None
    publisher: str | None
    content_sha256: str
    page_count: int | None
    warnings: list[str]
    effective_date: str | None = None


@dataclass(frozen=True)
class _Fragment:
    text: str
    page: int | None
    section: str | None
    block_kind: BlockKind
    heading_level: int | None = None

    @property
    def is_heading(self) -> bool:
        return self.block_kind is BlockKind.HEADING


@dataclass(frozen=True)
class _PdfLine:
    text: str
    max_size: float
    all_bold: bool
    is_bullet: bool
    y0: float
    block_index: int


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _sha256(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def clean_text(value: str) -> str:
    """Remove invisible Unicode artefacts and normalise horizontal whitespace."""
    cleaned = ZERO_WIDTH_RE.sub("", value).replace("\u00a0", " ")
    return " ".join(cleaned.split())


def extract_effective_date(text: str) -> str | None:
    """Extract an explicit Effective / Last Updated date near the top of a policy."""
    head = text[:4000]
    match = EFFECTIVE_DATE_RE.search(head)
    if not match:
        return None
    return clean_text(match.group(1)).rstrip(".,;:")


def _pack(fragments: list[_Fragment]) -> tuple[str, list[DocumentBlock]]:
    """Join fragments with ``\\n\\n`` into one canonical text with exact offsets."""
    parts: list[str] = []
    blocks: list[DocumentBlock] = []
    offset = 0
    for fragment in fragments:
        cleaned = clean_text(fragment.text)
        if not cleaned:
            continue
        if parts:
            parts.append(BLOCK_SEPARATOR)
            offset += len(BLOCK_SEPARATOR)
        start = offset
        parts.append(cleaned)
        offset += len(cleaned)
        section = clean_text(fragment.section) if fragment.section else None
        blocks.append(
            DocumentBlock(
                text=cleaned,
                start=start,
                end=offset,
                page=fragment.page,
                section=section,
                is_heading=fragment.is_heading,
                block_kind=fragment.block_kind,
                heading_level=fragment.heading_level,
            )
        )
    return "".join(parts), blocks


def _elem_text(element: etree._Element) -> str:
    return clean_text(" ".join(element.itertext()))


def _walk_trafilatura_node(
    node: etree._Element,
    fragments: list[_Fragment],
    section_ref: list[str | None],
    in_dl: bool = False,
) -> None:
    tag = node.tag if isinstance(node.tag, str) else ""
    if tag == "head":
        text = _elem_text(node)
        if text:
            rend = (node.get("rend") or "").lower()
            level = int(rend[1]) if len(rend) == 2 and rend[0] == "h" and rend[1].isdigit() else 2
            section_ref[0] = text
            fragments.append(_Fragment(text, None, text, BlockKind.HEADING, heading_level=level))
        return

    if tag in {"p", "quote"}:
        text = _elem_text(node)
        if text:
            fragments.append(_Fragment(text, None, section_ref[0], BlockKind.PARAGRAPH))
        return

    if tag == "list":
        is_dl = (node.get("rend") or "").lower() == "dl"
        for child in node:
            _walk_trafilatura_node(child, fragments, section_ref, in_dl=is_dl)
        return

    if tag == "item":
        kind = BlockKind.DEFINITION if in_dl else BlockKind.LIST_ITEM
        nested_lists = [child for child in node if child.tag == "list"]
        if not nested_lists:
            text = _elem_text(node)
            if text:
                fragments.append(_Fragment(text, None, section_ref[0], kind))
            return

        own_parts: list[str] = []
        if node.text and node.text.strip():
            own_parts.append(node.text)
        for child in node:
            if child.tag == "list":
                if own_parts:
                    own_text = clean_text(" ".join(own_parts))
                    if own_text:
                        fragments.append(_Fragment(own_text, None, section_ref[0], kind))
                    own_parts = []
                _walk_trafilatura_node(child, fragments, section_ref, in_dl=in_dl)
            else:
                own_parts.append(" ".join(child.itertext()))
            if child.tail and child.tail.strip():
                own_parts.append(child.tail)
        if own_parts:
            own_text = clean_text(" ".join(own_parts))
            if own_text:
                fragments.append(_Fragment(own_text, None, section_ref[0], kind))
        return

    if tag == "table":
        for row in node.findall(".//row"):
            for cell in row.findall("cell"):
                text = _elem_text(cell)
                if text:
                    fragments.append(_Fragment(text, None, section_ref[0], BlockKind.TABLE_CELL))
        return

    for child in node:
        _walk_trafilatura_node(child, fragments, section_ref, in_dl=in_dl)


def _fragments_from_trafilatura(decoded_html: str) -> list[_Fragment]:
    xml_text = trafilatura.extract(
        decoded_html,
        output_format="xml",
        include_tables=True,
        include_comments=False,
        favor_recall=True,
    )
    if not xml_text:
        return []
    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True, recover=True)
        root = etree.fromstring(xml_text.encode("utf-8"), parser=parser)
    except etree.XMLSyntaxError:
        return []

    main = root.find("main")
    if main is None:
        return []

    fragments: list[_Fragment] = []
    section_ref: list[str | None] = [None]
    for child in main:
        _walk_trafilatura_node(child, fragments, section_ref)
    return fragments


def _is_cookie_or_chrome(tag: Tag) -> bool:
    if not isinstance(tag, Tag) or tag.attrs is None:
        return False
    role = str(tag.get("role") or "").lower()
    if role in BOILERPLATE_ROLES:
        return True
    classes = tag.get("class") or []
    class_str = " ".join(classes) if isinstance(classes, list) else str(classes)
    attr_text = f"{tag.get('id') or ''} {class_str}"
    return bool(COOKIE_ATTR_RE.search(attr_text))


def _direct_non_block_text(node: Tag) -> str:
    """Collect text inside ``node`` excluding descendant block containers."""
    parts: list[str] = []
    for child in node.children:
        if isinstance(child, Tag):
            if child.name in NESTED_STRUCTURAL_TAGS or child.name in set(TEXT_TAGS):
                continue
            parts.append(" ".join(child.stripped_strings))
        else:
            text = str(child).strip()
            if text:
                parts.append(text)
    return clean_text(" ".join(parts))


def _block_kind_for_tag(tag_name: str) -> BlockKind:
    if tag_name in HEADING_TAGS:
        return BlockKind.HEADING
    if tag_name == "li":
        return BlockKind.LIST_ITEM
    if tag_name in {"td", "th"}:
        return BlockKind.TABLE_CELL
    if tag_name in {"dt", "dd"}:
        return BlockKind.DEFINITION
    return BlockKind.PARAGRAPH


def _fragments_from_bs4(content: bytes) -> list[_Fragment]:
    soup = BeautifulSoup(content, "html.parser")
    for node in soup(BOILERPLATE_TAGS):
        node.decompose()
    for node in list(soup.find_all(_is_cookie_or_chrome)):
        if node.parent is not None:
            node.decompose()

    main = soup.find("main") or soup.find("article") or soup.body or soup
    fragments: list[_Fragment] = []
    section: str | None = None
    visited: set[int] = set()

    for node in main.find_all(TEXT_TAGS):
        if id(node) in visited:
            continue

        kind = _block_kind_for_tag(node.name)

        if node.name in CONTAINER_TAGS:
            has_nested_structure = node.find(NESTED_STRUCTURAL_TAGS) is not None
            if has_nested_structure:
                own_text = _direct_non_block_text(node)
                if own_text:
                    fragments.append(_Fragment(own_text, None, section, kind))
                continue
            # Leaf container (e.g. <li><p>text</p></li>): emit once, skip inner block descendants.
            for descendant in node.find_all(TEXT_TAGS):
                visited.add(id(descendant))

        value = clean_text(" ".join(node.stripped_strings))
        if not value:
            continue
        heading_level = None
        if kind is BlockKind.HEADING:
            section = value
            heading_level = int(node.name[1])
        fragments.append(_Fragment(value, None, section, kind, heading_level=heading_level))

    return fragments


def _looks_like_js_shell(decoded_html: str) -> bool:
    has_script = "<script" in decoded_html.lower()
    return has_script and bool(SPA_SHELL_RE.search(decoded_html))


def extract_html(
    content: bytes, source_url: str
) -> tuple[str, str | None, str | None, list[DocumentBlock], str | None]:
    soup = BeautifulSoup(content, "html.parser")
    title = clean_text(soup.title.get_text(" ", strip=True)) if soup.title else None
    publisher = None
    if tag := soup.find("meta", attrs={"property": "og:site_name"}):
        raw_publisher = tag.get("content")
        publisher = clean_text(str(raw_publisher)) if raw_publisher else None

    decoded = content.decode("utf-8", errors="replace")
    trafilatura_fragments = _fragments_from_trafilatura(decoded)
    bs4_fragments = _fragments_from_bs4(content)

    traf_chars = sum(len(f.text) for f in trafilatura_fragments)
    bs4_chars = sum(len(f.text) for f in bs4_fragments)

    if trafilatura_fragments and (bs4_chars == 0 or traf_chars >= bs4_chars * 0.35):
        fragments = trafilatura_fragments
    else:
        fragments = bs4_fragments

    text, blocks = _pack(fragments)
    if not text.strip():
        if _looks_like_js_shell(decoded):
            raise HTTPException(
                status_code=422,
                detail=(
                    "The URL appears to be a JavaScript-rendered page with no static policy text; "
                    "upload a PDF or submit the text via POST /v1/analyses/text"
                ),
            )
        raise HTTPException(status_code=422, detail="No readable policy text was found at the URL")

    effective_date = extract_effective_date(text)
    return text, title, publisher or urlsplit(source_url).hostname, blocks, effective_date


def _normalise_chrome_line(text: str) -> str:
    return re.sub(r"\d+", "#", text.lower()).strip()


def _detect_repeating_chrome(pages_lines: list[list[_PdfLine]]) -> tuple[set[str], set[str]]:
    """Identify running headers/footers repeated across pages of a multi-page PDF."""
    page_count = len(pages_lines)
    if page_count < 3:
        return set(), set()

    threshold = max(3, (page_count + 1) // 2)
    top_counts: Counter[str] = Counter()
    bottom_counts: Counter[str] = Counter()

    for lines in pages_lines:
        if not lines:
            continue
        top_seen = {_normalise_chrome_line(line.text) for line in lines[:2]}
        bottom_seen = {_normalise_chrome_line(line.text) for line in lines[-2:]}
        for key in top_seen:
            if key:
                top_counts[key] += 1
        for key in bottom_seen:
            if key:
                bottom_counts[key] += 1

    top_chrome = {key for key, count in top_counts.items() if count >= threshold}
    bottom_chrome = {key for key, count in bottom_counts.items() if count >= threshold}
    return top_chrome, bottom_chrome


def _extract_page_tables(page: pymupdf.Page) -> list[tuple[pymupdf.Rect, list[str]]]:
    """Return detected (bbox, cell_texts) tables for a PDF page."""
    try:
        finder = page.find_tables()
    except Exception:
        return []
    tables: list[tuple[pymupdf.Rect, list[str]]] = []
    for table in getattr(finder, "tables", []) or []:
        rows = table.extract() or []
        if len(rows) < 2 or max((len(row) for row in rows), default=0) < 2:
            continue
        cells = [
            clean_text(str(cell))
            for row in rows
            for cell in row
            if cell is not None and clean_text(str(cell))
        ]
        if cells:
            tables.append((pymupdf.Rect(table.bbox), cells))
    return tables


def _point_in_any_rect(x: float, y: float, rects: list[pymupdf.Rect]) -> bool:
    point = pymupdf.Point(x, y)
    return any(rect.contains(point) for rect in rects)


def _raw_pdf_page_lines(
    page: pymupdf.Page, table_rects: list[pymupdf.Rect]
) -> tuple[list[_PdfLine], float]:
    """Extract sorted lines and median body font size from one PDF page."""
    page_dict = page.get_text("dict", sort=True)
    raw_blocks = [block for block in page_dict.get("blocks", []) if block.get("type") == 0]

    size_weights: Counter[float] = Counter()
    lines: list[_PdfLine] = []
    for block_index, block in enumerate(raw_blocks):
        bbox = block.get("bbox")
        if bbox and table_rects:
            cx = (bbox[0] + bbox[2]) / 2.0
            cy = (bbox[1] + bbox[3]) / 2.0
            if _point_in_any_rect(cx, cy, table_rects):
                continue

        for line in block.get("lines", []):
            spans = [span for span in line.get("spans", []) if clean_text(span.get("text", ""))]
            if not spans:
                continue
            for span in spans:
                span_text = clean_text(span.get("text", ""))
                rounded_size = round(float(span.get("size", 0)) * 2) / 2.0
                size_weights[rounded_size] += len(span_text)
            text = clean_text("".join(span.get("text", "") for span in spans))
            if not text:
                continue
            max_size = max(float(span.get("size", 0)) for span in spans)
            all_bold = all(bool(span.get("flags", 0) & BOLD_FLAG) for span in spans)
            is_bullet = bool(BULLET_RE.match(text))
            line_bbox = line.get("bbox") or bbox or (0.0, 0.0, 0.0, 0.0)
            lines.append(
                _PdfLine(
                    text=text,
                    max_size=max_size,
                    all_bold=all_bold,
                    is_bullet=is_bullet,
                    y0=float(line_bbox[1]),
                    block_index=block_index,
                )
            )

    body_size = size_weights.most_common(1)[0][0] if size_weights else 0.0
    return lines, body_size


def _filter_chrome(
    lines: list[_PdfLine], top_chrome: set[str], bottom_chrome: set[str]
) -> list[_PdfLine]:
    if not lines:
        return lines
    total = len(lines)
    kept: list[_PdfLine] = []
    for index, line in enumerate(lines):
        in_top = index < 2
        in_bottom = index >= total - 2
        norm = _normalise_chrome_line(line.text)
        if (in_top or in_bottom) and PAGE_NUMBER_RE.match(line.text):
            continue
        if in_top and norm in top_chrome:
            continue
        if in_bottom and norm in bottom_chrome:
            continue
        kept.append(line)
    return kept


def _pdf_heading_tiers(
    pages_lines: list[list[_PdfLine]], pages_body_sizes: list[float]
) -> list[float]:
    """Return sorted descending distinct font-size tiers for PDF headings."""
    heading_sizes: set[float] = set()
    for lines, body_size in zip(pages_lines, pages_body_sizes, strict=True):
        for line in lines:
            large = body_size > 0 and line.max_size >= body_size * HEADING_SIZE_RATIO
            short = len(line.text.split()) <= MAX_HEADING_WORDS
            if (
                short
                and not line.is_bullet
                and not line.text.endswith(TERMINAL_PUNCTUATION)
                and (large or line.all_bold)
            ):
                heading_sizes.add(round(line.max_size, 1))
    return sorted(heading_sizes, reverse=True)


def _heading_level_for_size(size: float, tiers: list[float]) -> int:
    rounded = round(size, 1)
    for index, tier in enumerate(tiers, start=1):
        if rounded >= tier - 0.1:
            return min(index, 6)
    return min(len(tiers) + 1, 6)


def _collect_pdf_page_fragments(
    lines: list[_PdfLine],
    tables: list[tuple[pymupdf.Rect, list[str]]],
    page_number: int,
    body_size: float,
    section: str | None,
    heading_tiers: list[float],
) -> tuple[list[_Fragment], str | None]:
    """Convert one filtered PDF page's lines and tables into typed fragments."""
    fragments: list[_Fragment] = []
    sorted_tables = sorted(tables, key=lambda item: item[0].y0)
    table_cursor = 0
    paragraph: list[str] = []
    paragraph_kind = BlockKind.PARAGRAPH
    current_block_index: int | None = None

    def flush_tables_before(y_limit: float) -> None:
        nonlocal table_cursor
        while table_cursor < len(sorted_tables) and sorted_tables[table_cursor][0].y0 <= y_limit:
            for cell in sorted_tables[table_cursor][1]:
                fragments.append(_Fragment(cell, page_number, section, BlockKind.TABLE_CELL))
            table_cursor += 1

    def flush_paragraph() -> None:
        nonlocal paragraph, paragraph_kind
        if paragraph:
            fragments.append(_Fragment(" ".join(paragraph), page_number, section, paragraph_kind))
            paragraph = []
            paragraph_kind = BlockKind.PARAGRAPH

    for line in lines:
        flush_tables_before(line.y0)

        large = body_size > 0 and line.max_size >= body_size * HEADING_SIZE_RATIO
        short = len(line.text.split()) <= MAX_HEADING_WORDS
        is_heading = (
            short
            and not line.is_bullet
            and not line.text.endswith(TERMINAL_PUNCTUATION)
            and (large or line.all_bold)
        )

        if is_heading:
            flush_paragraph()
            section = line.text
            level = _heading_level_for_size(line.max_size, heading_tiers)
            fragments.append(
                _Fragment(line.text, page_number, section, BlockKind.HEADING, heading_level=level)
            )
            current_block_index = line.block_index
            continue

        if line.is_bullet:
            flush_paragraph()
            paragraph = [BULLET_RE.sub("", line.text).strip() or line.text]
            paragraph_kind = BlockKind.LIST_ITEM
            current_block_index = line.block_index
            continue

        if current_block_index is not None and line.block_index != current_block_index:
            flush_paragraph()

        paragraph.append(line.text)
        current_block_index = line.block_index

    flush_paragraph()
    flush_tables_before(float("inf"))
    return fragments, section


def _extract_pdf(content: bytes) -> tuple[str, list[DocumentBlock], int, list[str], str | None]:
    try:
        document = pymupdf.open(stream=content, filetype="pdf")
    except (pymupdf.FileDataError, pymupdf.EmptyFileError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="The file is not a readable PDF") from exc

    try:
        page_count = document.page_count
        if page_count > MAX_PDF_PAGES:
            raise HTTPException(status_code=413, detail=f"PDF exceeds the {MAX_PDF_PAGES}-page limit")

        pages_tables: list[list[tuple[pymupdf.Rect, list[str]]]] = []
        pages_lines: list[list[_PdfLine]] = []
        pages_body_sizes: list[float] = []
        warnings: list[str] = []

        for page_number, page in enumerate(document, start=1):
            tables = _extract_page_tables(page)
            table_rects = [rect for rect, _ in tables]
            lines, body_size = _raw_pdf_page_lines(page, table_rects)
            if not lines and not tables:
                warnings.append(f"Page {page_number} has no embedded text; OCR is not enabled.")
            pages_tables.append(tables)
            pages_lines.append(lines)
            pages_body_sizes.append(body_size)
    finally:
        document.close()

    top_chrome, bottom_chrome = _detect_repeating_chrome(pages_lines)
    filtered_pages = [_filter_chrome(raw_lines, top_chrome, bottom_chrome) for raw_lines in pages_lines]
    heading_tiers = _pdf_heading_tiers(filtered_pages, pages_body_sizes)

    fragments: list[_Fragment] = []
    # Carry active section across pages so multi-page sections do not reset to None.
    section: str | None = None

    for page_index, filtered_lines in enumerate(filtered_pages):
        page_fragments, section = _collect_pdf_page_fragments(
            lines=filtered_lines,
            tables=pages_tables[page_index],
            page_number=page_index + 1,
            body_size=pages_body_sizes[page_index],
            section=section,
            heading_tiers=heading_tiers,
        )
        fragments.extend(page_fragments)

    text, blocks = _pack(fragments)
    if not text.strip():
        raise HTTPException(
            status_code=422,
            detail="The PDF contains no extractable text; scanned documents require OCR",
        )
    effective_date = extract_effective_date(text)
    return text, blocks, page_count, warnings, effective_date


def _check_peer(response: httpx.Response) -> None:
    """Reject connections whose peer address is not globally routable."""
    stream = response.extensions.get("network_stream")
    if stream is None:
        return
    try:
        peer = stream.get_extra_info("server_addr")
    except (AttributeError, ValueError, TypeError):
        return
    if not peer:
        return
    try:
        address = ipaddress.ip_address(peer[0])
    except (ValueError, IndexError):
        return
    if not address.is_global:
        raise HTTPException(status_code=422, detail="URL connected to a non-public address")


def _fetch_bytes(
    url: str, transport: httpx.BaseTransport | None = None
) -> tuple[bytes, str, str]:
    """Fetch a public URL, validating every redirect target before following it."""
    headers = {"User-Agent": "LegalAnalysisPrototype/0.1 (public policy fetcher)"}
    client_options: dict[str, object] = {
        "timeout": FETCH_TIMEOUT_SECONDS,
        "follow_redirects": False,
        "headers": headers,
    }
    if transport is not None:
        client_options["transport"] = transport

    current_url = url
    try:
        with httpx.Client(**client_options) as client:
            for redirect_index in range(MAX_REDIRECTS + 1):
                validate_public_http_url(current_url)
                with client.stream("GET", current_url) as response:
                    _check_peer(response)
                    if response.is_redirect:
                        if redirect_index == MAX_REDIRECTS:
                            raise HTTPException(status_code=422, detail="URL exceeded the redirect limit")
                        location = response.headers.get("location")
                        if not location:
                            raise HTTPException(status_code=422, detail="Redirect had no destination")
                        current_url = urljoin(current_url, location)
                        continue

                    response.raise_for_status()
                    content_type = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    declared_length = response.headers.get("content-length")
                    if declared_length and declared_length.isdigit() and int(declared_length) > MAX_DOCUMENT_BYTES:
                        raise HTTPException(status_code=413, detail="URL document exceeds the 12 MB limit")

                    chunks: list[bytes] = []
                    total = 0
                    for chunk in response.iter_bytes():
                        total += len(chunk)
                        if total > MAX_DOCUMENT_BYTES:
                            raise HTTPException(status_code=413, detail="URL document exceeds the 12 MB limit")
                        chunks.append(chunk)
                    return b"".join(chunks), content_type, str(response.url)
    except HTTPException:
        raise
    except httpx.HTTPStatusError as exc:
        raise HTTPException(status_code=422, detail=f"URL returned HTTP {exc.response.status_code}") from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=422, detail=f"URL could not be fetched: {type(exc).__name__}") from exc

    raise HTTPException(status_code=422, detail="Unable to fetch URL")


def fetch_url(
    url: str, transport: httpx.BaseTransport | None = None
) -> IngestedDocument:
    content, content_type, final_url = _fetch_bytes(url, transport=transport)
    looks_like_html = b"<html" in content[:2048].lower() or b"<!doctype html" in content[:2048].lower()

    if content_type == PDF_CONTENT_TYPE or content.startswith(b"%PDF-"):
        text, blocks, page_count, warnings, effective_date = _extract_pdf(content)
        title = None
        publisher = urlsplit(final_url).hostname
    elif content_type in HTML_CONTENT_TYPES or looks_like_html:
        text, title, publisher, blocks, effective_date = extract_html(content, final_url)
        page_count = None
        warnings = []
    else:
        raise HTTPException(status_code=415, detail="URL must return HTML or PDF content")

    return IngestedDocument(
        text=text,
        blocks=blocks,
        source_type="url",
        source_url=final_url,
        retrieved_at=_now(),
        title=title,
        publisher=publisher,
        effective_date=effective_date,
        content_sha256=_sha256(content),
        page_count=page_count,
        warnings=warnings,
    )


def ingest_pdf_bytes(content: bytes, filename: str | None = None) -> IngestedDocument:
    if len(content) > MAX_DOCUMENT_BYTES:
        raise HTTPException(status_code=413, detail="PDF exceeds the 12 MB limit")
    if not content.startswith(b"%PDF-"):
        raise HTTPException(status_code=415, detail="Content is not a PDF")

    text, blocks, page_count, warnings, effective_date = _extract_pdf(content)
    return IngestedDocument(
        text=text,
        blocks=blocks,
        source_type="pdf_upload",
        source_url=None,
        retrieved_at=_now(),
        title=filename,
        publisher=None,
        effective_date=effective_date,
        content_sha256=_sha256(content),
        page_count=page_count,
        warnings=warnings,
    )


def ingest_plain_text(
    raw_text: str,
    title: str | None = None,
    publisher: str | None = None,
) -> IngestedDocument:
    """Ingest pasted policy text or Markdown into the same canonical representation."""
    encoded = raw_text.encode("utf-8")
    if len(encoded) > MAX_DOCUMENT_BYTES:
        raise HTTPException(status_code=413, detail="Text exceeds the 12 MB limit")

    normalised = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    fragments: list[_Fragment] = []
    section: str | None = None
    paragraph: list[str] = []

    def flush_paragraph() -> None:
        nonlocal paragraph
        if paragraph:
            fragments.append(_Fragment(" ".join(paragraph), None, section, BlockKind.PARAGRAPH))
            paragraph = []

    for raw_line in normalised.splitlines():
        line = clean_text(raw_line)
        if not line:
            flush_paragraph()
            continue

        heading_match = MARKDOWN_HEADING_RE.match(line)
        if heading_match:
            flush_paragraph()
            heading_text = clean_text(heading_match.group(2))
            if heading_text:
                section = heading_text
                fragments.append(
                    _Fragment(
                        heading_text,
                        None,
                        section,
                        BlockKind.HEADING,
                        heading_level=len(heading_match.group(1)),
                    )
                )
            continue

        if BULLET_RE.match(line):
            flush_paragraph()
            item_text = clean_text(BULLET_RE.sub("", line))
            if item_text:
                fragments.append(_Fragment(item_text, None, section, BlockKind.LIST_ITEM))
            continue

        paragraph.append(line)

    flush_paragraph()
    text, blocks = _pack(fragments)
    if not text.strip():
        raise HTTPException(status_code=422, detail="Submitted text contains no readable policy content")

    return IngestedDocument(
        text=text,
        blocks=blocks,
        source_type="text_input",
        source_url=None,
        retrieved_at=_now(),
        title=clean_text(title) if title else None,
        publisher=clean_text(publisher) if publisher else None,
        effective_date=extract_effective_date(text),
        content_sha256=_sha256(encoded),
        page_count=None,
        warnings=[],
    )


async def read_pdf_upload(upload: UploadFile) -> IngestedDocument:
    if upload.content_type not in {PDF_CONTENT_TYPE, "application/octet-stream"}:
        raise HTTPException(status_code=415, detail="Upload must be a PDF")
    content = await upload.read(MAX_DOCUMENT_BYTES + 1)
    return ingest_pdf_bytes(content, upload.filename)
