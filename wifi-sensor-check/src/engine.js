'use strict';
// Reads a recording, compares what the sensor said with what was happening, and
// works out what that does and doesn't show. No page code here; see engine.test.mjs.
const Engine = (() => {
  const EMPTY = 0, STILL = 1, WALKING = 2, UNKNOWN = -1;
  const OFF_RATIO = Math.SQRT1_2;       // with a trigger, the answer goes off below half its power
  const words = list => new Set(list.split('|'));
  const TRUTH = [
    [EMPTY, words('empty|nobody|no one|noone|none|vacant|unoccupied|background|no person|no presence|absent|clear')],
    [STILL, words('still|static|sitting|seated|standing|lying|idle|sleeping|stationary|occupied still|occupied static')],
    [WALKING, words('walking|walk|moving|motion|movement|active|running|occupied moving')],
    [UNKNOWN, words('|-|?|unknown|skip|ignore|transition|na|n/a|nan|null')]];
  const ON = words('1|true|yes|on|motion|moving|movement|detected|occupied|active|alarm|present|walking');
  const OFF = words('0|false|no|off|still|none|clear|idle|no motion|nomotion|empty|quiet|not detected|undetected|absent');
  const COLUMNS = {
    time: /^(t|time|timestamp|date|datetime|seconds?|secs?|ms|millis|(time|timestamp|t)( in)? (ms|s|secs?|seconds|millis|milliseconds))$/,
    truth: /^(truth|ground truth|label|actual|activity|reality|class)$/,
    sensor: /^(sensor|detected|detection|prediction|predicted|pred|motion|output|flag|answer|presence)$/,
    score: /^(score|level|confidence|probability|prob|reading|strength)$/};
  const clean = s => s.trim().replace(/^["']|["']$/g, '').trim();
  const word = s => clean(s).toLowerCase().replace(/[_\s]+/g, ' ');
  const number = s => /^[-+]?(\d+\.?\d*|\.\d+)(e[-+]?\d+)?$/i.test(s) ? Number(s) : NaN;
  const median = a => { const b = [...a].sort((x, y) => x - y), n = b.length; return n ? (b[(n - 1) >> 1] + b[n >> 1]) / 2 : NaN; };

  function clock(s) {
    const n = number(s);
    if (!Number.isNaN(n)) return {v: n, kind: 'number'};
    const m = s.match(/^(\d{1,2}):(\d{2})(?::(\d{2}(?:\.\d+)?))?$/);
    if (m) return {v: m[1] * 3600 + m[2] * 60 + Number(m[3] || 0), kind: 'clock'};
    const d = /\d{4}-\d{2}-\d{2}/.test(s) ? Date.parse(s.replace(' ', 'T')) : NaN;
    return Number.isNaN(d) ? null : {v: d / 1000, kind: 'date'};
  }

  function parse(text, name) {
    const fail = why => { throw new Error(`${name}: ${why}`); };
    const lines = text.replace(/^\uFEFF/, '').split(/\r\n|\n|\r/).map((s, i) => [i + 1, s]).filter(([, s]) => s.trim() && !s.trim().startsWith('#'));
    if (!lines.length) fail('the file is empty.');
    const head = lines[0][1], split = [',', ';', '\t'].sort((a, b) => head.split(b).length - head.split(a).length)[0];
    const first = head.split(split).map(clean);
    let at = {time: 0, truth: 1, sensor: 2, score: 3}, unit = 1;
    if (!clock(first[0])) {
      const names = first.map(word);
      at = Object.fromEntries(Object.entries(COLUMNS).map(([k, re]) => [k, names.findIndex(n => re.test(n))]));
      const missing = ['time', 'truth'].filter(k => at[k] < 0);
      if (at.sensor < 0 && at.score < 0) missing.push('sensor');
      if (missing.length) fail(`I can't find a ${missing.join(' or ')} column. The columns are ${first.map(c => `“${c}”`).join(', ')}. Name them time, truth and sensor.`);
      if (/\b(ms|millis|milliseconds)\b/.test(names[at.time])) unit = 1e-3;
      lines.shift();
    }
    if (!lines.length) fail('there are no rows under the column names.');

    const notes = [], rows = lines.map(([line, s]) => ({line, c: s.split(split).map(clean)}));
    const cell = (r, k) => at[k] < 0 ? undefined : r.c[at[k]];
    let day = 0, before = -Infinity, sorted = true;
    let t = rows.map(r => {
      const c = clock(cell(r, 'time') ?? '');
      if (!c) fail(`line ${r.line}: “${cell(r, 'time') ?? ''}” isn't a time I can read. Use seconds, 14:03:20 or 2026-12-22T14:03:20.`);
      if (c.kind === 'clock' && c.v + day < before - 43200) day += 86400;
      const v = c.v + (c.kind === 'clock' ? day : 0);
      if (v < before) sorted = false;
      before = v;
      return v;
    });
    if (unit === 1 && t[0] >= 1e11) unit = t[0] >= 1e14 ? 1e-6 : 1e-3;     // epoch milli- or microseconds

    const truthCells = rows.map(r => word(cell(r, 'truth') ?? ''));
    const digits = new Set(truthCells.filter(c => /^\d+$/.test(c)));
    const zeroOne = digits.size && [...digits].every(c => c === '0' || c === '1');
    if (zeroOne && digits.has('1')) notes.push('Truth is 0 and 1, so I read 0 as empty and 1 as walking.');
    let truth = truthCells.map((c, i) => {
      if (zeroOne && digits.has(c)) return c === '1' ? WALKING : EMPTY;
      if (/^[012]$/.test(c)) return Number(c);
      const hit = TRUTH.find(([, set]) => set.has(c));
      return hit ? hit[0] : fail(`line ${rows[i].line}: I don't know the truth “${cell(rows[i], 'truth')}”. Use empty, still or walking, or leave it blank to skip those seconds.`);
    });

    const numbers = k => at[k] < 0 ? null : rows.map(r => number(cell(r, k) ?? ''));
    let score = numbers('score'), sensor = null;
    if (score && score.every(Number.isNaN)) score = null;
    const readings = numbers('sensor');
    if (readings && !score && readings.some(v => !Number.isNaN(v) && v !== 0 && v !== 1)) score = readings;
    else if (readings && rows.some(r => cell(r, 'sensor') !== undefined)) {
      let blank = 0;
      sensor = rows.map((r, i) => {
        const c = word(cell(r, 'sensor') ?? '');
        if (ON.has(c)) return 1;
        if (OFF.has(c)) return 0;
        if (c === '') { blank++; truth[i] = UNKNOWN; return 0; }
        return fail(`line ${r.line}: I don't know the sensor answer “${cell(r, 'sensor')}”. Use 1 for motion and 0 for no motion.`);
      });
      if (blank) notes.push(`The sensor gave no answer on ${blank} ${blank === 1 ? 'row' : 'rows'}. Those aren't scored.`);
    }
    if (!sensor && !score) fail('there is no sensor column to compare with the truth.');
    if (score) score = score.map((v, i) => { if (Number.isNaN(v)) { truth[i] = UNKNOWN; return 0; } return v; });

    if (!sorted) {
      const order = t.map((_, i) => i).sort((a, b) => t[a] - t[b]), pick = a => a && order.map(i => a[i]);
      [t, truth, sensor, score] = [t, truth, sensor, score].map(pick);
      notes.push('The times were out of order, so I sorted them.');
    }
    const zero = t[0];
    t = t.map(v => (v - zero) * unit);
    const steps = t.slice(1).map((v, i) => v - t[i]).filter(d => d > 0), step = steps.length ? median(steps) : 1;
    let different = 0;
    for (let i = 1; i < t.length; i++) different += truth[i] !== truth[i - 1] || (sensor ? sensor[i] !== sensor[i - 1] : score[i] !== score[i - 1]);
    const uneven = steps.some(d => d > 3 * step || d < step / 3);
    const changes = !score && uneven && different >= (t.length - 1) / 2;
    if (changes) notes.push('This looks like a list of changes, so each row lasts until the next one.');
    else if (step > 30) notes.push(`Rows are ${Math.round(step)} s apart. If those are milliseconds, name the column time_ms.`);
    const longest = changes ? Infinity : Math.max(5 * step, 1);
    let gap = 0;
    const hold = t.map((v, i) => {
      const d = i + 1 < t.length ? t[i + 1] - v : changes ? 0 : step;
      if (d <= longest) return d;
      gap += d - step;
      return step;
    });
    if (gap) notes.push(`${span(gap)} of the recording is missing. That time isn't scored.`);
    return {name, t, hold, truth, sensor, score, step, changes, gap, notes, length: t.at(-1) + hold.at(-1)};
  }

  /** The sensor's own answers, or what they would be with this trigger. */
  function answers(r, trigger) {
    if (trigger == null || !r.score) {
      if (!r.sensor) throw new Error(`${r.name}: this file holds readings, so it needs a trigger.`);
      return r.sensor;
    }
    let on = false;
    return r.score.map(v => Number(on = v >= (on ? trigger * OFF_RATIO : trigger)));
  }

  /** 95% range for a rate, from a count of events (exact Poisson). */
  function poisson(k) {
    if (k === 0) return [0, -Math.log(.05)];
    if (k > 200) return [k - 1.96 * Math.sqrt(k), k + 1.96 * Math.sqrt(k)];
    const below = (n, m) => { let term = Math.exp(-m), sum = 0; for (let i = 0; i <= n; i++) { sum += term; term *= m / (i + 1); } return sum; };
    const solve = (f, lo, hi) => { for (let i = 0; i < 80; i++) { const mid = (lo + hi) / 2; f(mid) ? lo = mid : hi = mid; } return (lo + hi) / 2; };
    return [solve(m => 1 - below(k - 1, m) < .025, 0, k), solve(m => below(k, m) > .025, k, 3 * k + 20)];
  }
  /** 95% range for a proportion (Wilson). */
  function wilson(k, n) {
    const z = 1.96, p = k / n, d = 1 + z * z / n, mid = p + z * z / (2 * n), w = z * Math.sqrt(p * (1 - p) / n + z * z / (4 * n * n));
    return [Math.max(0, (mid - w) / d), Math.min(1, (mid + w) / d)];
  }
  /** 95% range for a share of time: redraw whole recordings, since time within one is not independent. */
  function redraw(parts) {
    if (parts.length < 5) return null;
    let seed = 20261222;
    const random = () => { seed = seed + 0x6D2B79F5 | 0; let x = Math.imul(seed ^ seed >>> 15, 1 | seed); x = x + Math.imul(x ^ x >>> 7, 61 | x) ^ x; return ((x ^ x >>> 14) >>> 0) / 4294967296; };
    const out = [];
    for (let k = 0; k < 2000; k++) {
      let on = 0, all = 0;
      for (let i = 0; i < parts.length; i++) { const p = parts[Math.floor(random() * parts.length)]; on += p[0]; all += p[1]; }
      out.push(on / all);
    }
    out.sort((a, b) => a - b);
    return [out[49], out[1949]];
  }

  function one(r, o) {
    const on = answers(r, o.trigger), n = r.t.length;
    const time = [[0, 0], [0, 0], [0, 0]], alarms = [0, 0, 0], walks = [];
    for (let a = 0, b; a < n; a = b) {
      for (b = a + 1; b < n && r.truth[b] === r.truth[a]; b++);
      const k = r.truth[a], from = r.t[a], to = r.t[b - 1] + r.hold[b - 1];
      if (k === UNKNOWN) continue;
      const lo = a ? from + o.skipAfter : from, hi = b < n ? to - o.skipBefore : to;
      let was = false;
      for (let i = a; i < b; i++) {
        const d = Math.min(r.t[i] + r.hold[i], hi) - Math.max(r.t[i], lo);
        if (d <= 0) continue;
        time[k][1] += d;
        if (on[i]) time[k][0] += d;
        if (on[i] && !was) alarms[k]++;
        was = on[i];
      }
      if (k === WALKING) {
        let i = a;
        while (i < b && !on[i]) i++;
        const already = i === a && a > 0 && !!on[a - 1];
        walks.push({start: from, end: to, delay: i < b ? r.t[i] - from : null, already});
      }
    }
    return {name: r.name, on, time, alarms, walks, length: r.length, gap: r.gap};
  }

  function score(recordings, options = {}) {
    const o = {skipAfter: 2, skipBefore: 1, trigger: null, tuned: false, ...options};
    const parts = recordings.map(r => one(r, o)), sum = f => parts.reduce((s, p) => s + f(p), 0);
    const kind = k => {
      const flagged = sum(p => p.time[k][0]), seconds = sum(p => p.time[k][1]), alarms = sum(p => p.alarms[k]), hours = seconds / 3600;
      const [lo, hi] = poisson(alarms);
      return {seconds, flagged, share: seconds ? flagged / seconds : null, alarms, recordings: parts.filter(p => p.time[k][1] > 0).length,
        perHour: seconds ? alarms / hours : null, range: seconds ? [lo / hours, hi / hours] : null};
    };
    const empty = kind(EMPTY), still = kind(STILL), walking = kind(WALKING);
    walking.range = redraw(parts.map(p => p.time[WALKING]).filter(p => p[1] > 0));
    const all = parts.flatMap(p => p.walks), seen = all.filter(w => w.delay != null), timed = seen.filter(w => !w.already);
    const walks = {total: all.length, noticed: seen.length, alreadyOn: seen.length - timed.length,
      delay: timed.length ? median(timed.map(w => w.delay)) : null, range: all.length ? wilson(seen.length, all.length) : null};
    const s = {options: o, parts, empty, still, walking, walks, gapSeconds: sum(p => p.gap), length: sum(p => p.length)};
    return Object.assign(s, verdict(s));
  }

  const pct = v => v > 0 && v < .01 ? 'under 1%' : v < 1 && v > .99 ? 'over 99%' : `${Math.round(v * 100)}%`;
  const plural = (n, w) => `${n} ${w}${n === 1 ? '' : 's'}`;
  function span(s) {
    if (s < 90) return plural(Math.round(s), 'second');
    if (s < 5400) return plural(Math.round(s / 60), 'minute');
    return `${(s / 3600).toFixed(1).replace(/\.0$/, '')} hours`;
  }
  const rate = perHour => { const d = perHour * 24; return d >= 48 ? `${perHour < 10 ? perHour.toFixed(1).replace(/\.0$/, '') : Math.round(perHour)} an hour` : `${d < 10 ? d.toFixed(1).replace(/\.0$/, '') : Math.round(d)} a day`; };

  /** What these recordings support, and what they don't. */
  function verdict({options, empty, still, walking, walks, parts}) {
    const can = [], cannot = [], quiet = empty.seconds + still.seconds;
    const quietShare = quiet ? (empty.flagged + still.flagged) / quiet : null;
    const useless = walking.share != null && quietShare != null && quietShare >= walking.share / 2 && quietShare > .02;
    if (options.tuned) cannot.push({id: 'tuned', text: `“We tested it.” The trigger was changed after seeing these results, so this is tuning. Lock the trigger, then test on new recordings.`});
    if (useless) cannot.push({id: 'no-better', text: `“It detects walking.” It also said motion ${pct(quietShare)} of the time when nobody was walking, so catching ${pct(walking.share)} of walking means little.`});
    if (walking.seconds && !useless) can.push({id: 'caught', text: `It caught ${pct(walking.share)} of walking time in these recordings.` + (walking.range ? ` For more recordings like these, expect ${pct(walking.range[0])} to ${pct(walking.range[1])}.` : '')});
    if (walks.total && !useless) can.push({id: 'noticed', text: `It noticed ${walks.noticed} of ${plural(walks.total, 'walk')}` + (walks.delay == null ? '.' : `, half of them within ${walks.delay.toFixed(1)} seconds.`)});
    if (empty.seconds) {
      can.push({id: 'empty', text: empty.alarms ? `In ${span(empty.seconds)} of empty room it raised ${plural(empty.alarms, 'false alarm')}. The true rate is probably between ${rate(empty.range[0])} and ${rate(empty.range[1])}.`
        : `It stayed quiet through ${span(empty.seconds)} of empty room. The true rate could still be as high as ${rate(empty.range[1])}.`});
      if (empty.range[1] * 24 > 1) cannot.push({id: 'alarms', text: `“Less than one false alarm a day.” That takes about 72 hours of empty room with none. This is ${span(empty.seconds)}.`});
    } else cannot.push({id: 'no-empty', text: '“It doesn’t raise false alarms.” None of these recordings has an empty room.'});
    if (!walking.seconds) cannot.push({id: 'no-walking', text: '“It detects walking.” Nobody walks in these recordings.'});
    else if (walking.recordings < 5) cannot.push({id: 'spread', text: `“It works reliably.” Walking appears in ${plural(walking.recordings, 'recording')}. It takes at least five to show how much results vary.`});
    cannot.push({id: 'elsewhere', text: '“It works in any home.” These results cover the rooms, people and hardware in these recordings and nothing else.'});
    return {can, cannot};
  }

  /** How the trade-off moves as the trigger does. */
  function sweep(recordings, options, count = 40) {
    const usable = recordings.filter(r => r.score);
    if (!usable.length) return [];
    const all = usable.flatMap(r => r.score).filter(v => v > 0).sort((a, b) => a - b);
    if (!all.length) return [];
    const top = all[Math.floor((all.length - 1) * .995)], out = [];
    for (let i = 1; i <= count; i++) {
      const trigger = top * i / count, s = {w: [0, 0], q: [0, 0]};
      for (const r of usable) {
        const p = one(r, {skipAfter: 2, skipBefore: 1, ...options, trigger});
        for (const j of [0, 1]) { s.w[j] += p.time[WALKING][j]; s.q[j] += p.time[EMPTY][j] + p.time[STILL][j]; }
      }
      out.push({trigger, caught: s.w[1] ? s.w[0] / s.w[1] : 0, flagged: s.q[1] ? s.q[0] / s.q[1] : 0});
    }
    return out;
  }
  return {parse, score, sweep, answers, poisson, wilson, span, pct, rate, plural, median, EMPTY, STILL, WALKING, UNKNOWN};
})();
