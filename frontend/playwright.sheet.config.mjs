import { defineConfig,devices } from '@playwright/test';
export default defineConfig({
  testDir:'./e2e',testMatch:'sheet.spec.js',workers:1,reporter:'list',
  use:{baseURL:'http://127.0.0.1:3117',trace:'retain-on-failure',screenshot:'only-on-failure'},
  projects:[
    {name:'390x844',use:{viewport:{width:390,height:844}}},
    {name:'360x740',use:{viewport:{width:360,height:740}}},
    {name:'430x932',use:{viewport:{width:430,height:932}}},
    {name:'desktop',use:{viewport:{width:1280,height:900}}},
    // CDP delivers trusted touch moves; physical Safari remains an owner check.
    {name:'iphone',use:{...devices['iPhone 13'],browserName:'chromium'}},
    {name:'pixel',use:{...devices['Pixel 7']}},
  ],
  webServer:{command:'npm run dev -- --host 127.0.0.1 --port 3117',url:'http://127.0.0.1:3117',reuseExistingServer:false},
});
