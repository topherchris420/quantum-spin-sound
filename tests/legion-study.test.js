import assert from "node:assert/strict";
import { test } from "node:test";
import {
  legionMidi, legionNotes, legionPaths, legionSource, legionSpirits, legionStep,
  shuffledOrder, SHUFFLE_SEED,
} from "../src/lib/legion-study.ts";

const pitches = notes => notes.map(note => note.frequency);

test("the counts are the Goetia's seventy-two, pinned to Vanta's checked data", () => {
  assert.equal(legionSpirits.length, 72);
  assert.deepEqual(legionSpirits.map(s => s.n), Array.from({ length: 72 }, (_, i) => i + 1));
  const legions = Object.fromEntries(legionSpirits.map(s => [s.name, s.legions]));
  assert.equal(legions.Bael, 66);
  assert.equal(legions.Paimon, 200);
  assert.equal(legions.Bifrons, 6);
  assert.equal(legions.Ose, 30);
  assert.equal(legions.Belial, 50);
  assert.equal(legionSpirits.reduce((sum, s) => sum + s.legions, 0), 2645);
  assert.equal(legionSource.sha256, "426916d7b206a97927835243cf8677968a4f3e257727735f9bd908cfd8dd86f9");
});

test("the shuffle is a fixed permutation of all seventy-two", () => {
  const shuffled = legionPaths["legions-shuffled"];
  assert.deepEqual([...shuffled].sort((a, b) => a - b), Array.from({ length: 72 }, (_, i) => i));
  assert.deepEqual(shuffled, shuffledOrder(SHUFFLE_SEED));
  assert.deepEqual(shuffledOrder(SHUFFLE_SEED), shuffledOrder(SHUFFLE_SEED));
  assert.notDeepEqual(shuffled, legionPaths["legions-book"]);
  assert.notDeepEqual(shuffledOrder(SHUFFLE_SEED), shuffledOrder(SHUFFLE_SEED + 1));
  const unmoved = shuffled.filter((index, position) => index === position);
  assert.deepEqual(unmoved.map(index => legionSpirits[index].name), ["Forneus"], "only Forneus keeps its place");
});

test("only order differs: same pitches, spacing and length in both phrases", () => {
  const book = legionNotes("legions-book");
  const shuffled = legionNotes("legions-shuffled");
  assert.equal(book.length, 72);
  assert.notDeepEqual(pitches(book), pitches(shuffled));
  assert.deepEqual(pitches(book).sort((x, y) => x - y), pitches(shuffled).sort((x, y) => x - y));
  assert.deepEqual(book.map(note => note.offset), shuffled.map(note => note.offset));
  assert.deepEqual(book.map(note => note.duration), shuffled.map(note => note.duration));
  assert.equal(book[71].offset, legionStep * 71);
  assert.ok(book.every(note => note.duration < legionStep));
});

test("larger counts sound higher, from G3 to G5", () => {
  assert.equal(legionMidi(6), 55);
  assert.equal(legionMidi(200), 79);
  const counts = [...new Set(legionSpirits.map(s => s.legions))].sort((a, b) => a - b);
  counts.forEach((count, i) => i && assert.ok(legionMidi(count) >= legionMidi(counts[i - 1])));
  const frequencies = pitches(legionNotes("legions-book"));
  assert.ok(Math.min(...frequencies) > 195 && Math.max(...frequencies) < 785);
  assert.equal(counts.length, 21);
  assert.equal(new Set(counts.map(legionMidi)).size, 14, "21 distinct counts land on 14 distinct pitches");
});
