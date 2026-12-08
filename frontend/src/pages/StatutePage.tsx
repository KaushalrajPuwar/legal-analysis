import { useEffect, useMemo, useState } from "react";
import {
  ArrowUpRight,
  BookMarked,
  ChevronDown,
  ChevronRight,
  ExternalLink,
  GitBranch,
  Link2,
  Scale,
  ScrollText,
  Search,
  X,
} from "lucide-react";
import { fetchStatuteTree, indexStatuteNodes } from "../api";
import { formatInrCap, OBLIGATION_META } from "../format";
import type { StatuteDefinition, StatuteNode, StatuteTree } from "../types";

type StatuteTab = "tree" | "definitions" | "schedule";

function collectLeafNodes(node: StatuteNode): StatuteNode[] {
  const out: StatuteNode[] = [];
  const walk = (n: StatuteNode) => {
    if (n.is_mappable_leaf) {
      out.push(n);
      return;
    }
    for (const child of n.children) {
      walk(child);
    }
  };
  walk(node);
  return out;
}

function collectDisplayChildren(section: StatuteNode): StatuteNode[] {
  const leaves = collectLeafNodes(section);
  if (leaves.length > 0) return leaves;
  return section.children.filter(
    (c) => c.kind === "subsection" || c.kind === "clause" || c.kind === "schedule_entry",
  );
}

export function StatutePage() {
  const [tree, setTree] = useState<StatuteTree | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [tab, setTab] = useState<StatuteTab>("tree");
  const [selectedId, setSelectedId] = useState<string>("dpdp:s8(5)");
  const [query, setQuery] = useState("");
  const [mappableOnly, setMappableOnly] = useState(false);
  const [openDefTerm, setOpenDefTerm] = useState<string | null>(null);
  const [defSearch, setDefSearch] = useState("");
  const [expandedChapters, setExpandedChapters] = useState<Record<string, boolean>>({
    "dpdp:ch2": true,
    "dpdp:ch3": true,
    "dpdp:ch4": true,
  });

  useEffect(() => {
    let mounted = true;
    fetchStatuteTree("dpdp-act-2023")
      .then((data) => {
        if (!mounted) return;
        setTree(data);
        setLoading(false);
      })
      .catch((err) => {
        if (!mounted) return;
        setError(err instanceof Error ? err.message : "Could not load DPDP Act tree.");
        setLoading(false);
      });
    return () => {
      mounted = false;
    };
  }, []);

  const nodeIndex = useMemo<Map<string, StatuteNode>>(() => {
    return tree ? indexStatuteNodes(tree) : new Map();
  }, [tree]);

  const selectedNode = useMemo(() => {
    if (!tree) return null;
    return nodeIndex.get(selectedId) ?? nodeIndex.get("dpdp:s8(5)") ?? tree.root.children[0] ?? null;
  }, [tree, nodeIndex, selectedId]);

  const chapters = useMemo(() => {
    if (!tree) return [];
    const q = query.trim().toLowerCase();

    return tree.root.children
      .filter((ch) => ch.kind === "chapter" || ch.kind === "schedule")
      .map((ch) => {
        if (ch.kind === "schedule") {
          const entries = mappableOnly ? [] : ch.children;
          const filteredEntries = q
            ? entries.filter((e) =>
                `${e.citation} ${e.quote} ${e.title ?? ""}`.toLowerCase().includes(q),
              )
            : entries;
          return { chapter: ch, sections: filteredEntries.map((e) => ({ section: e, items: [] as StatuteNode[] })) };
        }

        const sections = ch.children
          .filter((sec) => sec.kind === "section")
          .map((sec) => {
            const rawItems = mappableOnly
              ? collectLeafNodes(sec)
              : collectDisplayChildren(sec);
            const items = q
              ? rawItems.filter((item) =>
                  `${item.citation} ${item.title ?? ""} ${item.resolved_text}`
                    .toLowerCase()
                    .includes(q),
                )
              : rawItems;
            const sectionMatches =
              !q ||
              `${sec.citation} ${sec.title ?? ""} ${sec.quote}`.toLowerCase().includes(q);
            if (mappableOnly && items.length === 0) return null;
            if (!sectionMatches && items.length === 0) return null;
            return { section: sec, items };
          })
          .filter((entry): entry is { section: StatuteNode; items: StatuteNode[] } => entry !== null);

        return { chapter: ch, sections };
      })
      .filter((group) => group.sections.length > 0);
  }, [tree, query, mappableOnly]);

  const definitionsList = useMemo<StatuteDefinition[]>(() => {
    if (!tree) return [];
    const all = Object.values(tree.definitions).sort((a, b) => a.term.localeCompare(b.term));
    const q = defSearch.trim().toLowerCase();
    if (!q) return all;
    return all.filter(
      (d) => d.term.toLowerCase().includes(q) || d.definition.toLowerCase().includes(q),
    );
  }, [tree, defSearch]);

  function jumpToNode(nodeId: string) {
    const target = nodeIndex.get(nodeId);
    if (!target) return;
    setSelectedId(target.node_id);
    setOpenDefTerm(null);
    setTab("tree");
    // Expand the enclosing chapter if needed.
    const ch = tree?.root.children.find((c) => {
      const has = (n: StatuteNode): boolean =>
        n.node_id === nodeId || n.children.some(has);
      return has(c);
    });
    if (ch) {
      setExpandedChapters((prev) => ({ ...prev, [ch.node_id]: true }));
    }
  }

  if (loading) {
    return (
      <div className="mx-auto max-w-[1440px] px-4 sm:px-6 py-12">
        <div className="rounded-[10px] border border-line bg-panel p-10 text-center text-[14px] text-ink-muted">
          Loading official DPDP Act, 2023 statutory tree…
        </div>
      </div>
    );
  }

  if (error || !tree) {
    return (
      <div className="mx-auto max-w-[760px] px-4 sm:px-6 py-12">
        <div className="rounded-[10px] border border-line bg-panel p-8 text-[14px] text-st-conflict-fg">
          {error ?? "Could not load DPDP Act, 2023 statutory tree."}
        </div>
      </div>
    );
  }

  const activeDef =
    openDefTerm && tree.definitions[openDefTerm] ? tree.definitions[openDefTerm] : null;

  return (
    <div className="mx-auto max-w-[1440px] px-4 sm:px-6 py-6 sm:py-8 space-y-6">
      {/* Header */}
      <header className="flex flex-col lg:flex-row lg:items-end justify-between gap-4 border-b border-line pb-5">
        <div>
          <div className="flex flex-wrap items-center gap-2 font-mono text-[12px] text-accent">
            <span>{tree.act_number}</span>
            <span>·</span>
            <span>Assent {tree.assent_date}</span>
            <span>·</span>
            <a
              href={tree.source_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 hover:underline"
            >
              <span>Official Gazette PDF</span>
              <ExternalLink className="h-3 w-3" />
            </a>
          </div>
          <h1 className="mt-1.5 text-[26px] sm:text-[32px] font-semibold tracking-[-0.025em] leading-[1.12] text-ink">
            {tree.title}
          </h1>
          <p className="mt-1.5 text-[14px] text-ink-2 max-w-[68ch]">
            Deterministic Stage 4 AST extracted directly from the Gazette of India PDF — available
            instantly even without Kev running.
          </p>
        </div>

        <div className="grid grid-cols-3 gap-4 sm:flex sm:items-center sm:gap-5 shrink-0">
          <div className="whitespace-nowrap">
            <div className="font-mono text-[20px] font-semibold text-ink tabular">
              {tree.stats?.total_nodes ?? nodeIndex.size}
            </div>
            <div className="text-[11px] text-ink-muted">AST nodes</div>
          </div>
          <div className="hidden sm:block h-8 w-px bg-line" />
          <div className="whitespace-nowrap">
            <div className="font-mono text-[20px] font-semibold text-ink tabular">
              {tree.mappable_leaf_ids.length}
            </div>
            <div className="text-[11px] text-ink-muted">Mappable leaves</div>
          </div>
          <div className="hidden sm:block h-8 w-px bg-line" />
          <div className="whitespace-nowrap">
            <div className="font-mono text-[20px] font-semibold text-ink tabular">
              {Object.keys(tree.definitions).length}
            </div>
            <div className="text-[11px] text-ink-muted">Sec. 2 definitions</div>
          </div>
        </div>
      </header>

      {/* Tabs */}
      <div className="flex w-full min-w-0 items-center gap-1 border-b border-line overflow-x-auto pane-scroll" role="tablist">
        {(
          [
            {
              id: "tree",
              label: "Statutory Tree",
              icon: <GitBranch className="h-4 w-4" />,
              count: tree.mappable_leaf_ids.length,
            },
            {
              id: "definitions",
              label: "Section 2 Definitions",
              icon: <BookMarked className="h-4 w-4" />,
              count: Object.keys(tree.definitions).length,
            },
            {
              id: "schedule",
              label: "The Schedule (Penalties)",
              icon: <Scale className="h-4 w-4" />,
              count: tree.schedule.length,
            },
          ] as const
        ).map((item) => {
          const active = tab === item.id;
          return (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setTab(item.id)}
              className={[
                "inline-flex items-center gap-2 border-b-2 px-3.5 py-2.5 text-[14px] font-medium transition-colors whitespace-nowrap -mb-px",
                active
                  ? "border-accent text-accent"
                  : "border-transparent text-ink-2 hover:text-ink",
              ].join(" ")}
            >
              {item.icon}
              <span>{item.label}</span>
              <span className="font-mono text-[11px] rounded bg-surface px-1.5 py-0.5 text-ink-2 tabular">
                {item.count}
              </span>
            </button>
          );
        })}
      </div>

      {/* Tab 1: Full Statutory Tree */}
      {tab === "tree" && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
          {/* Left Navigator */}
          <aside className="lg:col-span-5 xl:col-span-4 rounded-[10px] border border-line bg-panel overflow-hidden lg:sticky lg:top-[72px]">
            <div className="border-b border-line bg-ground/60 p-3 space-y-2.5">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted" />
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder="Search chapters, sections, or text…"
                  aria-label="Search DPDP Act tree"
                  className="w-full rounded-[6px] border border-line bg-panel pl-8 pr-7 py-1.5 text-[12.5px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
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

              <label className="flex items-center gap-2 text-[12px] text-ink-2 select-none cursor-pointer">
                <input
                  type="checkbox"
                  checked={mappableOnly}
                  onChange={(e) => setMappableOnly(e.target.checked)}
                  className="rounded border-line-strong accent-accent"
                />
                <span>Show only Chapters II–IV mappable leaves (62)</span>
              </label>
            </div>

            <div className="pane-scroll max-h-[68vh] overflow-y-auto divide-y divide-line">
              {chapters.map(({ chapter, sections }) => {
                const isExpanded = Boolean(query.trim()) || Boolean(expandedChapters[chapter.node_id]);
                return (
                  <div key={chapter.node_id}>
                    <button
                      type="button"
                      onClick={() =>
                        setExpandedChapters((prev) => ({
                          ...prev,
                          [chapter.node_id]: !prev[chapter.node_id],
                        }))
                      }
                      className="w-full flex items-center justify-between gap-2 bg-surface/65 px-3.5 py-2.5 text-left hover:bg-surface transition-colors"
                    >
                      <div className="flex items-start gap-1.5 min-w-0">
                        {isExpanded ? (
                          <ChevronDown className="h-3.5 w-3.5 mt-0.5 text-ink-muted shrink-0" />
                        ) : (
                          <ChevronRight className="h-3.5 w-3.5 mt-0.5 text-ink-muted shrink-0" />
                        )}
                        <div className="min-w-0">
                          <div className="font-mono text-[11px] font-semibold uppercase tracking-[0.05em] text-accent">
                            {chapter.citation}
                          </div>
                          {chapter.title && (
                            <div className="text-[12px] font-semibold text-ink truncate">
                              {chapter.title}
                            </div>
                          )}
                        </div>
                      </div>
                      <span className="font-mono text-[11px] text-ink-muted tabular shrink-0">
                        {sections.length}
                      </span>
                    </button>

                    {isExpanded && (
                      <div className="divide-y divide-line/60">
                        {sections.map(({ section, items }) => {
                          const secSelected = selectedNode?.node_id === section.node_id;
                          return (
                            <div key={section.node_id} className="px-2 py-1.5">
                              <button
                                type="button"
                                onClick={() => {
                                  setSelectedId(section.node_id);
                                  setOpenDefTerm(null);
                                }}
                                className={[
                                  "w-full flex items-center justify-between gap-2 rounded-[6px] px-2.5 py-1.5 text-left transition-colors",
                                  secSelected
                                    ? "bg-accent-soft text-accent font-semibold"
                                    : "text-ink hover:bg-ground",
                                ].join(" ")}
                              >
                                <div className="min-w-0">
                                  <span className="font-mono text-[12px] font-semibold mr-2">
                                    {section.citation}
                                  </span>
                                  <span className="text-[12.5px] text-ink-2">
                                    {section.title || ""}
                                  </span>
                                </div>
                                {section.is_mappable_leaf && (
                                  <span className="font-mono text-[10px] rounded bg-accent-soft px-1.5 py-0.5 text-accent shrink-0">
                                    leaf
                                  </span>
                                )}
                              </button>

                              {items.length > 0 && (
                                <div className="mt-0.5 pl-4 space-y-0.5">
                                  {items.map((item) => {
                                    const active = selectedNode?.node_id === item.node_id;
                                    return (
                                      <button
                                        key={item.node_id}
                                        type="button"
                                        onClick={() => {
                                          setSelectedId(item.node_id);
                                          setOpenDefTerm(null);
                                        }}
                                        className={[
                                          "w-full flex items-center justify-between gap-2 rounded-[6px] px-2.5 py-1.5 text-left transition-colors border",
                                          active
                                            ? "border-accent bg-accent-soft/60 text-ink"
                                            : "border-transparent text-ink-2 hover:bg-ground",
                                        ].join(" ")}
                                      >
                                        <span className="font-mono text-[11.5px] truncate">
                                          {item.citation}
                                        </span>
                                        <div className="flex items-center gap-1 shrink-0">
                                          {item.depends_on_rules && (
                                            <span className="font-mono text-[10px] rounded bg-st-partial-bg px-1 text-st-partial-fg">
                                              R40
                                            </span>
                                          )}
                                          {item.is_mappable_leaf && (
                                            <span className="h-1.5 w-1.5 rounded-full bg-accent" />
                                          )}
                                        </div>
                                      </button>
                                    );
                                  })}
                                </div>
                              )}
                            </div>
                          );
                        })}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </aside>

          {/* Right Node Inspector */}
          <section className="lg:col-span-7 xl:col-span-8 rounded-[10px] border border-line bg-panel p-5 sm:p-6 min-h-[520px]">
            {selectedNode ? (
              <div className="space-y-5">
                <div className="border-b border-line pb-4">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-[14px] font-semibold text-accent">
                        {selectedNode.citation}
                      </span>
                      <span className="font-mono text-[11px] rounded-[6px] bg-surface px-2 py-0.5 text-ink-2">
                        {selectedNode.node_id}
                      </span>
                      <span className="font-mono text-[11px] rounded-[6px] border border-line px-2 py-0.5 text-ink-muted">
                        {selectedNode.kind}
                      </span>
                      {selectedNode.is_mappable_leaf && (
                        <span className="rounded-[6px] bg-accent-soft px-2 py-0.5 text-[11px] font-semibold text-accent">
                          Stage 5 mappable leaf
                        </span>
                      )}
                    </div>

                    <div className="font-mono text-[11px] text-ink-muted tabular">
                      {selectedNode.page_start != null && (
                        <span>
                          Gazette p. {selectedNode.page_start}
                          {selectedNode.page_end &&
                          selectedNode.page_end !== selectedNode.page_start
                            ? `–${selectedNode.page_end}`
                            : ""}{" "}
                          ·{" "}
                        </span>
                      )}
                      chars {selectedNode.start}–{selectedNode.end}
                    </div>
                  </div>

                  {selectedNode.title && (
                    <h2 className="mt-2 text-[20px] font-semibold tracking-[-0.02em] text-ink">
                      {selectedNode.title}
                    </h2>
                  )}

                  {selectedNode.tree_path.length > 0 && (
                    <p className="mt-1 font-mono text-[11.5px] text-ink-muted">
                      {selectedNode.tree_path.join(" › ")}
                    </p>
                  )}

                  <div className="mt-3 flex flex-wrap items-center gap-2 text-[12px]">
                    <span className="rounded-[6px] border border-line bg-ground px-2.5 py-1 font-medium text-ink-2">
                      {(OBLIGATION_META[selectedNode.obligation_kind] ??
                        OBLIGATION_META.procedural_or_institutional
                      ).label}
                    </span>

                    {selectedNode.schedule_penalty?.max_penalty_inr != null && (
                      <span className="inline-flex items-center gap-1.5 rounded-[6px] border border-line bg-ground px-2.5 py-1 font-mono text-[11px] font-medium text-ink tabular">
                        <Scale className="h-3.5 w-3.5 text-accent" />
                        <span>
                          Cap {formatInrCap(selectedNode.schedule_penalty.max_penalty_inr)}
                          {selectedNode.schedule_penalty.is_residual ? " (residual)" : ""} ·{" "}
                          {selectedNode.schedule_penalty.citation}
                        </span>
                      </span>
                    )}

                    {selectedNode.depends_on_rules && (
                      <span className="inline-flex items-center gap-1.5 rounded-[6px] border border-st-partial/30 bg-st-partial-bg px-2.5 py-1 text-[11px] font-medium text-st-partial-fg">
                        <ScrollText className="h-3.5 w-3.5" />
                        <span>
                          Delegated rules (Sec. 40)
                          {selectedNode.rule_authority_ids.length > 0
                            ? `: ${selectedNode.rule_authority_ids.map((id) => id.replace("dpdp:", "")).join(", ")}`
                            : ""}
                        </span>
                      </span>
                    )}
                  </div>
                </div>

                {/* Resolved Statutory Text */}
                <div>
                  <h3 className="font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-ink-muted mb-2">
                    Resolved Statutory Text (with inherited stem &amp; tail)
                  </h3>
                  <div className="rounded-[8px] border border-line bg-ground/70 px-4 py-3.5 text-[14px] leading-[1.65] text-ink whitespace-pre-line">
                    {selectedNode.resolved_text || selectedNode.quote}
                  </div>
                </div>

                {/* Definitions & Cross-References */}
                {(selectedNode.defined_terms.length > 0 ||
                  selectedNode.cross_references.length > 0) && (
                  <div className="space-y-3">
                    {selectedNode.defined_terms.length > 0 && (
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="inline-flex items-center gap-1 text-[12px] font-medium text-ink-muted mr-1">
                          <BookMarked className="h-3.5 w-3.5" />
                          <span>Defined terms:</span>
                        </span>
                        {selectedNode.defined_terms.map((term) => {
                          const active = openDefTerm === term;
                          return (
                            <button
                              key={term}
                              type="button"
                              onClick={() => setOpenDefTerm(active ? null : term)}
                              className={[
                                "rounded-[6px] border px-2 py-0.5 text-[12px] font-medium transition-colors",
                                active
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

                    {activeDef && (
                      <div className="rounded-[8px] border border-accent/30 bg-accent-soft/45 px-4 py-3 text-[13px]">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-accent">
                            “{activeDef.term}” · {activeDef.citation}
                          </span>
                          <button
                            type="button"
                            onClick={() => setOpenDefTerm(null)}
                            className="text-ink-muted hover:text-ink"
                            aria-label="Close definition"
                          >
                            <X className="h-3.5 w-3.5" />
                          </button>
                        </div>
                        <p className="mt-1 leading-[1.55] text-ink">{activeDef.definition}</p>
                      </div>
                    )}

                    {selectedNode.cross_references.length > 0 && (
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="inline-flex items-center gap-1 text-[12px] font-medium text-ink-muted mr-1">
                          <Link2 className="h-3.5 w-3.5" />
                          <span>Internal cross-references:</span>
                        </span>
                        {selectedNode.cross_references.map((ref, idx) => (
                          <button
                            key={`${ref.target_id}-${idx}`}
                            type="button"
                            onClick={() => jumpToNode(ref.target_id)}
                            className="inline-flex items-center gap-1 rounded-[6px] border border-line bg-panel px-2 py-0.5 font-mono text-[11.5px] text-accent hover:border-accent hover:bg-accent-soft/50 transition-colors"
                            title={ref.target_summary || ref.target_citation}
                          >
                            <span>{ref.target_citation}</span>
                            <ArrowUpRight className="h-3 w-3" />
                          </button>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {/* Direct Children */}
                {selectedNode.children.length > 0 && (
                  <div>
                    <h3 className="font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-ink-muted mb-2">
                      Direct Child Nodes ({selectedNode.children.length})
                    </h3>
                    <div className="divide-y divide-line rounded-[8px] border border-line overflow-hidden">
                      {selectedNode.children.map((child) => (
                        <button
                          key={child.node_id}
                          type="button"
                          onClick={() => jumpToNode(child.node_id)}
                          className="w-full flex items-start justify-between gap-3 bg-panel px-3.5 py-2.5 text-left hover:bg-ground transition-colors"
                        >
                          <div className="min-w-0">
                            <div className="flex items-center gap-2">
                              <span className="font-mono text-[12px] font-semibold text-accent">
                                {child.citation}
                              </span>
                              <span className="font-mono text-[10px] text-ink-muted">
                                {child.kind}
                              </span>
                            </div>
                            <p className="mt-0.5 text-[12.5px] text-ink-2 line-clamp-2">
                              {child.quote}
                            </p>
                          </div>
                          <ArrowUpRight className="h-3.5 w-3.5 text-ink-muted shrink-0 mt-1" />
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
            ) : null}
          </section>
        </div>
      )}

      {/* Tab 2: Section 2 Definitions */}
      {tab === "definitions" && (
        <div className="space-y-4">
          <div className="relative max-w-[360px]">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-muted" />
            <input
              type="text"
              value={defSearch}
              onChange={(e) => setDefSearch(e.target.value)}
              placeholder="Filter 28 statutory definitions…"
              aria-label="Filter Section 2 definitions"
              className="w-full rounded-[6px] border border-line bg-panel pl-9 pr-8 py-2 text-[13px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
            />
            {defSearch && (
              <button
                type="button"
                onClick={() => setDefSearch("")}
                aria-label="Clear search"
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-ink-muted hover:text-ink"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>

          <div className="divide-y divide-line rounded-[10px] border border-line bg-panel overflow-hidden">
            {definitionsList.map((def) => (
              <div key={def.node_id} className="p-4 sm:p-5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="text-[15px] font-semibold text-ink">“{def.term}”</span>
                  <span className="font-mono text-[12px] text-accent">{def.citation}</span>
                </div>
                <p className="mt-1.5 text-[13.5px] leading-[1.6] text-ink-2 max-w-[82ch]">
                  {def.definition}
                </p>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Tab 3: The Schedule (Penalties) */}
      {tab === "schedule" && (
        <div className="rounded-[10px] border border-line bg-panel overflow-hidden">
          <div className="w-full overflow-x-auto">
            <table className="w-full min-w-[560px] border-collapse text-left text-[13.5px]">
              <thead>
                <tr className="border-b border-line bg-ground/70 font-mono text-[11px] uppercase tracking-[0.06em] text-ink-muted">
                  <th className="px-4 py-3 font-semibold w-16">Entry</th>
                  <th className="px-4 py-3 font-semibold">Statutory Breach Description (Page 21)</th>
                  <th className="px-4 py-3 font-semibold text-right whitespace-nowrap w-52">
                    Maximum Penalty Cap
                  </th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {tree.schedule.map((entry) => (
                  <tr key={entry.entry_number} className="hover:bg-ground/40">
                    <td className="px-4 py-3.5 font-mono text-[12px] font-semibold text-accent align-top tabular">
                      #{entry.entry_number}
                    </td>
                    <td className="px-4 py-3.5 text-ink leading-[1.55] align-top">
                      <div>{entry.description}</div>
                      <div className="mt-1 flex flex-wrap items-center gap-2 font-mono text-[11px] text-ink-muted">
                        <span>{entry.citation}</span>
                        {entry.is_residual && (
                          <span className="rounded bg-surface px-1.5 py-0.5 text-[10px]">
                            Residual default
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-4 py-3.5 text-right align-top">
                      <div className="font-mono text-[14px] font-semibold text-ink tabular">
                        {entry.max_penalty_inr != null
                          ? formatInrCap(entry.max_penalty_inr)
                          : "Underlying breach cap"}
                      </div>
                      <div className="mt-0.5 text-[11.5px] text-ink-muted">{entry.penalty_text}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
