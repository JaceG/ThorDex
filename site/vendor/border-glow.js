// HorizonX "Border Glow" runtime, exported 2026-11-27 (HTML export, made a module). Original HorizonX code.
// The card's outline holds one lamp that slides to the point on the border nearest the pointer; the further away
// the pointer, the dimmer it burns. It writes --bgl-x, --bgl-y and --bgl-lit on the card; the CSS does the rest.
const DEG = Math.PI / 180;
const easeInOutCubic = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);
const usableRadius = (width, height, radius) => Math.max(0, Math.min(radius || 0, width / 2, height / 2));
const pointOnArc = (cx, cy, r, startDeg, turn) => {
  const angle = (startDeg + 90 * turn) * DEG;
  return { x: cx + Math.cos(angle) * r, y: cy + Math.sin(angle) * r };
};

function nearestEdgePoint(width, height, radius, x, y) {
  const r = usableRadius(width, height, radius);
  const insideX = x >= r && x <= width - r;
  const insideY = y >= r && y <= height - r;
  if (!insideX && !insideY) {
    const cx = x < r ? r : width - r;
    const cy = y < r ? r : height - r;
    const dx = x - cx;
    const dy = y - cy;
    const reachOut = Math.hypot(dx, dy);
    if (r === 0 || reachOut === 0) {
      const px = x < r ? 0 : width;
      const py = y < r ? 0 : height;
      return { x: px, y: py, distance: Math.hypot(x - px, y - py) };
    }
    return { x: cx + (dx / reachOut) * r, y: cy + (dy / reachOut) * r, distance: Math.abs(reachOut - r) };
  }
  let best = null;
  const consider = (px, py) => {
    const distance = Math.hypot(x - px, y - py);
    if (!best || distance < best.distance) best = { x: px, y: py, distance };
  };
  if (insideX) { consider(x, 0); consider(x, height); }
  if (insideY) { consider(0, y); consider(width, y); }
  return best;
}

function perimeterPoint(width, height, radius, t) {
  const r = usableRadius(width, height, radius);
  const flatX = Math.max(width - 2 * r, 0);
  const flatY = Math.max(height - 2 * r, 0);
  const arc = (Math.PI * r) / 2;
  const turn = (u) => (arc > 0 ? u / arc : 0);
  const legs = [
    { length: flatX, at: (u) => ({ x: r + u, y: 0 }) },
    { length: arc, at: (u) => pointOnArc(width - r, r, r, -90, turn(u)) },
    { length: flatY, at: (u) => ({ x: width, y: r + u }) },
    { length: arc, at: (u) => pointOnArc(width - r, height - r, r, 0, turn(u)) },
    { length: flatX, at: (u) => ({ x: width - r - u, y: height }) },
    { length: arc, at: (u) => pointOnArc(r, height - r, r, 90, turn(u)) },
    { length: flatY, at: (u) => ({ x: 0, y: height - r - u }) },
    { length: arc, at: (u) => pointOnArc(r, r, r, 180, turn(u)) }
  ];
  const total = legs.reduce((sum, leg) => sum + leg.length, 0);
  if (!(total > 0)) return { x: width / 2, y: height / 2 };
  let travel = (((t % 1) + 1) % 1) * total;
  for (let i = 0; i < legs.length; i += 1) {
    const leg = legs[i];
    if (travel <= leg.length || i === legs.length - 1) return leg.at(Math.min(travel, leg.length));
    travel -= leg.length;
  }
  return legs[0].at(0);
}

function lampFalloff(distance, reach) {
  if (!(reach > 0)) return distance <= 0 ? 1 : 0;
  const t = Math.min(Math.max(1 - distance / reach, 0), 1);
  return t * t * (3 - 2 * t);
}

function approach(current, target, elapsed, duration) {
  if (!(duration > 0)) return target;
  if (!(elapsed > 0)) return current;
  return current + (target - current) * (1 - Math.exp((-elapsed * 3) / duration));
}

const prefers = (query) =>
  typeof window !== 'undefined' && typeof window.matchMedia === 'function' ? window.matchMedia(query).matches : false;

export function buildBorderGlow(card, config = {}) {
  const opts = { activation: 'pointer', intro: true, introDuration: 2600, orbitDuration: 7000, attack: 180, release: 540, reach: 120, ...config };
  const reducedMotion = prefers('(prefers-reduced-motion: reduce)');
  const hoverless = prefers('(hover: none)'); // a touch screen never hovers, so the lamp orbits instead
  let disposed = false, raf = 0, lastFrame = 0, lit = 0, litTarget = 0;
  let mode = opts.activation === 'orbit' || hoverless ? 'orbit' : 'pointer';
  let autoStart = 0;

  const geometry = () => {
    const rect = card.getBoundingClientRect();
    const style = typeof getComputedStyle === 'function' ? getComputedStyle(card) : null;
    const radius = style ? parseFloat(style.borderTopLeftRadius) || 0 : 0;
    return { rect, width: rect.width, height: rect.height, radius };
  };
  const writeLamp = (x, y) => {
    card.style.setProperty('--bgl-x', `${x.toFixed(2)}px`);
    card.style.setProperty('--bgl-y', `${y.toFixed(2)}px`);
  };
  const writeLit = () => card.style.setProperty('--bgl-lit', lit.toFixed(4));
  const parkLamp = (t) => {
    const { width, height, radius } = geometry();
    const point = perimeterPoint(width, height, radius, t);
    writeLamp(point.x, point.y);
  };

  const frame = (now) => {
    if (disposed) return;
    const elapsed = lastFrame ? now - lastFrame : 16;
    lastFrame = now;
    if (mode === 'intro') {
      const progress = (now - autoStart) / Math.max(opts.introDuration, 1);
      if (progress >= 1) { mode = 'pointer'; litTarget = 0; }
      else { parkLamp(easeInOutCubic(progress)); lit = Math.sin(Math.PI * progress) ** 0.7; litTarget = lit; }
    } else if (mode === 'orbit') {
      parkLamp(((now - autoStart) % Math.max(opts.orbitDuration, 1)) / Math.max(opts.orbitDuration, 1));
      litTarget = 1;
    }
    lit = approach(lit, litTarget, elapsed, litTarget > lit ? opts.attack : opts.release);
    if (Math.abs(lit - litTarget) < 0.0005) lit = litTarget;
    writeLit();
    if (mode !== 'pointer' || lit !== litTarget) raf = requestAnimationFrame(frame);
    else raf = 0;
  };
  const wake = () => { if (raf || disposed) return; lastFrame = 0; raf = requestAnimationFrame(frame); };
  const sleep = () => { if (raf) cancelAnimationFrame(raf); raf = 0; };
  const startAuto = (next) => {
    mode = next;
    autoStart = typeof performance !== 'undefined' ? performance.now() : Date.now();
    if (reducedMotion) {
      sleep();
      mode = next === 'orbit' ? 'orbit' : 'pointer';
      parkLamp(0.12);
      lit = next === 'orbit' ? 1 : 0;
      litTarget = lit;
      writeLit();
      return;
    }
    wake();
  };
  const onPointerMove = (event) => {
    if (mode === 'orbit') return;
    if (mode === 'intro') mode = 'pointer';
    const { rect, width, height, radius } = geometry();
    const point = nearestEdgePoint(width, height, radius, event.clientX - rect.left, event.clientY - rect.top);
    if (!point) return;
    writeLamp(point.x, point.y);
    litTarget = lampFalloff(point.distance, opts.reach);
    if (reducedMotion) { lit = litTarget; writeLit(); return; }
    wake();
  };
  const onPointerLeave = () => {
    if (mode === 'orbit') return;
    mode = 'pointer';
    litTarget = 0;
    if (reducedMotion) { lit = 0; writeLit(); return; }
    wake();
  };
  const onFocus = () => {
    if (opts.activation === 'orbit' || hoverless) return;
    if (typeof card.matches === 'function' && !card.matches(':has(:focus-visible)')) return; // the card holds links: light it when one is keyboard-focused
    startAuto('orbit');
  };
  const onBlur = () => {
    if (opts.activation === 'orbit' || hoverless) return;
    sleep();
    mode = 'pointer';
    litTarget = 0;
    if (reducedMotion) { lit = 0; writeLit(); return; }
    wake();
  };
  card.addEventListener('pointermove', onPointerMove);
  card.addEventListener('pointerleave', onPointerLeave);
  card.addEventListener('focusin', onFocus);
  card.addEventListener('focusout', onBlur);
  writeLit();
  parkLamp(0.12);
  if (mode === 'orbit') startAuto('orbit');
  else if (opts.intro) startAuto('intro');
  return {
    destroy() {
      disposed = true;
      sleep();
      card.removeEventListener('pointermove', onPointerMove);
      card.removeEventListener('pointerleave', onPointerLeave);
      card.removeEventListener('focusin', onFocus);
      card.removeEventListener('focusout', onBlur);
    }
  };
}
