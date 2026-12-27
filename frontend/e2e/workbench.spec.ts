import { expect, test } from '@playwright/test';

const BACKEND_URL = 'http://127.0.0.1:8012';

test('live full-stack localization workflow: auth, import diff, RTL, QA guardrail, approval & export', async ({
  page,
}) => {
  await page.goto('/');

  await expect(
    page.getByRole('heading', { name: 'AI Content Localization & Translation Manager' }),
  ).toBeVisible();
  await expect(page.getByText(/API Healthy \(mock\)/i)).toBeVisible();

  // Sign in via seeded Lead Linguist account
  await page.getByRole('button', { name: /Elena Vance/i }).click();

  await expect(page.getByText('Global SaaS Platform', { exact: true })).toBeVisible();
  await expect(page.getByText('auth.welcome_banner')).toBeVisible();
  await expect(page.getByText(/\[placeholder_mismatch\]/i)).toBeVisible();

  // Import sample JSON bundle and verify live diff summary
  await page.getByRole('button', { name: /Import Bundle/i }).click();
  await page.getByRole('button', { name: /Run Import & Key Diff/i }).click();
  await expect(page.getByText(/\+2 added/i)).toBeVisible();

  // Switch to Arabic locale and verify RTL textarea direction
  await page.getByRole('button', { name: /^ar-SA/i }).click();
  const rtlTextarea = page.getByLabel('Translation for release.export_ready');
  await expect(rtlTextarea).toHaveAttribute('dir', 'rtl');

  // Switch back to es-MX and verify QA blocker guardrail + fix + approval -> TM harvest
  await page.getByRole('button', { name: /^es-MX/i }).click();
  await page.getByRole('button', { name: /Review & Release/i }).click();

  const overrideBox = page.getByLabel('Review override for auth.welcome_banner es-MX');
  await expect(overrideBox).toBeVisible();

  // Attempting to approve with missing {count} triggers 409 guardrail
  const card = overrideBox.locator('xpath=ancestor::div[contains(@class, "space-y-2.5")]');
  await card.getByRole('button', { name: /^Approve$/i }).click();
  await expect(page.getByText(/Cannot approve 'auth\.welcome_banner'/i)).toBeVisible();

  // Fix placeholder inline and approve
  await overrideBox.fill('¡Bienvenido de nuevo, {user_name}! Tienes {count} alertas sin leer.');
  await page
    .getByLabel('Review comment for auth.welcome_banner es-MX')
    .fill('Verified placeholder and register.');
  await card.getByRole('button', { name: /^Approve$/i }).click();

  await expect(page.getByText(/harvested into Translation Memory/i)).toBeVisible();

  // Run CI Gate & Export JSON bundle
  await page.getByRole('button', { name: /Run CI Release Gate/i }).click();
  await expect(page.getByText(/CI Verdict: BLOCKED \(exit code 1\)/i)).toBeVisible();

  await page.getByRole('button', { name: /Generate Export/i }).click();
  await expect(page.getByText(/Download global-saas-platform\.es-MX\.json/i)).toBeVisible();
});

test('live observability & worker schedules: root /metrics audit gauge and Celery Beat API', async ({
  request,
}) => {
  // Verify v1.1.0 health version
  const healthRes = await request.get(`${BACKEND_URL}/api/v1/health`);
  expect(healthRes.status()).toBe(200);
  const health = await healthRes.json();
  expect(health.version).toBe('1.1.0');

  // Authenticate as admin to inspect & run scheduled worker tasks
  const loginRes = await request.post(`${BACKEND_URL}/api/v1/auth/login`, {
    data: { email: 'admin@l10n.local', password: 'ChangeMe123!' },
  });
  expect(loginRes.status()).toBe(200);
  const { access_token: token } = await loginRes.json();
  const headers = { Authorization: `Bearer ${token}` };

  const schedRes = await request.get(`${BACKEND_URL}/api/v1/workers/schedules`, { headers });
  expect(schedRes.status()).toBe(200);
  const sched = await schedRes.json();
  expect(sched.beat_schedule_count).toBeGreaterThanOrEqual(3);

  const runRes = await request.post(
    `${BACKEND_URL}/api/v1/workers/tasks/audit_chain_integrity_check/run`,
    { headers },
  );
  expect(runRes.status()).toBe(200);
  const runBody = await runRes.json();
  expect(runBody.status).toBe('completed');
  expect(runBody.result.valid).toBe(true);

  // Scrape root Prometheus /metrics and verify audit-chain gauge & worker run counter
  const metricsRes = await request.get(`${BACKEND_URL}/metrics`);
  expect(metricsRes.status()).toBe(200);
  const metricsText = await metricsRes.text();
  expect(metricsText).toContain('ai_l10n_audit_chain_healthy 1');
  expect(metricsText).toContain('ai_l10n_worker_runs_total');
  expect(metricsText).toContain('ai_l10n_qa_missing_key_gate_runs_total');
});

test('deterministic route-intercepted offline fallback', async ({ page }) => {
  await page.route('**/api/v1/health', async (route) => {
    await route.fulfill({
      status: 503,
      contentType: 'application/json',
      body: JSON.stringify({ detail: 'Service unavailable' }),
    });
  });

  await page.goto('/');
  await expect(page.getByText(/Offline Starter Preview/i)).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Multi-Locale Asset Sync' })).toBeVisible();
  await expect(page.getByRole('heading', { name: 'Translation Memory QA' })).toBeVisible();
});

test('deterministic route-intercepted auth gate and mocked tab navigation', async ({ page }) => {
  const mockProject = {
    id: 'proj-mock-1',
    slug: 'mock-l10n-app',
    name: 'Mock Localization App',
    description: 'Deterministic route-intercepted workspace',
    source_locale: 'en-US',
    target_locales: ['es-MX'],
    default_format: 'json',
    created_at: '2026-12-27T00:00:00Z',
    updated_at: '2026-12-27T00:00:00Z',
  };

  await page.route('**/api/v1/**', async (route) => {
    const url = new URL(route.request().url());
    const pathname = url.pathname;
    if (pathname === '/api/v1/health') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          status: 'ok',
          service: 'ai-localization-manager',
          app_name: 'AI Content Localization & Translation Manager',
          version: '1.1.0',
          environment: 'test',
          llm_provider: 'mock',
        }),
      });
    }
    if (pathname === '/api/v1/auth/demo-accounts') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([
          {
            email: 'admin@l10n.local',
            full_name: 'Alex Morgan',
            role: 'admin',
            default_password: 'ChangeMe123!',
          },
        ]),
      });
    }
    if (pathname === '/api/v1/auth/login') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          access_token: 'mock-jwt-token',
          token_type: 'bearer',
          user: {
            id: 'user-1',
            email: 'admin@l10n.local',
            full_name: 'Alex Morgan',
            role: 'admin',
            is_active: true,
            created_at: '2026-12-27T00:00:00Z',
          },
        }),
      });
    }
    if (pathname === '/api/v1/projects') {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify([mockProject]),
      });
    }
    if (pathname.endsWith('/catalogs/parity')) {
      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          project_id: mockProject.id,
          source_locale: 'en-US',
          total_source_keys: 1,
          locales: [
            {
              locale: 'es-MX',
              total_keys: 1,
              translated_keys: 1,
              approved_keys: 1,
              draft_keys: 0,
              in_review_keys: 0,
              rejected_keys: 0,
              missing_keys: 0,
              stale_keys: 0,
              orphan_keys: 0,
              qa_error_keys: 0,
              parity_percent: 100,
              approval_percent: 100,
              missing_key_names: [],
              stale_key_names: [],
              qa_error_key_names: [],
            },
          ],
          matrix: [],
        }),
      });
    }
    if (pathname.endsWith('/git')) {
      return route.fulfill({ status: 200, contentType: 'application/json', body: 'null' });
    }
    return route.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
  });

  await page.goto('/');
  await expect(page.getByText(/API Healthy \(mock\)/i)).toBeVisible();
  await page.getByRole('button', { name: /Alex Morgan/i }).click();
  await expect(page.getByText('Mock Localization App', { exact: true })).toBeVisible();

  await page.getByRole('button', { name: /TM & Glossary/i }).click();
  await expect(page.getByRole('button', { name: /QA & Nuance/i })).toBeVisible();
  await page.getByRole('button', { name: /QA & Nuance/i }).click();
  await expect(page.getByRole('button', { name: /Review & Release/i })).toBeVisible();
});
