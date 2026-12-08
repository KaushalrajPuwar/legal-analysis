import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowUpRight, Search, X } from "lucide-react";
import { formatConfidence, SCOPE_META } from "../format";
import type { ClauseScope, ClauseStatuteLink, PolicyClause } from "../types";

interface ClausesInspectorProps {
  clauses: PolicyClause[];
  clauseLinks: ClauseStatuteLink[];
  clauseCountsByScope: Record<string, number>;
  highlightedClauseId: string | null;
  onInspectLeaf: (nodeId: string) => void;
}

const SCOPE_ORDER: ClauseScope[] = [
  "applicable_disclosure",
  "definition_or_glossary",
  "foreign_jurisdiction_only",
  "boilerplate_or_navigation",
];

export function ClausesInspector({
  clauses,
  clauseLinks,
  clauseCountsByScope,
  highlightedClauseId,
  onInspectLeaf,
}: ClausesInspectorProps) {
  const [scopeFilter, setScopeFilter] = useState<string>("all");
  const [mappingFilter, setMappingFilter] = useState<string>("all");
  const [query, setQuery] = useState("");
  const rowRefs = useRef<Record<string, HTMLElement | null>>({});

  useEffect(() => {
    if (!highlightedClauseId) return;
    setScopeFilter("all");
    setMappingFilter("all");
    setQuery("");
    const timer = window.setTimeout(() => {
      rowRefs.current[highlightedClauseId]?.scrollIntoView({
        behavior: "smooth",
        block: "center",
      });
    }, 60);
    return () => window.clearTimeout(timer);
  }, [highlightedClauseId]);

  const linksByClause = useMemo(() => {
    const map = new Map<string, ClauseStatuteLink[]>();
    for (const link of clauseLinks) {
      const list = map.get(link.clause_id) ?? [];
      list.push(link);
      map.set(link.clause_id, list);
    }
    return map;
  }, [clauseLinks]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return clauses.filter((clause) => {
      if (scopeFilter !== "all" && clause.scope !== scopeFilter) return false;
      if (mappingFilter !== "all" && clause.legal_mapping_status !== mappingFilter) return false;
      if (q) {
        const hay = `${clause.clause_id} ${clause.source_span.section ?? ""} ${clause.source_span.section_path.join(" ")} ${clause.source_span.quote}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [clauses, scopeFilter, mappingFilter, query]);

  return (
    <div className="space-y-4">
      {/* Filter Toolbar */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => setScopeFilter("all")}
            className={[
              "rounded-[6px] border px-2.5 py-1.5 text-[12px] font-medium transition-colors",
              scopeFilter === "all"
                ? "border-accent bg-accent text-white"
                : "border-line bg-panel text-ink-2 hover:border-line-strong",
            ].join(" ")}
          >
            All <span className="font-mono text-[11px] opacity-80 tabular ml-1">{clauses.length}</span>
          </button>
          {SCOPE_ORDER.map((scope) => {
            const count = clauseCountsByScope[scope] ?? 0;
            const active = scopeFilter === scope;
            return (
              <button
                key={scope}
                type="button"
                onClick={() => setScopeFilter(active ? "all" : scope)}
                className={[
                  "rounded-[6px] border px-2.5 py-1.5 text-[12px] font-medium transition-colors",
                  active
                    ? "border-accent bg-accent text-white"
                    : "border-line bg-panel text-ink-2 hover:border-line-strong",
                ].join(" ")}
              >
                {SCOPE_META[scope].shortLabel}{" "}
                <span className="font-mono text-[11px] opacity-80 tabular ml-1">{count}</span>
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Filter by mapping status"
            value={mappingFilter}
            onChange={(e) => setMappingFilter(e.target.value)}
            className="rounded-[6px] border border-line bg-panel px-2.5 py-1.5 text-[12px] text-ink focus:border-accent focus:outline-none"
          >
            <option value="all">All mapping states</option>
            <option value="mapped">Mapped to DPDP</option>
            <option value="no_statutory_match">No statutory match</option>
            <option value="skipped_out_of_scope">Skipped out of scope</option>
          </select>

          <div className="relative">
            <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search verbatim clauses…"
              aria-label="Search extracted policy clauses"
              className="w-[220px] rounded-[6px] border border-line bg-panel pl-8 pr-7 py-1.5 text-[12px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery("")}
                aria-label="Clear search"
                className="absolute right-2 top-1/2 -translate-y-1/2 text-ink-muted hover:text-ink"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>
      </div>

      {/* Clauses List */}
      {filtered.length === 0 ? (
        <div className="rounded-[10px] border border-line bg-panel p-8 text-center text-[14px] text-ink-muted">
          No extracted clauses match the current filters.
        </div>
      ) : (
        <div className="divide-y divide-line rounded-[10px] border border-line bg-panel overflow-hidden">
          {filtered.map((clause) => {
            const scopeInfo = SCOPE_META[clause.scope];
            const links = linksByClause.get(clause.clause_id) ?? [];
            const isHighlighted = highlightedClauseId === clause.clause_id;
            const path =
              clause.source_span.section_path.length > 0
                ? clause.source_span.section_path.join(" › ")
                : clause.source_span.section || "Document body";

            return (
              <article
                key={clause.clause_id}
                ref={(el) => {
                  rowRefs.current[clause.clause_id] = el;
                }}
                className={[
                  "p-4 sm:p-5 transition-colors",
                  isHighlighted ? "bg-accent-soft/45" : "hover:bg-ground/40",
                ].join(" ")}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2 min-w-0">
                    <span className="font-mono text-[12px] font-semibold text-ink">
                      {clause.clause_id}
                    </span>
                    <span
                      className={`rounded-[6px] px-2 py-0.5 text-[11px] font-medium ${scopeInfo.pillClass}`}
                      title={scopeInfo.description}
                    >
                      {scopeInfo.shortLabel} · {formatConfidence(clause.scope_confidence)}
                    </span>
                    <span className="text-[12px] text-ink-muted truncate max-w-[360px]" title={path}>
                      {path}
                    </span>
                  </div>

                  <div className="font-mono text-[11px] text-ink-muted tabular shrink-0">
                    chars {clause.source_span.start}–{clause.source_span.end} · {clause.unit_count}{" "}
                    {clause.unit_count === 1 ? "unit" : "units"}
                    {clause.source_span.page != null ? ` · p.${clause.source_span.page}` : ""}
                  </div>
                </div>

                <p className="mt-2.5 text-[13.5px] leading-[1.6] text-ink whitespace-pre-line">
                  {clause.source_span.quote}
                </p>

                <div className="mt-3 flex flex-wrap items-center gap-2">
                  {links.length > 0 ? (
                    <>
                      <span className="text-[11px] font-medium text-ink-muted">
                        Pinned DPDP leaves:
                      </span>
                      {links.map((link) => (
                        <button
                          key={`${link.clause_id}-${link.statute_node_id}`}
                          type="button"
                          onClick={() => onInspectLeaf(link.statute_node_id)}
                          className="inline-flex items-center gap-1 rounded-[6px] border border-accent/25 bg-accent-soft/60 px-2 py-0.5 font-mono text-[11px] font-medium text-accent hover:bg-accent hover:text-white transition-colors tabular"
                          title={`Jump to ${link.statute_citation} (Pass 5C verify ${formatConfidence(link.verified_confidence)})`}
                        >
                          <span>{link.statute_citation}</span>
                          <span className="opacity-75">
                            {formatConfidence(link.verified_confidence)}
                          </span>
                          <ArrowUpRight className="h-3 w-3" />
                        </button>
                      ))}
                    </>
                  ) : (
                    <span className="font-mono text-[11px] text-ink-muted">
                      Stage 5 status: {clause.legal_mapping_status.replace(/_/g, " ")}
                    </span>
                  )}
                </div>
              </article>
            );
          })}
        </div>
      )}
    </div>
  );
}
