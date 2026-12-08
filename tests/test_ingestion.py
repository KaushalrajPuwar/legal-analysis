from __future__ import annotations

import pymupdf
import pytest
from fastapi import HTTPException

from app.clauses import split_atomic_units
from app.domain import BlockKind
from app.ingestion import (
    BLOCK_SEPARATOR,
    _fragments_from_bs4,
    _pack,
    extract_html,
    ingest_pdf_bytes,
    ingest_plain_text,
)
from app.structure import build_structure

SAMPLE_HTML = b"""<!doctype html>
<html><head><title>Acme Privacy Policy</title>
<meta property="og:site_name" content="Acme Ltd"></head>
<body><main>
<h1>Acme Privacy Policy</h1>
<p>Last updated on July 25, 2025.</p>
<p>We collect your name and email address when you create an account.</p>
<h2>Information We Collect</h2>
<p>We collect device information such as your browser type and IP address.</p>
<h2>Data Retention</h2>
<p>We retain account information for 24 months after you close your account.</p>
</main></body></html>"""


def test_html_blocks_map_back_to_canonical_text() -> None:
    text, title, publisher, blocks, effective_date = extract_html(
        SAMPLE_HTML, "https://acme.example/privacy"
    )

    assert title == "Acme Privacy Policy"
    assert publisher == "Acme Ltd"
    assert effective_date == "July 25, 2025"
    assert blocks
    assert BLOCK_SEPARATOR in text
    for block in blocks:
        assert text[block.start : block.end] == block.text


def test_html_sections_are_preserved() -> None:
    _, _, _, blocks, _ = extract_html(SAMPLE_HTML, "https://acme.example/privacy")
    sections = {block.section for block in blocks}

    assert "Information We Collect" in sections
    assert "Data Retention" in sections


def test_html_headings_are_flagged() -> None:
    _, _, _, blocks, _ = extract_html(SAMPLE_HTML, "https://acme.example/privacy")

    assert any(block.is_heading and block.block_kind is BlockKind.HEADING for block in blocks)
    assert not all(block.is_heading for block in blocks)


def test_html_strips_navigation_sidebar_and_cookie_chrome() -> None:
    messy_html = b"""<!doctype html>
    <html><head><title>Nimbus Privacy</title></head>
    <body>
      <header><nav><a href="/">Home</a><a href="/pricing">Pricing</a></nav></header>
      <div class="cookie-banner" role="dialog">We use cookies on this banner. Accept all.</div>
      <aside>Related links and promotional sidebar noise.</aside>
      <main>
        <h1>Nimbus Privacy Policy</h1>
        <p>Effective Date: 15 March 2026</p>
        <p>This policy explains how Nimbus collects, uses, and shares personal data when you use our mobile app.</p>
        <h2>Data We Collect</h2>
        <ul>
          <li><p>Your name, email address, and phone number.</p></li>
          <li><p>Precise GPS location data while delivery tracking is active.</p></li>
        </ul>
        <h2>Retention</h2>
        <p>We retain your account information for 24 months after you close your account.</p>
      </main>
      <footer>Copyright 2026 Nimbus Technologies.</footer>
    </body></html>"""

    text, _, _, blocks, effective_date = extract_html(messy_html, "https://nimbus.example/privacy")

    assert effective_date == "15 March 2026"
    assert "Accept all" not in text
    assert "promotional sidebar noise" not in text
    assert text.count("Your name, email address, and phone number.") == 1
    assert any(b.block_kind is BlockKind.LIST_ITEM for b in blocks)
    for block in blocks:
        assert text[block.start : block.end] == block.text


def test_bs4_fallback_deduplicates_nested_lists_and_handles_definitions() -> None:
    html = b"""<!doctype html>
    <html><body><main>
      <h5>Key Definitions</h5>
      <dl>
        <dt>Personal Data</dt>
        <dd><p>Any data about an identifiable individual.</p></dd>
      </dl>
      <ul>
        <li><p>We collect your email address.</p></li>
        <li>Parent item
          <ul>
            <li>Nested child item</li>
          </ul>
        </li>
      </ul>
      <table>
        <tr><th>Category</th><th>Retention</th></tr>
        <tr><td><p>Account logs</p></td><td>12 months</td></tr>
      </table>
    </main></body></html>"""

    fragments = _fragments_from_bs4(html)
    text, blocks = _pack(fragments)

    assert text.count("We collect your email address.") == 1
    assert text.count("Any data about an identifiable individual.") == 1
    assert text.count("Account logs") == 1
    assert text.count("Nested child item") == 1
    kinds = {block.block_kind for block in blocks}
    assert {
        BlockKind.HEADING,
        BlockKind.DEFINITION,
        BlockKind.LIST_ITEM,
        BlockKind.TABLE_CELL,
    } <= kinds
    for block in blocks:
        assert text[block.start : block.end] == block.text


def test_unpunctuated_bullets_do_not_merge_into_one_sentence() -> None:
    doc = ingest_plain_text(
        "# Privacy Policy\n\n"
        "- We collect your personal information\n"
        "- We share personal data with advertising partners\n"
    )

    units = [u.text for group in split_atomic_units(build_structure(doc)) for u in group]
    assert "We collect your personal information" in units
    assert "We share personal data with advertising partners" in units
    assert all("\n\n" not in unit for unit in units)


def test_html_detects_javascript_spa_shell() -> None:
    spa = b"""<!doctype html>
    <html><head><title>App Privacy</title></head>
    <body><div id="root"></div><script src="/static/main.js"></script></body></html>"""

    with pytest.raises(HTTPException) as error:
        extract_html(spa, "https://spa.example/privacy")

    assert error.value.status_code == 422
    assert "JavaScript" in str(error.value.detail)
    assert "/v1/analyses/text" in str(error.value.detail)


def test_pdf_ingest_preserves_pages(sample_pdf_bytes: bytes) -> None:
    document = ingest_pdf_bytes(sample_pdf_bytes, "policy.pdf")

    assert document.source_type == "pdf_upload"
    assert document.page_count == 1
    assert document.blocks
    assert all(block.page == 1 for block in document.blocks)
    assert "third party advertising partners" in document.text
    for block in document.blocks:
        assert document.text[block.start : block.end] == block.text


def test_pdf_carries_section_across_pages_and_strips_repeating_chrome() -> None:
    pdf = pymupdf.open()
    page_contents = [
        [
            ("Acme Privacy Policy - Confidential", 9),
            ("Data Sharing", 16),
            ("Effective Date: August 1, 2025.", 10),
            ("We share personal data with third party payment providers.", 10),
            ("- Payment card numbers are encrypted in transit.", 10),
            ("Page 1 of 4", 9),
        ],
        [
            ("Acme Privacy Policy - Confidential", 9),
            ("We also share device identifiers with analytics partners across pages.", 10),
            ("Page 2 of 4", 9),
        ],
        [
            ("Acme Privacy Policy - Confidential", 9),
            ("Data Retention", 16),
            ("We retain account information for 24 months after closure.", 10),
            ("Page 3 of 4", 9),
        ],
        [
            ("Acme Privacy Policy - Confidential", 9),
            ("You can delete your personal data at any time.", 10),
            ("Page 4 of 4", 9),
        ],
    ]
    for entries in page_contents:
        page = pdf.new_page()
        y = 50
        for line, size in entries:
            page.insert_text((64, y), line, fontsize=size)
            y += 24
    content = pdf.tobytes()
    pdf.close()

    document = ingest_pdf_bytes(content, "multi.pdf")

    assert document.page_count == 4
    assert document.effective_date == "August 1, 2025"
    assert "Acme Privacy Policy - Confidential" not in document.text
    assert "Page 2 of 4" not in document.text

    page2_blocks = [b for b in document.blocks if b.page == 2]
    assert page2_blocks
    assert all(b.section == "Data Sharing" for b in page2_blocks)

    page4_blocks = [b for b in document.blocks if b.page == 4]
    assert page4_blocks
    assert all(b.section == "Data Retention" for b in page4_blocks)

    assert any(b.block_kind is BlockKind.LIST_ITEM for b in document.blocks)
    for block in document.blocks:
        assert document.text[block.start : block.end] == block.text


def test_pdf_ingest_rejects_non_pdf() -> None:
    with pytest.raises(HTTPException) as error:
        ingest_pdf_bytes(b"not a pdf", "policy.pdf")

    assert error.value.status_code == 415


def test_pdf_ingest_rejects_empty_text() -> None:
    document = pymupdf.open()
    document.new_page()
    content = document.tobytes()
    document.close()

    with pytest.raises(HTTPException) as error:
        ingest_pdf_bytes(content, "blank.pdf")

    assert error.value.status_code == 422
    assert "OCR" in str(error.value.detail)


def test_plain_text_ingestion_cleans_zero_width_and_preserves_kinds() -> None:
    raw = (
        "# Acme Privacy Policy \u200b\n\n"
        "Last updated: July 25, 2025.\n\n"
        "## Collection\u200b\n\n"
        "We collect your email address.\n\n"
        "- Precise GPS location data\n"
        "- Payment details\n"
    )
    doc = ingest_plain_text(raw, title="Acme Policy", publisher="Acme Ltd")

    assert doc.source_type == "text_input"
    assert doc.title == "Acme Policy"
    assert doc.publisher == "Acme Ltd"
    assert doc.effective_date == "July 25, 2025"
    assert "\u200b" not in doc.text
    assert any(b.block_kind is BlockKind.HEADING and b.text == "Collection" for b in doc.blocks)
    assert sum(1 for b in doc.blocks if b.block_kind is BlockKind.LIST_ITEM) == 2
    for block in doc.blocks:
        assert doc.text[block.start : block.end] == block.text


def test_plain_text_rejects_empty_and_oversize(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(HTTPException) as empty_err:
        ingest_plain_text("   \n\n  ")
    assert empty_err.value.status_code == 422

    monkeypatch.setattr("app.ingestion.MAX_DOCUMENT_BYTES", 32)
    with pytest.raises(HTTPException) as size_err:
        ingest_plain_text("a" * 64)
    assert size_err.value.status_code == 413
