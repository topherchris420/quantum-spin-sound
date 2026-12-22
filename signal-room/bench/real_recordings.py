"""Score Signal Room's Wi-Fi motion flag on published recordings of real rooms.

The recordings are other people's work and are not stored in this repository:

  presence   https://github.com/AndrewDemsDS/esp32-wifi-csi-presence (MIT,
             Andreas Demosthenous). ESP32-S3, about 20 packets/s, three rooms.
  wallhack   https://zenodo.org/records/13950918 (CC BY 4.0, Strohmayer and
             Kampel, Wallhack1.8k v1.0.1). ESP32, 100 packets/s, with the person
             in direct view (LOS) and behind walls (NLOS), two antenna types.

    python bench/real_recordings.py presence PATH/data/presence
    python bench/real_recordings.py wallhack PATH/wallhack1.8k --export clips.json

Labels: 0 empty, 1 still, 2 moving. The first 8 s and last 3 s of every labelled
block are not scored, following the presence dataset's author. Wallhack stores
empty and walking rooms in separate files, so each walking file is played after
the first 60 s of its matching empty file, and the rest of the empty file is
scored for false alarms.
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from wifi_motion import MotionDetector, parse_esp32_line  # noqa: E402

EMPTY, STILL, MOVING = 0, 1, 2
HEAD_S, TAIL_S = 8.0, 3.0
CALIBRATE_S = 60.0
TICK = 1 / 30


def load_presence(path):
    """t_ms,rssi,label,a0..a63 -> (seconds, amplitudes, labels)."""
    rows = []
    with open(path, encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            try:
                row = [float(c) for c in line.split(",")]
            except ValueError:
                continue
            if len(row) == 67:
                rows.append(row)
    a = np.array(rows)
    labels = a[:, 2].astype(int)
    if Path(path).name == "s18_still_behind.csv":
        labels[:] = STILL               # the author's note: its label column is not the truth
    return a[:, 0] / 1000, a[:, 3:], labels


def load_wallhack(path):
    """Raw ESP32 packets, timed by the board's 32-bit microsecond clock."""
    stamps, amps, labels = [], [], []
    with open(path, encoding="utf-8", errors="ignore", newline="") as fh:
        for row in csv.DictReader(fh):
            parsed = parse_esp32_line(f"CSI_DATA,,,{row['rssi']},{row['data']}")
            if parsed is None or (amps and len(parsed[0]) != len(amps[0])):
                continue                # damaged packet
            stamps.append(int(row["local_timestamp"]))
            amps.append(parsed[0])
            labels.append(MOVING if int(row["class"]) else EMPTY)
    steps = np.diff(np.array(stamps, dtype=np.int64)) % 2**32
    return np.concatenate([[0.0], np.cumsum(steps) / 1e6]), np.array(amps), np.array(labels)


def scored(t, labels):
    """True where a frame is far enough from a label change to be scored."""
    keep = np.ones(len(t), bool)
    edges = np.concatenate([[0], np.where(np.diff(labels) != 0)[0] + 1, [len(t)]])
    for a, b in zip(edges[:-1], edges[1:]):
        keep[a:b] = (t[a:b] - t[a] >= HEAD_S) & (t[b - 1] - t[a:b] >= TAIL_S)
    return keep


def run(t, amps, labels, detector=None, score_from=0.0):
    """Play the frames through the detector; one row per 1/30 s."""
    d = detector or MotionDetector()
    keep, i, out = scored(t, labels), 0, []
    for now in np.arange(t[0], t[-1], TICK):
        while i < len(t) and t[i] <= now:
            d.push(t[i], amps[i])
            i += 1
        s = d.evaluate(now)
        j = i - 1
        use = bool(keep[j] and now >= score_from and s["state"] == "live")
        out.append((now, int(labels[j]), use, s["moving"], s.get("movement") or 0.0))
    return out


def summary(rows):
    """Per label: share of time flagged, seconds scored, times the flag came on."""
    result, before = {}, False
    for _, label, use, moving, _ in rows:
        if use:
            r = result.setdefault(label, dict(flagged=0, ticks=0, onsets=0))
            r["ticks"] += 1
            r["flagged"] += moving
            r["onsets"] += moving and not before
        before = moving
    return {k: dict(share=v["flagged"] / v["ticks"], seconds=v["ticks"] * TICK, onsets=int(v["onsets"]))
            for k, v in result.items()}


def presence_sets(root):
    root = Path(root)
    for group, pattern in (("development", "s*.csv"), ("other rooms and days", "test/*.csv"),
                           ("empty, corridor in use", "empty/*.csv")):
        for path in sorted(root.glob(pattern)):
            yield group, path.stem, run(*load_presence(path))


def wallhack_sets(root):
    root = Path(root)
    for scene in ("LOS", "NLOS"):
        for antenna in ("BQ", "PIFA"):
            folder = root / scene / antenna
            t0, a0, l0 = load_wallhack(folder / "b1.csv")
            yield scene, f"{scene}-{antenna}-b1", run(t0, a0, l0, score_from=CALIBRATE_S)
            quiet = t0 < CALIBRATE_S
            for path in sorted(folder.glob("w*.csv")):
                t, a, l = load_wallhack(path)
                yield scene, f"{scene}-{antenna}-{path.stem}", run(
                    np.concatenate([t0[quiet], t + CALIBRATE_S]), np.concatenate([a0[quiet], a]),
                    np.concatenate([l0[quiet], l]), score_from=CALIBRATE_S)


def report(sets):
    names, pooled, sessions, all_rows = {EMPTY: "empty", STILL: "still", MOVING: "walking"}, {}, {}, {}
    for group, name, rows in sets:
        s = summary(rows)
        all_rows[name] = rows
        print(f"{name:20s}", "  ".join(f"{names[k]} {100 * v['share']:5.1f}% ({v['seconds']:.0f} s)" for k, v in sorted(s.items())))
        for k, v in s.items():
            p = pooled.setdefault((group, k), [0.0, 0.0, 0])
            p[0] += v["share"] * v["seconds"]
            p[1] += v["seconds"]
            p[2] += v["onsets"]
            sessions.setdefault((group, k), []).append((v["share"], name))
    print("\n| Recordings | Truth | Minutes | Time flagged as motion | Per-session range | Flag turned on |")
    print("|---|---|---|---|---|---|")
    for (group, k), (flagged, seconds, onsets) in sorted(pooled.items()):
        shares = [x for x, _ in sessions[group, k]]
        print(f"| {group} | {names[k]} | {seconds / 60:.1f} | {100 * flagged / seconds:.1f}% | "
              f"{100 * min(shares):.0f}-{100 * max(shares):.0f}% | {onsets} times, {3600 * onsets / seconds:.0f} per hour |")
    return all_rows, sessions


def export(path, all_rows, sessions):
    """The median and the lowest walking session, each with its last quiet stretch."""
    walks = sorted(x for (g, k), v in sessions.items() if k == MOVING for x in v)
    clips = []
    for role, (share, name) in (("typical", walks[len(walks) // 2]), ("worst", walks[0])):
        rows = [r for r in all_rows[name] if r[0] >= CALIBRATE_S - 20][:: 3]
        t0 = rows[0][0]
        clips.append(dict(role=role, name=name, share=round(share, 4), step=round(3 * TICK, 4),
                          truth=[r[1] for r in rows], flag=[int(r[3]) for r in rows],
                          level=[round(r[4], 3) for r in rows], length=round(rows[-1][0] - t0, 1)))
    Path(path).write_text(json.dumps(clips, separators=(",", ":")))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dataset", choices=("presence", "wallhack"))
    ap.add_argument("path")
    ap.add_argument("--export", help="write the typical and worst walking sessions as JSON for the replay")
    args = ap.parse_args()
    rows, sess = report((presence_sets if args.dataset == "presence" else wallhack_sets)(args.path))
    if args.export:
        export(args.export, rows, sess)
