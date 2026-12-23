// F4a motion, ported from the approved prototype (72479f3: serpe13-motion.js,
// serpe14-layout.js, RoadViewport.jsx).
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { useMap } from 'react-leaflet';

export function useReducedMotion() {
  const [reduced, setReduced] = useState(() => window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  useEffect(() => {
    const media = window.matchMedia('(prefers-reduced-motion: reduce)'), change = () => setReduced(media.matches);
    media.addEventListener('change', change); return () => media.removeEventListener('change', change);
  }, []);
  return reduced;
}

/** The scrub position glides to the target over 160 ms (ease-out cubic); instant on a new road or reduced motion. */
export function useGlidingDistance(target, roadId, reduced) {
  const [value, setValue] = useState(target), current = useRef(target), previousRoad = useRef(roadId);
  useEffect(() => {
    if (reduced || previousRoad.current !== roadId) { previousRoad.current = roadId; current.current = target; setValue(target); return; }
    const from = current.current, start = performance.now(); let frame;
    function step(now) {
      const p = Math.min(1, (now - start) / 160), next = from + (target - from) * (1 - (1 - p) ** 3);
      current.current = next; setValue(next); if (p < 1) frame = requestAnimationFrame(step);
    }
    frame = requestAnimationFrame(step); return () => cancelAnimationFrame(frame);
  }, [target, roadId, reduced]);
  return reduced || previousRoad.current !== roadId ? target : value;
}

/**
 * The readout follows the chevron's x through a critically damped spring
 * (omega 27, at most 24 px per frame) and never moves vertically. DOM writes
 * stay on the animation clock so map rendering can't batch them into a jump.
 */
export function useReadoutSpring(target, reduced) {
  const element = useRef(null), current = useRef(target), velocity = useRef(0), targetRef = useRef(target), frame = useRef(null), last = useRef(0);
  targetRef.current = target;
  useLayoutEffect(() => {
    if (!element.current) return;
    if (reduced) { cancelAnimationFrame(frame.current); frame.current = null; current.current = target; velocity.current = 0; element.current.style.left = `${target}px`; return; }
    if (!element.current.style.left) element.current.style.left = `${current.current}px`;
    if (frame.current !== null || (Math.abs(target - current.current) < .05 && Math.abs(velocity.current) < .1)) return;
    last.current = performance.now();
    function step(now) {
      if (!element.current) { frame.current = null; return; }
      const dt = Math.min(.04, (now - last.current) / 1000); last.current = now;
      const goal = targetRef.current, omega = 27, error = current.current - goal, c = velocity.current + omega * error, decay = Math.exp(-omega * dt);
      let next = goal + (error + c * dt) * decay;
      velocity.current = (velocity.current - omega * c * dt) * decay;
      next = Math.max(Math.min(current.current, goal), Math.min(Math.max(current.current, goal), next));
      next = current.current + Math.max(-24, Math.min(24, next - current.current));
      current.current = next; element.current.style.left = `${next}px`;
      if (Math.abs(goal - next) > .05 || Math.abs(velocity.current) > .1) frame.current = requestAnimationFrame(step); else frame.current = null;
    }
    frame.current = requestAnimationFrame(step);
  });
  useEffect(() => () => { cancelAnimationFrame(frame.current); frame.current = null; }, []);
  return element;
}

/**
 * Clips the selected road's SVG to the visible map (below the reserved readout
 * band, above the sheet) so off-window parts never pass under the readout,
 * e.g. in best-stretch focus or after a manual pan.
 */
export function RoadViewport({ active, top, bottom, view }) {
  const map = useMap();
  useLayoutEffect(() => {
    const svg = map.getPane('overlayPane')?.querySelector('svg'), group = svg?.querySelector('g');
    if (!svg || !group) return;
    const namespace = 'http://www.w3.org/2000/svg';
    let defs = svg.querySelector('[data-serpe-viewport]');
    if (!defs) {
      defs = document.createElementNS(namespace, 'defs'); defs.dataset.serpeViewport = '';
      const clip = document.createElementNS(namespace, 'clipPath'); clip.id = 'serpe-road-viewport'; clip.setAttribute('clipPathUnits', 'userSpaceOnUse');
      clip.appendChild(document.createElementNS(namespace, 'rect')); defs.appendChild(clip); svg.prepend(defs);
    }
    if (!active) { group.removeAttribute('clip-path'); return; }
    const p = map.containerPointToLayerPoint([0, top]), rect = defs.querySelector('rect');
    for (const [key, value] of Object.entries({ x: p.x, y: p.y, width: map.getSize().x, height: Math.max(0, bottom - top) })) rect.setAttribute(key, String(value));
    group.setAttribute('clip-path', 'url(#serpe-road-viewport)');
  });
  return null;
}
