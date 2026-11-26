export type BundleFormat =
  | 'json'
  | 'po'
  | 'arb'
  | 'markdown'
  | 'xliff'
  | 'android_xml'
  | 'ios_strings';
export type TranslationStatus = 'missing' | 'draft' | 'in_review' | 'approved' | 'rejected';
export type QaSeverity = 'error' | 'warning' | 'info';

export interface HealthStatus {
  status: string;
  service: string;
  app_name: string;
  version: string;
  environment: string;
  llm_provider: string;
}

export interface User {
  id: string;
  email: string;
  full_name: string;
  role: string;
  is_active: boolean;
  created_at: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  user: User;
}

export interface DemoAccountInfo {
  email: string;
  full_name: string;
  role: string;
  default_password: string;
}

export interface Project {
  id: string;
  slug: string;
  name: string;
  description: string;
  source_locale: string;
  target_locales: string[];
  default_format: BundleFormat;
  created_at: string;
  updated_at: string;
}

export interface ProjectCreatePayload {
  name: string;
  slug?: string;
  description?: string;
  source_locale: string;
  target_locales: string[];
  default_format: BundleFormat;
}

export interface LocaleParity {
  locale: string;
  total_keys: number;
  translated_keys: number;
  approved_keys: number;
  draft_keys: number;
  in_review_keys: number;
  rejected_keys: number;
  missing_keys: number;
  stale_keys: number;
  orphan_keys: number;
  qa_error_keys: number;
  parity_percent: number;
  approval_percent: number;
  missing_key_names: string[];
  stale_key_names: string[];
  qa_error_key_names: string[];
}

export interface ParityMatrixRow {
  source_key_id: string;
  key_name: string;
  statuses: Record<string, string>;
  stale_locales: string[];
  qa_error_locales: string[];
}

export interface ProjectParity {
  project_id: string;
  source_locale: string;
  total_source_keys: number;
  locales: LocaleParity[];
  matrix: ParityMatrixRow[];
}

export interface QaFinding {
  id: string;
  project_id: string;
  translation_id: string;
  key_name: string | null;
  locale: string | null;
  rule_code: string;
  category: string;
  severity: QaSeverity;
  message: string;
  suggestion: string | null;
  resolved: boolean;
  created_at: string;
}

export interface Translation {
  id: string;
  source_key_id: string;
  locale: string;
  translated_text: string;
  status: TranslationStatus;
  source_hash_at_translation: string;
  provider: string;
  tm_match_score: number | null;
  reviewer: string | null;
  review_comment: string | null;
  reviewed_at: string | null;
  cultural_notes: string[];
  is_stale: boolean;
  qa_findings: QaFinding[];
}

export interface CatalogEntry {
  source_key_id: string;
  key_name: string;
  source_text: string;
  source_hash: string;
  context: string | null;
  max_length: number | null;
  bundle_format: string;
  placeholders: string[];
  translation: Translation | null;
}

export interface BundleImportResult {
  project_id: string;
  format: BundleFormat;
  is_source: boolean;
  locale: string;
  parsed_count: number;
  added_keys: string[];
  updated_keys: string[];
  unchanged_keys: string[];
  stale_translations_flagged: number;
  qa_findings_created: number;
}

export interface TmMatch {
  segment_id: string;
  source_text: string;
  target_text: string;
  domain_tag: string;
  similarity_score: number;
  match_type: 'exact' | 'high_fuzzy' | 'fuzzy';
  usage_count: number;
}

export interface AiTranslateResult {
  entry: CatalogEntry;
  provider_used: string;
  pii_redacted: boolean;
  pii_redacted_count: number;
  pii_redacted_types: string[];
  tm_matches: TmMatch[];
  cultural_notes: string[];
  glossary_applied: string[];
}

export interface BatchTranslateResult {
  locale: string;
  processed_count: number;
  providers_used: Record<string, number>;
  qa_findings_created: number;
  updated_key_names: string[];
}

export interface TmSegment {
  id: string;
  project_id: string | null;
  source_locale: string;
  target_locale: string;
  source_text: string;
  target_text: string;
  domain_tag: string;
  usage_count: number;
  quality_score: number;
  created_at: string;
}

export interface GlossaryTerm {
  id: string;
  project_id: string;
  source_term: string;
  target_locale: string | null;
  target_term: string;
  do_not_translate: boolean;
  case_sensitive: boolean;
  forbidden_variants: string[];
  notes: string | null;
  created_at: string;
}

export interface QaRunResult {
  project_id: string;
  scanned_translations: number;
  total_findings: number;
  error_count: number;
  warning_count: number;
  info_count: number;
}

export interface NuanceIssue {
  rule_code: string;
  category: string;
  severity: QaSeverity;
  message: string;
  suggestion: string | null;
}

export interface NuanceCheckResult {
  issues: NuanceIssue[];
  provider_used: string;
  pii_redacted: boolean;
  pii_redacted_count: number;
  pii_redacted_types: string[];
  register_assessment: string;
  llm_suggestions: string[];
}

export interface ReviewQueueItem {
  translation_id: string;
  source_key_id: string;
  key_name: string;
  locale: string;
  source_text: string;
  translated_text: string;
  status: TranslationStatus;
  provider: string;
  is_stale: boolean;
  qa_error_count: number;
  qa_warning_count: number;
  qa_findings: QaFinding[];
  updated_at: string;
}

export interface ReviewDecisionResult {
  translation: Translation;
  tm_harvested: boolean;
  audit_event_id: string;
}

export interface PseudoLocalizeResult {
  mode: 'accented' | 'rtl_mirror';
  format: BundleFormat;
  preview_text: string | null;
  bundle_content: string | null;
  key_count: number;
}

export interface CiGateBlockingIssue {
  locale: string;
  type: string;
  count: number;
  message: string;
  keys: string[];
}

export interface CiGateResult {
  project_id: string;
  passed: boolean;
  exit_code: number;
  locales: LocaleParity[];
  blocking_issues: CiGateBlockingIssue[];
}

export interface ExportBundleResult {
  project_id: string;
  locale: string;
  format: BundleFormat;
  approved_only: boolean;
  pseudo_mode: string | null;
  key_count: number;
  filename: string;
  content: string;
}

export interface AuditEvent {
  id: string;
  project_id: string | null;
  actor: string;
  action: string;
  entity_type: string;
  entity_id: string;
  details: Record<string, unknown>;
  created_at: string;
}

export interface BackgroundJob {
  id: string;
  project_id: string;
  job_type: string;
  status: string;
  locale: string | null;
  total_items: number;
  processed_items: number;
  result: Record<string, unknown>;
  error_message: string | null;
  created_by: string;
  created_at: string;
  updated_at: string;
}

export interface GitIntegration {
  id: string;
  project_id: string;
  provider: 'github' | 'gitlab';
  repository: string;
  branch: string;
  source_path: string;
  target_path_template: string;
  bundle_format: BundleFormat;
  last_synced_sha: string | null;
  last_synced_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface GitPullResult {
  repository: string;
  branch: string;
  source_path: string;
  commit_sha: string;
  import_result: BundleImportResult;
}

export interface GitExportPrFile {
  locale: string;
  path: string;
  key_count: number;
  content: string;
}

export interface GitExportPrResult {
  repository: string;
  base_branch: string;
  head_branch: string;
  title: string;
  body: string;
  dry_run: boolean;
  ci_gate_passed: boolean;
  pr_url: string | null;
  files: GitExportPrFile[];
}
