import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
  ArrowRight,
  Clock,
  Download,
  FileSearch,
  RefreshCw,
  Trash2,
} from "lucide-react";
import {
  deleteAnalysis,
  fetchAnalysisMarkdown,
  fetchRecentAnalyses,
} from "../api";
import {
  formatDocumentKind,
  formatRelativeExpiry,
  formatSourceType,
  formatTimestamp,
} from "../format";
import type { AnalysisSummary } from "../types";

export function HistoryPage() {
  const [runs, setRuns] = useState<AnalysisSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [confirmId, setConfirmId] = useState<string | null>(null);

  async function load() {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchRecentAnalyses(50);
      setRuns(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not fetch recent runs.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void load();
  }, []);

  async function handleDelete(id: string) {
    try {
      await deleteAnalysis(id);
      setRuns((prev) => prev.filter((r) => r.analysis_id !== id));
    } finally {
      setConfirmId(null);
    }
  }

  async function handleDownload(run: AnalysisSummary) {
    try {
      const md = await fetchAnalysisMarkdown(run.analysis_id);
      const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      const slug = (run.title || "dpdp-analysis")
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
      // Ignore transient error.
    }
  }

  return (
    <div className="mx-auto max-w-[1160px] px-4 sm:px-6 py-8 sm:py-10 space-y-6">
      <header className="flex flex-wrap items-end justify-between gap-4 border-b border-line pb-5">
        <div>
          <p className="font-mono text-[12px] uppercase tracking-[0.08em] text-accent">
            Ephemeral SQLite Store · 24h Retention
          </p>
          <h1 className="mt-1.5 text-[28px] font-semibold tracking-[-0.025em] text-ink">
            Recent Analysis Runs
          </h1>
          <p className="mt-1 text-[14px] text-ink-2">
            Reports expire automatically after their retention window and can be deleted at any time.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => void load()}
            className="inline-flex items-center gap-1.5 rounded-[6px] border border-line bg-panel px-3 py-2 text-[13px] font-medium text-ink-2 hover:bg-surface"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Refresh</span>
          </button>
          <Link
            to="/"
            className="inline-flex items-center gap-1.5 rounded-[6px] bg-accent px-4 py-2 text-[13px] font-medium text-white no-underline hover:bg-accent-hover"
          >
            <FileSearch className="h-3.5 w-3.5" />
            <span>New analysis</span>
          </Link>
        </div>
      </header>

      {error && (
        <div className="rounded-[8px] border border-st-conflict/30 bg-st-conflict-bg px-4 py-3 text-[13px] text-st-conflict-fg">
          {error}
        </div>
      )}

      {loading ? (
        <div className="rounded-[10px] border border-line bg-panel p-10 text-center text-[14px] text-ink-muted">
          Loading recent runs…
        </div>
      ) : runs.length === 0 ? (
        <div className="rounded-[10px] border border-line bg-panel p-10 text-center">
          <Clock className="mx-auto h-6 w-6 text-ink-muted" />
          <h2 className="mt-3 text-[16px] font-semibold text-ink">No active analyses yet</h2>
          <p className="mt-1 text-[13.5px] text-ink-muted">
            Run a curated corpus policy, public URL, PDF, or pasted text to see its DPDP statutory
            tree mapping here.
          </p>
          <Link
            to="/"
            className="mt-5 inline-flex items-center gap-2 rounded-[6px] bg-accent px-4 py-2 text-[13px] font-medium text-white no-underline hover:bg-accent-hover"
          >
            <span>Start an analysis</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>
      ) : (
        <div className="divide-y divide-line rounded-[10px] border border-line bg-panel overflow-hidden">
          {runs.map((run) => {
            const totalMand = Math.max(run.mandatory_total, 1);
            const addrPct = (run.mandatory_addressed / totalMand) * 100;
            const partPct = (run.mandatory_partial / totalMand) * 100;
            const confPct = (run.mandatory_conflict / totalMand) * 100;
            const nfPct = Math.max(0, 100 - addrPct - partPct - confPct);

            return (
              <div
                key={run.analysis_id}
                className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 px-5 py-4 hover:bg-ground/50 transition-colors"
              >
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <Link
                      to={`/analysis/${run.analysis_id}`}
                      className="text-[15px] font-semibold text-ink hover:text-accent no-underline truncate"
                    >
                      {run.title || "Untitled Policy Document"}
                    </Link>
                    <span className="rounded-[6px] bg-surface px-2 py-0.5 text-[11px] font-medium text-ink-2">
                      {formatDocumentKind(run.document_kind)}
                    </span>
                    <span className="font-mono text-[11px] text-ink-muted">
                      {formatSourceType(run.source_type)}
                    </span>
                  </div>

                  <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11.5px] text-ink-muted tabular">
                    {run.publisher && <span className="font-sans text-ink-2">{run.publisher}</span>}
                    <span>{formatTimestamp(run.created_at)}</span>
                    <span>·</span>
                    <span>{formatRelativeExpiry(run.expires_at)}</span>
                    <span>·</span>
                    <span>{run.clause_count} clauses</span>
                    <span>·</span>
                    <span>{run.link_count} DPDP links</span>
                    {run.review_highlight_count > 0 && (
                      <>
                        <span>·</span>
                        <span>{run.review_highlight_count} highlights</span>
                      </>
                    )}
                  </div>
                </div>

                {/* Mandatory Polarity Mini Bar */}
                {run.mandatory_total > 0 && (
                  <div className="w-full lg:w-[210px] shrink-0">
                    <div className="flex items-center justify-between text-[11px] font-mono tabular mb-1">
                      <span className="text-ink-muted">Mandatory ({run.mandatory_total})</span>
                      <span className="text-st-addressed-fg">
                        {run.mandatory_addressed} addr
                        {run.mandatory_conflict > 0 ? ` · ${run.mandatory_conflict} conf` : ""}
                      </span>
                    </div>
                    <div className="flex h-2 w-full overflow-hidden rounded-[4px] bg-surface gap-[1px]">
                      {addrPct > 0 && <div style={{ width: `${addrPct}%` }} className="bg-st-addressed" />}
                      {partPct > 0 && <div style={{ width: `${partPct}%` }} className="bg-st-partial" />}
                      {confPct > 0 && <div style={{ width: `${confPct}%` }} className="bg-st-conflict" />}
                      {nfPct > 0 && <div style={{ width: `${nfPct}%` }} className="hatch-notfound" />}
                    </div>
                  </div>
                )}

                {/* Actions */}
                <div className="flex items-center gap-2 shrink-0">
                  <Link
                    to={`/analysis/${run.analysis_id}`}
                    className="inline-flex items-center gap-1.5 rounded-[6px] border border-line bg-panel px-3 py-1.5 text-[12.5px] font-medium text-accent no-underline hover:border-accent hover:bg-accent-soft/50 transition-colors"
                  >
                    <span>Open</span>
                    <ArrowRight className="h-3.5 w-3.5" />
                  </Link>
                  <button
                    type="button"
                    onClick={() => void handleDownload(run)}
                    aria-label="Export Markdown"
                    title="Download Markdown report"
                    className="rounded-[6px] border border-line bg-panel p-1.5 text-ink-muted hover:bg-surface hover:text-ink"
                  >
                    <Download className="h-4 w-4" />
                  </button>
                  {confirmId === run.analysis_id ? (
                    <button
                      type="button"
                      onClick={() => void handleDelete(run.analysis_id)}
                      className="rounded-[6px] bg-st-conflict px-2.5 py-1.5 text-[12px] font-medium text-white"
                    >
                      Confirm
                    </button>
                  ) : (
                    <button
                      type="button"
                      onClick={() => setConfirmId(run.analysis_id)}
                      aria-label="Delete report"
                      title="Delete report"
                      className="rounded-[6px] border border-line bg-panel p-1.5 text-ink-muted hover:border-st-conflict/40 hover:text-st-conflict-fg"
                    >
                      <Trash2 className="h-4 w-4" />
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
