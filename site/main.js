import { mountFloatingGlass } from './vendor/floating-glass.js';
import { buildBorderGlow } from './vendor/border-glow.js';
import { buildGlassArcCarousel } from './vendor/glass-arc-carousel.js';

// hero: the Floating Glass shader, recoloured lavender on the page's graphite and slowed for text on top
const shader = document.querySelector('.hero-shader');
if (shader) mountFloatingGlass(shader, { colorA: '#7d6aa6', colorB: '#d9ccf2', colorC: '#0e0d14', speed: 0.35, intensity: 0.7, contrast: 0.9, grain: 0.6 });

// the tour: the poster and a glass play button until it's asked for, then the browser's own controls
const player = document.querySelector('.player');
if (player) {
  const video = player.querySelector('video');
  player.querySelector('.play').addEventListener('click', () => {
    player.classList.add('playing');
    video.controls = true;
    video.play();
  });
}

// the download card's rim lamp
const card = document.querySelector('.download-card');
if (card) buildBorderGlow(card, { activation: 'pointer', intro: true, reach: 160, attack: 180, release: 540 });

// gallery: every screenshot on the Glass Arc Carousel
const scenes = [
  ['checklist', 'Story', 'Checklist', '2,867 steps across five regions', 'The story checklist with ticked steps under Route 9.'],
  ['heading-map', 'Jump', 'Heading to map', 'Tap a heading, land on the place', 'The map opened at Route 9 from a checklist heading.'],
  ['dex-list', 'Pokédex', 'List', '720 Pokémon with sprites and types', 'The Pokédex list with sprites and type chips.'],
  ['dex-carousel', 'Swipe', 'Carousel', 'Big cards, one swipe at a time', 'The Pokédex carousel with large Pokémon cards.'],
  ['entry-locations', 'Find', 'Where it lives', 'Levels, seasons, odds by time of day', 'A Pokémon entry listing where it is found.'],
  ['entry-catch', 'Catch', 'Catch rates', 'Odds for every ball', 'A catch-rate table for every ball.'],
  ['show-on-map', 'Explore', 'Region map', 'Tap a route for what lives there', "The Kanto map with Route 12's Pokémon listed beside it."],
  ['filters', 'Filter', 'Show or hide', 'One tap shows only, two taps hide', 'The filters screen with show-only and hidden chips.'],
  ['hunt', 'Hunt', 'Top-screen layout', "Map and a route's Pokémon side by side", "The Hunt layout with the map and a route's Pokémon."],
  ['compare', 'Compare', 'Top-screen layout', 'Catch rates beside locations', 'The Compare layout with catch rates beside locations.'],
].map(([file, word, title, line, alt]) => ({ word, title, line, alt, src: `/shots/${file}.jpg` /* from the root: the lens pills use it in CSS from vendor/ */, light: false }));

const gallery = document.querySelector('.gallery');
if (gallery) {
  const esc = (s) => s.replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  const icon = (d) => `<svg viewBox="0 0 20 20" aria-hidden="true"><path d="${d}" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
  gallery.innerHTML = `
<div class="ga-wrap" style="--ga-width:1440px;--ga-height:820px;--ga-corner:28px;--ga-frame-radius:18px;--ga-bg:#0e0d14;--ga-zoom:1.3;--ga-tint:0.45;">
 <section class="ga-root" tabindex="0" data-arc="left" aria-roledescription="carousel" aria-label="Screenshots of ThorPokeMMODex">
  <div class="ga-ambient" aria-hidden="true"><img class="ga-ambient__img is-on" alt="" src="${scenes[0].src}" draggable="false"><img class="ga-ambient__img" alt="" src="${scenes[0].src}" draggable="false"></div>
  <div class="ga-photo">
   <div class="ga-media">${scenes.map((s, i) => `<img class="ga-shot${i ? '' : ' is-active'}" src="${s.src}" alt="${esc(s.alt)}" draggable="false" decoding="async"${i ? ' loading="lazy"' : ''}>`).join('')}</div>
   <div class="ga-scrim" aria-hidden="true"></div>
   <div class="ga-column" role="group" aria-label="Choose a screen"><span class="ga-probe" aria-hidden="true">M</span></div>
   <button class="ga-toggle" type="button" aria-label="Pause showcase" aria-pressed="false"><svg class="ga-i-pause" viewBox="0 0 20 20" aria-hidden="true"><path d="M7.5 5.5v9M12.5 5.5v9" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg><svg class="ga-i-play" viewBox="0 0 20 20" aria-hidden="true"><path d="M7.5 5.6v8.8a.5.5 0 0 0 .77.42l6.9-4.4a.5.5 0 0 0 0-.84l-6.9-4.4a.5.5 0 0 0-.77.42Z" fill="currentColor"/></svg></button>
   <div class="ga-rail" aria-hidden="true"><span class="ga-rail__fill"></span></div>
  </div>
  <div class="ga-chrome">
   <div class="ga-hud ga-hud--tl"><p class="ga-brand">ThorPokeMMODex</p><p class="ga-meta">Every screen</p></div>
   <div class="ga-hud ga-hud--tr" aria-hidden="true"><p class="ga-counter"><span class="ga-count">01</span><span class="ga-counter__sep"></span><span class="ga-total">10</span></p></div>
   <div class="ga-hud ga-hud--bl ga-caption"><p class="ga-caption__title">${esc(scenes[0].title)}</p><p class="ga-caption__line">${esc(scenes[0].line)}</p></div>
   <div class="ga-hud ga-hud--br"><button class="ga-nav ga-prev" type="button" aria-label="Previous screen">${icon('M12 5 7 10l5 5')}</button><button class="ga-nav ga-next" type="button" aria-label="Next screen">${icon('m8 5 5 5-5 5')}</button></div>
  </div>
  <p class="ga-live" aria-live="polite"></p>
 </section>
</div>`;
  buildGlassArcCarousel(gallery.querySelector('.ga-root'), { scenes, edge: 'left', playing: true, interval: 3600, preview: false });
}
