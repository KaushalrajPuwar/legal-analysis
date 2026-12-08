import { useMemo, useState } from "react";
import { ArrowRight, Scale, ScrollText } from "lucide-react";
import { StatusBadge } from "./StatusBadge";
import { formatInrCap } from "../format";
import type { ReviewHighlight } from "../types";

interface PriorityReviewQueueProps {
  highlights: ReviewHighlight[];
  onInspectLeaf: (nodeId: string) => void;
}

const CATEGORY_LABELS: Record<string, string> = {
  all: "All priorities",
  potential_conflict: "Potential conflicts",
  mandatory_not_found: "Mandatory not found",
  mandatory_needs_review: "Partial / unclear",
};

export function PriorityReviewQueue({
  highlights,
  onInspectLeaf,
}: PriorityReviewQueueProps) {
  const [category, setCategory] = useState<string>("all");

  const counts = useMemo(() => {
    const map: Record<string, number> = {
      all: highlights.length,
      potential_conflict: 0,
      mandatory_not_found: 0,
      mandatory_needs_review: 0,
    };
    for (const h of highlights) {
      map[h.category] = (map[h.category] ?? 0) + 1;
    }
    return map;
  }, [highlights]);

  const filtered = useMemo(() => {
    if (category === "all") return highlights;
    return highlights.filter((h) => h.category === category);
  }, [highlights, category]);

  if (highlights.length === 0) {
    return (
      <div className="rounded-[10px] border border-line bg-panel p-8 text-center">
        <h3 className="text-[16px] font-semibold text-ink">No review highlights queued</h3>
        <p className="mt-1 text-[13px] text-ink-muted">
          No potential conflicts or unaddressed mandatory provisions were flagged for manual review.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          {(["all", "potential_conflict", "mandatory_not_found", "mandatory_needs_review"] as const).map(
            (key) => {
              const active = category === key;
              return (
                <button
                  key={key}
                  type="button"
                  onClick={() => setCategory(key)}
                  className={[
                    "inline-flex items-center gap-1.5 rounded-[6px] border px-3 py-1.5 text-[12px] font-medium transition-colors",
                    active
                      ? "border-accent bg-accent text-white"
                      : "border-line bg-panel text-ink-2 hover:border-line-strong hover:text-ink",
                  ].join(" ")}
                >
                  <span>{CATEGORY_LABELS[key]}</span>
                  <span className="font-mono text-[11px] opacity-80 tabular">
                    {counts[key] ?? 0}
                  </span>
                </button>
              );
            },
          )}
        </div>

        <p className="text-[12px] text-ink-muted">
          Ranked by posture urgency, then Parliament’s official Schedule cap.
        </p>
      </div>

      <div className="divide-y divide-line rounded-[10px] border border-line bg-panel overflow-hidden">
        {filtered.map((item) => (
          <div
            key={item.node_id}
            className="p-4 sm:p-5 hover:bg-ground/50 transition-colors"
          >
            <div className="flex flex-col md:flex-row md:items-start justify-between gap-3">
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-mono text-[12px] font-semibold text-ink-muted tabular">
                    #{String(item.priority_rank).padStart(2, "0")}
                  </span>
                  <span className="font-mono text-[13px] font-semibold text-accent">
                    {item.citation}
                  </span>
                  <span className="text-[14px] font-semibold text-ink">
                    {item.section_title || item.citation}
                  </span>
                  <StatusBadge
                    status={item.status}
                    compact
                    confidence={item.status_confidence}
                  />
                </div>

                <p className="mt-2 text-[13px] leading-[1.55] text-ink-2 max-w-[78ch]">
                  {item.reason}
                </p>

                <div className="mt-2.5 flex flex-wrap items-center gap-3 text-[11px]">
                  {item.max_penalty_inr != null && (
                    <span className="inline-flex items-center gap-1 font-mono font-medium text-ink tabular">
                      <Scale className="h-3.5 w-3.5 text-accent" />
                      <span>
                        Cap {formatInrCap(item.max_penalty_inr)}
                        {item.penalty_citation ? ` (${item.penalty_citation})` : ""}
                      </span>
                    </span>
                  )}
                  {item.depends_on_rules && (
                    <span className="inline-flex items-center gap-1 text-st-partial-fg font-medium">
                      <ScrollText className="h-3.5 w-3.5" />
                      <span>Sec. 40 rules pending</span>
                    </span>
                  )}
                </div>

                {item.matched_clauses.length > 0 && (
                  <div className="mt-3 space-y-2">
                    {item.matched_clauses.slice(0, 2).map((mc) => (
                      <blockquote
                        key={mc.clause_id}
                        className="border-l-2 border-line-strong pl-3 text-[12.5px] leading-[1.5] text-ink-2"
                      >
                        <span className="font-mono text-[11px] font-semibold text-accent mr-2">
                          [{mc.clause_id}]
                        </span>
                        “
                        {mc.quote.length > 260
                          ? `${mc.quote.slice(0, 257).trimEnd()}…`
                          : mc.quote}
                        ”
                      </blockquote>
                    ))}
                  </div>
                )}
              </div>

              <div className="shrink-0">
                <button
                  type="button"
                  onClick={() => onInspectLeaf(item.node_id)}
                  className="inline-flex items-center gap-1.5 rounded-[6px] border border-line bg-panel px-3 py-1.5 text-[12px] font-medium text-accent hover:border-accent hover:bg-accent-soft/50 transition-colors"
                >
                  <span>Inspect in tree</span>
                  <ArrowRight className="h-3.5 w-3.5" />
                </button>
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
