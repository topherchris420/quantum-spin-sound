"""Tests for bench/real_recordings.py on tiny made-up files; no downloads."""
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent / "bench"))
import real_recordings as rr


class RealRecordingTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.root = Path(self.dir.name)

    def test_presence_format(self):
        path = self.root / "s01.csv"
        path.write_text("# board note\nt_ms,rssi,label\n" + "".join(
            f"{1000 + 50 * k},-60,{k // 2}," + ",".join(["7"] * 64) + "\n" for k in range(4)))
        t, amps, labels = rr.load_presence(path)
        self.assertEqual(t.tolist(), [1.0, 1.05, 1.1, 1.15])
        self.assertEqual((amps.shape, labels.tolist()), ((4, 64), [0, 0, 1, 1]))

    def test_mislabelled_still_file(self):
        path = self.root / "s18_still_behind.csv"
        path.write_text("1000,-60,0," + ",".join(["7"] * 64) + "\n")
        self.assertEqual(rr.load_presence(path)[2].tolist(), [rr.STILL])

    def test_wallhack_clock_wraps(self):
        path = self.root / "w1.csv"
        data = ",".join(["3", "4"] * 64)
        stamps = [2**31 - 10000, -2**31, -2**31 + 10000]
        path.write_text("rssi,local_timestamp,data,class\n" + "".join(f'-50,{s},"[{data}]",2\n' for s in stamps)
                        + '-50,-2147463648,"[3,4,3,4]",2\n')      # a damaged packet is skipped
        t, amps, labels = rr.load_wallhack(path)
        np.testing.assert_allclose(t, [0, .01, .02])
        self.assertTrue(np.allclose(amps, 5))
        self.assertEqual(labels.tolist(), [rr.MOVING] * 3)

    def test_edges_of_blocks_are_not_scored(self):
        t = np.arange(0, 40, 1.0)
        labels = np.array([0] * 20 + [2] * 20)
        keep = rr.scored(t, labels)
        self.assertEqual(t[keep].tolist(), [*range(8, 17), *range(28, 37)])

    def test_summary_counts_time_and_onsets(self):
        rows = [(k, 0, True, m, 0.0) for k, m in enumerate([0, 1, 1, 0, 1])]
        s = rr.summary(rows)[0]
        self.assertAlmostEqual(s["share"], .6)
        self.assertEqual(s["onsets"], 2)


if __name__ == "__main__":
    unittest.main()
