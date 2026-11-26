import type {
  AiTranslateResult,
  AuditEvent,
  BackgroundJob,
  BatchTranslateResult,
  BundleFormat,
  BundleImportResult,
  CatalogEntry,
  CiGateResult,
  DemoAccountInfo,
  ExportBundleResult,
  GitExportPrResult,
  GitIntegration,
  GitPullResult,
  GlossaryTerm,
  HealthStatus,
  NuanceCheckResult,
  Project,
  ProjectCreatePayload,
  ProjectParity,
  PseudoLocalizeResult,
  QaFinding,
  QaRunResult,
  ReviewDecisionResult,
  ReviewQueueItem,
  TmMatch,
  TmSegment,
  TokenResponse,
  User,
} from '../types/api';

const TOKEN_STORAGE_KEY = 'ai_l10n_access_token';
let memoryToken: string | null = null;

export function getAuthToken(): string | null {
  if (memoryToken) return memoryToken;
  try {
    memoryToken = window.localStorage.getItem(TOKEN_STORAGE_KEY);
  } catch {
    memoryToken = null;
  }
  return memoryToken;
}

export function setAuthToken(token: string | null): void {
  memoryToken = token;
  try {
    if (token) {
      window.localStorage.setItem(TOKEN_STORAGE_KEY, token);
    } else {
      window.localStorage.removeItem(TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage errors in restricted contexts
  }
}

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function parseErrorResponse(response: Response): Promise<never> {
  let message = `HTTP ${response.status}`;
  try {
    const payload = (await response.json()) as { detail?: string };
    if (payload.detail) {
      message = payload.detail;
    }
  } catch {
    // Keep generic HTTP error text when body is empty or non-JSON
  }
  throw new ApiError(response.status, message);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getAuthToken();
  const isFormData = init?.body instanceof FormData;
  const headers: Record<string, string> = {};
  if (!isFormData) {
    headers['Content-Type'] = 'application/json';
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetch(`/api/v1${path}`, {
    ...init,
    headers: {
      ...headers,
      ...(init?.headers as Record<string, string> | undefined),
    },
  });

  if (!response.ok) {
    return parseErrorResponse(response);
  }

  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export async function fetchHealth(): Promise<HealthStatus> {
  const response = await fetch('/api/v1/health');
  if (!response.ok) {
    throw new ApiError(response.status, `Health check failed (${response.status})`);
  }
  return (await response.json()) as HealthStatus;
}

export const apiClient = {
  login: (email: string, password: string) =>
    request<TokenResponse>('/auth/login', {
      method: 'POST',
      body: JSON.stringify({ email, password }),
    }),
  register: (payload: { email: string; full_name: string; password: string; role?: string }) =>
    request<TokenResponse>('/auth/register', {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  getMe: () => request<User>('/auth/me'),
  listDemoAccounts: () => request<DemoAccountInfo[]>('/auth/demo-accounts'),

  listProjects: () => request<Project[]>('/projects'),
  createProject: (payload: ProjectCreatePayload) =>
    request<Project>('/projects', { method: 'POST', body: JSON.stringify(payload) }),
  seedDemoProject: () => request<Project>('/projects/seed-demo', { method: 'POST' }),
  deleteProject: (projectId: string) =>
    request<void>(`/projects/${projectId}`, { method: 'DELETE' }),

  getParity: (projectId: string) => request<ProjectParity>(`/projects/${projectId}/catalogs/parity`),
  listEntries: (
    projectId: string,
    params: {
      locale: string;
      status?: string;
      onlyQaErrors?: boolean;
      onlyStale?: boolean;
      search?: string;
    },
  ) => {
    const query = new URLSearchParams({ locale: params.locale });
    if (params.status) query.set('status', params.status);
    if (params.onlyQaErrors) query.set('only_qa_errors', 'true');
    if (params.onlyStale) query.set('only_stale', 'true');
    if (params.search?.trim()) query.set('search', params.search.trim());
    return request<CatalogEntry[]>(`/projects/${projectId}/catalogs/entries?${query.toString()}`);
  },
  importBundle: (
    projectId: string,
    payload: {
      format: BundleFormat;
      content: string;
      locale?: string;
      is_source: boolean;
      mark_approved?: boolean;
    },
  ) =>
    request<BundleImportResult>(`/projects/${projectId}/catalogs/import`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  uploadBundle: (
    projectId: string,
    payload: { file: File; format?: BundleFormat; locale?: string; is_source: boolean },
  ) => {
    const form = new FormData();
    form.append('file', payload.file);
    if (payload.format) form.append('format', payload.format);
    if (payload.locale) form.append('locale', payload.locale);
    form.append('is_source', String(payload.is_source));
    return request<BundleImportResult>(`/projects/${projectId}/catalogs/upload`, {
      method: 'POST',
      body: form,
    });
  },
  upsertTranslation: (
    projectId: string,
    sourceKeyId: string,
    locale: string,
    payload: { translated_text: string; status: 'draft' | 'in_review'; actor?: string },
  ) =>
    request<CatalogEntry>(
      `/projects/${projectId}/catalogs/entries/${sourceKeyId}/translations/${encodeURIComponent(locale)}`,
      { method: 'PUT', body: JSON.stringify(payload) },
    ),
  aiTranslateEntry: (projectId: string, sourceKeyId: string, locale: string) =>
    request<AiTranslateResult>(`/projects/${projectId}/catalogs/entries/${sourceKeyId}/translate`, {
      method: 'POST',
      body: JSON.stringify({ locale }),
    }),
  batchTranslateMissing: (projectId: string, locale: string, includeStale = false) =>
    request<BatchTranslateResult>(`/projects/${projectId}/catalogs/translate-missing`, {
      method: 'POST',
      body: JSON.stringify({ locale, include_stale: includeStale }),
    }),

  listTmSegments: (projectId: string, locale?: string) => {
    const q = locale ? `?locale=${encodeURIComponent(locale)}` : '';
    return request<TmSegment[]>(`/projects/${projectId}/tm${q}`);
  },
  createTmSegment: (
    projectId: string,
    payload: {
      source_locale: string;
      target_locale: string;
      source_text: string;
      target_text: string;
      domain_tag: string;
    },
  ) =>
    request<TmSegment>(`/projects/${projectId}/tm`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteTmSegment: (projectId: string, segmentId: string) =>
    request<void>(`/projects/${projectId}/tm/${segmentId}`, { method: 'DELETE' }),
  searchTm: (
    projectId: string,
    payload: { source_text: string; target_locale: string; min_score?: number; limit?: number },
  ) =>
    request<TmMatch[]>(`/projects/${projectId}/tm/search`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listGlossaryTerms: (projectId: string) =>
    request<GlossaryTerm[]>(`/projects/${projectId}/glossary`),
  createGlossaryTerm: (
    projectId: string,
    payload: {
      source_term: string;
      target_locale: string;
      target_term: string;
      do_not_translate: boolean;
      case_sensitive: boolean;
      forbidden_variants: string[];
      notes?: string;
    },
  ) =>
    request<GlossaryTerm>(`/projects/${projectId}/glossary`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  deleteGlossaryTerm: (projectId: string, termId: string) =>
    request<void>(`/projects/${projectId}/glossary/${termId}`, { method: 'DELETE' }),

  runQa: (projectId: string, payload: { locale?: string; include_nuance?: boolean }) =>
    request<QaRunResult>(`/projects/${projectId}/qa/run`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  listQaFindings: (
    projectId: string,
    params?: { locale?: string; severity?: string; category?: string },
  ) => {
    const query = new URLSearchParams();
    if (params?.locale) query.set('locale', params.locale);
    if (params?.severity) query.set('severity', params.severity);
    if (params?.category) query.set('category', params.category);
    const suffix = query.toString() ? `?${query.toString()}` : '';
    return request<QaFinding[]>(`/projects/${projectId}/qa/findings${suffix}`);
  },
  nuanceCheck: (
    projectId: string,
    payload: {
      source_text: string;
      target_text: string;
      source_locale: string;
      target_locale: string;
      include_llm_advice: boolean;
    },
  ) =>
    request<NuanceCheckResult>(`/projects/${projectId}/qa/nuance-check`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  listReviewQueue: (projectId: string, locale?: string, includeApproved = false) => {
    const query = new URLSearchParams();
    if (locale) query.set('locale', locale);
    if (includeApproved) query.set('include_approved', 'true');
    const suffix = query.toString() ? `?${query.toString()}` : '';
    return request<ReviewQueueItem[]>(`/projects/${projectId}/review/queue${suffix}`);
  },
  submitReviewDecision: (
    projectId: string,
    translationId: string,
    payload: {
      decision: 'approved' | 'rejected' | 'in_review';
      reviewer: string;
      comment: string;
      override_text?: string;
      force_approve?: boolean;
    },
  ) =>
    request<ReviewDecisionResult>(
      `/projects/${projectId}/review/translations/${translationId}/decision`,
      {
        method: 'POST',
        body: JSON.stringify(payload),
      },
    ),
  pseudoLocalize: (
    projectId: string,
    payload: {
      text?: string;
      mode: 'accented' | 'rtl_mirror';
      format: BundleFormat;
      expansion_ratio?: number;
    },
  ) =>
    request<PseudoLocalizeResult>(`/projects/${projectId}/review/pseudo-localize`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  runCiGate: (
    projectId: string,
    payload: {
      fail_on_missing: boolean;
      fail_on_stale: boolean;
      fail_on_qa_errors: boolean;
      require_approved: boolean;
    },
  ) =>
    request<CiGateResult>(`/projects/${projectId}/review/ci-gate`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  exportBundle: (
    projectId: string,
    params: {
      locale: string;
      format: BundleFormat;
      approvedOnly: boolean;
      pseudoMode?: 'accented' | 'rtl_mirror' | '';
    },
  ) => {
    const query = new URLSearchParams({
      locale: params.locale,
      format: params.format,
      approved_only: String(params.approvedOnly),
    });
    if (params.pseudoMode) query.set('pseudo_mode', params.pseudoMode);
    return request<ExportBundleResult>(`/projects/${projectId}/review/export?${query.toString()}`);
  },
  listAuditEvents: (projectId: string) =>
    request<AuditEvent[]>(`/projects/${projectId}/review/audit`),

  listJobs: (projectId: string) => request<BackgroundJob[]>(`/projects/${projectId}/jobs`),
  enqueueBatchJob: (projectId: string, payload: { locale: string; include_stale?: boolean }) =>
    request<BackgroundJob>(`/projects/${projectId}/jobs/batch-translate`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  enqueueQaJob: (projectId: string, payload: { locale?: string; include_nuance?: boolean }) =>
    request<BackgroundJob>(`/projects/${projectId}/jobs/qa-scan`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),

  getGitIntegration: (projectId: string) =>
    request<GitIntegration | null>(`/projects/${projectId}/git`),
  upsertGitIntegration: (
    projectId: string,
    payload: {
      provider: 'github' | 'gitlab';
      repository: string;
      branch: string;
      source_path: string;
      target_path_template: string;
      bundle_format: BundleFormat;
    },
  ) =>
    request<GitIntegration>(`/projects/${projectId}/git`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  gitPull: (projectId: string, payload: { simulated_content?: string; commit_sha?: string }) =>
    request<GitPullResult>(`/projects/${projectId}/git/pull`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  gitExportPr: (
    projectId: string,
    payload: {
      branch_name?: string;
      title?: string;
      approved_only: boolean;
      require_ci_gate: boolean;
      dry_run: boolean;
    },
  ) =>
    request<GitExportPrResult>(`/projects/${projectId}/git/export-pr`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
};
