"""Stage 6: Deterministic DPDP statutory tree roll-up and Markdown evidence report.

Input:
    - Stage 3 ``clauses`` (verbatim-anchored)
    - Stage 5 ``clause_links`` and 62 ``leaf_assessments``
    - Stage 4 ``StatuteTree`` (``dpdp-act-2023``)

Processing (100% deterministic — zero LLM/Kev calls):
    1. Separate statutory leaves into 4 distinct obligation polarities so permissive
       grounds/exemptions and conditional Significant Data Fiduciary obligations never
       inflate mandatory obligation counts.
    2. Roll leaf assessments up into Chapters II-IV -> Sections -> Hydrated Leaves,
       attaching each leaf's verbatim statutory excerpt and matched policy quotes.
    3. Rank ``review_highlights`` by posture urgency and Parliament's official Schedule
       penalty weights (replacing ad-hoc severity heuristics).
    4. Render a clean, citizen-readable Markdown evidence report strictly from verified
       records — never issuing legal verdicts or blended compliance percentages.
"""

from __future__ import annotations

from app.domain import (
    AnalysisReport,
    ChapterRollup,
    ClauseStatuteLink,
    LeafCoverageStatus,
    LeafEvidenceItem,
    MatchedClauseEvidence,
    PolarityBucketSummary,
    PolicyClause,
    ReportRollup,
    ReviewHighlight,
    SectionRollup,
    SectionRollupStatus,
    StatuteLeafAssessment,
)
from app.statute import ObligationKind, StatuteNodeKind, StatuteTree, get_dpdp_tree

MAX_EXCERPT_CHARS = 280


def _excerpt(text: str, limit: int = MAX_EXCERPT_CHARS) -> str:
    compact = " ".join(text.split())
    return compact if len(compact) <= limit else compact[: limit - 3].rstrip() + "..."


def format_inr(amount: int | None) -> str:
    """Format an INR integer into readable Indian currency units (crore / INR)."""
    if amount is None:
        return "Not specified"
    crore = 10_000_000
    if amount >= crore and amount % crore == 0:
        return f"INR {amount // crore} crore"
    return f"INR {amount:,}"


def _build_polarity_summary(
    obligation_kind: ObligationKind,
    assessments: list[StatuteLeafAssessment],
) -> PolarityBucketSummary:
    subset = [a for a in assessments if a.obligation_kind == obligation_kind.value]
    return PolarityBucketSummary(
        obligation_kind=obligation_kind.value,
        total=len(subset),
        addressed=sum(1 for a in subset if a.status is LeafCoverageStatus.ADDRESSED),
        partially_addressed=sum(1 for a in subset if a.status is LeafCoverageStatus.PARTIALLY_ADDRESSED),
        potential_conflict=sum(1 for a in subset if a.status is LeafCoverageStatus.POTENTIAL_CONFLICT),
        unclear_abstain=sum(1 for a in subset if a.status is LeafCoverageStatus.UNCLEAR_ABSTAIN),
        not_found_in_document=sum(1 for a in subset if a.status is LeafCoverageStatus.NOT_FOUND),
    )


def _rollup_section_status(leaves: list[LeafEvidenceItem]) -> tuple[SectionRollupStatus, bool]:
    """Compute a section's rolled-up posture without hiding conflicts or penalising permissive sections."""
    mandatory_or_sdf = [
        leaf
        for leaf in leaves
        if leaf.obligation_kind
        in {ObligationKind.MANDATORY_FIDUCIARY.value, ObligationKind.CONDITIONAL_SDF.value}
    ]
    is_mandatory_section = bool(mandatory_or_sdf)
    active = mandatory_or_sdf if is_mandatory_section else leaves
    statuses = [leaf.status for leaf in active]

    if LeafCoverageStatus.POTENTIAL_CONFLICT in statuses:
        return SectionRollupStatus.POTENTIAL_CONFLICT, is_mandatory_section

    if not is_mandatory_section:
        if any(st is not LeafCoverageStatus.NOT_FOUND for st in statuses):
            return SectionRollupStatus.REFERENCED, False
        return SectionRollupStatus.NOT_REFERENCED, False

    if all(st is LeafCoverageStatus.ADDRESSED for st in statuses):
        return SectionRollupStatus.ADDRESSED, True
    if all(st is LeafCoverageStatus.NOT_FOUND for st in statuses):
        return SectionRollupStatus.NOT_FOUND, True
    if all(st in {LeafCoverageStatus.UNCLEAR_ABSTAIN, LeafCoverageStatus.NOT_FOUND} for st in statuses):
        return SectionRollupStatus.UNCLEAR_ABSTAIN, True
    return SectionRollupStatus.PARTIALLY_ADDRESSED, True


def _count_statuses(items: list[LeafEvidenceItem]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for item in items:
        key = item.status.value
        counts[key] = counts.get(key, 0) + 1
    return counts


def _highlight_reason(item: LeafEvidenceItem) -> str:
    penalty_note = (
        f" (statutory cap: {format_inr(item.max_penalty_inr)} under {item.penalty_citation})"
        if item.max_penalty_inr is not None and item.penalty_citation
        else ""
    )
    rules_note = " Operational details also depend on notified Section 40 rules." if item.depends_on_rules else ""

    if item.status is LeafCoverageStatus.POTENTIAL_CONFLICT:
        return (
            f"Quoted policy language may conflict with {item.citation}{penalty_note}; "
            f"manual review is recommended.{rules_note}"
        )
    if item.status is LeafCoverageStatus.NOT_FOUND:
        return (
            f"No matching policy clause was detected for mandatory provision {item.citation}{penalty_note}; "
            f"absence from this document is not a legal determination.{rules_note}"
        )
    if item.status is LeafCoverageStatus.PARTIALLY_ADDRESSED:
        return (
            f"Matched policy text only partially covers {item.citation}{penalty_note}; "
            f"check whether key statutory elements are omitted.{rules_note}"
        )
    return (
        f"Matched policy text for {item.citation}{penalty_note} was too general or indirect to assess "
        f"reliably (abstained).{rules_note}"
    )


def build_report_rollup(
    clauses: list[PolicyClause],
    clause_links: list[ClauseStatuteLink],
    leaf_assessments: list[StatuteLeafAssessment],
    tree: StatuteTree,
) -> ReportRollup | None:
    """Roll Stage 5 flat leaf assessments into Chapters II-IV -> Sections -> Hydrated Leaves."""
    if not leaf_assessments:
        return None

    clauses_by_id = {c.clause_id: c for c in clauses}
    assessment_by_leaf = {a.node_id: a for a in leaf_assessments}
    link_conf_by_pair = {
        (link.clause_id, link.statute_node_id): link.verified_confidence for link in clause_links
    }
    node_index = tree.node_index()

    chapters_out: list[ChapterRollup] = []
    all_hydrated_leaves: list[LeafEvidenceItem] = []

    for ch in tree.root.children:
        if ch.kind is not StatuteNodeKind.CHAPTER:
            continue
        section_rollups: list[SectionRollup] = []
        chapter_leaves: list[LeafEvidenceItem] = []

        for sec in ch.children:
            if sec.kind is not StatuteNodeKind.SECTION:
                continue

            sec_leaf_ids: list[str] = []

            def _walk_ids(node, out: list[str]) -> None:
                if node.is_mappable_leaf and node.node_id in assessment_by_leaf:
                    out.append(node.node_id)
                for child in node.children:
                    _walk_ids(child, out)

            _walk_ids(sec, sec_leaf_ids)
            if not sec_leaf_ids:
                continue

            hydrated_leaves: list[LeafEvidenceItem] = []
            for leaf_id in sec_leaf_ids:
                assessment = assessment_by_leaf[leaf_id]
                statute_node = node_index[leaf_id]
                matched: list[MatchedClauseEvidence] = []
                for cid in assessment.matched_clause_ids:
                    clause = clauses_by_id.get(cid)
                    if clause is None:
                        continue
                    matched.append(
                        MatchedClauseEvidence(
                            clause_id=cid,
                            section=clause.source_span.section,
                            section_path=list(clause.source_span.section_path),
                            page=clause.source_span.page,
                            start=clause.source_span.start,
                            end=clause.source_span.end,
                            quote=clause.source_span.quote,
                            verified_confidence=link_conf_by_pair.get((cid, leaf_id), 0.0),
                        )
                    )
                hydrated_leaves.append(
                    LeafEvidenceItem(
                        node_id=assessment.node_id,
                        citation=assessment.citation,
                        section_title=assessment.section_title or sec.title,
                        obligation_kind=assessment.obligation_kind,
                        status=assessment.status,
                        status_confidence=assessment.status_confidence,
                        statute_excerpt=_excerpt(statute_node.resolved_text),
                        depends_on_rules=assessment.depends_on_rules,
                        rule_authority_ids=list(assessment.rule_authority_ids),
                        max_penalty_inr=assessment.max_penalty_inr,
                        penalty_citation=assessment.penalty_citation,
                        is_residual_penalty=assessment.is_residual_penalty,
                        matched_clauses=matched,
                    )
                )

            sec_status, is_mandatory_sec = _rollup_section_status(hydrated_leaves)
            penalties = [lf.max_penalty_inr for lf in hydrated_leaves if lf.max_penalty_inr is not None]
            section_rollups.append(
                SectionRollup(
                    section_id=sec.node_id,
                    citation=sec.citation,
                    title=sec.title,
                    status=sec_status,
                    is_mandatory_section=is_mandatory_sec,
                    counts_by_status=_count_statuses(hydrated_leaves),
                    max_penalty_inr=max(penalties) if penalties else None,
                    leaves=hydrated_leaves,
                )
            )
            chapter_leaves.extend(hydrated_leaves)
            all_hydrated_leaves.extend(hydrated_leaves)

        if section_rollups:
            chapters_out.append(
                ChapterRollup(
                    chapter_id=ch.node_id,
                    citation=ch.citation,
                    title=ch.title,
                    counts_by_status=_count_statuses(chapter_leaves),
                    sections=section_rollups,
                )
            )

    # Prioritise items needing human review by urgency tier and official Schedule penalty cap.
    ranked_candidates: list[tuple[int, int, int, str, LeafEvidenceItem]] = []
    for order_idx, item in enumerate(all_hydrated_leaves):
        penalty_sort = -(item.max_penalty_inr or 0)
        if item.status is LeafCoverageStatus.POTENTIAL_CONFLICT:
            ranked_candidates.append((0, penalty_sort, order_idx, "potential_conflict", item))
        elif (
            item.obligation_kind == ObligationKind.MANDATORY_FIDUCIARY.value
            and item.status is LeafCoverageStatus.NOT_FOUND
        ):
            ranked_candidates.append((1, penalty_sort, order_idx, "mandatory_not_found", item))
        elif (
            item.obligation_kind == ObligationKind.MANDATORY_FIDUCIARY.value
            and item.status in {LeafCoverageStatus.PARTIALLY_ADDRESSED, LeafCoverageStatus.UNCLEAR_ABSTAIN}
        ):
            ranked_candidates.append((2, penalty_sort, order_idx, "mandatory_needs_review", item))

    ranked_candidates.sort(key=lambda row: (row[0], row[1], row[2]))
    highlights = [
        ReviewHighlight(
            priority_rank=rank,
            category=category,
            node_id=item.node_id,
            citation=item.citation,
            section_title=item.section_title,
            obligation_kind=item.obligation_kind,
            status=item.status,
            status_confidence=item.status_confidence,
            max_penalty_inr=item.max_penalty_inr,
            penalty_citation=item.penalty_citation,
            depends_on_rules=item.depends_on_rules,
            reason=_highlight_reason(item),
            matched_clauses=item.matched_clauses,
        )
        for rank, (_tier, _pen, _idx, category, item) in enumerate(ranked_candidates, start=1)
    ]

    return ReportRollup(
        statute_slug=tree.slug,
        statute_title=tree.title,
        mandatory=_build_polarity_summary(ObligationKind.MANDATORY_FIDUCIARY, leaf_assessments),
        conditional_sdf=_build_polarity_summary(ObligationKind.CONDITIONAL_SDF, leaf_assessments),
        permissive_or_exemption=_build_polarity_summary(ObligationKind.PERMISSIVE_OR_EXEMPTION, leaf_assessments),
        user_duty=_build_polarity_summary(ObligationKind.USER_DUTY, leaf_assessments),
        chapters=chapters_out,
        review_highlights=highlights,
    )


def render_markdown_report(
    report: AnalysisReport,
    *,
    statute_tree: StatuteTree | None = None,
    max_highlights: int = 12,
) -> str:
    """Deterministically render an ``AnalysisReport`` into citizen-readable Markdown."""
    meta = report.metadata
    title = meta.title or "Untitled Policy Document"
    rollup = report.rollup
    if rollup is None and report.leaf_assessments:
        rollup = build_report_rollup(
            report.clauses,
            report.clause_links,
            report.leaf_assessments,
            statute_tree or get_dpdp_tree(),
        )

    lines: list[str] = [
        f"# DPDP Act, 2023 Policy Analysis: {title}",
        "",
        "| Field | Value |",
        "|---|---|",
        f"| Analysis ID | `{report.analysis_id}` |",
        f"| Document Kind | `{meta.document_kind.value}` |",
        f"| Publisher | {meta.publisher or 'Unknown'} |",
        f"| Effective Date | {meta.effective_date or 'Not detected'} |",
        f"| Source | {meta.source_url or meta.source_type} |",
        f"| Expires At (UTC) | `{report.expires_at}` |",
        "",
        "## Overview",
        "",
        report.summary,
        "",
    ]

    if meta.warnings:
        lines.append("## Document Warnings & Scope Notes")
        lines.append("")
        for warning in meta.warnings:
            lines.append(f"- {warning}")
        lines.append("")

    if rollup is not None:
        lines.extend(
            [
                "## Statutory Coverage by Obligation Polarity",
                "",
                "Leaves are grouped by statutory role so permissive grounds and conditional obligations "
                "are never conflated with mandatory Data Fiduciary obligations.",
                "",
                "| Statutory Category | Total | Addressed | Partial | Potential Conflict | Unclear | Not Found |",
                "|---|---:|---:|---:|---:|---:|---:|",
            ]
        )
        rows = [
            ("Mandatory Fiduciary Obligations & Rights", rollup.mandatory),
            ("Conditional Significant Data Fiduciary (Sec 10)", rollup.conditional_sdf),
            ("Permissive Grounds & Exemptions (Sec 7, 16, 17…)", rollup.permissive_or_exemption),
            ("Data Principal Duties (Sec 15)", rollup.user_duty),
        ]
        for label, bucket in rows:
            lines.append(
                f"| {label} | {bucket.total} | {bucket.addressed} | {bucket.partially_addressed} | "
                f"{bucket.potential_conflict} | {bucket.unclear_abstain} | {bucket.not_found_in_document} |"
            )
        lines.append("")

        if rollup.review_highlights:
            shown = rollup.review_highlights[:max_highlights]
            lines.extend(
                [
                    f"## Priority Review Highlights (Top {len(shown)} of {len(rollup.review_highlights)})",
                    "",
                ]
            )
            for item in shown:
                cap = format_inr(item.max_penalty_inr) if item.max_penalty_inr is not None else "—"
                rules_badge = " · `depends_on_rules`" if item.depends_on_rules else ""
                lines.append(
                    f"### {item.priority_rank}. {item.citation} — {item.section_title or item.citation} "
                    f"(`{item.status.value}` · Cap: {cap}{rules_badge})"
                )
                lines.append("")
                lines.append(item.reason)
                lines.append("")
                for mc in item.matched_clauses:
                    path = " > ".join(mc.section_path) if mc.section_path else (mc.section or "Document")
                    lines.append(
                        f"> **[{mc.clause_id}]** ({path}, verify={mc.verified_confidence:.2f}): "
                        f"{_excerpt(mc.quote, 320)}"
                    )
                    lines.append("")

        lines.extend(["## DPDP Act, 2023 Statutory Tree Roll-Up", ""])
        for chapter in rollup.chapters:
            lines.append(f"### {chapter.citation}: {chapter.title or ''}".rstrip())
            lines.append("")
            for section in chapter.sections:
                cap_txt = f" · Max cap: {format_inr(section.max_penalty_inr)}" if section.max_penalty_inr else ""
                lines.append(
                    f"#### {section.citation}: {section.title or section.citation} "
                    f"— `{section.status.value}`{cap_txt}"
                )
                lines.append("")
                for leaf in section.leaves:
                    conf_txt = f" (p={leaf.status_confidence:.2f})" if leaf.status_confidence is not None else ""
                    rules_txt = " · rules pending (Sec 40)" if leaf.depends_on_rules else ""
                    lines.append(
                        f"- **{leaf.citation}** (`{leaf.status.value}`{conf_txt} · `{leaf.obligation_kind}`"
                        f"{rules_txt})"
                    )
                    if leaf.matched_clauses:
                        for mc in leaf.matched_clauses:
                            path = " > ".join(mc.section_path) if mc.section_path else (mc.section or "Document")
                            lines.append(
                                f"  - Policy `{mc.clause_id}` ({path}): \"{_excerpt(mc.quote, 220)}\""
                            )
                lines.append("")

    if report.clause_counts_by_scope:
        lines.extend(["## Extracted Policy Clauses by Scope", ""])
        for scope_name, count in sorted(report.clause_counts_by_scope.items()):
            lines.append(f"- `{scope_name}`: {count}")
        lines.append("")

    lines.extend(["## Limitations", ""])
    for note in report.limitations:
        lines.append(f"- {note}")
    lines.append("")
    return "\n".join(lines)
