import { expect, test, type Page } from '@playwright/test';

import { signIn, tenantId, uniqueId } from './support';

// The synthetic database ends on this trading day (sigmarail.testing.synthetic_sharadar).
const AS_OF = '2024-12-31';

/** Save a screen through the API the Screens page uses; returns its id. */
async function saveScreen(page: Page, name: string): Promise<string> {
  const tenant = await tenantId(page);
  const token = (await page.context().cookies()).find((c) => c.name === 'token')?.value;
  const response = await page.request.post('/api/screens/saved', {
    headers: { Authorization: `Bearer ${token}`, 'X-Tenant-ID': tenant },
    data: {
      name,
      // Stored as a person saves it: no sort, projection or limit (the screener fills those in).
      spec: {
        version: 1,
        from: 'daily_screener',
        where: { type: 'all', items: [{ type: 'gte', left: { type: 'col', name: 'close' }, right: { type: 'lit', value: 0 } }] },
      },
    },
  });
  expect(response.ok(), await response.text()).toBeTruthy();
  const body = await response.json();
  const id = String((body.data ?? body).id ?? '');
  expect(id, 'the saved screen has an id').toBeTruthy();
  return id;
}

// #514 (from #473): a saved screen's ticker links name the screen and the date, and the chart
// keeps both, so the same address shows the same thing later.
test('a saved screen\'s ticker links carry from=screen and as_of, and the chart keeps them', async ({ page }) => {
  await signIn(page);
  const id = await saveScreen(page, uniqueId('E2E links'));
  await page.goto(`/en/screens?screen=${encodeURIComponent(id)}&as_of=${AS_OF}`);

  const links = page.locator('a[href*="/stock/"][href*="/chart"]');
  await expect(links.first()).toBeVisible({ timeout: 60_000 });
  // Every link in the list names the screen and the date.
  await expect
    .poll(async () => {
      const hrefs = await links.evaluateAll((els) => els.map((el) => el.getAttribute('href') ?? ''));
      return hrefs.length > 0 && hrefs.every((h) => {
        const search = new URL(h, 'http://x').searchParams;
        return search.get('from') === `screen:${id}` && search.get('as_of') === AS_OF;
      });
    }, { timeout: 30_000 })
    .toBe(true);

  // The grid's links do too.
  await page.getByRole('button', { name: 'Chart grid view', exact: true }).click();
  await expect
    .poll(async () => {
      const hrefs = await links.evaluateAll((els) => els.map((el) => el.getAttribute('href') ?? ''));
      return hrefs.length > 0 && hrefs.every((h) => new URL(h, 'http://x').searchParams.get('from') === `screen:${id}`);
    }, { timeout: 30_000 })
    .toBe(true);

  // A pasted screen-origin chart address keeps its date and origin once the page settles.
  const href = (await links.first().getAttribute('href')) ?? '';
  await page.goto(href);
  await expect(page.getByTestId('charts-workspace')).toBeVisible({ timeout: 60_000 });
  await page.waitForTimeout(2_000);
  const settled = new URL(page.url()).searchParams;
  expect(settled.get('as_of')).toBe(AS_OF);
  expect(settled.get('from')).toBe(`screen:${id}`);
});
