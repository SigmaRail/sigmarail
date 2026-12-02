import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { expect, type Page } from '@playwright/test';

/** The user scripts/e2e/seed_user.py creates (test values for the throwaway stack). */
export const E2E_USER = {
  email: process.env.SIGMARAIL_E2E_EMAIL ?? 'e2e@example.com',
  password: process.env.SIGMARAIL_E2E_PASSWORD ?? 'e2e-Password-1',
};

const EXAMPLES = resolve(__dirname, '../../sigmarail-spec/examples/v3');

/** A version 3 example strategy (docs/architecture/reference/example-strategies.md). */
export function example(name: string): Record<string, unknown> {
  return JSON.parse(readFileSync(resolve(EXAMPLES, `${name}.json`), 'utf8'));
}

export async function signIn(page: Page): Promise<void> {
  await page.goto('/en/auth/login');
  await page.getByLabel('Email address').fill(E2E_USER.email);
  await page.getByLabel('Password').fill(E2E_USER.password);
  await page.getByRole('button', { name: 'Sign in', exact: true }).click();
  // The workstation runner shares Docker with the live stack and other test runs; under load
  // the sign-in round trip takes longer than the 5-second default.
  await expect(page).not.toHaveURL(/auth\/login/, { timeout: 30_000 });
}

/** Call the backend's GraphQL API as the signed-in user, with the access token the app uses. */
export async function graphql<T = Record<string, unknown>>(
  page: Page,
  query: string,
  variables: Record<string, unknown> = {}
): Promise<T> {
  const post = async () => {
    const token = (await page.context().cookies()).find((c) => c.name === 'token')?.value;
    expect(token, 'signed in before calling the API').toBeTruthy();
    return page.request.post('/api/graphql/', {
      data: { query, variables },
      headers: { Authorization: `Bearer ${token}` },
    });
  };
  let response = await post();
  // The access token lasts five minutes; a test that waits longer (a LEAN run) signs in again.
  if (response.status() === 401 && (await response.text()).includes('token_not_valid')) {
    await signIn(page);
    response = await post();
  }
  expect(response.ok(), await response.text()).toBeTruthy();
  const body = await response.json();
  expect(body.errors, JSON.stringify(body.errors)).toBeUndefined();
  return body.data as T;
}

export async function tenantId(page: Page): Promise<string> {
  const data = await graphql<{ allTenants: { edges: { node: { id: string } }[] } }>(
    page,
    'query { allTenants(first: 5) { edges { node { id } } } }'
  );
  const id = data.allTenants.edges[0]?.node.id;
  expect(id, 'the e2e user has a tenant').toBeTruthy();
  return id;
}

export async function saveStrategy(page: Page, irId: string, title: string, document: unknown): Promise<unknown> {
  const tenant = await tenantId(page);
  const data = await graphql<{ sigmarailSaveStrategy: unknown }>(
    page,
    `mutation Save($tenantId: ID!, $irId: String!, $title: String!, $doc: GenericScalar!) {
       sigmarailSaveStrategy(tenantId: $tenantId, irId: $irId, title: $title, pipelineDocument: $doc)
     }`,
    { tenantId: tenant, irId, title, doc: document }
  );
  return data.sigmarailSaveStrategy;
}

/** Open Studio's Strategies page from the left rail. */
export async function openStrategies(page: Page): Promise<void> {
  await page.getByRole('link', { name: 'Strategies' }).or(page.getByRole('button', { name: 'Strategies' })).first().click();
  await expect(page).toHaveURL(/\/strategies/);
}

/** A strategy id unique to this attempt, so retries never meet an earlier save. */
export function uniqueId(prefix: string): string {
  return `${prefix}-${Date.now().toString(36)}${Math.random().toString(36).slice(2, 6)}`;
}

export type SavedStrategy = {
  ir_id: string;
  spec: Record<string, unknown>;
  ir_content_hash: string;
  last_saved: { source: string; content_hash: string } | null;
};

/** The stored strategy, read through the GraphQL query behind GetSigmaRailSavedStrategy. */
export async function getStrategy(page: Page, irId: string): Promise<SavedStrategy> {
  const tenant = await tenantId(page);
  const data = await graphql<{ sigmarailStrategySavedSpec: SavedStrategy }>(
    page,
    'query Get($tenantId: ID!, $irId: String!) { sigmarailStrategySavedSpec(tenantId: $tenantId, irId: $irId) }',
    { tenantId: tenant, irId }
  );
  return data.sigmarailStrategySavedSpec;
}

/** An agent's edit, through the GraphQL mutation behind EditSigmaRailStrategy. */
export async function agentEdit(page: Page, irId: string, operations: unknown[]): Promise<Record<string, unknown>> {
  const tenant = await tenantId(page);
  const current = await getStrategy(page, irId);
  const data = await graphql<{ sigmarailEditStrategy: Record<string, unknown> }>(
    page,
    `mutation Edit($tenantId: ID!, $irId: String!, $expectedHash: String!, $operations: GenericScalar!) {
       sigmarailEditStrategy(tenantId: $tenantId, irId: $irId, expectedHash: $expectedHash, operations: $operations)
     }`,
    { tenantId: tenant, irId, expectedHash: current.ir_content_hash, operations }
  );
  expect(data.sigmarailEditStrategy.ok, JSON.stringify(data.sigmarailEditStrategy)).toBe(true);
  return data.sigmarailEditStrategy;
}

/** Open one strategy in Studio's editor. */
export async function openStrategy(page: Page, irId: string, slot = 'universe'): Promise<void> {
  await page.goto(`/en/strategies/${encodeURIComponent(irId)}?slot=${slot}`);
  await expect(page.getByTestId('strategy-status')).toBeVisible();
}
