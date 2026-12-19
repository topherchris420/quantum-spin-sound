import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const read = (path) => readFileSync(new URL(path, import.meta.url), "utf8");

test("instruments page is routed and linked from the studio", () => {
  assert.match(read("../src/App.tsx"), /path="\/instruments"/);
  assert.match(read("../src/pages/Index.tsx"), /to="\/instruments"/);
});

test("instruments page covers both instruments and the hardware limits", () => {
  const page = read("../src/pages/Instruments.tsx");
  for (const token of [
    'id="eat-tribunal"',
    'id="signal-room"',
    "python server.py --open",
    "python3.12 launch.py",
    "Try Signal Room.html",
    "can’t capture Wi-Fi channel data",
    "where the people present know it’s running",
    "ESP32",
  ]) {
    assert.ok(page.includes(token), `missing ${token}`);
  }
});

test("direct visits to /instruments are served the app", () => {
  const config = JSON.parse(read("../vercel.json"));
  assert.ok(config.rewrites.some((r) => r.destination === "/index.html"));
});
