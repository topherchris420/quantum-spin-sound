// node --test engine.test.mjs
import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const html = readFileSync(new URL('./index.html', import.meta.url), 'utf8');
const source = html.match(/<script id="engine">([\s\S]*?)<\/script>/)[1];
const E = new Function(source + '\nreturn Engine;')();

const near = (a, b, tol = 1e-9) => assert.ok(Math.abs(a - b) <= tol, `${a} is not within ${tol} of ${b}`);
/** One row a second. truth: e empty, s still, w walking, - not known. sensor: 1 or 0. */
const rec = (truth, sensor, name = 'a.csv') => E.parse('time,truth,sensor\n' + [...truth].map((c, i) =>
  `${i},${{e: 'empty', s: 'still', w: 'walking', '-': ''}[c]},${sensor[i]}`).join('\n'), name);
const plain = {skipAfter: 0, skipBefore: 0};

test('reads a simple file', () => {
  const r = rec('eeww', '0011');
  assert.deepEqual(r.truth, [0, 0, 2, 2]);
  assert.deepEqual(r.sensor, [0, 0, 1, 1]);
  assert.equal(r.step, 1);
});
test('reads other column names, separators and words', () => {
  const r = E.parse('Timestamp;Ground truth;Prediction\n0;Nobody;no motion\n1;sitting;off\n2;Moving;TRUE\n', 'b.csv');
  assert.deepEqual([r.truth, r.sensor], [[0, 1, 2], [0, 0, 1]]);
});
test('reads milliseconds, clock times and dates', () => {
  const t = (head, a, b) => { const r = E.parse(`${head},truth,sensor\n${a},empty,0\n${b},empty,0\n`, 'c.csv'); return r.t[1] - r.t[0]; };
  near(t('time_ms', 1000, 1500), .5);
  near(t('time', 1790823676000, 1790823676250), .25);
  near(t('time', '23:59:59.5', '00:00:00.5'), 1);
  near(t('time', '2026-12-22T10:00:00Z', '2026-12-22T10:00:02Z'), 2);
});
test('0 and 1 as truth mean no movement and movement, and it says so', () => {
  const r = E.parse('time,truth,sensor\n0,0,0\n1,1,1\n', 'd.csv');
  assert.deepEqual(r.truth, [0, 2]);
  assert.match(r.notes.join(' '), /1 as walking/);
});
test('names the line and the word it cannot read', () => {
  assert.throws(() => E.parse('time,truth,sensor\n0,empty,0\n1,dancing,1\n', 'e.csv'), /line 3.*dancing/i);
  assert.throws(() => E.parse('a,b,c\n1,2,3\n', 'e.csv'), /time/i);
  assert.throws(() => E.parse('', 'e.csv'), /empty/i);
  assert.throws(() => E.parse('time,truth,sensor\n', 'e.csv'), /no rows/i);
});
test('a sensor column of readings becomes a score that needs a trigger', () => {
  const r = E.parse('time,truth,sensor\n0,empty,0.02\n1,walking,0.4\n2,walking,0.9\n', 'f.csv');
  assert.deepEqual(r.score, [.02, .4, .9]);
  assert.equal(r.sensor, null);
});
test('a file of changes holds each row until the next', () => {
  const r = E.parse('time,truth,sensor\n0,empty,0\n100,walking,0\n103,walking,1\n160,empty,0\n400,empty,0\n', 'g.csv');
  assert.equal(r.changes, true);
  const s = E.score([r], plain);
  near(s.walking.seconds, 60); near(s.walking.share, 57 / 60); near(s.empty.seconds, 340);
});
test('a gap in the recording is not scored', () => {
  const rows = [...Array(20).keys()].map(i => `${i < 10 ? i : i + 600},empty,0`).join('\n');
  const s = E.score([E.parse('time,truth,sensor\n' + rows, 'h.csv')], plain);
  near(s.empty.seconds, 20, 1.01);
  near(s.gapSeconds, 600, 1.01);
});
test('counts time, walks and delays', () => {
  const s = E.score([rec('eeeewwwwwweeeewwww', '000000111100000000')], plain);
  near(s.walking.share, .4);
  assert.deepEqual([s.walks.noticed, s.walks.total, s.walks.delay], [1, 2, 2]);
  assert.equal(s.empty.alarms, 0);
});
test('seconds around a change are left out of the shares, not out of the delay', () => {
  const s = E.score([rec('eeeewwwwwwwwww', '00001111111111')], {skipAfter: 2, skipBefore: 1});
  near(s.walking.seconds, 8);          // the last row is the end of the file, not a change
  near(s.empty.seconds, 3);            // the first row is the start of the file, not a change
  assert.equal(s.walks.delay, 0);
});
test('a sensor stuck on is a false alarm and is called out', () => {
  const s = E.score([rec('eeeeeeeeeewwwwwwwwwweeeeeeeeee', '1'.repeat(30))], plain);
  assert.equal(s.empty.share, 1);
  assert.equal(s.empty.alarms, 2);
  assert.equal(s.walks.alreadyOn, 1);
  assert.equal(s.walks.delay, null);
  assert.ok(s.cannot.some(x => x.id === 'no-better'));
  assert.ok(!s.can.some(x => x.id === 'caught'));
});
test('one long false alarm counts once, two short ones count twice', () => {
  assert.equal(E.score([rec('eeeeeeee', '01111110')], plain).empty.alarms, 1);
  assert.equal(E.score([rec('eeeeeeee', '01100110')], plain).empty.alarms, 2);
});
test('no false alarms in a short test still leaves room for many', () => {
  const s = E.score([rec('e'.repeat(1080), '0'.repeat(1080))], plain);
  near(s.empty.perHour, 0);
  near(s.empty.range[1], 2.9957 / .3, .01);
  assert.ok(s.cannot.some(x => x.id === 'alarms' && /72 hours/.test(x.text)));
});
test('ranges match published tables', () => {
  const p = E.poisson(5); near(p[0], 1.6235, .001); near(p[1], 11.6683, .001);
  const w = E.wilson(20, 20); near(w[0], .8389, .001); near(w[1], 1);
});
test('the range over recordings is repeatable and needs five of them', () => {
  const some = k => [...Array(k).keys()].map(i => rec('eeee' + 'w'.repeat(20), '0000' + '1'.repeat(i * 2) + '0'.repeat(20 - i * 2), i + '.csv'));
  assert.equal(E.score(some(4), plain).walking.range, null);
  const a = E.score(some(8), plain).walking.range, b = E.score(some(8), plain).walking.range;
  assert.deepEqual(a, b);
  assert.ok(a[0] < .35 && a[1] > .35 && a[0] > .1 && a[1] < .6, a);
});
test('moving the trigger rescoring turns the run into tuning', () => {
  const r = E.parse('time,truth,score\n' + [...'eeeewwww'].map((c, i) => `${i},${c === 'e' ? 'empty' : 'walking'},${[1, 2, 1, 2, 5, 9, 6, 4][i]}`).join('\n'), 'i.csv');
  near(E.score([r], {...plain, trigger: 8}).walking.share, .5);      // on at 8, off below 8 x 0.707
  const s = E.score([r], {...plain, trigger: 5, tuned: true});
  near(s.walking.share, 1);
  assert.ok(s.cannot.some(x => x.id === 'tuned'));
});
test('the sweep trades walking against false alarms', () => {
  const r = E.parse('time,truth,score\n' + [...'eeeewwww'].map((c, i) => `${i},${c === 'e' ? 'empty' : 'walking'},${[1, 2, 1, 2, 5, 9, 6, 4][i]}`).join('\n'), 'i.csv');
  const c = E.sweep([r], plain, 9);
  assert.ok(c.length >= 5 && c[0].caught >= c.at(-1).caught && c[0].flagged >= c.at(-1).flagged);
});
test('says what is missing', () => {
  const s = E.score([rec('wwwwwwww', '11111111')], plain);
  assert.equal(s.empty.seconds, 0);
  assert.equal(s.empty.perHour, null);
  assert.ok(s.cannot.some(x => x.id === 'no-empty'));
  assert.ok(E.score([rec('eeee', '0000')], plain).cannot.some(x => x.id === 'no-walking'));
});
