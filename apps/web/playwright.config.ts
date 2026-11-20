/**
 * Screen tests: the real app in a real browser, against the real API and every worker pool.
 *
 * Both servers are started here on ports of their own, so the tests never touch the dev
 * servers or their data — see `e2e/serve.sh` for why the API cannot spend money. Postgres must
 * be up (`make up`); everything else this starts and stops.
 */
import { defineConfig, devices } from '@playwright/test'

const API_PORT = 8001
const WEB_PORT = 5174

export default defineConfig({
  testDir: './e2e',
  globalSetup: './e2e/setup.ts',
  //: One project's preparing is a job; a slow first one should not read as a broken screen.
  timeout: 60_000,
  expect: { timeout: 15_000 },
  //: Each test signs up its own account, so they can run side by side.
  fullyParallel: true,
  reporter: [['list']],
  use: {
    baseURL: `http://127.0.0.1:${WEB_PORT}`,
    trace: 'retain-on-failure',
  },
  projects: [{ name: 'chromium', use: { ...devices['Desktop Chrome'] } }],
  webServer: [
    {
      command: './e2e/serve.sh',
      url: `http://127.0.0.1:${API_PORT}/openapi.json`,
      env: { E2E_API_PORT: String(API_PORT) },
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: `pnpm exec vite --host 127.0.0.1 --port ${WEB_PORT} --strictPort`,
      url: `http://127.0.0.1:${WEB_PORT}`,
      env: { VITE_API_BASE_URL: `http://127.0.0.1:${API_PORT}` },
      reuseExistingServer: false,
      timeout: 120_000,
    },
  ],
})
