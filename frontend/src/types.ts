export type DocumentKind =
  | "privacy_policy"
  | "terms"
  | "combined"
  | "statute"
  | "unknown";

export type ClauseScope =
  | "applicable_disclosure"
  | "definition_or_glossary"
  | "foreign_jurisdiction_only"
  | "boilerplate_or_navigation";

export type LeafCoverageStatus =
  | "addressed"
  | "partially_addressed"
  | "potential_conflict"
  | "unclear_abstain"
  | "not_found_in_document";

export type SectionRollupStatus =
  | LeafCoverageStatus
  | "referenced"
  | "not_referenced";

export type ObligationKind =
  | "mandatory_fiduciary_obligation"
  | "conditional_sdf_obligation"
  | "permissive_ground_or_exemption"
  | "user_duty"
  | "procedural_or_institutional";

export interface SourceSpan {
  section: string | null;
  section_path: string[];
  page: number | null;
  start: number;
  end: number;
  quote: string;
}

export interface PolicyClause {
  clause_id: string;
  source_span: SourceSpan;
  unit_count: number;
  merge_confidences: number[];
  scope: ClauseScope;
  scope_confidence: number;
  extraction_method: string;
  legal_mapping_status: string;
}

export interface ClauseStatuteLink {
  clause_id: string;
  statute_node_id: string;
  statute_citation: string;
  section_confidence: number;
  leaf_confidence: number;
  verified_confidence: number;
}

export interface StatuteLeafAssessment {
  node_id: string;
  citation: string;
  section_title: string | null;
  tree_path: string[];
  obligation_kind: ObligationKind | string;
  status: LeafCoverageStatus;
  status_confidence: number | null;
  matched_clause_ids: string[];
  depends_on_rules: boolean;
  rule_authority_ids: string[];
  max_penalty_inr: number | null;
  penalty_citation: string | null;
  is_residual_penalty: boolean;
}

export interface MatchedClauseEvidence {
  clause_id: string;
  section: string | null;
  section_path: string[];
  page: number | null;
  start: number;
  end: number;
  quote: string;
  verified_confidence: number;
}

export interface LeafEvidenceItem {
  node_id: string;
  citation: string;
  section_title: string | null;
  obligation_kind: ObligationKind | string;
  status: LeafCoverageStatus;
  status_confidence: number | null;
  statute_excerpt: string;
  depends_on_rules: boolean;
  rule_authority_ids: string[];
  max_penalty_inr: number | null;
  penalty_citation: string | null;
  is_residual_penalty: boolean;
  matched_clauses: MatchedClauseEvidence[];
}

export interface SectionRollup {
  section_id: string;
  citation: string;
  title: string | null;
  status: SectionRollupStatus;
  is_mandatory_section: boolean;
  counts_by_status: Record<string, number>;
  max_penalty_inr: number | null;
  leaves: LeafEvidenceItem[];
}

export interface ChapterRollup {
  chapter_id: string;
  citation: string;
  title: string | null;
  counts_by_status: Record<string, number>;
  sections: SectionRollup[];
}

export interface PolarityBucketSummary {
  obligation_kind: string;
  total: number;
  addressed: number;
  partially_addressed: number;
  potential_conflict: number;
  unclear_abstain: number;
  not_found_in_document: number;
}

export interface ReviewHighlight {
  priority_rank: number;
  category: "potential_conflict" | "mandatory_not_found" | "mandatory_needs_review" | string;
  node_id: string;
  citation: string;
  section_title: string | null;
  obligation_kind: string;
  status: LeafCoverageStatus;
  status_confidence: number | null;
  max_penalty_inr: number | null;
  penalty_citation: string | null;
  depends_on_rules: boolean;
  reason: string;
  matched_clauses: MatchedClauseEvidence[];
}

export interface ReportRollup {
  statute_slug: string;
  statute_title: string;
  mandatory: PolarityBucketSummary;
  conditional_sdf: PolarityBucketSummary;
  permissive_or_exemption: PolarityBucketSummary;
  user_duty: PolarityBucketSummary;
  chapters: ChapterRollup[];
  review_highlights: ReviewHighlight[];
}

export interface DocumentMetadata {
  source_type: string;
  source_url: string | null;
  retrieved_at: string;
  title: string | null;
  publisher: string | null;
  effective_date: string | null;
  content_sha256: string;
  document_kind: DocumentKind;
  page_count: number | null;
  warnings: string[];
}

export interface AnalysisReport {
  analysis_id: string;
  created_at: string;
  expires_at: string;
  metadata: DocumentMetadata;
  summary: string;
  clauses: PolicyClause[];
  clause_counts_by_scope: Record<string, number>;
  statute_slug: string | null;
  clause_links: ClauseStatuteLink[];
  leaf_assessments: StatuteLeafAssessment[];
  leaf_counts_by_status: Record<string, number>;
  rollup: ReportRollup | null;
  limitations: string[];
}

export interface AnalysisSummary {
  analysis_id: string;
  created_at: string;
  expires_at: string;
  title: string | null;
  publisher: string | null;
  source_type: string;
  source_url: string | null;
  document_kind: DocumentKind;
  effective_date: string | null;
  clause_count: number;
  applicable_clause_count: number;
  link_count: number;
  mandatory_addressed: number;
  mandatory_partial: number;
  mandatory_conflict: number;
  mandatory_not_found: number;
  mandatory_total: number;
  review_highlight_count: number;
}

export interface AnalysisJobStatus {
  job_id: string;
  status: "queued" | "running" | "completed" | "failed";
  source_label: string;
  stage: number;
  stage_label: string;
  detail: string;
  progress: number;
  created_at: string;
  updated_at: string;
  analysis_id: string | null;
  error: string | null;
  error_status_code: number | null;
}

export interface CorpusSource {
  slug: string;
  kind: string;
  title: string;
  publisher: string;
  source_url: string;
  scope_note: string | null;
  retrieved_at: string | null;
}

export interface SystemStatus {
  status: string;
  kev_reachable: boolean;
  kev_base_url: string;
  statute_slug: string;
  statute_title: string;
  mappable_leaves: number;
  retention_hours: number;
}

export interface StatuteDefinition {
  term: string;
  node_id: string;
  citation: string;
  definition: string;
}

export interface CrossReference {
  target_id: string;
  target_citation: string;
  raw_mention: string;
  target_summary: string;
}

export interface PenaltyInfo {
  entry_number: number;
  citation: string;
  description: string;
  penalty_text: string;
  max_penalty_inr: number | null;
  is_residual: boolean;
}

export interface StatuteNode {
  node_id: string;
  kind: string;
  label: string;
  citation: string;
  title: string | null;
  tree_path: string[];
  start: number;
  end: number;
  page_start: number | null;
  page_end: number | null;
  quote: string;
  resolved_text: string;
  obligation_kind: ObligationKind | string;
  is_mappable_leaf: boolean;
  depends_on_rules: boolean;
  rule_authority_ids: string[];
  defined_terms: string[];
  cross_references: CrossReference[];
  schedule_penalty: PenaltyInfo | null;
  children: StatuteNode[];
}

export interface StatuteTree {
  slug: string;
  title: string;
  short_title: string;
  act_number: string;
  jurisdiction: string;
  authority: string;
  assent_date: string;
  status: string;
  source_url: string;
  raw_sha256: string;
  text_sha256: string;
  mappable_leaf_ids: string[];
  definitions: Record<string, StatuteDefinition>;
  schedule: PenaltyInfo[];
  stats: Record<string, number>;
  root: StatuteNode;
}
