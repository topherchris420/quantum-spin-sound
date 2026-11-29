import assert from "node:assert/strict";
import { test } from "node:test";
import { paths, studyNotes, studyStep } from "../src/lib/listening-study.ts";

test("the two paths derive distinct orders over the same six digits", () => {
  assert.deepEqual(paths["study-a"], [1, 4, 2, 8, 5, 7]);
  assert.deepEqual(paths["study-b"], [1, 2, 4, 8, 7, 5]);
});

test("only note order differs, with identical pitch inventory and spacing", () => {
  const a = studyNotes("study-a");
  const b = studyNotes("study-b");
  const frequencies = notes => notes.map(note => note.frequency);
  assert.notDeepEqual(frequencies(a), frequencies(b));
  assert.deepEqual(frequencies(a).sort((x, y) => x - y), frequencies(b).sort((x, y) => x - y));
  assert.deepEqual(a.map(note => note.offset), b.map(note => note.offset));
  assert.deepEqual(a.map(note => note.duration), b.map(note => note.duration));
  assert.equal(a[5].offset, studyStep * 5);
  assert.ok(a.every(note => note.duration < studyStep && note.frequency >= 261 && note.frequency <= 600));
});
