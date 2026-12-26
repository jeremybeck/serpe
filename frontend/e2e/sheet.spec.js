import { test,expect } from '@playwright/test';
import {writeFileSync} from 'node:fs';
const coverage={available:true,type:'FeatureCollection',features:[{type:'Feature',properties:{name:'Colorado'},geometry:{type:'Polygon',coordinates:[[[-109,37],[-102,37],[-102,41],[-109,41],[-109,37]]]}}]};
const colors=['#9aa0a6','#fad33d','#d9600b','#a01040','#3a0e60'];
const roads=Array.from({length:18},(_,i)=>({id:`r${i}`,title:`Road ${String(i).padStart(2,'0')}`,ref:`CO ${i+1}`,label_step:2+i%4,
  peak_density:100+i*100,length_mi:30-i,estimated_drive_time_min:60-i,surface_class:'paved',
  geometry:{type:'LineString',coordinates:[[-105.5,39.85-i*.008],[-105.4,39.84-i*.008],[-105.3,39.85-i*.008]]}}));
roads[17].ref='US 160;US 550;CO 145';
async function setup(page,handler,location='denied'){
  await page.addInitScript(mode=>{
    navigator.geolocation.getCurrentPosition=(ok,fail)=>{window.pendingLocation=ok;if(mode==='near')ok({coords:{latitude:39.83,longitude:-105.4}});else if(mode==='denied')fail({code:1});};
    window.painted=[];const stroke=CanvasRenderingContext2D.prototype.stroke;
    CanvasRenderingContext2D.prototype.stroke=function(...args){window.painted.push(this.strokeStyle);return stroke.apply(this,args);};
  },location);
  await page.route('**/api/coverage',route=>route.fulfill({json:coverage}));
  await page.route('**/api/roads?*',handler|| (route=>{const sort=new URL(route.request().url()).searchParams.get('sort');const ordered=[...roads].sort((a,b)=>sort==='longest'?b.length_mi-a.length_mi:b.peak_density-a.peak_density);return route.fulfill({json:{roads:ordered,count:roads.length,truncated:false}});}));
}
async function ready(page){await page.goto('/');await expect(page.locator('.browse-shell')).toHaveAttribute('aria-busy','false');}
async function resize(page,key){await page.getByRole('button',{name:'Resize road sheet',exact:true}).focus();await page.keyboard.press(key);await page.waitForTimeout(400);}
async function pan(page){await page.locator('.leaflet-container').focus();await page.keyboard.press('ArrowRight');}

test('B2 rows use actual map steps/colours,72px rows,40px tiles,metadata and sorting',async({page},info)=>{
  await setup(page);await ready(page);
  await expect(page.getByRole('heading',{name:'18 roads in view'})).toBeVisible();
  const rows=page.locator('.browse-road-row');await expect(rows).toHaveCount(18);
  const first=rows.first();await expect(first).toHaveAttribute('data-road-id','r17');
  expect((await first.boundingBox()).height).toBe(72);
  expect((await first.locator('.browse-step').boundingBox()).width).toBe(40);
  await expect(first.locator('.browse-row-main small')).toHaveText('US 160;US 550;CO 145 · 13.0 mi · ~43 min');
  const meta=await first.locator('.browse-row-main small').boundingBox(),time=await first.locator('.browse-row-main small span').last().boundingBox();
  expect(time.x+time.width).toBeLessThanOrEqual(meta.x+meta.width+1);
  for(const step of [2,3,4,5]){
    const row=page.locator(`.browse-road-row[data-step="${step}"]`).first();
    expect(await row.locator('.browse-step').innerText()).toBe(String(step));
    const hex=await row.locator('.browse-step').evaluate(el=>{const m=getComputedStyle(el).backgroundColor.match(/\d+/g);return '#'+m.slice(0,3).map(n=>Number(n).toString(16).padStart(2,'0')).join('');});
    expect(hex).toBe(colors[step-1]);
    await expect.poll(()=>page.evaluate(color=>window.painted.includes(color),hex)).toBe(true);
  }
  await page.getByRole('button',{name:'Sort roads',exact:true}).click();
  await page.getByRole('radio',{name:'Longest',exact:true}).check();await page.getByRole('button',{name:'Apply sort',exact:true}).click();
  await expect(rows.first()).toHaveAttribute('data-road-id','r0');
  if(info.project.name==='desktop')expect((await page.getByRole('complementary',{name:'Road list'}).boundingBox()).width).toBe(400);
  await page.screenshot({path:info.outputPath('list-half.png')});
});

test('B3 peek/half follow the map; full freezes requests/results until collapse',async({page},info)=>{
  test.skip(info.project.name==='desktop','Rail always follows the map');let calls=0;
  await setup(page,route=>{calls++;const subset=roads.slice(0,Math.max(1,19-calls));return route.fulfill({json:{roads:subset,count:subset.length,truncated:false}});});await ready(page);
  const shell=page.locator('.browse-shell');await expect(shell).toHaveAttribute('data-road-count','18');
  await resize(page,'ArrowDown');await expect(shell).toHaveAttribute('data-detent','peek');
  await expect(page.getByRole('heading',{name:'18 roads in view'})).toBeVisible();
  await expect(page.getByRole('button',{name:'Sort roads',exact:true})).toBeVisible();
  await pan(page);await expect(shell).toHaveAttribute('data-road-count','17');
  await resize(page,'ArrowUp');await expect(shell).toHaveAttribute('data-detent','half');
  await resize(page,'ArrowUp');await expect(shell).toHaveAttribute('data-detent','full');const paused=calls;
  await pan(page);await page.waitForTimeout(650);expect(calls).toBe(paused);
  await expect(shell).toHaveAttribute('data-road-count','17');
  await page.screenshot({path:info.outputPath('list-full.png')});
  await resize(page,'ArrowDown');await expect.poll(()=>calls).toBe(paused+1);
});

test('only the grabber resizes; list content scrolls without changing detent',async({page},info)=>{
  test.skip(info.project.name==='desktop','Static rail');await setup(page);await ready(page);
  const body=page.locator('.browse-sheet-scroll');
  await body.evaluate(el=>el.scrollTop=150);await expect.poll(()=>body.evaluate(el=>el.scrollTop)).toBeGreaterThan(100);
  await expect(page.locator('.browse-shell')).toHaveAttribute('data-detent','half');
  await page.getByRole('button',{name:'Resize road sheet',exact:true}).click();await expect(page.locator('.browse-shell')).toHaveAttribute('data-detent','full');
  await resize(page,'ArrowDown');await resize(page,'ArrowDown');
  await expect(page.getByRole('heading',{name:'18 roads in view'})).toBeVisible();
  await expect(page.getByRole('button',{name:'Sort roads',exact:true})).toBeVisible();
});

test('location copy tracks the viewport after a successful locate',async({page})=>{
  await setup(page,undefined,'near');await ready(page);
  await expect(page.getByText('Showing roads near you.',{exact:true})).toBeVisible();
  await pan(page);await expect(page.getByText('Showing roads in this area.',{exact:true})).toBeVisible();
});

test('ignored permission prompt times out and ignores a late location callback',async({page},info)=>{
  test.skip(info.project.name!=='390x844','One deterministic timeout path suffices');
  await setup(page,undefined,'pending');await ready(page);
  await expect(page.getByText('Finding your location…',{exact:true})).toBeVisible();
  await expect(page.getByText('Location unavailable. Showing Colorado Front Range.',{exact:true})).toBeVisible({timeout:10000});
  await page.evaluate(()=>window.pendingLocation({coords:{latitude:41.88,longitude:-87.63}}));
  await expect(page.getByText('Location unavailable. Showing Colorado Front Range.',{exact:true})).toBeVisible();
});

test('touch drag tracks the finger; list touch scroll never resizes the sheet',async({page},info)=>{
  test.skip(!['iphone','pixel'].includes(info.project.name),'Touch profiles only');await setup(page);await ready(page);await page.waitForTimeout(400);
  const popup=page.locator('.browse-sheet'),handle=await page.getByRole('button',{name:'Resize road sheet',exact:true}).boundingBox();
  const initial=await popup.boundingBox(),client=await page.context().newCDPSession(page),x=handle.x+handle.width/2,y=handle.y+15,samples=[];
  await client.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x,y}]});
  for(let i=1;i<=12;i++){
    const delta=i*12,start=await page.evaluate(()=>performance.now());
    await client.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x,y:y-delta}]});
    await page.evaluate(()=>new Promise(requestAnimationFrame));
    const current=await popup.boundingBox(),elapsed=await page.evaluate(()=>performance.now());
    samples.push({delta,top:current.y,lagPx:current.y-(initial.y-delta),dispatchToSampleMs:elapsed-start});
  }
  await client.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
  const lag=samples.slice(2).map(s=>s.lagPx),maxLag=Math.max(...samples.map(s=>Math.abs(s.lagPx))),residual=Math.max(...lag)-Math.min(...lag);
  writeFileSync(info.outputPath('touch-drag.json'),JSON.stringify({device:info.project.name,engine:'Chromium touch emulation; physical owner check pending',samples,maxLagPx:maxLag,postPickupResidualPx:residual},null,2));
  expect(maxLag).toBeLessThanOrEqual(28);expect(residual).toBeLessThan(3);
  const grabber=page.getByRole('button',{name:'Resize road sheet',exact:true});
  await grabber.focus();await page.keyboard.press('ArrowDown');await page.waitForTimeout(400);
  if(await page.locator('.browse-shell').getAttribute('data-detent')==='peek'){await page.keyboard.press('ArrowUp');await page.waitForTimeout(400);}
  const top=(await popup.boundingBox()).y,body=page.locator('.browse-sheet-scroll');
  const contentY=top+180;
  await client.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x,y:contentY}]});
  for(let i=1;i<=10;i++){await client.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x,y:contentY-i*9}]});await page.evaluate(()=>new Promise(requestAnimationFrame));}
  await client.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
  await expect(page.locator('.browse-shell')).toHaveAttribute('data-detent','half');
  expect(Math.abs((await popup.boundingBox()).y-top)).toBeLessThan(1);
  await expect.poll(()=>body.evaluate(el=>el.scrollTop)).toBeGreaterThan(20);
});

test('landscape rollout retains the original legacy viewport and gives the new shell safe insets',async({page},info)=>{
  test.skip(info.project.name!=='390x844','One explicit notched landscape case');
  await page.setViewportSize({width:844,height:390});
  const cdp=await page.context().newCDPSession(page);
  await cdp.send('Emulation.setSafeAreaInsetsOverride',{insets:{top:0,left:47,right:47,bottom:21}});
  await page.route('**/api/coverage',route=>route.fulfill({status:503,json:{error:'not_available'}}));
  await page.route('**/api/status',route=>route.fulfill({json:{loaded:false,postgis:{available:true}}}));
  await page.goto('/');await expect(page.getByText('Ready to Explore')).toBeVisible();
  await expect.poll(()=>page.getByText('Ready to Explore').evaluate(el=>Number(getComputedStyle(el).opacity))).toBeGreaterThan(.99);
  await expect(page.getByText('Ready to Explore')).toBeInViewport();
  expect(await page.locator('meta[name=viewport]').getAttribute('content')).not.toContain('viewport-fit=cover');
  await page.screenshot({path:info.outputPath('legacy-landscape.png')});
  await page.unroute('**/api/coverage');await setup(page);await ready(page);
  expect(await page.locator('meta[name=viewport]').getAttribute('content')).toContain('viewport-fit=cover');
  const mark=await page.getByRole('button',{name:'Serpe',exact:true}).boundingBox();expect(mark.x).toBeGreaterThanOrEqual(47);
  const rail=await page.getByRole('complementary',{name:'Road list'}).boundingBox();expect(rail.x).toBeGreaterThanOrEqual(47);
  expect((await page.locator('.browse-tools').boundingBox()).x+(await page.locator('.browse-tools').boundingBox()).width).toBeLessThanOrEqual(844-47);
  await page.screenshot({path:info.outputPath('browse-landscape.png')});
});

for(const inset of [0,34])test(`QA D1 peek hit targets and touch drag with ${inset}px bottom inset`,async({page},info)=>{
  test.skip(info.project.name==='desktop','Rail has no peek');
  const cdp=await page.context().newCDPSession(page);
  await cdp.send('Emulation.setTouchEmulationEnabled',{enabled:true});
  await cdp.send('Emulation.setSafeAreaInsetsOverride',{insets:{top:47,left:0,right:0,bottom:inset}});
  await setup(page);await ready(page);await resize(page,'ArrowDown');
  const popup=await page.locator('.browse-sheet').boundingBox(),height=page.viewportSize().height;
  expect(height-popup.y).toBeCloseTo(64+inset,0);
  const heading=await page.getByRole('heading',{name:'18 roads in view'}).boundingBox();expect(heading.y+heading.height).toBeLessThanOrEqual(height-inset+1);
  const sort=page.getByRole('button',{name:'Sort roads',exact:true});
  expect(await sort.evaluate(el=>{const r=el.getBoundingClientRect();return [r.x+10,r.x+r.width/2,r.right-10].every(x=>el.contains(document.elementFromPoint(x,r.y+r.height/2)));})).toBe(true);
  await sort.click({timeout:1500});await expect(page.getByRole('button',{name:'Apply sort',exact:true})).toBeVisible();await page.getByRole('button',{name:'Cancel',exact:true}).click();await page.waitForTimeout(400);
  const grab=page.getByRole('button',{name:'Resize road sheet',exact:true}),r=await grab.boundingBox(),x=r.x+r.width/2,y=r.y+14;
  expect(await page.evaluate(([x,y])=>!!document.elementFromPoint(x,y)?.closest('.browse-grabber'),[x,y])).toBe(true);
  await page.screenshot({path:info.outputPath(`peek-inset-${inset}.png`)});
  await cdp.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x,y}]});
  for(let i=1;i<=15;i++){await cdp.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x,y:y-i*20}]});await page.evaluate(()=>new Promise(requestAnimationFrame));}
  await cdp.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]});
  await expect(page.locator('.browse-shell')).not.toHaveAttribute('data-detent','peek');
  await resize(page,'ArrowUp');await expect(page.locator('.browse-shell')).toHaveAttribute('data-detent','full');
  const footer=await page.locator('.browse-sheet-attribution').boundingBox(),scroll=await page.locator('.browse-sheet-scroll').boundingBox();
  expect(scroll.y+scroll.height).toBeLessThanOrEqual(footer.y+1);
});

test('QA D2 count and global sorting honor a truncated API result, including a full-sheet sort',async({page},info)=>{
  const requests=[],longest={...roads[0],id:'missing-longest',title:'Missing longest road',length_mi:35.2};
  await setup(page,route=>{const params=new URL(route.request().url()).searchParams,sort=params.get('sort')||'twistiest';requests.push({sort,bbox:params.get('bbox')});const subset=sort==='longest'?[longest,roads[0]]:[roads[17],roads[16]];return route.fulfill({json:{roads:subset,count:158,truncated:true}});});
  await ready(page);
  await expect.soft(page.getByRole('heading',{name:'158 roads in view'})).toBeVisible();
  await page.getByRole('button',{name:'Sort roads',exact:true}).click();await page.getByRole('radio',{name:'Longest',exact:true}).check();await page.getByRole('button',{name:'Apply sort',exact:true}).click();
  await expect(page.locator('.browse-road-row').first()).toHaveAttribute('data-road-id','missing-longest');
  await expect(page.getByText('Showing 2 of 158 roads',{exact:true})).toBeVisible();
  expect(requests.at(-1).sort).toBe('longest');
  if(info.project.name!=='desktop'){
    await resize(page,'ArrowUp');const accepted=requests.at(-1),before=requests.length;
    await pan(page);await page.waitForTimeout(650);expect(requests.length).toBe(before);
    await page.getByRole('button',{name:'Sort roads',exact:true}).click();await page.getByRole('radio',{name:'Twistiest',exact:true}).check();await page.getByRole('button',{name:'Apply sort',exact:true}).click();
    await expect(page.locator('.browse-road-row').first()).toHaveAttribute('data-road-id','r17');
    expect(requests.at(-1)).toEqual({...accepted,sort:'twistiest'});
  }
});

// A2 (Designer ruling 2026-12-22, README §0): low-zoom count wording and minZoom 4.
async function zoomTo(page,target){
  await page.locator('.leaflet-container').focus();
  for(let i=0;i<12;i++){
    const zoom=Number(await page.locator('.browse-shell').getAttribute('data-zoom'));
    if(zoom===target)break;
    await page.keyboard.press(zoom>target?'Minus':'Equal');await page.waitForTimeout(350);
  }
  await expect(page.locator('.browse-shell')).toHaveAttribute('data-zoom',String(target));
  await expect(page.locator('.browse-shell')).toHaveAttribute('aria-busy','false');
}
function lowZoomHandler(requests,{lowCount=3,exactLow=false}={}){
  return route=>{
    const params=new URL(route.request().url()).searchParams,zoom=Number(params.get('zoom')),sort=params.get('sort')||'twistiest';
    requests.push({zoom,sort});
    if(zoom<=7){
      const top=roads.slice(-lowCount).sort((a,b)=>sort==='longest'?b.length_mi-a.length_mi:b.peak_density-a.peak_density);
      return route.fulfill({json:{roads:top,count:top.length,count_exact:exactLow,truncated:!exactLow}});
    }
    return route.fulfill({json:{roads:roads.slice(0,2),count:158,count_exact:true,truncated:true}});
  };
}
const shot=async(page,info,name)=>{if(info.project.name==='390x844')await page.screenshot({path:info.outputPath(`${name}.png`)});};

test('A2 low zoom: "Twistiest n in view", muted footer row, sort re-orders the same roads; z>=8 unchanged',async({page},info)=>{
  const requests=[];await setup(page,lowZoomHandler(requests));await ready(page);
  await zoomTo(page,7);
  await expect(page.getByRole('heading',{name:'Twistiest 3 in view'})).toBeVisible();
  await expect(page.getByText(/Showing \d+ of/)).toHaveCount(0);
  await expect(page.locator('.browse-sheet-heading h1')).not.toHaveText(/\+|~|\d{3,}/);
  const footer=page.locator('.browse-road-list > li').last();
  await expect(footer).toHaveText('Zoom in to see every road');await expect(footer).toHaveAttribute('aria-disabled','true');
  await expect(footer).not.toHaveAttribute('data-road-id',/.*/);
  await shot(page,info,'a2-low-zoom-half');
  const twistiest=await page.locator('.browse-road-row[data-road-id]').evaluateAll(rows=>rows.map(r=>r.dataset.roadId));
  await page.getByRole('button',{name:'Sort roads',exact:true}).click();await page.getByRole('radio',{name:'Longest',exact:true}).check();await page.getByRole('button',{name:'Apply sort',exact:true}).click();
  await expect(page.locator('.browse-road-row[data-road-id]').first()).toHaveAttribute('data-road-id','r15');
  await expect(page.getByRole('heading',{name:'Twistiest 3 in view'})).toBeVisible();
  const longest=await page.locator('.browse-road-row[data-road-id]').evaluateAll(rows=>rows.map(r=>r.dataset.roadId));
  expect(new Set(longest)).toEqual(new Set(twistiest));expect(longest).not.toEqual(twistiest);
  expect(requests.at(-1)).toEqual({zoom:7,sort:'longest'});
  if(info.project.name!=='desktop'){
    await resize(page,'ArrowDown');await expect(page.locator('.browse-shell')).toHaveAttribute('data-detent','peek');
    await expect(page.getByRole('heading',{name:'Twistiest 3 in view'})).toBeVisible();
    await expect(page.locator('.browse-sheet-scroll')).toBeHidden();
    await shot(page,info,'a2-low-zoom-peek');
    await resize(page,'ArrowUp');await resize(page,'ArrowUp');await expect(page.locator('.browse-shell')).toHaveAttribute('data-detent','full');
    await expect(footer).toBeVisible();await shot(page,info,'a2-low-zoom-full');
    await resize(page,'ArrowDown');
  }
  await zoomTo(page,8);
  await expect(page.getByRole('heading',{name:'158 roads in view'})).toBeVisible();
  await expect(page.getByText('Showing 2 of 158 roads',{exact:true})).toBeVisible();
  await expect(page.getByText('Zoom in to see every road')).toHaveCount(0);
  await shot(page,info,'a2-z8-exact');
});

test('A2 low zoom that is not truncated keeps the exact count and no footer; singular road',async({page},info)=>{
  const requests=[];await setup(page,lowZoomHandler(requests,{lowCount:2,exactLow:true}));await ready(page);
  await zoomTo(page,6);
  await expect(page.getByRole('heading',{name:'2 roads in view'})).toBeVisible();
  await expect(page.getByText('Zoom in to see every road')).toHaveCount(0);
  await shot(page,info,'a2-low-zoom-exact');
  await page.unroute('**/api/roads?*');await page.route('**/api/roads?*',lowZoomHandler(requests,{lowCount:1,exactLow:true}));
  await zoomTo(page,5);
  await expect(page.getByRole('heading',{name:'1 road in view'})).toBeVisible();
});

test('A2 minZoom is 4: zooming out stops at z4 and the first-run view is unchanged',async({page})=>{
  const requests=[];await setup(page,lowZoomHandler(requests));await ready(page);
  await expect(page.locator('.browse-shell')).toHaveAttribute('data-zoom','10');
  await page.locator('.leaflet-container').focus();
  for(let i=0;i<9;i++){await page.keyboard.press('Minus');await page.waitForTimeout(250);}
  await expect(page.locator('.browse-shell')).toHaveAttribute('data-zoom','4');
  await expect(page.locator('.browse-shell')).toHaveAttribute('aria-busy','false');
  await expect.poll(()=>requests.at(-1)?.zoom).toBe(4);
  expect(Math.min(...requests.map(r=>r.zoom))).toBe(4);
});
