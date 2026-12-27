from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

BundleFormatLiteral = Literal[
    "json",
    "po",
    "arb",
    "markdown",
    "xliff",
    "android_xml",
    "ios_strings",
]
TranslationStatusLiteral = Literal["missing", "draft", "in_review", "approved", "rejected"]


class ProjectCreate(BaseModel):
    name: str = Field(min_length=2, max_length=200)
    slug: str | None = Field(default=None, max_length=120)
    description: str = ""
    source_locale: str = Field(default="en-US", min_length=2, max_length=24)
    target_locales: list[str] = Field(default_factory=lambda: ["es-MX", "de-DE"])
    default_format: BundleFormatLiteral = "json"


class ProjectRead(BaseModel):
    id: str
    slug: str
    name: str
    description: str
    source_locale: str
    target_locales: list[str]
    default_format: str
    created_at: datetime
    updated_at: datetime


class LocaleParityRead(BaseModel):
    locale: str
    total_keys: int
    translated_keys: int
    approved_keys: int
    draft_keys: int
    in_review_keys: int
    rejected_keys: int
    missing_keys: int
    stale_keys: int
    orphan_keys: int
    qa_error_keys: int
    parity_percent: float
    approval_percent: float
    missing_key_names: list[str]
    stale_key_names: list[str]
    qa_error_key_names: list[str]


class ParityMatrixRow(BaseModel):
    source_key_id: str
    key_name: str
    statuses: dict[str, str]
    stale_locales: list[str]
    qa_error_locales: list[str]


class ProjectParityResponse(BaseModel):
    project_id: str
    source_locale: str
    total_source_keys: int
    locales: list[LocaleParityRead]
    matrix: list[ParityMatrixRow]


class BundleImportRequest(BaseModel):
    format: BundleFormatLiteral
    content: str = Field(min_length=1)
    locale: str | None = None
    is_source: bool = True
    actor: str = "localization-engineer"
    mark_approved: bool = False


class BundleImportResponse(BaseModel):
    project_id: str
    format: BundleFormatLiteral
    is_source: bool
    locale: str
    parsed_count: int
    added_keys: list[str]
    updated_keys: list[str]
    unchanged_keys: list[str]
    stale_translations_flagged: int
    qa_findings_created: int


class QaFindingRead(BaseModel):
    id: str
    project_id: str
    translation_id: str
    key_name: str | None = None
    locale: str | None = None
    rule_code: str
    category: str
    severity: Literal["error", "warning", "info"]
    message: str
    suggestion: str | None = None
    resolved: bool
    created_at: datetime


class TranslationRead(BaseModel):
    id: str
    source_key_id: str
    locale: str
    translated_text: str
    status: str
    source_hash_at_translation: str
    provider: str
    tm_match_score: float | None = None
    reviewer: str | None = None
    review_comment: str | None = None
    reviewed_at: datetime | None = None
    cultural_notes: list[str]
    is_stale: bool
    qa_findings: list[QaFindingRead]


class CatalogEntryRead(BaseModel):
    source_key_id: str
    key_name: str
    source_text: str
    source_hash: str
    context: str | None = None
    max_length: int | None = None
    bundle_format: str
    placeholders: list[str]
    translation: TranslationRead | None = None


class TranslationUpsertRequest(BaseModel):
    translated_text: str
    status: Literal["draft", "in_review"] = "draft"
    actor: str = "translator"


class AiTranslateRequest(BaseModel):
    locale: str = Field(min_length=2, max_length=24)
    actor: str = "ai-copilot"


class TmMatchRead(BaseModel):
    segment_id: str
    source_text: str
    target_text: str
    domain_tag: str
    similarity_score: float
    match_type: Literal["exact", "high_fuzzy", "fuzzy"]
    usage_count: int


class AiTranslateResponse(BaseModel):
    entry: CatalogEntryRead
    provider_used: str
    pii_redacted: bool
    pii_redacted_count: int
    pii_redacted_types: list[str]
    tm_matches: list[TmMatchRead]
    cultural_notes: list[str]
    glossary_applied: list[str]


class BatchTranslateRequest(BaseModel):
    locale: str = Field(min_length=2, max_length=24)
    include_stale: bool = False
    limit: int = Field(default=25, ge=1, le=50)
    actor: str = "ai-batch-runner"


class BatchTranslateResponse(BaseModel):
    locale: str
    processed_count: int
    providers_used: dict[str, int]
    qa_findings_created: int
    updated_key_names: list[str]


class TmSegmentCreate(BaseModel):
    source_locale: str = "en-US"
    target_locale: str = Field(min_length=2, max_length=24)
    source_text: str = Field(min_length=1)
    target_text: str = Field(min_length=1)
    domain_tag: str = "general"
    quality_score: float = Field(default=1.0, ge=0.0, le=1.0)


class TmSegmentRead(BaseModel):
    id: str
    project_id: str | None
    source_locale: str
    target_locale: str
    source_text: str
    target_text: str
    domain_tag: str
    usage_count: int
    quality_score: float
    created_at: datetime


class TmSearchRequest(BaseModel):
    source_text: str = Field(min_length=1)
    target_locale: str = Field(min_length=2, max_length=24)
    min_score: float = Field(default=0.45, ge=0.0, le=1.0)
    limit: int = Field(default=5, ge=1, le=20)


class GlossaryTermCreate(BaseModel):
    source_term: str = Field(min_length=1, max_length=200)
    target_locale: str | None = "*"
    target_term: str = Field(min_length=1, max_length=200)
    do_not_translate: bool = False
    case_sensitive: bool = False
    forbidden_variants: list[str] = Field(default_factory=list)
    notes: str | None = None


class GlossaryTermRead(BaseModel):
    id: str
    project_id: str
    source_term: str
    target_locale: str | None
    target_term: str
    do_not_translate: bool
    case_sensitive: bool
    forbidden_variants: list[str]
    notes: str | None
    created_at: datetime


class QaRunRequest(BaseModel):
    locale: str | None = None
    include_nuance: bool = True
    actor: str = "qa-runner"


class QaRunResponse(BaseModel):
    project_id: str
    scanned_translations: int
    total_findings: int
    error_count: int
    warning_count: int
    info_count: int


class NuanceCheckRequest(BaseModel):
    source_text: str = Field(min_length=1)
    target_text: str = Field(min_length=1)
    source_locale: str = "en-US"
    target_locale: str = Field(min_length=2, max_length=24)
    include_llm_advice: bool = True


class NuanceIssueRead(BaseModel):
    rule_code: str
    category: str
    severity: Literal["error", "warning", "info"]
    message: str
    suggestion: str | None = None


class NuanceCheckResponse(BaseModel):
    issues: list[NuanceIssueRead]
    provider_used: str
    pii_redacted: bool
    pii_redacted_count: int
    pii_redacted_types: list[str]
    register_assessment: str
    llm_suggestions: list[str]


class ReviewQueueItemRead(BaseModel):
    translation_id: str
    source_key_id: str
    key_name: str
    locale: str
    source_text: str
    translated_text: str
    status: str
    provider: str
    is_stale: bool
    qa_error_count: int
    qa_warning_count: int
    qa_findings: list[QaFindingRead]
    updated_at: datetime


class ReviewDecisionRequest(BaseModel):
    decision: Literal["approved", "rejected", "in_review"]
    reviewer: str = Field(min_length=2, max_length=120)
    comment: str = ""
    override_text: str | None = None
    force_approve: bool = False


class ReviewDecisionResponse(BaseModel):
    translation: TranslationRead
    tm_harvested: bool
    audit_event_id: str


class PseudoLocalizeRequest(BaseModel):
    text: str | None = None
    mode: Literal["accented", "rtl_mirror"] = "accented"
    format: BundleFormatLiteral = "json"
    expansion_ratio: float = Field(default=0.35, ge=0.0, le=1.0)


class PseudoLocalizeResponse(BaseModel):
    mode: str
    format: str
    preview_text: str | None = None
    bundle_content: str | None = None
    key_count: int = 0


class CiGateRequest(BaseModel):
    locales: list[str] | None = None
    fail_on_missing: bool = True
    fail_on_stale: bool = True
    fail_on_qa_errors: bool = True
    require_approved: bool = False


class CiGateBlockingIssue(BaseModel):
    locale: str
    type: str
    count: int
    message: str
    keys: list[str]


class CiGateResponse(BaseModel):
    project_id: str
    passed: bool
    exit_code: int
    locales: list[LocaleParityRead]
    blocking_issues: list[CiGateBlockingIssue]


class ExportBundleResponse(BaseModel):
    project_id: str
    locale: str
    format: BundleFormatLiteral
    approved_only: bool
    pseudo_mode: str | None = None
    key_count: int
    filename: str
    content: str


class AuditEventRead(BaseModel):
    id: str
    project_id: str | None
    actor: str
    action: str
    entity_type: str
    entity_id: str
    details: dict[str, Any]
    chain_index: int = 0
    previous_hash: str = ""
    entry_hash: str = ""
    created_at: datetime


class AuditChainVerificationRead(BaseModel):
    valid: bool
    total_events: int
    verified_events: int
    head_hash: str
    broken_at_index: int | None = None
    broken_event_id: str | None = None
    reason: str | None = None


class UserRead(BaseModel):
    id: str
    email: str
    full_name: str
    role: str
    is_active: bool
    created_at: datetime


class RegisterRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    full_name: str = Field(min_length=2, max_length=200)
    password: str = Field(min_length=8, max_length=128)
    role: str = "viewer"


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserRead


class DemoAccountInfo(BaseModel):
    email: str
    full_name: str
    role: str
    default_password: str


class BackgroundJobRead(BaseModel):
    id: str
    project_id: str
    job_type: str
    status: str
    locale: str | None = None
    total_items: int
    processed_items: int
    result: dict[str, Any]
    error_message: str | None = None
    created_by: str
    created_at: datetime
    updated_at: datetime


class BatchJobRequest(BaseModel):
    locale: str = Field(min_length=2, max_length=24)
    include_stale: bool = False
    limit: int = Field(default=50, ge=1, le=200)


class QaJobRequest(BaseModel):
    locale: str | None = None
    include_nuance: bool = True


class GitIntegrationUpsert(BaseModel):
    provider: Literal["github", "gitlab"] = "github"
    repository: str = Field(min_length=3, max_length=255)
    branch: str = Field(default="main", min_length=1, max_length=120)
    source_path: str = Field(default="locales/en-US.json", min_length=1, max_length=255)
    target_path_template: str = Field(
        default="locales/{locale}.{ext}", min_length=1, max_length=255
    )
    bundle_format: BundleFormatLiteral = "json"


class GitIntegrationRead(BaseModel):
    id: str
    project_id: str
    provider: str
    repository: str
    branch: str
    source_path: str
    target_path_template: str
    bundle_format: str
    last_synced_sha: str | None = None
    last_synced_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class GitPullRequest(BaseModel):
    simulated_content: str | None = None
    commit_sha: str | None = None


class GitPullResponse(BaseModel):
    repository: str
    branch: str
    source_path: str
    commit_sha: str
    import_result: BundleImportResponse


class GitExportPrRequest(BaseModel):
    branch_name: str | None = None
    title: str | None = None
    approved_only: bool = True
    require_ci_gate: bool = True
    dry_run: bool = True


class GitExportPrFile(BaseModel):
    locale: str
    path: str
    key_count: int
    content: str


class GitExportPrResponse(BaseModel):
    repository: str
    base_branch: str
    head_branch: str
    title: str
    body: str
    dry_run: bool
    ci_gate_passed: bool
    pr_url: str | None = None
    files: list[GitExportPrFile]


class WorkerScheduleRead(BaseModel):
    task_key: str
    celery_task_name: str
    description: str
    interval_seconds: float
    schedule_label: str
    enabled: bool


class WorkerSchedulesResponse(BaseModel):
    execution_mode: str
    broker_configured: bool
    beat_schedule_count: int
    schedules: list[WorkerScheduleRead]


class WorkerTaskRunResponse(BaseModel):
    task_key: str
    celery_task_name: str
    status: Literal["completed", "queued", "failed"]
    execution_mode: Literal["inline", "celery"]
    duration_ms: float
    result: dict[str, Any]

