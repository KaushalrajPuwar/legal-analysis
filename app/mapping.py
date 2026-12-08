"""Stage 5: Bidirectional clause <-> DPDP Act 2023 statutory leaf mapping via Kev.

Input:
    - ``list[PolicyClause]`` from Stage 3 (verbatim-anchored, scope-tagged)
    - ``StatuteTree`` from Stage 4 (``dpdp-act-2023``: 14 Chapters II-IV sections -> 62 leaves)
    - ``DecisionClient`` (Kev ``POST /v1/systemone``)

Pipeline (Hierarchical Tree Descent + Leaf-Centric Assessment):
    0. Scope gate: skip ``STATUTE`` self-mapping; skip high-confidence
       ``foreign_jurisdiction_only``, ``definition_or_glossary``, and
       ``boilerplate_or_navigation`` clauses as ``skipped_out_of_scope``.
    1. Pass 5A (Coarse Tree Routing): 1 Kev call per applicable clause with 14
       packed ``noul`` questions (DPDP Sections 4-17). Native many-to-many.
    2. Pass 5B (Fine Leaf Pinning): 1 Kev call on the exact same clause ``state``
       (Kev PrefixCache hit) asking ``noul`` ONLY for mappable leaves inside the
       triggered sections.
    3. Pass 5C (Leaf-Centric Verification & Assessment): flip to leaf level — for
       each DPDP leaf with >= 1 candidate policy clause, pack the full statutory
       leaf, Section 2 definitions, cross-references, and all candidate policy
       clauses into 1 Kev call that (a) verifies each candidate clause (``verify_i``)
       and (b) assigns a non-conclusive posture (``addressed``, ``partially_addressed``,
       ``potential_conflict``, or ``unclear_abstain``). Leaves with 0 surviving
       clauses are recorded as ``not_found_in_document``.

Output:
    ``MappingResult`` containing updated clauses, verified ``ClauseStatuteLink`` edges,
    all 62 ``StatuteLeafAssessment`` records, and status counts. Never emits legal
    compliance verdicts.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from dataclasses import dataclass

from app.decision import DecisionClient, DecisionQuestion
from app.domain import (
    ClauseScope,
    ClauseStatuteLink,
    DocumentKind,
    LeafCoverageStatus,
    PolicyClause,
    StatuteLeafAssessment,
)
from app.statute import StatuteNode, StatuteNodeKind, StatuteTree

DEFAULT_SECTION_THRESHOLD = 0.40
DEFAULT_LEAF_THRESHOLD = 0.40
DEFAULT_VERIFY_THRESHOLD = 0.45
DEFAULT_ABSTAIN_THRESHOLD = 0.35
DEFAULT_SKIP_SCOPE_THRESHOLD = 0.45
DEFAULT_FOREIGN_SKIP_THRESHOLD = 0.40
DEFAULT_MAX_SECTIONS_PER_CLAUSE = 4
DEFAULT_MAX_LEAVES_PER_CLAUSE = 6
DEFAULT_MAX_CLAUSES_PER_LEAF = 8

# Concise statutory-to-plain-English bridge descriptions for the 14 fixed Chapters II-IV
# DPDP sections. Grounded strictly in the Act (publisher-agnostic) so Pass 5A bridges
# the statutory vocabulary gap (e.g., "child" <-> "minor", "erasure" <-> "delete").
SECTION_ROUTING_GLOSS: dict[str, str] = {
    "dpdp:s4": "Lawful basis for collecting or processing personal data (consent or legitimate uses).",
    "dpdp:s5": (
        "Pre-consent privacy notice disclosing what personal data is collected, processing purposes, "
        "how to withdraw consent or file grievances/Board complaints, and Indian language options."
    ),
    "dpdp:s6": (
        "Valid user consent (free, specific, informed, unconditional, data minimization), no rights waivers, "
        "plain language, right to withdraw or revoke consent easily, ceasing processing after withdrawal, "
        "and Consent Managers."
    ),
    "dpdp:s7": (
        "Processing personal data without explicit consent under specific grounds: voluntary user provision, "
        "State/government benefits or functions, legal disclosure to authorities, court orders, medical "
        "emergencies, epidemics, disasters, or employment."
    ),
    "dpdp:s8": (
        "Company data-protection obligations: accountability for third-party processors and contracts, "
        "data accuracy, technical/organisational safeguards, security measures against breaches, "
        "data breach notification, retention limits and automatic deletion/erasure, publishing DPO or "
        "privacy contact details, and grievance redressal mechanism."
    ),
    "dpdp:s9": (
        "Personal data of children or minors under 18 years (and persons with disability): verifiable "
        "parental or guardian consent, no harmful processing, no tracking, behavioural monitoring, or "
        "targeted advertising directed at children."
    ),
    "dpdp:s10": (
        "Additional obligations for Significant Data Fiduciaries: appointing an India-based Data Protection "
        "Officer (DPO), independent data auditor, and periodic Data Protection Impact Assessments (DPIA)."
    ),
    "dpdp:s11": (
        "User right to access a summary of their personal data and processing activities, and identities "
        "of all third parties / processors with whom data was shared (excluding law-enforcement requests)."
    ),
    "dpdp:s12": (
        "User right to correct, complete, update, or request deletion/erasure of their personal data "
        "(unless retention is required for the purpose or by law)."
    ),
    "dpdp:s13": (
        "User right to readily available grievance redressal and timely response to privacy complaints."
    ),
    "dpdp:s14": (
        "User right to nominate another individual to exercise data rights in the event of death or incapacity."
    ),
    "dpdp:s15": (
        "User (Data Principal) duties: obeying applicable laws, not impersonating others, not suppressing "
        "material facts on State IDs, not filing false/frivolous complaints, and giving authentic info."
    ),
    "dpdp:s16": (
        "Cross-border transfer and storage of personal data outside India, international data transfers, "
        "and stricter sectoral localization laws."
    ),
    "dpdp:s17": (
        "Exemptions for legal claims, courts/regulators, crime/offence investigation, cross-border BPO "
        "contracts, mergers/acquisitions, bank loan defaults, State security, or research/statistics."
    ),
}

# Prioritise high-signal Section 2 definitions when building leaf context for Pass 5C.
PRIORITY_DEFINITIONS = (
    "child",
    "personal data breach",
    "Data Protection Officer",
    "Significant Data Fiduciary",
    "Consent Manager",
    "specified purpose",
    "Data Processor",
    "Data Fiduciary",
    "Data Principal",
    "personal data",
    "processing",
)

ASSESSMENT_CRITERIA: dict[str, str] = {
    LeafCoverageStatus.POTENTIAL_CONFLICT.value: (
        "One or more quoted policy clauses appear to contradict a concrete requirement, "
        "prohibition, or threshold in this statutory provision (for example: setting a lower "
        "age threshold than 18 for children, tracking or targeting ads at children, waiving user "
        "rights, or refusing deletion/withdrawal)."
    ),
    LeafCoverageStatus.ADDRESSED.value: (
        "The quoted policy clauses explicitly describe a practice, disclosure, right, or mechanism "
        "covering the core substance of this statutory provision."
    ),
    LeafCoverageStatus.PARTIALLY_ADDRESSED.value: (
        "The quoted policy clauses touch this topic or cover part of the statutory provision, "
        "but omit important elements or leave key conditions unspecified."
    ),
    LeafCoverageStatus.UNCLEAR_ABSTAIN.value: (
        "The quoted policy clauses are too vague, generic, or tangentially related to determine "
        "whether the provision is addressed or conflicted."
    ),
}


@dataclass(frozen=True)
class MappingConfig:
    section_threshold: float = DEFAULT_SECTION_THRESHOLD
    leaf_threshold: float = DEFAULT_LEAF_THRESHOLD
    verify_threshold: float = DEFAULT_VERIFY_THRESHOLD
    abstain_threshold: float = DEFAULT_ABSTAIN_THRESHOLD
    skip_scope_threshold: float = DEFAULT_SKIP_SCOPE_THRESHOLD
    foreign_skip_threshold: float = DEFAULT_FOREIGN_SKIP_THRESHOLD
    max_sections_per_clause: int = DEFAULT_MAX_SECTIONS_PER_CLAUSE
    max_leaves_per_clause: int = DEFAULT_MAX_LEAVES_PER_CLAUSE
    max_clauses_per_leaf: int = DEFAULT_MAX_CLAUSES_PER_LEAF

    @classmethod
    def from_environment(cls) -> MappingConfig:
        def _clamp(name: str, default: float) -> float:
            raw = float(os.getenv(name, str(default)))
            return min(max(raw, 0.0), 1.0)

        return cls(
            section_threshold=_clamp("MAP_SECTION_THRESHOLD", DEFAULT_SECTION_THRESHOLD),
            leaf_threshold=_clamp("MAP_LEAF_THRESHOLD", DEFAULT_LEAF_THRESHOLD),
            verify_threshold=_clamp("MAP_VERIFY_THRESHOLD", DEFAULT_VERIFY_THRESHOLD),
            abstain_threshold=_clamp("MAP_ABSTAIN_THRESHOLD", DEFAULT_ABSTAIN_THRESHOLD),
            skip_scope_threshold=_clamp("MAP_SKIP_SCOPE_THRESHOLD", DEFAULT_SKIP_SCOPE_THRESHOLD),
            foreign_skip_threshold=_clamp("MAP_FOREIGN_SKIP_THRESHOLD", DEFAULT_FOREIGN_SKIP_THRESHOLD),
            max_sections_per_clause=max(
                int(os.getenv("MAP_MAX_SECTIONS_PER_CLAUSE", str(DEFAULT_MAX_SECTIONS_PER_CLAUSE))),
                1,
            ),
            max_leaves_per_clause=max(
                int(os.getenv("MAP_MAX_LEAVES_PER_CLAUSE", str(DEFAULT_MAX_LEAVES_PER_CLAUSE))),
                1,
            ),
            max_clauses_per_leaf=max(
                int(os.getenv("MAP_MAX_CLAUSES_PER_LEAF", str(DEFAULT_MAX_CLAUSES_PER_LEAF))),
                1,
            ),
        )


@dataclass(frozen=True)
class MappingResult:
    statute_slug: str | None
    clauses: list[PolicyClause]
    clause_links: list[ClauseStatuteLink]
    leaf_assessments: list[StatuteLeafAssessment]
    leaf_counts_by_status: dict[str, int]


@dataclass(frozen=True)
class _CandidatePin:
    clause: PolicyClause
    section_confidence: float
    leaf_confidence: float


def _should_skip_clause(clause: PolicyClause, cfg: MappingConfig) -> bool:
    """Return True when Stage 3 confidently tagged a clause as out-of-scope for DPDP mapping."""
    if clause.scope is ClauseScope.APPLICABLE:
        return False
    if clause.scope is ClauseScope.FOREIGN_JURISDICTION:
        return clause.scope_confidence >= cfg.foreign_skip_threshold
    return clause.scope_confidence >= cfg.skip_scope_threshold


def _clause_state(clause: PolicyClause, document_title: str | None) -> str:
    """Build the canonical clause state shared by Pass 5A and Pass 5B (Kev PrefixCache key)."""
    title = document_title or "Untitled policy"
    section_label = (
        " > ".join(clause.source_span.section_path)
        if clause.source_span.section_path
        else (clause.source_span.section or "Document")
    )
    return f"Policy: {title}\nSection: {section_label}\n\nClause:\n{clause.source_span.quote}"


def _truncate(text: str, limit: int) -> str:
    compact = " ".join(text.split())
    return compact if len(compact) <= limit else compact[: limit - 3].rstrip() + "..."


def _build_section_questions(
    sections: list[tuple[StatuteNode, list[StatuteNode]]],
) -> dict[str, DecisionQuestion]:
    questions: dict[str, DecisionQuestion] = {}
    for sec, _leaves in sections:
        gloss = SECTION_ROUTING_GLOSS.get(sec.node_id, sec.title or sec.citation)
        questions[f"sec_{sec.label}"] = DecisionQuestion(
            type="noul",
            instructions=(
                f"Does this policy clause relate to DPDP Act {sec.citation} "
                f"({sec.title or sec.citation}): {gloss}"
            ),
            criteria={
                "true": f"Policy clause touches, addresses, or conflicts with {sec.citation} ({sec.title}).",
                "false": f"Policy clause is unrelated to {sec.citation}.",
            },
        )
    return questions


def _build_leaf_questions(
    triggered_leaves: list[tuple[StatuteNode, StatuteNode]],
    tree: StatuteTree,
) -> dict[str, DecisionQuestion]:
    """Build packed Pass 5B leaf-pinning questions for leaves in triggered sections."""
    questions: dict[str, DecisionQuestion] = {}
    for _sec, leaf in triggered_leaves:
        rule_text = _truncate(leaf.resolved_text, 240)
        def_hint = ""
        if "child" in leaf.defined_terms and "child" in tree.definitions:
            def_hint = " (child = under 18)"

        questions[f"leaf_{leaf.node_id}"] = DecisionQuestion(
            type="noul",
            instructions=(
                f"Does this policy clause relate to DPDP {leaf.citation}: {rule_text}{def_hint}"
            ),
            criteria={
                "true": f"Clause addresses, touches, or conflicts with {leaf.citation}.",
                "false": f"Clause is unrelated to {leaf.citation}.",
            },
        )
    return questions


def _build_leaf_assessment_state(
    sec: StatuteNode,
    leaf: StatuteNode,
    candidates: list[_CandidatePin],
    tree: StatuteTree,
) -> str:
    """Build the rich leaf-centric Pass 5C state combining statute context + all pinned clauses."""
    lines = [
        f"DPDP Act, 2023 Provision: {leaf.citation} — {sec.title or sec.citation}",
        f"Obligation Kind: {leaf.obligation_kind.value}",
        "",
        "Statutory Text:",
        leaf.resolved_text,
    ]

    # Attach any direct statutory Explanation child (e.g., s9(1):exp, s7(h):exp, s17(1)(f):exp).
    explanations = [c for c in leaf.children if c.kind is StatuteNodeKind.EXPLANATION]
    if explanations:
        lines.append("")
        lines.append("Statutory Explanation:")
        for exp in explanations:
            lines.append(exp.quote)

    # Attach high-signal Section 2 definitions used by this leaf (up to 4).
    selected_defs = [t for t in PRIORITY_DEFINITIONS if t in leaf.defined_terms and t in tree.definitions][:4]
    if selected_defs:
        lines.append("")
        lines.append("Statutory Definitions (Section 2):")
        for term in selected_defs:
            dt = tree.definitions[term]
            lines.append(f"- {dt.citation} ({dt.term}): {_truncate(dt.definition, 220)}")

    # Attach resolved internal cross-references (up to 3).
    if leaf.cross_references:
        lines.append("")
        lines.append("Referenced DPDP Provisions:")
        for xref in leaf.cross_references[:3]:
            lines.append(f"- {xref.target_citation}: {xref.target_summary}")

    if leaf.depends_on_rules:
        lines.append("")
        lines.append(
            "Note: Operational details (such as format, manner, or timeframes) are deferred to "
            "rules notified under Section 40."
        )

    lines.append("")
    lines.append("Matched Policy Clauses:")
    for idx, pin in enumerate(candidates):
        path = (
            " > ".join(pin.clause.source_span.section_path)
            if pin.clause.source_span.section_path
            else (pin.clause.source_span.section or "Document")
        )
        lines.append(f"[C{idx}] ({path}) {pin.clause.source_span.quote}")

    return "\n".join(lines)


def _assess_leaf(
    sec: StatuteNode,
    leaf: StatuteNode,
    candidates: list[_CandidatePin],
    tree: StatuteTree,
    client: DecisionClient,
    cfg: MappingConfig,
) -> tuple[StatuteLeafAssessment, list[ClauseStatuteLink]]:
    """Run Pass 5C on a single DPDP leaf (zero Kev calls if it has no candidate clauses)."""
    penalty = leaf.schedule_penalty
    base_kwargs = {
        "node_id": leaf.node_id,
        "citation": leaf.citation,
        "section_title": sec.title,
        "tree_path": list(leaf.tree_path),
        "obligation_kind": leaf.obligation_kind.value,
        "depends_on_rules": leaf.depends_on_rules,
        "rule_authority_ids": list(leaf.rule_authority_ids),
        "max_penalty_inr": penalty.max_penalty_inr if penalty else None,
        "penalty_citation": penalty.citation if penalty else None,
        "is_residual_penalty": penalty.is_residual if penalty else False,
    }

    if not candidates:
        return (
            StatuteLeafAssessment(
                **base_kwargs,
                status=LeafCoverageStatus.NOT_FOUND,
                status_confidence=None,
                matched_clause_ids=[],
            ),
            [],
        )

    ranked = sorted(candidates, key=lambda p: p.leaf_confidence, reverse=True)[: cfg.max_clauses_per_leaf]
    state = _build_leaf_assessment_state(sec, leaf, ranked, tree)

    questions: dict[str, DecisionQuestion] = {}
    for idx, _pin in enumerate(ranked):
        questions[f"verify_{idx}"] = DecisionQuestion(
            type="noul",
            instructions=(
                f"Given the full DPDP provision {leaf.citation} and its definitions above, "
                f"does policy clause [C{idx}] genuinely relate to, address, or potentially conflict "
                f"with this provision?"
            ),
            criteria={
                "true": f"Policy clause [C{idx}] is genuine evidence relevant to {leaf.citation}.",
                "false": f"Policy clause [C{idx}] is a false match unrelated to {leaf.citation}.",
            },
        )
    questions["assessment"] = DecisionQuestion(
        type="choice",
        instructions=(
            f"Based strictly on the quoted policy clauses above and DPDP Act {leaf.citation} "
            "(including its Section 2 definitions), classify how the policy addresses this provision."
        ),
        criteria=ASSESSMENT_CRITERIA,
    )

    response = client.decide(state=state, questions=questions)

    verified_links: list[ClauseStatuteLink] = []
    for idx, pin in enumerate(ranked):
        verify_prob = min(max(response.answers[f"verify_{idx}"].calibrated_confidence, 0.0), 1.0)
        if verify_prob >= cfg.verify_threshold:
            verified_links.append(
                ClauseStatuteLink(
                    clause_id=pin.clause.clause_id,
                    statute_node_id=leaf.node_id,
                    statute_citation=leaf.citation,
                    section_confidence=round(pin.section_confidence, 4),
                    leaf_confidence=round(pin.leaf_confidence, 4),
                    verified_confidence=round(verify_prob, 4),
                )
            )

    if not verified_links:
        return (
            StatuteLeafAssessment(
                **base_kwargs,
                status=LeafCoverageStatus.NOT_FOUND,
                status_confidence=None,
                matched_clause_ids=[],
            ),
            [],
        )

    assess_ans = response.answers["assessment"]
    assess_conf = round(min(max(assess_ans.calibrated_confidence, 0.0), 1.0), 4)
    try:
        status = LeafCoverageStatus(assess_ans.choice)
    except ValueError:
        status = LeafCoverageStatus.UNCLEAR_ABSTAIN
    if status is LeafCoverageStatus.NOT_FOUND or assess_conf < cfg.abstain_threshold:
        status = LeafCoverageStatus.UNCLEAR_ABSTAIN

    assessment = StatuteLeafAssessment(
        **base_kwargs,
        status=status,
        status_confidence=assess_conf,
        matched_clause_ids=[link.clause_id for link in verified_links],
    )
    return assessment, verified_links


def count_leaves_by_status(assessments: list[StatuteLeafAssessment]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in assessments:
        key = item.status.value
        counts[key] = counts.get(key, 0) + 1
    return counts


def map_clauses_to_statute(
    clauses: list[PolicyClause],
    tree: StatuteTree,
    client: DecisionClient,
    *,
    document_kind: DocumentKind,
    document_title: str | None = None,
    config: MappingConfig | None = None,
    on_progress: Callable[[int, int, str], None] | None = None,
) -> MappingResult:
    """Run Stage 5 (Pass 5A -> 5B -> 5C) to pin policy clauses onto DPDP Act 2023 leaves."""
    if document_kind is DocumentKind.STATUTE:
        updated = [c.model_copy(update={"legal_mapping_status": "not_applicable_statute"}) for c in clauses]
        return MappingResult(
            statute_slug=None,
            clauses=updated,
            clause_links=[],
            leaf_assessments=[],
            leaf_counts_by_status={},
        )

    cfg = config or MappingConfig.from_environment()
    mappable_sections = tree.mappable_sections()
    section_questions = _build_section_questions(mappable_sections)
    candidates_by_leaf: dict[str, list[_CandidatePin]] = {
        leaf.node_id: [] for _sec, leaves in mappable_sections for leaf in leaves
    }
    skipped_clause_ids: set[str] = set()
    applicable_clauses = [c for c in clauses if not _should_skip_clause(c, cfg)]
    total_work = max(len(applicable_clauses), 1)
    done_clauses = 0

    # Pass 5A (coarse routing) + Pass 5B (fine leaf pinning on identical cached state).
    for clause in clauses:
        if _should_skip_clause(clause, cfg):
            skipped_clause_ids.add(clause.clause_id)
            continue

        done_clauses += 1
        if on_progress is not None:
            on_progress(
                done_clauses,
                total_work * 2,
                (
                    f"Pass 5A/5B: routing clause {done_clauses}/{len(applicable_clauses)} "
                    f"({clause.clause_id}) across 14 DPDP sections"
                ),
            )

        state = _clause_state(clause, document_title)
        sec_response = client.decide(state=state, questions=section_questions)

        scored_sections: list[tuple[float, StatuteNode, list[StatuteNode]]] = []
        for sec, sec_leaves in mappable_sections:
            prob = min(max(sec_response.answers[f"sec_{sec.label}"].calibrated_confidence, 0.0), 1.0)
            if prob >= cfg.section_threshold:
                scored_sections.append((prob, sec, sec_leaves))

        if not scored_sections:
            continue

        scored_sections.sort(key=lambda item: item[0], reverse=True)
        top_sections = scored_sections[: cfg.max_sections_per_clause]

        sec_prob_by_leaf: dict[str, float] = {}
        triggered_pairs: list[tuple[StatuteNode, StatuteNode]] = []
        for sec_prob, sec, sec_leaves in top_sections:
            for leaf in sec_leaves:
                triggered_pairs.append((sec, leaf))
                sec_prob_by_leaf[leaf.node_id] = sec_prob

        leaf_questions = _build_leaf_questions(triggered_pairs, tree)
        # Identical `state` hits Kev's PrefixCache (zero prefill cost for the clause).
        leaf_response = client.decide(state=state, questions=leaf_questions)

        scored_leaves: list[tuple[float, str]] = []
        for _sec, leaf in triggered_pairs:
            leaf_prob = min(max(leaf_response.answers[f"leaf_{leaf.node_id}"].calibrated_confidence, 0.0), 1.0)
            if leaf_prob >= cfg.leaf_threshold:
                scored_leaves.append((leaf_prob, leaf.node_id))

        scored_leaves.sort(key=lambda item: item[0], reverse=True)
        for leaf_prob, leaf_id in scored_leaves[: cfg.max_leaves_per_clause]:
            candidates_by_leaf[leaf_id].append(
                _CandidatePin(
                    clause=clause,
                    section_confidence=sec_prob_by_leaf[leaf_id],
                    leaf_confidence=leaf_prob,
                )
            )

    # Pass 5C (leaf-centric verification & posture assessment across all 62 leaves).
    leaf_assessments: list[StatuteLeafAssessment] = []
    all_links: list[ClauseStatuteLink] = []
    mapped_clause_ids: set[str] = set()
    active_leaves = sum(1 for cands in candidates_by_leaf.values() if cands)
    verified_active = 0

    for sec, sec_leaves in mappable_sections:
        for leaf in sec_leaves:
            cands = candidates_by_leaf[leaf.node_id]
            if cands and on_progress is not None:
                verified_active += 1
                on_progress(
                    total_work + int((verified_active / max(active_leaves, 1)) * total_work),
                    total_work * 2,
                    f"Pass 5C: verifying {leaf.citation} ({verified_active}/{active_leaves} candidate leaves)",
                )
            assessment, verified_links = _assess_leaf(
                sec=sec,
                leaf=leaf,
                candidates=cands,
                tree=tree,
                client=client,
                cfg=cfg,
            )
            leaf_assessments.append(assessment)
            all_links.extend(verified_links)
            for link in verified_links:
                mapped_clause_ids.add(link.clause_id)

    updated_clauses: list[PolicyClause] = []
    for clause in clauses:
        if clause.clause_id in skipped_clause_ids:
            status = "skipped_out_of_scope"
        elif clause.clause_id in mapped_clause_ids:
            status = "mapped"
        else:
            status = "no_statutory_match"
        updated_clauses.append(clause.model_copy(update={"legal_mapping_status": status}))

    return MappingResult(
        statute_slug=tree.slug,
        clauses=updated_clauses,
        clause_links=all_links,
        leaf_assessments=leaf_assessments,
        leaf_counts_by_status=count_leaves_by_status(leaf_assessments),
    )
