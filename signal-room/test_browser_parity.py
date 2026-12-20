"""One shared set of seeded windows is evaluated by Python and the shipped JS."""
import json
from pathlib import Path
import subprocess
import unittest

import numpy as np

import server


def fixtures():
    n = server.N
    t = np.arange(n) / server.HZ
    drift = np.linspace(.1, .9, n)
    rng = np.random.default_rng(731)

    def slow():
        x = np.zeros(200 + n)
        for i, z in enumerate(rng.normal(size=len(x) - 1), 1):
            x[i] = .94 * x[i-1] + z
        x = x[-n:]
        return .5 + .08 * (x - x.mean()) / x.std()

    coupled = rng.uniform(.2, .8, n + 2 * server.MAX_LAG)
    a = coupled[15:15 + n]

    def pulse(x):
        return (.43 + .20*np.sin(2*np.pi*.91*x) + .12*np.sin(2*np.pi*1.47*x + .3)
                + .06*np.cos(2*np.pi*.39*x))

    for name, x, y, quality, lag in (
        ("flat", np.ones(n), a, "quiet / flat", None),
        ("drift only", drift, drift, "within chance", None),
        ("low variance", .5+.0001*np.sin(t), pulse(t), "quiet / flat", None),
        ("left boundary", a, coupled[30:], "observable lag", -500),
        ("right boundary", a, coupled[:n], "observable lag", 500),
        ("zero lag", a, a, "observable lag", 0),
        ("positive inverted", a, 1-coupled[8:8+n], "observable lag", 233),
        ("motion leads", pulse(t), pulse(t-7/30), "observable lag", 233),
        ("sound leads", pulse(t), pulse(t+8/30), "observable lag", -267),
        ("rhythm breaks", np.sin(2*np.pi*8.1*t), np.sin(2*np.pi*10.2*t+.8), "within chance", None),
        ("periodic rivals", np.sin(2*np.pi*2*t), np.sin(2*np.pi*2*(t-.2)), "ambiguous lag", None),
        ("shared ramp", drift+.24*(a-.5), drift+.24*(coupled[8:8+n]-.5), "observable lag", 233),
    ):
        yield dict(name=name,a=x.tolist(),b=y.tolist(),quality=quality,lag=lag)
    for i in range(48):
        yield dict(name=f"persistent null {i:02}",a=slow().tolist(),b=slow().tolist())


class BrowserParity(unittest.TestCase):
    def test_shared_windows(self):
        windows = list(fixtures())
        script = Path(__file__).with_name("check_browser_analysis.cjs")
        result = subprocess.run(
            ["node", str(script)], input=json.dumps(windows), text=True,
            capture_output=True, check=True, timeout=20,
        )
        actual = json.loads(result.stdout)
        self.assertEqual(len(actual), len(windows))
        null_raw, null_sync = [], []
        seen_phase = set()
        for window, js in zip(windows, actual):
            with self.subTest(window=window["name"]):
                py = server.analyze(window["a"], window["b"])
                self.assertEqual(js.keys(), py.keys())
                for field, value in py.items():
                    if field == "phase_deg" and value is not None:
                        self.assertIsNotNone(js[field])
                        self.assertEqual((js[field] - value) % 360, 0)
                    elif field in {"quality", "lag_ms", "phase_hz"} or value is None:
                        self.assertEqual(js[field], value, field)
                    else:
                        self.assertAlmostEqual(js[field], value, delta=1.01e-4, msg=field)
                if "quality" in window:
                    self.assertEqual(js["quality"], window["quality"])
                    self.assertEqual(js["lag_ms"], window["lag"])
                else:
                    null_raw.append(js["sync_raw"] >= .3)
                    null_sync.append(js["sync_score"] >= .3)
                seen_phase.add(js["phase_deg"] is None)
        self.assertEqual(seen_phase, {True, False})
        self.assertGreater(sum(null_raw), 24)
        self.assertLessEqual(sum(null_sync), 4)
