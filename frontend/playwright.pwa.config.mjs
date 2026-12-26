import { defineConfig } from '@playwright/test';
// F6: production builds served by the spec's own static server (see e2e/pwa.spec.js).
export default defineConfig({
  testDir:'./e2e',testMatch:'pwa.spec.js',workers:1,reporter:'list',forbidOnly:!!process.env.CI,timeout:60000,
  use:{trace:'retain-on-failure',screenshot:'only-on-failure',viewport:{width:390,height:844}},
  projects:[{name:'chromium-390x844'}],
});
