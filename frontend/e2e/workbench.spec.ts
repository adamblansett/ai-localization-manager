import { expect, test } from '@playwright/test';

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

  await expect(page.getByText('Global SaaS Platform')).toBeVisible();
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
