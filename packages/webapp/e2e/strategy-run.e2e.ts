import { expect, test, type Page } from '@playwright/test';

import { example, graphql, saveStrategy, signIn, tenantId, uniqueId } from './support';

// Strategy-editing design, section 7.4, scenario 6. It runs a backtest in the custom LEAN
// image, so it is tagged @lean and runs only on the self-hosted workstation, against the
// stack's backtest worker: scripts/e2e-local.sh --lean.

// The synthetic test database has trend-template breakouts in this window (XLE, QQQ,
// UNH and synthetic names in July 2022).
const START = '2022-06-15';
const END = '2022-09-30';
const RUN_TIMEOUT_MS = 12 * 60_000;
// The workstation also runs the live stack, so the test stack's ClickHouse requests can take
// ten seconds or more (Studio asks for the as-of range several times on load). Allow the
// page's checks a minute instead of Playwright's five seconds.
const PAGE_TIMEOUT_MS = 60_000;

type Job = { job_id: string; run_id: string; ir_id: string; status: string; error_message: string | null };

async function jobFor(page: Page, tenant: string, irId: string): Promise<Job | undefined> {
  const data = await graphql<{ sigmarailBacktestJobs: { jobs: Job[] } }>(
    page,
    'query Jobs($tenantId: ID!) { sigmarailBacktestJobs(tenantId: $tenantId, limit: 50) }',
    { tenantId: tenant }
  );
  return data.sigmarailBacktestJobs.jobs.find((job) => job.ir_id === irId);
}

test.beforeEach(async ({ page }) => {
  await signIn(page);
});

test(
  '6. run trend-template-breakout as a backtest from Studio; the job completes and its report lists its orders',
  { tag: '@lean' },
  async ({ page }) => {
    test.setTimeout(RUN_TIMEOUT_MS + 3 * 60_000);
    const irId = uniqueId('e2e-trend');
    await saveStrategy(page, irId, 'E2E trend breakout', example('trend-template-breakout'));
    const tenant = await tenantId(page);

    // Queue it from Studio's Backtest runs page, as a person would.
    await page.goto(`/en/backtests?ir_id=${encodeURIComponent(irId)}`);
    await page.getByRole('button', { name: 'New backtest' }).click();
    const dialog = page.getByRole('dialog', { name: 'New backtest' });
    await expect(dialog.getByRole('combobox').first()).toContainText(irId, { timeout: PAGE_TIMEOUT_MS });
    const dates = dialog.locator('input[type="date"]');
    await dates.nth(0).fill(START);
    await dates.nth(1).fill(END);
    for (const label of ['Commission / share ($)', 'Min commission / order ($)', 'Slippage (bps)']) {
      await dialog.getByLabel(label).fill('0');
    }
    await dialog.getByRole('button', { name: 'Queue backtest' }).click();
    await expect(dialog).toBeHidden({ timeout: PAGE_TIMEOUT_MS });

    // The worker claims the job and runs it in LEAN.
    let job: Job | undefined;
    await expect
      .poll(
        async () => {
          job = await jobFor(page, tenant, irId);
          return job?.status;
        },
        { timeout: RUN_TIMEOUT_MS, intervals: [5_000] }
      )
      .toMatch(/^(done|failed|cancelled)$/);
    expect(job!.status, job!.error_message ?? '').toBe('done');

    // Its report lists the run's orders: the breakouts were bought (and some sold again).
    const report = (
      await graphql<{ sigmarailBacktestReport: Record<string, any> }>(
        page,
        'query Report($tenantId: ID!, $runId: String!) { sigmarailBacktestReport(tenantId: $tenantId, runId: $runId) }',
        { tenantId: tenant, runId: job!.run_id }
      )
    ).sigmarailBacktestReport;
    expect(report.error, JSON.stringify(report).slice(0, 2000)).toBeUndefined();
    expect(report.ir_id).toBe(irId);
    expect(Number(report.metrics.total_orders)).toBeGreaterThan(0);
    expect(report.accounting_evidence.order_count).toBe(Number(report.metrics.total_orders));

    // Studio's queue shows the finished job with its result.
    await page.reload();
    const card = page.getByRole('listitem').filter({ has: page.getByTitle(job!.job_id) });
    await expect(card).toContainText('done', { timeout: PAGE_TIMEOUT_MS });
    await expect(card).toContainText(/Return -?\d/, { timeout: PAGE_TIMEOUT_MS });

    // The run list names the run's strategy, and selecting the run opens its report with the
    // same order count.
    const row = page.getByTitle('Completed run').locator('xpath=ancestor::div[contains(@class, "cursor-pointer")][1]')
      .filter({ hasText: 'E2E trend breakout' });
    await expect(row).toHaveCount(1, { timeout: PAGE_TIMEOUT_MS });
    await row.click();
    await expect(page.getByText(`Orders: ${report.metrics.total_orders}`, { exact: true })).toBeVisible({ timeout: PAGE_TIMEOUT_MS });
  }
);
