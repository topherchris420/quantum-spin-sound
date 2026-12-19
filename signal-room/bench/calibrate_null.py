#!/usr/bin/env python3
"""Regenerate CHANCE_TABLE in server.py: the 95th percentile of peak |r| for unrelated streams.

For 12,000 simulated pairs of UNRELATED five-second windows (150 samples at 30 Hz), each stream
drawn independently from white noise, AR(1) with phi 0-0.985, slow rhythms (0.15-1.2 Hz), AR(1)
plus rhythm, a Wi-Fi-style smoothed motion level and a held, stepped signal-strength trace, it
records Bartlett's variance inflation and the peak |r| over +/-15 lags (both exactly as
server.analyze computes them), bins pairs by log(inflation) and prints the 95th percentile per
bin, made non-decreasing. Paste the two printed arrays into server.py.

    python bench/calibrate_null.py            # well under a minute
"""
import sys
from pathlib import Path

import numpy as np
from scipy import signal as sps

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import server as s  # noqa: E402
from signals import draw  # noqa: E402


def sample(pairs, seed):
    rng = np.random.default_rng(seed)
    x, y = np.empty(pairs), np.empty(pairs)
    for i in range(pairs):
        a, b = draw(rng, s.N), draw(rng, s.N)
        x[i] = np.log(s.variance_inflation(sps.detrend(a), sps.detrend(b)))
        y[i] = np.abs(s.lagged_corr(a, b)).max()
    return x, y


def table(x, y, bins=14, q=95):
    edges = np.quantile(x, np.linspace(0, 1, bins + 1))
    cx, cy = [], []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (x >= lo) & (x <= hi)
        cx.append(float(np.median(x[m])))
        cy.append(float(np.percentile(y[m], q)))
    return np.array(cx), np.maximum.accumulate(np.array(cy))


if __name__ == "__main__":
    x, y = sample(12000, seed=2026)
    cx, cy = table(x, y)
    print("CHANCE_TABLE_LOG_INFLATION = np.array([" + ", ".join(f"{v:.3f}" for v in cx) + "])")
    print("CHANCE_TABLE_R95 = np.array([" + ", ".join(f"{v:.3f}" for v in cy) + "])")
