import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import {
  AlertCircle,
  ArrowRight,
  Check,
  Clock,
  FileText,
  FileUp,
  Globe,
  Info,
  Layers,
  Loader2,
  ShieldAlert,
  Sparkles,
} from "lucide-react";
import {
  ApiError,
  fetchCorpusSources,
  fetchJobStatus,
  fetchRecentAnalyses,
  startCorpusJob,
  startPdfJob,
  startTextJob,
  startUrlJob,
} from "../api";
import { formatDocumentKind, formatTimestamp } from "../format";
import type { AnalysisJobStatus, AnalysisSummary, CorpusSource } from "../types";

type InputTab = "corpus" | "url" | "pdf" | "text";

const PIPELINE_STAGES = [
  { stage: 1, label: "Ingest", desc: "Normalise source & offsets" },
  { stage: 2, label: "Structure", desc: "Heading tree & breadcrumbs" },
  { stage: 3, label: "Clauses", desc: "Kev 3A grouping & 3B scope" },
  { stage: 4, label: "Statute", desc: "62 DPDP Act 2023 leaves" },
  { stage: 5, label: "Mapping", desc: "Kev 5A→5B→5C leaf verification" },
  { stage: 6, label: "Roll-up", desc: "Polarity & Schedule weights" },
];

const SAMPLE_POLICY_TEXT = `# FinPay India Privacy Policy

Effective Date: January 15, 2026

## 1. Notice and Consent
Before collecting your personal data, we present an itemised notice describing the categories of personal data collected and the exact purpose of processing. You may withdraw your consent at any time from Account Settings with the same ease as giving consent.

## 2. Security Safeguards and Breach Notification
We maintain reasonable security safeguards including AES-256 encryption and access controls to prevent personal data breaches. In the event of a personal data breach affecting your account, we will notify the Data Protection Board of India and affected users without unreasonable delay.

## 3. Children's Data
Our services are intended for users aged 18 and above. We do not knowingly process personal data of children without verifiable parental consent, and we do not engage in behavioural tracking or targeted advertising directed at children.

## 4. Retention and Erasure
We erase personal data once the specified purpose is no longer served or upon withdrawal of consent, unless retention is required under Indian law. You may request access, correction, updating, or erasure of your personal data at any time.

## 5. Grievance Redressal
For any privacy grievance or to nominate another individual to exercise your rights in the event of death or incapacity, contact our Grievance Officer at grievance@finpay.example.in.`;

export function LaunchPage() {
  const navigate = useNavigate();
  const [tab, setTab] = useState<InputTab>("corpus");
  const [corpus, setCorpus] = useState<CorpusSource[]>([]);
  const [recent, setRecent] = useState<AnalysisSummary[]>([]);
  const [loadingCorpus, setLoadingCorpus] = useState(true);

  const [urlInput, setUrlInput] = useState("");
  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const [textTitle, setTextTitle] = useState("");
  const [textPublisher, setTextPublisher] = useState("");
  const [textBody, setTextBody] = useState("");

  const [activeJob, setActiveJob] = useState<AnalysisJobStatus | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [elapsedSec, setElapsedSec] = useState(0);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    let mounted = true;
    Promise.all([fetchCorpusSources(), fetchRecentAnalyses(5)])
      .then(([sources, summaries]) => {
        if (!mounted) return;
        setCorpus(sources);
        setRecent(summaries);
        setLoadingCorpus(false);
      })
      .catch(() => {
        if (mounted) setLoadingCorpus(false);
      });
    return () => {
      mounted = false;
    };
  }, []);

  useEffect(() => {
    if (!activeJob || activeJob.status === "completed" || activeJob.status === "failed") {
      return;
    }

    const startTime = Date.now();
    setElapsedSec(0);
    const clock = window.setInterval(() => {
      setElapsedSec(Math.floor((Date.now() - startTime) / 1000));
    }, 500);

    let cancelled = false;
    const poll = window.setInterval(async () => {
      try {
        const updated = await fetchJobStatus(activeJob.job_id);
        if (cancelled) return;
        setActiveJob(updated);
        if (updated.status === "completed" && updated.analysis_id) {
          window.clearInterval(poll);
          window.clearInterval(clock);
          navigate(`/analysis/${updated.analysis_id}`);
        } else if (updated.status === "failed") {
          window.clearInterval(poll);
          window.clearInterval(clock);
          setErrorMsg(updated.error ?? "Analysis failed.");
        }
      } catch (err) {
        if (cancelled) return;
        window.clearInterval(poll);
        window.clearInterval(clock);
        setErrorMsg(err instanceof Error ? err.message : "Lost connection while polling job.");
        setActiveJob(null);
      }
    }, 600);

    return () => {
      cancelled = true;
      window.clearInterval(poll);
      window.clearInterval(clock);
    };
  }, [activeJob?.job_id, activeJob?.status, navigate]);

  const policySources = corpus.filter((item) => item.kind === "policies");
  const isRunning =
    submitting ||
    (activeJob !== null && (activeJob.status === "queued" || activeJob.status === "running"));

  async function launchJob(starter: () => Promise<AnalysisJobStatus>) {
    setErrorMsg(null);
    setSubmitting(true);
    try {
      const job = await starter();
      setActiveJob(job);
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMsg(err.message);
      } else {
        setErrorMsg(err instanceof Error ? err.message : "Could not start analysis.");
      }
      setActiveJob(null);
    } finally {
      setSubmitting(false);
    }
  }

  function handleUrlSubmit(e: React.FormEvent) {
    e.preventDefault();
    const cleaned = urlInput.trim();
    if (!cleaned) return;
    void launchJob(() => startUrlJob(cleaned));
  }

  function handlePdfSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!pdfFile) return;
    void launchJob(() => startPdfJob(pdfFile));
  }

  function handleTextSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!textBody.trim()) return;
    void launchJob(() =>
      startTextJob({
        text: textBody,
        title: textTitle.trim() || undefined,
        publisher: textPublisher.trim() || undefined,
      }),
    );
  }

  function handleDrop(e: React.DragEvent<HTMLDivElement>) {
    e.preventDefault();
    setDragOver(false);
    const file = e.dataTransfer.files?.[0];
    if (file) setPdfFile(file);
  }

  const tabs: Array<{ id: InputTab; label: string; icon: React.ReactNode }> = [
    { id: "corpus", label: "Curated Corpus", icon: <Layers className="h-4 w-4" /> },
    { id: "url", label: "Public URL", icon: <Globe className="h-4 w-4" /> },
    { id: "pdf", label: "Upload PDF", icon: <FileUp className="h-4 w-4" /> },
    { id: "text", label: "Paste Text", icon: <FileText className="h-4 w-4" /> },
  ];

  return (
    <div className="mx-auto max-w-[1160px] px-4 sm:px-6 py-8 sm:py-12">
      {/* Asymmetric Software Hero */}
      <section className="grid grid-cols-1 lg:grid-cols-12 gap-6 lg:gap-8 items-end pb-8 border-b border-line">
        <div className="lg:col-span-7">
          <p className="font-mono text-[12px] font-medium uppercase tracking-[0.08em] text-accent mb-3">
            Digital Personal Data Protection Act, 2023 · Evidence Workbench
          </p>
          <h1 className="text-[32px] sm:text-[40px] font-semibold tracking-[-0.03em] leading-[1.08] text-ink">
            Map any privacy policy to India’s DPDP statutory tree.
          </h1>
          <p className="mt-3 max-w-[60ch] text-[15px] leading-[1.55] text-ink-2">
            Every extracted clause quotes its exact character offset verbatim, pins many-to-many
            onto 62 Chapters II–IV statutory leaves, and surfaces Schedule-weighted review priorities
            — without black-box pass/fail verdicts.
          </p>
        </div>

        <div className="lg:col-span-5 grid grid-cols-3 gap-3 sm:flex sm:items-center lg:justify-end sm:gap-6 pt-2 lg:pt-0">
          <div className="min-w-0">
            <div className="font-mono text-[20px] sm:text-[24px] font-semibold tracking-[-0.02em] text-ink tabular whitespace-nowrap">
              62
            </div>
            <div className="text-[11px] sm:text-[12px] text-ink-muted whitespace-nowrap">
              Statutory leaves
            </div>
          </div>
          <div className="hidden sm:block h-9 w-px bg-line shrink-0" aria-hidden="true" />
          <div className="min-w-0">
            <div className="font-mono text-[20px] sm:text-[24px] font-semibold tracking-[-0.02em] text-ink tabular whitespace-nowrap">
              366
            </div>
            <div className="text-[11px] sm:text-[12px] text-ink-muted whitespace-nowrap">
              Gazette AST nodes
            </div>
          </div>
          <div className="hidden sm:block h-9 w-px bg-line shrink-0" aria-hidden="true" />
          <div className="min-w-0">
            <div className="font-mono text-[20px] sm:text-[24px] font-semibold tracking-[-0.02em] text-ink tabular whitespace-nowrap">
              ₹250 Cr
            </div>
            <div className="text-[11px] sm:text-[12px] text-ink-muted whitespace-nowrap">
              Max Schedule cap
            </div>
          </div>
        </div>
      </section>

      {/* Main Input Workbench */}
      <section className="mt-8 rounded-[10px] border border-line bg-panel overflow-hidden">
        {/* Tabs Header */}
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-ground/60 px-3 sm:px-6 pt-2.5 sm:pt-3">
          <div
            className="flex w-full sm:w-auto min-w-0 items-center gap-1 overflow-x-auto pane-scroll"
            role="tablist"
          >
            {tabs.map((item) => {
              const active = tab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  disabled={isRunning}
                  onClick={() => {
                    setTab(item.id);
                    setErrorMsg(null);
                  }}
                  className={[
                    "inline-flex items-center gap-2 border-b-2 px-3.5 py-2.5 text-[14px] font-medium transition-colors whitespace-nowrap -mb-px",
                    active
                      ? "border-accent text-accent"
                      : "border-transparent text-ink-2 hover:text-ink hover:border-line-strong",
                    isRunning ? "opacity-60 cursor-not-allowed" : "",
                  ].join(" ")}
                >
                  {item.icon}
                  <span>{item.label}</span>
                </button>
              );
            })}
          </div>

          <Link
            to="/statute"
            className="hidden sm:inline-flex items-center gap-1.5 pb-2.5 text-[13px] font-medium text-accent hover:text-accent-hover no-underline"
          >
            <span>Browse DPDP Act Tree</span>
            <ArrowRight className="h-3.5 w-3.5" />
          </Link>
        </div>

        {/* Live Stage 1 -> 6 Progress View */}
        {activeJob && (activeJob.status === "queued" || activeJob.status === "running") ? (
          <div className="p-6 sm:p-8">
            <div className="flex flex-wrap items-start justify-between gap-4">
              <div>
                <div className="inline-flex items-center gap-2 text-[12px] font-mono uppercase tracking-[0.06em] text-accent">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  <span>
                    Stage {activeJob.stage} of 6 · {activeJob.stage_label}
                  </span>
                </div>
                <h2 className="mt-1.5 text-[20px] font-semibold tracking-[-0.02em] text-ink">
                  Analysing {activeJob.source_label}
                </h2>
                <p className="mt-1 text-[14px] text-ink-2 font-mono">
                  {activeJob.detail}
                </p>
              </div>
              <div className="text-right font-mono tabular">
                <div className="text-[22px] font-semibold text-ink">
                  {Math.round(activeJob.progress * 100)}%
                </div>
                <div className="text-[12px] text-ink-muted">{elapsedSec}s elapsed</div>
              </div>
            </div>

            <div className="mt-5 h-2 w-full overflow-hidden rounded-full bg-surface">
              <div
                className="h-full rounded-full bg-accent transition-all duration-300"
                style={{ width: `${Math.max(4, Math.round(activeJob.progress * 100))}%` }}
              />
            </div>

            <div className="mt-6 grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-3">
              {PIPELINE_STAGES.map((step) => {
                const done = activeJob.stage > step.stage;
                const current = activeJob.stage === step.stage;
                return (
                  <div
                    key={step.stage}
                    className={[
                      "rounded-[8px] border px-3 py-2.5 transition-colors",
                      current
                        ? "border-accent bg-accent-soft/60"
                        : done
                          ? "border-line bg-ground"
                          : "border-line/70 bg-panel opacity-65",
                    ].join(" ")}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-[11px] font-medium text-ink-muted tabular">
                        0{step.stage}
                      </span>
                      {done ? (
                        <Check className="h-3.5 w-3.5 text-st-addressed" />
                      ) : current ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin text-accent" />
                      ) : (
                        <span className="h-2 w-2 rounded-full bg-line-strong" />
                      )}
                    </div>
                    <div className="mt-1.5 text-[13px] font-semibold text-ink">
                      {step.label}
                    </div>
                    <div className="mt-0.5 text-[11px] leading-[1.35] text-ink-muted">
                      {step.desc}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>
        ) : (
          <div className="p-6 sm:p-8">
            {errorMsg && (
              <div
                role="alert"
                className="mb-6 flex items-start gap-3 rounded-[8px] border border-st-conflict/30 bg-st-conflict-bg px-4 py-3 text-[14px] text-st-conflict-fg"
              >
                <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" />
                <div className="min-w-0">
                  <div className="font-medium">Could not complete analysis</div>
                  <p className="mt-0.5 text-[13px] opacity-90 break-words">{errorMsg}</p>
                </div>
              </div>
            )}

            {/* Tab 1: Curated Corpus */}
            {tab === "corpus" && (
              <div>
                <div className="flex flex-wrap items-baseline justify-between gap-2 mb-4">
                  <div>
                    <h2 className="text-[17px] font-semibold tracking-[-0.015em] text-ink">
                      Curated Demo Policies
                    </h2>
                    <p className="mt-0.5 text-[13px] text-ink-muted">
                      Pre-snapshot public policies stored in the local corpus for reproducible side-by-side runs.
                    </p>
                  </div>
                </div>

                {loadingCorpus ? (
                  <div className="py-10 text-center text-[14px] text-ink-muted">
                    Loading curated corpus…
                  </div>
                ) : (
                  <div className="divide-y divide-line border border-line rounded-[8px] overflow-hidden">
                    {policySources.map((source) => {
                      const host = (() => {
                        try {
                          return new URL(source.source_url).hostname;
                        } catch {
                          return source.source_url;
                        }
                      })();
                      return (
                        <div
                          key={source.slug}
                          className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 bg-panel px-4 sm:px-5 py-4 hover:bg-ground/60 transition-colors"
                        >
                          <div className="min-w-0 flex-1">
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="text-[15px] font-semibold text-ink">
                                {source.title}
                              </span>
                              <span className="font-mono text-[11px] rounded-[6px] bg-surface px-2 py-0.5 text-ink-2">
                                {source.slug}
                              </span>
                              {source.scope_note && (
                                <span className="inline-flex items-center gap-1 rounded-[6px] bg-st-partial-bg px-2 py-0.5 text-[11px] font-medium text-st-partial-fg">
                                  <ShieldAlert className="h-3 w-3 shrink-0" />
                                  <span>Scope note</span>
                                </span>
                              )}
                            </div>
                            <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[13px] text-ink-muted">
                              <span>{source.publisher}</span>
                              <span>·</span>
                              <span className="font-mono text-[12px]">{host}</span>
                            </div>
                            {source.scope_note && (
                              <p className="mt-2 text-[12px] leading-[1.45] text-st-partial-fg bg-st-partial-bg/60 rounded-[6px] px-2.5 py-1.5 max-w-[74ch]">
                                {source.scope_note}
                              </p>
                            )}
                          </div>

                          <div className="shrink-0">
                            <button
                              type="button"
                              disabled={isRunning}
                              onClick={() => void launchJob(() => startCorpusJob(source.slug))}
                              className="inline-flex items-center gap-2 rounded-[6px] bg-accent px-4 py-2 text-[13px] font-medium text-white hover:bg-accent-hover transition-colors disabled:opacity-50"
                            >
                              <span>Run analysis</span>
                              <ArrowRight className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {/* Tab 2: Public URL */}
            {tab === "url" && (
              <form onSubmit={handleUrlSubmit} className="max-w-[760px]">
                <h2 className="text-[17px] font-semibold tracking-[-0.015em] text-ink">
                  Fetch a Public Privacy Policy URL
                </h2>
                <p className="mt-0.5 text-[13px] text-ink-muted">
                  Extracted via Trafilatura with SSRF protection (private IPs, loopback, and non-HTTP schemes are rejected).
                </p>

                <div className="mt-4 flex flex-col sm:flex-row gap-3">
                  <input
                    type="url"
                    required
                    value={urlInput}
                    onChange={(e) => setUrlInput(e.target.value)}
                    placeholder="https://www.zomato.com/privacy"
                    aria-label="Policy URL"
                    className="flex-1 rounded-[6px] border border-line-strong bg-panel px-3.5 py-2.5 font-mono text-[13px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
                  />
                  <button
                    type="submit"
                    disabled={isRunning || !urlInput.trim()}
                    className="inline-flex items-center justify-center gap-2 rounded-[6px] bg-accent px-5 py-2.5 text-[14px] font-medium text-white hover:bg-accent-hover transition-colors disabled:opacity-50 shrink-0"
                  >
                    <span>Analyze URL</span>
                    <ArrowRight className="h-4 w-4" />
                  </button>
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-2 text-[12px] text-ink-muted">
                  <span>Try:</span>
                  {[
                    "https://www.zomato.com/privacy",
                    "https://policies.google.com/privacy?hl=en-IN",
                  ].map((example) => (
                    <button
                      key={example}
                      type="button"
                      onClick={() => setUrlInput(example)}
                      className="rounded-[6px] border border-line bg-ground px-2.5 py-1 font-mono text-[11px] text-ink-2 hover:border-accent hover:text-accent transition-colors"
                    >
                      {example}
                    </button>
                  ))}
                </div>
              </form>
            )}

            {/* Tab 3: Upload PDF */}
            {tab === "pdf" && (
              <form onSubmit={handlePdfSubmit} className="max-w-[760px]">
                <h2 className="text-[17px] font-semibold tracking-[-0.015em] text-ink">
                  Upload a Policy PDF
                </h2>
                <p className="mt-0.5 text-[13px] text-ink-muted">
                  Parsed via PyMuPDF with body-size mode detection, bullet &amp; table handling, and page-chrome stripping. Maximum 10 MB; scanned image-only pages are flagged rather than OCR’d.
                </p>

                <div
                  onDragOver={(e) => {
                    e.preventDefault();
                    setDragOver(true);
                  }}
                  onDragLeave={() => setDragOver(false)}
                  onDrop={handleDrop}
                  onClick={() => fileInputRef.current?.click()}
                  className={[
                    "mt-4 flex flex-col items-center justify-center rounded-[8px] border border-dashed px-6 py-10 text-center transition-colors cursor-pointer",
                    dragOver
                      ? "border-accent bg-accent-soft/50"
                      : "border-line-strong bg-ground/60 hover:border-accent",
                  ].join(" ")}
                >
                  <FileUp className="h-6 w-6 text-accent" />
                  {pdfFile ? (
                    <>
                      <p className="mt-2.5 text-[14px] font-semibold text-ink">
                        {pdfFile.name}
                      </p>
                      <p className="mt-0.5 font-mono text-[12px] text-ink-muted tabular">
                        {(pdfFile.size / 1024).toFixed(1)} KB · Click to choose another PDF
                      </p>
                    </>
                  ) : (
                    <>
                      <p className="mt-2.5 text-[14px] font-medium text-ink">
                        Drop a PDF here, or click to browse
                      </p>
                      <p className="mt-0.5 text-[12px] text-ink-muted">
                        Embedded-text PDF up to 10 MB
                      </p>
                    </>
                  )}
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept="application/pdf,.pdf"
                    className="hidden"
                    onChange={(e) => setPdfFile(e.target.files?.[0] ?? null)}
                  />
                </div>

                <div className="mt-4 flex items-center justify-end gap-3">
                  {pdfFile && (
                    <button
                      type="button"
                      onClick={() => setPdfFile(null)}
                      className="rounded-[6px] border border-line bg-panel px-3.5 py-2 text-[13px] font-medium text-ink-2 hover:bg-surface"
                    >
                      Clear
                    </button>
                  )}
                  <button
                    type="submit"
                    disabled={isRunning || !pdfFile}
                    className="inline-flex items-center gap-2 rounded-[6px] bg-accent px-5 py-2 text-[14px] font-medium text-white hover:bg-accent-hover transition-colors disabled:opacity-50"
                  >
                    <span>Analyze PDF</span>
                    <ArrowRight className="h-4 w-4" />
                  </button>
                </div>
              </form>
            )}

            {/* Tab 4: Paste Text */}
            {tab === "text" && (
              <form onSubmit={handleTextSubmit}>
                <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
                  <div>
                    <h2 className="text-[17px] font-semibold tracking-[-0.015em] text-ink">
                      Paste Policy Text or Markdown
                    </h2>
                    <p className="mt-0.5 text-[13px] text-ink-muted">
                      Ideal for draft policies, excerpts, or quick end-to-end tests against all 62 DPDP leaves.
                    </p>
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setTextTitle("FinPay India Privacy Policy");
                      setTextPublisher("FinPay Technologies Pvt. Ltd.");
                      setTextBody(SAMPLE_POLICY_TEXT);
                    }}
                    className="inline-flex items-center gap-1.5 rounded-[6px] border border-line bg-ground px-3 py-1.5 text-[12px] font-medium text-accent hover:border-accent transition-colors"
                  >
                    <Sparkles className="h-3.5 w-3.5" />
                    <span>Load sample policy</span>
                  </button>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mb-3">
                  <div>
                    <label
                      htmlFor="policy-title"
                      className="block text-[12px] font-medium text-ink-2 mb-1"
                    >
                      Document title (optional)
                    </label>
                    <input
                      id="policy-title"
                      type="text"
                      value={textTitle}
                      onChange={(e) => setTextTitle(e.target.value)}
                      placeholder="e.g., Acme India Privacy Policy"
                      className="w-full rounded-[6px] border border-line-strong bg-panel px-3 py-2 text-[13px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="policy-publisher"
                      className="block text-[12px] font-medium text-ink-2 mb-1"
                    >
                      Publisher / Data Fiduciary (optional)
                    </label>
                    <input
                      id="policy-publisher"
                      type="text"
                      value={textPublisher}
                      onChange={(e) => setTextPublisher(e.target.value)}
                      placeholder="e.g., Acme Technologies Pvt. Ltd."
                      className="w-full rounded-[6px] border border-line-strong bg-panel px-3 py-2 text-[13px] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none"
                    />
                  </div>
                </div>

                <div>
                  <label
                    htmlFor="policy-body"
                    className="block text-[12px] font-medium text-ink-2 mb-1"
                  >
                    Policy text or Markdown
                  </label>
                  <textarea
                    id="policy-body"
                    required
                    rows={8}
                    value={textBody}
                    onChange={(e) => setTextBody(e.target.value)}
                    placeholder="# Privacy Policy&#10;&#10;Paste full policy text or Markdown headings here…"
                    className="w-full rounded-[6px] border border-line-strong bg-panel px-3.5 py-2.5 font-mono text-[13px] leading-[1.55] text-ink placeholder:text-ink-muted/70 focus:border-accent focus:outline-none resize-y"
                  />
                </div>

                <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
                  <span className="font-mono text-[12px] text-ink-muted tabular">
                    {textBody.length.toLocaleString("en-IN")} characters
                  </span>
                  <button
                    type="submit"
                    disabled={isRunning || !textBody.trim()}
                    className="inline-flex items-center gap-2 rounded-[6px] bg-accent px-5 py-2 text-[14px] font-medium text-white hover:bg-accent-hover transition-colors disabled:opacity-50"
                  >
                    <span>Analyze Text</span>
                    <ArrowRight className="h-4 w-4" />
                  </button>
                </div>
              </form>
            )}
          </div>
        )}
      </section>

      {/* Recent Runs Quick-Open Strip */}
      {recent.length > 0 && (
        <section className="mt-8">
          <div className="flex items-center justify-between gap-2 mb-3">
            <h2 className="text-[14px] font-semibold uppercase tracking-[0.06em] text-ink-muted flex items-center gap-2">
              <Clock className="h-3.5 w-3.5" />
              <span>Recent Ephemeral Runs</span>
            </h2>
            <Link
              to="/history"
              className="text-[13px] font-medium text-accent hover:text-accent-hover no-underline"
            >
              View all →
            </Link>
          </div>
          <div className="divide-y divide-line rounded-[10px] border border-line bg-panel overflow-hidden">
            {recent.map((run) => (
              <Link
                key={run.analysis_id}
                to={`/analysis/${run.analysis_id}`}
                className="flex flex-wrap items-center justify-between gap-3 px-4 sm:px-5 py-3.5 text-ink no-underline hover:bg-ground/70 transition-colors"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="text-[14px] font-semibold text-ink truncate">
                      {run.title || "Untitled Document"}
                    </span>
                    <span className="rounded-[6px] bg-surface px-2 py-0.5 text-[11px] font-medium text-ink-2">
                      {formatDocumentKind(run.document_kind)}
                    </span>
                  </div>
                  <div className="mt-0.5 text-[12px] text-ink-muted font-mono tabular">
                    {formatTimestamp(run.created_at)} · {run.clause_count} clauses · {run.link_count}{" "}
                    DPDP links
                  </div>
                </div>
                <div className="flex items-center gap-4 text-[12px] font-mono tabular shrink-0">
                  {run.mandatory_total > 0 && (
                    <span className="text-st-addressed-fg">
                      {run.mandatory_addressed}/{run.mandatory_total} addressed
                    </span>
                  )}
                  {run.mandatory_conflict > 0 && (
                    <span className="text-st-conflict-fg font-semibold">
                      {run.mandatory_conflict} conflict
                    </span>
                  )}
                  <ArrowRight className="h-4 w-4 text-ink-muted" />
                </div>
              </Link>
            ))}
          </div>
        </section>
      )}

      {/* Architectural Guarantees Strip (calm, flat, zero card bloat) */}
      <section className="mt-10 grid grid-cols-1 md:grid-cols-3 gap-6 border-t border-line pt-7">
        <div>
          <h3 className="text-[14px] font-semibold text-ink">Verbatim source spans</h3>
          <p className="mt-1 text-[13px] leading-[1.5] text-ink-muted">
            Every extracted clause is sliced directly from canonical document text
            (<code className="font-mono text-[12px]">text[start:end] == quote</code>) and verified
            before persistence.
          </p>
        </div>
        <div>
          <h3 className="text-[14px] font-semibold text-ink">Separated obligation polarities</h3>
          <p className="mt-1 text-[13px] leading-[1.5] text-ink-muted">
            Mandatory duties (30), conditional Significant Data Fiduciary duties (3), permissive
            grounds (24), and user duties (5) are never collapsed into one misleading score.
          </p>
        </div>
        <div>
          <h3 className="text-[14px] font-semibold text-ink flex items-center gap-1.5">
            <Info className="h-3.5 w-3.5 text-accent shrink-0" />
            <span>Evidence, not legal verdicts</span>
          </h3>
          <p className="mt-1 text-[13px] leading-[1.5] text-ink-muted">
            A leaf marked <code className="font-mono text-[12px]">not_found_in_document</code>{" "}
            means no matching clause was detected — never proof of statutory omission or breach.
          </p>
        </div>
      </section>
    </div>
  );
}
