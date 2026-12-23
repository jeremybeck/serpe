import { test, expect } from '@playwright/test';

const coverage = { type:'FeatureCollection', available:true, features:[{ type:'Feature', properties:{name:'Colorado'},
  geometry:{type:'Polygon',coordinates:[[[-109,37],[-102,37],[-102,41],[-109,41],[-109,37]]]}}] };
const palette = ['#9aa0a6','#fad33d','#d9600b','#a01040','#3a0e60'];
const roads = [1,2,3,4,5].map(step => ({ id:`road-${step}`, title:`Step ${step}`, label_step:step, surface_class:step===5?'mostly_paved':'paved',
  geometry:{type:'LineString',coordinates:[[-105.52,39.89-step*.025],[-105.4,39.88-step*.025],[-105.28,39.89-step*.025]]} }));
const response = roads => ({roads,count:roads.length,truncated:false,suggestion:null});
async function setup(page, handler = route => route.fulfill({json:response(roads)})) {
  await page.addInitScript(() => {
    navigator.geolocation.getCurrentPosition = (_ok, fail) => fail({code:1});
    // Observe the actual Leaflet canvas paint, not just component data attributes.
    window.roadPaint = [];
    const stroke = CanvasRenderingContext2D.prototype.stroke;
    CanvasRenderingContext2D.prototype.stroke = function(...args) {
      window.roadPaint.push({ color:this.strokeStyle, opacity:this.globalAlpha, dash:this.getLineDash(), weight:this.lineWidth });
      return stroke.apply(this,args);
    };
  });
  await page.route('**/api/coverage', route => route.fulfill({json:coverage}));
  await page.route('**/api/roads?*', handler);
}

test('B1/B2: available API opens the map and paints fixed step colours; surface encodings and legend', async ({page}, info) => {
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  await setup(page, route => {
    const params=new URL(route.request().url()).searchParams;
    expect(params.get('min_len_mi')).toBe('5'); // A1's five-mile default, sent explicitly since F5's Length chip.
    const result = params.get('paved_only')==='0' ? [...roads,
      {...roads[2], id:'dirt',surface_class:'unpaved'}, {...roads[3],id:'unknown',surface_class:'unknown'}] : roads;
    return route.fulfill({json:response(result)});
  });
  await page.goto('/');
  const shell=page.getByRole('main',{name:'Serpe road map'});
  await expect(shell).toHaveAttribute('data-road-count','4');
  await expect(shell).toHaveAttribute('aria-busy','false');
  await expect(page.getByRole('button',{name:'Serpe',exact:true})).toBeVisible();
  await expect(page.locator('.leaflet-control-zoom')).toHaveCount(0);
  await expect(page.locator('.maplibregl-canvas')).toBeVisible();
  await expect.poll(()=>page.evaluate(()=>[...new Set(window.roadPaint.map(p=>p.color))])).toEqual(expect.arrayContaining(palette.slice(1)));
  expect(await page.evaluate(()=>window.roadPaint.some(p=>p.color==='#9aa0a6'))).toBe(false);
  await page.getByRole('button',{name:'Scale',exact:true}).click();
  await expect(page.getByRole('region',{name:'Twistiness scale'}).locator('.browse-step')).toHaveText(['1','2','3','4','5']);
  await page.getByRole('button',{name:'Scale',exact:true}).click();
  await page.getByRole('button',{name:'Paved ✓',exact:true}).click();
  await expect(shell).toHaveAttribute('data-road-count','6');
  await expect.poll(()=>page.evaluate(()=>window.roadPaint.some(p=>p.opacity===.45))).toBe(true);
  await expect.poll(()=>page.evaluate(()=>window.roadPaint.some(p=>p.dash.join(',')==='8,6'))).toBe(true);
  await expect(page.getByRole('link',{name:'OpenStreetMap',exact:true})).toBeVisible();
  await expect(page.getByText('Location unavailable. Showing Colorado Front Range.')).toBeVisible();
  const box=await page.getByRole('button',{name:'Locate me'}).boundingBox();expect(box.width).toBe(44);expect(box.height).toBe(44);
  await page.screenshot({path:info.outputPath('browse.png')});
  expect(errors).toEqual([]);
});

test('pan keeps painted roads during refresh; inline failure retries the current bounds', async ({page}) => {
  let calls=0, release;
  const delayed=new Promise(resolve=>{release=resolve;});
  await setup(page, async route => {
    calls++;
    if(calls===2){await delayed;return route.fulfill({status:500,json:{error:'test'}});}
    return route.fulfill({json:response(roads)});
  });
  await page.goto('/');
  const shell=page.getByRole('main',{name:'Serpe road map'});
  await expect(shell).toHaveAttribute('aria-busy','false');
  await page.mouse.move(195,340);await page.mouse.down();await page.mouse.move(275,420,{steps:8});await page.mouse.up();
  await expect.poll(()=>calls).toBe(2);
  await expect(shell).toHaveAttribute('data-road-count','4');
  await expect(shell).toHaveAttribute('aria-busy','true');
  release();await expect(page.getByRole('alert')).toContainText('Roads could not be refreshed');
  await page.getByRole('button',{name:'Retry',exact:true}).click();
  await expect.poll(()=>calls).toBe(3);await expect(page.getByRole('alert')).toHaveCount(0);
});

test('B4/S6: low-zoom sheet state (A2, no map banner); empty coverage state can fit the coverage outline', async ({page}) => {
  let empty=false;
  await setup(page,route=>{
    const zoom=Number(new URL(route.request().url()).searchParams.get('zoom'));
    const low=zoom<=7&&!empty;
    return route.fulfill({json:{...response(empty?[]:roads),truncated:low,count_exact:!low}});
  });
  await page.goto('/');await expect(page.locator('.browse-shell')).toHaveAttribute('aria-busy','false');
  await page.mouse.move(190,330);await page.mouse.wheel(0,650);
  await expect(page.getByRole('heading',{name:'Twistiest 4 in view'})).toBeVisible(); // step 1 hidden by Flowing+
  await expect(page.getByText('Zoom in to see more roads')).toHaveCount(0);
  empty=true;
  await page.mouse.wheel(0,-120);
  await expect(page.getByRole('heading',{name:'No roads in this view'})).toBeVisible();
  await page.getByRole('button',{name:'View coverage',exact:true}).click();
  await expect(page.locator('.browse-shell')).not.toHaveAttribute('data-zoom','10');
  await expect(page.locator('.browse-empty svg')).toBeVisible();
});

test('S6: locating outside coverage explains the empty map and returns to coverage',async({page})=>{
  await setup(page,route=>{
    const west=Number(new URL(route.request().url()).searchParams.get('bbox').split(',')[0]);
    return route.fulfill({json:response(west > -100 ? [] : roads)});
  });
  await page.goto('/');await expect(page.locator('.browse-shell')).toHaveAttribute('aria-busy','false');
  await page.evaluate(()=>{navigator.geolocation.getCurrentPosition=ok=>ok({coords:{latitude:41.88,longitude:-87.63}});});
  await page.getByRole('button',{name:'Locate me'}).click();
  await expect(page.getByRole('heading',{name:'Outside road coverage'})).toBeVisible();
  await expect(page.getByRole('button',{name:'Show all surfaces and steps',exact:true})).toHaveCount(0);
  await page.getByRole('button',{name:'View coverage',exact:true}).click();
  await expect(page.getByRole('heading',{name:'Outside road coverage'})).toHaveCount(0);
  await expect(page.locator('.browse-shell')).toHaveAttribute('data-road-count','4');
});

test('503 preserves the working Load Roads flow',async({page},info)=>{
  const errors=[];page.on('pageerror',error=>errors.push(error.message));
  await page.route('**/api/coverage',route=>route.fulfill({status:503,json:{error:'not_available'}}));
  await page.route('**/api/status',route=>route.fulfill({json:{loaded:false,postgis:{available:true}}}));
  await page.route('**/api/load-roads',async route=>{
    expect(route.request().postDataJSON()).toEqual({place:'Golden, CO, USA',min_len:5,min_speed:20,max_roads:1000});
    return route.fulfill({json:{roads:[{id:'legacy-road',road_name:'Lookout Mountain Road',length:7.6,complexity:75,center:[-105.3,39.7]}],place:'Golden, CO, USA',source:'postgis',bounds:[-105.6,39.55,-105.05,40.18]}});
  });
  await page.goto('/');await expect(page.getByText('Ready to Explore')).toBeVisible();
  await page.locator('.fixed.bottom-6 button').first().click();
  await page.getByRole('button',{name:'Load Roads',exact:true}).click();
  await expect(page.getByText('Ranked Roads',{exact:true})).toBeVisible();
  await expect(page.getByText('Lookout Mountain Road',{exact:true})).toBeVisible();
  await page.screenshot({path:info.outputPath('legacy-503.png')});expect(errors).toEqual([]);
});
