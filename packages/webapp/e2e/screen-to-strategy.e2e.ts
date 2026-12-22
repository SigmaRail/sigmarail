import { expect, test, type Page } from '@playwright/test';

import { example, getStrategy, graphql, saveStrategy, signIn, tenantId, uniqueId } from './support';

// #1142 T4: a screen built on the Screener goes into a strategy unchanged (ADR 0113 rules 2-3).
// Build a screen, read its counts, save it, Use in strategy, see the same rows and counts on the
// strategy's Universe for the same date, save the strategy and queue a backtest. Not @lean: the
// job is checked as queued; waiting for it to finish stays with strategy-run.e2e.ts.
// Use in strategy from Screens puts the screen in a new draft, never in the strategy last open
// (#998 item 1); it asks first only when an unsaved new draft is in the way, which this test has.
// The screen starts from the worked example's own Universe query, so the strategy's rules still
// find the fields they read and it stays runnable.

// The synthetic database ends on this trading day (sigmarail.testing.synthetic_sharadar).
const AS_OF = '2024-12-31';
const PAGE_TIMEOUT_MS = 60_000;
const CONDITION = 'px.close >= 10';

type Job = { job_id: string; ir_id: string; status: string };

/** What the query editor shows: each condition's counts, and Keep with its "of N". */
async function readCounts(page: Page) {
  await expect(page.getByTestId('query-condition-counts').first()).toBeVisible({ timeout: PAGE_TIMEOUT_MS });
  await expect(page.getByTestId('query-funnel-scanned')).not.toContainText('Counting', { timeout: PAGE_TIMEOUT_MS });
  // The Spec's sentences, not the stand-ins shown (in italics) until they arrive.
  await expect(page.locator('[data-testid="query-condition-text"] .italic')).toHaveCount(0, { timeout: PAGE_TIMEOUT_MS });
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

  // An unsaved new draft from the worked example, renamed: it is in the way of the screen.
  const strategyName = uniqueId('E2E screen to strategy');
  const workedExample = example('trend-template-breakout') as { universe: { query: Record<string, unknown> } };
  // Start from the worked example opens a copy of the saved worked example (EXAMPLE_WALK_STRATEGY),
  // as a deployment has it; the e2e tenant gets it here. The copy is unsaved until Save.
  await saveStrategy(page, 'trend-template-breakout', 'Trend template breakout', workedExample);
  await page.goto('/en/strategies?new=example&slot=settings');
  await expect(page.getByTestId('strategy-status')).toBeVisible({ timeout: PAGE_TIMEOUT_MS });
  await page.getByLabel('Strategy name').fill(strategyName);

  // The Screener, on the example's Universe query (the address carries a screen's query as q).
  // Leaving the page keeps the draft's unsaved edit in this browser.
  const start = workedExample.universe.query;
  await page.goto(`/en/screens?q=${encodeURIComponent(JSON.stringify(start))}&view=list`);
  await expect(page.getByTestId('screen-query')).toBeVisible({ timeout: PAGE_TIMEOUT_MS });
  const startConditions = (start.where as { items: unknown[] }).items.length;
  await page.getByRole('button', { name: '+ Condition' }).click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('Condition', { exact: true }).fill(CONDITION);
  await expect(dialog.getByTestId('condition-checking')).toHaveCount(0, { timeout: PAGE_TIMEOUT_MS });
  await expect(dialog.getByTestId('condition-diagnostics')).toHaveCount(0);
  await dialog.getByRole('button', { name: 'Save condition' }).click();
  await expect(dialog).toHaveCount(0);
  const onScreener = await readCounts(page);
  expect(onScreener.conditions).toHaveLength(startConditions + 1);
  expect(onScreener.conditions[startConditions]).toMatch(/^[\d,]+ left · /);

  // Save it under a name.
  const name = uniqueId('E2E screen');
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  const save = page.getByRole('dialog');
  await save.getByRole('textbox').first().fill(name);
  await save.getByRole('button', { name: 'Save screen' }).click();
  await expect(page.getByText(`Saved “${name}”. Find it again under Load screen → Saved.`)).toBeVisible({ timeout: PAGE_TIMEOUT_MS });
  await expect(page.getByTestId('screen-name')).toHaveText(name);

  // Use in strategy: the never-saved draft is not replaced without asking (#1359); putting the
  // screen in it keeps its rename. Nothing moves until the answer.
  await page.getByRole('button', { name: 'Use in strategy' }).click();
  const draftQuestion = page.getByRole('alertdialog', { name: 'You have an unsaved draft' });
  await expect(draftQuestion).toContainText(`"${strategyName}" isn't saved.`, { timeout: PAGE_TIMEOUT_MS });
  await expect(page).toHaveURL(/\/screens\b/);
  await draftQuestion.getByRole('button', { name: 'Use the screen in this draft' }).click();
  await expect(page).toHaveURL(/\/strategies\?new=blank&slot=universe$/, { timeout: PAGE_TIMEOUT_MS });
  await expect(page.getByText(`The Universe query now comes from the screen “${name}”. Nothing else in the draft changed.`, { exact: false })).toBeVisible();

  // The same date on the Universe page (the latest session on both): the same rows, sentences and counts.
  const onUniverse = await readCounts(page);
  expect(onUniverse).toEqual(onScreener);

  // Save the strategy: it gets its own id, and its Universe query is the screen's, unchanged.
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expect(page).toHaveURL(/\/strategies\/[^/?]+/, { timeout: PAGE_TIMEOUT_MS });
  await expect(page.getByTestId('strategy-status')).toHaveText('Saved · runnable', { timeout: PAGE_TIMEOUT_MS });
  const irId = decodeURIComponent(new URL(page.url()).pathname.split('/strategies/')[1]!);
  const saved = await getStrategy(page, irId);
  expect(saved.spec.name).toBe(strategyName);
  const universe = saved.spec.universe as { query: { where: { items: unknown[] }; fields: unknown } };
  expect(universe.query.fields).toEqual(start.fields);
  expect(universe.query.where.items).toEqual([
    ...(start.where as { items: unknown[] }).items,
    // The editor stores px.close as a reference to the screener row's close.
    { type: 'gte', left: { type: 'ref', ns: 'row', field: 'close' }, right: { type: 'lit', value: 10 } },
  ]);

  // Queue a backtest from the run dialog; the job is listed for this strategy.
  await page.goto(`/en/backtests?ir_id=${encodeURIComponent(irId)}`);
  await page.getByRole('button', { name: 'New backtest' }).click();
  const run = page.getByRole('dialog', { name: 'New backtest' });
  await expect(run.getByRole('combobox', { name: 'Strategy' })).toHaveAttribute('data-ir-id', irId, { timeout: PAGE_TIMEOUT_MS });
  const dates = run.locator('input[type="date"]');
  await dates.nth(0).fill('2024-10-01');
  await dates.nth(1).fill(AS_OF);
  // A strategy with no run yet has no costs to fill from: the dialog asks for each (use 0 for none).
  for (const label of ['Commission / share ($)', 'Min commission / order ($)', 'Slippage (bps)']) {
    await run.getByLabel(label).fill('0');
  }
  await run.getByRole('button', { name: 'Queue backtest' }).click();
  try {
    await expect(run).toBeHidden({ timeout: PAGE_TIMEOUT_MS });
  } catch (error) {
    // Say why the dialog refused, in the log.
    const said = await run.getByRole('alert').allTextContents().catch(() => []);
    throw new Error(`The New backtest dialog stayed open: ${said.join(' ') || 'no message'}`, { cause: error });
  }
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
