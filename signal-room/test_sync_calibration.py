"""The chance-corrected sync score and the debate triggers built on it (bench/RESULTS.md)."""
import unittest

import numpy as np

import server


def ar1(phi, n, rng):
    x = np.zeros(n + 300)
    e = rng.normal(size=n + 300)
    for i in range(1, n + 300):
        x[i] = phi * x[i - 1] + e[i]
    return x[300:]


def scaled(x):
    return .5 + .1 * (x - x.mean()) / x.std()


def feed(trigger, values, start=0.0, key="sync_score", base=None):
    base = base or dict(quality="observable lag", progress=1, tension_index=.2, sync_score=.1)
    out = []
    for k, v in enumerate(values):
        t = start + k / 30
        reason = trigger.check(dict(base, **{key: v}), t)
        if reason:
            out.append((round(t, 2), reason))
    return out


class ChanceTests(unittest.TestCase):
    def test_table_is_ordered(self):
        self.assertTrue(np.all(np.diff(server.CHANCE_TABLE_LOG_INFLATION) > 0))
        self.assertTrue(np.all(np.diff(server.CHANCE_TABLE_R95) >= 0))
        self.assertEqual(server.CHANCE_TABLE_LOG_INFLATION.size, server.CHANCE_TABLE_R95.size)

    def test_unrelated_slow_streams_mostly_read_as_chance(self):
        rng = np.random.default_rng(7)
        raw, sync, lags = [], [], 0
        for _ in range(150):
            m = server.analyze(scaled(ar1(.9, 150, rng)), scaled(ar1(.9, 150, rng)))
            raw.append(m["sync_raw"])
            sync.append(m["sync_score"])
            lags += m["lag_ms"] is not None
        self.assertGreater(np.mean(np.array(raw) >= .3), .5)    # the old score called most of these synced
        self.assertLess(np.mean(np.array(sync) >= .3), .08)
        self.assertLess(lags / 150, .15)
        self.assertGreater(np.mean([server.analyze(scaled(ar1(.9, 150, rng)), scaled(ar1(.9, 150, rng)))["chance_r"]
                                    for _ in range(20)]), .3)

    def test_strong_coupling_still_reads_high_with_its_lag(self):
        rng = np.random.default_rng(9)
        for lag in (-9, 0, 9, 14):
            with self.subTest(lag=lag):
                full = ar1(.9, 190, rng)
                a = full[20:170]
                b = .95 * full[20 - lag:170 - lag] + .31 * ar1(.9, 150, rng) * full.std() / 2.3
                m = server.analyze(scaled(a), scaled(b))
                self.assertGreater(m["sync_score"], .6)
                self.assertEqual(m["quality"], "observable lag")
                self.assertLessEqual(abs(m["lag_ms"] - 1000 * lag / 30), 67)

    def test_shared_drift_is_not_shared_motion(self):
        rng = np.random.default_rng(3)
        ramp = np.linspace(0, 1, 150)
        m = server.analyze(.2 + .5 * ramp + .03 * rng.normal(size=150),
                           .3 + .4 * ramp + .03 * rng.normal(size=150))
        self.assertLess(m["sync_score"], .2)

    def test_weak_match_reports_no_lag(self):
        rng = np.random.default_rng(12)
        m = server.analyze(scaled(rng.normal(size=150)), scaled(rng.normal(size=150)))
        self.assertEqual(m["quality"], "within chance")
        self.assertIsNone(m["lag_ms"])
        self.assertEqual(m["phase_lag"], .5)
        self.assertIsNone(m["phase_deg"])

    def test_snapshot_carries_the_new_fields(self):
        s = server.Stream()
        rng = np.random.default_rng(1)
        for j in range(160):
            s.ingest(dict(source="demo", a=float(rng.uniform(.3, .7)), b=float(rng.uniform(.3, .7)), t=j / 30), j / 30)
        m = s.snapshot(159 / 30)
        for key in ("chance_r", "sync_raw", "sync_score", "correlation"):
            self.assertIn(key, m)
        self.assertIsNotNone(m["chance_r"])


class TriggerTests(unittest.TestCase):
    def test_wandering_between_middling_values_does_not_fire(self):
        g = server.Trigger()
        wobble = [.45 + .45 * (k // 15 % 2) for k in range(30 * 20)]  # 0.45 <-> 0.90 every 0.5 s
        self.assertEqual(feed(g, wobble), [])
        swing = [.3 + .6 * (k // 45 % 2) for k in range(30 * 20)]     # 0.30 <-> 0.90 every 1.5 s
        self.assertEqual(feed(server.Trigger(), swing), [])

    def test_fall_from_evidence_to_none_fires_once_then_rearms(self):
        g = server.Trigger()
        events = feed(g, [.9] * 60 + [.05] * 120)
        self.assertEqual(len(events), 1)
        self.assertIn("fell", events[0][1])
        events = feed(g, [.05] * 60 + [.9] * 120, start=8)
        self.assertEqual(len(events), 1)
        self.assertIn("rose", events[0][1])

    def test_one_tick_spike_does_not_fire(self):
        g = server.Trigger()
        self.assertEqual(feed(g, [.05] * 60 + [1.0] + [.05] * 60), [])

    def test_tension_hovering_fires_once_until_two_calm_seconds(self):
        g = server.Trigger()
        hover = [.76 if k % 4 else .62 for k in range(30 * 30)]
        events = feed(g, hover, key="tension_index")
        self.assertEqual(len(events), 1)
        events = feed(g, [.5] * 45 + [.8] * 30, start=30, key="tension_index")  # 1.5 s calm is not enough
        self.assertEqual(events, [])
        events = feed(g, [.5] * 70 + [.8] * 30, start=40, key="tension_index")  # 2.3 s calm re-arms
        self.assertEqual(len(events), 1)

    def test_tension_crossing_in_cooldown_fires_when_it_ends(self):
        g = server.Trigger()
        events = feed(g, [.05] * 60 + [.9] * 60, base=dict(quality="observable lag", progress=1,
                                                           tension_index=.2, sync_score=.1))
        fired_at = events[0][0]
        base = dict(quality="observable lag", progress=1, tension_index=.2, sync_score=.9)
        events = feed(g, [.8] * 300, start=4.1, key="tension_index", base=base)
        self.assertEqual(len(events), 1)
        self.assertAlmostEqual(events[0][0], fired_at + server.Trigger.COOLDOWN_S, delta=.05)

    def test_nothing_fires_until_the_window_is_full(self):
        g = server.Trigger()
        base = dict(quality="filling five-second window", progress=.6, tension_index=.9, sync_score=.1)
        self.assertEqual(feed(g, [.05] * 30 + [.9] * 90, base=base), [])


if __name__ == "__main__":
    unittest.main()
