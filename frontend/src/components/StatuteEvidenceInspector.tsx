import { useState } from "react";
import {
  ArrowUpRight,
  BookMarked,
  Check,
  Copy,
  FileCode2,
  Link2,
  Scale,
  ScrollText,
  X,
} from "lucide-react";
import { StatusBadge } from "./StatusBadge";
import { formatConfidence, formatInrCap, OBLIGATION_META } from "../format";
import type {
  ClauseStatuteLink,
  LeafEvidenceItem,
  StatuteDefinition,
  StatuteNode,
  StatuteTree,
} from "../types";

interface StatuteEvidenceInspectorProps {
  leaf: LeafEvidenceItem;
  statuteTree: StatuteTree | null;
  statuteIndex: Map<string, StatuteNode>;
  clauseLinks: ClauseStatuteLink[];
  onSelectLeafId: (nodeId: string) => void;
  onJumpToClause: (clauseId: string) => void;
}

export function StatuteEvidenceInspector({
  leaf,
  statuteTree,
  statuteIndex,
  clauseLinks,
  onSelectLeafId,
  onJumpToClause,
}: StatuteEvidenceInspectorProps) {
  const [openDefTerm, setOpenDefTerm] = useState<string | null>(null);
  const [previewRefNode, setPreviewRefNode] = useState<StatuteNode | null>(null);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const fullNode = statuteIndex.get(leaf.node_id) ?? null;
  const explanations =
    fullNode?.children.filter((c) => c.kind === "explanation") ?? [];
  const illustrations =
    fullNode?.children.filter((c) => c.kind === "illustration") ?? [];
  const obligationMeta =
    OBLIGATION_META[leaf.obligation_kind] ?? OBLIGATION_META.mandatory_fiduciary_obligation;

  const linksByClause = new Map<string, ClauseStatuteLink>();
  for (const link of clauseLinks) {
    if (link.statute_node_id === leaf.node_id) {
      linksByClause.set(link.clause_id, link);
    }
  }

  const activeDef: StatuteDefinition | null =
    openDefTerm && statuteTree?.definitions[openDefTerm]
      ? statuteTree.definitions[openDefTerm]
      : null;

  async function copyQuote(id: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      window.setTimeout(() => setCopiedId((prev) => (prev === id ? null : prev)), 1600);
    } catch {
      // Clipboard may be unavailable in restricted contexts.
    }
  }

  return (
    <div className="p-5 sm:p-6 space-y-6">
      {/* Leaf Header */}
      <div className="border-b border-line pb-5">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <span className="font-mono text-[13px] font-semibold text-accent">
                {leaf.citation}
              </span>
              <span className="font-mono text-[11px] rounded-[6px] bg-surface px-2 py-0.5 text-ink-2">
                {leaf.node_id}
              </span>
              {fullNode?.page_start != null && (
                <span className="font-mono text-[11px] text-ink-muted tabular">
                  Gazette p. {fullNode.page_start}
                  {fullNode.page_end && fullNode.page_end !== fullNode.page_start
                    ? `–${fullNode.page_end}`
                    : ""}
                </span>
              )}
            </div>
            <h2 className="mt-1.5 text-[20px] font-semibold tracking-[-0.02em] text-ink leading-snug">
              {leaf.section_title || leaf.citation}
            </h2>
          </div>

          <StatusBadge status={leaf.status} confidence={leaf.status_confidence} />
        </div>

        {/* Metadata tags row */}
        <div className="mt-3.5 flex flex-wrap items-center gap-2 text-[12px]">
          <span
            className="inline-flex items-center gap-1.5 rounded-[6px] border border-line bg-ground px-2.5 py-1 font-medium text-ink-2"
            title={obligationMeta.helper}
          >
            <span>{obligationMeta.shortLabel}</span>
          </span>

          {leaf.max_penalty_inr != null && (
            <span
              className="inline-flex items-center gap-1.5 rounded-[6px] border border-line bg-ground px-2.5 py-1 font-mono text-[11px] font-medium text-ink tabular"
              title={
                leaf.is_residual_penalty
                  ? "Residual Schedule Entry 7 penalty cap for breaches not enumerated separately."
                  : `Official maximum penalty under ${leaf.penalty_citation ?? "The Schedule"}`
              }
            >
              <Scale className="h-3.5 w-3.5 text-accent shrink-0" />
              <span>
                Cap {formatInrCap(leaf.max_penalty_inr)}
                {leaf.is_residual_penalty ? " (residual)" : ""}
              </span>
              {leaf.penalty_citation && (
                <span className="text-ink-muted">· {leaf.penalty_citation}</span>
              )}
            </span>
          )}

          {leaf.depends_on_rules && (
            <span
              className="inline-flex items-center gap-1.5 rounded-[6px] border border-st-partial/30 bg-st-partial-bg px-2.5 py-1 text-[11px] font-medium text-st-partial-fg"
              title={
                leaf.rule_authority_ids.length > 0
                  ? `Operational details delegated to Section 40 rules: ${leaf.rule_authority_ids.join(", ")}`
                  : "Operational details deferred to notified Section 40 rules."
              }
            >
              <ScrollText className="h-3.5 w-3.5 shrink-0" />
              <span>
                Depends on Sec. 40 rules
                {leaf.rule_authority_ids.length > 0
                  ? ` (${leaf.rule_authority_ids
                      .map((id) => id.replace("dpdp:", ""))
                      .join(", ")})`
                  : ""}
              </span>
            </span>
          )}
        </div>
      </div>

      {/* Section 1: Official Statutory Provision */}
      <div>
        <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 mb-2.5">
          <h3 className="text-[12px] font-mono font-semibold uppercase tracking-[0.06em] text-ink-muted shrink-0">
            Official DPDP Act, 2023 Text
          </h3>
          {fullNode && fullNode.tree_path.length > 0 && (
            <span className="font-mono text-[11px] text-ink-muted break-words">
              {fullNode.tree_path.join(" › ")}
            </span>
          )}
        </div>

        <div className="rounded-[8px] border border-line bg-ground/70 px-4 py-3.5 text-[14px] leading-[1.6] text-ink">
          <p className="whitespace-pre-line">{fullNode?.resolved_text ?? leaf.statute_excerpt}</p>

          {explanations.length > 0 && (
            <div className="mt-3 pt-3 border-t border-line space-y-2">
              {explanations.map((exp) => (
                <p key={exp.node_id} className="text-[13px] leading-[1.55] text-ink-2">
                  <span className="font-mono text-[11px] font-semibold uppercase tracking-[0.04em] text-accent mr-2">
                    Explanation
                  </span>
                  {exp.quote}
                </p>
              ))}
            </div>
          )}

          {illustrations.length > 0 && (
            <div className="mt-3 pt-3 border-t border-line space-y-1.5">
              <div className="font-mono text-[11px] font-semibold uppercase tracking-[0.04em] text-ink-muted">
                Illustrations
              </div>
              {illustrations.map((ill) => (
                <p key={ill.node_id} className="text-[13px] leading-[1.5] text-ink-2">
                  {ill.quote}
                </p>
              ))}
            </div>
          )}
        </div>

        {/* Clickable Section 2 Defined Terms & Cross-References */}
        {fullNode &&
          (fullNode.defined_terms.length > 0 || fullNode.cross_references.length > 0) && (
            <div className="mt-3 space-y-2.5">
              {fullNode.defined_terms.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="inline-flex items-center gap-1 text-[11px] font-medium text-ink-muted mr-1">
                    <BookMarked className="h-3 w-3" />
                    <span>Sec. 2 terms:</span>
                  </span>
                  {fullNode.defined_terms.map((term) => {
                    const isSelected = openDefTerm === term;
                    return (
                      <button
                        key={term}
                        type="button"
                        onClick={() => {
                          setPreviewRefNode(null);
                          setOpenDefTerm(isSelected ? null : term);
                        }}
                        className={[
                          "rounded-[6px] border px-2 py-0.5 text-[11px] font-medium transition-colors",
                          isSelected
                            ? "border-accent bg-accent text-white"
                            : "border-line bg-panel text-ink-2 hover:border-accent hover:text-accent",
                        ].join(" ")}
                      >
                        “{term}”
                      </button>
                    );
                  })}
                </div>
              )}

              {fullNode.cross_references.length > 0 && (
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="inline-flex items-center gap-1 text-[11px] font-medium text-ink-muted mr-1">
                    <Link2 className="h-3 w-3" />
                    <span>Cross-refs:</span>
                  </span>
                  {fullNode.cross_references.map((ref, idx) => {
                    const target = statuteIndex.get(ref.target_id);
                    const canJump = Boolean(target?.is_mappable_leaf);
                    return (
                      <button
                        key={`${ref.target_id}-${idx}`}
                        type="button"
                        onClick={() => {
                          setOpenDefTerm(null);
                          if (canJump) {
                            onSelectLeafId(ref.target_id);
                          } else if (target) {
                            setPreviewRefNode((prev) =>
                              prev?.node_id === target.node_id ? null : target,
                            );
                          }
                        }}
                        className="inline-flex items-center gap-1 rounded-[6px] border border-line bg-panel px-2 py-0.5 font-mono text-[11px] text-accent hover:border-accent hover:bg-accent-soft/50 transition-colors"
                        title={
                          canJump
                            ? `Jump to ${ref.target_citation}${ref.target_summary ? ` — ${ref.target_summary}` : ""}`
                            : `Preview ${ref.target_citation}${ref.target_summary ? ` — ${ref.target_summary}` : ""}`
                        }
                      >
                        <span>{ref.target_citation}</span>
                        {canJump && <ArrowUpRight className="h-3 w-3" />}
                      </button>
                    );
                  })}
                </div>
              )}

              {/* Inline Section 2 Definition Drawer */}
              {activeDef && (
                <div className="rounded-[8px] border border-accent/30 bg-accent-soft/45 px-3.5 py-3 text-[13px]">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-accent">
                      “{activeDef.term}” · {activeDef.citation}
                    </span>
                    <button
                      type="button"
                      onClick={() => setOpenDefTerm(null)}
                      aria-label="Close definition"
                      className="rounded p-0.5 text-ink-muted hover:text-ink"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <p className="mt-1 leading-[1.55] text-ink">{activeDef.definition}</p>
                </div>
              )}

              {/* Inline Cross-Reference Preview (for non-mappable targets like Sec 2 or Sec 40) */}
              {previewRefNode && (
                <div className="rounded-[8px] border border-accent/30 bg-accent-soft/45 px-3.5 py-3 text-[13px]">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono font-semibold text-accent">
                      {previewRefNode.citation}
                      {previewRefNode.title ? ` — ${previewRefNode.title}` : ""}
                    </span>
                    <button
                      type="button"
                      onClick={() => setPreviewRefNode(null)}
                      aria-label="Close cross-reference preview"
                      className="rounded p-0.5 text-ink-muted hover:text-ink"
                    >
                      <X className="h-3.5 w-3.5" />
                    </button>
                  </div>
                  <p className="mt-1 leading-[1.55] text-ink whitespace-pre-line">
                    {previewRefNode.resolved_text || previewRefNode.quote}
                  </p>
                </div>
              )}
            </div>
          )}
      </div>

      {/* Section 2: Matched Policy Clauses (Verbatim Evidence) */}
      <div>
        <div className="flex items-center justify-between gap-2 mb-3">
          <h3 className="text-[12px] font-mono font-semibold uppercase tracking-[0.06em] text-ink-muted">
            Matched Policy Evidence ({leaf.matched_clauses.length})
          </h3>
          {leaf.status_confidence != null && (
            <span className="font-mono text-[11px] text-ink-muted tabular">
              Pass 5C leaf posture p={leaf.status_confidence.toFixed(2)}
            </span>
          )}
        </div>

        {leaf.matched_clauses.length === 0 ? (
          <div className="rounded-[8px] border border-dashed border-line-strong bg-ground/50 px-5 py-6">
            <div className="text-[14px] font-medium text-ink">
              No matching policy clause detected for {leaf.citation}
            </div>
            <p className="mt-1 text-[13px] leading-[1.5] text-ink-muted max-w-[64ch]">
              {leaf.obligation_kind === "permissive_ground_or_exemption"
                ? "This is a permissive statutory ground or exemption. Many privacy policies do not invoke it; absence is completely normal."
                : leaf.obligation_kind === "conditional_sdf_obligation"
                  ? "Section 10 applies only to entities notified by the Central Government as Significant Data Fiduciaries."
                  : leaf.obligation_kind === "user_duty"
                    ? "Section 15 places duties on Data Principals rather than requiring a company policy disclosure."
                    : "No clause in the submitted text passed Stage 5 verification for this provision. Absence from this document is not a legal determination of omission or breach — the practice may live in a separate terms page, in-app notice, or product workflow."}
            </p>
          </div>
        ) : (
          <div className="space-y-3">
            {leaf.matched_clauses.map((mc) => {
              const link = linksByClause.get(mc.clause_id);
              const breadcrumb =
                mc.section_path.length > 0
                  ? mc.section_path.join(" › ")
                  : mc.section || "Document body";

              return (
                <article
                  key={mc.clause_id}
                  className="rounded-[8px] border border-line bg-panel p-4"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2 pb-2.5 border-b border-line/80">
                    <div className="flex flex-wrap items-center gap-2 min-w-0">
                      <button
                        type="button"
                        onClick={() => onJumpToClause(mc.clause_id)}
                        className="inline-flex items-center gap-1 rounded-[6px] bg-accent-soft px-2 py-0.5 font-mono text-[11px] font-semibold text-accent hover:bg-accent hover:text-white transition-colors"
                        title="Inspect this clause in the Stage 3 Policy Clauses tab"
                      >
                        <FileCode2 className="h-3 w-3" />
                        <span>{mc.clause_id}</span>
                      </button>
                      <span className="text-[12px] text-ink-2 truncate max-w-[360px]" title={breadcrumb}>
                        {breadcrumb}
                      </span>
                    </div>

                    <div className="flex items-center gap-2 shrink-0">
                      <span className="font-mono text-[11px] text-ink-muted tabular">
                        chars {mc.start}–{mc.end}
                        {mc.page != null ? ` · p.${mc.page}` : ""}
                      </span>
                      <button
                        type="button"
                        onClick={() => void copyQuote(mc.clause_id, mc.quote)}
                        className="inline-flex items-center gap-1 rounded-[6px] border border-line px-2 py-0.5 text-[11px] text-ink-2 hover:bg-surface"
                        title="Copy verbatim policy quote"
                      >
                        {copiedId === mc.clause_id ? (
                          <>
                            <Check className="h-3 w-3 text-st-addressed" />
                            <span>Copied</span>
                          </>
                        ) : (
                          <>
                            <Copy className="h-3 w-3" />
                            <span>Copy</span>
                          </>
                        )}
                      </button>
                    </div>
                  </div>

                  {/* Verbatim Quote */}
                  <blockquote className="mt-3 border-l-2 border-accent pl-3.5 text-[14px] leading-[1.6] text-ink whitespace-pre-line">
                    {mc.quote}
                  </blockquote>

                  {/* 3-Pass Kev Confidence Trace */}
                  <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 pt-2.5 border-t border-line/70 font-mono text-[11px] text-ink-muted tabular">
                    {link ? (
                      <>
                        <span>
                          Pass 5A section:{" "}
                          <strong className="text-ink font-semibold">
                            {formatConfidence(link.section_confidence)}
                          </strong>
                        </span>
                        <span>
                          Pass 5B leaf:{" "}
                          <strong className="text-ink font-semibold">
                            {formatConfidence(link.leaf_confidence)}
                          </strong>
                        </span>
                        <span>
                          Pass 5C verify:{" "}
                          <strong className="text-accent font-semibold">
                            {formatConfidence(link.verified_confidence)}
                          </strong>
                        </span>
                      </>
                    ) : (
                      <span>
                        Pass 5C verify:{" "}
                        <strong className="text-accent font-semibold">
                          {formatConfidence(mc.verified_confidence)}
                        </strong>
                      </span>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
