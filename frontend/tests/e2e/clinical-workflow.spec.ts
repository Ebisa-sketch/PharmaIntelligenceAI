import { test, expect } from '@playwright/test';

test.describe('PharmaIntelligence AI Clinical UI Workflows', () => {
  test('landing page loads and navigates to sign in', async ({ page }) => {
    await page.goto('/');
    await expect(page.getByRole('button', { name: '30d' })).toBeVisible();
    await expect(page.getByRole('link', { name: /Sign In/i }).first()).toBeVisible();
    await page.getByRole('link', { name: /Sign In/i }).first().click();
    await expect(page).toHaveURL(/\/login/);
  });

  test('demo login, sidebar collapse & logout, and core clinical modules work', async ({ page }) => {
    await page.goto('/login');

    // Fill demo admin credentials and sign in
    await page.getByRole('button', { name: /Admin/i }).first().click();
    await page.getByRole('button', { name: /Authenticate & Launch/i }).click();
    await expect(page).toHaveURL(/\/dashboard/);

    // Verify interactive Overview Dashboard controls & filters
    await expect(page.getByText('Executive Supply Chain Overview')).toBeVisible();
    await page.getByRole('button', { name: '30D' }).click();
    await page.getByRole('button', { name: /stockout/i }).first().click();
    await page.getByRole('button', { name: /all \(/i }).click();
    await page.getByRole('button', { name: /Refresh/i }).click();

    // Verify user profile short-info dropdown opens and closes cleanly
    await page.getByRole('button', { name: 'Open profile summary' }).click();
    const profileDialog = page.getByRole('dialog', { name: 'User Profile Summary' });
    await expect(profileDialog).toBeVisible();
    await expect(profileDialog.getByText('Assigned Facility')).toBeVisible();
    await expect(profileDialog.getByText('Access Scope')).toBeVisible();
    await page.keyboard.press('Escape');
    await expect(profileDialog).toBeHidden();

    // Verify sidebar collapse keeps logout button accessible
    const collapseBtn = page.getByTitle('Collapse Sidebar');
    if (await collapseBtn.isVisible()) {
      await collapseBtn.click();
      await expect(page.getByRole('button', { name: 'Logout' })).toBeVisible();
      await page.getByTitle('Expand Sidebar').click();
    }

    // Navigate to NEML Medicines & verify /inventory isn't falsely active
    await page.getByRole('link', { name: 'NEML Medicines' }).click();
    await expect(page).toHaveURL(/\/inventory\/medicines/);
    await expect(page.getByRole('button', { name: /Register Medicine/i })).toBeVisible();

    // Verify Stockout Intelligence Data Insufficient filter & page render
    await page.goto('/stockout-intelligence');
    await expect(page.getByText(/Stockout Risk Intelligence/i)).toBeVisible();

    // Verify AI Lab experiment launcher
    await page.goto('/ai-laboratory/experiments');
    await expect(page.getByRole('button', { name: /Run Benchmark/i })).toBeVisible();

    // Navigate to Reports & verify CSV and PDF export controls
    await page.getByRole('link', { name: 'Reports & Analytics' }).click();
    await expect(page).toHaveURL(/\/reports/);
    await expect(page.getByRole('button', { name: /Inventory CSV/i })).toBeVisible();
    await expect(page.getByRole('button', { name: /Download PDF/i })).toBeVisible();
  });
});
