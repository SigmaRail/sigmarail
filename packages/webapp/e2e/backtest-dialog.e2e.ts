import { expect, test, type Locator } from '@playwright/test';

import { example, saveStrategy, signIn, uniqueId } from './support';

// Issue #443: a long strategy name must not widen the New backtest dialog past its frame.
const LONG_TITLE = `E2E ${'very long strategy name '.repeat(8)}`.slice(0, 150);

async function insideOf(inner: Locator, outer: Locator): Promise<void> {
  const a = await inner.boundingBox();
  const b = await outer.boundingBox();
  expect(a && b, 'both boxes are laid out').toBeTruthy();
  expect(a!.x).toBeGreaterThanOrEqual(b!.x - 0.5);
  expect(a!.x + a!.width).toBeLessThanOrEqual(b!.x + b!.width + 0.5);
}

for (const viewport of [
  { name: 'desktop', width: 1160, height: 900 },
  { name: 'phone', width: 375, height: 812 },
]) {
  test(`the New backtest dialog keeps every field in its frame with a 150-character name (${viewport.name})`, async ({ page }) => {
    await page.setViewportSize({ width: viewport.width, height: viewport.height });
    await signIn(page);
    const irId = uniqueId('e2e-long-name');
    await saveStrategy(page, irId, LONG_TITLE, example('trend-template-breakout'));

    await page.goto(`/en/backtests?ir_id=${encodeURIComponent(irId)}`);
    await page.getByRole('button', { name: 'New backtest' }).click();
    const dialog = page.getByRole('dialog', { name: 'New backtest' });
    const strategy = dialog.getByRole('combobox', { name: 'Strategy' });
    // The combobox shows the strategy's title; its id is no longer on screen (#1004), so the
    // chosen strategy is checked by the id the trigger carries.
    await expect(strategy).toHaveAttribute('data-ir-id', irId);
    await expect(strategy).toContainText(LONG_TITLE.slice(0, 40));
    await expect(strategy).toHaveAttribute('title', LONG_TITLE);

    await insideOf(strategy, dialog);
    for (const label of ['Commission / share ($)', 'Min commission / order ($)', 'Slippage (bps)']) {
      const field = dialog.getByLabel(label);
      await field.scrollIntoViewIfNeeded();
      await insideOf(field, dialog);
    }
    // Typing doesn't reflow the fields: the slippage field stays where it was.
    const slippage = dialog.getByLabel('Slippage (bps)');
    const before = await slippage.boundingBox();
    await dialog.getByLabel('Commission / share ($)').fill('0.005');
    await dialog.getByLabel('Min commission / order ($)').fill('1');
    await slippage.fill('5');
    const after = await slippage.boundingBox();
    expect(after?.x).toBe(before?.x);
    expect(after?.width).toBe(before?.width);
    await expect(dialog.getByLabel('Commission / share ($)')).toHaveValue('0.005');
    await expect(dialog.getByLabel('Min commission / order ($)')).toHaveValue('1');
  });
}
