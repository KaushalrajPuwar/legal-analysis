import { CoverageBar } from "./CoverageBar";
import type { PolarityBucketSummary, ReportRollup } from "../types";

interface PolarityCoverageStripProps {
  rollup: ReportRollup;
  selectedPolarity: string | null;
  onSelectPolarity: (polarity: string | null) => void;
}

const BUCKET_META: Array<{
  field: keyof Pick<
    ReportRollup,
    "mandatory" | "conditional_sdf" | "permissive_or_exemption" | "user_duty"
  >;
  key: string;
  title: string;
  subtitle: string;
}> = [
  {
    field: "mandatory",
    key: "mandatory_fiduciary_obligation",
    title: "Mandatory Fiduciary Obligations",
    subtitle: "Core duties & rights · Ch. II–III",
  },
  {
    field: "conditional_sdf",
    key: "conditional_sdf_obligation",
    title: "Conditional SDF Duties",
    subtitle: "Sec. 10 · only if notified",
  },
  {
    field: "permissive_or_exemption",
    key: "permissive_ground_or_exemption",
    title: "Permissive Grounds & Exemptions",
    subtitle: "Optional · absence is normal",
  },
  {
    field: "user_duty",
    key: "user_duty",
    title: "Data Principal Duties",
    subtitle: "Sec. 15 · user obligations",
  },
];

function matchedCount(b: PolarityBucketSummary): number {
  return b.total - b.not_found_in_document;
}

export function PolarityCoverageStrip({
  rollup,
  selectedPolarity,
  onSelectPolarity,
}: PolarityCoverageStripProps) {
  return (
    <section aria-label="Statutory coverage by obligation polarity">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <div className="text-[12px] font-mono uppercase tracking-[0.06em] text-ink-muted">
          Coverage by statutory polarity (never blended into a single score)
        </div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-ink-muted">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-[2px] bg-st-addressed" />
            <span>Addressed</span>
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-[2px] bg-st-partial" />
            <span>Partial</span>
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-[2px] bg-st-conflict" />
            <span>Conflict</span>
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-[2px] bg-st-unclear" />
            <span>Unclear</span>
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2 w-2 rounded-[2px] hatch-notfound border border-line-strong" />
            <span>Not found</span>
          </span>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3">
        {BUCKET_META.map((item) => {
          const bucket = rollup[item.field];
          const active = selectedPolarity === item.key;
          const matched = matchedCount(bucket);

          return (
            <button
              key={item.key}
              type="button"
              onClick={() => onSelectPolarity(active ? null : item.key)}
              className={[
                "text-left rounded-[10px] border p-4 transition-colors",
                active
                  ? "border-accent bg-accent-soft/45"
                  : "border-line bg-panel hover:border-line-strong",
              ].join(" ")}
            >
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <div className="text-[13px] font-semibold text-ink leading-snug">
                    {item.title}
                  </div>
                  <div className="mt-0.5 text-[11px] text-ink-muted">{item.subtitle}</div>
                </div>
                <div className="font-mono text-[16px] font-semibold text-ink tabular whitespace-nowrap shrink-0">
                  {matched}
                  <span className="text-[12px] font-normal text-ink-muted">/{bucket.total}</span>
                </div>
              </div>

              <div className="mt-3">
                <CoverageBar bucket={bucket} heightClass="h-2" />
              </div>

              <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-[11px] tabular">
                <span className="text-st-addressed-fg">{bucket.addressed} addr</span>
                {bucket.partially_addressed > 0 && (
                  <span className="text-st-partial-fg">{bucket.partially_addressed} part</span>
                )}
                {bucket.potential_conflict > 0 && (
                  <span className="text-st-conflict-fg font-semibold">
                    {bucket.potential_conflict} conflict
                  </span>
                )}
                {bucket.unclear_abstain > 0 && (
                  <span className="text-st-unclear-fg">{bucket.unclear_abstain} unclear</span>
                )}
                <span className="text-ink-muted">{bucket.not_found_in_document} not found</span>
              </div>
            </button>
          );
        })}
      </div>
    </section>
  );
}
