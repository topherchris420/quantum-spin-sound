# Can one Wi-Fi link distinguish walking from quiet?

**Windows ARM64 • Qualcomm FastConnect 6900 • RSSI protocol v1**

This is a local feasibility experiment. The question is whether movement across one fixed link produces more motion flags than either an empty room or a seated person. There are no laptop measurements in this kit.

Windows Native Wi-Fi returns a single driver-reported signal strength in dBm when supported. Polling 20 times a second gives 20 opportunities to read a value. Repeated numbers may be cached or genuinely steady. There is no per-packet clock or independent measure of the driver refresh rate. CSI describes the radio channel across subcarriers. This path cannot retrieve CSI or validate PR #13's multichannel results. The method cannot identify people, infer quiet occupancy, or support safety decisions.

## Before you begin

Use only your own private room, router, laptop and network. Explain the purpose, timing, sensitivity of movement logs, retention period and right to stop to everyone affected, including anyone who could enter. Proceed only with affirmative consent. Agree on deletion before starting. On withdrawal, stop with Ctrl+C and delete affected local files as agreed. Do not monitor adjacent rooms, visitors or public spaces. Keep recordings out of cloud-synced folders. No traffic generator, network scan, packet capture, camera, mic, server or upload is needed. Wi-Fi must remain associated during capture. Scoring can run completely disconnected.

Extract to a private local directory. Open PowerShell in `signal-room`. Use installed ARM64 CPython 3.12. Setup may need internet once. The NumPy pin has a Windows ARM64 wheel. No PowerShell activation, administrator access or policy workaround is needed.

```powershell
py -3.12 -m venv .venv-rssi
$py = ".\.venv-rssi\Scripts\python.exe"
& $py -c "import platform,sys; print(sys.version, platform.machine())"
& $py -m pip install --only-binary=:all: numpy==2.3.5
& $py -m unittest -v test_rssi_trial
& $py rssi_trial.py list
& $py rssi_trial.py probe --adapter FastConnect --consent
```

Check for ARM64 and the expected connected Qualcomm description. If the launcher selects another interpreter, run the intended installed ARM64 python.exe by its full path to create the environment. In a new PowerShell window set `$py` again. If two adapters match, choose the connected zero-based index from `list` and use it in place of FastConnect in every command. Enumeration may change after reconnecting.

The 15 s probe prints counts only. Move across the path a few times. Require at least 270/300 valid polls and more than one distinct level on a repeat crossing probe before attempting the study. This is a proposed readiness screen, not proof of sensitivity. If flat, disconnected or denied, check association, normal WLAN service, approved driver and local policy. Stop if unsupported. Keep the negative feasibility result. No percentage conversion, driver modification or fallback to simulated data.

## Lock the procedure before inspecting results

1. Mark one unobstructed path across the router-to-laptop line, preferably near its midpoint. Start with the devices roughly 3 m apart in one room if practical. Mark chair location, endpoint positions, heights, lid angle and route. Do not handle the laptop during a trial. Keep power, orientation, band, router, doors, fans, curtains, traffic and furniture fixed. Prevent sleep. Avoid downloads, pets and other movement. Keep the timer off the test network.
2. Record the date, OS build, adapter model and driver version, band/channel, route length, geometry, background traffic, known interference and consent status privately. Use session numbers only. No names, address, SSID, MAC, credentials or exact location are required. The reader does not verify band switches or roaming. Note any you observe.
3. Use one consenting adult, ideally yourself, for all three runs. Start a silent stopwatch at GO. Rehearse the timetable before recording. Use a timer or consenting timekeeper outside the sensing area to independently log deviations. Leave the room by 00:20. Keep it empty through 01:20 as an unscored baseline. The next 20 s are for positioning. Each subsequent gap is also 20 s. Enter, exit, sit or reset during gaps only. The last second is an unlabeled end marker.
4. **Empty** means no one in the room for 600 s. **Still** means seated quietly for 120 s with normal breathing. **Walking** means six separate 20 s bouts at a comfortable consistent pace, moving back and forth between the same marks across the link. During each 20 s pause return to the start and stand still. Begin walking at the cue. Count bouts, not individual crossings. Enter or leave promptly and restore the door position during gaps.
5. Run the three predetermined orders below, separated by a short break. These rotate the three conditions through early, middle and late positions. Use the same setup across runs. If possible repeat the entire series on a different day as a new, separately reported set. Do not select the best run.

| Session | First | Second | Third |
| --- | --- | --- | --- |
| 1 | Empty | Still | Walking |
| 2 | Still | Walking | Empty |
| 3 | Walking | Empty | Still |

Each session lasts 18 min 1 s. Three sessions give 30 planned empty minutes, 6 seated minutes and 18 walking bouts totaling 6 minutes. Print all cues before recording. The recorder prints GO and completion only. It does not prompt during the session.

```powershell
1..3 | ForEach-Object { & $py rssi_trial.py plan $_ }
& $py rssi_trial.py record 1 rssi-local\s1 --adapter FastConnect --consent
& $py rssi_trial.py record 2 rssi-local\s2 --adapter FastConnect --consent
& $py rssi_trial.py record 3 rssi-local\s3 --adapter FastConnect --consent
```

Run each record command separately. Each requires a fresh folder. Before viewing data, use a plain text editor to fill the last cell of each row in that session's `review.csv`. For example, change `1,100,700,empty,` to `1,100,700,empty,keep` only if the room was actually empty. Enter `exclude` for a wrong condition, uncertain timing, a missed cue by over 1 s or a disturbance. Log the reason privately. Do not relabel based on signal strength. If baseline was interrupted, the laptop moved, a known handoff occurred or the machine slept, mark all blocks excluded, document the failure and repeat in a new folder. Preserve the deviation record and disclose replacements. Interrupted recordings lack a completion file and are intentionally unscorable.

## Convert and score offline

```powershell
& $py rssi_trial.py convert rssi-local\s1 rssi-local\s2 rssi-local\s3 --out rssi-local\scores
Get-Content rssi-local\scores\summary.json
Start-Process ..\wifi-sensor-check\index.html
```

Choose only the three **WINDOWS_RSSI-*.csv** files in the scores folder. Replace the built-in sample. Keep the sensor's own answers with 2 s skipped after and 1 s before changes. Save the HTML report locally with its check code and keep the session JSON files, summary, review, source and settings together. Do not enter identifying details. A repeat conversion to a fresh folder should reproduce the CSV bytes and check code. Changed thresholds or skips are exploratory tuning. Lock them and collect new sessions before testing again.

### What the files mean

- `plan.json` fixes the order, settings, source, versions and code checksums. `raw.csv` records source, session, 20 Hz slot, actual elapsed query completion time in seconds, whole dBm and status. Unavailable, missed or late polls have no usable dBm. There is no interpolation. `complete.json` checks the plan and raw bytes. Checksums detect edits, they cannot authenticate consent, labels or hardware.
- This path retains dBm directly. The generic Signal Room replay format is timestamp and amplitude columns with no truth or missing-poll ledger. Its current recorder rounds amplitudes to three decimals. Do not feed those files to this converter or the sensor check. For example, −70 dBm gives an amplitude near 0.000316, rounded to zero by that export.
- Conversion uses Signal Room's unchanged single-channel MotionDetector, with amplitude `10**(dBm/20)`, sensitivity 3, 0.6 s window, 8 or more observations, 2 s warmup, adaptive floor and existing on/off hold. The quiet minute controls conditions. RSSI does not use the three-second CSI trigger. Evaluate causally every 0.2 s over the entire run including transitions. The CSV is `time,truth,sensor` in seconds, using `empty`, `still`, `walking` and `unknown` for excluded intervals. A blank sensor means no live answer. No trigger slider is needed.
- Each JSON records poll counts, distinct levels, changes, baseline availability, block outcomes and SHA-256 checksums. An identical value can be a valid poll without representing a new measurement. An answer can briefly remain live after missing a poll until the detector lacks enough recent readings. A flat trace, failed baseline or low coverage is a limitation even with a quiet scorecard.

### Read the denominators first

| Measure | Definition |
| --- | --- |
| Poll fraction | Valid polls divided by scheduled polls in kept blocks |
| Live fraction | Live seconds divided by kept seconds, before trimming |
| Coverage | Scored seconds divided by kept seconds minus 3 s per kept block. Trim 2 s after and 1 s before each contiguous live run, including gaps. Short runs can contribute zero |
| Full plan yield | Scored seconds divided by all planned seconds, including excluded blocks and margins |
| Walking time | Flagged seconds divided by scored walking seconds. Also report flagged seconds divided by eligible walking seconds as a conservative view |
| Empty and seated false alarms | Report separately. Each on-run in scored time counts once, including on at the first scored tick. Report count, flagged seconds, flagged fraction and count × 3600 / scored seconds |
| Walk events | One scheduled bout per opportunity. Require at least 90% post-trim coverage and known flags at and immediately before onset. Count already-on separately. A hit needs an observed off-to-on transition during the full bout. A complete bout with no transition is a miss. Missing evidence is insufficient. Report hit/(hit + miss), all five counts and median delay among hits |

Null means no denominator. The browser counts contiguous walking segments and can split a walk at gaps or credit an already-on sensor. Use the JSON for planned bouts, coverage and exclusions. All time shares and episode counts use the browser's default trims. Report unrounded seconds and session results alongside pooled totals. Frames from one link are correlated and are not independent trials.

Before interpreting a run require at least 90% live empty baseline and 90% scoring coverage in each kept block. Retain any failures and report why they failed. Compare walking share with **both** quiet shares per session. If either quiet share matches or exceeds walking, the test does not demonstrate separation in that run. Even consistent separation here is exploratory. A zero count across 29.85 scored empty minutes still allows about 6 false alarms/hour at the one-sided 95% Poisson upper bound, computed as −ln(0.05)/hours under a constant independent rate. To bring this bound below one/hour takes more than 2.996 scored empty hours without an alarm. Do not pool seated time with empty time to reach it.

## Dry run without hardware

```powershell
1..3 | ForEach-Object { & $py rssi_trial.py simulate $_ "rssi-local\demo$_" }
& $py rssi_trial.py convert rssi-local\demo1 rssi-local\demo2 rssi-local\demo3 --out rssi-local\practice
```

The fixture uses deliberately artificial changes, outages and one missed bout. Expect three empty-room alarm episodes, 1,770 scored empty seconds, 351 scored seated seconds and 17 of 18 simulated bouts noticed. These are test expectations only. Simulation and live session folders cannot be combined. Do not rename simulation exports as measurements.

## Source record

Reviewed 23 December 2026 against [PR 13](https://github.com/topherchris420/quantum-spin-sound/pull/13) and [main b7356b5](https://github.com/topherchris420/quantum-spin-sound/tree/b7356b5c521da63a63bd749b074362c5479b1dbe). See [Signal Room §4](README.md#4-wi-fi-motion-sensing-no-camera), [the sensor check](../wifi-sensor-check/README.md), [Microsoft Native Wi-Fi](https://learn.microsoft.com/en-us/windows/win32/api/wlanapi/nf-wlanapi-wlanqueryinterface) and [NumPy 2.3.5 files](https://pypi.org/project/numpy/2.3.5/#files).
