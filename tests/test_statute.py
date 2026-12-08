from __future__ import annotations

import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.cli import main as cli_main
from app.decision import StubDecisionClient
from app.main import create_app
from app.statute import (
    DEFAULT_CORPUS_ROOT,
    DPDP_SLUG,
    ObligationKind,
    StatuteNodeKind,
    build_dpdp_statute_tree,
    get_dpdp_tree,
    load_statute_tree,
)
from app.store import AnalysisStore

DPDP_DIR = DEFAULT_CORPUS_ROOT / "legal" / DPDP_SLUG


def test_dpdp_tree_spans_resolve_verbatim_and_detect_tampering() -> None:
    text = (DPDP_DIR / "text" / "content.md").read_text(encoding="utf-8")
    tree = load_statute_tree(DPDP_SLUG, verify=True)

    assert tree.stats["chapters"] == 9
    assert tree.stats["sections"] == 44
    assert tree.stats["total_nodes"] >= 350
    for node in tree.iter_nodes():
        assert node.matches(text), node.node_id

    with pytest.raises(ValueError, match="Statute span mismatch"):
        tree.verify_spans("corrupted " + text)


def test_gazette_canonical_text_is_free_of_margin_and_header_corruption() -> None:
    text = (DPDP_DIR / "text" / "content.md").read_text(encoding="utf-8")
    tree = get_dpdp_tree()

    for artifact in ("* *", "vlk/kkj", "Kshitiz Mohan", "21 of 2000.", "53 of 2005.", "31 of 2016."):
        assert artifact not in text, f"Found unexpected Gazette artifact: {artifact}"

    # Verify cross-page stitched sentences are intact.
    sec8_7 = tree.get_node("dpdp:s8(7)")
    assert sec8_7 is not None
    assert "withdrawing her consent or as soon as it is reasonable" in sec8_7.quote

    sec11_2 = tree.get_node("dpdp:s11(2)")
    assert sec11_2 is not None
    assert "where such sharing is pursuant to a request made in writing" in sec11_2.quote

    sec33_1 = tree.get_node("dpdp:s33(1)")
    assert sec33_1 is not None
    assert "after giving the person an opportunity of being heard" in sec33_1.quote


def test_all_44_official_section_titles_are_recovered() -> None:
    tree = get_dpdp_tree()
    sections = [n for n in tree.iter_nodes() if n.kind is StatuteNodeKind.SECTION]
    assert len(sections) == 44
    assert all(sec.title for sec in sections)

    assert tree.get_node("dpdp:s5").title == "Notice"
    assert tree.get_node("dpdp:s8").title == "General obligations of Data Fiduciary"
    assert tree.get_node("dpdp:s9").title == "Processing of personal data of children"
    assert tree.get_node("dpdp:s25").title == "Members and officers to be public servants"
    assert tree.get_node("dpdp:s36").title == "Power to call for information"
    assert tree.get_node("dpdp:s37").title == "Power of Central Government to issue directions"

    # Legacy index.json also records resolved titles.
    legacy = json.loads((DPDP_DIR / "structure" / "index.json").read_text(encoding="utf-8"))
    assert legacy["title_status"] == "resolved"
    legacy_sections = [s for ch in legacy["chapters"] for s in ch["children"]]
    assert len(legacy_sections) == 44
    assert all(s["title"] for s in legacy_sections)


def test_resolved_text_preserves_inherited_stems_and_sandwich_tails() -> None:
    tree = get_dpdp_tree()

    s5_1_ii = tree.get_node("dpdp:s5(1)(ii)")
    assert s5_1_ii is not None
    assert s5_1_ii.quote.startswith("(ii) the manner in which she may exercise her rights")
    assert "accompanied or preceded by a notice" in s5_1_ii.resolved_text
    assert "in such manner and as may be prescribed" in s5_1_ii.resolved_text

    s8_3 = tree.get_node("dpdp:s8(3)")
    assert s8_3 is not None
    assert "shall ensure its completeness, accuracy and consistency" in s8_3.resolved_text

    s10_2_a = tree.get_node("dpdp:s10(2)(a)")
    assert s10_2_a is not None
    assert "The Significant Data Fiduciary shall" in s10_2_a.resolved_text
    assert "(ii) be based in India;" in s10_2_a.resolved_text

    s17_1_f = tree.get_node("dpdp:s17(1)(f)")
    assert s17_1_f is not None
    assert "except sub-sections (1) and (5) of section 8" in s17_1_f.resolved_text


def test_obligation_polarity_and_mappable_leaves() -> None:
    tree = get_dpdp_tree()
    leaves = tree.mappable_leaves()

    assert len(leaves) == 62
    assert len(tree.leaves_by_obligation_kind(ObligationKind.MANDATORY_FIDUCIARY)) == 30
    assert len(tree.leaves_by_obligation_kind(ObligationKind.CONDITIONAL_SDF)) == 3
    assert len(tree.leaves_by_obligation_kind(ObligationKind.PERMISSIVE_OR_EXEMPTION)) == 24
    assert len(tree.leaves_by_obligation_kind(ObligationKind.USER_DUTY)) == 5

    assert tree.get_node("dpdp:s8(5)").obligation_kind is ObligationKind.MANDATORY_FIDUCIARY
    assert tree.get_node("dpdp:s10(2)(a)").obligation_kind is ObligationKind.CONDITIONAL_SDF
    assert tree.get_node("dpdp:s7(h)").obligation_kind is ObligationKind.PERMISSIVE_OR_EXEMPTION
    assert tree.get_node("dpdp:s17(1)(f)").obligation_kind is ObligationKind.PERMISSIVE_OR_EXEMPTION
    assert tree.get_node("dpdp:s15(a)").obligation_kind is ObligationKind.USER_DUTY

    # Institutional / procedural nodes are in the AST but NOT mappable policy leaves.
    assert tree.get_node("dpdp:s6(10)").is_mappable_leaf is False
    assert tree.get_node("dpdp:s18").is_mappable_leaf is False


def test_section_2_definitions_and_leaf_term_linking() -> None:
    tree = get_dpdp_tree()

    assert len(tree.definitions) == 28
    assert "child" in tree.definitions
    assert "eighteen years" in tree.definitions["child"].definition
    assert tree.definitions["child"].node_id == "dpdp:s2(f)"

    s9_1 = tree.get_node("dpdp:s9(1)")
    assert s9_1 is not None
    assert "child" in s9_1.defined_terms
    assert "Data Fiduciary" in s9_1.defined_terms

    # "Board of Directors" in Section 10(2)(a)(iii) must not falsely link Section 2(c) "Board".
    s10_2_a = tree.get_node("dpdp:s10(2)(a)")
    assert s10_2_a is not None
    assert "Board" not in s10_2_a.defined_terms
    assert "Data Protection Officer" in s10_2_a.defined_terms


def test_cross_references_and_section_40_rulemaking_links() -> None:
    tree = get_dpdp_tree()

    s5_1_ii_targets = {x.target_id for x in tree.get_node("dpdp:s5(1)(ii)").cross_references}
    assert s5_1_ii_targets == {"dpdp:s6(4)", "dpdp:s13"}

    s11_2_targets = {x.target_id for x in tree.get_node("dpdp:s11(2)").cross_references}
    assert s11_2_targets == {"dpdp:s11(1)(b)", "dpdp:s11(1)(c)"}

    # External statute amendments in Section 44 must not link to internal DPDP sections.
    assert tree.get_node("dpdp:s44").cross_references == []
    assert [c.node_id for c in tree.get_node("dpdp:s44").children] == [
        "dpdp:s44(1)",
        "dpdp:s44(2)",
        "dpdp:s44(3)",
    ]

    # Section 40(2)(a)-(y) reverse links propagate cleanly to leaves.
    assert "dpdp:s40(2)(a)" in tree.get_node("dpdp:s5(1)(i)").rule_authority_ids
    assert "dpdp:s40(2)(f)" in tree.get_node("dpdp:s8(6)").rule_authority_ids
    assert "dpdp:s40(2)(i)" in tree.get_node("dpdp:s9(1)").rule_authority_ids
    assert tree.get_node("dpdp:s10(2)(c)").rule_authority_ids == ["dpdp:s40(2)(k)", "dpdp:s40(2)(l)"]
    assert "dpdp:s40(2)(o)" in tree.get_node("dpdp:s13(2)").rule_authority_ids
    assert "dpdp:s40(2)(p)" in tree.get_node("dpdp:s14(1)").rule_authority_ids


def test_schedule_penalties_match_official_gazette() -> None:
    tree = get_dpdp_tree()
    assert len(tree.schedule) == 7

    assert tree.schedule[0].penalty_text == "May extend to two hundred and fifty crore rupees."
    assert tree.schedule[1].penalty_text == "May extend to two hundred crore rupees."
    assert tree.schedule[5].penalty_text == (
        "Up to the extent applicable for the breach in respect of which the proceedings "
        "under section 28 were instituted."
    )

    assert tree.get_node("dpdp:s8(5)").schedule_penalty.max_penalty_inr == 2_500_000_000
    assert tree.get_node("dpdp:s8(6)").schedule_penalty.max_penalty_inr == 2_000_000_000
    assert tree.get_node("dpdp:s9(3)").schedule_penalty.max_penalty_inr == 2_000_000_000
    assert tree.get_node("dpdp:s10(2)(a)").schedule_penalty.max_penalty_inr == 1_500_000_000
    assert tree.get_node("dpdp:s15(a)").schedule_penalty.max_penalty_inr == 10_000
    assert tree.get_node("dpdp:s5(1)(i)").schedule_penalty.max_penalty_inr == 500_000_000
    assert tree.get_node("dpdp:s5(1)(i)").schedule_penalty.is_residual is True
    assert tree.get_node("dpdp:s7(a)").schedule_penalty is None


def test_pdf_rebuild_is_deterministic() -> None:
    pdf_path = DPDP_DIR / "raw" / "dpdp-act-2023.pdf"
    disk_text = (DPDP_DIR / "text" / "content.md").read_text(encoding="utf-8")
    disk_tree = get_dpdp_tree()

    rebuilt_text, rebuilt_tree = build_dpdp_statute_tree(
        pdf_path,
        source_url=disk_tree.source_url,
    )
    assert rebuilt_text == disk_text
    assert rebuilt_tree.text_sha256 == disk_tree.text_sha256
    assert rebuilt_tree.stats == disk_tree.stats


def test_statute_api_endpoints_and_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    app = create_app(
        store=AnalysisStore(tmp_path / "statute.sqlite3"),
        decision_client=StubDecisionClient(),
    )
    with TestClient(app) as client:
        full = client.get("/v1/statutes/dpdp-act-2023")
        assert full.status_code == 200
        assert full.json()["stats"]["mappable_leaves"] == 62

        missing = client.get("/v1/statutes/unknown-act")
        assert missing.status_code == 404

        sdf_leaves = client.get(
            "/v1/statutes/dpdp-act-2023/leaves",
            params={"obligation_kind": "conditional_sdf_obligation"},
        )
        assert sdf_leaves.status_code == 200
        assert [leaf["node_id"] for leaf in sdf_leaves.json()] == [
            "dpdp:s10(2)(a)",
            "dpdp:s10(2)(b)",
            "dpdp:s10(2)(c)",
        ]

        node = client.get("/v1/statutes/dpdp-act-2023/nodes/dpdp:s8(5)")
        assert node.status_code == 200
        assert node.json()["schedule_penalty"]["max_penalty_inr"] == 2_500_000_000

        bad_node = client.get("/v1/statutes/dpdp-act-2023/nodes/dpdp:s999")
        assert bad_node.status_code == 404

    exit_code = cli_main(["--statute-leaves"])
    assert exit_code == 0
    out = capsys.readouterr().out
    assert "dpdp:s8(5)" in out
    assert "2,500,000,000" in out
    assert "dpdp:s10(2)(a)" in out
