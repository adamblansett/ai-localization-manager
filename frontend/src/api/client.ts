import type {
  AiTranslateResult,
  AuditEvent,
  BatchTranslateResult,
  BundleFormat,
  BundleImportResult,
  CatalogEntry,
  CiGateResult,
  ExportBundleResult,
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
} from '../types/api';

export class ApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    headers: {
      'Content-Type': 'application/json',
      ...(init?.headers ?? {}),
    },
    ...init,
  });

  if (!response.ok) {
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
    request<ReviewDecisionResult>(`/projects/${projectId}/review/translations/${translationId}/decision`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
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
};
