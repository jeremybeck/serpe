// Port of the prototype's 1.4 occlusion check (72479f3 scripts/serpe14-check.mjs), run in the page.
// The readout and the Start/End pills must never overlap the painted road (12 px buffer, the road
// clipped to the actual SVG viewport) or the heading chevron. S18 adds: no road, chevron or pill under
// the phone's top row or the sheet. Shared by hero.spec.js and
// scripts/hero-occlusion-real.mjs.
export function occlusionInPage(coords) {
    const root = document.querySelector('.browse-shell'), map = window.__serpeMap, mapBox = map.getContainer().getBoundingClientRect();
    const box = e => { const r = e.getBoundingClientRect(); return { left: r.left, right: r.right, top: r.top, bottom: r.bottom }; };
    const readout = box(root.querySelector('.serpe-map-readout'));
    const clipRect = root.querySelector('[data-serpe-viewport] rect'), m = clipRect.getScreenCTM();
    const corner = new DOMPoint(Number(clipRect.getAttribute('x')), Number(clipRect.getAttribute('y'))).matrixTransform(m);
    const clip = { left: corner.x, top: corner.y, right: corner.x + Number(clipRect.getAttribute('width')), bottom: corner.y + Number(clipRect.getAttribute('height')) };
    const violations = [];
    if (root.querySelector('.leaflet-overlay-pane svg>g').getAttribute('clip-path') !== 'url(#serpe-road-viewport)') violations.push('no-road-clip');
    const points = coords.map(([lon, lat]) => { const p = map.latLngToContainerPoint([lat, lon]); return { x: p.x + mapBox.left, y: p.y + mapBox.top }; });
    const code = p => (p.x < clip.left ? 1 : 0) | (p.x > clip.right ? 2 : 0) | (p.y < clip.top ? 4 : 0) | (p.y > clip.bottom ? 8 : 0);
    function visible(first, second) { // Cohen–Sutherland against the real SVG viewport
      let a = { ...first }, b = { ...second };
      for (let tries = 0; tries < 10; tries++) {
        const ca = code(a), cb = code(b);
        if (!(ca | cb)) return [a, b]; if (ca & cb) return null;
        const c = ca || cb; let x, y;
        if (c & 8) { x = a.x + (b.x - a.x) * (clip.bottom - a.y) / (b.y - a.y); y = clip.bottom; }
        else if (c & 4) { x = a.x + (b.x - a.x) * (clip.top - a.y) / (b.y - a.y); y = clip.top; }
        else if (c & 2) { y = a.y + (b.y - a.y) * (clip.right - a.x) / (b.x - a.x); x = clip.right; }
        else { y = a.y + (b.y - a.y) * (clip.left - a.x) / (b.x - a.x); x = clip.left; }
        if (c === ca) a = { x, y }; else b = { x, y };
      }
      return null;
    }
    const segments = points.slice(1).map((b, i) => visible(points[i], b)).filter(Boolean);
    const overlaps = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
    function intersects(a, b, r) {
      const inside = p => p.x >= r.left && p.x <= r.right && p.y >= r.top && p.y <= r.bottom;
      if (inside(a) || inside(b)) return true;
      const cross = (p, q, t) => (q.x - p.x) * (t.y - p.y) - (q.y - p.y) * (t.x - p.x);
      const edges = [[{ x: r.left, y: r.top }, { x: r.right, y: r.top }], [{ x: r.right, y: r.top }, { x: r.right, y: r.bottom }],
        [{ x: r.right, y: r.bottom }, { x: r.left, y: r.bottom }], [{ x: r.left, y: r.bottom }, { x: r.left, y: r.top }]];
      return edges.some(([c, d]) => cross(a, b, c) * cross(a, b, d) <= 0 && cross(c, d, a) * cross(c, d, b) <= 0
        && !(Math.max(a.x, b.x) < Math.min(c.x, d.x) || Math.min(a.x, b.x) > Math.max(c.x, d.x) || Math.max(a.y, b.y) < Math.min(c.y, d.y) || Math.min(a.y, b.y) > Math.max(c.y, d.y)));
    }
    const hitsRoad = r => segments.some(([a, b]) => intersects(a, b, { left: r.left - 12, right: r.right + 12, top: r.top - 12, bottom: r.bottom + 12 }));
    const marker = root.querySelector('.serpe-heading-marker'), markerVisible = getComputedStyle(marker).display !== 'none', chevron = markerVisible ? box(marker) : null;
    const pills = [...root.querySelectorAll('.serpe-end-pill')].map(e => ({ text: e.textContent, rect: box(e), fallback: e.dataset.fallback || '', yielding: e.dataset.yielding === 'true' }));
    if (hitsRoad(readout)) violations.push('readout-road');
    if (chevron && overlaps(readout, chevron)) violations.push('readout-chevron');
    for (const p of pills.filter(p => !p.yielding)) { // a yielding last-resort pill is invisible while the chevron passes
      // v1 polish: a last-resort pill (data-fallback="overlap") may overlap the road casing.
      if (hitsRoad(p.rect) && p.fallback !== 'overlap') violations.push(`${p.text}-road`);
      if (chevron && overlaps(p.rect, chevron)) violations.push(`${p.text}-chevron`);
      if (overlaps(readout, p.rect)) violations.push(`readout-${p.text}`);
    }
    // S18: with a road open on a phone, the top row (Back · readout · Whole road) replaces the capsule
    // and the road is clipped 18 px under it. Nothing may sit under the top row or the sheet.
    const row = root.querySelector('.serpe-top-row');
    if (row) {
      const top = box(row), sheet = root.querySelector('.browse-sheet').getBoundingClientRect().top;
      if (Math.abs(clip.top - (top.bottom + 18)) > 1.1) violations.push('wrong-road-viewport');
      if (clip.bottom > sheet + 0.5) violations.push('road-under-sheet');
      if (chevron && (overlaps(chevron, top) || chevron.bottom > sheet)) violations.push('chevron-under-chrome');
      for (const p of pills) if (overlaps(p.rect, top) || p.rect.bottom > sheet) violations.push(`${p.text}-under-chrome`);
    } else {
      const capsule = root.querySelector('.browse-capsule').getBoundingClientRect();
      if (Math.abs(clip.top - (capsule.bottom + 56)) > 1.1) violations.push('wrong-road-viewport');
    }
    return { mode: root.dataset.mapMode, distance: Number(root.querySelector('[role=slider]').getAttribute('aria-valuenow')),
      readoutTop: readout.top, markerVisible, pills: pills.length, fallbackPills: pills.filter(p => p.fallback).length, overlapPills: pills.filter(p => p.fallback === 'overlap').length, violations };
}
