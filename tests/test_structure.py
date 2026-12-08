from __future__ import annotations

import pymupdf

from app.clauses import extract_clauses
from app.corpus import load_document
from app.decision import StubDecisionClient
from app.domain import DocumentKind
from app.ingestion import ingest_pdf_bytes, ingest_plain_text
from app.service import analyse_document
from app.structure import build_structure, classify_document


def test_classify_all_corpus_documents_accurately() -> None:
    assert build_structure(load_document("google-privacy")).document_kind is DocumentKind.PRIVACY_POLICY
    assert build_structure(load_document("zomato-privacy")).document_kind is DocumentKind.PRIVACY_POLICY
    assert build_structure(load_document("tiktok-privacy")).document_kind is DocumentKind.PRIVACY_POLICY
    assert build_structure(load_document("dpdp-act-2023")).document_kind is DocumentKind.STATUTE


def test_passing_terms_mention_does_not_turn_privacy_policy_into_combined() -> None:
    text = (
        "# Acme Privacy Policy\n\n"
        "## Information We Collect\n\n"
        "We collect personal information to provide our service and enforce our Terms of Service.\n"
    )
    doc = ingest_plain_text(text, title="Acme Privacy Policy")
    structured = build_structure(doc)

    assert structured.document_kind is DocumentKind.PRIVACY_POLICY


def test_combined_and_terms_documents_classify_accurately() -> None:
    combined = ingest_plain_text(
        "# Terms of Service and Privacy Policy\n\n"
        "## Information We Collect\n\nWe collect personal data.\n\n"
        "## Limitation of Liability\n\nOur liability is capped.\n",
        title="Terms of Service and Privacy Policy",
    )
    terms = ingest_plain_text(
        "# Acme Terms of Service\n\n"
        "## Governing Law\n\nThese terms are governed by Indian law.\n",
        title="Acme Terms of Service",
    )

    assert build_structure(combined).document_kind is DocumentKind.COMBINED
    assert build_structure(terms).document_kind is DocumentKind.TERMS
    assert classify_document("Be it enacted by Parliament in the Seventy-fourth Year...") is DocumentKind.STATUTE


def test_stack_tree_builds_nested_section_paths_and_handles_skipped_levels() -> None:
    raw = (
        "## Intro Before H1\n\n"
        "Opening note about this policy.\n\n"
        "# Information We Collect\n\n"
        "Overview paragraph describing data practices.\n\n"
        "### Device Information\n\n"
        "We collect device information including IP address.\n\n"
        "## Sharing\n\n"
        "We share personal data with service providers.\n"
    )
    doc = ingest_plain_text(raw, title="Nested Policy")
    structured = build_structure(doc)

    assert [node.title for node in structured.sections] == [
        "Intro Before H1",
        "Information We Collect",
    ]
    collect_node = structured.sections[1]
    assert [child.title for child in collect_node.children] == ["Device Information", "Sharing"]
    assert collect_node.children[0].path == ("Information We Collect", "Device Information")
    assert collect_node.end >= collect_node.children[-1].end

    clauses = extract_clauses(structured, client=StubDecisionClient())
    paths = [clause.source_span.section_path for clause in clauses]
    assert ["Information We Collect", "Device Information"] in paths
    assert ["Information We Collect", "Sharing"] in paths


def test_flat_headingless_document_degrades_gracefully_with_warning() -> None:
    doc = ingest_plain_text(
        "We collect your personal information when you sign up.\n\n"
        "We retain your account information for 12 months.",
        title="Flat Policy",
    )
    structured = build_structure(doc)

    assert len(structured.sections) == 1
    assert structured.sections[0].title == "Flat Policy"
    assert structured.warnings
    assert "No section headings detected" in structured.warnings[0]

    report = analyse_document(doc, decision_client=StubDecisionClient())
    assert any("No section headings detected" in w for w in report.metadata.warnings)
    assert report.clauses
    assert all(clause.source_span.section_path == ["Flat Policy"] for clause in report.clauses)


def test_pdf_heading_font_tiers_build_nested_tree() -> None:
    pdf = pymupdf.open()
    page = pdf.new_page()
    lines = [
        ("Privacy Policy", 18),
        ("Information We Collect", 14),
        ("We collect your personal information when you register.", 10),
        ("Sharing", 14),
        ("We share personal data with third party partners.", 10),
    ]
    y = 60
    for line, size in lines:
        page.insert_text((64, y), line, fontsize=size)
        y += 28
    content = pdf.tobytes()
    pdf.close()

    doc = ingest_pdf_bytes(content, "tiered.pdf")
    structured = build_structure(doc)

    assert len(structured.sections) == 1
    root = structured.sections[0]
    assert root.title == "Privacy Policy"
    assert [child.title for child in root.children] == ["Information We Collect", "Sharing"]
    assert root.children[1].path == ("Privacy Policy", "Sharing")


def test_real_corpus_clauses_carry_hierarchical_breadcrumbs() -> None:
    stub = StubDecisionClient()

    tiktok = load_document("tiktok-privacy")
    tiktok_clauses = extract_clauses(build_structure(tiktok), client=stub)
    tiktok_paths = [c.source_span.section_path for c in tiktok_clauses]
    assert any(
        len(path) >= 2 and path[0] == "Supplemental Terms – Jurisdiction-Specific"
        for path in tiktok_paths
    )

    google = load_document("google-privacy")
    google_clauses = extract_clauses(build_structure(google), client=stub)
    google_paths = [c.source_span.section_path for c in google_clauses]
    assert any(len(path) >= 3 for path in google_paths)


def test_dpdp_act_has_no_stray_chapter_headers_inside_sections() -> None:
    dpdp = load_document("dpdp-act-2023")
    assert not any("CHAPTER " in block.text for block in dpdp.blocks)
