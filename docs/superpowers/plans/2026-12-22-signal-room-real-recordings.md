# Signal Room Real Recordings Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Show Signal Room's Wi-Fi motion sensing working on real recordings, with an honest scorecard and an offline replay.
**Architecture:** `MotionDetector` gains a noise-corrected motion measure that drives only the motion/still flag. The meter level used for sound sync is unchanged. One benchmark script scores datasets and exports replay clips; one HTML file plays them.
**Tech Stack:** Python 3.12, numpy, plain HTML/JS.
**Spec:** docs/superpowers/specs/2026-12-22-signal-room-real-recordings-design.md

## Global Constraints
- numpy is the only runtime dependency; the replay is one offline file with no network calls.
- Datasets are never committed. Clips carry author, source and licence.
- Settings are committed before Wallhack1.8k is scored, and it is scored once.

## Decisions made while exploring s01-s13
- Measure: lag-1 autocovariance of subcarrier variation over 1.0 s (sqrt, clipped at 0). Random packet noise averages out of it; movement does not.
- Rule: on at 0.14, off below 0.119 for 0.5 s. Leave-one-session-out picked 0.12, the edge of the values tried, and missed the 5% empty-room limit; extending the range, 0.14 is the lowest that meets it (4.9%, walking 79%). This gives up the 85% walking target, as the spec says to.
- Scoring drops the first 8 s and last 3 s of each labelled block, as the dataset's author does. The old detector is rescored the same way.
- Wallhack1.8k has separate empty and walking files. Each walking file is played after the first 60 s of its matching empty file. The rest of the empty file is scored for false alarms. The first 8 s of every scored part is dropped. Packets are timed by `local_timestamp`.

## Review Focus
- Low packet rate (under 8 frames a second): no motion claim. Task 1.
- Signal strength only (one channel): old rule still used. Task 1.
- Something that never stops moving, such as a fan: stops counting as motion after 2 minutes. Task 1.
- Device clock wrapping around 2^32 microseconds: no gap or crash. Task 2.
- Replay opened with reduced motion, or by keyboard: usable, no autoplay. Task 3.

### Task 1: Noise-corrected motion flag
Files: `signal-room/wifi_motion.py`, `signal-room/test_wifi_motion.py`
Produces: `MotionDetector._movement(now) -> Optional[float]`, state key `movement`, constants `MOVE_WINDOW_S, MOVE_ON, MOVE_OFF, MOVE_HOLD_S`.
- [ ] Tests: weak walking over noise is flagged; pure noise is not; constant movement is dropped after 2 minutes; low rate gives None.
- [ ] Run (fail), implement, run all signal-room tests (pass), commit.

### Task 2: Benchmark on real recordings
Files: `signal-room/bench/real_recordings.py`, `signal-room/test_real_recordings.py`, `signal-room/bench/RESULTS.md`
Produces: `load_presence(path)`, `load_wallhack(path)` returning `(t, amps, label)` arrays; `score(frames, detector) -> dict`; `--export clips.json`.
- [ ] Tests on small fixtures: both formats, clock wrap, label trimming.
- [ ] Commit, then run Wallhack1.8k once and record the result.

### Task 3: Replay and README
Files: `signal-room/Watch a real recording.html`, `signal-room/check_replay.py`, READMEs
- [ ] Clips are the median and lowest walking score from the final test. Check in Chrome offline, keyboard and phone width.
- [ ] README: preview, scorecard, limits, credits. Commit.
