import { expect, type Locator, type Page } from '@playwright/test';

import { PRINT_EXPRESSION_QUERY } from '../src/sigmaRail/api/expressionQueries';
import { graphql, tenantId } from './support';

/**
 * Builds a version 3 document through Studio's editor, control by control, from its JSON.
 *
 * Every expression control carries `data-path` (its document path, e.g.
 * `alpha.rules[id=a1].when.items[0].left`), so the driver can reach any node of any example.
 * A top-level expression that has a value shows collapsed as one line (`<path>:open`) until
 * it is opened (issue #152).
 */

type Json = Record<string, unknown>;
type Expr = { type: string; [key: string]: unknown };
type Rule = { id: string; label: string; when: Expr; then: Json[]; priority?: number; once?: string };
type OrderKey = { expr: Expr; direction: 'asc' | 'desc' };

const SLOTS = ['universe', 'alpha', 'portfolio', 'risk', 'execution'] as const;
const TAB_NAMES: Record<string, string> = {
  universe: 'Universe',
  alpha: 'Alpha',
  portfolio: 'Portfolio',
  risk: 'Risk',
  execution: 'Execution',
  settings: 'Settings',
};

const isExpr = (value: unknown): value is Expr =>
  Boolean(value && typeof value === 'object' && !Array.isArray(value) && typeof (value as Json).type === 'string');

const at = (page: Page, path: string) => page.locator(`[data-path="${path}"]`);

export async function openTab(page: Page, tab: string): Promise<void> {
  await page.getByRole('tab', { name: new RegExp(`^${TAB_NAMES[tab]}`) }).click();
}

/** Open a collapsed top-level expression, if it is one. */
async function openExpr(page: Page, path: string): Promise<void> {
  const collapsed = at(page, `${path}:open`);
  if ((await collapsed.count()) > 0) await collapsed.click();
}

/** Choose the field a reference reads: open its list, search for the exact name, choose that field. */
async function pickField(page: Page, path: string, ns: string, field: string): Promise<void> {
  await at(page, `${path}:field`).getByRole('button').click();
  const search = page.getByRole('combobox', { name: 'Find a field' });
  await search.fill(field);
  // A choice shows the field's title; its id ends with the exact reference, so `pos.x` is never `row.x`.
  const choice = page.locator(`[role="option"][id$=":${ns}.${field}"]`);
  // Highlighting a choice shows its meaning below, which can move the list: hover, then click.
  await choice.hover();
  await choice.click();
  await expect(search).toHaveCount(0);
}

/** Choose the node type, then fill its children depth first. */
export async function fillExpr(page: Page, path: string, expr: Expr): Promise<void> {
  await openExpr(page, path);
  await at(page, path).selectOption(expr.type);
  if (expr.type === 'ref') {
    await pickField(page, path, String(expr.ns), String(expr.field));
    return;
  }
  if (expr.type === 'lit') {
    await at(page, `${path}:value`).fill(String(expr.value));
    return;
  }
  for (const [key, value] of Object.entries(expr)) {
    if (key === 'type') continue;
    const child = `${path}.${key}`;
    if (isExpr(value)) {
      await fillExpr(page, child, value);
    } else if (Array.isArray(value) && value.every(isExpr)) {
      for (const [i, item] of value.entries()) {
        if ((await at(page, `${child}[${i}]`).count()) === 0) await at(page, `${child}:add`).click();
        await fillExpr(page, `${child}[${i}]`, item);
      }
    } else if (Array.isArray(value)) {
      await at(page, child).fill(value.map(String).join(', '));
    } else {
      throw new Error(`${child}: the editor has no control for a ${typeof value} node field`);
    }
  }
}

async function addName(page: Page, placeholder: string, name: string): Promise<void> {
  const input = page.getByLabel(placeholder);
  await input.fill(name);
  await input.press('Enter');
}

async function fillOrderKeys(page: Page, path: string, keys: OrderKey[]): Promise<void> {
  // The query's sort reads as one row until its Edit opens the keys (#1091).
  await openExpr(page, path);
  while ((await at(page, `${path}[0]:remove`).count()) > 0) await at(page, `${path}[0]:remove`).click();
  for (const [i, key] of keys.entries()) {
    await at(page, `${path}:add`).click();
    await fillExpr(page, `${path}[${i}].expr`, key.expr);
    await at(page, `${path}[${i}].direction`).selectOption(key.direction);
  }
}

async function addRule(page: Page, slot: string, rule: Rule): Promise<void> {
  await page.getByRole('button', { name: '+ Add rule' }).click();
  const card = page.getByRole('article').last();
  await card.getByLabel('Rule id').fill(rule.id);
  await card.getByLabel('Rule label').fill(rule.label);
  const base = `${slot}.rules[id=${rule.id}]`;
  await fillExpr(page, `${base}.when`, rule.when);
  for (const [i, action] of rule.then.entries()) {
    await page.getByRole('article', { name: `Rule ${rule.id}` }).getByLabel('Add action').selectOption(String(action.type));
    for (const [key, value] of Object.entries(action)) {
      if (key === 'type') continue;
      const path = `${base}.then[${i}].${key}`;
      if (isExpr(value)) {
        if ((await at(page, `${path}:set`).count()) > 0) await at(page, `${path}:set`).click();
        await fillExpr(page, path, value);
      } else {
        await at(page, path).selectOption(String(value));
      }
    }
  }
  const saved = page.getByRole('article', { name: `Rule ${rule.id}` });
  if (rule.priority !== undefined) await saved.getByLabel('Rule priority').fill(String(rule.priority));
  if (rule.once) await saved.getByLabel('Rule once').selectOption(rule.once);
}

/**
 * The query filter (#836): an `all` is a list of conditions, each added with + Condition; any
 * other filter is one condition. A Universe condition is edited as text in the Expression
 * editor dialog (ADR 0107 rule 7): the driver asks the server for the condition's text, types
 * it, and saves once the check is clean.
 */
async function fillQueryFilter(page: Page, where: unknown): Promise<void> {
  if (!isExpr(where)) return;
  const items = where.type === 'all' ? (where.items as Expr[]) : [where];
  for (const [i, item] of items.entries()) {
    const edit = page.getByRole('button', { name: `Edit condition ${i + 1}`, exact: true });
    const existing = (await edit.count()) > 0;
    if (existing) await edit.click();
    else await at(page, 'universe.query.where.items:add').click();
    await fillConditionDialog(page, item, existing);
  }
}

// The suggestion list is checked once per run, on the first condition dialog.
let suggestionsChecked = false;

/**
 * The whole suggestion list is in view and scrolls with the mouse at 1440, 1024 and 768 wide
 * (#1130): its foot sits inside the dialog and the window, never clipped by the dialog's edge.
 */
async function expectSuggestionsInView(page: Page, dialog: Locator, text: Locator): Promise<void> {
  const original = page.viewportSize();
  for (const width of [1440, 1024, 768]) {
    await page.setViewportSize({ width, height: original?.height ?? 900 });
    await text.fill('');
    await text.fill('px.');
    const list = dialog.getByRole('listbox', { name: 'Suggestions' });
    await expect(list).toBeVisible();
    await list.scrollIntoViewIfNeeded();
    const listBox = (await list.boundingBox())!;
    const dialogBox = (await dialog.boundingBox())!;
    const foot = listBox.y + listBox.height;
    expect(foot, `list foot at ${width}px`).toBeLessThanOrEqual(dialogBox.y + dialogBox.height + 1);
    expect(foot, `list foot at ${width}px`).toBeLessThanOrEqual(page.viewportSize()!.height + 1);
    const scrolls = await list.evaluate((el) => el.scrollHeight > el.clientHeight);
    if (scrolls) {
      await list.hover();
      await page.mouse.wheel(0, 120);
      await expect.poll(() => list.evaluate((el) => el.scrollTop), { message: `list scrolls at ${width}px` }).toBeGreaterThan(0);
    }
    await text.press('Escape');
    await expect(list).toHaveCount(0);
    if (width === 768) await expectTouchTargets(dialog, width);
  }
  if (original) await page.setViewportSize(original);
}

/** Close, Cancel and Save are at least 44px each way, measured in the browser. */
async function expectTouchTargets(dialog: Locator, width: number): Promise<void> {
  const targets = {
    Close: dialog.getByRole('button', { name: 'Close', exact: true }).last(),
    Cancel: dialog.getByRole('button', { name: 'Cancel', exact: true }),
    Save: dialog.getByRole('button', { name: 'Save condition', exact: true }),
  };
  for (const [name, target] of Object.entries(targets)) {
    const box = (await target.boundingBox())!;
    expect(box.height, `${name} height at ${width}px`).toBeGreaterThanOrEqual(44);
    expect(box.width, `${name} width at ${width}px`).toBeGreaterThanOrEqual(44);
  }
}

async function fillConditionDialog(page: Page, item: Expr, existing: boolean): Promise<void> {
  const tenant = await tenantId(page);
  const { sigmarailExpressionPrint: printed } = await graphql<{
    sigmarailExpressionPrint: { writable: boolean; text: string | null; reason: string | null };
  }>(
    page,
    PRINT_EXPRESSION_QUERY,
    { tenantId: tenant, expression: item }
  );
  expect(printed.writable, printed.reason ?? '').toBe(true);
  const dialog = page.getByRole('dialog');
  const text = dialog.getByLabel('Condition', { exact: true });
  await expect(text).toBeVisible();
  if (!suggestionsChecked) {
    suggestionsChecked = true;
    await expectSuggestionsInView(page, dialog, text);
  }
  await text.fill(printed.text ?? '');
  await expect(dialog.getByTestId('condition-checking')).toHaveCount(0);
  // A clean check shows its result type; a diagnostic here is the failure, not a silent Cancel.
  await expect(dialog.getByTestId('condition-diagnostics')).toHaveCount(0);
  await expect(dialog.getByTestId('condition-result-type')).toBeVisible();
  const save = dialog.getByRole('button', { name: 'Save condition' });
  if (!existing || (await save.isEnabled())) {
    await save.click();
  } else {
    // The condition already has this tree: Save stays off and Cancel writes nothing.
    await dialog.getByRole('button', { name: 'Cancel' }).click();
    const discard = page.getByRole('alertdialog').getByRole('button', { name: 'Discard' });
    if (await discard.count()) await discard.click();
  }
  await expect(dialog).toHaveCount(0);
}

/** Build `doc` in the open editor, starting from Studio's new-strategy draft. */
export async function buildDocument(page: Page, doc: Json): Promise<void> {
  await openTab(page, 'settings');
  await page.getByLabel('Strategy name').fill(String(doc.name));
  // When it trades (ADR 0096): the new-strategy draft is at the close; minutes only at the open.
  const schedule = doc.schedule as { decide: string; minutes?: number };
  await page.locator(`input[name="schedule-decide"][value="${schedule.decide}"]`).check();
  if (schedule.decide === 'before_open') {
    await page.getByLabel('Minutes before the open').fill(String(schedule.minutes));
  }
  for (const [name, param] of Object.entries(doc.params as Record<string, Json>)) {
    await addName(page, 'new parameter name', name);
    await page.getByLabel(`${name} type`).selectOption(String(param.type));
    for (const key of ['value', 'min', 'max']) {
      if (param[key] !== undefined) await page.getByLabel(`${name} ${key}`, { exact: true }).fill(String(param[key]));
    }
  }
  for (const [name, expr] of Object.entries(doc.defs as Record<string, Expr>)) {
    await addName(page, 'new definition name', name);
    await fillExpr(page, `defs.${name}`, expr);
  }

  const universe = doc.universe as { query: Json; rules: Rule[] };
  await openTab(page, 'universe');
  // The returned fields are the result table's columns (#833): + Column adds each.
  for (const [name, expr] of Object.entries(universe.query.fields as Record<string, Expr>)) {
    if (name === 'ticker') continue;
    await page.locator('[data-testid="add-column"]:visible').click();
    if (expr.type === 'ref' && expr.ns === 'row' && expr.field === name) {
      await page.getByLabel('Find a field').fill(name);
      // The picker is a fixed popover, so a choice can sit below the viewport where no scroll
      // reaches it: focus its button and press Enter, as a keyboard user would.
      // A choice shows the field's title; its exact name is the data-field it carries (#1004).
      const choice = page.getByTestId('add-column-choices').locator(`button[data-field="${name}"]`);
      await choice.focus();
      await choice.press('Enter');
    } else {
      await page.getByRole('button', { name: 'Expression…' }).click();
      const panel = page.getByTestId('column-panel');
      await panel.getByLabel('Column name').fill(name);
      await fillExpr(page, 'universe.query.fields:new', expr);
      await panel.getByRole('button', { name: 'Save', exact: true }).click();
    }
  }
  await fillQueryFilter(page, universe.query.where);
  await fillOrderKeys(page, 'universe.query.order_by', universe.query.order_by as OrderKey[]);
  if (isExpr(universe.query.limit)) await fillExpr(page, 'universe.query.limit', universe.query.limit);

  for (const slot of SLOTS) {
    const part = doc[slot] as Json;
    await openTab(page, slot);
    if (slot === 'risk') {
      if (!('rules' in part)) continue;
      // Exact: the other radio's served title, "No Risk rules", contains this one.
      await page.getByLabel('Risk rules', { exact: true }).check();
    }
    for (const rule of (part.rules as Rule[]) ?? []) await addRule(page, slot, rule);
    if (slot === 'portfolio') {
      const allocation = part.allocation as Json;
      await fillOrderKeys(page, 'portfolio.allocation.order_by', allocation.order_by as OrderKey[]);
      for (const field of ['max_positions', 'max_weight', 'max_exposure', 'cash_buffer']) {
        await fillExpr(page, `portfolio.allocation.${field}`, allocation[field] as Expr);
      }
      await at(page, 'portfolio.allocation.overflow').selectOption(String(allocation.overflow));
    }
  }
}

/** Wait for the header's runnable status, e.g. `Saved · runnable`. */
export async function expectStatus(page: Page, text: string | RegExp): Promise<void> {
  await expect(page.getByTestId('strategy-status')).toHaveText(text, { timeout: 15_000 });
}
