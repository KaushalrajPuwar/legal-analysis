import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  ChevronDown,
  ChevronRight,
  Copy,
  Download,
  ExternalLink,
  FileCode2,
  GitBranch,
  Info,
  ListChecks,
  Search,
  Trash2,
  X,
} from "lucide-react";
import {
  ApiError,
  deleteAnalysis,
  fetchAnalysis,
  fetchAnalysisMarkdown,
  fetchStatuteTree,
  indexStatuteNodes,
} from "../api";
import { ClausesInspector } from "../components/ClausesInspector";
import { PolarityCoverageStrip } from "../components/PolarityCoverageStrip";
import { PriorityReviewQueue } from "../components/PriorityReviewQueue";
import { StatusBadge, StatusIcon } from "../components/StatusBadge";
import { StatuteEvidenceInspector } from "../components/StatuteEvidenceInspector";
import {
  formatDocumentKind,
  formatInrCap,
  formatRelativeExpiry,
  formatSourceType,
  STATUS_META,
} from "../format";
import type {
  AnalysisReport,
  LeafCoverageStatus,
  LeafEvidenceItem,
  StatuteNode,
  StatuteTree,
} from "../types";

type WorkbenchTab = "tree" | "highlights" | "clauses";

export function AnalysisPage() {
  const { analysisId } = useParams<{ analysisId: string }>();
  const navigate = useNavigate();

  const [report, setReport] = useState<AnalysisReport | null>(null);
  const [statuteTree, setStatuteTree] = useState<StatuteTree | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [activeTab, setActiveTab] = useState<WorkbenchTab>("tree");
  const [selectedLeafId, setSelectedLeafId] = useState<string | null>(null);
  const [highlightedClauseId, setHighlightedClauseId] = useState<string | null>(null);

  // Tree filter state
  const [treeSearch, setTreeSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [polarityFilter, setPolarityFilter] = useState<string | null>(null);
  const [collapsedSections, setCollapsedSections] = useState<Record<string, boolean>>({});

  // Header actions state
  const [showLimitations, setShowLimitations] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [copiedMd, setCopiedMd] = useState(false);

  useEffect(() => {
    if (!analysisId) return;
    let mounted = true;
    setLoading(true);
    setError(null);

    Promise.all([
      fetchAnalysis(analysisId),
      fetchStatuteTree("dpdp-act-2023").catch(() => null),
    ])
      .then(([rep, tree]) => {
        if (!mounted) return;
        setReport(rep);
        setStatuteTree(tree);
        if (!rep.rollup) {
          setActiveTab("clauses");
        } else {
          // Default-select the first potential conflict, else the first matched leaf (so verbatim evidence is visible immediately), else first highlight/leaf.
          const allLeaves = rep.rollup.chapters.flatMap((ch) =>
            ch.sections.flatMap((s) => s.leaves),
          );
          const firstConflict = allLeaves.find(
            (l) => l.status === "potential_conflict",
          )?.node_id;
          const firstAddressed = allLeaves.find(
            (l) => l.status === "addressed" || l.status === "partially_addressed",
          )?.node_id;
          const firstMatched = allLeaves.find(
            (l) => l.status !== "not_found_in_document",
          )?.node_id;
          const firstHighlight = rep.rollup.review_highlights[0]?.node_id;
          setSelectedLeafId(
            firstConflict ?? firstAddressed ?? firstMatched ?? firstHighlight ?? allLeaves[0]?.node_id ?? null,
          );
        }
        setLoading(false);
      })
      .catch((err) => {
        if (!mounted) return;
        if (err instanceof ApiError && err.status === 404) {
          setError("This analysis was not found or has passed its ephemeral retention window.");
        } else {
          setError(err instanceof Error ? err.message : "Could not load analysis report.");
        }
        setLoading(false);
      });

    return () => {
      mounted = false;
    };
  }, [analysisId]);

  const statuteIndex = useMemo<Map<string, StatuteNode>>(() => {
    return statuteTree ? indexStatuteNodes(statuteTree) : new Map();
  }, [statuteTree]);

  const leavesById = useMemo<Map<string, LeafEvidenceItem>>(() => {
    const map = new Map<string, LeafEvidenceItem>();
    if (!report?.rollup) return map;
    for (const ch of report.rollup.chapters) {
      for (const sec of ch.sections) {
        for (const leaf of sec.leaves) {
          map.set(leaf.node_id, leaf);
        }
      }
    }
    return map;
  }, [report]);

  const filteredChapters = useMemo(() => {
    if (!report?.rollup) return [];
    const q = treeSearch.trim().toLowerCase();

    return report.rollup.chapters
      .map((ch) => {
        const sections = ch.sections
          .map((sec) => {
            const leaves = sec.leaves.filter((leaf) => {
              if (polarityFilter && leaf.obligation_kind !== polarityFilter) return false;
              if (statusFilter === "matched" && leaf.status === "not_found_in_document") {
                return false;
              }
              if (
                statusFilter !== "all" &&
                statusFilter !== "matched" &&
                leaf.status !== statusFilter
              ) {
                return false;
              }
              if (q) {
                const hay = `${leaf.citation} ${leaf.section_title ?? ""} ${leaf.statute_excerpt} ${sec.citation} ${sec.title ?? ""}`.toLowerCase();
                if (!hay.includes(q)) return false;
              }
              return true;
            });
            return { ...sec, leaves };
          })
          .filter((sec) => sec.leaves.length > 0);
        return { ...ch, sections };
      })
      .filter((ch) => ch.sections.length > 0);
  }, [report, treeSearch, statusFilter, polarityFilter]);

  const visibleLeafCount = useMemo(
    () =>
      filteredChapters.reduce(
        (acc, ch) => acc + ch.sections.reduce((sAcc, sec) => sAcc + sec.leaves.length, 0),
        0,
      ),
    [filteredChapters],
  );

  const selectedLeaf = selectedLeafId ? leavesById.get(selectedLeafId) ?? null : null;

  function jumpToLeaf(nodeId: string) {
    setSelectedLeafId(nodeId);
    setPolarityFilter(null);
    setStatusFilter("all");
    setTreeSearch("");
    setActiveTab("tree");
  }

  function jumpToClause(clauseId: string) {
    setHighlightedClauseId(clauseId);
    setActiveTab("clauses");
  }

  async function handleDownloadMarkdown() {
    if (!report) return;
    try {
      const md = await fetchAnalysisMarkdown(report.analysis_id);
      const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      const slug = (report.metadata.title || "dpdp-analysis")
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-|-$/g, "");
      a.href = url;
      a.download = `${slug || "dpdp-analysis"}.md`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
    } catch {
      // Ignore transient download error.
    }
  }

  async function handleCopyMarkdown() {
    if (!report) return;
    try {
      const md = await fetchAnalysisMarkdown(report.analysis_id);
      await navigator.clipboard.writeText(md);
      setCopiedMd(true);
      window.setTimeout(() => setCopiedMd(false), 1800);
    } catch {
      // Ignore clipboard unavailability.
    }
  }

  async function handleDelete() {
    if (!report) return;
    setDeleting(true);
    try {
      await deleteAnalysis(report.analysis_id);
      navigate("/history");
    } catch {
      setDeleting(false);
      setConfirmDelete(false);
    }
  }

  if (loading) {
    return (
      <div className="mx-auto max-w-[1440px] px-4 sm:px-6 py-12">
        <div className="rounded-[10px] border border-line bg-panel p-10 text-center text-[14px] text-ink-muted">
          Loading DPDP analysis report…
        </div>
      </div>
    );
  }

  if (error || !report) {
    return (
      <div className="mx-auto max-w-[760px] px-4 sm:px-6 py-12">
        <div className="rounded-[10px] border border-line bg-panel p-8">
          <h1 className="text-[20px] font-semibold text-ink">Analysis unavailable</h1>
          <p className="mt-2 text-[14px] text-ink-2">{error ?? "Report not found."}</p>
          <div className="mt-5 flex items-center gap-3">
            <Link
              to="/"
              className="inline-flex items-center gap-2 rounded-[6px] bg-accent px-4 py-2 text-[13px] font-medium text-white no-underline hover:bg-accent-hover"
            >
              <ArrowLeft className="h-4 w-4" />
              <span>Run a new analysis</span>
            </Link>
            <Link
              to="/history"
              className="inline-flex items-center gap-2 rounded-[6px] border border-line bg-panel px-4 py-2 text-[13px] font-medium text-ink-2 no-underline hover:bg-surface"
            >
              <span>Recent runs</span>
            </Link>
          </div>
        </div>
      </div>
    );
  }

  const meta = report.metadata;
  const rollup = report.rollup;
  const matchedLeavesTotal = report.leaf_assessments.filter(
    (a) => a.status !== "not_found_in_document",
  ).length;

  return (
    <div className="mx-auto max-w-[1440px] px-4 sm:px-6 py-6 sm:py-8 space-y-6">
      {/* Report Header */}
      <header className="border-b border-line pb-5">
        <div className="flex flex-col sm:flex-row sm:items-start justify-between gap-4">
          <div className="min-w-0 flex-1">
            <div className="flex flex-wrap items-center gap-2 text-[12px] text-ink-muted">
              <Link
                to="/"
                className="inline-flex items-center gap-1 text-accent hover:text-accent-hover no-underline font-medium"
              >
                <ArrowLeft className="h-3.5 w-3.5" />
                <span>Analyze</span>
              </Link>
              <span>/</span>
              <span className="font-mono text-[11px]">{report.analysis_id.slice(0, 8)}</span>
              <span>·</span>
              <span>{formatRelativeExpiry(report.expires_at)}</span>
            </div>

            <div className="mt-2 flex flex-wrap items-center gap-2.5">
              <h1 className="text-[24px] sm:text-[28px] font-semibold tracking-[-0.025em] leading-[1.15] text-ink">
                {meta.title || "Untitled Policy Document"}
              </h1>
              <span className="rounded-[6px] bg-surface px-2.5 py-0.5 text-[12px] font-medium text-ink-2">
                {formatDocumentKind(meta.document_kind)}
              </span>
            </div>

            <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-ink-muted">
              {meta.publisher && <span className="font-medium text-ink-2">{meta.publisher}</span>}
              <span>{formatSourceType(meta.source_type)}</span>
              {meta.effective_date && <span>Effective: {meta.effective_date}</span>}
              {meta.page_count != null && (
                <span className="font-mono text-[12px] tabular">{meta.page_count} pages</span>
              )}
              {meta.source_url && (
                <a
                  href={meta.source_url}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1 font-mono text-[12px] text-accent hover:underline"
                >
                  <span>Source URL</span>
                  <ExternalLink className="h-3 w-3" />
                </a>
              )}
            </div>
          </div>

          {/* Action Pair */}
          <div className="flex flex-wrap items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={() => void handleDownloadMarkdown()}
              className="inline-flex items-center gap-1.5 rounded-[6px] bg-accent px-3.5 py-2 text-[13px] font-medium text-white hover:bg-accent-hover transition-colors"
            >
              <Download className="h-3.5 w-3.5" />
              <span>Export Markdown</span>
            </button>

            <button
              type="button"
              onClick={() => void handleCopyMarkdown()}
              className="inline-flex items-center gap-1.5 rounded-[6px] border border-line bg-panel px-3 py-2 text-[13px] font-medium text-ink-2 hover:bg-surface transition-colors"
            >
              {copiedMd ? (
                <>
                  <Check className="h-3.5 w-3.5 text-st-addressed" />
                  <span>Copied</span>
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5" />
                  <span>Copy MD</span>
                </>
              )}
            </button>

            {confirmDelete ? (
              <div className="inline-flex items-center gap-1.5 rounded-[6px] border border-st-conflict/35 bg-st-conflict-bg px-2.5 py-1.5 text-[12px]">
                <span className="font-medium text-st-conflict-fg">Delete report?</span>
                <button
                  type="button"
                  disabled={deleting}
                  onClick={() => void handleDelete()}
                  className="rounded bg-st-conflict px-2 py-0.5 font-medium text-white hover:opacity-90"
                >
                  {deleting ? "…" : "Yes"}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmDelete(false)}
                  className="rounded px-1.5 py-0.5 text-ink-2 hover:bg-panel"
                >
                  Cancel
                </button>
              </div>
            ) : (
              <button
                type="button"
                onClick={() => setConfirmDelete(true)}
                aria-label="Delete analysis report"
                className="inline-flex items-center justify-center rounded-[6px] border border-line bg-panel p-2 text-ink-muted hover:border-st-conflict/40 hover:text-st-conflict-fg transition-colors"
                title="Delete ephemeral report"
              >
                <Trash2 className="h-4 w-4" />
              </button>
            )}
          </div>
        </div>

        {/* Summary & Limitations */}
        <div className="mt-4 flex flex-col lg:flex-row lg:items-start justify-between gap-4">
          <p className="text-[14px] leading-[1.55] text-ink-2 max-w-[82ch]">{report.summary}</p>
          <div className="flex items-center gap-4 font-mono text-[12px] text-ink-muted tabular shrink-0">
            <span>{report.clauses.length} clauses</span>
            <span>·</span>
            <span>{report.clause_links.length} links</span>
            {rollup && (
              <>
                <span>·</span>
                <span>
                  {matchedLeavesTotal}/{report.leaf_assessments.length} leaves matched
                </span>
              </>
            )}
            <button
              type="button"
              onClick={() => setShowLimitations((v) => !v)}
              className="inline-flex items-center gap-1 font-sans text-[12px] font-medium text-accent hover:underline"
            >
              <Info className="h-3.5 w-3.5" />
              <span>{showLimitations ? "Hide notes" : "Method notes"}</span>
            </button>
          </div>
        </div>

        {/* Document Warnings */}
        {meta.warnings.length > 0 && (
          <div className="mt-4 rounded-[8px] border border-st-partial/30 bg-st-partial-bg px-4 py-3 text-[13px] text-st-partial-fg">
            <div className="flex items-center gap-2 font-semibold">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              <span>Document Scope &amp; Extraction Notes</span>
            </div>
            <ul className="mt-1.5 list-disc pl-5 space-y-1">
              {meta.warnings.map((w, i) => (
                <li key={i}>{w}</li>
              ))}
            </ul>
          </div>
        )}

        {/* Collapsible Limitations */}
        {showLimitations && (
          <div className="mt-4 rounded-[8px] border border-line bg-ground px-4 py-3 text-[12.5px] text-ink-2">
            <div className="font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-ink-muted mb-1.5">
              Pipeline Limitations &amp; Epistemic Scope
            </div>
            <ul className="list-disc pl-5 space-y-1">
              {report.limitations.map((note, i) => (
                <li key={i}>{note}</li>
              ))}
            </ul>
          </div>
        )}
      </header>

      {/* 4 Polarity-Separated Coverage Strips */}
      {rollup && (
        <PolarityCoverageStrip
          rollup={rollup}
          selectedPolarity={polarityFilter}
          onSelectPolarity={(next) => {
            setPolarityFilter(next);
            if (next) setActiveTab("tree");
          }}
        />
      )}

      {/* Workspace View Tabs */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-line">
        <div
          className="flex w-full sm:w-auto min-w-0 items-center gap-1 overflow-x-auto pane-scroll"
          role="tablist"
        >
          {rollup && (
            <>
              <button
                type="button"
                role="tab"
                aria-selected={activeTab === "tree"}
                onClick={() => setActiveTab("tree")}
                className={[
                  "inline-flex items-center gap-2 border-b-2 px-3.5 py-2.5 text-[14px] font-medium transition-colors whitespace-nowrap -mb-px",
                  activeTab === "tree"
                    ? "border-accent text-accent"
                    : "border-transparent text-ink-2 hover:text-ink",
                ].join(" ")}
              >
                <GitBranch className="h-4 w-4" />
                <span>Statutory Tree Explorer</span>
                <span className="font-mono text-[11px] rounded bg-surface px-1.5 py-0.5 text-ink-2 tabular">
                  {report.leaf_assessments.length}
                </span>
              </button>

              <button
                type="button"
                role="tab"
                aria-selected={activeTab === "highlights"}
                onClick={() => setActiveTab("highlights")}
                className={[
                  "inline-flex items-center gap-2 border-b-2 px-3.5 py-2.5 text-[14px] font-medium transition-colors whitespace-nowrap -mb-px",
                  activeTab === "highlights"
                    ? "border-accent text-accent"
                    : "border-transparent text-ink-2 hover:text-ink",
                ].join(" ")}
              >
                <ListChecks className="h-4 w-4" />
                <span>Priority Review Queue</span>
                <span className="font-mono text-[11px] rounded bg-surface px-1.5 py-0.5 text-ink-2 tabular">
                  {rollup.review_highlights.length}
                </span>
              </button>
            </>
          )}

          <button
            type="button"
            role="tab"
            aria-selected={activeTab === "clauses"}
            onClick={() => setActiveTab("clauses")}
            className={[
              "inline-flex items-center gap-2 border-b-2 px-3.5 py-2.5 text-[14px] font-medium transition-colors whitespace-nowrap -mb-px",
              activeTab === "clauses"
                ? "border-accent text-accent"
                : "border-transparent text-ink-2 hover:text-ink",
            ].join(" ")}
          >
            <FileCode2 className="h-4 w-4" />
            <span>Policy Clauses (Stage 3)</span>
            <span className="font-mono text-[11px] rounded bg-surface px-1.5 py-0.5 text-ink-2 tabular">
              {report.clauses.length}
            </span>
          </button>
        </div>

        {polarityFilter && activeTab === "tree" && (
          <button
            type="button"
            onClick={() => setPolarityFilter(null)}
            className="inline-flex items-center gap-1.5 rounded-[6px] bg-accent-soft px-2.5 py-1 text-[12px] font-medium text-accent mb-1.5"
          >
            <span>Filtered: {polarityFilter.replace(/_/g, " ")}</span>
            <X className="h-3.5 w-3.5" />
          </button>
        )}
      </div>

      {/* Sub-view 1: Split-Pane Statutory Tree Explorer */}
      {activeTab === "tree" && rollup && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
          {/* Left Tree Navigator */}
          <aside className="lg:col-span-5 xl:col-span-4 rounded-[10px] border border-line bg-panel overflow-hidden lg:sticky lg:top-[72px]">
            {/* Tree Controls */}
            <div className="border-b border-line bg-ground/60 p-3 space-y-2.5">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink-muted" />
                <input
                  type="text"
                  value={treeSearch}
                  onChange={(e) => setTreeSearch(e.target.value)}
                  placeholder="Filter by section, citation, or keyword…"
                  aria-label="Filter DPDP statutory tree"
                  className="w-full rounded-[6px] border border-line bg-panel pl-8 pr-7 py-1.5 text-[12.5px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
                />
                {treeSearch && (
                  <button
                    type="button"
                    onClick={() => setTreeSearch("")}
                    aria-label="Clear filter"
                    className="absolute right-2 top-1/2 -translate-y-1/2 text-ink-muted hover:text-ink"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                )}
              </div>

              <div className="flex flex-wrap items-center gap-1">
                {(
                  [
                    ["all", "All"],
                    ["matched", "Matched"],
                    ["addressed", "Addressed"],
                    ["partially_addressed", "Partial"],
                    ["potential_conflict", "Conflict"],
                    ["not_found_in_document", "Not found"],
                  ] as const
                ).map(([val, label]) => {
                  const active = statusFilter === val;
                  return (
                    <button
                      key={val}
                      type="button"
                      onClick={() => setStatusFilter(val)}
                      className={[
                        "rounded-[6px] px-2 py-1 text-[11px] font-medium transition-colors",
                        active
                          ? "bg-accent text-white"
                          : "bg-panel border border-line text-ink-2 hover:border-line-strong",
                      ].join(" ")}
                    >
                      {label}
                    </button>
                  );
                })}
                <span className="ml-auto font-mono text-[11px] text-ink-muted tabular">
                  {visibleLeafCount} shown
                </span>
              </div>
            </div>

            {/* Chapters -> Sections -> Leaves */}
            <div className="pane-scroll max-h-[68vh] overflow-y-auto divide-y divide-line">
              {filteredChapters.length === 0 ? (
                <div className="p-6 text-center text-[13px] text-ink-muted">
                  No statutory leaves match the active filters.
                </div>
              ) : (
                filteredChapters.map((chapter) => (
                  <div key={chapter.chapter_id}>
                    <div className="bg-surface/75 px-3.5 py-2 border-b border-line/70">
                      <div className="font-mono text-[11px] font-semibold uppercase tracking-[0.06em] text-accent">
                        {chapter.citation}
                      </div>
                      {chapter.title && (
                        <div className="text-[12px] font-semibold text-ink leading-snug">
                          {chapter.title}
                        </div>
                      )}
                    </div>

                    <div className="divide-y divide-line/70">
                      {chapter.sections.map((section) => {
                        const isCollapsed = Boolean(collapsedSections[section.section_id]);
                        return (
                          <div key={section.section_id}>
                            <button
                              type="button"
                              onClick={() =>
                                setCollapsedSections((prev) => ({
                                  ...prev,
                                  [section.section_id]: !prev[section.section_id],
                                }))
                              }
                              className="w-full flex items-center justify-between gap-2 px-3.5 py-2.5 text-left hover:bg-ground/70 transition-colors"
                            >
                              <div className="flex items-start gap-1.5 min-w-0">
                                {isCollapsed ? (
                                  <ChevronRight className="h-3.5 w-3.5 mt-0.5 text-ink-muted shrink-0" />
                                ) : (
                                  <ChevronDown className="h-3.5 w-3.5 mt-0.5 text-ink-muted shrink-0" />
                                )}
                                <div className="min-w-0">
                                  <div className="flex items-center gap-1.5 flex-wrap">
                                    <span className="font-mono text-[12px] font-semibold text-ink">
                                      {section.citation}
                                    </span>
                                    {section.max_penalty_inr != null && (
                                      <span className="font-mono text-[10px] text-ink-muted tabular">
                                        {formatInrCap(section.max_penalty_inr)}
                                      </span>
                                    )}
                                  </div>
                                  <div className="text-[12px] text-ink-2 truncate">
                                    {section.title}
                                  </div>
                                </div>
                              </div>
                              <StatusBadge status={section.status} compact />
                            </button>

                            {!isCollapsed && (
                              <div className="pb-1.5 pl-4 pr-2 space-y-0.5">
                                {section.leaves.map((leaf) => {
                                  const selected = selectedLeaf?.node_id === leaf.node_id;
                                  const statusMeta =
                                    STATUS_META[leaf.status as LeafCoverageStatus] ??
                                    STATUS_META.not_found_in_document;
                                  return (
                                    <button
                                      key={leaf.node_id}
                                      type="button"
                                      onClick={() => setSelectedLeafId(leaf.node_id)}
                                      className={[
                                        "w-full flex items-start justify-between gap-2 rounded-[6px] px-2.5 py-2 text-left transition-colors border",
                                        selected
                                          ? "border-accent bg-accent-soft/60"
                                          : "border-transparent hover:bg-ground",
                                      ].join(" ")}
                                    >
                                      <div className="flex items-start gap-2 min-w-0">
                                        <span className={`mt-0.5 ${statusMeta.fgClass}`}>
                                          <StatusIcon status={leaf.status} className="h-3.5 w-3.5" />
                                        </span>
                                        <div className="min-w-0">
                                          <div className="flex items-center gap-1.5">
                                            <span className="font-mono text-[12px] font-medium text-ink">
                                              {leaf.citation}
                                            </span>
                                            {leaf.depends_on_rules && (
                                              <span
                                                className="font-mono text-[10px] rounded bg-st-partial-bg px-1 py-0 text-st-partial-fg"
                                                title="Depends on Section 40 rules"
                                              >
                                                R40
                                              </span>
                                            )}
                                          </div>
                                          <p className="mt-0.5 text-[11.5px] leading-[1.35] text-ink-muted line-clamp-2">
                                            {leaf.statute_excerpt}
                                          </p>
                                        </div>
                                      </div>

                                      {leaf.matched_clauses.length > 0 && (
                                        <span className="font-mono text-[10px] rounded bg-surface px-1.5 py-0.5 text-ink-2 tabular shrink-0 mt-0.5">
                                          {leaf.matched_clauses.length}
                                        </span>
                                      )}
                                    </button>
                                  );
                                })}
                              </div>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  </div>
                ))
              )}
            </div>
          </aside>

          {/* Right Evidence Inspector */}
          <section className="lg:col-span-7 xl:col-span-8 rounded-[10px] border border-line bg-panel min-h-[520px]">
            {selectedLeaf ? (
              <StatuteEvidenceInspector
                leaf={selectedLeaf}
                statuteTree={statuteTree}
                statuteIndex={statuteIndex}
                clauseLinks={report.clause_links}
                onSelectLeafId={jumpToLeaf}
                onJumpToClause={jumpToClause}
              />
            ) : (
              <div className="p-10 text-center text-[14px] text-ink-muted">
                Select any DPDP statutory leaf on the left to inspect its statutory text and matched policy quotes.
              </div>
            )}
          </section>
        </div>
      )}

      {/* Sub-view 2: Priority Review Queue */}
      {activeTab === "highlights" && rollup && (
        <PriorityReviewQueue
          highlights={rollup.review_highlights}
          onInspectLeaf={jumpToLeaf}
        />
      )}

      {/* Sub-view 3: Stage 3 Policy Clauses */}
      {activeTab === "clauses" && (
        <ClausesInspector
          clauses={report.clauses}
          clauseLinks={report.clause_links}
          clauseCountsByScope={report.clause_counts_by_scope}
          highlightedClauseId={highlightedClauseId}
          onInspectLeaf={jumpToLeaf}
        />
      )}
    </div>
  );
}
