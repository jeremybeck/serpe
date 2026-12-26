// Local-only evidence capture. Start this checkout's preview on 3117 and
// e2e/serve_browse_api.py on 5056. Reference: exact 72479f3 Storybook on 6016.
import { chromium } from '@playwright/test';
import { mkdir, writeFile } from 'node:fs/promises';
import { resolve } from 'node:path';

const out=resolve(process.argv[2] || 'test-results/browse-proof');
await mkdir(out,{recursive:true});
const browser=await chromium.launch();
const results={timestamp:new Date().toISOString(), reference:'72479f3', viewports:[], errors:[]};
try {
  for(const [width,height] of [[390,844],[360,740],[430,932]]) {
    const page=await browser.newPage({viewport:{width,height}});
    await page.goto('http://127.0.0.1:6016/iframe.html?id=restyle--explorer-half&viewMode=story');
    await page.locator('.serpe12 .rs-map .maplibregl-canvas').waitFor();
    await page.waitForTimeout(4000);
    await page.screenshot({path:`${out}/prototype-${width}x${height}.png`});
    await page.close();
  }
  for(const [width,height] of [[390,844],[360,740],[430,932]]) {
    const page=await browser.newPage({viewport:{width,height},reducedMotion:'reduce'});
    page.on('pageerror',e=>results.errors.push(e.message));
    let lastResponse,apiCalls=0;
    await page.addInitScript(()=>{navigator.geolocation.getCurrentPosition=(_ok,fail)=>fail({code:1});});
    await page.route('**/api/**',async route=>{
      const url=new URL(route.request().url());
      const response=await route.fetch({url:`http://127.0.0.1:5056${url.pathname}${url.search}`});
      if(url.pathname==='/api/roads'){lastResponse=await response.json();apiCalls++;}
      await route.fulfill({response});
    });
    await page.goto('http://127.0.0.1:3117');
    await page.locator('.browse-shell[aria-busy=false]').waitFor();
    await page.locator('.maplibregl-canvas').waitFor();
    await page.waitForTimeout(4000);
    await page.screenshot({path:`${out}/delivered-${width}x${height}.png`});
    results.viewports.push({width,height,roads:Number(await page.locator('.browse-shell').getAttribute('data-road-count')),
      apiCount:lastResponse.count, apiCalls, basemapError:await page.getByText('Basemap unavailable. Roads are still shown.').count()});
    if(width===390) {
      const cdp=await page.context().newCDPSession(page);
      await cdp.send('Emulation.setCPUThrottlingRate',{rate:4});
      await page.mouse.move(195,300);await page.mouse.wheel(0,120);
      await page.waitForFunction(()=>document.querySelector('.browse-shell')?.dataset.zoom==='9',null,{timeout:10000});
      await page.waitForTimeout(4000);
      await page.evaluate(()=>{
        window.framesMs=[];window.framesActive=true;let previous;
        const frame=now=>{if(previous!==undefined)window.framesMs.push(now-previous);previous=now;if(window.framesActive)requestAnimationFrame(frame);};
        requestAnimationFrame(frame);
      });
      const callsBefore=apiCalls;
      await page.mouse.move(195,330);await page.mouse.down();
      for(let i=1;i<=60;i++){await page.mouse.move(195+i,330+i/3);await page.waitForTimeout(16);}
      await page.mouse.up();await page.waitForTimeout(3000);
      const frame=await page.evaluate(()=>{window.framesActive=false;const sorted=window.framesMs.slice().sort((a,b)=>a-b);
        return {frames:sorted.length,maxMs:Math.max(...sorted),p95Ms:sorted[Math.floor(sorted.length*.95)],over50:sorted.filter(x=>x>50).length,over200:sorted.filter(x=>x>200).length};});
      results.performance={...frame, throttle:4,zoom:Number(await page.locator('.browse-shell').getAttribute('data-zoom')),
        roads:Number(await page.locator('.browse-shell').getAttribute('data-road-count')), polylineLayers:lastResponse.roads.length*2,
        vertices:lastResponse.roads.reduce((sum,r)=>sum+r.geometry.coordinates.length,0),refreshCalls:apiCalls-callsBefore};
      await page.screenshot({path:`${out}/colorado-z9-4x.png`});
      await cdp.send('Emulation.setCPUThrottlingRate',{rate:1});
    }
    await page.close();
  }
  const linear=value=>{value/=255;return value<=.04045?value/12.92:((value+.055)/1.055)**2.4;};
  const luminance=.2126*linear(20)+.7152*linear(83)+.0722*linear(45);
  results.whiteOnAccentContrast=1.05/(luminance+.05);
  await writeFile(`${out}/metrics.json`,JSON.stringify(results,null,2));
  await writeFile(`${out}/comparison.html`,`<!doctype html><meta charset="utf-8"><title>F1 approved prototype comparison</title><style>body{font:16px system-ui;margin:24px;background:#eee}section{display:flex;gap:24px;margin-bottom:40px}img{max-width:44vw}figure{margin:0}</style><h1>Approved 72479f3 → F1 map foundation</h1><p>Compare brand, map palette, glass controls and type. The reference includes the later F2 road sheet and F5 search/filter controls. F1 supplies the map summary; device status chrome is reference-only.</p>${[[390,844],[360,740],[430,932]].map(([w,h])=>`<h2>${w} × ${h}</h2><section><figure><figcaption>Approved prototype</figcaption><img src="prototype-${w}x${h}.png"></figure><figure><figcaption>F1 · live Colorado API</figcaption><img src="delivered-${w}x${h}.png"></figure></section>`).join('')}`);
  console.log(JSON.stringify(results,null,2));
  if(results.errors.length || results.performance.over200 || results.viewports.some(v=>v.basemapError)) process.exitCode=1;
} finally {await browser.close();}
