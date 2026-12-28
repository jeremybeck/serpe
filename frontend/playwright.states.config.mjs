import { defineConfig } from '@playwright/test';

// State filter (state-filter slice 02): e2e/states.spec.js with a stubbed API; the basemap is the real positron style.
export default defineConfig({
  testDir: './e2e', testMatch: /states\.spec\.js/, workers: 1, reporter: 'list', forbidOnly: !!process.env.CI,
  use: { baseURL: 'http://127.0.0.1:3152', trace: 'retain-on-failure', screenshot: 'only-on-failure' },
  projects: [
    { name: '390x844', use: { viewport: { width: 390, height: 844 } } },
    { name: '375x667', use: { viewport: { width: 375, height: 667 } } },
    { name: 'desktop', use: { viewport: { width: 1280, height: 900 } } },
  ],
  webServer: { command: 'npm run dev -- --host 127.0.0.1 --port 3152', url: 'http://127.0.0.1:3152', reuseExistingServer: false },
});
