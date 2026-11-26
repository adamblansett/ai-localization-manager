import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setAuthToken } from '../api/client';
import App from '../App';

function jsonResponse(data: unknown, status = 200) {
  return {
    ok: status >= 200 && status < 300,
    status,
    json: async () => data,
  };
}

describe('AI Localization Workbench interactive flows', () => {
  afterEach(() => {
    setAuthToken(null);
    vi.unstubAllGlobals();
  });

  it('signs in via demo role and executes Asset Sync, TM/Glossary, QA, Review, Jobs, and Git workflows', async () => {
    const linguistUser = {
      id: 'user-linguist',
      email: 'linguist@l10n.local',
      full_name: 'Elena Vance',
      role: 'linguist',
      is_active: true,
      created_at: '2026-11-26T07:00:00Z',
    };

    const project = {
      id: 'proj-1',
      slug: 'global-saas-platform',
      name: 'Global SaaS Platform',
      description: 'Demo localization project',
      source_locale: 'en-US',
      target_locales: ['es-MX', 'de-DE'],
      default_format: 'json',
      created_at: '2026-11-24T12:00:00Z',
      updated_at: '2026-11-24T12:00:00Z',
    };

    const entries = [
      {
        source_key_id: 'sk-1',
        key_name: 'auth.welcome_banner',
        source_text: 'Welcome back, {user_name}! You have {count} unread alerts.',
        source_hash: 'hash-1',
        context: 'Dashboard greeting',
        max_length: null,
        bundle_format: 'json',
        placeholders: ['{user_name}', '{count}'],
        translation: {
          id: 'tr-1',
          source_key_id: 'sk-1',
          locale: 'es-MX',
          translated_text: '¡Bienvenido, {user_name}!',
          status: 'draft',
          source_hash_at_translation: 'hash-1',
          provider: 'mock',
          tm_match_score: null,
          reviewer: null,
          review_comment: null,
          reviewed_at: null,
          cultural_notes: [],
          is_stale: false,
          qa_findings: [
            {
              id: 'qa-1',
              project_id: 'proj-1',
              translation_id: 'tr-1',
              key_name: 'auth.welcome_banner',
              locale: 'es-MX',
              rule_code: 'placeholder_mismatch',
              category: 'placeholder',
              severity: 'error',
              message: "Missing placeholder '{count}'.",
              suggestion: 'Preserve {user_name}, {count}.',
              resolved: false,
              created_at: '2026-11-24T12:00:00Z',
            },
          ],
        },
      },
    ];

    const reviewQueue = [
      {
        translation_id: 'tr-1',
        source_key_id: 'sk-1',
        key_name: 'auth.welcome_banner',
        locale: 'es-MX',
        source_text: 'Welcome back, {user_name}! You have {count} unread alerts.',
        translated_text: '¡Bienvenido, {user_name}! Tienes {count} alertas.',
        status: 'in_review',
        provider: 'human',
        is_stale: false,
        qa_error_count: 0,
        qa_warning_count: 0,
        qa_findings: [],
        updated_at: '2026-11-24T12:00:00Z',
      },
    ];

    const glossaryTerms = [
      {
        id: 'gl-1',
        project_id: 'proj-1',
        source_term: 'Antigravity',
        target_locale: '*',
        target_term: 'Antigravity',
        do_not_translate: true,
        case_sensitive: true,
        forbidden_variants: [] as string[],
        notes: 'Brand name',
        created_at: '2026-11-24T12:00:00Z',
      },
    ];

    const mockFetch = vi.fn().mockImplementation(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      const method = (init?.method ?? 'GET').toUpperCase();

      if (url === '/api/v1/health') {
        return jsonResponse({
          status: 'ok',
          service: 'ai-localization-manager',
          app_name: 'AI Content Localization & Translation Manager',
          version: '0.1.0',
          environment: 'test',
          llm_provider: 'mock',
        });
      }
      if (url === '/api/v1/auth/demo-accounts') {
        return jsonResponse([
          {
            email: 'linguist@l10n.local',
            full_name: 'Elena Vance',
            role: 'linguist',
            default_password: 'ChangeMe123!',
          },
        ]);
      }
      if (url === '/api/v1/auth/login' && method === 'POST') {
        return jsonResponse({ access_token: 'jwt-token-123', token_type: 'bearer', user: linguistUser });
      }
      if (url === '/api/v1/projects' && method === 'GET') {
        return jsonResponse([project]);
      }
      if (url.includes('/catalogs/parity')) {
        return jsonResponse({
          project_id: 'proj-1',
          source_locale: 'en-US',
          total_source_keys: 1,
          locales: [
            {
              locale: 'es-MX',
              total_keys: 1,
              translated_keys: 1,
              approved_keys: 0,
              draft_keys: 1,
              in_review_keys: 0,
              rejected_keys: 0,
              missing_keys: 0,
              stale_keys: 0,
              orphan_keys: 0,
              qa_error_keys: 1,
              parity_percent: 100.0,
              approval_percent: 0.0,
              missing_key_names: [],
              stale_key_names: [],
              qa_error_key_names: ['auth.welcome_banner'],
            },
          ],
          matrix: [],
        });
      }
      if (url.includes('/catalogs/entries?')) {
        return jsonResponse(entries);
      }
      if (url.endsWith('/catalogs/import') && method === 'POST') {
        return jsonResponse({
          project_id: 'proj-1',
          format: 'json',
          is_source: true,
          locale: 'en-US',
          parsed_count: 2,
          added_keys: ['release.new_notice'],
          updated_keys: ['auth.welcome_banner'],
          unchanged_keys: [],
          stale_translations_flagged: 1,
          qa_findings_created: 0,
        });
      }
      if (url.includes('/translate') && method === 'POST') {
        return jsonResponse({
          entry: entries[0],
          provider_used: 'mock',
          pii_redacted: false,
          pii_redacted_count: 0,
          pii_redacted_types: [],
          tm_matches: [],
          cultural_notes: ['Use neutral Spanish register.'],
          glossary_applied: [],
        });
      }
      if (url.endsWith('/jobs') && method === 'GET') {
        return jsonResponse([]);
      }
      if (url.endsWith('/jobs/batch-translate') && method === 'POST') {
        return jsonResponse(
          {
            id: 'job-1',
            project_id: 'proj-1',
            job_type: 'batch_translate',
            status: 'completed',
            locale: 'es-MX',
            total_items: 1,
            processed_items: 1,
            result: { processed_count: 1 },
            error_message: null,
            created_by: 'linguist@l10n.local',
            created_at: '2026-11-26T07:00:00Z',
            updated_at: '2026-11-26T07:00:00Z',
          },
          202,
        );
      }
      if (url.endsWith('/git') && method === 'GET') {
        return jsonResponse(null);
      }
      if (url.endsWith('/git/export-pr') && method === 'POST') {
        return jsonResponse({
          repository: 'adamblansett/product-app',
          base_branch: 'main',
          head_branch: 'l10n/sync-1',
          title: 'chore(l10n): sync',
          body: 'Automated sync',
          dry_run: true,
          ci_gate_passed: true,
          pr_url: null,
          files: [{ locale: 'es-MX', path: 'locales/es-MX.json', key_count: 1, content: '{}' }],
        });
      }
      if (url.endsWith('/tm') && method === 'GET') {
        return jsonResponse([
          {
            id: 'tm-1',
            project_id: 'proj-1',
            source_locale: 'en-US',
            target_locale: 'es-MX',
            source_text: 'Save changes',
            target_text: 'Guardar cambios',
            domain_tag: 'actions',
            usage_count: 3,
            quality_score: 1.0,
            created_at: '2026-11-24T12:00:00Z',
          },
        ]);
      }
      if (url.endsWith('/tm/search') && method === 'POST') {
        return jsonResponse([
          {
            segment_id: 'tm-1',
            source_text: 'Save changes',
            target_text: 'Guardar cambios',
            domain_tag: 'actions',
            similarity_score: 0.94,
            match_type: 'high_fuzzy',
            usage_count: 3,
          },
        ]);
      }
      if (url.endsWith('/glossary') && method === 'GET') {
        return jsonResponse(glossaryTerms);
      }
      if (url.includes('/qa/findings')) {
        return jsonResponse(entries[0].translation.qa_findings);
      }
      if (url.endsWith('/qa/run') && method === 'POST') {
        return jsonResponse({
          project_id: 'proj-1',
          scanned_translations: 1,
          total_findings: 1,
          error_count: 1,
          warning_count: 0,
          info_count: 0,
        });
      }
      if (url.endsWith('/qa/nuance-check') && method === 'POST') {
        return jsonResponse({
          issues: [
            {
              rule_code: 'register_inconsistency',
              category: 'nuance',
              severity: 'warning',
              message: "Mixed informal ('du') and formal ('Sie') German register.",
              suggestion: "Standardize on 'Sie'.",
            },
          ],
          provider_used: 'mock',
          pii_redacted: false,
          pii_redacted_count: 0,
          pii_redacted_types: [],
          register_assessment: 'Evaluated register consistency.',
          llm_suggestions: ['Use formal Sie in enterprise billing copy.'],
        });
      }
      if (url.includes('/review/queue')) {
        return jsonResponse(reviewQueue);
      }
      if (url.includes('/decision') && method === 'POST') {
        return jsonResponse({
          translation: { ...entries[0].translation, status: 'approved' },
          tm_harvested: true,
          audit_event_id: 'ev-99',
        });
      }
      if (url.endsWith('/review/pseudo-localize') && method === 'POST') {
        return jsonResponse({
          mode: 'accented',
          format: 'json',
          preview_text: null,
          bundle_content: '{\n  "auth": {\n    "welcome_banner": "[!! Ŵéļçóɱé !!]"\n  }\n}',
          key_count: 1,
        });
      }
      if (url.endsWith('/review/ci-gate') && method === 'POST') {
        return jsonResponse({
          project_id: 'proj-1',
          passed: false,
          exit_code: 1,
          locales: [],
          blocking_issues: [
            {
              locale: 'es-MX',
              type: 'qa_errors',
              count: 1,
              message: '1 translation(s) have unresolved QA errors in es-MX.',
              keys: ['auth.welcome_banner'],
            },
          ],
        });
      }
      if (url.includes('/review/export')) {
        return jsonResponse({
          project_id: 'proj-1',
          locale: 'es-MX',
          format: 'json',
          approved_only: true,
          pseudo_mode: null,
          key_count: 1,
          filename: 'global-saas-platform.es-MX.json',
          content: '{\n  "auth": {\n    "welcome_banner": "¡Bienvenido!"\n  }\n}',
        });
      }
      if (url.endsWith('/review/audit')) {
        return jsonResponse([]);
      }

      return jsonResponse({});
    });
    vi.stubGlobal('fetch', mockFetch);

    render(<App />);

    // 0. Sign in via demo quick login
    await waitFor(() => {
      expect(screen.getByText('Elena Vance')).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole('button', { name: /Elena Vance/i }));

    // 1. Asset Sync & Editor loads
    await waitFor(() => {
      expect(screen.getByText('auth.welcome_banner')).toBeInTheDocument();
    });
    expect(screen.getByText(/\[placeholder_mismatch\]/i)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /Import Bundle/i }));
    fireEvent.click(screen.getByRole('button', { name: /Run Import & Key Diff/i }));
    await waitFor(() => {
      expect(screen.getByText(/\+1 added/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Run Async Job/i }));
    await waitFor(() => {
      expect(screen.getByText(/Background AI job completed/i)).toBeInTheDocument();
    });

    // 2. TM & Glossary tab
    fireEvent.click(screen.getByRole('button', { name: /TM & Glossary/i }));
    await waitFor(() => {
      expect(screen.getByText('Save changes')).toBeInTheDocument();
    });
    fireEvent.change(screen.getByLabelText('Semantic TM Query'), {
      target: { value: 'Save changes' },
    });
    fireEvent.click(screen.getByRole('button', { name: /Fuzzy Match/i }));
    await waitFor(() => {
      expect(screen.getByText(/94% · high_fuzzy/i)).toBeInTheDocument();
    });

    // 3. QA & Nuance tab
    fireEvent.click(screen.getByRole('button', { name: /QA & Nuance/i }));
    fireEvent.click(screen.getByRole('button', { name: /Run QA Suite/i }));
    await waitFor(() => {
      expect(screen.getByText(/Scanned 1 translation/i)).toBeInTheDocument();
    });

    // 4. Review & Release tab
    fireEvent.click(screen.getByRole('button', { name: /Review & Release/i }));
    await waitFor(() => {
      expect(screen.getByRole('button', { name: /^Approve$/i })).toBeInTheDocument();
    });
    fireEvent.click(screen.getByRole('button', { name: /^Approve$/i }));
    await waitFor(() => {
      expect(screen.getByText(/harvested into Translation Memory/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Run CI Release Gate/i }));
    await waitFor(() => {
      expect(screen.getByText(/CI Verdict: BLOCKED \(exit code 1\)/i)).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Generate Export/i }));
    await waitFor(() => {
      expect(screen.getByText(/Download global-saas-platform\.es-MX\.json/i)).toBeInTheDocument();
    });
  });
});
