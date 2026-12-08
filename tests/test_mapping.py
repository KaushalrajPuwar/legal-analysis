from __future__ import annotations

from pathlib import Path

import pytest

from app.cli import main as cli_main
from app.decision import DecisionAnswer, DecisionQuestion, StubDecisionClient
from app.domain import (
    ClauseScope,
    ClauseStatuteLink,
    DocumentKind,
    LeafCoverageStatus,
    PolicyClause,
    SourceSpan,
    StatuteLeafAssessment,
)
from app.ingestion import ingest_plain_text
from app.mapping import MappingConfig, map_clauses_to_statute
from app.service import _assert_mapping_integrity, analyse_document
from app.statute import get_dpdp_tree


def _make_clause(
    clause_id: str,
    quote: str,
    *,
    section: str = "Privacy",
    section_path: list[str] | None = None,
    scope: ClauseScope = ClauseScope.APPLICABLE,
    scope_confidence: float = 0.80,
) -> PolicyClause:
    return PolicyClause(
        clause_id=clause_id,
        source_span=SourceSpan(
            section=section,
            section_path=section_path or [section],
            page=None,
            start=0,
            end=len(quote),
            quote=quote,
        ),
        unit_count=1,
        merge_confidences=[],
        scope=scope,
        scope_confidence=scope_confidence,
        extraction_method="kev_clauses_v1",
    )


def test_many_to_many_hierarchical_descent_and_prefix_cache_reuse() -> None:
    tree = get_dpdp_tree()
    c1 = _make_clause(
        "clause-001",
        "Users under 18 require parental consent and may withdraw consent at any time.",
        section="Permissible Age",
    )
    c2 = _make_clause(
        "clause-002",
        "Parents may email privacy@example.in to delete a minor's account.",
        section="Contact Us",
    )

    def handler(state: str, qid: str, question: DecisionQuestion) -> DecisionAnswer:
        if qid == "sec_9":
            return DecisionAnswer(type="noul", noul=0.88)
        if qid == "sec_6" and "withdraw consent" in state:
            return DecisionAnswer(type="noul", noul=0.81)
        if qid.startswith("sec_"):
            return DecisionAnswer(type="noul", noul=0.10)
        if qid == "leaf_dpdp:s9(1)":
            return DecisionAnswer(type="noul", noul=0.91)
        if qid == "leaf_dpdp:s6(4)" and "withdraw consent" in state:
            return DecisionAnswer(type="noul", noul=0.84)
        if qid.startswith("leaf_"):
            return DecisionAnswer(type="noul", noul=0.12)
        if qid.startswith("verify_"):
            return DecisionAnswer(type="noul", noul=0.89)
        if qid == "assessment":
            return DecisionAnswer(
                type="choice",
                choice="addressed",
                confidence=0.82,
                probabilities={
                    "addressed": 0.82,
                    "partially_addressed": 0.10,
                    "potential_conflict": 0.04,
                    "unclear_abstain": 0.04,
                },
            )
        raise AssertionError(f"Unexpected question id: {qid}")

    client = StubDecisionClient(handler=handler)
    result = map_clauses_to_statute(
        [c1, c2],
        tree,
        client,
        document_kind=DocumentKind.PRIVACY_POLICY,
        document_title="Example Privacy Policy",
    )

    assert result.statute_slug == "dpdp-act-2023"
    assert len(result.leaf_assessments) == 62
    assert all(c.legal_mapping_status == "mapped" for c in result.clauses)

    # Verify exact state identity between Pass 5A and Pass 5B (Kev PrefixCache hit).
    c1_5a_state, c1_5a_qs = client.calls[0]
    c1_5b_state, c1_5b_qs = client.calls[1]
    assert c1_5a_state == c1_5b_state
    assert len(c1_5a_qs) == 14
    # Pass 5B asked ONLY leaves in triggered Sections 6 & 9 (NOT all 62 leaves!).
    assert len(c1_5b_qs) < 62
    assert "leaf_dpdp:s9(1)" in c1_5b_qs
    assert "leaf_dpdp:s6(4)" in c1_5b_qs
    assert "leaf_dpdp:s17(1)(f)" not in c1_5b_qs

    # Verify Pass 5C combined BOTH c1 and c2 into one leaf-centric state for dpdp:s9(1),
    # including Section 2's 'child' definition and 9(1)'s statutory Explanation.
    s9_1 = next(a for a in result.leaf_assessments if a.node_id == "dpdp:s9(1)")
    assert s9_1.status is LeafCoverageStatus.ADDRESSED
    assert s9_1.status_confidence == 0.82
    assert set(s9_1.matched_clause_ids) == {"clause-001", "clause-002"}
    assert s9_1.max_penalty_inr == 2_000_000_000
    assert s9_1.depends_on_rules is True
    assert "dpdp:s40(2)(i)" in s9_1.rule_authority_ids

    s9_call = next(state for state, qs in client.calls if "assessment" in qs and "Section 9(1)" in state)
    assert "eighteen years" in s9_call
    assert "lawful guardian" in s9_call
    assert "[C0]" in s9_call and "[C1]" in s9_call

    # Uncovered leaves are marked NOT_FOUND with zero Kev calls.
    s14_1 = next(a for a in result.leaf_assessments if a.node_id == "dpdp:s14(1)")
    assert s14_1.status is LeafCoverageStatus.NOT_FOUND
    assert s14_1.status_confidence is None
    assert s14_1.matched_clause_ids == []


def test_pass_5c_prunes_false_positives_and_reverts_leaf_to_not_found() -> None:
    tree = get_dpdp_tree()
    clause = _make_clause("clause-001", "We offer seasonal meal discounts to returning customers.")

    def handler(state: str, qid: str, question: DecisionQuestion) -> DecisionAnswer:
        if qid == "sec_5":
            return DecisionAnswer(type="noul", noul=0.70)
        if qid == "leaf_dpdp:s5(1)(ii)":
            return DecisionAnswer(type="noul", noul=0.65)
        if qid.startswith(("sec_", "leaf_")):
            return DecisionAnswer(type="noul", noul=0.10)
        if qid == "verify_0":
            # Full statutory context reveals false match -> prune!
            return DecisionAnswer(type="noul", noul=0.20)
        return DecisionAnswer(type="choice", choice="addressed", confidence=0.80)

    client = StubDecisionClient(handler=handler)
    result = map_clauses_to_statute(
        [clause],
        tree,
        client,
        document_kind=DocumentKind.PRIVACY_POLICY,
    )

    assert result.clause_links == []
    assert result.clauses[0].legal_mapping_status == "no_statutory_match"
    s5_1_ii = next(a for a in result.leaf_assessments if a.node_id == "dpdp:s5(1)(ii)")
    assert s5_1_ii.status is LeafCoverageStatus.NOT_FOUND
    assert s5_1_ii.matched_clause_ids == []

    # Also verify Pass 5C injected resolved cross-references (Sec 6(4), Sec 13) for 5(1)(ii).
    s5_call = next(state for state, qs in client.calls if "assessment" in qs and "Section 5(1)(ii)" in state)
    assert "Section 6(4)" in s5_call
    assert "Section 13" in s5_call


def test_pass_5c_forces_abstain_on_low_confidence_and_preserves_potential_conflict() -> None:
    tree = get_dpdp_tree()
    c_conflict = _make_clause("clause-001", "Our service is not directed at children under 13 years of age.")
    c_vague = _make_clause("clause-002", "We care about keeping your information safe in general.")

    def handler(state: str, qid: str, question: DecisionQuestion) -> DecisionAnswer:
        if qid == "sec_9" and "under 13" in state:
            return DecisionAnswer(type="noul", noul=0.85)
        if qid == "sec_8" and "keeping your information safe" in state:
            return DecisionAnswer(type="noul", noul=0.75)
        if qid.startswith("sec_"):
            return DecisionAnswer(type="noul", noul=0.05)
        if qid == "leaf_dpdp:s9(1)" and "under 13" in state:
            return DecisionAnswer(type="noul", noul=0.88)
        if qid == "leaf_dpdp:s8(5)" and "keeping your information safe" in state:
            return DecisionAnswer(type="noul", noul=0.72)
        if qid.startswith("leaf_"):
            return DecisionAnswer(type="noul", noul=0.05)
        if qid.startswith("verify_"):
            return DecisionAnswer(type="noul", noul=0.85)
        if qid == "assessment" and "Section 9(1)" in state:
            return DecisionAnswer(type="choice", choice="potential_conflict", confidence=0.79)
        if qid == "assessment" and "Section 8(5)" in state:
            # Below abstain_threshold (0.35) -> must become unclear_abstain!
            return DecisionAnswer(type="choice", choice="addressed", confidence=0.28)
        raise AssertionError(f"Unexpected question {qid}")

    result = map_clauses_to_statute(
        [c_conflict, c_vague],
        tree,
        StubDecisionClient(handler=handler),
        document_kind=DocumentKind.PRIVACY_POLICY,
    )

    s9_1 = next(a for a in result.leaf_assessments if a.node_id == "dpdp:s9(1)")
    assert s9_1.status is LeafCoverageStatus.POTENTIAL_CONFLICT
    assert s9_1.status_confidence == 0.79

    s8_5 = next(a for a in result.leaf_assessments if a.node_id == "dpdp:s8(5)")
    assert s8_5.status is LeafCoverageStatus.UNCLEAR_ABSTAIN
    assert s8_5.status_confidence == 0.28


def test_scope_gate_skips_confident_non_applicable_clauses_but_keeps_uncertain_ones() -> None:
    tree = get_dpdp_tree()
    foreign = _make_clause(
        "clause-001",
        "If you live in Australia, you may complain to the OAIC.",
        scope=ClauseScope.FOREIGN_JURISDICTION,
        scope_confidence=0.55,
    )
    boilerplate = _make_clause(
        "clause-002",
        "Learn more about cookies on our help portal.",
        scope=ClauseScope.BOILERPLATE,
        scope_confidence=0.60,
    )
    uncertain = _make_clause(
        "clause-003",
        "We notify affected users promptly in the event of a data breach.",
        scope=ClauseScope.BOILERPLATE,
        scope_confidence=0.32,  # Below skip_scope_threshold -> must still be mapped!
    )

    client = StubDecisionClient(default_noul=0.1)
    result = map_clauses_to_statute(
        [foreign, boilerplate, uncertain],
        tree,
        client,
        document_kind=DocumentKind.PRIVACY_POLICY,
        config=MappingConfig(skip_scope_threshold=0.45, foreign_skip_threshold=0.40),
    )

    statuses = {c.clause_id: c.legal_mapping_status for c in result.clauses}
    assert statuses["clause-001"] == "skipped_out_of_scope"
    assert statuses["clause-002"] == "skipped_out_of_scope"
    assert statuses["clause-003"] == "no_statutory_match"
    # Only the 1 uncertain clause was routed to Kev Pass 5A.
    assert len(client.calls) == 1
    assert "data breach" in client.calls[0][0]


def test_statute_document_skips_self_mapping() -> None:
    tree = get_dpdp_tree()
    clause = _make_clause("clause-001", "A Data Fiduciary shall protect personal data.")
    client = StubDecisionClient(default_noul=0.95)

    result = map_clauses_to_statute(
        [clause],
        tree,
        client,
        document_kind=DocumentKind.STATUTE,
    )

    assert result.statute_slug is None
    assert result.clause_links == []
    assert result.leaf_assessments == []
    assert result.clauses[0].legal_mapping_status == "not_applicable_statute"
    assert client.calls == []


def test_mapping_integrity_gate_rejects_broken_references() -> None:
    tree = get_dpdp_tree()
    doc = ingest_plain_text("# Sample Policy\n\nWe collect your email address and phone number.", title="Sample")
    report = analyse_document(doc, decision_client=StubDecisionClient())

    # Inject a broken clause_link -> must fail loudly.
    bad_report = report.model_copy(
        update={
            "clause_links": [
                ClauseStatuteLink(
                    clause_id="clause-999",
                    statute_node_id="dpdp:s5(1)(i)",
                    statute_citation="Section 5(1)(i)",
                    section_confidence=0.8,
                    leaf_confidence=0.8,
                    verified_confidence=0.8,
                )
            ]
        }
    )
    with pytest.raises(ValueError, match="unknown clause_id"):
        _assert_mapping_integrity(bad_report, tree)

    bad_not_found = report.model_copy(
        update={
            "leaf_assessments": [
                StatuteLeafAssessment(
                    node_id="dpdp:s5(1)(i)",
                    citation="Section 5(1)(i)",
                    obligation_kind="mandatory_fiduciary_obligation",
                    status=LeafCoverageStatus.NOT_FOUND,
                    status_confidence=0.5,
                    matched_clause_ids=[],
                )
            ]
        }
    )
    with pytest.raises(ValueError, match="NOT_FOUND"):
        _assert_mapping_integrity(bad_not_found, tree)


def test_cli_skip_mapping_flag(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    policy = tmp_path / "policy.md"
    policy.write_text("# Privacy Policy\n\nWe collect your email address to provide our service.\n", encoding="utf-8")

    code = cli_main(
        ["--text", str(policy), "--no-store", "--skip-mapping"],
        decision_client=StubDecisionClient(),
    )
    assert code == 0
    payload = capsys.readouterr().out
    assert '"statute_slug": null' in payload
    assert '"leaf_assessments": []' in payload
