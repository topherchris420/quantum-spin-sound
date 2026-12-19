#!/usr/bin/env python3
"""Benchmark Signal Room's sync, lag and debate triggers on synthetic streams.

    python bench/benchmark.py                          # this server.py only
    python bench/benchmark.py --compare old/server.py  # before and after, same seeds
    python bench/benchmark.py --quick                  # fewer pairs and minutes

Every stream is simulated (see signals.py). Windows go straight to analyze(); debate tests run
the real Stream (30 Hz resampling, gap handling) and Trigger, one 33 ms tick at a time.
"""
import argparse
import importlib.util
import sys
import time
from pathlib import Path

import numpy as np
from scipy.signal import lfilter

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
import signals as sg  # noqa: E402

HZ = 30
N = 150


def load(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def unit(x):
    x = np.asarray(x, float)
    return (x - x.mean()) / max(x.std(), 1e-12)


# ------------------------------------------------------------ windows -----------

NULLS = {
    "white noise": lambda r, n: r.normal(size=n),
    "AR(1) 0.5": lambda r, n: sg.ar1(.5, n, r),
    "AR(1) 0.9": lambda r, n: sg.ar1(.9, n, r),
    "AR(1) 0.97": lambda r, n: sg.ar1(.97, n, r),
    "slow rhythms": lambda r, n: sg.rhythm(n, r),
    "Wi-Fi level": lambda r, n: sg.wifi_level(n, r),
    "signal-strength steps": lambda r, n: sg.rssi_steps(n, r),
    "1/f noise*": lambda r, n: sg.pink(n, r),
    "taps*": lambda r, n: sg.taps(n, r),
}
MIXED = {"Wi-Fi level vs AR(1) 0.9 mic": (NULLS["Wi-Fi level"], NULLS["AR(1) 0.9"]),
         "AR(1) 0.9 vs taps*": (NULLS["AR(1) 0.9"], NULLS["taps*"])}


def null_windows(engine, pairs, seed=11):
    rows = {}
    cases = {k: (g, g) for k, g in NULLS.items()} | MIXED
    for i, (name, (ga, gb)) in enumerate(cases.items()):
        rng = np.random.default_rng(seed + i)
        sync, lagged = [], 0
        for _ in range(pairs):
            m = engine.analyze(0.5 + 0.1 * unit(ga(rng, N)), 0.5 + 0.1 * unit(gb(rng, N)))
            sync.append(m["sync_score"])
            lagged += m["lag_ms"] is not None
        s = np.array(sync)
        rows[name] = (s.mean(), np.percentile(s, 95), (s >= .3).mean(), lagged / pairs)
    return rows


COUPLED = {
    "white noise": NULLS["white noise"],
    "AR(1) 0.9": NULLS["AR(1) 0.9"],
    "slow rhythms": NULLS["slow rhythms"],
    "Wi-Fi level": NULLS["Wi-Fi level"],
}


def coupled_windows(engine, pairs, seed=21, lags=(9,), rhos=(.5, .7, .9), families=COUPLED):
    rows = {}
    pad = 20
    for i, (name, g) in enumerate(families.items()):
        for rho in rhos:
            for lag in lags:
                rng = np.random.default_rng(seed + 100 * i + int(rho * 10) + lag)
                sync, hit, lagged = [], 0, 0
                for _ in range(pairs):
                    full = unit(g(rng, N + 2 * pad))
                    a = full[pad:pad + N]
                    led = full[pad - lag:pad - lag + N]          # b(t) = a(t - lag): A leads
                    own = unit(g(rng, N))
                    b = rho * led + np.sqrt(1 - rho ** 2) * own
                    m = engine.analyze(0.5 + 0.1 * a, 0.5 + 0.1 * unit(b))
                    sync.append(m["sync_score"])
                    if m["lag_ms"] is not None:
                        lagged += 1
                        hit += abs(m["lag_ms"] - 1000 * lag / HZ) <= 67
                s = np.array(sync)
                label = f"{name}, rho {rho}" + (f", lag {round(1000 * lag / HZ)} ms" if len(lags) > 1 else "")
                rows[label] = (s.mean(), (s >= .3).mean(), lagged / pairs, hit / pairs)
    return rows


# ------------------------------------------------------------ debates -----------

def long_ar(phi, n, rng):
    return lfilter([1], [1, -phi], rng.normal(size=n + 500))[500:]


def long_rhythm(n, rng):
    """A rhythm whose frequency wanders between 0.15 and 1.2 Hz, plus a little noise."""
    f = np.clip(.6 + .25 * unit(long_ar(.9995, n, rng)), .15, 1.2)
    return np.sin(np.cumsum(2 * np.pi * f / HZ)) + .3 * rng.normal(size=n)


def long_wifi(n, rng):
    return np.concatenate([sg.wifi_level(600, rng) for _ in range(n // 600 + 1)])[:n]


def run(engine, a, b):
    """Feed two 30 Hz streams through Stream and Trigger. Returns [(t, reason)] and tension trace."""
    stream, trigger = engine.Stream(), engine.Trigger()
    a = np.clip(0.5 + 0.1 * unit(a), 0, 1)
    b = np.clip(0.5 + 0.1 * unit(b), 0, 1)
    out, cost, sync = [], [], []
    for i in range(len(a)):
        t = i / HZ
        stream.ingest(dict(source="demo", a=float(a[i]), b=float(b[i]), t=t), t)
        c0 = time.perf_counter()
        m = stream.snapshot(t)
        reason = trigger.check(m, t)
        cost.append(time.perf_counter() - c0)
        if m["progress"] == 1:
            sync.append(m["sync_score"])
        if reason:
            out.append((t, reason))
    run.mean_sync = float(np.mean(sync)) if sync else 0.0
    return out, np.array(cost)


def kind(reason):
    text = reason if isinstance(reason, str) else str(reason)
    return "tension" if "tension" in text else "sync"


def per_min(events, k, minutes):
    return sum(kind(r) == k for _, r in events) / minutes


def null_debates(engine, minutes, seed=31):
    n = int(minutes * 60 * HZ)
    gens = {
        "white noise": lambda r: r.normal(size=n),
        "AR(1) 0.9": lambda r: long_ar(.9, n, r),
        "slow rhythms": lambda r: long_rhythm(n, r),
        "Wi-Fi level": lambda r: long_wifi(n, r),
        "1/f noise*": lambda r: sg.pink(n, r),
    }
    rows = {}
    for i, (name, g) in enumerate(gens.items()):
        rng = np.random.default_rng(seed + i)
        ev, _ = run(engine, g(rng), g(rng))
        rows[name] = (per_min(ev, "sync", minutes), per_min(ev, "tension", minutes))
    return rows


def steady_debates(engine, minutes, seed=41):
    n = int(minutes * 60 * HZ)
    rows = {}

    def coupled(rng, g, rho, lag=9):
        a = unit(g(rng, n + lag))
        return a[lag:], rho * a[:n] + np.sqrt(1 - rho ** 2) * unit(g(rng, n))

    def breath(rng):
        """One wandering ~0.25 Hz breath seen by both sensors, 200 ms apart (as in the Tribunal's bench)."""
        f = .25 + .1 * np.sin(np.arange(n + 6) / HZ / 40)
        base = np.sin(2 * np.pi * np.cumsum(f) / HZ)
        return base[6:] + .35 * rng.normal(size=n), base[:n] + .35 * rng.normal(size=n)

    cases = {
        "AR(1) 0.97, rho 0.9": lambda r: coupled(r, lambda rr, k: long_ar(.97, k, rr), .9),
        "AR(1) 0.9, rho 0.8": lambda r: coupled(r, lambda rr, k: long_ar(.9, k, rr), .8),
        "Wi-Fi level, rho 0.8": lambda r: coupled(r, lambda rr, k: long_wifi(k, rr), .8),
        "shared breath + own noise": breath,
    }
    for i, (name, g) in enumerate(cases.items()):
        rng = np.random.default_rng(seed + i)
        a, b = g(rng)
        ev, _ = run(engine, a, b)
        rows[name] = (run.mean_sync, per_min(ev, "sync", minutes), per_min(ev, "tension", minutes))
    return rows


def switching(engine, minutes, seed=51, period_s=15, rho=.9):
    """Coupling on for 15 s, off for 15 s. A switch counts if a sync debate fires within 6 s."""
    n = int(minutes * 60 * HZ)
    rng = np.random.default_rng(seed)
    a = unit(long_ar(.9, n + 9, rng))
    own = unit(long_ar(.9, n, rng))
    on = (np.arange(n) // (period_s * HZ)) % 2 == 1
    led = a[:n]
    a = a[9:]
    b = np.where(on, rho * led + np.sqrt(1 - rho ** 2) * own, own)
    ev, cost = run(engine, a, b)
    switches = [k * period_s for k in range(1, int(minutes * 60 // period_s))]
    sync_t = [t for t, r in ev if kind(r) == "sync"]
    hits, lat, used = 0, [], set()
    for s in switches:
        near = [t for t in sync_t if s <= t <= s + 6]
        if near:
            hits += 1
            lat.append(near[0] - s)
            used.update(near)
    stray = sum(t not in used for t in sync_t) / minutes
    return hits / len(switches), float(np.median(lat)) if lat else float("nan"), stray, cost


def jitter(engine, cycles=12, seed=61):
    """20 s of slow AR(1) 0.9, then 10 s with fast jitter added. Hit if tension fires within 6 s."""
    rng = np.random.default_rng(seed)
    quiet, busy = 20 * HZ, 10 * HZ
    parts_a, parts_b, onsets = [], [], []
    t = 0
    for _ in range(cycles):
        for parts in (parts_a, parts_b):
            slow = unit(long_ar(.9, quiet + busy, rng))
            jit = np.zeros(quiet + busy)
            tt = np.arange(busy) / HZ
            jit[quiet:] = 6 * np.sin(2 * np.pi * rng.uniform(8, 12) * tt) * (rng.random(busy) < .7)
            parts.append(slow + jit + .3 * rng.normal(size=quiet + busy))
        onsets.append((t + quiet) / HZ)
        t += quiet + busy
    ev, _ = run(engine, np.concatenate(parts_a), np.concatenate(parts_b))
    tens = [tt for tt, r in ev if kind(r) == "tension"]
    lat = []
    for o in onsets:
        near = [x for x in tens if o <= x <= o + 6]
        if near:
            lat.append(near[0] - o)
    return len(lat) / cycles, float(np.median(lat)) if lat else float("nan")


def hover(engine, minutes, seed=71):
    """Two white-noise envelopes: Signal Room's tension_index averages about 0.75 on them."""
    n = int(minutes * 60 * HZ)
    rng = np.random.default_rng(seed)

    a, b = rng.normal(size=n), rng.normal(size=n)
    ev, _ = run(engine, a, b)
    stream = engine.Stream()
    vals = []
    aa, bb = np.clip(.5 + .1 * unit(a), 0, 1), np.clip(.5 + .1 * unit(b), 0, 1)
    for i in range(0, min(n, 3 * 60 * HZ)):
        stream.ingest(dict(source="demo", a=float(aa[i]), b=float(bb[i]), t=i / HZ), i / HZ)
        if i % 15 == 0 and i > N:
            vals.append(stream.snapshot(i / HZ)["tension_index"])
    return per_min(ev, "tension", minutes), float(np.mean(vals))


# ------------------------------------------------------------ report ------------

def table(title, head, rows, fmt):
    print(f"\n### {title}\n")
    print("| " + " | ".join(head) + " |")
    print("|" + "---|" * len(head))
    for k, v in rows.items():
        print("| " + k + " | " + " | ".join(f(x) for f, x in zip(fmt, v)) + " |")


def two(x):
    return f"{x:.2f}"


def pct(x):
    return f"{100 * x:.0f}%"


def merge(before, after):
    return {k: (*before[k], *after[k]) for k in after} if before else after


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--compare", help="path to the old server.py")
    p.add_argument("--quick", action="store_true")
    args = p.parse_args()
    engines = [("after", load(HERE.parent / "server.py", "server_after"))]
    if args.compare:
        engines.insert(0, ("before", load(args.compare, "server_before")))
    pairs, cpairs, mins, smins = (150, 80, 2, 1.5) if args.quick else (600, 300, 10, 6)
    names = [n for n, _ in engines]

    def both(fn, *a, **kw):
        res = [fn(e, *a, **kw) for _, e in engines]
        return merge(res[0], res[1]) if len(res) == 2 else res[0]

    def head(cols):
        return ["case"] + [f"{n} {c}" for n in names for c in cols]

    r = both(null_windows, pairs)
    table(f"1. Unrelated pairs, one 5 s window ({pairs} pairs each; * = family not used to build the chance table)",
          head(["mean", "95th pct", ">= 0.3", "lag shown"]), r, [two, two, pct, pct] * len(names))

    r = both(coupled_windows, cpairs)
    table(f"2a. Detection power: B follows A by 300 ms ({cpairs} pairs each)",
          head(["mean sync", ">= 0.3", "lag shown", "lag +/-67 ms"]), r, [two, pct, pct, pct] * len(names))

    r = both(coupled_windows, cpairs, lags=(-6, 0, 14), rhos=(.7,), families={"AR(1) 0.9": COUPLED["AR(1) 0.9"]})
    table(f"2b. Lag accuracy at other lags, AR(1) 0.9, rho 0.7 ({cpairs} pairs each)",
          head(["mean sync", ">= 0.3", "lag shown", "lag +/-67 ms"]), r, [two, pct, pct, pct] * len(names))

    r = both(null_debates, mins)
    table(f"3a. Debates per minute on unrelated streams ({mins} min each)",
          head(["sync", "tension"]), r, [two, two] * len(names))

    r = both(steady_debates, smins)
    table(f"3b. Steady coupling ({smins} min each): every sync debate is a false alarm",
          head(["mean sync", "sync debates", "tension debates"]), r, [two, two, two] * len(names))

    rows = {"coupling switches caught": [], "median latency to debate (s)": [],
            "stray sync debates per min": [], "jitter onsets caught": [],
            "median latency to tension debate (s)": [],
            "tension debates per min while hovering": [], "mean tension while hovering": [],
            "ms per tick, mean": [], "ms per tick, 99th pct": []}
    for _, e in engines:
        hit, lat, stray, cost = switching(e, mins)
        jh, jl = jitter(e)
        hv, hm = hover(e, smins)
        for k, v in zip(rows, (hit, lat, stray, jh, jl, hv, hm, 1000 * cost.mean(), 1000 * np.percentile(cost, 99))):
            rows[k].append(v)
    fmts = [pct, two, two, pct, two, two, two, two, two]
    print(f"\n### 3c. Real events, chatter and cost ({mins} min of switching, 12 jitter onsets)\n")
    print("| measure | " + " | ".join(names) + " |")
    print("|---|" + "---|" * len(names))
    for (k, v), f in zip(rows.items(), fmts):
        print(f"| {k} | " + " | ".join(f(x) for x in v) + " |")


if __name__ == "__main__":
    main()
