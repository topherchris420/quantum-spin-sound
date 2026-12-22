# Signal Room sync calibration, December 19

Signal Room's engine before this change (main at `5898060`, "before") against the calibrated engine ("after"), from `python bench/benchmark.py --compare <old server.py>`. It ports the calibration from the Cymatic Tribunal (pull request 8, `eat-tribunal/bench/RESULTS.md`) and rebuilds the chance table for Signal Room's own settings: 150 samples at 30 Hz, a ±500 ms lag search (±15 lags) and a fixed 120-sample overlap at every lag. Every stream is simulated (`bench/signals.py`); windows go straight to `analyze()`, and the debate tests run the real `Stream` and `Trigger` one 33 ms tick at a time. These are simulations of the engine, not recordings from a camera, microphone or radio.

Families marked * were not used to build the chance table, as a check that it carries over.


### 1. Unrelated pairs, one 5 s window (600 pairs each; * = family not used to build the chance table)

| case | before mean | before 95th pct | before >= 0.3 | before lag shown | after mean | after 95th pct | after >= 0.3 | after lag shown |
|---|---|---|---|---|---|---|---|---|
| white noise | 0.21 | 0.28 | 2% | 2% | 0.01 | 0.06 | 0% | 6% |
| AR(1) 0.5 | 0.25 | 0.35 | 17% | 14% | 0.02 | 0.08 | 0% | 8% |
| AR(1) 0.9 | 0.39 | 0.61 | 74% | 57% | 0.03 | 0.21 | 2% | 7% |
| AR(1) 0.97 | 0.49 | 0.78 | 85% | 52% | 0.04 | 0.23 | 2% | 4% |
| slow rhythms | 0.36 | 0.75 | 56% | 36% | 0.03 | 0.23 | 4% | 3% |
| Wi-Fi level | 0.52 | 0.82 | 88% | 61% | 0.07 | 0.46 | 10% | 7% |
| signal-strength steps | 0.56 | 0.88 | 88% | 50% | 0.05 | 0.36 | 8% | 5% |
| 1/f noise* | 0.32 | 0.51 | 54% | 38% | 0.02 | 0.13 | 0% | 8% |
| taps* | 0.30 | 0.49 | 42% | 38% | 0.05 | 0.24 | 2% | 22% |
| Wi-Fi level vs AR(1) 0.9 mic | 0.43 | 0.69 | 77% | 52% | 0.03 | 0.24 | 2% | 5% |
| AR(1) 0.9 vs taps* | 0.30 | 0.46 | 49% | 38% | 0.02 | 0.13 | 0% | 7% |

### 2a. Detection power: B follows A by 300 ms (300 pairs each)

| case | before mean sync | before >= 0.3 | before lag shown | before lag +/-67 ms | after mean sync | after >= 0.3 | after lag shown | after lag +/-67 ms |
|---|---|---|---|---|---|---|---|---|
| white noise, rho 0.5 | 0.50 | 99% | 99% | 99% | 0.34 | 69% | 100% | 100% |
| white noise, rho 0.7 | 0.70 | 100% | 100% | 100% | 0.61 | 100% | 100% | 100% |
| white noise, rho 0.9 | 0.90 | 100% | 100% | 100% | 0.86 | 100% | 100% | 100% |
| AR(1) 0.9, rho 0.5 | 0.53 | 95% | 78% | 62% | 0.14 | 17% | 34% | 31% |
| AR(1) 0.9, rho 0.7 | 0.69 | 100% | 98% | 97% | 0.39 | 70% | 85% | 84% |
| AR(1) 0.9, rho 0.9 | 0.89 | 100% | 100% | 100% | 0.79 | 100% | 100% | 100% |
| slow rhythms, rho 0.5 | 0.55 | 97% | 72% | 50% | 0.11 | 15% | 19% | 16% |
| slow rhythms, rho 0.7 | 0.71 | 100% | 82% | 69% | 0.32 | 53% | 53% | 49% |
| slow rhythms, rho 0.9 | 0.90 | 100% | 96% | 95% | 0.74 | 100% | 95% | 95% |
| Wi-Fi level, rho 0.5 | 0.61 | 94% | 74% | 29% | 0.15 | 23% | 17% | 8% |
| Wi-Fi level, rho 0.7 | 0.71 | 100% | 84% | 54% | 0.26 | 42% | 34% | 22% |
| Wi-Fi level, rho 0.9 | 0.91 | 100% | 95% | 91% | 0.72 | 98% | 92% | 89% |

### 2b. Lag accuracy at other lags, AR(1) 0.9, rho 0.7 (300 pairs each)

| case | before mean sync | before >= 0.3 | before lag shown | before lag +/-67 ms | after mean sync | after >= 0.3 | after lag shown | after lag +/-67 ms |
|---|---|---|---|---|---|---|---|---|
| AR(1) 0.9, rho 0.7, lag -200 ms | 0.69 | 100% | 97% | 96% | 0.40 | 70% | 84% | 84% |
| AR(1) 0.9, rho 0.7, lag 0 ms | 0.68 | 100% | 94% | 93% | 0.38 | 67% | 78% | 78% |
| AR(1) 0.9, rho 0.7, lag 467 ms | 0.68 | 100% | 97% | 95% | 0.38 | 66% | 84% | 84% |

### 3a. Debates per minute on unrelated streams (10 min each)

| case | before sync | before tension | after sync | after tension |
|---|---|---|---|---|
| white noise | 0.00 | 1.20 | 0.00 | 0.10 |
| AR(1) 0.9 | 3.20 | 0.00 | 0.00 | 0.00 |
| slow rhythms | 2.30 | 0.00 | 0.00 | 0.00 |
| Wi-Fi level | 7.10 | 0.00 | 0.10 | 0.00 |
| 1/f noise* | 1.30 | 0.00 | 0.00 | 0.00 |

### 3b. Steady coupling (6 min each): every sync debate is a false alarm

| case | before mean sync | before sync debates | before tension debates | after mean sync | after sync debates | after tension debates |
|---|---|---|---|---|---|---|
| AR(1) 0.97, rho 0.9 | 0.89 | 1.00 | 0.00 | 0.74 | 0.67 | 0.00 |
| AR(1) 0.9, rho 0.8 | 0.79 | 0.33 | 0.00 | 0.59 | 0.67 | 0.00 |
| Wi-Fi level, rho 0.8 | 0.80 | 2.67 | 0.00 | 0.46 | 2.33 | 0.00 |
| shared breath + own noise | 0.81 | 0.00 | 0.00 | 0.26 | 0.00 | 0.00 |

### 3c. Real events, chatter and cost (10 min of switching, 12 jitter onsets)

| measure | before | after |
|---|---|---|
| coupling switches caught | 85% | 79% |
| median latency to debate (s) | 2.70 | 3.30 |
| stray sync debates per min | 0.70 | 0.00 |
| jitter onsets caught | 83% | 100% |
| median latency to tension debate (s) | 2.02 | 2.02 |
| tension debates per min while hovering | 1.00 | 0.17 |
| mean tension while hovering | 0.75 | 0.75 |
| ms per tick, mean | 1.13 | 1.36 |
| ms per tick, 99th pct | 2.48 | 3.95 |

## Against the Tribunal's published baseline

| measure | Tribunal before | Tribunal after | Signal Room before | Signal Room after |
|---|---|---|---|---|
| unrelated AR(1) 0.9 windows reading ≥ 0.3 | 88% | 1% | 74% | 2% |
| unrelated AR(1) 0.97 windows reading ≥ 0.3 | 94% | 5% | 85% | 2% |
| unrelated slow rhythms reading ≥ 0.3 | 66% | 6% | 56% | 4% |
| strong coupling (AR(1) 0.9, rho 0.9), mean sync | 0.90 | 0.77 | 0.89 | 0.79 |
| moderate coupling (AR(1) 0.9, rho 0.5), mean sync | 0.53 | 0.12 | 0.53 | 0.14 |
| false debates per min, unrelated AR(1) 0.9 | 1.50 | 0.00 | 3.20 | 0.00 |
| shared breath, mean sync | 0.82 | 0.40 | 0.81 | 0.26 |
| coupling switches caught | 87% | 87% | 85% | 79% |

The two benches use the same kinds of signals but separate code and seeds, so compare directions and sizes, not second decimals.

## What changed and why

1. **sync_score measures correlation above chance.** Before, sync was the raw peak |r| over 31 lags, so 74% to 88% of unrelated slow windows read 0.3 or more. The engine now looks up the level unrelated streams reach 95% of the time, given how persistent both are (Bartlett's variance inflation over 40 lags), and reports (|r| − chance) / (1 − chance), with chance at 0.85 × that 95th percentile, as in the Tribunal. The table was rebuilt for Signal Room (`bench/calibrate_null.py`, 12,000 unrelated pairs) and adds two families the Tribunal's lacks: a Wi-Fi-style smoothed motion level and laptop signal strength held in whole steps.
2. **Each overlap has its straight-line trend removed before correlating**, so a shared drift (auto-exposure, mic gain settling) no longer reads as shared motion. A shared ramp with independent noise read 0.94 before and reads near 0 now. Each lag's own slice is detrended, so an exact copy still reads 1.
3. **A lag is shown only when |r| beats the full 95th-percentile chance level.** Otherwise quality reads "within chance". Lags shown on unrelated pairs fell from 36% to 61% (slow, stepped and Wi-Fi-like streams) to 3% to 7%.
4. **Sync debates need a move between "no evidence" (0.20 or below) and "clear evidence" (0.60 or above)**, measured on 1.5 s averages, more than 0.40 within 3 s, re-arming once the range settles below 0.32. The Tribunal averages over 1 s. Signal Room's correlation uses 120 samples rather than 150, so its calibrated score is noisier: at 1 s, steady coupling called more stray debates than before (AR(1) 0.9 at rho 0.8 went from 0.33 to 1.33 a minute, the Wi-Fi level at rho 0.8 from 2.67 to 3.67). At 1.5 s they come back to about the old rate (0.33 to 0.67 a minute across runs for AR(1) 0.9, 2.0 to 2.3 for the Wi-Fi level), at the cost of catching 79% of coupling switches rather than 85%, about 0.6 s later.
5. **Tension debates have hysteresis.** After one fires, tension must stay below 0.60 for 2 s before another can. A crossing during the 5 s cooldown fires when the cooldown ends, if tension is still high. Debates on white-noise envelopes fell from 1.2 to 0.1 a minute.

Nothing about capture, consent or where processing happens changed: the browser still sends only numbers to the loopback server, the camera and mic are still requested only after the user presses start, and the Tribunal still runs only on the local Ollama or the rules fallback.

## The trade-off

Weak and moderate coupling now reads low. At rho 0.5 in slow signals, sync averages 0.11 to 0.15 where it used to read 0.53 to 0.61, because in one five-second window that strength can't be told apart from chance. The Wi-Fi level is the hardest case: at rho 0.7 it reads 0.26 and shows a lag 34% of the time. Strong coupling (0.9) still reads 0.72 to 0.86, and the lag is found as accurately as before.

## Still open

- **The Wi-Fi level's own null.** Unrelated Wi-Fi-like levels still read 0.3 or more in 10% of windows and signal-strength steps in 8%, against 2% for AR(1) streams. Bursty, clipped levels have heavier tails than Bartlett's inflation captures. Steady Wi-Fi coupling still calls a stray sync debate about every 25 s (2.33 a minute), roughly as often as before.
- **Taps.** Sparse taps show a lag in 22% of unrelated windows, because a few spikes dominate the correlation. Sync itself stays low (2% reach 0.3).
- **Shared breath** reads 0.26, against 0.40 in the Tribunal: Signal Room's ±500 ms search and 4 s overlap hold about one breath, so chance is high for it.
- **Tension's scale.** Signal Room's tension_index averages 0.75 on plain white-noise envelopes, right at the threshold, so a noisy sensor can sit there. Hysteresis stops the repeats, but it also means a real jitter onset during a noisy stretch may not fire. The Tribunal weights tension by activity; Signal Room doesn't, and this change leaves that definition alone.
- **Cost.** A tick takes about 1.4 ms on average (3.9 ms at the 99th percentile), up from 1.1 ms (2.5 ms), well inside the 33 ms budget.
- **Real hardware.** None of the sync results above have been measured on a real webcam, microphone, ESP32 or laptop Wi-Fi adapter. Real sensor noise, auto-exposure and radio behaviour may sit differently against the chance table than these simulations do.
- **The offline demo page** (`Try Signal Room.html`) has its own small JavaScript engine for its three canned scenarios and still shows raw |r|.

---

# Real recordings, December 22

From `python bench/real_recordings.py`, which documents the datasets, licences and scoring. No Vers3Dynamics hardware was involved.

> **Licence note.** Wallhack1.8k is tagged CC BY 4.0, but its page also says “non-commercial research purposes only”. It is used here for open research. Don't use it, or anything made from it, in a product.

## First final test: Wallhack1.8k, scored once with settings already committed (`88ca10b`)

LOS is direct view and NLOS is through a wall. New detector:

| Recordings | Truth | Minutes | Time flagged as motion | Per-session range | Flag turned on |
|---|---|---|---|---|---|
| LOS | empty | 18.2 | 0.8% | 0-2% | 5 times, 16 per hour |
| LOS | walking | 39.6 | 60.4% | 4-100% | 329 times, 498 per hour |
| NLOS | empty | 18.1 | 0.0% | 0-0% | 0 times, 0 per hour |
| NLOS | walking | 38.7 | 23.4% | 0-91% | 217 times, 337 per hour |

Detector before this change, scored the same way:

| Recordings | Truth | Minutes | Time flagged as motion | Per-session range | Flag turned on |
|---|---|---|---|---|---|
| LOS | empty | 18.2 | 0.0% | 0-0% | 0 times, 0 per hour |
| LOS | walking | 39.6 | 26.4% | 0-100% | 39 times, 59 per hour |
| NLOS | empty | 18.1 | 75.4% | 58-93% | 17 times, 56 per hour |
| NLOS | walking | 38.7 | 87.0% | 0-100% | 5 times, 8 per hour |

- **False alarms fell sharply.** The old detector called an empty room "motion" 75% of the time in the through-wall setup, so its 87% walking score there meant little.
- **The new one misses a lot.** It catches 60% of walking in direct view and 23% through a wall.
- **Why.** The trigger is a fixed level chosen on recordings from different hardware. Through the wall, walking often clearly rises above the empty room without reaching it. A trigger set from each room's own quiet minute should do better. That would be a new method, and needs a new dataset to test fairly; this one has now been used.
- **The run stopped once** on a damaged packet partway through. The file reader was changed to skip such packets and the test was rerun in full; the detector was not touched.

## Choosing the settings: Demosthenous recordings

| Recordings | Truth | Before | After |
|---|---|---|---|
| 13 development sessions | walking | 66.9% | 79.2% |
| | still | 21.5% | 10.1% |
| | empty | 4.4% | 4.9% |

The targets were 85% of walking on average, at least 50% in the worst session, and empty rooms flagged at most 5% of the time, with empty rooms taking priority. A trigger of 0.12 reached 86.4% and 54% but flagged empty rooms 5.6% of the time, so 0.14 was used; it misses both walking targets (79.2%, worst session 43%). Most of the empty-room time comes from bursts in two sessions (s01, s02) that are as strong as walking. The person may still have been moving; the labels can't settle it.

---

# The next version of the detector, December 22

The first version used one fixed trigger for every room and a one-second window. This one learns its trigger from the first quiet minute (that minute's average plus four standard deviations, never above the old fixed trigger) and looks at three seconds at a time. It went through two rounds, each on recordings it had not seen.

## Round 1: locked at `19f3eb6`, then scored once

Two datasets from other homes and other hardware. This round used a one-second window averaged over three seconds.

| Recordings | Truth | Minutes | Time flagged as motion | Middle recording | Range | Flag turned on |
|---|---|---|---|---|---|---|
| one home, short walks | still | 19.4 | 1.0% | 0-4% | 3 times, 9 per hour |
| one home, short walks | walking | 11.6 | 18.3% | 0-41% | 38 times, 197 per hour |
| bedroom, nobody there | empty | 65.0 | 0.0% | 0-0% | 0 times, 0 per hour |
| bedroom, small movements | walking | 9.8 | 81.5% | 82-82% | 15 times, 92 per hour |

In the new home it noticed 37 of 84 walks; the version before it noticed 25. So the gain on the recordings used for tuning (60% to 94% in direct view, 23% to 62% through a wall) mostly did not carry over. Walking there changes the signal slowly and only a little, and the short window threw that away.

## Round 2: locked at `e713639`, then scored once

The window became a plain three seconds. These trials, from the University of St. Gallen, had not been opened before.

| Recordings | Truth | Minutes | Time flagged as motion | Middle recording | Range | Flag turned on |
|---|---|---|---|---|---|---|
| laboratory | empty | 297.8 | 1.0% | 0% | 0-16% | 596 times, 120 per hour |
| laboratory | still | 148.4 | 11.0% | 4% | 0-91% | 2651 times, 1072 per hour |
| laboratory | walking | 97.6 | 94.2% | 99% | 29-100% | 11875 times, 7299 per hour |
| living room | empty | 149.9 | 0.5% | 0% | 0-9% | 190 times, 76 per hour |
| living room | still | 71.8 | 12.7% | 7% | 0-91% | 1802 times, 1506 per hour |
| living room | walking | 48.8 | 85.3% | 90% | 23-100% | 6133 times, 7534 per hour |

The flag was on at some point in every walk, on every link.

- **It could answer only about a quarter of the time.** Packets came in bursts, and the detector makes no claim without enough of them. Those seconds are not in the table. On a link like these it would show nothing for most of a walk.
- **336 results, but only six walks.** Each trial is one person walking for two minutes, heard by 56 links at once. The links are not independent evidence.
- **Someone sitting at a desk often counts as movement,** 11% to 13% of the time, and up to 91% on some links.

## The same version on recordings already used

These are not a fair test, because they shaped the design.

| Recordings | Truth | Minutes | Time flagged as motion | Middle recording | Range | Flag turned on |
|---|---|---|---|---|---|---|
| one home, short walks | still | 19.4 | 1.9% | 2% | 0-4% | 7 times, 22 per hour |
| one home, short walks | walking | 11.6 | 27.1% | 25% | 5-55% | 54 times, 279 per hour |
| bedroom, nobody there | empty | 65.0 | 0.0% | 0% | 0-0% | 0 times, 0 per hour |
| bedroom, small movements | walking | 9.8 | 88.3% | 88% | 88-88% | 19 times, 116 per hour |

In the first home it now notices 53 of 84 walks. **That home is still a clear weakness:** nearly three quarters of walking time is missed.

Through-wall walking has not been retested on unseen recordings.
