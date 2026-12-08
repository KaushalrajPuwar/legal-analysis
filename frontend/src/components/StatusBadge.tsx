import {
  AlertTriangle,
  Bookmark,
  CheckCircle2,
  CircleDot,
  HelpCircle,
  MinusCircle,
} from "lucide-react";
import { STATUS_META } from "../format";
import type { SectionRollupStatus } from "../types";

interface StatusBadgeProps {
  status: SectionRollupStatus;
  compact?: boolean;
  confidence?: number | null;
}

export function StatusIcon({
  status,
  className = "h-3.5 w-3.5 shrink-0",
}: {
  status: SectionRollupStatus;
  className?: string;
}) {
  switch (status) {
    case "addressed":
      return <CheckCircle2 className={className} />;
    case "partially_addressed":
      return <CircleDot className={className} />;
    case "potential_conflict":
      return <AlertTriangle className={className} />;
    case "unclear_abstain":
      return <HelpCircle className={className} />;
    case "referenced":
      return <Bookmark className={className} />;
    case "not_found_in_document":
    case "not_referenced":
    default:
      return <MinusCircle className={className} />;
  }
}

export function StatusBadge({ status, compact = false, confidence }: StatusBadgeProps) {
  const meta = STATUS_META[status] ?? STATUS_META.not_found_in_document;
  return (
    <span
      className={[
        "inline-flex items-center gap-1.5 rounded-[6px] font-medium whitespace-nowrap",
        compact ? "px-2 py-0.5 text-[11px]" : "px-2.5 py-1 text-[12px]",
        meta.bgClass,
        meta.fgClass,
      ].join(" ")}
      title={meta.description}
    >
      <StatusIcon status={status} className={compact ? "h-3 w-3 shrink-0" : "h-3.5 w-3.5 shrink-0"} />
      <span>{compact ? meta.shortLabel : meta.label}</span>
      {confidence != null && (
        <span className="font-mono text-[11px] opacity-80 tabular">
          {Math.round(confidence * 100)}%
        </span>
      )}
    </span>
  );
}
