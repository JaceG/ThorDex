// HorizonX "Glass Arc Carousel" engine, exported 2026-11-27 (HTML export, made a module). Original HorizonX code.
// Each word pill is a lens carrying its own copy of the current photo, set on the rim of a wheel whose centre lies
// beyond one edge of the photo.
const VISIBLE = 4;
const OPACITY = [1, 0.9, 0.700009, 0.44, 0.18];
const MORPH_MS = 1100;
const CAPTION_MS = 280;
const EDGES = ['top', 'left', 'right', 'bottom'];

const wrap = (n, m) => ((n % m) + m) % m;
const pad2 = (n) => String(n).padStart(2, '0');

function offsetOf(k, p, ringSize) {
  const d = wrap(k - p, ringSize);
  return d >= ringSize / 2 ? d - ringSize : d;
}

function nearestOffset(i, pos, count) {
  const a = offsetOf(i, pos, count * 2);
  const b = offsetOf(i + count, pos, count * 2);
  return Math.abs(b) < Math.abs(a) ? b : a;
}

const opacityFor = (d) => (Math.abs(d) > VISIBLE ? 0 : OPACITY[Math.abs(d)]);

function arcLayout({ flat, fs, widestEm, heightEm, length, depth, lean }) {
  const h = heightEm * fs;
  const wide = widestEm * fs;
  const step = Math.round(flat ? wide + h * 0.32 : h * 1.24);
  const radius = Math.max(Math.round(Math.min(length * (flat ? 0.6 : 0.8), depth * 1.40002)), 1);
  const arc = step / radius;
  const half = flat ? 0 : h / 2;
  let reachK = VISIBLE;
  while (reachK > 1 && radius * Math.sin(reachK * arc) + half > length / 2 - 10) reachK -= 1;
  const turn = reachK * arc;
  const tip = turn * lean;
  let side = flat ? wide / 2 - h / 2 : 0;
  let cap = h / 2;
  if (flat) {
    const room = (length / 2 - radius * Math.sin(turn)) / Math.cos(tip);
    if (room < side) {
      side = Math.max(room, 0);
      cap = 0;
    }
  }
  const poke = side * Math.sin(tip) + cap * (1 - Math.cos(tip));
  const reach = radius * (1 - Math.cos(turn)) + poke;
  return { radius, arcDeg: (arc * 180) / Math.PI, shift: Number((reach - depth / 2).toFixed(1)), reachK };
}

const CLONE = '<span class="ga-clone"><span class="ga-layer ga-layer--a"></span><span class="ga-layer ga-layer--b"></span></span>';

const cssUrl = (src) => `url("${String(src).replace(/["\\\n\r]/g, (c) => `\\${c.charCodeAt(0).toString(16)} `)}")`;

export function buildGlassArcCarousel(root, initial, { sampleLight } = {}) {
  const q = (selector) => root.querySelector(selector);
  const column = q('.ga-column');
  const probe = q('.ga-probe');
  const toggle = q('.ga-toggle');
  const fill = q('.ga-rail__fill');
  const count = q('.ga-count');
  const total = q('.ga-total');
  const track = q('.ga-orient__track');
  const stops = track ? [...track.querySelectorAll('.ga-orient__opt')] : [];
  const caption = q('.ga-caption');
  const capTitle = q('.ga-caption__title');
  const capLine = q('.ga-caption__line');
  const announcer = q('.ga-live');
  const shots = [...root.querySelectorAll('.ga-shot')];
  const ambient = [...root.querySelectorAll('.ga-ambient__img')];
  const reduce = typeof matchMedia === 'function' ? matchMedia('(prefers-reduced-motion: reduce)') : { matches: false };

  let config = initial;
  const N = config.scenes.length;
  const P = N * 2;
  let pos = wrap(config.start ?? 0, N);
  let scene = -1;
  let ambientOn = 0;
  let elapsed = 0;
  let playing = config.playing && !reduce.matches;
  let edge = EDGES.includes(config.edge) ? config.edge : 'left';
  let visible = true;
  let destroyed = false;
  let frame = 0;
  let last = performance.now();
  let clock = last;
  let captionAt = -1;
  let captionFor = -1;
  let morphUntil = -1;
  const lightCache = new Map();
  const cleanups = [];
  const listen = (target, type, handler, options) => {
    target?.addEventListener(type, handler, options);
    cleanups.push(() => target?.removeEventListener(type, handler, options));
  };
  const sideways = () => edge === 'top' || edge === 'bottom';

  const pills = Array.from({ length: P }, (_, k) => {
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'ga-pill';
    b.dataset.k = String(k);
    b.innerHTML =
      `<span class="ga-lens" aria-hidden="true"><span class="ga-lens__rim">${CLONE}</span><span class="ga-lens__core">${CLONE}</span></span>` +
      '<span class="ga-w"></span><span class="ga-n" aria-hidden="true"></span>';
    column.append(b);
    return b;
  });

  function writeWords() {
    pills.forEach((b, k) => {
      const i = k % N;
      const word = config.scenes[i].word;
      const w = b.querySelector('.ga-w');
      if (w.textContent !== word) w.textContent = word;
      b.querySelector('.ga-n').textContent = pad2(i + 1);
      b.setAttribute('aria-label', `${word}, ${i + 1} of ${N}`);
    });
    if (total) total.textContent = pad2(N);
  }

  function isLight(i) {
    const s = config.scenes[i];
    if (typeof s.light === 'boolean') return s.light;
    if (lightCache.has(s.src)) return lightCache.get(s.src);
    lightCache.set(s.src, false);
    if (typeof sampleLight === 'function') {
      Promise.resolve(sampleLight(s.src))
        .then((light) => {
          lightCache.set(s.src, light === true);
          if (!destroyed && scene === i) column.classList.toggle('is-light', light === true);
        })
        .catch(() => {});
    }
    return false;
  }

  function render(from, { instant = false } = {}) {
    pills.forEach((b, k) => {
      const d = offsetOf(k, pos, P);
      const before = from == null ? d : offsetOf(k, from, P);
      const out = Math.abs(d) > VISIBLE;
      b.classList.toggle('no-anim', instant || Math.abs(d - before) > VISIBLE * 2);
      b.style.setProperty('--ga-d', String(d));
      b.style.setProperty('--ga-o', String(opacityFor(d)));
      b.classList.toggle('is-out', out);
      b.classList.toggle('is-active', d === 0);
      b.tabIndex = out ? -1 : 0;
      if (out) b.setAttribute('aria-hidden', 'true');
      else b.removeAttribute('aria-hidden');
      if (d === 0) b.setAttribute('aria-current', 'true');
      else b.removeAttribute('aria-current');
    });

    const i = pos % N;
    if (i === scene) return;
    scene = i;
    shots.forEach((s, j) => s.classList.toggle('is-active', j === i));
    if (count) count.textContent = pad2(i + 1);
    if (instant || reduce.matches) {
      writeCaption(i);
    } else {
      caption?.classList.add('is-swapping');
      captionFor = i;
      captionAt = clock + CAPTION_MS;
    }

    const src = config.scenes[i].src;
    ambientOn ^= 1;
    column.style.setProperty(ambientOn ? '--ga-img-b' : '--ga-img-a', cssUrl(src));
    column.classList.toggle('on-b', ambientOn === 1);
    column.classList.toggle('is-light', isLight(i));
    const next = ambient[ambientOn];
    if (!next) return;
    if (next.getAttribute('src') !== src) next.setAttribute('src', src);
    const show = () => {
      if (!destroyed && scene === i) ambient.forEach((el, j) => el.classList.toggle('is-on', j === ambientOn));
    };
    if (instant) show();
    else (next.decode ? next.decode() : Promise.resolve()).then(show, show);
  }

  function writeCaption(i) {
    if (capTitle) capTitle.textContent = config.scenes[i].title;
    if (capLine) capLine.textContent = config.scenes[i].line;
    caption?.classList.remove('is-swapping');
    captionAt = -1;
  }

  function go(delta, { user = false, focus = false } = {}) {
    if (!delta) return;
    const from = pos;
    pos = wrap(pos + delta, P);
    elapsed = 0;
    render(from);
    if (user && announcer) {
      const s = config.scenes[pos % N];
      announcer.textContent = `${s.word}. ${s.title}, ${(pos % N) + 1} of ${N}.`;
    }
    if (focus) pills[pos].focus({ preventScroll: true });
  }

  function setPlaying(value) {
    playing = value;
    root.classList.toggle('is-paused', !value);
    toggle?.setAttribute('aria-label', value ? 'Pause showcase' : 'Play showcase');
    toggle?.setAttribute('aria-pressed', String(!value));
  }

  let swallowClick = false;
  listen(column, 'click', (e) => {
    const b = e.target.closest('.ga-pill');
    if (!b || swallowClick) return;
    go(offsetOf(Number(b.dataset.k), pos, P), { user: true });
  });

  listen(root, 'keydown', (e) => {
    if (e.defaultPrevented || e.target.closest?.('.ga-orient')) return;
    const onPill = e.target.classList?.contains('ga-pill');
    let delta = 0;
    if (e.key === 'ArrowDown' || e.key === 'ArrowRight') delta = 1;
    else if (e.key === 'ArrowUp' || e.key === 'ArrowLeft') delta = -1;
    else if (e.key === 'Home') delta = nearestOffset(0, pos, N);
    else if (e.key === 'End') delta = nearestOffset(N - 1, pos, N);
    else if ((e.key === ' ' || e.key === 'Enter') && e.target === root) {
      e.preventDefault();
      setPlaying(!playing);
      return;
    } else return;
    e.preventDefault();
    go(delta, { user: true, focus: onPill });
  });

  listen(q('.ga-prev'), 'click', () => go(-1, { user: true }));
  listen(q('.ga-next'), 'click', () => go(1, { user: true }));
  listen(toggle, 'click', () => setPlaying(!playing));

  let wheelSum = 0;
  let wheelLock = 0;
  listen(
    column,
    'wheel',
    (e) => {
      e.preventDefault();
      const now = performance.now();
      if (now < wheelLock) return;
      wheelSum += Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
      if (Math.abs(wheelSum) > 30) {
        go(Math.sign(wheelSum), { user: true });
        wheelSum = 0;
        wheelLock = now + 650;
      }
    },
    { passive: false }
  );

  let touchAt = null;
  const along = (t) => (sideways() ? t.clientX : t.clientY);
  listen(column, 'touchstart', (e) => { touchAt = along(e.touches[0]); }, { passive: true });
  listen(
    column,
    'touchend',
    (e) => {
      if (touchAt == null) return;
      const delta = along(e.changedTouches[0]) - touchAt;
      touchAt = null;
      if (Math.abs(delta) < 28) return;
      const steps = Math.min(3, Math.max(1, Math.round(Math.abs(delta) / 90)));
      swallowClick = true;
      setTimeout(() => { swallowClick = false; }, 400);
      go(delta < 0 ? steps : -steps, { user: true });
    },
    { passive: true }
  );

  function setEdge(next, { animate = true } = {}) {
    edge = EDGES.includes(next) ? next : 'left';
    if (animate && !reduce.matches) {
      column.classList.add('is-morphing');
      morphUntil = clock + MORPH_MS + 60;
    }
    root.dataset.arc = edge;
    track?.style.setProperty('--ga-i', String(EDGES.indexOf(edge)));
    stops.forEach((b) => {
      const on = b.dataset.arc === edge;
      b.setAttribute('aria-checked', String(on));
      b.tabIndex = on ? 0 : -1;
    });
    measure();
  }

  const onReduce = () => {
    if (reduce.matches) setPlaying(false);
  };
  if (typeof reduce.addEventListener === 'function') {
    reduce.addEventListener('change', onReduce);
    cleanups.push(() => reduce.removeEventListener('change', onReduce));
  }

  function measure() {
    if (destroyed || !column.offsetWidth) return;
    const fs = Number.parseFloat(getComputedStyle(probe).fontSize);
    const now = Number.parseFloat(getComputedStyle(pills[0]).fontSize);
    if (!fs || !now) return;
    const em = pills.map((b) => b.offsetWidth / now);
    const heightEm = pills[0].offsetHeight / now;
    pills.forEach((b, k) => b.style.setProperty('--ga-w', `${em[k].toFixed(4)}em`));
    column.style.setProperty('--ga-h', `${heightEm.toFixed(4)}em`);
    const flat = sideways();
    const layout = arcLayout({
      flat,
      fs,
      widestEm: Math.max(...em),
      heightEm,
      length: flat ? column.offsetWidth : column.offsetHeight,
      depth: flat ? column.offsetHeight : column.offsetWidth,
      lean: Number.parseFloat(getComputedStyle(column).getPropertyValue('--ga-lean')) || 0
    });
    column.style.setProperty('--ga-radius', `${layout.radius}px`);
    column.style.setProperty('--ga-arc', String(layout.arcDeg));
    column.style.setProperty('--ga-shift', `${layout.shift}px`);
  }

  let measureQueued = false;
  const queueMeasure = () => {
    if (measureQueued) return;
    measureQueued = true;
    requestAnimationFrame(() => {
      measureQueued = false;
      measure();
    });
  };
  if (typeof ResizeObserver === 'function') {
    const ro = new ResizeObserver(queueMeasure);
    ro.observe(root);
    cleanups.push(() => ro.disconnect());
  }
  if (typeof IntersectionObserver === 'function') {
    const io = new IntersectionObserver((entries) => {
      visible = entries.some((entry) => entry.isIntersecting);
    });
    io.observe(root);
    cleanups.push(() => io.disconnect());
  }
  document.fonts?.ready?.then(() => !destroyed && measure());
  listen(document.fonts, 'loadingdone', queueMeasure);

  function tick(now) {
    if (destroyed) return;
    const dt = Math.min(Math.max(now - last, 0), 100);
    last = now;
    clock = now;
    if (captionAt >= 0 && now >= captionAt) writeCaption(captionFor);
    if (morphUntil >= 0 && now >= morphUntil) {
      column.classList.remove('is-morphing');
      morphUntil = -1;
    }
    const held = !!column.querySelector(':focus-visible');
    if (playing && !held && visible && !document.hidden) {
      elapsed += dt;
      if (elapsed >= config.interval) go(1);
    }
    if (fill) fill.style.transform = `scaleX(${Math.min(elapsed / config.interval, 1)})`;
    frame = requestAnimationFrame(tick);
  }

  writeWords();
  setPlaying(playing);
  setEdge(edge, { animate: false });
  void column.offsetHeight;
  render(null, { instant: Boolean(config.preview) });
  measure();
  frame = requestAnimationFrame(tick);
  root.dataset.gaReady = 'true';

  return {
    destroy() {
      destroyed = true;
      cancelAnimationFrame(frame);
      cleanups.forEach((fn) => fn());
      pills.forEach((b) => b.remove());
    }
  };
}
