import { expect, test } from '@playwright/test';

import { example, openStrategies, saveStrategy, signIn } from './support';

// The stack itself: the UI is served, the API answers, and a user can sign in.
test('a user signs in and reaches the Strategies page', async ({ page }) => {
  await signIn(page);
  await openStrategies(page);
  // A fresh browser has no strategy to reopen, so Strategies asks how to begin (#715 C1, #431).
  await expect(page.getByRole('heading', { name: 'How do you want to begin?' })).toBeVisible();
});

// A version 3 example saved through the API is listed in Studio. This is the
// starting point the scenarios in section 7.4 build on.
test('an example strategy saved through the API appears in Studio', async ({ page }) => {
  await signIn(page);
  const doc = example('liquid-rs-leaders');
  await saveStrategy(page, 'e2e-liquid-rs-leaders', 'E2E liquid RS leaders', doc);
  await openStrategies(page);
  await page.getByRole('button', { name: 'Open a saved strategy' }).click();
  await expect(page.getByText('E2E liquid RS leaders').first()).toBeVisible();
});
