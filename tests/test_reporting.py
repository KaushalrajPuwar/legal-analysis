from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.cli import main as cli_main
from app.corpus import load_document
from app.decision import DecisionAnswer, DecisionQuestion, StubDecisionClient
from app.domain import (
    ClauseScope,
    ClauseStatuteLink,
    LeafCoverageStatus,
    PolicyClause,
    SectionRollupStatus,
    SourceSpan,
    StatuteLeafAssessment,
)
from app.main import create_app
from app.reporting import build_report_rollup, format_inr, render_markdown_report
from app.statute import get_dpdp_tree
from app.store import AnalysisStore


def _make_clause(clause_id: str, quote: str, section: str = "Privacy") -> PolicyClause:
    return PolicyClause(
        clause_id=clause_id,
        source_span=SourceSpan(
            section=section,
            section_path=["Policy", section],
            page=None,
            start=0,
            end=len(quote),
            quote=quote,
        ),
        unit_count=1,
        merge_confidences=[],
        scope=ClauseScope.APPLICABLE,
        scope_confidence=0.85,
        extraction_method="kev_clauses_v1",
        legal_mapping_status="mapped",
    )


def _assessment_from_tree(
    node_id: str,
    status: LeafCoverageStatus,
    *,
    confidence: float | None = None,
    clause_ids: list[str] | None = None,
) -> StatuteLeafAssessment:
    tree = get_dpdp_tree()
    node = tree.get_node(node_id)
    assert node is not None
    penalty = node.schedule_penalty
    sec_title = (
        node.tree_path[1].split(": ", 1)[1]
        if len(node.tree_path) > 1 and ": " in node.tree_path[1]
        else None
    )
    return StatuteLeafAssessment(
        node_id=node.node_id,
        citation=node.citation,
        section_title=sec_title,
        tree_path=list(node.tree_path),
        obligation_kind=node.obligation_kind.value,
        status=status,
        status_confidence=confidence,
        matched_clause_ids=clause_ids or [],
        depends_on_rules=node.depends_on_rules,
        rule_authority_ids=list(node.rule_authority_ids),
        max_penalty_inr=penalty.max_penalty_inr if penalty else None,
        penalty_citation=penalty.citation if penalty else None,
        is_residual_penalty=penalty.is_residual if penalty else False,
    )


def test_format_inr() -> None:
    assert format_inr(2_500_000_000) == "INR 250 crore"
    assert format_inr(500_000_000) == "INR 50 crore"
    assert format_inr(10_000) == "INR 10,000"
    assert format_inr(None) == "Not specified"


def test_rollup_polarity_separation_section_precedence_and_priority_ranking() -> None:
    tree = get_dpdp_tree()
    c_age = _make_clause("clause-001", "Our service is not directed at children under 13.", "Children")
    c_sec = _make_clause("clause-002", "We use encryption to protect personal data.", "Security")
    c_vol = _make_clause("clause-003", "We process data you voluntarily provide.", "Use")
    c_nom = _make_clause("clause-004", "Contact us regarding account succession.", "Rights")
    c_law = _make_clause("clause-005", "We only process personal data for lawful purposes with consent.", "Basis")

    overrides: dict[str, tuple[LeafCoverageStatus, float | None, list[str]]] = {
        "dpdp:s4(1)": (LeafCoverageStatus.ADDRESSED, 0.85, ["clause-005"]),
        "dpdp:s7(a)": (LeafCoverageStatus.ADDRESSED, 0.78, ["clause-003"]),
        "dpdp:s8(5)": (LeafCoverageStatus.ADDRESSED, 0.81, ["clause-002"]),
        "dpdp:s9(1)": (LeafCoverageStatus.POTENTIAL_CONFLICT, 0.77, ["clause-001"]),
        "dpdp:s9(2)": (LeafCoverageStatus.ADDRESSED, 0.72, ["clause-001"]),
        "dpdp:s9(3)": (LeafCoverageStatus.ADDRESSED, 0.70, ["clause-001"]),
        "dpdp:s14(1)": (LeafCoverageStatus.UNCLEAR_ABSTAIN, 0.31, ["clause-004"]),
    }

    assessments = []
    links = []
    for leaf in tree.mappable_leaves():
        if leaf.node_id in overrides:
            st, conf, cids = overrides[leaf.node_id]
            assessments.append(_assessment_from_tree(leaf.node_id, st, confidence=conf, clause_ids=cids))
            for cid in cids:
                links.append(
                    ClauseStatuteLink(
                        clause_id=cid,
                        statute_node_id=leaf.node_id,
                        statute_citation=leaf.citation,
                        section_confidence=0.80,
                        leaf_confidence=0.75,
                        verified_confidence=0.82,
                    )
                )
        else:
            assessments.append(_assessment_from_tree(leaf.node_id, LeafCoverageStatus.NOT_FOUND))

    rollup = build_report_rollup([c_age, c_sec, c_vol, c_nom, c_law], links, assessments, tree)
    assert rollup is not None

    # Polarity separation sums to exact 62 leaves without mixing mandatory & permissive.
    assert rollup.mandatory.total == 30
    assert rollup.conditional_sdf.total == 3
    assert rollup.permissive_or_exemption.total == 24
    assert rollup.user_duty.total == 5
    assert rollup.mandatory.potential_conflict == 1
    assert rollup.mandatory.addressed == 4
    assert rollup.mandatory.unclear_abstain == 1
    assert rollup.mandatory.not_found_in_document == 24
    assert rollup.permissive_or_exemption.addressed == 1

    sections = {sec.section_id: sec for ch in rollup.chapters for sec in ch.sections}
    assert [ch.chapter_id for ch in rollup.chapters] == ["dpdp:ch2", "dpdp:ch3", "dpdp:ch4"]

    # Section precedence rules:
    assert sections["dpdp:s4"].status is SectionRollupStatus.ADDRESSED
    assert sections["dpdp:s8"].status is SectionRollupStatus.PARTIALLY_ADDRESSED
    assert sections["dpdp:s8"].max_penalty_inr == 2_500_000_000
    assert sections["dpdp:s9"].status is SectionRollupStatus.POTENTIAL_CONFLICT
    assert sections["dpdp:s14"].status is SectionRollupStatus.UNCLEAR_ABSTAIN
    assert sections["dpdp:s11"].status is SectionRollupStatus.NOT_FOUND
    # Permissive sections report REFERENCED vs NOT_REFERENCED (never mandatory gap).
    assert sections["dpdp:s7"].status is SectionRollupStatus.REFERENCED
    assert sections["dpdp:s7"].is_mandatory_section is False
    assert sections["dpdp:s17"].status is SectionRollupStatus.NOT_REFERENCED

    # Hydrated evidence carries full verbatim policy quote.
    s9_1_item = next(lf for lf in sections["dpdp:s9"].leaves if lf.node_id == "dpdp:s9(1)")
    assert s9_1_item.matched_clauses[0].quote == c_age.source_span.quote
    assert s9_1_item.matched_clauses[0].verified_confidence == 0.82

    # Priority highlights: potential_conflict FIRST, then highest-penalty mandatory NOT_FOUND,
    # then mandatory needs_review — NEVER permissive/SDF/user_duty NOT_FOUND!
    hl = rollup.review_highlights
    assert hl[0].node_id == "dpdp:s9(1)"
    assert hl[0].category == "potential_conflict"
    assert hl[1].node_id == "dpdp:s8(6)"  # INR 200 Cr mandatory NOT_FOUND (since 8(5) was addressed)
    assert hl[1].category == "mandatory_not_found"
    assert hl[-1].node_id == "dpdp:s14(1)"
    assert hl[-1].category == "mandatory_needs_review"
    highlight_ids = {item.node_id for item in hl}
    assert "dpdp:s10(2)(a)" not in highlight_ids
    assert "dpdp:s7(h)" not in highlight_ids
    assert "dpdp:s15(a)" not in highlight_ids


def test_markdown_api_endpoint_cli_format_and_zero_verdict_language(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def handler(state: str, qid: str, question: DecisionQuestion) -> DecisionAnswer:
        if qid.startswith("b_"):
            return DecisionAnswer(type="noul", noul=0.2)
        if qid == "scope":
            return DecisionAnswer(type="choice", choice="applicable_disclosure", confidence=0.9)
        if qid == "sec_8" and "encryption" in state:
            return DecisionAnswer(type="noul", noul=0.85)
        if qid == "leaf_dpdp:s8(5)":
            return DecisionAnswer(type="noul", noul=0.82)
        if qid.startswith(("sec_", "leaf_")):
            return DecisionAnswer(type="noul", noul=0.10)
        if qid.startswith("verify_"):
            return DecisionAnswer(type="noul", noul=0.88)
        if qid == "assessment":
            return DecisionAnswer(type="choice", choice="addressed", confidence=0.84)
        raise AssertionError(f"Unexpected question {qid}")

    client_stub = StubDecisionClient(handler=handler)
    app = create_app(store=AnalysisStore(tmp_path / "rep.sqlite3"), decision_client=client_stub)

    with TestClient(app) as client:
        created = client.post(
            "/v1/analyses/text",
            json={
                "title": "Acme Privacy Notice",
                "publisher": "Acme India Pvt Ltd",
                "text": (
                    "# Acme Privacy Notice\n\n"
                    "## Security\n\n"
                    "We use strong encryption and security safeguards to protect personal data."
                ),
            },
        )
        assert created.status_code == 201
        report_json = created.json()
        assert report_json["rollup"] is not None
        assert report_json["rollup"]["mandatory"]["addressed"] == 1
        assert "compliant" not in str(report_json).lower()

        md_resp = client.get(f"/v1/analyses/{report_json['analysis_id']}/markdown")
        assert md_resp.status_code == 200
        assert md_resp.headers["content-type"].startswith("text/markdown")
        md = md_resp.text
        assert "# DPDP Act, 2023 Policy Analysis: Acme Privacy Notice" in md
        assert "## Statutory Coverage by Obligation Polarity" in md
        assert "## Priority Review Highlights" in md
        assert "## DPDP Act, 2023 Statutory Tree Roll-Up" in md
        assert "INR 200 crore" in md
        assert "We use strong encryption" in md
        assert "compliant" not in md.lower()

        assert client.get("/v1/analyses/missing-id/markdown").status_code == 404

    # Test legacy report (rollup=None) still renders cleanly on the fly.
    from app.domain import AnalysisReport

    legacy = AnalysisReport.model_validate(report_json).model_copy(update={"rollup": None})
    md_legacy = render_markdown_report(legacy)
    assert "## DPDP Act, 2023 Statutory Tree Roll-Up" in md_legacy

    # Test CLI --format markdown
    policy_file = tmp_path / "policy.md"
    policy_file.write_text(
        "# CLI Policy\n\nWe use strong encryption to protect personal data.\n",
        encoding="utf-8",
    )
    code = cli_main(
        ["--text", str(policy_file), "--no-store", "--format", "markdown"],
        decision_client=StubDecisionClient(handler=handler),
    )
    assert code == 0
    cli_md = capsys.readouterr().out
    assert "# DPDP Act, 2023 Policy Analysis:" in cli_md
    assert "compliant" not in cli_md.lower()


def test_tiktok_corpus_surfaces_scope_note_as_document_warning() -> None:
    doc = load_document("tiktok-privacy")
    assert any("rest-of-world" in w.lower() for w in doc.warnings)
