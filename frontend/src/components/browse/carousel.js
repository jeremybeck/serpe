// F4b: the road-detail card carousel, ported from the approved prototype (72479f3
// src/serpe15-carousel.js, SERPE15.md). It tracks finger, mouse, pen and trackpad 1:1.
// Offsets are written straight to the track's CSS variable on the animation clock,
// so React re-renders never batch or lag the drag.
import { useEffect, useLayoutEffect, useRef } from 'react';

export const COMMIT_FRACTION = 0.25;   // commit when the drag passes 25% of a card
export const FLICK_VELOCITY = 0.45;    // ...or the release is faster than this (px/ms)
export const RUBBER_BAND = 0.35;       // resistance past the first/last road
const AXIS_LOCK_PX = 8;
const AXIS_RATIO = 1.4;
const SPRING_OMEGA = 0.03;             // per ms; critically damped, settles in ~300 ms
const WHEEL_IDLE_MS = 120;

export function settleTarget(dx, velocity, pitch, canPrev, canNext) {
  const commit = Math.abs(dx) > pitch * COMMIT_FRACTION || Math.abs(velocity) > FLICK_VELOCITY;
  if (!commit) return 0;
  const direction = Math.abs(dx) > 2 ? Math.sign(dx) : Math.sign(velocity);
  if (direction < 0 && canNext) return -pitch;
  if (direction > 0 && canPrev) return pitch;
  return 0;
}

export function bandOffset(dx, canPrev, canNext) {
  if ((dx > 0 && !canPrev) || (dx < 0 && !canNext)) return dx * RUBBER_BAND;
  return dx;
}

// Critically damped spring from x0 (with initial velocity v0, px/ms) to target.
export function springAt(x0, v0, target, t) {
  const w = SPRING_OMEGA, d = x0 - target;
  return target + (d + (v0 + w * d) * t) * Math.exp(-w * t);
}

export function useCardCarousel({ trackRef, carouselRef, canPrev, canNext, reduced, onCommit, resetKey }) {
  const state = useRef({ offset: 0, drag: null, anim: 0, wheel: null, wheelTimer: 0, settling: false });
  const opts = useRef({});
  opts.current = { canPrev, canNext, reduced, onCommit };

  function write(x) {
    state.current.offset = x;
    const track = trackRef.current;
    if (track) { track.style.setProperty('--browse-swipe', x + 'px'); track.dataset.offset = String(Math.round(x)); }
  }
  function pitch() {
    const card = trackRef.current?.querySelector('.browse-card-current');
    if (!card) return 320;
    const gap = parseFloat(getComputedStyle(trackRef.current).columnGap || getComputedStyle(trackRef.current).gap) || 8;
    return card.getBoundingClientRect().width + gap;
  }
  function stop() { cancelAnimationFrame(state.current.anim); state.current.anim = 0; }
  function finish(target) {
    state.current.settling = false;
    if (trackRef.current) trackRef.current.dataset.settling = 'false';
    if (target === 0) { write(0); return; }
    // Keep the neighbour centred until React renders the new current card;
    // the layout effect below resets the offset before that frame paints.
    state.current.pendingReset = true;
    opts.current.onCommit(target < 0 ? 1 : -1);
  }
  function animateTo(target, velocity = 0) {
    stop();
    const from = state.current.offset;
    if (opts.current.reduced) { // no spring: commit immediately, CSS crossfades the new card
      if (target !== 0 && trackRef.current) trackRef.current.dataset.fade = String(Date.now());
      finish(target);
      return;
    }
    state.current.settling = true;
    if (trackRef.current) trackRef.current.dataset.settling = 'true';
    const start = performance.now();
    const step = now => {
      const t = now - start, x = springAt(from, velocity, target, t);
      if (Math.abs(x - target) < 0.5 && t > 60) { write(target); state.current.anim = 0; finish(target); return; }
      write(x);
      state.current.anim = requestAnimationFrame(step);
    };
    state.current.anim = requestAnimationFrame(step);
  }
  function settle(velocity) {
    const { canPrev: p, canNext: n } = opts.current;
    animateTo(settleTarget(state.current.offset, velocity, pitch(), p, n), velocity);
  }

  // Pointer: mouse, pen and touch share one path.
  function onPointerDown(e) {
    if (e.button !== undefined && e.button !== 0) return;
    if (e.target.closest('button,a,input,summary,[data-ribbon]')) return;
    stop();
    const base = state.current.offset;
    state.current.drag = { id: e.pointerId, x0: e.clientX, y0: e.clientY, base, axis: null, samples: [{ x: e.clientX, t: e.timeStamp }] };
  }
  function onPointerMove(e) {
    const drag = state.current.drag;
    if (!drag || drag.id !== e.pointerId) return;
    const dx = e.clientX - drag.x0, dy = e.clientY - drag.y0;
    if (!drag.axis) {
      if (Math.abs(dx) < AXIS_LOCK_PX && Math.abs(dy) < AXIS_LOCK_PX) return;
      drag.axis = Math.abs(dx) > Math.abs(dy) * AXIS_RATIO ? 'x' : 'y';
      if (drag.axis === 'y') { state.current.drag = null; return; } // let the sheet body scroll
      try { e.currentTarget.setPointerCapture(e.pointerId); } catch { /* pointer already released */ }
      carouselRef.current.dataset.dragging = 'true';
    }
    e.preventDefault();
    drag.samples.push({ x: e.clientX, t: e.timeStamp });
    if (drag.samples.length > 6) drag.samples.shift();
    const { canPrev: p, canNext: n } = opts.current;
    write(bandOffset(drag.base + dx, p, n));
  }
  function velocityOf(drag) {
    const s = drag.samples, a = s[0], b = s[s.length - 1];
    const dt = b.t - a.t;
    return dt > 0 && dt < 200 ? (b.x - a.x) / dt : 0;
  }
  function onPointerUp(e) {
    const drag = state.current.drag;
    if (!drag || drag.id !== e.pointerId) return;
    state.current.drag = null;
    if (carouselRef.current) carouselRef.current.dataset.dragging = 'false';
    if (drag.axis !== 'x') return;
    settle(velocityOf(drag));
  }
  function onPointerCancel() {
    state.current.drag = null;
    if (carouselRef.current) carouselRef.current.dataset.dragging = 'false';
    animateTo(0);
  }

  // Trackpad: horizontal wheel drives the same offset; settle after it goes quiet.
  useEffect(() => {
    const el = carouselRef.current;
    if (!el) return undefined;
    function onWheel(e) {
      if (Math.abs(e.deltaX) <= Math.abs(e.deltaY)) return;
      e.preventDefault();
      if (state.current.settling) return;
      stop();
      const now = performance.now();
      const w = state.current.wheel || { samples: [] };
      w.samples.push({ x: -e.deltaX, t: now });
      if (w.samples.length > 6) w.samples.shift();
      state.current.wheel = w;
      const { canPrev: p, canNext: n } = opts.current;
      const raw = (w.raw || 0) - e.deltaX;
      w.raw = raw;
      write(bandOffset(raw, p, n));
      clearTimeout(state.current.wheelTimer);
      state.current.wheelTimer = setTimeout(() => {
        const s = w.samples, dt = s.length > 1 ? s[s.length - 1].t - s[0].t : 0;
        const v = dt > 0 ? s.reduce((sum, v2) => sum + v2.x, 0) / dt : 0;
        state.current.wheel = null;
        settle(v);
      }, WHEEL_IDLE_MS);
    }
    el.addEventListener('wheel', onWheel, { passive: false });
    return () => { el.removeEventListener('wheel', onWheel); clearTimeout(state.current.wheelTimer); };
  });

  // After the index changes, recentre before paint so the swap never flashes.
  useLayoutEffect(() => {
    if (state.current.pendingReset) { state.current.pendingReset = false; write(0); }
    else { stop(); write(0); }
  }, [resetKey]);
  useEffect(() => () => stop(), []);

  // Chevrons and arrow keys slide the same way the finger does.
  function page(direction) {
    const { canPrev: p, canNext: n } = opts.current;
    if ((direction > 0 && !n) || (direction < 0 && !p) || state.current.settling) return;
    animateTo(direction > 0 ? -pitch() : pitch(), 0);
  }

  return { onPointerDown, onPointerMove, onPointerUp, onPointerCancel, page };
}
