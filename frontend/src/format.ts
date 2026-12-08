import type { ClauseScope, LeafCoverageStatus, ObligationKind, SectionRollupStatus } from "./types";

export function formatInrCap(amount: number | null | undefined): string {
  if (amount == null) return "No cap specified";
  const crore = 10_000_000;
  if (amount >= crore && amount % crore === 0) {
    return `₹${amount / crore} Cr`;
  }
  return `₹${amount.toLocaleString("en-IN")}`;
}

export function formatConfidence(value: number | null | undefined): string {
  if (value == null) return "—";
  return `${Math.round(value * 100)}%`;
}

export function formatRelativeExpiry(iso: string): string {
  const target = new Date(iso).getTime();
  const diffMs = target - Date.now();
  if (Number.isNaN(target)) return iso;
  if (diffMs <= 0) return "Expired";
  const hours = Math.floor(diffMs / 3_600_000);
  const mins = Math.floor((diffMs % 3_600_000) / 60_000);
  if (hours >= 1) return `Expires in ${hours}h ${mins}m`;
  return `Expires in ${Math.max(mins, 1)}m`;
}

export function formatTimestamp(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString("en-IN", {
    day: "2-digit",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export const STATUS_META: Record<
  SectionRollupStatus,
  {
    label: string;
    shortLabel: string;
    description: string;
    markColor: string;
    bgClass: string;
    fgClass: string;
    dotClass: string;
  }
> = {
  addressed: {
    label: "Addressed",
    shortLabel: "Addressed",
    description: "Matched policy quote directly addresses the core elements of this provision.",
    markColor: "#048a7a",
    bgClass: "bg-st-addressed-bg",
    fgClass: "text-st-addressed-fg",
    dotClass: "bg-st-addressed",
  },
  partially_addressed: {
    label: "Partially addressed",
    shortLabel: "Partial",
    description: "Policy touches this provision but appears to omit specific statutory elements.",
    markColor: "#cc7700",
    bgClass: "bg-st-partial-bg",
    fgClass: "text-st-partial-fg",
    dotClass: "bg-st-partial",
  },
  potential_conflict: {
    label: "Potential conflict",
    shortLabel: "Conflict",
    description: "Quoted policy language appears in tension with the statutory requirement; review manually.",
    markColor: "#c93135",
    bgClass: "bg-st-conflict-bg",
    fgClass: "text-st-conflict-fg",
    dotClass: "bg-st-conflict",
  },
  unclear_abstain: {
    label: "Unclear (abstained)",
    shortLabel: "Unclear",
    description: "Matched quote is too general or indirect to evaluate reliably; model abstained.",
    markColor: "#245cb8",
    bgClass: "bg-st-unclear-bg",
    fgClass: "text-st-unclear-fg",
    dotClass: "bg-st-unclear",
  },
  not_found_in_document: {
    label: "Not found in document",
    shortLabel: "Not found",
    description: "No matching clause was detected in this document — not a determination of omission or breach.",
    markColor: "#cbd6d3",
    bgClass: "bg-st-notfound-bg",
    fgClass: "text-st-notfound-fg",
    dotClass: "bg-st-notfound",
  },
  referenced: {
    label: "Referenced",
    shortLabel: "Referenced",
    description: "Optional or permissive statutory ground was referenced by matched policy language.",
    markColor: "#048a7a",
    bgClass: "bg-st-addressed-bg",
    fgClass: "text-st-addressed-fg",
    dotClass: "bg-st-addressed",
  },
  not_referenced: {
    label: "Not referenced",
    shortLabel: "Not ref.",
    description: "Permissive statutory ground or exemption was not invoked in this policy.",
    markColor: "#cbd6d3",
    bgClass: "bg-st-notfound-bg",
    fgClass: "text-st-notfound-fg",
    dotClass: "bg-st-notfound",
  },
};

export const OBLIGATION_META: Record<
  ObligationKind | string,
  {
    label: string;
    shortLabel: string;
    helper: string;
  }
> = {
  mandatory_fiduciary_obligation: {
    label: "Mandatory Fiduciary Obligations & Rights",
    shortLabel: "Mandatory",
    helper: "Core statutory duties & Data Principal rights across Chapters II–III (30 leaves).",
  },
  conditional_sdf_obligation: {
    label: "Conditional Significant Data Fiduciary",
    shortLabel: "Conditional SDF",
    helper: "Section 10 duties apply only if notified as a Significant Data Fiduciary by the Central Government (3 leaves).",
  },
  permissive_ground_or_exemption: {
    label: "Permissive Grounds & Exemptions",
    shortLabel: "Permissive / Exemption",
    helper: "Optional statutory grounds (Sec 7, 16, 17). Absence in a policy is never an issue (24 leaves).",
  },
  user_duty: {
    label: "Data Principal Duties",
    shortLabel: "User Duty",
    helper: "Section 15 obligations resting on users rather than the company (5 leaves).",
  },
  procedural_or_institutional: {
    label: "Procedural & Institutional",
    shortLabel: "Institutional",
    helper: "Definitions, Data Protection Board governance, appeals, penalties, and rulemaking.",
  },
};

export const SCOPE_META: Record<
  ClauseScope,
  {
    label: string;
    shortLabel: string;
    description: string;
    pillClass: string;
  }
> = {
  applicable_disclosure: {
    label: "Applicable disclosure",
    shortLabel: "Applicable",
    description: "Substantive privacy practice routed through Stage 5 DPDP mapping.",
    pillClass: "bg-accent-soft text-accent border border-accent/20",
  },
  definition_or_glossary: {
    label: "Definition / glossary",
    shortLabel: "Definition",
    description: "Terminology definition; skipped in Stage 5 when confidence is high.",
    pillClass: "bg-st-unclear-bg text-st-unclear-fg border border-st-unclear/20",
  },
  foreign_jurisdiction_only: {
    label: "Foreign jurisdiction only",
    shortLabel: "Foreign only",
    description: "GDPR / CCPA / non-India specific notice; excluded from Indian DPDP mapping.",
    pillClass: "bg-st-partial-bg text-st-partial-fg border border-st-partial/20",
  },
  boilerplate_or_navigation: {
    label: "Boilerplate / navigation",
    shortLabel: "Boilerplate",
    description: "Table of contents, copyright footer, or navigational chrome.",
    pillClass: "bg-surface text-ink-muted border border-line",
  },
};

export function statusOrder(status: LeafCoverageStatus): number {
  switch (status) {
    case "potential_conflict":
      return 0;
    case "partially_addressed":
      return 1;
    case "unclear_abstain":
      return 2;
    case "not_found_in_document":
      return 3;
    case "addressed":
      return 4;
  }
}

export function formatDocumentKind(kind: string): string {
  switch (kind) {
    case "privacy_policy":
      return "Privacy Policy";
    case "terms":
      return "Terms of Service";
    case "combined":
      return "Combined Policy & Terms";
    case "statute":
      return "Statute";
    default:
      return "Document";
  }
}

export function formatSourceType(sourceType: string): string {
  switch (sourceType) {
    case "corpus_policies":
      return "Curated corpus";
    case "corpus_legal":
      return "Statute corpus";
    case "url":
      return "Public URL";
    case "pdf_upload":
      return "Uploaded PDF";
    case "text_input":
      return "Pasted text";
    default:
      return sourceType.replace(/_/g, " ");
  }
}
