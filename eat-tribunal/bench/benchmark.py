#!/usr/bin/env python3
"""Calibration benchmark for the E.A.T. Cymatic Tribunal lead-lag engine and debate triggers.

Runs the same synthetic scenarios against one or more versions of server.py and prints a
markdown report. Nothing here touches a camera, a microphone or the network.

    python bench/benchmark.py                                   # current server.py
    python bench/benchmark.py --compare old_server.py           # before / after table
    git show aec97de:eat-tribunal/server.py > /tmp/server_v1.py # the December 19 version

Scenarios (all streams are scaled like normalized sensor levels, 0.5 +/- 0.1, so the
activity gate is fully open and only the correlation logic is measured):

  1. False synchronization   600 unrelated pairs per noise type, one 5 s window each
  2. Detection power         300 truly coupled pairs (b follows a by 300 ms) per strength
  3. Trigger behaviour       minutes of streamed ticks through engine + trigger detector:
                              false debates on unrelated streams, hits and latency when
                              coupling switches on or off or jitter starts, and chatter
                              when tension hovers near 0.75
  4. Cost                    milliseconds per 33 ms tick
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
import time
from pathlib import Path

import numpy as np

HZ = 30
N = 150
HERE = Path(__file__).resolve().parent


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------------- signals
def ar1(phi: float, n: int, rng, burn: int = 400) -> np.ndarray:
    e = rng.normal(size=n + burn)
    x = np.empty(n + burn)
    x[0] = e[0]
    for i in range(1, n + burn):
        x[i] = phi * x[i - 1] + e[i]
    return x[burn:]


def rhythm(n: int, rng) -> np.ndarray:
    """Two unrelated slow oscillations (breath / sway range, 0.15-1.2 Hz) plus noise."""
    t = np.arange(n) / HZ
    f = rng.uniform(0.15, 1.2, 2)
    ph = rng.uniform(0, 2 * np.pi, 2)
    return np.sin(2 * np.pi * f[0] * t + ph[0]) + 0.5 * np.sin(2 * np.pi * f[1] * t + ph[1]) + 0.3 * rng.normal(size=n)


NULLS = {
    "white noise": lambda n, rng: rng.normal(size=n),
    "AR(1) 0.5": lambda n, rng: ar1(0.5, n, rng),
    "AR(1) 0.9": lambda n, rng: ar1(0.9, n, rng),
    "AR(1) 0.97": lambda n, rng: ar1(0.97, n, rng),
    "slow rhythms": rhythm,
}


def scale(x: np.ndarray) -> np.ndarray:
    return 0.5 + 0.1 * (x - x.mean()) / (x.std() + 1e-12)


def coupled_pair(gen, rho: float, delay: int, n: int, rng):
    base = gen(n + delay, rng)
    other = gen(n + delay, rng)
    a = base[delay:]
    b = rho * base[:n] / base.std() + np.sqrt(1 - rho ** 2) * other[:n] / other.std()
    return a, b                                    # b(t) = rho * a(t - delay) + independent


# ---------------------------------------------------------------------------------- 1 and 2
def window_null(mod, seed=1, pairs=600) -> dict:
    out = {}
    for name, gen in NULLS.items():
        rng = np.random.default_rng(seed)
        s = np.array([mod.analyze(scale(gen(N, rng)), scale(gen(N, rng)))["sync_score"] for _ in range(pairs)])
        out[name] = {"mean": float(s.mean()), "p95": float(np.percentile(s, 95)),
                     "share_ge_0.3": float(np.mean(s >= 0.3))}
    return out


def window_power(mod, seed=2, pairs=300) -> dict:
    out = {}
    delay = 9                                      # 300 ms, motion leads
    for gname, gen in (("AR(1) 0.9", NULLS["AR(1) 0.9"]), ("slow rhythms", rhythm)):
        for rho in (0.5, 0.7, 0.9):
            rng = np.random.default_rng(seed)
            sync, lagerr = [], []
            for _ in range(pairs):
                a, b = coupled_pair(gen, rho, delay, N, rng)
                m = mod.analyze(scale(a), scale(b))
                sync.append(m["sync_score"])
                lagerr.append(abs(m["lag_ms"] - 300.0))
            sync, lagerr = np.array(sync), np.array(lagerr)
            out[f"{gname}, rho {rho}"] = {"mean": float(sync.mean()), "share_ge_0.3": float(np.mean(sync >= 0.3)),
                                          "lag_within_67ms": float(np.mean(lagerr <= 67))}
    return out


# ---------------------------------------------------------------------------------- 3
def run_stream(mod, a: np.ndarray, b: np.ndarray):
    eng, det = mod.LeadLagEngine(), mod.TriggerDetector()
    fires, costs = [], []
    for i in range(a.size):
        t = i / HZ
        t0 = time.perf_counter()
        m = eng.step(float(a[i]), float(b[i]))
        costs.append(time.perf_counter() - t0)
        if m.get("ready"):
            if _takes_full(det.update):
                r = det.update(t, m["sync_score"], m["tension_index"], full=bool(m.get("full", True)))
            else:
                r = det.update(t, m["sync_score"], m["tension_index"])
            if r:
                fires.append((t, r["kind"]))
    return fires, np.array(costs)


def _takes_full(fn) -> bool:
    import inspect
    return "full" in inspect.signature(fn).parameters


def false_debates(mod, minutes=10, seed=3) -> dict:
    out = {}
    n = int(minutes * 60 * HZ)
    for name in ("white noise", "AR(1) 0.9", "slow rhythms"):
        rng = np.random.default_rng(seed)
        if name == "slow rhythms":                 # rhythms that wander in tempo, independently
            def wander(rng):
                f = 0.2 + 0.8 * np.abs(np.cumsum(rng.normal(0, 0.002, n)) + rng.uniform(0.2, 1.0))
                return np.sin(2 * np.pi * np.cumsum(f) / HZ) + 0.3 * rng.normal(size=n)
            a, b = wander(rng), wander(rng)
        else:
            a, b = NULLS[name](n, rng), NULLS[name](n, rng)
        fires, _ = run_stream(mod, scale(a), scale(b))
        kinds = {k: sum(1 for _, kk in fires if kk == k) for k in ("sync_shift", "tension")}
        out[name] = {"debates_per_min": len(fires) / minutes, **{f"{k}_per_min": v / minutes for k, v in kinds.items()}}
    return out


def switching(mod, cycles=12, seed=4) -> dict:
    """20 s coupled (rho 0.9, motion leads by 300 ms) then 20 s unrelated, repeated."""
    rng = np.random.default_rng(seed)
    seg = 20 * HZ
    a_parts, b_parts, switches = [], [], []
    for c in range(cycles):
        a1, b1 = coupled_pair(NULLS["AR(1) 0.9"], 0.9, 9, seg, rng)
        a2, b2 = NULLS["AR(1) 0.9"](seg, rng), NULLS["AR(1) 0.9"](seg, rng)
        for a, b in ((a1, b1), (a2, b2)):
            switches.append(sum(len(x) for x in a_parts) / HZ)
            a_parts.append(a / a.std())
            b_parts.append(b / b.std())
    a, b = scale(np.concatenate(a_parts)), scale(np.concatenate(b_parts))
    fires, _ = run_stream(mod, a, b)
    switches = switches[1:]                        # the first segment start is not a change
    hits, lat = 0, []
    matched = set()
    for s in switches:
        after = [t for t, k in fires if k == "sync_shift" and s <= t <= s + 8.0]
        if after:
            hits += 1
            lat.append(after[0] - s)
            matched.add(after[0])
    stray = sum(1 for t, k in fires if k == "sync_shift" and t not in matched)
    minutes = a.size / HZ / 60
    return {"switches": len(switches), "hit_rate": hits / len(switches),
            "median_latency_s": float(np.median(lat)) if lat else None,
            "stray_sync_debates_per_min": stray / minutes}


def jitter_onsets(mod, cycles=12, seed=5) -> dict:
    """20 s of smooth coupled motion, then 6 s of shared tremor (jitter), repeated."""
    rng = np.random.default_rng(seed)
    a_parts, b_parts, onsets, t = [], [], [], 0.0
    for c in range(cycles):
        a1, b1 = coupled_pair(NULLS["AR(1) 0.97"], 0.9, 3, 20 * HZ, rng)
        a1, b1 = a1 / a1.std(), b1 / b1.std()
        k = 6 * HZ
        a2, b2 = coupled_pair(NULLS["AR(1) 0.97"], 0.9, 3, k, rng)
        tremor = 2.0 * np.sign(np.sin(2 * np.pi * 9.0 * np.arange(k) / HZ))
        a2 = a2 / a2.std() + tremor + 1.5 * rng.normal(size=k)
        b2 = b2 / b2.std() + tremor + 1.5 * rng.normal(size=k)
        a_parts += [a1, a2]
        b_parts += [b1, b2]
        onsets.append(t + 20.0)
        t += 26.0
    a = np.concatenate(a_parts)
    b = np.concatenate(b_parts)
    lo, hi = np.percentile(np.concatenate([a, b]), [1, 99])
    a, b = np.clip((a - lo) / (hi - lo), 0, 1), np.clip((b - lo) / (hi - lo), 0, 1)
    fires, _ = run_stream(mod, a, b)
    lat = []
    for s in onsets:
        after = [ft for ft, k in fires if k == "tension" and s <= ft <= s + 6.0]
        if after:
            lat.append(after[0] - s)
    return {"onsets": len(onsets), "hit_rate": len(lat) / len(onsets),
            "median_latency_s": float(np.median(lat)) if lat else None}


def hover(mod, minutes=5, seed=6) -> dict:
    """Jitter level wandering just around the 0.75 tension threshold for minutes on end."""
    rng = np.random.default_rng(seed)
    n = int(minutes * 60 * HZ)
    smooth_a, smooth_b = ar1(0.97, n, rng), ar1(0.97, n, rng)
    # a steady noise level that puts tension right at the threshold, so only estimation noise
    # moves it back and forth across 0.75
    level = 0.027
    a = 0.5 + 0.04 * smooth_a / smooth_a.std() + level * rng.normal(size=n)
    b = 0.5 + 0.04 * smooth_b / smooth_b.std() + level * rng.normal(size=n)
    eng = mod.LeadLagEngine()
    vals = np.array([eng.step(float(x), float(y))["tension_index"] for x, y in zip(a[:4000], b[:4000])])[300:]
    fires, _ = run_stream(mod, np.clip(a, 0, 1), np.clip(b, 0, 1))
    tension_fires = sum(1 for _, k in fires if k == "tension")
    return {"tension_p10": float(np.percentile(vals, 10)), "tension_p90": float(np.percentile(vals, 90)),
            "tension_debates_per_min": tension_fires / minutes}


def steady(mod, minutes=6, seed=12) -> dict:
    """Coupling that never changes: every sync debate here is a false alarm."""
    out = {}
    n = int(minutes * 60 * HZ)
    for name in ("AR(1) 0.97, rho 0.9", "AR(1) 0.9, rho 0.8", "shared breath + own noise"):
        rng = np.random.default_rng(seed)
        if name.startswith("AR(1) 0.97"):
            a, b = coupled_pair(NULLS["AR(1) 0.97"], 0.9, 6, n, rng)
        elif name.startswith("AR(1) 0.9"):
            a, b = coupled_pair(NULLS["AR(1) 0.9"], 0.8, 6, n, rng)
        else:                                      # one wandering ~0.25 Hz breath seen by both sensors
            f = 0.25 + 0.1 * np.sin(np.arange(n + 6) / HZ / 40)
            base = np.sin(2 * np.pi * np.cumsum(f) / HZ)
            a, b = base[6:] + 0.35 * rng.normal(size=n), base[:n] + 0.35 * rng.normal(size=n)
        a, b = scale(a), scale(b)
        eng = mod.LeadLagEngine()
        sync = [eng.step(float(x), float(y))["sync_score"] for x, y in zip(a, b)]
        fires, _ = run_stream(mod, a, b)
        out[name] = {"sync_debates_per_min": sum(1 for _, k in fires if k == "sync_shift") / minutes,
                     "mean_sync": float(np.mean(sync[300:]))}
    return out


def cost(mod, seed=7) -> dict:
    rng = np.random.default_rng(seed)
    a, b = scale(ar1(0.9, 3000, rng)), scale(ar1(0.9, 3000, rng))
    _, c = run_stream(mod, a, b)
    c = c[200:] * 1000
    return {"mean_ms": float(c.mean()), "p99_ms": float(np.percentile(c, 99))}


def measure(mod) -> dict:
    return {"false_sync": window_null(mod), "power": window_power(mod), "false_debates": false_debates(mod),
            "switching": switching(mod), "jitter": jitter_onsets(mod), "hover": hover(mod), "steady": steady(mod), "cost": cost(mod)}


# ---------------------------------------------------------------------------------- report
def fmt(v, pct=False):
    if v is None:
        return "none"
    return f"{100 * v:.0f}%" if pct else f"{v:.2f}"


def report(results: dict[str, dict]) -> str:
    names = list(results)
    lines = []

    def table(title, header, rows):
        lines.append(f"\n### {title}\n")
        lines.append("| " + " | ".join(header) + " |")
        lines.append("|" + "---|" * len(header))
        lines.extend("| " + " | ".join(r) + " |" for r in rows)

    first = results[names[0]]
    rows = []
    for cond in first["false_sync"]:
        row = [cond]
        for n in names:
            d = results[n]["false_sync"][cond]
            row += [fmt(d["mean"]), fmt(d["p95"]), fmt(d["share_ge_0.3"], True)]
        rows.append(row)
    table("1. False synchronization: unrelated pairs, one 5 s window (600 pairs each)",
          ["noise"] + [f"{n} {h}" for n in names for h in ("mean", "95th pct", "≥ 0.3")], rows)

    rows = []
    for cond in first["power"]:
        row = [cond]
        for n in names:
            d = results[n]["power"][cond]
            row += [fmt(d["mean"]), fmt(d["share_ge_0.3"], True), fmt(d["lag_within_67ms"], True)]
        rows.append(row)
    table("2. Detection power: b follows a by 300 ms (300 pairs each)",
          ["coupling"] + [f"{n} {h}" for n in names for h in ("mean sync", "≥ 0.3", "lag ±67 ms")], rows)

    rows = []
    for cond in first["false_debates"]:
        rows.append([cond] + [fmt(results[n]["false_debates"][cond]["debates_per_min"]) for n in names])
    table("3a. False debates per minute on unrelated streams (10 min each)", ["streams"] + names, rows)

    rows = []
    for cond in first["steady"]:
        row = [cond]
        for n in names:
            d = results[n]["steady"][cond]
            row += [fmt(d["mean_sync"]), fmt(d["sync_debates_per_min"])]
        rows.append(row)
    table("3b. Steady coupling (6 min each): every sync debate is a false alarm",
          ["coupling"] + [f"{n} {h}" for n in names for h in ("mean sync", "debates/min")], rows)

    rows = [["coupling switches detected"] + [fmt(results[n]["switching"]["hit_rate"], True) for n in names],
            ["median latency to debate (s)"] + [fmt(results[n]["switching"]["median_latency_s"]) for n in names],
            ["stray sync debates per min"] + [fmt(results[n]["switching"]["stray_sync_debates_per_min"]) for n in names],
            ["jitter onsets detected"] + [fmt(results[n]["jitter"]["hit_rate"], True) for n in names],
            ["median latency to debate (s)"] + [fmt(results[n]["jitter"]["median_latency_s"]) for n in names],
            ["tension debates per min while hovering near 0.75"] + [fmt(results[n]["hover"]["tension_debates_per_min"]) for n in names],
            ["ms per 33 ms tick, mean"] + [fmt(results[n]["cost"]["mean_ms"]) for n in names],
            ["ms per tick, 99th pct"] + [fmt(results[n]["cost"]["p99_ms"]) for n in names]]
    table("3c. Real events, chatter and cost", ["measure"] + names, rows)
    return "\n".join(lines)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--server", default=str(HERE.parent / "server.py"))
    p.add_argument("--compare", help="an older server.py to measure alongside")
    p.add_argument("--json", help="also write raw numbers here")
    args = p.parse_args()
    results = {}
    if args.compare:
        results["before"] = measure(load(Path(args.compare), "server_before"))
    results["after" if args.compare else "current"] = measure(load(Path(args.server), "server_current"))
    print(report(results))
    if args.json:
        Path(args.json).write_text(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
