'use strict';
{
const $ = id => document.getElementById(id), make = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
const {EMPTY, STILL, WALKING, UNKNOWN, span, pct, rate, plural} = Engine;
const NAMES = {[EMPTY]: 'Empty room', [STILL]: 'Sitting still', [WALKING]: 'Walking', [UNKNOWN]: 'Not scored'}, WORDS = {[EMPTY]: 'empty', [STILL]: 'still', [WALKING]: 'walking', [UNKNOWN]: ''};
const trim = n => String(Number(n.toPrecision(3)));

// ---- the sample ------------------------------------------------------------
const packed = JSON.parse($('samples').textContent), LEVELS = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-_';
const unrun = a => { const o = []; for (let i = 0; i < a.length; i += 2) for (let k = 0; k < a[i + 1]; k++) o.push(a[i]); return o; };
const sample = packed.recordings.map(r => {
  const truth = unrun(r.truth), step = packed.step;
  return {name: r.name, t: truth.map((_, i) => i * step), hold: truth.map(() => step), truth, sensor: unrun(r.on), score: [...r.score].map(c => LEVELS.indexOf(c) / 63 * packed.top), step, gap: 0, notes: [], length: truth.length * step};
});
{ const r = sample[1], from = 60 / packed.step, part = r.score.slice(from, from + 90 / packed.step); Motion.read(part.map(v => Math.min(1, v / 2.6))); }        // a minute and a half, for the drawing
const SAMPLE_SETTINGS = {trigger: null, skipAfter: 3, skipBefore: 0};

// ---- state -----------------------------------------------------------------
let recs, first, now, isSample, hashes, result, curve = [], chosen = 0, at = 0, playing = null, ended = false, visits = {miss: -1, alarm: -1}, land = null, showAll = false, waiting = null;
const changed = () => ['trigger', 'skipAfter', 'skipBefore'].some(k => now[k] !== first[k]);
function use(list, settings, fromSample, sums) {
  stop(); recs = list; first = {...settings}; now = {...settings}; isSample = fromSample; hashes = sums; showAll = list.length <= 16;
  chosen = fromSample ? 1 : Math.max(0, recs.findIndex(r => r.truth.includes(WALKING))); at = 0;
  curve = Engine.sweep(recs, now); land = blocks(); visits = {miss: -1, alarm: -1};
  $('after').value = now.skipAfter; $('before').value = now.skipBefore;
  render();
}
/** With quick, as the slider moves, the lists and drawings further up the page wait until it rests. */
let later = 0;
function render(quick) {
  clearTimeout(later);
  result = Engine.score(recs, {...now, tuned: changed()});
  heading(); facts(); proof(); tune(); code();
  const rest = () => { wall(); look(); events(); pile(); }; if (quick) later = setTimeout(rest, 160); else rest();
}

function heading() {
  $('what').textContent = isSample ? 'Our own detector, tested the same way' : `${plural(recs.length, 'recording')}, ${span(result.length)}`;
  $('about').textContent = isSample ? 'Fifteen real recordings from two homes. It misses most walking in the first home, which is why testing matters. Yours will replace these.' : [...new Set(recs.flatMap(r => r.notes))].join(' ') || 'Read without any problems.';
  $('back').hidden = isSample;
}
function facts() {
  const {walking, walks, empty} = result, fact = (big, what, more) => make('div', {className: 'fact'}, make('b', {textContent: big}), make('span', {textContent: what}), make('small', {textContent: more}));
  $('facts').replaceChildren(
    walking.seconds ? fact(pct(walking.share), 'of walking time caught', walking.range ? `Likely ${pct(walking.range[0])} to ${pct(walking.range[1])} for more recordings like these` : 'Too few recordings to give a likely range') : fact('None', 'of these recordings has walking', 'Add some to see what it catches'),
    walks.total ? fact(`${walks.noticed} of ${walks.total}`, 'walks noticed', walks.delay == null ? 'No delay to measure' : `Half of those within ${walks.delay.toFixed(1)} seconds`) : fact('0', 'walks to notice', ''),
    empty.seconds ? fact(String(empty.alarms), `${empty.alarms === 1 ? 'false alarm' : 'false alarms'} in ${span(empty.seconds)} of empty room`, empty.alarms ? `Likely between ${rate(empty.range[0])} and ${rate(empty.range[1])}` : `Could still be as many as ${rate(empty.range[1])}`) : fact('None', 'of these recordings has an empty room', 'Add some to count false alarms'));
}
const share = (p, k) => p.time[k][1] ? p.time[k][0] / p.time[k][1] : null;
function summary(p) {
  if (p.time[WALKING][1]) return `${pct(share(p, WALKING))} caught`;
  if (p.time[EMPTY][1]) return p.alarms[EMPTY] ? plural(p.alarms[EMPTY], 'false alarm') : 'Stayed quiet';
  return p.time[STILL][1] ? `${pct(share(p, STILL))} motion` : 'Not scored';
}
function wall() {
  const shown = showAll ? recs.length : 14;
  $('wall').replaceChildren(...recs.slice(0, shown).map((r, i) => {
    const b = make('button', {className: 'strip', type: 'button', onclick: () => { stop(); chosen = i; at = 0; ended = false; mark(); look(); if (innerWidth <= 1100) $('look').scrollIntoView({block: 'start'}); }},
      make('span', {className: 'n', textContent: r.name, title: r.name}), make('canvas'), make('span', {className: 'r', textContent: summary(result.parts[i])}));
    b.setAttribute('aria-pressed', i === chosen);
    return b;
  }));
  $('more').hidden = shown >= recs.length; $('more').textContent = `Show all ${recs.length} recordings`;
  paintWall();
}
const mark = () => [...$('wall').children].forEach((b, i) => b.setAttribute('aria-pressed', i === chosen));

// ---- drawing ---------------------------------------------------------------
let ink = {};
function colors() {
  const probe = make('i', {hidden: false}); probe.style.cssText = 'position:absolute;visibility:hidden'; document.body.append(probe);
  for (const k of ['bg', 'ink', 'soft', 'line', 'well', 'hit', 'miss', 'false', 'still', 'wave']) { probe.style.color = `var(--${k})`; ink[k] = getComputedStyle(probe).color; }
  probe.remove(); Motion.colors(ink);
}
function surface(c) {
  const r = Math.min(devicePixelRatio || 1, 2), w = c.clientWidth, h = c.clientHeight, g = c.getContext('2d');
  c.width = Math.round(w * r); c.height = Math.round(h * r); g.setTransform(r, 0, 0, r, 0, 0);
  return [g, w, h];
}
function hatch(g) {
  const c = make('canvas', {width: 12, height: 12}), p = c.getContext('2d');
  p.strokeStyle = ink.miss; p.lineWidth = 4; p.beginPath(); for (const d of [-12, 0, 12]) { p.moveTo(d - 2, 14); p.lineTo(d + 14, -2); } p.stroke();
  const pattern = g.createPattern(c, 'repeat'); pattern.setTransform(new DOMMatrix().scale(.5)); return pattern;
}
/** What to draw: [lane, colour, start, end] for each stretch. */
function stretches(r, on) {
  const out = [], kind = i => r.truth[i] === WALKING ? on[i] ? 'hit' : 'miss' : on[i] ? r.truth[i] === UNKNOWN ? 'line' : 'false' : null;
  const lane = (n, f) => { for (let a = 0, b; a < r.t.length; a = b) { const v = f(a); for (b = a + 1; b < r.t.length && f(b) === v; b++); if (v) out.push([n, v, r.t[a], r.t[b - 1] + r.hold[b - 1]]); } };
  lane(0, i => r.truth[i] === WALKING ? 'ink' : r.truth[i] === STILL ? 'still' : null); lane(1, kind);
  return out;
}
function lanes(g, w, top, h, r, on) {
  const x = t => t / r.length * w, half = h * .42, miss = hatch(g);
  g.save(); g.globalAlpha = .45; g.fillStyle = ink.line; g.fillRect(0, top, w, h); g.restore();       // recorded, even where nothing happened
  for (const [n, v, a, b] of stretches(r, on)) {
    const wide = Math.max(x(b) - x(a), v === 'false' ? 2 : 1);
    g.fillStyle = v === 'miss' ? miss : ink[v];
    if (n === 0) v === 'still' ? g.fillRect(x(a), top + half / 2 - 1.5, wide, 3) : g.fillRect(x(a), top, wide, half);
    else g.fillRect(x(a), top + h - half, wide, half);
  }
}
const paintWall = () => [...$('wall').children].forEach((b, i) => { const [g, w, h] = surface(b.querySelector('canvas')); lanes(g, w, 0, h, recs[i], result.parts[i].on); });

function look() { $('which').textContent = recs[chosen].name; $('seek').value = 0; ended ? finish() : place(at); }
function trace() {
  const [g, w, h] = surface($('trace')), r = recs[chosen], on = result.parts[chosen].on, x = t => t / r.length * w, bars = r.score ? Math.min(40, h * .32) : h * .7, base = h - bars - 10;
  if (r.score) {
    const level = now.trigger ?? (isSample ? 1 : null), top = Math.max(...r.score.reduce((m, v) => v > m[0] ? [v] : m, [0]), (level || 0) * 1.3) || 1, y = v => base - v / top * (base - 6);
    if (level) { g.strokeStyle = ink.miss; g.setLineDash([6, 5]); g.beginPath(); g.moveTo(0, y(level)); g.lineTo(w, y(level)); g.stroke(); g.setLineDash([]); g.fillStyle = ink.miss; g.font = '700 14px Familjen, Arial'; g.textAlign = 'right'; g.textAlign = 'left'; }
    g.strokeStyle = ink.ink; g.lineWidth = 1.5; g.lineJoin = 'round'; g.beginPath();
    const every = Math.max(1, Math.floor(r.t.length / (w * 2)));
    for (let i = 0; i < r.t.length; i += every) { let v = 0; for (let k = i; k < Math.min(i + every, r.t.length); k++) v = Math.max(v, r.score[k]); g.lineTo(x(r.t[i]), y(v)); }
    g.stroke();
    if (level) { g.font = '700 15px Familjen, Arial'; g.textAlign = 'right'; g.lineWidth = 5; g.strokeStyle = ink.well; const up = Math.max(y(level) - 6, 13); g.strokeText('Trigger', w - 4, up); g.fillStyle = ink.miss; g.fillText('Trigger', w - 4, up); g.textAlign = 'left'; }
  }
  lanes(g, w, h - bars, bars, r, on);
  g.fillStyle = ink.miss; g.fillRect(Math.min(x(at), w - 2), 0, 2, h);
}
function place(t) {
  ended = false; const r = recs[chosen], on = result.parts[chosen].on; at = Math.min(Math.max(t, 0), r.length);
  let i = 0, j = r.t.length - 1; while (i < j) { const m = (i + j + 1) >> 1; r.t[m] <= at ? i = m : j = m - 1; }
  const k = r.truth[i], said = on[i], two = n => String(Math.floor(n)).padStart(2, '0'), stamp = s => `${Math.floor(s / 60)}:${two(s % 60)}`;
  $('clock').textContent = `${stamp(at)} of ${stamp(r.length)}${playing && speed > 1.05 ? `, ${Math.round(speed)} times faster` : ''}`; $('sum').hidden = true; $('words').hidden = false; $('truth').textContent = NAMES[k]; $('said').textContent = said ? 'Motion' : 'No motion';
  const call = k === UNKNOWN ? ['', 'soft'] : k === WALKING ? said ? ['Caught', 'hit'] : ['Missed', 'miss'] : said ? [k === EMPTY ? 'False alarm' : 'Motion with nobody walking', 'false'] : ['Correct', 'ink'];
  $('call').textContent = call[0]; $('call').style.color = `var(--${call[1]})`;
  $('seek').value = at / r.length * 1000; $('seek').setAttribute('aria-valuetext', `${stamp(at)}. Really ${NAMES[k]}. Sensor says ${said ? 'motion' : 'no motion'}. ${call[0]}`);
  let walked = 0; for (let q = 0; q < r.t.length && r.t[q] <= at; q++) if (r.truth[q] === WALKING) walked += Math.min(r.hold[q], at - r.t[q]);
  Motion.room({what: WORDS[k], on: said, walked, level: r.score ? r.score[i] / (now.trigger ?? 1) : 0, playing: !!playing});
  trace();
}
/** At the end, say how this recording went instead of stopping on its last second. */
function finish() {
  place(recs[chosen].length); ended = true; const p = result.parts[chosen], seen = p.walks.filter(w => w.delay != null).length;
  const [text, more, tone] = p.walks.length ? [`${seen} of ${p.walks.length}`, 'walks noticed', seen === p.walks.length ? 'hit' : 'miss'] : p.time[EMPTY][1] ? [String(p.alarms[EMPTY]), p.alarms[EMPTY] === 1 ? 'false alarm' : 'false alarms', p.alarms[EMPTY] ? 'false' : 'hit'] : ['Done', summary(p), 'ink'];
  $('call').textContent = text; $('call').style.color = `var(--${tone})`; $('sum').textContent = more; $('sum').hidden = false; $('words').hidden = true; Motion.room({what: '', on: 0, walked: 0, level: 0, playing: false});
}
let speed = 1;
function stop() { if (playing) cancelAnimationFrame(playing); playing = null; $('play').textContent = ended ? 'Play again' : 'Play'; Motion.pause(); }
function play(from, to, rate) {
  stop(); speed = rate; at = from; let last = performance.now(); const end = recs[chosen].length;
  const tick = t => { const next = at + Math.max(0, t - last) / 1000 * speed; last = t; if (next < to) { playing = requestAnimationFrame(tick); return place(next); } playing = null; if (to >= end) finish(); else place(to); stop(); };
  playing = requestAnimationFrame(tick); $('play').textContent = 'Pause';
}
Motion.ready = () => { if (!playing && at === 0 && !ended) $('play').click(); };
$('play').onclick = () => {
  Motion.ready = null; if (playing) { stop(); return place(at); }
  const end = recs[chosen].length; play(at >= end - .01 ? 0 : at, end, Math.max(1, end / 25));
};
/** Every missed walk and every false alarm, so each can be watched on its own. */
let found = {miss: [], alarm: []};
function events() {
  found = {miss: [], alarm: []};
  result.parts.forEach((p, i) => {
    for (const w of p.walks) if (w.delay == null) found.miss.push([i, w.start, w.end]);
    const r = recs[i]; if (p.alarms[EMPTY]) for (let a = 0, b; a < r.t.length; a = b) { b = a + 1; if (!p.on[a] || r.truth[a] !== EMPTY) continue; while (b < r.t.length && p.on[b] && r.truth[b] === EMPTY) b++; found.alarm.push([i, r.t[a], r.t[b - 1] + r.hold[b - 1]]); }
  });
  for (const k of ['miss', 'alarm']) { visits[k] = -1; $(k).hidden = !found[k].length; }
  tell();
}
const tell = () => { for (const [k, one] of [['miss', 'missed walk'], ['alarm', 'false alarm']]) $(k).textContent = visits[k] < 0 || found[k].length < 2 ? `Watch a ${one}` : `Next ${one}`; };
for (const k of ['miss', 'alarm']) $(k).onclick = () => {
  Motion.ready = null; visits[k] = (visits[k] + 1) % found[k].length; const [i, a, b] = found[k][visits[k]]; stop(); ended = false; chosen = i; mark(); $('which').textContent = recs[i].name; tell();
  const from = Math.max(0, a - 2), to = Math.min(recs[i].length, b + 1.5); place(from); play(from, to, Math.max(1, (to - from) / 7));
};
$('seek').oninput = e => { stop(); place(e.target.value / 1000 * recs[chosen].length); };
{ const c = $('trace'), go = e => { stop(); const b = c.getBoundingClientRect(); place((e.clientX - b.left) / b.width * recs[chosen].length); };
  c.onpointerdown = e => { c.setPointerCapture(e.pointerId); go(e); }; c.onpointermove = e => { if (e.buttons) go(e); }; }
$('more').onclick = () => { showAll = true; wall(); };

function pile() {
  const [a, b, c, d] = $('pile').children, {walking, empty} = result, say = (e, head, ...more) => e.replaceChildren(make('b', {textContent: head}), ...more);
  say(d, 'Results', make('em', {textContent: walking.seconds ? pct(walking.share) : String(empty.alarms)}), make('span', {textContent: walking.seconds ? 'of walking time caught' : 'false alarms'}));
  const strips = recs.slice(0, 11).map(() => make('canvas')); say(c, 'Every recording', ...strips);
  say(b, 'What it doesn’t show', ...result.cannot.slice(0, 5).map(x => make('p', {textContent: x.text, style: 'margin-bottom:9px'})));
  say(a, 'Repeat this test', make('p', {textContent: `Skipped after each change: ${now.skipAfter} s`}), make('p', {textContent: `Skipped before: ${now.skipBefore} s`}), make('p', {textContent: 'Same files and settings, same check code.'}));
  const mine = ink; ink = {...ink, ink: '#0b2e37', hit: '#0f7452', miss: '#c0361b', false: '#8f5b00', still: '#7b9296', line: '#bfd0cf'};
  strips.forEach((s, i) => { const [g, w, h] = surface(s); lanes(g, w, 0, h, recs[i], result.parts[i].on); });
  ink = mine;
}
function proof() {
  $('can').replaceChildren(...result.can.map(x => make('li', {textContent: x.text})));
  $('cannot').replaceChildren(...result.cannot.map(x => make('li', {textContent: x.text})));
}

// ---- the trigger -----------------------------------------------------------
function tune() {
  const usable = curve.length > 0; $('tune').hidden = !usable; if (!usable) return;
  const level = now.trigger ?? (isSample ? 1 : null), near = level == null ? null : curve.reduce((b, c, i) => Math.abs(c.trigger - level) < Math.abs(curve[b].trigger - level) ? i : b, 0);
  if (near != null) $('trigger').value = near + 1;
  shade(level);
  $('tv').textContent = now.trigger == null ? isSample ? 'as tested' : 'your sensor’s own answers' : isSample ? `${trim(now.trigger)} times the tested one` : trim(now.trigger);
  $('tnote').textContent = changed() ? 'You’ve changed the settings after seeing the results, so this is tuning now, not a test.' : '';
  $('reset').hidden = !changed();
  drawCurve();
}
/** The strongest reading in each stretch of each recording, for the 3D field. */
function blocks() {
  const list = recs.map((r, i) => [r, i]).filter(([r]) => r.score).slice(0, 16), n = innerWidth < 700 ? 90 : 150; if (!list.length) return null;
  const rows = list.map(([r, i]) => { const values = new Array(n).fill(0), ends = new Array(n + 1).fill(r.t.length); for (let k = 0, j = 0; k < r.t.length; k++) { const b = Math.min(n - 1, Math.floor(r.t[k] / r.length * n)); while (j <= b) ends[j++] = k; if (r.truth[k] !== UNKNOWN) values[b] = Math.max(values[b], r.score[k]); } return {r, i, values, ends, states: new Array(n).fill('quiet')}; });
  const all = rows.flatMap(r => r.values).sort((a, b) => a - b), usable = recs.filter(r => r.score).length;
  return {rows, peak: Math.max(all[Math.floor(all.length * .985)] || 0, curve.at(-1)?.trigger || 0) || 1, usable};
}
function shade(level) {
  if (!land) return;
  for (const {r, i, ends, states} of land.rows) { const on = result.parts[i].on; for (let j = 0; j < states.length; j++) { let hit = 0, miss = 0, wrong = 0, fine = 0; for (let k = ends[j]; k < ends[j + 1]; k++) if (r.truth[k] === WALKING) on[k] ? hit++ : miss++; else if (r.truth[k] !== UNKNOWN) on[k] ? wrong++ : fine++; states[j] = hit || miss ? hit >= miss ? 'hit' : 'miss' : wrong ? 'false' : fine ? 'quiet' : 'skip'; } }
  Motion.field(land.rows, land.peak, level, [land.rows[0].r.name, land.rows.at(-1).r.name]);
  $('rows').textContent = `Each row is a recording, the first one in front${land.usable > land.rows.length ? ` (${land.rows.length} of ${land.usable} shown)` : ''}. Taller blocks are stronger readings, and flat gaps aren’t scored. Drag to turn it.`;
}
function drawCurve() {
  const svg = $('curve'), w = svg.clientWidth, h = svg.clientHeight; if (!w) return;
  const q = result.empty.seconds + result.still.seconds, here = {flagged: q ? (result.empty.flagged + result.still.flagged) / q : 0, caught: result.walking.share || 0};
  const max = Math.max(.02, ...curve.map(c => c.flagged)), x = v => 46 + Math.sqrt(v / max) * (w - 62), y = v => h - 46 - v * (h - 66), dark = 'var(--bg)';
  const text = (a, b, s, more = '') => `<text x="${a}" y="${b}" fill="${dark}" font-size="14" ${more}>${s}</text>`;
  const ticks = [0, max / 10, max / 3, max].map(v => text(x(v), h - 24, v ? v < .1 ? `${(v * 100).toFixed(1).replace(/\.0$/, '')}%` : pct(v) : '0%', `text-anchor="${v === max ? 'end' : 'middle'}"`)).join('');
  svg.setAttribute('viewBox', `0 0 ${w} ${h}`);
  svg.innerHTML = [0, .5, 1].map(v => `<line x1="46" x2="${w - 16}" y1="${y(v)}" y2="${y(v)}" stroke="${dark}" opacity=".25"/>` + text(38, y(v) + 5, `${v * 100}%`, 'text-anchor="end"')).join('') + ticks
    + text(46, 14, 'Walking caught', 'font-weight="bold"') + text(w - 16, h - 5, 'Motion with nobody walking', 'font-weight="bold" text-anchor="end"')
    + `<polyline fill="none" stroke="${dark}" stroke-width="2.5" stroke-linejoin="round" points="${curve.map(c => `${x(c.flagged)},${y(c.caught)}`).join(' ')}"/><circle cx="${x(Math.min(here.flagged, max))}" cy="${y(here.caught)}" r="9" fill="var(--miss)" stroke="${dark}" stroke-width="3"/>`;
}
$('trigger').oninput = e => { stop(); now.trigger = curve[e.target.value - 1].trigger; render(true); };
$('trigger').onchange = () => render();
$('reset').onclick = () => { stop(); now = {...first}; $('after').value = now.skipAfter; $('before').value = now.skipBefore; render(); };
for (const [id, key] of [['after', 'skipAfter'], ['before', 'skipBefore']]) $(id).onchange = e => {
  const v = Number(e.target.value.replace(',', '.')); if (!(v >= 0 && v <= 600)) { e.target.value = now[key]; return; }
  now[key] = v; curve = Engine.sweep(recs, now); land = blocks(); render();
};

// ---- files -----------------------------------------------------------------
const hex = async data => crypto.subtle ? [...new Uint8Array(await crypto.subtle.digest('SHA-256', data))].map(b => b.toString(16).padStart(2, '0')).join('') : null;
async function open(list) {
  const good = [], bad = [], sums = [];
  for (const f of [...list].sort((a, b) => a.name.localeCompare(b.name, undefined, {numeric: true}))) {
    try {
      if (f.size > 80e6) throw new Error(`${f.name}: it’s over 80 MB. Split it into shorter recordings.`);
      const data = await f.arrayBuffer(), text = new TextDecoder().decode(data);
      if (text.includes('\u0000')) throw new Error(`${f.name}: this isn’t a text file. Save it as CSV first.`);
      good.push(Engine.parse(text, f.name)); sums.push(await hex(data));
    } catch (e) { bad.push(e.message); }
  }
  $('problems').hidden = !bad.length;
  if (bad.length) $('problems').replaceChildren(make('h3', {textContent: `${plural(bad.length, 'file')} couldn’t be read${good.length ? `. The other ${good.length} ${good.length === 1 ? 'is' : 'are'} below` : ''}`}), make('ul', {}, ...bad.map(m => make('li', {textContent: m}))));
  $('ask').hidden = true;
  if (!good.length) return $('problems').scrollIntoView({block: 'center'});
  if (good.some(r => !r.sensor)) {
    waiting = [good, sums]; const all = good.filter(r => r.score).flatMap(r => [r.score.reduce((a, b) => Math.min(a, b)), r.score.reduce((a, b) => Math.max(a, b))]);
    $('askwhy').textContent = `The readings run from ${trim(Math.min(...all))} to ${trim(Math.max(...all))}.`; $('ask').hidden = false; $('first').focus(); return;
  }
  show(good, sums, null);
}
function show(good, sums, trigger) { use(good, {trigger, skipAfter: 2, skipBefore: 1}, false, sums); $('bench').scrollIntoView(); }
$('ask').onsubmit = e => { e.preventDefault(); const v = Number($('first').value.replace(',', '.')); if (!(v > 0)) { $('askwhy').textContent = 'Type a number above zero.'; return $('first').focus(); } $('ask').hidden = true; show(...waiting, v); };
$('choose').onclick = $('choose2').onclick = () => $('files').click();
$('files').onchange = e => { open(e.target.files); e.target.value = ''; };
addEventListener('dragover', e => { e.preventDefault(); document.body.classList.add('over'); });
addEventListener('dragleave', e => { if (!e.relatedTarget) document.body.classList.remove('over'); });
addEventListener('drop', e => { e.preventDefault(); document.body.classList.remove('over'); if (e.dataTransfer.files.length) open(e.dataTransfer.files); });
const showSample = async () => { $('problems').hidden = $('ask').hidden = true; use(sample, SAMPLE_SETTINGS, true, [await hex(new TextEncoder().encode($('samples').textContent))]); };
$('back').onclick = showSample;

// ---- saving ----------------------------------------------------------------
async function save(filename, data, type) {
  if (window.claude?.use) { const d = await claude.use('downloads'); if (!d) return 'Saving isn’t available in this preview.'; try { await d.save({filename, data}); return 'Saved.'; } catch { return 'Not saved.'; } }
  const a = make('a', {href: URL.createObjectURL(new Blob([data], {type})), download: filename}); document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(a.href), 5000); return 'Saved to your downloads.';
}
$('example').onclick = async () => { const r = sample[1]; $('example').textContent = await save('example-recording.csv', 'time,truth,sensor,score\n' + r.t.map((t, i) => `${t.toFixed(1)},${WORDS[r.truth[i]]},${r.sensor[i]},${r.score[i].toFixed(2)}`).join('\n') + '\n', 'text/csv') === 'Not saved.' ? 'Save an example file' : 'Example saved'; };
let codeNow = '';
async function code() {
  const mine = JSON.stringify({version: 1, files: [...hashes].sort(), trigger: now.trigger, skipAfter: now.skipAfter, skipBefore: now.skipBefore}), sum = hashes.every(Boolean) ? await hex(new TextEncoder().encode(mine)) : null;
  codeNow = sum ? sum.slice(0, 16).replace(/(.{4})(?=.)/g, '$1-') : 'not available in this browser'; $('code').textContent = codeNow;
}
const esc = s => String(s).replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
function report() {
  const s = result, light = {ink: '#171713', hit: '#2f6f4f', miss: '#b3402a', false: '#8a5a00', still: '#8f8b7c', line: '#b9b5a6'};
  const strip = (r, on) => `<svg viewBox="0 0 1000 30" preserveAspectRatio="none" width="100%" height="30"><rect width="1000" height="30" fill="#f1efe9"/>${stretches(r, on).map(([n, v, a, b]) => { const x = a / r.length * 1000, w = Math.max((b - a) / r.length * 1000, 1); return `<rect x="${x.toFixed(1)}" y="${n ? 17 : v === 'still' ? 5 : 0}" width="${w.toFixed(1)}" height="${n ? 13 : v === 'still' ? 3 : 13}" fill="${v === 'miss' ? 'url(#h)' : light[v]}"/>`; }).join('')}</svg>`;
  const item = x => `<li>${esc(x.text)}</li>`, sensor = $('sensor').value.trim(), tester = $('tester').value.trim(), cell = (p, k) => p.time[k][1] ? pct(share(p, k)) : '';
  return `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>${esc(sensor || 'Wi-Fi sensor')}: test report</title><style>body{margin:0;background:#fff;color:#171713;font:16px/1.5 Arial,sans-serif}main{max-width:900px;margin:auto;padding:36px 20px 60px}h1{font-size:38px;letter-spacing:-.03em;line-height:1.08;margin:0 0 8px}h2{font-size:24px;letter-spacing:-.02em;margin:36px 0 8px}.b{border:3px solid #171713;padding:12px 16px;margin:20px 0}.t{border-color:#b3402a}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{border-bottom:1px solid #b9b5a6;padding:7px 8px 7px 0;text-align:left;vertical-align:top}.w{overflow-x:auto}li{margin:6px 0}svg{display:block;margin:4px 0 14px}code{overflow-wrap:anywhere;font-size:13px}@media print{.r{break-inside:avoid}}</style></head><body><svg width="0" height="0" style="position:absolute"><pattern id="h" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)"><rect width="3" height="6" fill="#b3402a"/></pattern></svg><main>
<h1>${esc(sensor || 'Wi-Fi motion sensor')}</h1><p>${tester ? `Tested by ${esc(tester)}. ` : ''}Report made ${new Date().toLocaleDateString(undefined, {dateStyle: 'long'})}. ${plural(recs.length, 'recording')}, ${span(s.length)}.</p>
<div class="b"><b>Self-check.</b> ${isSample ? 'This is the sample that comes with the tool.' : 'Whoever holds the recordings ran this test. Vers3Dynamics hasn’t seen the recordings or checked the result.'}</div>${changed() ? '<div class="b t"><b>Tuning, not a test.</b> The settings were changed after the results were seen.</div>' : ''}
<h2>What this shows</h2><ul>${s.can.map(item).join('') || '<li>Nothing yet.</li>'}</ul><h2>What it doesn’t show</h2><ul>${s.cannot.map(item).join('')}</ul>
<h2>Every recording</h2><p>Top: what was happening (black is walking, a thin line is sitting still). Bottom: green is walking caught, red stripes are walking missed, brown is motion with nobody walking.</p>${recs.map((r, i) => `<div class="r"><b>${esc(r.name)}</b>, ${span(r.length)}: ${summary(s.parts[i])}${strip(r, s.parts[i].on)}</div>`).join('')}
<div class="w"><table><tr><th>Recording</th><th>Walking caught</th><th>Walks noticed</th><th>Motion while still</th><th>Motion while empty</th><th>False alarms</th></tr>${s.parts.map(p => `<tr><td>${esc(p.name)}</td><td>${cell(p, WALKING)}</td><td>${p.walks.length ? `${p.walks.filter(w => w.delay != null).length} of ${p.walks.length}` : ''}</td><td>${cell(p, STILL)}</td><td>${cell(p, EMPTY)}</td><td>${p.time[EMPTY][1] ? p.alarms[EMPTY] : ''}</td></tr>`).join('')}</table></div>
<h2>Repeat this test</h2><p>Open the Wi-Fi sensor check at wifi-test.vers3dynamics.com, add the same files and use these settings. You should get the same check code.</p><ul><li>Trigger: ${now.trigger == null ? 'the sensor’s own answers' : trim(now.trigger)}</li><li>Skipped after each change: ${now.skipAfter} s. Before each change: ${now.skipBefore} s.</li><li>Check code: <code>${codeNow}</code></li></ul>
<p>File fingerprints (SHA-256):</p><ul>${isSample ? `<li>Built-in sample: <code>${hashes[0] || ''}</code></li>` : recs.map((r, i) => `<li>${esc(r.name)}: <code>${hashes[i] || 'not available'}</code></li>`).join('')}</ul></main></body></html>`;
}
$('save').onclick = async () => { await code(); $('saved').textContent = await save(`${($('sensor').value.trim() || 'wifi-sensor').replace(/[^\p{L}\d._ -]+/gu, '').trim() || 'wifi-sensor'} test report.html`, report(), 'text/html'); };
$('copy').onclick = async e => { const b = e.currentTarget; try { await navigator.clipboard.writeText('ciao_chris@proton.me'); b.textContent = 'Copied'; } catch { const r = document.createRange(); r.selectNodeContents($('addr')); getSelection().removeAllRanges(); getSelection().addRange(r); b.textContent = 'Address selected'; } };

// ---- start -----------------------------------------------------------------
const repaintSafe = () => { if (result) repaint(); };
const repaint = () => { colors(); paintWall(); trace(); pile(); if (curve.length) drawCurve(); };
colors(); document.fonts.ready.then(repaintSafe); showSample().then(() => { let w = 0; new ResizeObserver(() => { if (document.body.clientWidth !== w) { w = document.body.clientWidth; repaint(); } }).observe(document.body); });
matchMedia('(prefers-color-scheme: dark)').addEventListener('change', repaint);
new MutationObserver(repaint).observe(document.documentElement, {attributes: true, attributeFilter: ['data-theme']});
}
