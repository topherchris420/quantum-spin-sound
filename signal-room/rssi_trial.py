"""Local, consent-only RSSI experiment. See RSSI.md for timing and definitions."""
import argparse
import csv
import hashlib
import json
import math
import os
import platform
import statistics
import sys
import time
from contextlib import closing
from pathlib import Path

import wifi_motion as wifi

HZ, FPS = 20, 5
REAL, SIM = "WINDOWS_RSSI", "SIMULATION"
KINDS = ("empty", "still", "walking")
RAW = ["source", "session", "slot", "elapsed_s", "rssi_dbm", "status"]
REVIEW = ["block", "start_s", "end_s", "truth", "decision"]
ORDERS = ("ESW", "SWE", "WES")
VERSION = "rssi-v1"


def plan(session):
    """Half-open intervals. Gaps are excluded, including pauses between walks."""
    t, blocks = 80, []
    for kind in ORDERS[session - 1]:
        label, duration, count = {"E": ("empty", 600, 1), "S": ("still", 120, 1),
                                  "W": ("walking", 20, 6)}[kind]
        for _ in range(count):
            t += 20
            blocks.append((len(blocks) + 1, t, t + duration, label))
            t += duration
    return blocks


def duration(session):
    # One final unlabeled second ensures the last block also has a right boundary.
    return plan(session)[-1][2] + 1


def show_plan(session):
    print("Start stopwatch at GO. Exit by 20 s. Empty baseline 20-80 s.")
    for i, a, b, kind in plan(session):
        print(f"{i}: {a//60:02}:{a%60:02} to {b//60:02}:{b%60:02}  {kind}")
    print("Each 20 s gap is for positioning or resting. Stay in condition until the end.")


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def metadata(session, source):
    return dict(protocol=VERSION, session=session, source=source, hz=HZ, fps=FPS,
                sensitivity=3, skip_after=2, skip_before=1, schedule=plan(session),
                python=platform.python_version(), machine=platform.machine(),
                numpy=wifi.np.__version__, detector=digest(Path(wifi.__file__)),
                utility=digest(Path(__file__)))


def save(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, indent=2, allow_nan=False)
        f.write("\n")


def choose(wlan, target):
    adapters = wlan.interfaces()
    if target.isdigit():
        match = [a for i, a in enumerate(adapters) if str(i) == target and a[2]]
    else:
        match = [a for a in adapters if a[2] and target and target.casefold() in a[1].casefold()]
    if len(match) != 1:
        raise ValueError("Need one connected match. Run list and use --adapter INDEX.")
    guid, description, _ = match[0]
    print("Selected locally:", description)
    return guid


def valid(v):
    return v is not None and -120 <= v < 0 and float(v).is_integer()


def poll(read, seconds, clock=time.perf_counter, sleep=time.sleep):
    """One query per slot at most. Never backfill missed slots with bursts."""
    start = clock()
    for slot in range(seconds * HZ):
        delay = slot / HZ - (clock() - start)
        while delay > 0:
            sleep(delay)
            delay = slot / HZ - (clock() - start)
        deadline = (slot + 1) / HZ
        if clock() - start >= deadline:
            yield slot, "", "", "missed"
            continue
        value = read()
        t = clock() - start
        if t >= deadline:
            yield slot, "", "", "late"
        elif valid(value):
            yield slot, repr(t), int(value), "ok"
        else:
            yield slot, repr(t), "", "unavailable"
    sleep(max(0, seconds - (clock() - start)))


def simulated(session):
    """Artificial square wave, dropout and nuisance excursion. No radio."""
    blocks = plan(session)
    empty = next(a for _, a, _, k in blocks if k == "empty")
    for slot in range(duration(session) * HZ):
        t = (slot + .1) / HZ
        walk = any(a <= t < b and k == "walking" and i != 8 for i, a, b, k in blocks)
        if empty + 60 <= t < empty + 64:
            yield slot, str(t), "", "unavailable"
        else:
            changing = walk or empty + 95 <= t < empty + 97
            yield slot, str(t), -55 + (6 if changing and slot % 6 < 3 else 0), "ok"


def record(folder, session, source, rows):
    folder.mkdir(parents=True, exist_ok=False)
    meta = metadata(session, source)
    save(folder / "plan.json", meta)
    with (folder / "review.csv").open("x", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(REVIEW)
        for block in plan(session):
            writer.writerow([*block, "keep" if source == SIM else ""])
    raw = folder / "raw.csv"
    with raw.open("x", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(RAW)
        for slot, elapsed, value, status in rows:
            writer.writerow([source, session, slot, elapsed, value, status])
    save(folder / "complete.json", {name: digest(folder / name) for name in ("plan.json", "raw.csv")})


def reviewed(folder, session):
    blocks = plan(session)
    with (folder / "review.csv").open(encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    if not rows or rows[0] != REVIEW or len(rows) != len(blocks) + 1:
        raise ValueError("Invalid review sheet")
    decisions = []
    for block, row in zip(blocks, rows[1:]):
        if row[:-1] != list(map(str, block)) or row[-1] not in ("keep", "exclude"):
            raise ValueError(f"Review block {block[0]} before scoring. Use keep or exclude.")
        decisions.append(row[-1])
    return decisions


def read_raw(path, session, source):
    samples, counts = [], dict(ok=0, unavailable=0, missed=0, late=0)
    expected = HZ * duration(session)
    with path.open(encoding="utf-8", newline="") as f:
        reader = csv.reader(f)
        if next(reader, None) != RAW:
            raise ValueError("Expected the unmodified RSSI raw header")
        for i, row in enumerate(reader):
            if len(row) != 6 or row[:3] != [source, str(session), str(i)]:
                raise ValueError(f"Wrong source, session or slot at row {i+2}")
            _, _, _, elapsed, value, status = row
            if status not in counts or bool(value) != (status == "ok"):
                raise ValueError(f"Bad status or value at slot {i}")
            if status in ("ok", "unavailable"):
                if not i / HZ <= float(elapsed) < (i + 1) / HZ:
                    raise ValueError(f"Time outside slot {i}")
            elif elapsed:
                raise ValueError("Unexpected time on missing slot")
            if value:
                if not valid(float(value)):
                    raise ValueError(f"Invalid dBm at slot {i}")
                samples.append((float(elapsed), int(value)))
            counts[status] += 1
    if sum(counts.values()) != expected:
        raise ValueError("Incomplete or overlong recording")
    return samples, counts


def replay(samples, duration):
    # Evaluate causally at the left edge of each exported 200 ms interval.
    detector = wifi.MotionDetector(sensitivity=3)
    pos, flags = 0, []
    for j in range(duration * FPS):
        t = j / FPS
        while pos < len(samples) and samples[pos][0] <= t:
            ts, dbm = samples[pos]
            if not detector.push(ts, [10 ** (dbm / 20)], dbm):
                raise ValueError("Detector rejected an RSSI sample")
            pos += 1
        state = detector.evaluate(t)
        flags.append(int(state["moving"]) if state["state"] == "live" else None)
    return flags


def ratio(n, d):
    return n / d if d else None


def summarize(parts):
    total = {}
    for k in KINDS:
        rows = [r for r in parts if r["truth"] == k]
        m = {key: sum(r[key] for r in rows) for key in
             ("planned_s", "kept_s", "live_s", "eligible_s", "scored_s",
              "flagged_s", "episodes", "valid_polls")}
        s, on = m["scored_s"], m["flagged_s"]
        m.update(poll_fraction=ratio(m["valid_polls"], m["kept_s"] * HZ),
                 live_fraction=ratio(m["live_s"], m["kept_s"]),
                 coverage=ratio(s, m["eligible_s"]), flagged_fraction=ratio(on, s),
                 full_plan_yield=ratio(s, m["planned_s"]))
        if k != "walking":
            m["false_alarms_per_hour"] = ratio(m["episodes"] * 3600, s)
            m["zero_event_upper95_per_hour"] = ratio(-math.log(.05)*3600, s) if not m["episodes"] else None
        else:
            counts = {c: sum(r["outcome"] == c for r in rows)
                      for c in ("hit", "miss", "already_on", "insufficient", "exclude")}
            delays = [r["delay_s"] for r in rows if r["outcome"] == "hit"]
            m.update(walks=counts, hit_fraction=ratio(counts["hit"], counts["hit"] + counts["miss"]),
                     median_delay_s=statistics.median(delays) if delays else None,
                     flagged_over_eligible=ratio(on, m["eligible_s"]))
        total[k] = m
    return total


def block_stats(block, decision, flags, samples):
    i, a, b, kind = block
    keep = decision == "keep"
    x = flags[a * FPS:b * FPS] if keep else []
    # Browser defaults trim both ends of every uninterrupted labeled run.
    scored = []
    start = 0
    for end, flag in enumerate(x + [None]):
        if flag is None:
            scored.extend(range(start + 2 * FPS, end - FPS))
            start = end + 1
    indices = set(scored)
    episodes = sum(x[j] == 1 and (j-1 not in indices or not x[j-1]) for j in scored)
    eligible = b - a - 3 if keep else 0
    result = dict(block=i, truth=kind, decision=decision, planned_s=b-a,
                  kept_s=(b-a if keep else 0), eligible_s=eligible,
                  valid_polls=sum(a <= t < b for t, _ in samples) if keep else 0,
                  live_s=sum(v is not None for v in x) / FPS, scored_s=len(scored)/FPS,
                  flagged_s=sum(x[j] for j in scored)/FPS, episodes=episodes)
    if kind == "walking":
        outcome, delay = "exclude", None
        if keep:
            if len(scored) < .9 * eligible * FPS or not x or x[0] is None or flags[a*FPS-1] is None:
                outcome = "insufficient"
            elif flags[a*FPS-1] and x[0]:
                outcome = "already_on"
            else:
                onset = next((j for j, v in enumerate(x) if v and (j == 0 or x[j-1] == 0)), None)
                outcome = "hit" if onset is not None else "insufficient" if None in x else "miss"
                delay = onset/FPS if onset is not None else None
        result.update(outcome=outcome, delay_s=delay)
    return result


def analyze(folder):
    checks = json.loads((folder / "complete.json").read_text(encoding="utf-8"))
    if checks != {n: digest(folder / n) for n in ("plan.json", "raw.csv")}:
        raise ValueError("Plan or raw bytes changed after recording")
    meta = json.loads((folder / "plan.json").read_text(encoding="utf-8"))
    session, source = meta["session"], meta["source"]
    if session not in (1, 2, 3) or source not in (SIM, REAL):
        raise ValueError("Unknown session or source")
    current = json.loads(json.dumps(metadata(session, source)))
    if any(meta[k] != current[k] for k in current if k not in ("machine", "python")):
        raise ValueError("Protocol, code or NumPy changed. Use the original kit.")
    decisions = reviewed(folder, session)
    samples, counts = read_raw(folder / "raw.csv", session, source)
    blocks = plan(session)
    flags = replay(samples, duration(session))
    labels = ["unknown"] * len(flags)
    parts = []
    for block, choice in zip(blocks, decisions):
        _, a, b, label = block
        if choice == "keep":
            labels[a*FPS:b*FPS] = [label] * ((b-a)*FPS)
        parts.append(block_stats(block, choice, flags, samples))
    checks["review.csv"] = digest(folder / "review.csv")
    values = [v for _, v in samples]
    changes = sum(a != b for a, b in zip(values, values[1:]))
    baseline = sum(x is not None for x in flags[20*FPS:80*FPS]) / (60*FPS)
    warnings = []
    if len(set(values)) <= 1:
        warnings.append("No variation or no data. Do not infer absence of motion.")
    if baseline < .9:
        warnings.append("Less than 90% live baseline. Treat as a failed baseline.")
    for part in parts:
        if part["eligible_s"] and part["scored_s"] < .9 * part["eligible_s"]:
            warnings.append(f'Block {part["block"]} has less than 90% scoring coverage.')
    if not all(d == "keep" for d in decisions):
        warnings.append("Protocol deviations. See excluded blocks.")
    report = dict(meta=meta, sha256=checks, slots=counts, distinct_dbm=len(set(values)),
                  observed_changes=changes, baseline_live_fraction=baseline, warnings=warnings,
                  blocks=parts, summary=summarize(parts))
    return report, labels, flags


def convert(folders, out):
    runs = [analyze(p) for p in folders]
    sessions = [r["meta"]["session"] for r, _, _ in runs]
    source = runs[0][0]["meta"]["source"]
    if len(sessions) != len(set(sessions)) or any(r["meta"]["source"] != source for r, _, _ in runs):
        raise ValueError("Do not combine repeated session IDs or different sources")
    out.mkdir(parents=True, exist_ok=False)
    parts = []
    for r, labels, flags in runs:
        name = f'{source}-{r["meta"]["session"]}'
        path = out / (name + ".csv")
        with path.open("x", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["time", "truth", "sensor"])
            for j, (label, flag) in enumerate(zip(labels, flags)):
                # Retain actual flags across transitions for the browser already-on check.
                w.writerow([f"{j/FPS:.1f}", label, flag])
        r["sha256"][path.name] = digest(path)
        save(out / (name + ".json"), r)
        parts.extend(r["blocks"])
    result = dict(source=source, sessions=sessions, summary=summarize(parts),
                  warnings=[w for r, _, _ in runs for w in r["warnings"]])
    save(out / "summary.json", result)
    print(json.dumps(result, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    for name in ("plan", "record", "simulate", "probe"):
        cmd = commands.add_parser(name)
        if name != "probe":
            cmd.add_argument("session", type=int, choices=[1, 2, 3])
        if name in ("record", "simulate"):
            cmd.add_argument("folder", type=Path)
        if name in ("record", "probe"):
            cmd.add_argument("--adapter", default="FastConnect")
            cmd.add_argument("--consent", action="store_true", required=True,
                             help="I own this equipment/network and everyone affected has agreed")
    cmd = commands.add_parser("convert")
    cmd.add_argument("folders", type=Path, nargs="+")
    cmd.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "plan":
        return show_plan(args.session)
    if args.command == "simulate":
        print("SIMULATION ONLY. Synthetic dBm, no hardware.")
        return record(args.folder, args.session, SIM, simulated(args.session))
    if args.command == "convert":
        return convert(args.folders, args.out)
    if os.name != "nt":
        raise RuntimeError("Native Wi-Fi capture needs Windows. No simulated fallback.")
    with closing(wifi.WindowsWlan()) as wlan:
        if args.command == "list":
            for i, (_, name, connected) in enumerate(wlan.interfaces()):
                print(i, name, "connected" if connected else "disconnected")
            return
        guid = choose(wlan, args.adapter)
        def read():
            return wlan.rssi(guid)
        if args.command == "probe":
            readings = [v for _, _, v, status in poll(read, 15) if status == "ok"]
            print(f"{len(readings)}/300 valid polls, {len(set(readings))} distinct dBm levels")
            if len(readings) < 270:
                raise RuntimeError("Too few usable polls. Check connection, driver and Windows policy.")
            if len(set(readings)) == 1:
                print("Flat signal. A cached value is possible. Repeat while crossing the link.")
            return
        if not valid(read()):
            raise RuntimeError("Adapter did not supply a valid RSSI. Run probe first.")
        show_plan(args.session)
        def live_rows():
            for n in (3, 2, 1):
                print(n, flush=True)
                time.sleep(1)
            print("GO", flush=True)
            yield from poll(read, duration(args.session))
        record(args.folder, args.session, REAL, live_rows())
        print("Finished. Confirm actual blocks in review.csv before looking at results.")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, RuntimeError, csv.Error) as error:
        sys.exit(f"Stopped: {error}")
    except KeyboardInterrupt:
        sys.exit("Stopped. Incomplete trials cannot be scored.")
