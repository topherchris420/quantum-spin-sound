# Calibration results, December 19

The December 19 Tribunal (commit `aec97de`, "before") against the calibrated engine ("after"), from `python bench/benchmark.py --compare <old server.py>`. Every stream is synthetic and scaled like a normalized sensor level, so the activity gate is open and only the correlation and trigger logic are measured. These are simulations of the engine, not recordings from a camera or microphone.

### 1. False synchronization: unrelated pairs, one 5 s window (600 pairs each)

| noise | before mean | before 95th pct | before ≥ 0.3 | after mean | after 95th pct | after ≥ 0.3 |
|---|---|---|---|---|---|---|
| white noise | 0.22 | 0.28 | 2% | 0.01 | 0.06 | 0% |
| AR(1) 0.5 | 0.26 | 0.35 | 20% | 0.02 | 0.09 | 0% |
| AR(1) 0.9 | 0.43 | 0.61 | 88% | 0.03 | 0.18 | 1% |
| AR(1) 0.97 | 0.56 | 0.79 | 94% | 0.05 | 0.28 | 5% |
| slow rhythms | 0.41 | 0.76 | 66% | 0.05 | 0.31 | 6% |

### 2. Detection power: b follows a by 300 ms (300 pairs each)

| coupling | before mean sync | before ≥ 0.3 | before lag ±67 ms | after mean sync | after ≥ 0.3 | after lag ±67 ms |
|---|---|---|---|---|---|---|
| AR(1) 0.9, rho 0.5 | 0.53 | 98% | 62% | 0.12 | 14% | 64% |
| AR(1) 0.9, rho 0.7 | 0.69 | 100% | 97% | 0.38 | 67% | 98% |
| AR(1) 0.9, rho 0.9 | 0.90 | 100% | 100% | 0.77 | 100% | 100% |
| slow rhythms, rho 0.5 | 0.58 | 98% | 45% | 0.12 | 14% | 46% |
| slow rhythms, rho 0.7 | 0.72 | 99% | 73% | 0.27 | 41% | 73% |
| slow rhythms, rho 0.9 | 0.90 | 100% | 100% | 0.71 | 100% | 99% |

### 3a. False debates per minute on unrelated streams (10 min each)

| streams | before | after |
|---|---|---|
| white noise | 0.10 | 0.10 |
| AR(1) 0.9 | 1.50 | 0.00 |
| slow rhythms | 0.10 | 0.00 |

### 3b. Steady coupling (6 min each): every sync debate is a false alarm

| coupling | before mean sync | before debates/min | after mean sync | after debates/min |
|---|---|---|---|---|
| AR(1) 0.97, rho 0.9 | 0.88 | 0.83 | 0.69 | 0.33 |
| AR(1) 0.9, rho 0.8 | 0.78 | 0.33 | 0.55 | 0.33 |
| shared breath + own noise | 0.82 | 0.17 | 0.40 | 0.00 |

### 3c. Real events, chatter and cost

| measure | before | after |
|---|---|---|
| coupling switches detected | 87% | 87% |
| median latency to debate (s) | 2.75 | 2.82 |
| stray sync debates per min | 0.50 | 0.00 |
| jitter onsets detected | 100% | 92% |
| median latency to debate (s) | 0.23 | 0.23 |
| tension debates per min while hovering near 0.75 | 2.40 | 0.40 |
| ms per 33 ms tick, mean | 0.90 | 1.33 |
| ms per tick, 99th pct | 1.64 | 1.99 |

## What changed and why

1. **sync_score now measures correlation above chance.** Before, sync was the raw peak |r| over 61 lags. Unrelated slow streams scored 0.43 on average at AR(1) 0.9 and 0.56 at 0.97, so 88% to 94% of unrelated windows read as "synchronized" (0.3 or more). The engine now estimates each window's chance level from the two streams' persistence (Bartlett's variance inflation, looked up in a table calibrated on 12,000 simulated unrelated pairs) and reports (|r| − chance) / (1 − chance). Both streams are also detrended first, so a shared drift in level isn't read as shared motion.
2. **The chance bar sits at 0.85 × the 95th percentile, to keep slow breathing responsive.** At the full 95th percentile, a breath seen by both sensors (one ~0.25 Hz rhythm, under two cycles per window) averaged 0.16 sync, too dull to drive the plate. At 0.85 it averages 0.40, while unrelated streams still reach 0.3 in at most 6% of windows (slow rhythms) and at most 1% for AR(1) up to 0.9.
3. **Sync debates need a move between "no evidence" and "clear evidence".** Coupling between very slow signals is estimated with wide error in 5 s, so the calibrated score wanders. Shifts are now measured on 1 s averages and must run between 0.20 or below and 0.60 or above (still more than 0.40 within 3 s), and only once the full window is filled.
4. **Tension debates have hysteresis.** After firing, tension must stay below 0.60 for 2 s before it can fire again. A crossing during another debate's cooldown fires when the cooldown ends, if tension is still high.

## The trade-off

Weak and moderate coupling now reads low: at correlation 0.5 in slow signals, sync averages 0.12 where it used to read 0.53. In one 5 s window that strength can't be told apart from chance, because unrelated slow signals reach it too. Strong coupling (0.9) still reads 0.71 to 0.77, and the lag is found just as accurately as before.

## Still open

- **Stray sync debates:** steady, very persistent coupling (AR 0.97) still calls one about every 3 minutes (0.33 per minute, down from 0.83). One of those landed on a jitter onset in the jitter test and delayed its tension debate past the 6 s window, which is the one missed onset (11 of 12).
- **Real hardware:** none of this has been measured on a real webcam and microphone. Real sensor noise, auto-exposure and room echo may sit differently against the chance table than these simulations do.
- **Signal Room:** it has its own engine and trigger, and this change doesn't touch them.
