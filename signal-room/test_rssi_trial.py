"""No radio, network, microphone, wall-clock sleeps or human data required."""
import contextlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import Mock, patch

import rssi_trial as r


class TrialTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.folder = self.root / "demo"

    def test_design(self):
        for session in (1, 2, 3):
            blocks = r.plan(session)
            self.assertEqual([sum(b-a for _, a, b, k in blocks if k == kind)
                              for kind in r.KINDS], [600, 120, 120])
            self.assertEqual(r.duration(session), 1081)
            self.assertEqual(blocks[0][1], 100)
            self.assertTrue(all(b[1]-a[2] == 20 for a, b in zip(blocks, blocks[1:])))

    def test_select_connected_only(self):
        wlan = Mock()
        wlan.interfaces.return_value = [(1, "FastConnect", False), (2, "FastConnect 6900", True)]
        self.assertEqual(r.choose(wlan, "fastconnect"), 2)
        with self.assertRaises(ValueError):
            r.choose(wlan, "0")
        wlan.interfaces.return_value.append((3, "FastConnect", True))
        with self.assertRaises(ValueError):
            r.choose(wlan, "FastConnect")
        self.assertEqual(r.choose(wlan, "2"), 3)

    def test_poll_no_backfill(self):
        t = [0.]
        def sleep(delta):
            t[0] += delta
        def read():
            if not t[0]:
                sleep(.16)
            return -60 if t[0] >= .25 else None
        rows = list(r.poll(read, 1, lambda: t[0], sleep))
        self.assertEqual(len(rows), 20)
        self.assertEqual([v[-1] for v in rows[:4]], ["late", "missed", "missed", "unavailable"])
        self.assertEqual(rows[-1][2], -60)
        self.assertFalse(any(r.valid(v) for v in [0, -121, -1.5, None, float("nan")]))

    def test_mock_capture_ledger(self):
        ticks = [0.]
        def sleep(seconds):
            ticks[0] += seconds
        def read():
            return -72 if ticks[0] < 70 else -71
        rows = r.poll(read, r.duration(1), lambda: ticks[0], sleep)
        r.record(self.folder, 1, r.REAL, rows)
        with self.assertRaisesRegex(ValueError, "Review block"):
            r.analyze(self.folder)
        data, counts = r.read_raw(self.folder / "raw.csv", 1, r.REAL)
        self.assertEqual(counts["ok"], 21620)
        self.assertEqual(data[0], (0., -72))
        self.assertEqual(data[-1][1], -71)
        self.assertEqual(ticks[0], 1081.)

    def test_reject_bad_raw(self):
        p = self.root / "raw.csv"
        for row in ["SIMULATION,1,0,0.01,0,ok", "SIMULATION,1,0,0.1,-51,ok",
                    "SIMULATION,1,0,0.01,-55,late", "SIMULATION,1,0,0.01,nan,ok",
                    "SIMULATION,1,1,0.01,-55,ok", "WINDOWS_RSSI,1,0,0.01,-55,ok",
                    "SIMULATION,1,0,0.01,-55,ok"]:
            p.write_text(",".join(r.RAW) + "\n" + row + "\n")
            with self.assertRaises(ValueError):
                r.read_raw(p, 1, r.SIM)

    def test_review_and_integrity(self):
        r.record(self.folder, 1, r.SIM, r.simulated(1))
        with self.assertRaises(FileExistsError):
            r.record(self.folder, 1, r.SIM, [])
        review = self.folder / "review.csv"
        review.write_text(review.read_text().replace("keep", "", 1))
        with self.assertRaisesRegex(ValueError, "Review block"):
            r.analyze(self.folder)
        (self.folder / "raw.csv").write_text("changed")
        with self.assertRaisesRegex(ValueError, "changed"):
            r.analyze(self.folder)

    def test_blank_is_not_negative(self):
        flags = r.replay([], 20)
        self.assertEqual(flags, [None] * 100)
        b = r.block_stats((1, 1, 19, "empty"), "keep", flags, [])
        m = r.summarize([b])["empty"]
        self.assertEqual(m["coverage"], 0)
        self.assertIsNone(m["false_alarms_per_hour"])
        self.assertIsNone(m["flagged_fraction"])
        self.assertIsNone(m["zero_event_upper95_per_hour"])

    def test_episode_boundaries_and_walks(self):
        flags = [0] * 120
        flags[8:25] = [1] * 17
        flags[50:55] = [1] * 5
        b = (1, 1, 21, "still")
        result = r.block_stats(b, "keep", flags, [])
        self.assertEqual((result["episodes"], result["flagged_s"]), (2, 3))
        b = (1, 1, 21, "walking")
        self.assertEqual(r.block_stats(b, "keep", flags, [])["delay_s"], .6)
        flags[4:6] = [1, 1]
        self.assertEqual(r.block_stats(b, "keep", flags, [])["outcome"], "already_on")
        flags[20:80] = [None] * 60
        self.assertEqual(r.block_stats(b, "keep", flags, [])["outcome"], "insufficient")
        self.assertEqual(r.block_stats(b, "exclude", flags, [])["outcome"], "exclude")

    def test_no_pooling_different_sources_or_duplicate_sessions(self):
        def run(session, source):
            return (dict(meta=dict(session=session, source=source)), [], [])
        for other in [run(2, r.REAL), run(1, r.SIM)]:
            with patch.object(r, "analyze", side_effect=[run(1, r.SIM), other]):
                with self.assertRaises(ValueError):
                    r.convert([1, 2], self.folder)

    def test_roundtrip_and_page_engine(self):
        r.record(self.folder, 1, r.SIM, r.simulated(1))
        out = self.root / "score"
        with contextlib.redirect_stdout(io.StringIO()):
            r.convert([self.folder], out)
        result = json.loads((out / "summary.json").read_text())
        self.assertEqual(result["source"], r.SIM)
        m = result["summary"]
        self.assertEqual(m["walking"]["walks"]["miss"], 1)
        self.assertEqual(m["empty"]["episodes"], 1)
        self.assertEqual(m["empty"]["scored_s"], 590)
        self.assertEqual(m["still"]["episodes"], 0)
        self.assertGreater(m["still"]["zero_event_upper95_per_hour"], 0)
        data = out / "SIMULATION-1.csv"
        self.assertIn("160.8,empty,\n", data.read_text())
        if not shutil.which("node"):
            return
        html = Path(__file__).resolve().parents[1] / "wifi-sensor-check" / "index.html"
        script = r"""
const fs = require("node:fs");
const page = fs.readFileSync(process.argv[1], "utf8");
const src = page.split('<script id="engine">')[1].split('</script>')[0];
const E = new Function(src + '\nreturn Engine;')();
const score = E.score([E.parse(fs.readFileSync(process.argv[2], "utf8"), 'test.csv')]);
console.log(JSON.stringify({empty:score.empty, still:score.still, walking:score.walking}));
"""
        actual = json.loads(subprocess.check_output(["node", "-e", script, str(html), str(data)]))
        for kind in r.KINDS:
            self.assertAlmostEqual(actual[kind]["seconds"], m[kind]["scored_s"])
            self.assertAlmostEqual(actual[kind]["flagged"], m[kind]["flagged_s"])
            self.assertEqual(actual[kind]["alarms"], m[kind]["episodes"])
