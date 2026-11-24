import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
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
    vi.unstubAllGlobals();
  });

  it('navigates Asset Sync, TM & Glossary, QA & Nuance, and Review & Release workflows', async () => {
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
          tm_matches: [
            {
              segment_id: 'tm-1',
              source_text: 'Welcome back!',
              target_text: '¡Bienvenido de nuevo!',
              domain_tag: 'auth',
              similarity_score: 0.88,
              match_type: 'high_fuzzy',
              usage_count: 2,
            },
          ],
          cultural_notes: ['Use neutral Spanish register.'],
          glossary_applied: [],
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
      if (url.endsWith('/glossary') && method === 'POST') {
        const created = {
          id: 'gl-2',
          project_id: 'proj-1',
          source_term: 'Workspace',
          target_locale: 'es-MX',
          target_term: 'espacio de trabajo',
          do_not_translate: false,
          case_sensitive: false,
          forbidden_variants: ['espacio laboral'],
          notes: 'Style guide',
          created_at: '2026-11-24T12:00:00Z',
        };
        glossaryTerms.push(created);
        return jsonResponse(created, 201);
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
        return jsonResponse([
          {
            id: 'ev-1',
            project_id: 'proj-1',
            actor: 'Elena Vance',
            action: 'translation.approved',
            entity_type: 'translation',
            entity_id: 'tr-1',
            details: { locale: 'es-MX' },
            created_at: '2026-11-24T12:00:00Z',
          },
        ]);
      }

      return jsonResponse({});
    });
    vi.stubGlobal('fetch', mockFetch);

    render(<App />);

    // 1. Asset Sync & Editor loads
    await waitFor(() => {
      expect(screen.getByText('auth.welcome_banner')).toBeInTheDocument();
    });
    expect(screen.getByText(/\[placeholder_mismatch\]/i)).toBeInTheDocument();

    // Import bundle flow
    fireEvent.click(screen.getByRole('button', { name: /Import Bundle/i }));
    fireEvent.click(screen.getByRole('button', { name: /Run Import & Key Diff/i }));
    await waitFor(() => {
      expect(screen.getByText(/\+1 added/i)).toBeInTheDocument();
    });

    // AI Draft button
    fireEvent.click(screen.getByRole('button', { name: /AI Draft$/i }));
    await waitFor(() => {
      expect(screen.getByText(/AI drafted 'auth\.welcome_banner' via mock/i)).toBeInTheDocument();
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
    fireEvent.click(screen.getByRole('button', { name: /Analyze Nuance/i }));
    await waitFor(() => {
      expect(screen.getByText(/\[register_inconsistency\]/i)).toBeInTheDocument();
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

    fireEvent.click(screen.getByRole('button', { name: /Preview Pseudo-L10n/i }));
    await waitFor(() => {
      expect(screen.getByText(/Ŵéļçóɱé/i)).toBeInTheDocument();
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
