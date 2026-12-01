import { defineConfig, devices } from '@playwright/test';

/**
 * End-to-end tests against the Docker stack in deploy/compose.e2e.yml
 * (docs/architecture/strategy-editing.md, section 7.4). Start it with
 * scripts/e2e-local.sh, which also runs these tests.
 */
export default defineConfig({
  testDir: './e2e',
  testMatch: '**/*.e2e.ts',
  outputDir: './e2e-results',
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? [['list'], ['html', { outputFolder: 'e2e-report', open: 'never' }]] : 'list',
  use: {
    baseURL: process.env.SIGMARAIL_E2E_URL ?? 'http://127.0.0.1:4310',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
});
