"""Tests for bench/real_recordings.py on tiny made-up files; no downloads."""
import json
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

    def test_edgesense_starts_at_the_first_idle_and_maps_phases(self):
        csi = "[" + "99 99 5 5 " + "3 4 " * 62 + "]"
        lines, t = [], 1000.0
        for idx, label, seconds in ((0, "settle", 1), (1, "idle", 2), (2, "cross", 1), (3, "return", 1), (4, "near", 1)):
            lines += [f"{t:.6f},MARK,{idx},{label}"] * 3
            for _ in range(seconds * 10):
                t += .1
                lines.append(f"{t - .05:.6f},1,2,CSI_DATA,AP,EC:94:CB:44:77:18,-71,11,1,4,0,1,1,0,0,0,0,-97,0,6,0,1,0,84,0,0,6,256,{csi}")
        path = self.root / "csi.csv"
        path.write_text("\n".join(lines) + "\n1001.05,RANGE,5,33,0\n")
        t, amps, labels, quiet = rr.load_edgesense(path)
        self.assertEqual(amps.shape, (50, 64))
        self.assertEqual(amps[0, :3].tolist(), [0, 0, 5])          # the two invalid carriers are blanked
        self.assertEqual([int((labels == k).sum()) for k in (rr.STILL, rr.MOVING, rr.UNSCORED)], [20, 20, 10])
        self.assertAlmostEqual(quiet, 2, places=1)

    def test_ufmg_keeps_the_controlled_window(self):
        data = ",".join(["3", "4"] * 4)
        (self.root / "session_C_empty_1.csv").write_text("timestamp_host,rssi,local_timestamp,data\n" + "".join(
            f'20260502T1405{20 + k // 10:02d}.{k % 10}00000,-43,{k * 100000},"[{data}]"\n' for k in range(100)))
        (self.root / "session_C_empty_1_meta.json").write_text(
            '{"timing": {"t1_condition_start": "2026-05-02T14:05:22-03:00", "t2_condition_end": "2026-05-02T14:05:27-03:00"}}')
        t, amps = rr.load_ufmg(self.root / "session_C_empty_1.csv")
        self.assertEqual((len(t), amps.shape[1]), (50, 4))
        self.assertAlmostEqual(t[-1] - t[0], 4.9)

    def test_mesh_trial_splits_links_and_labels_phases(self):
        folder = self.root / "T1_lab"
        (folder / "raw").mkdir(parents=True)
        (folder / "annotations.jsonl").write_text("".join(json.dumps(dict(start_ts=a, end_ts=b, fine_label=c)) + "\n" for a, b, c in (
            (100, 102, "empty_room"), (103, 105, "occupied_static"), (106, 108, "occupied_moving"))))
        (folder / "raw" / "csi_raw.jsonl").write_text("".join(json.dumps(dict(
            wall_ts=100 + k / 10, tx_mac=tx, rx_mac="B", iq_data=[[3, 4]] * 52)) + "\n" for k in range(80) for tx in "AC"))
        links = rr.load_mesh(folder)
        self.assertEqual(sorted(links), ["A>B", "C>B"])
        t, amps, labels = links["A>B"]
        self.assertEqual(amps.shape, (80, 52))
        self.assertEqual([int((labels == k).sum()) for k in (rr.EMPTY, rr.STILL, rr.MOVING, rr.UNSCORED)], [20, 20, 20, 20])

    def test_walks_are_counted_and_timed(self):
        rows = [(k, 2 if 10 <= k < 20 or 30 <= k < 40 else 1, True, 13 <= k < 22, 0.0) for k in range(50)]
        self.assertEqual(rr.walks(rows), [3, None])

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
