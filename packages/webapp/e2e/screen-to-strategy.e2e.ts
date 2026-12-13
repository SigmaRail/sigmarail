import { expect, test, type Page } from '@playwright/test';

import { example, getStrategy, graphql, openStrategy, saveStrategy, signIn, tenantId, uniqueId } from './support';

// #1142 T4: a screen built on the Screener goes into a strategy unchanged (ADR 0113 rules 2-3).
// Build a screen, read its counts, save it, Use in strategy, see the same rows and counts on the
// strategy's Universe for the same date, save the strategy and queue a backtest. Not @lean: the
// job is checked as queued; waiting for it to finish stays with strategy-run.e2e.ts.

// The synthetic database ends on this trading day (sigmarail.testing.synthetic_sharadar).
const AS_OF = '2024-12-31';
const PAGE_TIMEOUT_MS = 60_000;
const CONDITION = 'px.close >= 10';

type Job = { job_id: string; ir_id: string; status: string };

/** What the query editor shows: each condition's counts, and Keep with its "of N". */
async function readCounts(page: Page) {
  await expect(page.getByTestId('query-condition-counts').first()).toBeVisible({ timeout: PAGE_TIMEOUT_MS });
  await expect(page.getByTestId('query-funnel-scanned')).not.toContainText('Counting', { timeout: PAGE_TIMEOUT_MS });
  return {
    conditions: await page.getByTestId('query-condition-counts').allTextContents(),
    keep: await page.getByTestId('query-keep-row').textContent(),
    sentences: await page.getByTestId('query-condition-text').allTextContents(),
  };
}

test('a screen built on the Screener reads the same in a strategy, saves and queues a backtest', async ({ page }) => {
  test.setTimeout(6 * 60_000);
  await signIn(page);
  const tenant = await tenantId(page);

  // An open strategy with an unsaved edit, so Use in strategy asks where the screen goes.
  const irId = uniqueId('e2e-screen');
  await saveStrategy(page, irId, 'E2E screen to strategy', example('trend-template-breakout'));
  await openStrategy(page, irId, 'settings');
  await page.getByLabel('Strategy name').fill('E2E screen to strategy, edited');

  // The Screener: a new screen, one condition.
  // In-app, so the open strategy's unsaved edit stays in this page.
  // The side rail names the page Screener (sidebar.component.tsx).
  await page.getByRole('link', { name: 'Screener' }).or(page.getByRole('button', { name: 'Screener' })).first().click();
  await expect(page.getByTestId('screen-start')).toBeVisible({ timeout: PAGE_TIMEOUT_MS });
  await page.getByRole('button', { name: 'Add a condition' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Condition', { exact: true }).fill(CONDITION);
  await expect(dialog.getByTestId('condition-checking')).toHaveCount(0, { timeout: PAGE_TIMEOUT_MS });
  await expect(dialog.getByTestId('condition-diagnostics')).toHaveCount(0);
  await dialog.getByRole('button', { name: 'Save condition' }).click();
  await expect(dialog).toHaveCount(0);
  const onScreener = await readCounts(page);
  expect(onScreener.conditions).toHaveLength(1);
  expect(onScreener.conditions[0]).toMatch(/^[\d,]+ left · /);

  // Save it under a name.
  const name = uniqueId('E2E screen');
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  const save = page.getByRole('dialog');
  await save.getByRole('textbox').first().fill(name);
  await save.getByRole('button', { name: 'Save screen' }).click();
  await expect(page.getByText(`Saved “${name}”. Find it again under Load screen → Saved.`)).toBeVisible({ timeout: PAGE_TIMEOUT_MS });
  await expect(page.getByTestId('screen-name')).toHaveText(name);

  // Use in strategy: the unsaved draft is not replaced without asking.
  await page.getByRole('button', { name: 'Use in strategy' }).click();
  await page.getByRole('button', { name: 'Replace its Universe query' }).click();
  await expect(page).toHaveURL(new RegExp(`/strategies/${irId}`), { timeout: PAGE_TIMEOUT_MS });

  // The same date on the Universe page (the latest session on both): the same rows, sentences and counts.
  const onUniverse = await readCounts(page);
  expect(onUniverse).toEqual(onScreener);

  // Save the strategy: its Universe query is the screen's, unchanged.
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page.getByTestId('strategy-status')).toContainText(/^Saved · /, { timeout: PAGE_TIMEOUT_MS });
  const saved = await getStrategy(page, irId);
  const universe = saved.spec.universe as { query: { where: unknown } };
  expect(universe.query.where).toEqual({
    type: 'all',
    // The editor stores px.close as a reference to the screener row's close.
    items: [{ type: 'gte', left: { type: 'ref', ns: 'row', field: 'close' }, right: { type: 'lit', value: 10 } }],
  });

  // Queue a backtest from the run dialog; the job is listed for this strategy.
  await page.goto(`/en/backtests?ir_id=${encodeURIComponent(irId)}`);
  await page.getByRole('button', { name: 'New backtest' }).click();
  const run = page.getByRole('dialog', { name: 'New backtest' });
  await expect(run.getByRole('combobox', { name: 'Strategy' })).toHaveAttribute('data-ir-id', irId, { timeout: PAGE_TIMEOUT_MS });
  const dates = run.locator('input[type="date"]');
  await dates.nth(0).fill('2024-10-01');
  await dates.nth(1).fill(AS_OF);
  await run.getByRole('button', { name: 'Queue backtest' }).click();
  await expect(run).toBeHidden({ timeout: PAGE_TIMEOUT_MS });
  await expect
    .poll(async () => {
      const data = await graphql<{ sigmarailBacktestJobs: { jobs: Job[] } }>(
        page,
        'query Jobs($tenantId: ID!) { sigmarailBacktestJobs(tenantId: $tenantId, limit: 50) }',
        { tenantId: tenant }
      );
      return data.sigmarailBacktestJobs.jobs.some((job) => job.ir_id === irId);
    }, { timeout: PAGE_TIMEOUT_MS })
    .toBe(true);
});
