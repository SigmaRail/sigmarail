import { expect, test, type Page } from '@playwright/test';

import { buildDocument, expectStatus, openTab } from './editor';
import {
  agentEdit,
  example,
  getStrategy,
  graphql,
  openStrategies,
  openStrategy,
  saveStrategy,
  signIn,
  tenantId,
  uniqueId,
} from './support';

// Strategy-editing design, section 7.4, scenarios 1-5. Scenario 6 (a LEAN run) is in strategy-run.e2e.ts.
// Each scenario works on strategies of its own, so scenarios never see each other's saves.

const STATED_COSTS = { commission_per_share: 0.005, commission_minimum: 1.0, slippage_bps: 5.0 };

test.beforeEach(async ({ page }) => {
  await signIn(page);
});

test('1. build pullback-in-uptrend in Studio until it is runnable, and save it unchanged', async ({ page }) => {
  test.setTimeout(240_000);
  const doc = example('pullback-in-uptrend');
  await openStrategies(page);
  await page.getByRole('button', { name: 'Start blank' }).click();
  await expectStatus(page, /^Not runnable: \d+ things? to do$/);

  await buildDocument(page, doc);
  await expectStatus(page, 'Runnable once saved');

  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expectStatus(page, 'Saved · runnable');
  await expect(page).toHaveURL(/\/strategies\/strat-/);
  const irId = decodeURIComponent(new URL(page.url()).pathname.split('/strategies/')[1]!);
  expect((await getStrategy(page, irId)).spec).toEqual(doc);

  await page.reload();
  await expectStatus(page, 'Saved · runnable');
  expect((await getStrategy(page, irId)).spec).toEqual(doc);
});

test('2. a strategy missing its Execution rule saves as not runnable, and its backtest is refused', async ({ page }) => {
  const irId = uniqueId('e2e-incomplete');
  await saveStrategy(page, irId, 'E2E incomplete', example('spy-buy-and-hold'));
  await openStrategy(page, irId, 'execution');
  await expectStatus(page, 'Saved · runnable');

  await page.getByRole('article', { name: 'Rule e1' }).getByRole('button', { name: 'Delete rule' }).click();
  // The empty step, and the buys and the sells its rules must handle (#635).
  await expectStatus(page, 'Not runnable: 3 things to do');
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expectStatus(page, 'Saved · not runnable: 3 things to do');
  expect(((await getStrategy(page, irId)).spec.execution as { rules: unknown[] }).rules).toEqual([]);

  const data = await graphql<{ sigmarailSubmitBacktest: Record<string, unknown> }>(
    page,
    `mutation Submit($tenantId: ID!, $irId: String!, $key: String!, $costs: GenericScalar!) {
       sigmarailSubmitBacktest(tenantId: $tenantId, irId: $irId, startDate: "2024-01-02", endDate: "2024-03-01",
         idempotencyKey: $key, costAssumptions: $costs, initialCash: 100000, benchmark: "SPY")
     }`,
    { tenantId: await tenantId(page), irId, key: uniqueId('e2e-key'), costs: STATED_COSTS }
  );
  const result = data.sigmarailSubmitBacktest;
  expect(result.ok).toBe(false);
  expect(JSON.stringify(result)).toContain('invalid_strategy_document');
  expect(JSON.stringify(result)).toContain('empty_slot');
});

test('3. an agent edit is merged into unsaved Studio edits, and saving keeps both', async ({ page }) => {
  const irId = uniqueId('e2e-together');
  await saveStrategy(page, irId, 'E2E together', example('liquid-rs-leaders'));
  await openStrategy(page, irId, 'portfolio');

  const mine = 'Enter at an equal weight (Studio)';
  await page.getByRole('article', { name: 'Rule p2' }).getByLabel('Rule label').fill(mine);
  const theirs = 'Long while above the 200-day average (agent)';
  await agentEdit(page, irId, [{ op: 'set_rule', slot: 'alpha', rule: 'a1', field: 'label', value: theirs }]);

  await expect(page.getByTestId('remote-notice')).toContainText('Updated by SigmaRail MCP agent', { timeout: 15_000 });
  await expect(page.getByTestId('remote-notice')).toContainText('Alpha rule “a1”');
  await expect(page.getByRole('article', { name: 'Rule p2' }).getByLabel('Rule label')).toHaveValue(mine);
  await expect(page.getByRole('region', { name: 'Conflicts' })).toHaveCount(0);

  await openTab(page, 'alpha');
  const agentRule = page.getByRole('article', { name: 'Rule a1' });
  await expect(agentRule).toHaveAttribute('data-changed-elsewhere', 'true');
  await expect(agentRule.getByLabel('Rule label')).toHaveValue(theirs);

  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expectStatus(page, 'Saved · runnable');
  const saved = (await getStrategy(page, irId)).spec as {
    alpha: { rules: { label: string }[] };
    portfolio: { rules: { label: string }[] };
  };
  expect(saved.alpha.rules[0]!.label).toBe(theirs);
  expect(saved.portfolio.rules[1]!.label).toBe(mine);
  await expect(page.getByRole('article', { name: 'Rule a1' })).not.toHaveAttribute('data-changed-elsewhere', 'true');
});

test('4. edits to the same rule conflict; Keep mine replaces the recorded agent edit', async ({ page }) => {
  const irId = uniqueId('e2e-conflict');
  await saveStrategy(page, irId, 'E2E conflict', example('liquid-rs-leaders'));
  await openStrategy(page, irId, 'portfolio');

  const mine = 'Enter at an equal weight (Studio)';
  await page.getByRole('article', { name: 'Rule p2' }).getByLabel('Rule label').fill(mine);
  const edit = await agentEdit(page, irId, [
    { op: 'set_rule', slot: 'portfolio', rule: 'p2', field: 'label', value: 'Enter at an equal weight (agent)' },
  ]);

  const panel = page.getByRole('region', { name: 'Conflicts' });
  await expect(panel).toBeVisible({ timeout: 15_000 });
  await expect(panel).toContainText('Portfolio rule “p2”');
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toBeDisabled();

  // The agent's save is recorded before Studio replaces it.
  const recorded = await getStrategy(page, irId);
  expect(recorded.last_saved?.source).toBe('mcp');
  expect(recorded.last_saved?.content_hash).toBe(edit.irContentHash);

  await panel.getByRole('button', { name: 'Keep mine' }).click();
  await expect(panel).toHaveCount(0);
  await expect(page.getByRole('article', { name: 'Rule p2' }).getByLabel('Rule label')).toHaveValue(mine);
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expectStatus(page, 'Saved · runnable');

  const saved = await getStrategy(page, irId);
  expect((saved.spec.portfolio as { rules: { label: string }[] }).rules[1]!.label).toBe(mine);
  expect(saved.last_saved?.source).toBe('studio');
  expect(saved.ir_content_hash).not.toBe(edit.irContentHash);
});

test('5. a schema 2 strategy opens read-only', async ({ page }) => {
  // Seeded by scripts/e2e/seed_user.py: the API no longer saves schema 2 documents.
  await page.goto('/en/strategies/e2e-legacy-pipeline');
  await expect(page.getByText('Legacy', { exact: true })).toBeVisible();
  await expect(page.getByText('e2e-legacy-pipeline')).toBeVisible();
  await expect(page.getByRole('button', { name: 'Save', exact: true })).toHaveCount(0);
  await expect(page.getByRole('tab', { name: /^Alpha/ })).toHaveCount(0);
});

test('6. the Universe tab: the query with its counts, the rules, membership over time, the sectors and the rows, whose columns edit the query (#193, #506, #750, #833)', async ({ page, browser }, testInfo) => {
  const irId = uniqueId('e2e-universe-results');
  await saveStrategy(page, irId, 'E2E universe results', example('liquid-rs-leaders'));

  async function expectResults(target: Page, name: string): Promise<void> {
    await openStrategy(target, irId, 'universe');
    const results = target.getByTestId('v3-universe-results');
    // #750: the query and the rules come first, then membership metrics only (no price chart).
    const query = target.getByText('Screen for', { exact: true });
    const rule = target.getByRole('article', { name: 'Rule u1' });
    await expect(query).toBeVisible();
    await expect(rule).toBeVisible();
    const membership = results.getByTestId('v3-universe-membership');
    await expect(membership.getByRole('img', { name: /sector membership over time/ })).toBeVisible({ timeout: 60_000 });
    await expect(results.getByTestId('membership-price-chart')).toHaveCount(0);
    // The sectors for the session the heading names.
    await expect(results.getByTestId('v3-universe-session')).toContainText(/Query rows on \d{1,2} \w+ \d{4}/, { timeout: 60_000 });
    const sectors = results.getByTestId('universe-sector-mix');
    await expect(sectors).toContainText(/Share of [\d,]+ rows/);
    // #506, #833: the funnel's counts sit on each condition of the query, for the session.
    await expect(target.getByTestId('query-funnel-scanned')).toContainText(/[\d,]+ scanned · counts for \d{1,2} \w+ \d{4}/, {
      timeout: 60_000,
    });
    const conditions = target.locator('[data-condition-path]');
    await expect(conditions).toHaveCount(2);
    await expect(conditions.first().getByTestId('query-condition-counts')).toContainText(/[\d,]+ left · (−[\d,]+|none) alone/);
    await expect(target.getByTestId('query-keep-row')).toContainText(/Keep all of [\d,]+/);
    await expect(results.getByText('Funnel by condition', { exact: true })).toHaveCount(0);
    await expect(results.getByTestId('v3-universe-funnel-line')).toContainText(/[\d,]+ matched/, { timeout: 60_000 });
    const rows = results.getByTestId('v3-universe-rows');
    // The query's own fields are the columns, Ticker first with no menu; no run of this revision exists yet.
    await expect(rows.getByRole('columnheader').first()).toHaveText(/ticker/);
    await expect(rows.locator('[data-column-menu]')).toHaveCount(2);
    await expect(target.getByText('Return', { exact: true })).toHaveCount(0);
    // Page order: query, rules, membership chart, sectors, rows.
    const tops = await Promise.all([query, rule, membership, sectors, rows].map(async (l) => (await l.boundingBox())!.y));
    expect([...tops].sort((a, b) => a - b)).toEqual(tops);
    // Tickers are links to their chart page (#473); a plain click opens the quick look (#474).
    const tickers = rows.locator('tbody a');
    await expect(tickers.first()).toBeVisible({ timeout: 60_000 });
    const first = (await tickers.first().innerText()).trim();
    await tickers.first().click();
    const quickLook = target.getByTestId('v3-quick-look');
    await expect(quickLook).toHaveAttribute('aria-label', `${first} quick look`);
    await target.keyboard.press('Escape');
    await expect(quickLook).toHaveCount(0);
    // Studio scrolls inside its own pane: a tall viewport keeps the whole section in view.
    const width = target.viewportSize()?.width ?? 1280;
    await target.setViewportSize({ width, height: 3000 });
    await results.screenshot({ path: testInfo.outputPath(`universe-results-${name}.png`) });
  }

  await expectResults(page, 'desktop');

  // #833: + Column adds a returned field to the query and ⋯ › Remove column takes it out; saved,
  // the document holds exactly what the table shows.
  const rows = page.getByTestId('v3-universe-rows');
  await page.locator('[data-testid="add-column"]:visible').click();
  await page.getByLabel('Find a field').fill('adv20_dollar');
  // A choice shows the field's title; its exact name is the data-field it carries (#1004).
  await page.getByTestId('add-column-choices').locator('button[data-field="adv20_dollar"]').click();
  await expect(rows.locator('[data-column-menu="adv20_dollar"]')).toHaveCount(1);
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expectStatus(page, 'Saved · runnable');
  const added = await getStrategy(page, irId);
  // The stored spec is jsonb, which doesn't keep key order: compare the set of fields.
  expect(Object.keys((added.spec.universe as { query: { fields: object } }).query.fields).sort()).toEqual(
    ['adv20_dollar', 'price_above_sma200d', 'rs_rating', 'ticker'],
  );
  await rows.locator('[data-column-menu="adv20_dollar"]').click();
  await page.getByRole('menuitem', { name: 'Remove column' }).click();
  await expect(rows.locator('[data-column-menu="adv20_dollar"]')).toHaveCount(0);
  await page.getByRole('button', { name: 'Save', exact: true }).click();
  await expectStatus(page, 'Saved · runnable');
  const removed = await getStrategy(page, irId);
  expect(Object.keys((removed.spec.universe as { query: { fields: object } }).query.fields)).not.toContain('adv20_dollar');

  const phone = await browser.newPage({
    baseURL: testInfo.project.use.baseURL,
    viewport: { width: 390, height: 844 },
    isMobile: true,
    hasTouch: true,
  });
  try {
    await signIn(phone);
    await expectResults(phone, 'phone');
  } finally {
    await phone.close();
  }
});
