'use strict';
/** Runs the 3D scenes. Without WebGL the page still works, with words and charts only. */
const Motion = (() => {
  const $ = id => document.getElementById(id), root = document.documentElement, calm = matchMedia('(prefers-reduced-motion: reduce)').matches, clamp = v => Math.min(1, Math.max(0, v)), mix = (a, b, k) => a + (b - a) * k;
  // Neighbours in the stack go above and below in turn, so their names never meet.
  const NAMES = {cover: ['Cover', 'up'], ring: ['Light ring', 'down'], antenna: ['Antenna', 'up'], can: ['Radio shield', 'down'], board: ['Processor', 'up'], gasket: ['Seal', 'down'], back: ['Back plate', 'up'], screws: ['Screws', 'down']};
  const ACTIVE = ['', 'antenna', 'can', 'board', ''];
  let sensor, home, field, palette = null, state = {what: '', on: 0, walked: 0, level: 0}, playing = false, awake = 0, clock = 0, built = 0;
  let level = null, risen = 0, stirred = 0;
  const flat = () => { sensor = home = field = null; root.classList.add('flat'); };
  if (calm) root.classList.add('calm');
  try { sensor = Scenes.device($('device')); home = Scenes.room($('room')); field = Scenes.field($('field')); } catch { flat(); }
  for (const id of ['device', 'room', 'field']) $(id).addEventListener('webglcontextlost', flat);

  const label = (text, side, into) => { const e = document.createElement('div'), b = document.createElement('b'); e.className = `tag ${side}`; b.textContent = text; e.append(document.createElement('i'), b); into.append(e); return e; };
  const tags = Object.fromEntries(Object.entries(NAMES).map(([k, [text, side]]) => [k, label(text, side, $('tags'))]));
  const put = (e, [x, y], show, reach = 40) => { e.style.transform = `translate(${x.toFixed(1)}px,${y.toFixed(1)}px)`; e.style.opacity = show ? 1 : 0; e.style.setProperty('--reach', `${reach.toFixed(0)}px`); };
  /** Names stand on one line above the drawing and one below, with a leader to each part. */
  function names(spots, show, now = 0, near = 0) {
    if (innerWidth <= 820) { const x = Math.max(...Object.keys(tags).map(k => spots[k][0])); for (const k in tags) { put(tags[k], spots[k], show, x - spots[k][0] + 14); tags[k].classList.remove('on'); } return; }
    const ys = side => Object.keys(NAMES).filter(k => NAMES[k][1] === side).map(k => spots[k][1]), above = Math.min(...ys('up')) - 34, below = Math.max(...ys('down')) + 34;
    for (const k in tags) { const on = ACTIVE[now] === k, [, y] = spots[k]; if (k === 'can') { tags.can.classList.toggle('up', on); tags.can.classList.toggle('down', !on); } put(tags[k], on && k === 'can' ? spots.lid : spots[k], on ? near > -.02 && near < .84 : show, on ? 40 : Math.max(20, NAMES[k][1] === 'up' ? y - above : below - y)); tags[k].classList.toggle('on', on); }
  }
  const hero = document.querySelector('.hero'), caps = [...document.querySelectorAll('.cap')], steps = $('steps').children;
  let shown = -1, look = [0, 0], want = [0, 0], last = 0, sized = '';
  function apart(t, moved) {
    const box = $('apart').getBoundingClientRect(); if (box.bottom < 0 || box.top > innerHeight) return;
    const size = `${innerWidth} ${innerHeight}`, wide = innerWidth > 820;
    if (calm) { if (moved || sized !== size) { sized = size; const spots = sensor.draw({open: 1, step: 0, close: 0, zoom: wide ? 1.15 : 1}); if (spots) names(spots, wide); $('tags').style.top = `${$('device').offsetTop}px`; $('tags').style.left = `${$('device').offsetLeft}px`; } return; }
    const goal = clamp(-box.top / (box.height - innerHeight)), p = shown < 0 ? goal : Math.abs(goal - shown) < .0004 ? goal : mix(shown, goal, .16);
    shown = p; sized = size; look = look.map((v, i) => mix(v, want[i], .07));
    const step = 1 + (p - .34) / .16, now = p < .33 ? 0 : Math.min(4, Math.max(1, Math.floor(step + .06))), out = clamp((p - .05) / .15);
    hero.classList.toggle('off', p > .07); caps.forEach((c, i) => c.classList.toggle('on', i + 1 === now));
    [...steps].forEach((s, i) => s.classList.toggle('on', i + 1 === now)); $('steps').classList.toggle('on', p > .2 && p < .985);
    const spots = sensor.draw({open: clamp((p - .03) / .2), step: Math.min(4.2, Math.max(0, step)), close: clamp((p - .825) / .135), clock: t / 1000, sway: Math.sin(t / 2600) * .09 * (1 - clamp(p / .1)), look, shift: wide ? [mix(.23, mix(.03, .17, clamp((p - .3) / .06)), out), mix(.02, mix(.045, 0, clamp((p - .3) / .06)), out)] : [0, mix(.29, -.1, out)], zoom: wide ? 1 + .1 * clamp((p - .1) / .1) * (1 - clamp((p - .32) / .05)) : mix(.68, .7, out)});
    if (spots) names(spots, p > .2 && p < .3, now, step - now);
  }
  function indoors(dt) {
    const box = $('room').getBoundingClientRect(); if (box.bottom < 0 || box.top > innerHeight || !palette) return;
    const rise = calm ? 1 : clamp((innerHeight * .98 - box.top) / (innerHeight * .6));
    if (rise > built) { built = mix(built, rise, .14); if (rise - built < .002) built = rise; awake = Math.max(awake, 4); }
    if (built > .985 && Motion.ready && !calm && document.visibilityState === 'visible') { const go = Motion.ready; Motion.ready = null; go(); }
    if (!playing && awake <= 0) return; awake--; if (playing) clock += dt;
    home.draw({...state, built, colors: palette, clock, dt, calm, look: innerWidth > 820 ? look : [0, 0], turned: turns.room});
  }
  const ends = {trigger: label('Trigger', 'side', $('ends')), first: label('', 'side', $('ends')), last: label('', 'side', $('ends'))};
  function readings(dt) {
    const box = $('field').getBoundingClientRect(); if (box.bottom < 0 || box.top > innerHeight || !palette || !box.width) return;
    const rise = calm ? 1 : clamp((innerHeight * .95 - box.top) / (innerHeight * .75));
    if (rise > risen) { risen = mix(risen, rise, .12); if (rise - risen < .002) risen = rise; stirred = Math.max(stirred, 2); }
    if (stirred <= 0) return; stirred--;
    const spots = field.draw({built: risen, level, colors: palette, dt, calm, look: [0, 0], turned: turns.field}); if (!spots) return;
    if (spots.moving) stirred = Math.max(stirred, 2);
    for (const k in ends) if (spots[k]) { const room = k === 'trigger' ? 190 : Math.min(190, document.documentElement.clientWidth - 16 - box.left - spots[k][0]); put(ends[k], spots[k], risen > .8 && room > 95); ends[k].lastChild.style.maxWidth = `${Math.max(0, room)}px`; } else ends[k].style.opacity = 0;
  }
  // Drag either scene sideways to turn it.
  const turns = {room: 0, field: 0}, most = {room: .5, field: .85};
  for (const id of ['room', 'field']) { const c = $(id); let from = null; c.addEventListener('pointerdown', e => { from = [e.clientX, turns[id]]; c.setPointerCapture(e.pointerId); }); c.addEventListener('pointermove', e => { if (!from) return; turns[id] = Math.min(most[id], Math.max(-most[id], from[1] - (e.clientX - from[0]) / c.clientWidth * 2.2)); awake = Math.max(awake, 4); stirred = Math.max(stirred, 4); }); for (const n of ['pointerup', 'pointercancel']) c.addEventListener(n, () => { from = null; }); }

  let y = -1;
  function pile() { if (calm) return; const b = $('pile').getBoundingClientRect(); if (b.bottom < 0 || b.top > innerHeight) return; $('pile').style.setProperty('--open', clamp((innerHeight * .95 - b.top) / (innerHeight * .6)).toFixed(3)); }
  if (!calm) $('pile').style.setProperty('--open', 0);
  function frame(t) {
    const dt = Math.min(.1, (t - last) / 1000), moved = scrollY !== y; last = t; y = scrollY;
    if (moved) root.classList.toggle('past', $('apart').getBoundingClientRect().bottom < innerHeight - 1);
    try { if (sensor) apart(t, moved); if (home) indoors(dt); if (field) readings(dt); } catch (e) { console.warn('3D stopped:', e); flat(); }
    if (moved) pile(); requestAnimationFrame(frame);
  }
  if (!calm) addEventListener('pointermove', e => { if (e.pointerType === 'mouse') { want = [e.clientX / innerWidth * 2 - 1, e.clientY / innerHeight * 2 - 1]; } }, {passive: true});
  addEventListener('resize', () => { awake = stirred = 4; y = -1; });
  requestAnimationFrame(frame);
  return {
    ready: null, colors: c => { palette = c; awake = stirred = 30; }, pause: () => { playing = false; awake = Math.max(awake, 40); }, room: s => { state = s; playing = s.playing; awake = 40; },
    /** Readings for the chart on the processor board, 0-1. */
    read: list => sensor?.read(list),
    /** Every recording's readings, and the trigger across them. */
    field: (list, peak, at, names) => { if (!field) return; field.load(list, peak); level = at; ends.first.lastChild.textContent = names[0]; ends.last.lastChild.textContent = names[1]; stirred = 30; },
  };
})();
