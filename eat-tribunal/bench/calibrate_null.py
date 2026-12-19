#!/usr/bin/env python3
"""Regenerate CHANCE_TABLE in server.py: the 95th percentile of peak |r| for unrelated streams.

For 12,000 simulated pairs of UNRELATED 5 s windows (150 samples at 30 Hz), drawn from white
noise, AR(1) processes with independent phi in 0-0.985, slow rhythms (0.15-1.2 Hz) and mixtures,
it records Bartlett's variance inflation and the peak |r| over +/-30 lags (both computed exactly as
server.analyze does), bins pairs by log(inflation) and prints the 95th percentile per bin (made
non-decreasing). Paste the two printed arrays into server.py.

    python bench/calibrate_null.py            # about a minute
"""
import sys
from pathlib import Path

import numpy as np
from scipy import signal as sps

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server as s  # noqa: E402

N, L, HZ = s.BUFFER_LEN, int(s.MAX_LAG_S * s.SAMPLE_HZ), s.SAMPLE_HZ


def ar1(phi, n, rng, burn=400):
    e = rng.normal(size=n + burn)
    x = np.empty(n + burn)
    x[0] = e[0]
    for i in range(1, n + burn):
        x[i] = phi * x[i - 1] + e[i]
    return x[burn:]


def rhythm(n, rng):
    t = np.arange(n) / HZ
    f = rng.uniform(0.15, 1.2, 2)
    ph = rng.uniform(0, 2 * np.pi, 2)
    return np.sin(2 * np.pi * f[0] * t + ph[0]) + 0.5 * np.sin(2 * np.pi * f[1] * t + ph[1]) + rng.uniform(0.1, 0.6) * rng.normal(size=n)


def draw(rng):
    k = rng.integers(4)
    if k == 0:
        return rng.normal(size=N)
    if k == 1:
        return ar1(rng.uniform(0, 0.985), N, rng)
    if k == 2:
        return rhythm(N, rng)
    return ar1(rng.uniform(0.8, 0.99), N, rng) + rng.uniform(0.2, 1.0) * rhythm(N, rng)


def sample(pairs, seed):
    rng = np.random.default_rng(seed)
    x, y = np.empty(pairs), np.empty(pairs)
    for i in range(pairs):
        a, b = sps.detrend(draw(rng)), sps.detrend(draw(rng))
        x[i] = np.log(s.variance_inflation(a, b))
        y[i] = np.abs(s.lagged_pearson(a, b, L)[1]).max()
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
