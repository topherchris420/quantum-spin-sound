'use strict';
/** Runs the 3D scenes. Without WebGL the page still works, with words and charts only. */
const Motion = (() => {
  const $ = id => document.getElementById(id), root = document.documentElement, calm = matchMedia('(prefers-reduced-motion: reduce)').matches, clamp = v => Math.min(1, Math.max(0, v));
  const NAMES = {cover: ['Cover', 'up'], ring: ['Light ring', 'down'], antenna: ['Antenna', 'up'], can: ['Radio shield', 'up'], board: ['Processor board', 'down'], back: ['Back plate', 'down'], screws: ['Screws', 'up']};
  const ACTIVE = [[], ['antenna'], ['can'], ['board'], []];
  let sensor, home, palette = null, state = {what: '', on: 0, walked: 0, level: 0}, playing = false, awake = 0, clock = 0, built = 0;
  const flat = () => { sensor = home = null; root.classList.add('flat'); };
  if (calm) root.classList.add('calm');
  try { sensor = Scenes.device($('device')); home = Scenes.room($('room')); } catch { flat(); }
  for (const id of ['device', 'room']) $(id).addEventListener('webglcontextlost', flat);

  const tags = Object.fromEntries(Object.entries(NAMES).map(([k, [text, side]]) => { const e = document.createElement('div'), b = document.createElement('b'); e.className = `tag ${side}`; b.textContent = text; e.append(document.createElement('i'), b); $('tags').append(e); return [k, e]; }));
  const hero = document.querySelector('.hero'), caps = [...document.querySelectorAll('.cap')], mix = (a, b, k) => a + (b - a) * k;
  let shown = -1, look = [0, 0], want = [0, 0], last = 0, sized = '';
  function apart(t, moved) {
    const box = $('apart').getBoundingClientRect(); if (box.bottom < 0 || box.top > innerHeight) return;
    const size = `${innerWidth} ${innerHeight}`;
    if (calm) { if (moved || sized !== size) { sized = size; sensor.draw({open: 1, step: 0, close: 0, zoom: innerWidth > 820 ? 1.15 : 1}); } return; }
    const goal = clamp(-box.top / (box.height - innerHeight)), p = shown < 0 ? goal : Math.abs(goal - shown) < .0004 ? goal : mix(shown, goal, .16);
    const idle = p < .12, still = p === shown && sized === size && Math.hypot(want[0] - look[0], want[1] - look[1]) < .003; if (still && !idle) return;
    shown = p; sized = size; look = look.map((v, i) => mix(v, want[i], .07));
    const step = 1 + (p - .28) / .18, now = p < .2 ? 0 : Math.min(4, Math.max(1, Math.floor(step))), wide = innerWidth > 820, out = clamp((p - .05) / .15);
    hero.classList.toggle('off', p > .09); caps.forEach((c, i) => c.classList.toggle('on', i + 1 === now));
    const spots = sensor.draw({open: clamp((p - .04) / .22), step: Math.min(4, Math.max(0, step)), close: clamp((p - .82) / .15), sway: Math.sin(t / 2600) * .09 * (1 - clamp(p / .12)), look, shift: wide ? [mix(.23, .17, out), mix(.02, -.03, out)] : [0, mix(.29, -.1, out)], zoom: wide ? 1 : mix(.68, .7, out)});
    const open = p > .24 && p < .84; if (spots) for (const k in tags) { const [x, y] = spots[k]; tags[k].style.transform = `translate(${x}px,${y}px)`; tags[k].style.opacity = open && (k !== 'can' || now === 2) ? 1 : 0; tags[k].classList.toggle('on', ACTIVE[now].includes(k)); }
  }
  function indoors(dt) {
    const box = $('room').getBoundingClientRect(); if (box.bottom < 0 || box.top > innerHeight || !palette) return;
    const rise = calm ? 1 : clamp((innerHeight * .98 - box.top) / (innerHeight * .72));
    if (rise > built) { built = mix(built, rise, .14); if (rise - built < .002) built = rise; awake = Math.max(awake, 4); }
    if (built > .985 && Motion.ready && !calm && document.visibilityState === 'visible') { const go = Motion.ready; Motion.ready = null; go(); }
    if (!playing && awake <= 0) return; awake--; if (playing) clock += dt;
    home.draw({...state, built, colors: palette, clock, dt, calm, look: innerWidth > 820 ? look : [0, 0]});
  }
  let y = -1;
  function pile() { if (calm) return; const b = $('pile').getBoundingClientRect(); if (b.bottom < 0 || b.top > innerHeight) return; $('pile').style.setProperty('--open', clamp((innerHeight * .95 - b.top) / (innerHeight * .6)).toFixed(3)); }
  if (!calm) $('pile').style.setProperty('--open', 0);
  function frame(t) {
    const dt = Math.min(.1, (t - last) / 1000), moved = scrollY !== y; last = t; y = scrollY;
    try { if (sensor) apart(t, moved); if (home) indoors(dt); } catch (e) { console.warn('3D stopped:', e); flat(); }
    if (moved) pile(); requestAnimationFrame(frame);
  }
  if (!calm) addEventListener('pointermove', e => { if (e.pointerType === 'mouse') { want = [e.clientX / innerWidth * 2 - 1, e.clientY / innerHeight * 2 - 1]; } }, {passive: true});
  addEventListener('resize', () => { awake = 4; y = -1; });
  requestAnimationFrame(frame);
  return {ready: null, colors: c => { palette = c; awake = 30; }, pause: () => { playing = false; awake = Math.max(awake, 40); }, room: s => { state = s; playing = s.playing; awake = 40; }};
})();
