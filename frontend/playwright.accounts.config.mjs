import { defineConfig } from '@playwright/test';

// A04: accounts UI with a stubbed Google Identity Services script and a fake account API (e2e/accounts.spec.js).
// Two dev servers: one with a (fake) Client ID, one without, for the "no Client ID yet" state.
export const WITH_CLIENT = 'http://127.0.0.1:3150', WITHOUT_CLIENT = 'http://127.0.0.1:3151';
export default defineConfig({
  testDir: './e2e', testMatch: /accounts\.spec\.js/, workers: 1, reporter: 'list', forbidOnly: !!process.env.CI,
  use: { baseURL: WITH_CLIENT, trace: 'retain-on-failure', screenshot: 'only-on-failure' },
  projects: [
    { name: '390x844', use: { viewport: { width: 390, height: 844 } } },
    { name: '375x667', use: { viewport: { width: 375, height: 667 } } },
    { name: 'desktop', use: { viewport: { width: 1280, height: 900 } } },
  ],
  webServer: [
    { command: 'npm run dev -- --host 127.0.0.1 --port 3150', url: WITH_CLIENT, reuseExistingServer: false,
      env: { VITE_GOOGLE_CLIENT_ID: 'test-client.apps.googleusercontent.com', VITE_ACCOUNT_API_URL: '/api' } },
    { command: 'npm run dev -- --host 127.0.0.1 --port 3151', url: WITHOUT_CLIENT, reuseExistingServer: false,
      env: { VITE_GOOGLE_CLIENT_ID: '', VITE_ACCOUNT_API_URL: '/api' } },
  ],
});
