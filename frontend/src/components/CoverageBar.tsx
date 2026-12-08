import type { PolarityBucketSummary } from "../types";

interface CoverageBarProps {
  bucket: PolarityBucketSummary;
  heightClass?: string;
}

const SEGMENTS: Array<{
  key: keyof Pick<
    PolarityBucketSummary,
    | "addressed"
    | "partially_addressed"
    | "potential_conflict"
    | "unclear_abstain"
    | "not_found_in_document"
  >;
  label: string;
  barClass: string;
}> = [
  { key: "addressed", label: "Addressed", barClass: "bg-st-addressed" },
  { key: "partially_addressed", label: "Partial", barClass: "bg-st-partial" },
  { key: "potential_conflict", label: "Potential conflict", barClass: "bg-st-conflict" },
  { key: "unclear_abstain", label: "Unclear", barClass: "bg-st-unclear" },
  { key: "not_found_in_document", label: "Not found", barClass: "hatch-notfound" },
];

export function CoverageBar({ bucket, heightClass = "h-2.5" }: CoverageBarProps) {
  const total = Math.max(bucket.total, 1);

  return (
    <div
      className={`flex w-full overflow-hidden rounded-[4px] bg-surface gap-[2px] ${heightClass}`}
      role="img"
      aria-label={`${bucket.addressed} addressed, ${bucket.partially_addressed} partial, ${bucket.potential_conflict} potential conflict, ${bucket.unclear_abstain} unclear, ${bucket.not_found_in_document} not found out of ${bucket.total}`}
    >
      {SEGMENTS.map((seg) => {
        const count = bucket[seg.key];
        if (count <= 0) return null;
        const pct = (count / total) * 100;
        return (
          <div
            key={seg.key}
            style={{ width: `${pct}%` }}
            className={`${seg.barClass} h-full transition-all duration-300`}
            title={`${seg.label}: ${count} of ${bucket.total}`}
          />
        );
      })}
    </div>
  );
}
