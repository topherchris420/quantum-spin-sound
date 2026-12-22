"""Build samples.json: Signal Room's detector on two published datasets.

    python make_samples.py PATH/edgesense-llm-dataset-v1/sessions PATH/ufmg/data/01_raw

Both are CC BY 4.0: zenodo.org/records/24669078 (Hari Prasad Sampatirao) and
zenodo.org/records/23960575 (Warley Fernandes Xavier). Only the detector's output
is kept, five readings a second. A score of 1 is the trigger it learned for that
recording from the quiet minute at the start, which is not included.
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "signal-room" / "bench"))
import real_recordings as rr  # noqa: E402

LEVELS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz-_"
TOP = 4.0                       # scores above this are drawn at the top


def runs(values):
    """[value, count, value, count, ...]"""
    out = []
    for v in values:
        if out and out[-2] == v:
            out[-1] += 1
        else:
            out += [int(v), 1]
    return out


def pack(name, place, t, amps, labels, quiet_s, start):
    d, i, rows = rr.detector(quiet_s), 0, []
    for k, now in enumerate(np.arange(t[0], t[-1], rr.TICK)):
        while i < len(t) and t[i] <= now:
            d.push(t[i], amps[i])
            i += 1
        s = d.evaluate(now)
        if now >= start and k % 6 == 0:
            rows.append((labels[i - 1], s["moving"], (s["movement"] or 0) / s["trigger"]))   # no claim is no motion
    score = np.array([r[2] for r in rows])
    index = np.clip(np.round(score / TOP * 63), 0, 63).astype(int)
    return dict(name=name, place=place, truth=runs(r[0] for r in rows), on=runs(r[1] for r in rows),
                score="".join(LEVELS[n] for n in index))


def main(edgesense, ufmg):
    out = []
    folders = sorted(Path(edgesense).glob("20260930_*")) + sorted(Path(edgesense).glob("20261001_*"))
    for n, folder in enumerate(folders, 1):
        t, amps, labels, quiet = rr.load_edgesense(folder / "csi.csv")
        out.append(pack(f"Home, walks {n}", "home", t, amps, labels, quiet - 1, t[0] + quiet))
    for n, (part, session) in enumerate((("pilot", "C"), ("pilot", "F"), ("main", "G"), ("main", "J"), ("main", "L")), 1):
        t, amps = rr.load_ufmg(next((Path(ufmg) / part).glob(f"session_{session}_empty_*.csv")))
        out.append(pack(f"Bedroom, empty {n}", "bedroom", t, amps, np.zeros(len(t), int), rr.CALIBRATE_S, rr.CALIBRATE_S))
    Path(__file__).with_name("samples.json").write_text(json.dumps(dict(step=0.2, top=TOP, recordings=out), separators=(",", ":")))


if __name__ == "__main__":
    main(*sys.argv[1:3])
