import { mountFloatingGlass } from './vendor/floating-glass.js';
import { buildBorderGlow } from './vendor/border-glow.js';
import { buildGlassArcCarousel } from './vendor/glass-arc-carousel.js';

// hero: the Floating Glass shader, lavender drifting toward the icon's navy, slowed for text on top
const shader = document.querySelector('.hero-shader');
if (shader) mountFloatingGlass(shader, { colorA: '#5d5f9e', colorB: '#d9ccf2', colorC: '#0e0d14', speed: 0.35, intensity: 0.7, contrast: 0.9, grain: 0.6 });

// header: glass once the page scrolls under it; on phones the section links open from the menu button
const header = document.querySelector('.nav');
const menu = header?.querySelector('.menu');
const sections = header?.querySelector('nav');
if (menu && sections) {
  const onScroll = () => header.classList.toggle('stuck', scrollY > 8);
  addEventListener('scroll', onScroll, { passive: true });
  onScroll();
  const setMenu = (open) => {
    menu.setAttribute('aria-expanded', open);
    sections.classList.toggle('open', open);
  };
  menu.addEventListener('click', () => setMenu(menu.getAttribute('aria-expanded') !== 'true'));
  sections.addEventListener('click', (e) => { if (e.target.closest('a')) setMenu(false); });
  document.addEventListener('click', (e) => { if (!header.contains(e.target)) setMenu(false); });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && sections.classList.contains('open')) { setMenu(false); menu.focus(); }
  });
}

// lightbox: click any screenshot (the carousel's current screen too) to see it full size.
// A click that ends a drag or swipe doesn't count, so the carousel's own gestures stay as they are.
const box = document.createElement('dialog');
box.className = 'lightbox';
box.setAttribute('aria-label', 'Enlarged image');
box.innerHTML = `<button class="lightbox-close" type="button" aria-label="Close"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 5l10 10M15 5 5 15" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg></button><img alt="">`;
document.body.append(box);
const big = box.querySelector('img');
let byKey = false;
const zoom = (img, key = false) => {
  byKey = key;
  big.src = img.currentSrc || img.src;
  big.alt = img.alt;
  box.showModal();
};
box.querySelector('.lightbox-close').addEventListener('click', () => box.close());
// closing hands focus back to the tapped image; only keyboard users need its ring
box.addEventListener('close', () => { if (!byKey) document.activeElement?.blur(); });
box.addEventListener('click', (e) => { if (e.target !== big) box.close(); }); // the backdrop and the space around the image
let downAt = null;
document.addEventListener('pointerdown', (e) => { downAt = [e.clientX, e.clientY]; }, true);
document.addEventListener('click', (e) => {
  const moved = downAt && Math.hypot(e.clientX - downAt[0], e.clientY - downAt[1]) > 8;
  downAt = null;
  const hit = e.target.closest('.shot, .ga-photo');
  if (moved || !hit || e.target.closest('button')) return;
  const img = hit.matches('img') ? hit : hit.querySelector('.ga-shot.is-active');
  if (img) zoom(img);
});
// screenshots open from the keyboard too; a slideshow is one control that opens the screenshot showing
for (const el of document.querySelectorAll('.shot:not(.slides > .shot), .slides')) {
  const show = el.matches('.slides');
  el.tabIndex = 0;
  el.setAttribute('role', 'button');
  el.setAttribute('aria-label', show ? 'Enlarge the screenshot showing' : `Enlarge: ${el.alt}`);
  el.addEventListener('keydown', (e) => {
    if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); zoom(show ? el.querySelector('.on') : el, true); }
  });
}

// inside a guide: a tab rail like the app's. Without this script every panel simply shows in turn.
const tabs = document.querySelector('[data-tabs]');
if (tabs) {
  const list = [...tabs.querySelectorAll('[role="tab"]')];
  const pick = (tab, focus) => {
    for (const t of list) {
      const on = t === tab;
      t.setAttribute('aria-selected', on);
      t.tabIndex = on ? 0 : -1;
      document.getElementById(t.getAttribute('aria-controls')).hidden = !on;
    }
    if (focus) tab.focus();
  };
  list.forEach((t, i) => {
    t.addEventListener('click', () => pick(t));
    t.addEventListener('keydown', (e) => {
      const step = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[e.key];
      const to = step ? list[(i + step + list.length) % list.length] : e.key === 'Home' ? list[0] : e.key === 'End' ? list.at(-1) : null;
      if (to) { e.preventDefault(); pick(to, true); }
    });
  });
  pick(list[0]);
  tabs.classList.add('ready');
}

// the videos: the poster and a glass play button until it's asked for, then the browser's own controls.
// The hero's tour starts by itself, muted, unless the visitor asked for less motion or the browser won't autoplay.
const still = matchMedia('(prefers-reduced-motion: reduce)').matches;
for (const player of document.querySelectorAll('.player')) {
  const video = player.querySelector('video');
  const play = () => {
    player.classList.add('playing');
    video.controls = true;
    return video.play();
  };
  player.querySelector('.play').addEventListener('click', play);
  if ('autoplay' in player.dataset && !still) play().catch(() => { player.classList.remove('playing'); video.controls = false; });
}
// the looping videos and slideshows play like gifs, and hold still for anyone who asked for less motion
for (const loop of document.querySelectorAll('.loop')) if (still) loop.pause();
for (const show of document.querySelectorAll('.slides')) {
  const shots = [...show.children];
  let at = 0;
  let held = false;
  show.addEventListener('pointerenter', () => { held = true; });
  show.addEventListener('pointerleave', () => { held = false; });
  if (!still) setInterval(() => {
    if (held || box.open) return;
    shots[at].classList.remove('on');
    at = (at + 1) % shots.length;
    shots[at].classList.add('on');
  }, 2800);
}

// the download card's rim lamp
const card = document.querySelector('.download-card');
if (card) buildBorderGlow(card, { activation: 'pointer', intro: true, reach: 160, attack: 180, release: 540 });

// gallery: the PokeMMO guide's screens on the Glass Arc Carousel.
// PLACEHOLDER (new recordings): fan-game guide screens go in this list too, captioned with their guide's name.
const scenes = [
  ['checklist', 'Story', 'Story checklist', '2,867 steps across five regions', "The PokeMMO guide's story checklist with ticked steps under Pallet Town."],
  ['heading-map', 'Jump', 'Heading to map', 'Tap a heading, land on the place', 'The map opened at Route 1 from a checklist heading.'],
  ['dex-list', 'Pokédex', 'Pokédex list', '720 Pokémon with sprites and types', "The PokeMMO guide's Pokédex list with sprites and type chips."],
  ['dex-carousel', 'Swipe', 'Carousel', 'Big cards, one swipe at a time', 'The Pokédex carousel with large Pokémon cards.'],
  ['entry-locations', 'Find', 'Locations', 'Levels, seasons, odds by time of day', 'A Pokémon entry listing where it is found.'],
  ['entry-catch', 'Catch', 'Catch odds', 'Odds for every ball', 'A catch odds table for every ball.'],
  ['show-on-map', 'Explore', 'Region map', 'Tap a route for what lives there', "The Johto map with Route 30's Pokémon listed beside it."],
  ['atlas', 'Atlas', 'Atlas', 'Every town and route, joined into a region', "The PokeMMO guide's Atlas of Johto, its towns joined into one map."],
  ['atlas-map', 'Walk', 'A route in the Atlas', 'Doors, items and what lives there', "Route 34 in the Atlas, its wild Pokémon listed beside the map."],
  ['atlas-search', 'Search', 'Atlas search', 'One search across every region', 'Atlas search results for Victory Road, each with its region under it.'],
  ['filters', 'Filter', 'Show or hide', 'One tap shows only, two taps hide', 'The filters screen with show-only and hidden chips.'],
  ['hunt', 'Hunt', 'Top-screen layout', "Map and a route's Pokémon side by side", "The Hunt layout with the map and a route's Pokémon."],
  ['compare', 'Compare', 'Top-screen layout', 'Locations beside catch odds', 'The Compare layout with locations beside catch odds.'],
].map(([file, word, title, line, alt]) => ({ word, title, line, alt, src: `/shots/${file}.jpg` /* from the root: the lens pills use it in CSS from vendor/ */, light: false }));

const gallery = document.querySelector('.gallery');
if (gallery) {
  const esc = (s) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  const icon = (d) => `<svg viewBox="0 0 20 20" aria-hidden="true"><path d="${d}" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  const total = String(scenes.length).padStart(2, '0');
  gallery.innerHTML = `
<div class="ga-wrap" style="--ga-width:1440px;--ga-height:820px;--ga-corner:28px;--ga-frame-radius:18px;--ga-bg:#0e0d14;--ga-zoom:1.3;--ga-tint:0.45;">
 <section class="ga-root" tabindex="0" data-arc="left" aria-roledescription="carousel" aria-label="Screenshots of ThorDex's PokeMMO guide">
  <div class="ga-ambient" aria-hidden="true"><img class="ga-ambient__img is-on" alt="" src="${scenes[0].src}" draggable="false"><img class="ga-ambient__img" alt="" src="${scenes[0].src}" draggable="false"></div>
  <div class="ga-photo">
   <div class="ga-media">${scenes.map((s, i) => `<img class="ga-shot${i ? '' : ' is-active'}" src="${s.src}" alt="${esc(s.alt)}" draggable="false" decoding="async"${i ? ' loading="lazy"' : ''}>`).join('')}</div>
   <div class="ga-scrim" aria-hidden="true"></div>
   <div class="ga-column" role="group" aria-label="Choose a screen"><span class="ga-probe" aria-hidden="true">M</span></div>
   <button class="ga-toggle" type="button" aria-label="Pause showcase" aria-pressed="false"><svg class="ga-i-pause" viewBox="0 0 20 20" aria-hidden="true"><path d="M7.5 5.5v9M12.5 5.5v9" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg><svg class="ga-i-play" viewBox="0 0 20 20" aria-hidden="true"><path d="M7.5 5.6v8.8a.5.5 0 0 0 .77.42l6.9-4.4a.5.5 0 0 0 0-.84l-6.9-4.4a.5.5 0 0 0-.77.42Z" fill="currentColor"/></svg></button>
   <div class="ga-rail" aria-hidden="true"><span class="ga-rail__fill"></span></div>
  </div>
  <div class="ga-chrome">
   <div class="ga-hud ga-hud--tl"><p class="ga-brand">ThorDex</p><p class="ga-meta">PokeMMO guide</p></div>
   <div class="ga-hud ga-hud--tr" aria-hidden="true"><p class="ga-counter"><span class="ga-count">01</span><span class="ga-counter__sep"></span><span class="ga-total">${total}</span></p></div>
   <div class="ga-hud ga-hud--bl ga-caption"><p class="ga-caption__title">${esc(scenes[0].title)}</p><p class="ga-caption__line">${esc(scenes[0].line)}</p></div>
   <div class="ga-hud ga-hud--br"><button class="ga-nav ga-prev" type="button" aria-label="Previous screen">${icon('M12 5 7 10l5 5')}</button><button class="ga-nav ga-next" type="button" aria-label="Next screen">${icon('m8 5 5 5-5 5')}</button></div>
  </div>
  <p class="ga-live" aria-live="polite"></p>
 </section>
</div>`;
  buildGlassArcCarousel(gallery.querySelector('.ga-root'), { scenes, edge: 'left', playing: true, interval: 3600, preview: false });
}
