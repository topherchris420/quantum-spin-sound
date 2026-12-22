# Signal Room: real Wi-Fi recordings, scorecard and replay

Status: awaiting approval. Nothing below is built yet.

## Why
Signal Room's Wi-Fi motion sensing has only been tested on simulated signals, so
nobody can see that it works. The aim is something a visitor understands in
seconds: "Watch Wi-Fi notice someone walking. Real recordings, no camera,
mistakes included." The owner has no ESP32, so the evidence comes from published
recordings made by others.

## Goals
1. Improve motion detection when the walking signal is weak.
2. Measure it once on recordings not used to improve it, and publish the result
   whatever it is.
3. A browser replay that needs no install, hardware or permissions.
4. Replay and scorecard at the top of signal-room/README.md, plus one link from
   the repo README.

## Not goals
Detecting people who are sitting still, counting or identifying people, live
hardware support changes, a new repository, REA.

## What would make this a failure
Implying the recordings are ours, showing only good sessions, tuning on the
final test data, or making the empty-room false alarms worse to catch more walking.

## Data
| Set | Licence | Use |
|---|---|---|
| AndrewDemsDS/esp32-wifi-csi-presence, sessions s01-s13 | MIT | improving the detector |
| Same source, `test/` and `empty/` | MIT | secondary check; already run once with today's defaults, so not called untouched |
| Wallhack1.8k v1.0.1 (Zenodo 13950918), line-of-sight and through-wall | CC BY 4.0 | final test, run once |

`s18_still_behind.csv` holds a still person although its labels say EMPTY; it is
scored as STILL. Datasets are downloaded by a script that checks SHA-256 and are
not committed. Only the short replay clips are committed, with credit and licence.

## Baseline (today's defaults, first 2 s after each label change ignored)
s01-s13: motion flagged 66.6% of walking, 24.9% of still, 9.3% of empty time.
Walking caught per session ranges from 11% to 100%.

Cause, from s01-s13: the flag needs energy about 2.05 times the quiet floor
(ON_LEVEL 0.35 x sensitivity 3 + 1). In the weak demo-room sessions, walking is
only about 2 times the empty-room energy. Because it is not flagged as motion, the
floor then climbs toward the walking level (median 0.12-0.14 while walking, against
0.07-0.08 while empty in s10, s12 and s13), which hides it further.

## Approaches considered
- **Adjust the existing detector (chosen):** lower or adaptive trigger, and a floor
  that does not learn from suspected motion. Small, explainable, keeps live use.
- **Trained classifier:** may score higher, but learns one person's rooms, adds a
  dependency and is harder to explain.
- **Leave the detector alone, only publish:** quickest, but the headline would be
  a detector that misses some walks almost entirely.

## Design
**Detector (`wifi_motion.py`).** Change the trigger and floor rule only. Every
session of s01-s13 is scored by leaving it out while choosing settings. Settings
are then frozen in a commit before Wallhack1.8k is scored.

Targets on s01-s13: average walking caught at least 85%, worst session at least
50%, empty-room time flagged no more than 5%. If they can't all be met, empty-room
false alarms take priority and the shortfall is reported. The existing tests must
still pass.

**Scorecard (`bench/real_recordings.py`, results in `bench/RESULTS.md`).** For each
class: percent of time flagged, false alarms per hour in empty rooms, and the
spread across sessions. Before and after, line of sight and through a wall, listed
separately. Limits stated: other people's recordings, few people and rooms.

**Replay (`Watch a real recording.html`).** One offline file. Play, pause and scrub;
the motion meter above a strip showing what the person was really doing; missed
walking and false alarms marked. Two clips: a typical session and a poor one, picked
by rank (median and lowest walking score) from the final test. It plays levels
computed by the Python detector rather than a second copy of the method. Works by
keyboard, on phones, and with reduced motion.

**README.** Animated preview made from the replay, the scorecard, the limits and
credits. The existing privacy warning stays.

## Tests
Unit tests for both file formats, the label handling and the new floor rule; the
replay is opened offline in a browser and checked. CI uses small fixtures, no downloads.

## Left to the builder
Exact trigger formula, replay styling (match the existing Signal Room page), clip length.
