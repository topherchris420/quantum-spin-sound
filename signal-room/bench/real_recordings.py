"""Score Signal Room's Wi-Fi motion flag on published recordings of real rooms.

The recordings are other people's work and are not stored in this repository:

  presence   https://github.com/AndrewDemsDS/esp32-wifi-csi-presence (MIT,
             Andreas Demosthenous). ESP32-S3, about 20 packets/s, three rooms.
  wallhack   https://zenodo.org/records/13950918 (Strohmayer and Kampel,
             Wallhack1.8k v1.0.1). ESP32, 100 packets/s, with the person in
             direct view (LOS) and behind walls (NLOS), two antenna types. Its
             licence is CC BY 4.0, but its page also says "non-commercial
             research purposes only", so use it for research and nothing else.
  edgesense  https://zenodo.org/records/24669078 (CC BY 4.0, Hari Prasad
             Sampatirao). ESP32, about 98 packets/s, one home, one person who
             sits still 10 ft away between short walks.
  ufmg       https://zenodo.org/records/23960575 (CC BY 4.0, Warley Fernandes
             Xavier). ESP32-S3, 40 MHz, 30 packets/s, a bedroom in Brazil:
             long empty recordings, and one of small movements in place.
  mesh       https://zenodo.org/records/23574119, trials.tar (CC BY 4.0, Karim
             Khamaisi and Bruno Rodrigues, University of St. Gallen). ESP32-S3,
             8 boards, so 56 links at about 20 packets/s; a living room and a lab.
             Reading the .zst files needs `pip install zstandard`.

    python bench/real_recordings.py presence PATH/data/presence
    python bench/real_recordings.py wallhack PATH/wallhack1.8k --export clips.json
    python bench/real_recordings.py edgesense PATH/edgesense-llm-dataset-v1/sessions
    python bench/real_recordings.py ufmg PATH/data/01_raw
    python bench/real_recordings.py mesh PATH/trials

Labels: 0 empty, 1 still, 2 moving. The first 8 s and last 3 s of every labelled
block are not scored, following the presence dataset's author. Wallhack stores
empty and walking rooms in separate files, so each walking file is played after
the first 60 s of its matching empty file, and the rest of the empty file is
scored for false alarms.

EdgeSense phases last 10 to 15 s, so only the first 3 s of each is skipped. Each
recording starts at its first idle phase, which is the detector's quiet time. The
author's pilot session and the robot recordings are left out. "still" there means
a person sitting still; the phases spent walking back to the chair are not scored.

UFMG uses the empty sessions its author marked valid that last 10 minutes or more
(C, F, G, J, L), from the start of the controlled window. The first 60 s are the
quiet time. Session E, small movements in place, follows the first 60 s of C.

Mesh trials run empty, seated, walking, empty. Every one of the 56 links is scored
as if it were the only sensor in the room, at 10 readings a second, with the first
60 s of the first empty phase as the quiet time.
"""
from __future__ import annotations

import argparse
import csv
import inspect
import io
import json
import sys
from datetime import datetime
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from wifi_motion import MotionDetector, parse_esp32_line  # noqa: E402

EMPTY, STILL, MOVING, UNSCORED = 0, 1, 2, -1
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


def load_edgesense(path):
    """One recording from its first idle phase on, plus how long that phase lasts."""
    marks, stamps, amps, seen = [], [], [], set()
    with open(path, encoding="utf-8", errors="ignore") as fh:
        for line in fh:
            cells = line.split(",", 4)
            if len(cells) > 3 and cells[1] == "MARK":
                if cells[2] not in seen:            # each mark is sent three times
                    seen.add(cells[2])
                    marks.append((float(cells[0]), cells[3].strip()))
            elif len(cells) > 3 and cells[3] == "CSI_DATA":
                parsed = parse_esp32_line(line)
                if parsed is not None and len(parsed[0]) == 64:
                    parsed[0][:2] = 0               # documented as not valid carriers
                    stamps.append(float(cells[0]))
                    amps.append(parsed[0])
    t, amps = np.array(stamps), np.array(amps)
    truth = {"idle": STILL, "cross": MOVING, "near": MOVING, "still_person": STILL}
    starts = np.array([m[0] for m in marks])
    codes = np.array([truth.get(m[1], UNSCORED) for m in marks])
    first = next(i for i, m in enumerate(marks) if m[1] == "idle")
    keep = t >= starts[first]
    t, amps = t[keep], amps[keep]
    return t, amps, codes[np.searchsorted(starts, t, "right") - 1], float(starts[first + 1] - starts[first])


def load_ufmg(path):
    """The controlled window of one session: (seconds, amplitudes)."""
    path = Path(path)
    timing = json.loads(path.with_name(path.stem + "_meta.json").read_text())["timing"]
    begin, end = (datetime.fromisoformat(timing[k]).replace(tzinfo=None)
                  for k in ("t1_condition_start", "t2_condition_end"))
    stamps, amps = [], []
    with open(path, encoding="utf-8", errors="ignore", newline="") as fh:
        for row in csv.DictReader(fh):
            if not begin <= datetime.strptime(row["timestamp_host"], "%Y%m%dT%H%M%S.%f") < end:
                continue
            parsed = parse_esp32_line(f"CSI_DATA,,,{row['rssi']},{row['data']}")
            if parsed is None or (amps and len(parsed[0]) != len(amps[0])):
                continue
            stamps.append(int(row["local_timestamp"]))
            amps.append(parsed[0])
    steps = np.diff(np.array(stamps, dtype=np.int64)) % 2**32
    return np.concatenate([[0.0], np.cumsum(steps) / 1e6]), np.array(amps)


def load_mesh(folder):
    """One trial: {"sender>receiver": (seconds, amplitudes, labels)}."""
    folder = Path(folder)
    truth = {"empty_room": EMPTY, "occupied_static": STILL, "occupied_moving": MOVING}
    phases = [json.loads(line) for line in (folder / "annotations.jsonl").read_text().splitlines()]
    packed = folder / "raw" / "csi_raw.jsonl.zst"
    if packed.exists():
        import zstandard
        lines = io.TextIOWrapper(zstandard.ZstdDecompressor().stream_reader(open(packed, "rb")), encoding="utf-8")
    else:
        lines = open(folder / "raw" / "csi_raw.jsonl", encoding="utf-8")
    links = {}
    with lines:
        for line in lines:
            row = json.loads(line)
            if len(row["iq_data"]) == 52:
                stamps, amps = links.setdefault(f"{row['tx_mac']}>{row['rx_mac']}", ([], []))
                stamps.append(row["wall_ts"])
                amps.append(np.array(row["iq_data"], dtype=np.int16))
    out = {}
    for name, (stamps, amps) in links.items():
        order = np.argsort(stamps, kind="stable")
        t, iq = np.array(stamps)[order], np.array(amps, dtype=np.float32)[order]
        labels = np.full(len(t), UNSCORED)
        for p in phases:
            labels[(t >= p["start_ts"] - 1e-6) & (t < p["end_ts"] - 1e-6)] = truth[p["fine_label"]]
        out[name] = t, np.hypot(iq[:, :, 0], iq[:, :, 1]), labels
    return out


def scored(t, labels, head=HEAD_S, tail=TAIL_S):
    """True where a frame is far enough from a label change to be scored."""
    keep = np.ones(len(t), bool)
    edges = np.concatenate([[0], np.where(np.diff(labels) != 0)[0] + 1, [len(t)]])
    for a, b in zip(edges[:-1], edges[1:]):
        keep[a:b] = (labels[a] != UNSCORED) & (t[a:b] - t[a] >= head) & (t[b - 1] - t[a:b] >= tail)
    return keep


def detector(quiet_s):
    """A detector that learns the room for quiet_s, if this version can."""
    if "quiet_s" in inspect.signature(MotionDetector).parameters:
        return MotionDetector(quiet_s=quiet_s)
    return MotionDetector()


def run(t, amps, labels, d=None, score_from=0.0, head=HEAD_S, tail=TAIL_S, tick=TICK):
    """Play the frames through the detector; one row per tick."""
    d = d or MotionDetector()
    keep, i, out = scored(t, labels, head, tail), 0, []
    for now in np.arange(t[0], t[-1], tick):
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


def walks(rows):
    """Seconds until the flag came on in each walk; None if it never did.

    Walks that begin with the flag already on say nothing about speed and count
    as noticed at once.
    """
    out, start, before = [], None, None
    for now, label, _, moving, _ in rows:
        if label == MOVING and before != MOVING:
            start = now
            out.append(None)
        if label == MOVING and moving and out[-1] is None:
            out[-1] = now - start
        before = label
    return out


def edgesense_sets(root):
    for folder in sorted(Path(root).glob("20260930_*")) + sorted(Path(root).glob("20261001_*")):
        t, amps, labels, quiet = load_edgesense(folder / "csi.csv")
        yield "one home, short walks", folder.name, run(
            t, amps, labels, detector(quiet - 1), score_from=t[0] + quiet, head=3.0, tail=0.0)


def ufmg_sets(root):
    root = Path(root)
    first = None
    for part, session in (("pilot", "C"), ("pilot", "F"), ("main", "G"), ("main", "J"), ("main", "L")):
        t, amps = load_ufmg(next((root / part).glob(f"session_{session}_empty_*.csv")))
        first = first or (t[t < CALIBRATE_S], amps[t < CALIBRATE_S])
        yield "bedroom, nobody there", f"empty-{session}", run(t, amps, np.zeros(len(t), int), score_from=CALIBRATE_S, head=0, tail=0)
    t, amps = load_ufmg(next((root / "pilot").glob("session_E_occupied_moving_*.csv")))
    yield "bedroom, small movements", "moving-E", run(
        np.concatenate([first[0], t + CALIBRATE_S]), np.concatenate([first[1], amps]),
        np.concatenate([np.zeros(len(first[0]), int), np.full(len(t), MOVING)]), score_from=CALIBRATE_S)


def mesh_link(job):
    name, t, amps, labels = job
    begin = t[labels == EMPTY][0]
    keep = t >= begin
    return name, run(t[keep], amps[keep], labels[keep], score_from=begin + CALIBRATE_S, tick=0.1)


def mesh_sets(root):
    """Links are independent, so they run side by side; the order is fixed."""
    from concurrent.futures import ProcessPoolExecutor
    with ProcessPoolExecutor() as pool:
        for folder in sorted(Path(root).glob("T*")):
            links = load_mesh(folder)
            jobs = [(f"{folder.name[:5]} link {n:02d}", *links[k]) for n, k in enumerate(sorted(links))]
            group = "living room" if "residence" in folder.name else "laboratory"
            for name, rows in pool.map(mesh_link, jobs):
                yield group, name, rows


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
    noticed = {}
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
        noticed.setdefault(group, []).extend(walks(rows))
    print("\n| Recordings | Truth | Minutes | Time flagged as motion | Middle recording | Range | Flag turned on |")
    print("|---|---|---|---|---|---|---|")
    for (group, k), (flagged, seconds, onsets) in sorted(pooled.items()):
        shares = [x for x, _ in sessions[group, k]]
        print(f"| {group} | {names[k]} | {seconds / 60:.1f} | {100 * flagged / seconds:.1f}% | {100 * np.median(shares):.0f}% | "
              f"{100 * min(shares):.0f}-{100 * max(shares):.0f}% | {onsets} times, {3600 * onsets / seconds:.0f} per hour |")
    for group, delays in noticed.items():
        seen = [d for d in delays if d is not None]
        if delays:
            print(f"\n{group}: {len(seen)} of {len(delays)} walks noticed"
                  + (f", half of them within {np.median(seen):.1f} s" if seen else ""))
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
    ap.add_argument("dataset", choices=("presence", "wallhack", "edgesense", "ufmg", "mesh"))
    ap.add_argument("path")
    ap.add_argument("--export", help="write the typical and worst walking sessions as JSON for the replay")
    args = ap.parse_args()
    rows, sess = report({"presence": presence_sets, "wallhack": wallhack_sets,
                         "edgesense": edgesense_sets, "ufmg": ufmg_sets, "mesh": mesh_sets}[args.dataset](args.path))
    if args.export:
        export(args.export, rows, sess)
