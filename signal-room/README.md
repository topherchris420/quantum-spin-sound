# Signal Room
**Vers3Dynamics / Projects Beyond Art · Instrument 01**

A localhost-only audiovisual instrument in the spirit of Experiments in Art and Technology. Move a hand, make a sound, and compare the two traces. The standing-wave plate responds immediately; the R.A.I.N. Telex prints four perspectives when the signals change sharply.

## Watch Wi-Fi notice someone walking

![Replay of a real recording. A line rises when someone starts walking, and a strip marks the walking the detector caught and missed.](real-recording.gif)

Real recordings, no camera, mistakes included. Open **Watch a real recording.html** to play a typical walk and the worst one from the first version of the detector. It works offline and needs no hardware.

The current version, on recordings it had never seen, with settings locked first:

| Where | Walking caught | Empty room wrongly flagged |
|---|---|---|
| A living room | 85% of the time | 0.5% of the time |
| A laboratory | 94% of the time | 1.0% of the time |

Those figures cover six walks, and only the quarter of the time when enough packets arrived to give an answer. In another home, used to improve it, it still misses most walking (27% of the time caught, 53 of 84 walks noticed). Walking through walls hasn't been retested on unseen recordings. Signal Room has not been tested on hardware of our own. [Full results, failures included](bench/RESULTS.md#the-next-version-of-the-detector-december-22)

**Want to test your own sensor this way?** Use the [Wi-Fi sensor check](../wifi-sensor-check/README.md).

The recordings are other people's: [Khamaisi, Azizi and Rodrigues](https://zenodo.org/records/23574119), [Hari Prasad Sampatirao](https://zenodo.org/records/24669078) and [Warley Fernandes Xavier](https://zenodo.org/records/23960575) (all CC BY 4.0), [Andreas Demosthenous](https://github.com/AndrewDemsDS/esp32-wifi-csi-presence) (MIT), and [Wallhack1.8k](https://zenodo.org/records/13950918) by Julian Strohmayer and Martin Kampel, which is for non-commercial research only.

```text
Signal-Room/
├── README.md
├── requirements.txt
├── Start Signal Room.cmd
├── Try Signal Room.html
├── Watch a real recording.html   # real Wi-Fi recordings, offline
├── launch.py
├── server.py
├── index.html
├── wifi_motion.py        # optional Wi-Fi motion sensing (section 4)
├── test_signal_room.py
├── test_wifi_motion.py
├── test_real_recordings.py
├── test_sync_calibration.py
├── test_browser_parity.py
├── check_browser_analysis.cjs
├── check_offline_browser.py
├── check_replay.py
├── smoke_test.py
└── bench/                # sync benchmark (simulated) and Wi-Fi benchmark (real recordings)
```

## 1. Try it first, then go live

**No install or permissions:** Extract the ZIP, then open **Try Signal Room.html**. Try **Motion leads**, **Sound leads**, then **Break the rhythm**. This file works offline and does not use a camera, microphone, server, or AI model. Sound is optional and off by default.

**Live camera and mic:** Install Python **3.12** if needed, then use a current desktop browser (Chrome or Edge recommended).

- **Windows:** Double-click **Start Signal Room.cmd** in the extracted folder. If SmartScreen or system policy blocks local scripts, do not bypass it; open PowerShell in the folder and run `py -3.12 launch.py` instead if your policy allows.
- **macOS / Linux:** Open a terminal in the extracted folder and run `python3.12 launch.py`. On systems that package venv separately, install the Python 3.12 venv component first.

The launcher sets up an isolated environment and installs pinned packages on the first run. It then opens **http://127.0.0.1:8000/** (or prints the address if no browser opens). Leave the terminal running. If port 8000 is busy, stop the other local instance or set `SIGNAL_PORT` before launching. The first install needs internet access; later launches don't download dependencies again unless requirements change.

The live app's **Run demo** button also lets you explore without granting permissions. Leave the sound muted to start. **Hold plate** freezes the pattern while analysis continues.

To use your own inputs, click **Stop**, then **Start camera + mic** and allow both permissions. For a simple comparison, move your hand and tap near the mic repeatedly with an irregular rhythm. Try moving first, then try tapping first. Avoid loud sounds; keep system volume low and use headphones if the drone is enabled. The mic measures total signal energy; it cannot isolate breath from speech, music or room sound. **Stop** closes the connection, turns off media tracks and stops synthesis. **Ctrl+C** stops the server.

## 2. Add a local Ollama model (optional)

Download [Ollama](https://ollama.com/download) for your OS. Open the app if it normally runs as a tray application. If it is not already serving, open a second terminal and run:

```sh
ollama serve
```

Leave that terminal open, then in another terminal:

```sh
ollama pull llama3.2
ollama list
```

The server checks the local [Ollama generate endpoint](https://docs.ollama.com/api/generate) when a debate starts; restarting Signal Room is not required after pulling the default model. Initial model download needs internet; running the prototype with a downloaded model does not. No cloud model, API key or account is required. If the endpoint is unavailable, the model isn't downloaded yet, or a call times out, the current debate falls back to labeled deterministic rules. The next debate retries Ollama. To explicitly disable Ollama, start the server with the environment variable `SIGNAL_MOCK=1`. To use Mistral, pull it with `ollama pull mistral`, set `SIGNAL_MODEL=mistral`, then restart Signal Room. In PowerShell set an environment variable as `$env:SIGNAL_MODEL = "mistral"`; in macOS/Linux use `export SIGNAL_MODEL=mistral`. If port 8000 is occupied, set `SIGNAL_PORT` before starting and open that port at 127.0.0.1.

## 3. How the four layers fit

| Layer | Implementation |
|---|---|
| Live capture | The browser reduces each camera frame to an 80×60 grayscale difference and samples the mic to estimate RMS and optional voiced pitch. It sends short timestamped numeric packets, never images or audio. |
| Signal engine | FastAPI timestamps arrivals and keeps roughly five seconds per connection in a bounded deque. NumPy resamples the envelopes to 150 points at 30 Hz. The engine emits a packet about every 33 ms, including stale/warmup status instead of repeating old data. Long gaps reset the window. |
| Tribunal | A separate asyncio task reviews a frozen numeric snapshot. James → Jasmine → Luca → Elena; each receipt arrives as its role completes. A five-second cooldown and one-slot, latest-event queue avoid a buildup during slow inference. Stopping cancels pending app tasks; Ollama may take longer to release the model. |
| Orpheus / ECHO | Canvas draws a blended square-plate Chladni-style field using `requestAnimationFrame` (targets 60 fps on a 60 Hz display, not a device guarantee). WebAudio uses a quiet, user-enabled harmonic drone. Sync shifts pitch, lead/lag moves the stereo image, and tension changes filter resonance and the field. Reduced-motion mode limits redraws and removes the autonomous ripple. |

`sync_score` says how far the best match beats chance. The engine finds the largest fixed-overlap Pearson cross-correlation, positive or negative, over ±500 ms, with each 4 s overlap's straight-line trend removed first so a shared drift in level isn't read as shared motion. Slow, persistent signals (a swaying hand, a drifting mic level, the smoothed Wi-Fi level) correlate by chance far more than fast ones, so the engine looks up a chance level from how persistent both streams are (Bartlett's variance inflation, against a table built from 12,000 simulated unrelated pairs; see `bench/`). Sync is (|r| − chance) / (1 − chance), where chance is 0.85 × the level unrelated streams reach 95% of the time. 0 means within chance and 1 an exact match. The raw |r| (`sync_raw`), the signed coefficient and `chance_r` are also reported. `phase_lag` maps −500 to +500 ms onto 0–1. A lead or lag is shown only when |r| beats the full 95th-percentile chance level; otherwise quality reads *within chance*. Positive signed lag means motion leads sound; 0.5 is either zero lag or the safe neutral value when lag cannot be resolved. Distinguish those with nullable `lag_ms`. `phase_deg` is a separate wrapped phase angle for B relative to A at a shared spectral bin, estimated from overlapping segments and withheld when our heuristic gates are not met. `tension_index` is the mean fraction of each normalized envelope's power at or above 4 Hz. All three primary metrics are 0–1. Flat signals suppress analysis; periodic near-ties suppress the lead estimate, and a sufficiently strong anti-correlation can still give high sync.

The tribunal triggers when tension reaches 0.75, or when sync, averaged over 1.5 s, moves more than 0.40 within 3 s between "no evidence" (0.20 or below) and "clear evidence" (0.60 or above). After a tension debate, tension has to stay below 0.60 for 2 s before another can fire; after a sync debate, the 3 s range of sync has to settle below 0.32. Both wait for the full five-second window. `bench/RESULTS.md` has the simulated before-and-after numbers. Back-to-back triggers may be suppressed during cooldown or coalesced into the newest waiting event. Receipts are hypotheses, not findings. The instrument explicitly reports **UNCERTAIN** on physical causes because neither a causal intervention nor an independent control exists in the snapshot. Phase/coherence gates and trigger thresholds are heuristics, not significance tests. Timing includes sensor and browser pipeline delays; use calibrated equipment and independent controls for measured physical delays. The plate is a simulation, not footage or a measurement of a vibrating plate.

The app serves only loopback, rejects cross-origin WebSockets and saves no captures or receipts. Only summary telemetry and prior turns in the current debate are sent to the loopback Ollama process. If Ollama is shared, separately configured, or logged, its own settings still apply. Use only on a trusted personal machine and don't publish or forward the local port.

## 4. Wi-Fi motion sensing (no camera)

> **Use this only in your own home, on your own network and equipment, and only where the people present know it's running.** It senses that something moved, not who, but it can still tell when someone is home and moving about, so treat it with the same care as a camera.

Signal Room can take Stream A from Wi-Fi instead of the webcam. When someone moves, they change how the radio signal bounces between a transmitter and a receiver. Radios that report **channel state information (CSI)** give the strength of every subcarrier for every packet; a still room keeps that pattern steady and a moving body makes it fluctuate. `wifi_motion.py` turns those reports into a 0–1 motion level and a *motion / still* flag. The page's **Start Wi-Fi + mic** button then compares that level with the mic. The camera is never opened.

### What hardware it needs

An ordinary laptop **cannot** capture CSI: the standard Wi-Fi drivers on Windows, macOS and most Linux machines don't expose it. That includes current Wi-Fi 6E cards such as the Qualcomm FastConnect 6900 and Intel AX210 on Windows. A laptop can still give signal strength (the signal-strength row below). For real channel data you need one of these:

| Source | Hardware | `SIGNAL_WIFI` value | Notes |
|---|---|---|---|
| ESP32 over USB (recommended) | An ESP32 board running Espressif's [esp-csi](https://github.com/espressif/esp-csi) (`csi_recv_router`, or a `csi_send` / `csi_recv` pair) or [ESP32-CSI-Tool](https://github.com/StevenMHernandez/ESP32-CSI-Tool) | `esp32-serial:/dev/ttyUSB0` (Windows `COM4`, macOS `/dev/cu.usbserial-…`) | Add `,baud=115200` if your firmware doesn't print at 921600. Needs pyserial (in `requirements.txt`). |
| ESP32 over the network | The same firmware, set to send its `CSI_DATA` lines by UDP | `esp32-udp:5566,from=192.168.1.40` | Listens on all interfaces; `from=` ignores every other sender. |
| Raspberry Pi 3B+ / 4 | [Nexmon CSI](https://github.com/seemoo-lab/nexmon_csi) on the Pi's bcm43455c0 | `nexmon-udp:5500` | Run Signal Room on the Pi, or forward port 5500 to your laptop and add `from=`. Other Nexmon chips use a format this version doesn't decode. |
| Intel 5300 | The Linux 802.11n CSI Tool | `replay:capture.csv` | Record with the tool, export amplitudes as `t,amp1,amp2,…` (for example with the csiread Python package), then replay. Live capture isn't supported. |
| Windows or Linux laptop, signal strength only | The laptop's own Wi-Fi adapter, connected to your router | `rssi` (first connected adapter), or `rssi:wlan0` on Linux, `rssi:FastConnect` or `rssi:1` on Windows | Low fidelity: one number in 1 dB steps, refreshed only as often as the driver updates it. Expect it to notice someone walking between the laptop and the router, and little else. Windows uses the built-in Native Wifi API, so nothing extra to install. Not available on macOS. |
| No hardware | | `synthetic` | A simulated room where someone walks for 7 s out of every 20. |

For a controlled Windows laptop trial, use the [local RSSI recorder and offline protocol](RSSI.md). It saves raw dBm, checks coverage and exports labeled files without opening a microphone.

**Placement.** CSI sees movement best near the line between transmitter and receiver. A practical setup is an ESP32 across the room from your router, with something on the network sending it steady traffic (esp-csi's router example pings the router itself). Aim for at least 50 packets per second; the status line shows the rate.

### Run it

```sh
# macOS / Linux
export SIGNAL_WIFI=esp32-serial:/dev/ttyUSB0
python3.12 launch.py
```

```powershell
# Windows PowerShell, with an ESP32 on COM4
$env:SIGNAL_WIFI = "esp32-serial:COM4"
py -3.12 launch.py

# Windows PowerShell, no extra hardware: the laptop's own signal strength
$env:SIGNAL_WIFI = "rssi"
py -3.12 launch.py
```

The Wi-Fi status line under the readout appears as soon as the page loads. Keep the room still for the first minute while it learns the room, then press **Start Wi-Fi + mic**. Only the microphone is requested.

To watch the meter on its own, record a session, or replay one:

```sh
python wifi_motion.py esp32-serial:/dev/ttyUSB0                   # live meter in the terminal
python wifi_motion.py esp32-serial:/dev/ttyUSB0 --record room.csv  # also save amplitudes
SIGNAL_WIFI=replay:room.csv,loop=1 python server.py               # play it back through Signal Room
```

Nothing is saved unless you use `--record`.

### How it works

Each packet's subcarrier amplitudes are divided by their own mean, which cancels the automatic gain jumps cheap radios make, and guard and null subcarriers are dropped. Over the last 0.6 s, the spread of each subcarrier (its coefficient of variation) is averaged across subcarriers. A noise floor tracks a low quantile of that energy, so it learns the quiet room; while motion is flagged it doesn't rise for two minutes, so a long walk isn't mistaken for the new quiet. The motion level is how far the energy sits above the floor (`sensitivity=3` by default; add `,sensitivity=2` to the source to make it more sensitive). 

The *motion / still* flag uses a separate measure. Packet noise is unrelated from one packet to the next, while a moving body changes neighbouring packets alike, so the flag looks at the part of the variation that carries over from each packet to the next (the lag-1 autocovariance) over the last three seconds. **Keep the room still for the first minute:** the detector uses it to learn how much this room varies on its own, and sets its trigger just above that. Until then, and if someone moves during that minute, it uses a fixed trigger of 0.14. Movement far above the noise floor also counts, because fast walking can change completely between packets at 20 to 30 packets per second. Movement that lasts more than two minutes, such as a fan, becomes the room's usual state. Signal strength alone (`rssi`) has one number per packet and keeps the older floor-based rule.

The level trails the movement by about 0.4 s because of its window, so the server pairs it with the mic reading from 0.4 s earlier before measuring lead and lag. Radio and serial delays aren't included in that correction.

### What it can't tell you

- It detects **movement**, not presence. Someone sitting still reads as *still*. Breathing detection would need a cleaner link and a different method.
- Pets, fans, doors, curtains and other devices' traffic all move the channel. The tribunal says so, and Elena still returns **UNCERTAIN**.
- It doesn't identify people, count them or locate them.
- It isn't a security or safety device.

## 5. Verify

In the virtual environment, run:

```sh
python -m unittest -v
python smoke_test.py
```

On Windows, either activate the environment or replace `python` in those two commands with `.\.venv\Scripts\python.exe`. The smoke test starts its own loopback server and a delayed Ollama-compatible test endpoint, so stop any existing Signal Room and Ollama processes on ports 8000 and 11434 first. The test also checks fallback with no Ollama, WebSocket origin rejection, 30 Hz delivery, and the ordering of the four receipts.

### Standalone browser parity

The single-file edition runs the same 150-sample, 30 Hz analysis as the Python engine:
fixed 120-sample detrended correlation across ±15 lags, a persistence-adjusted chance
lookup, the same quiet/within-chance/ambiguous/observable gates, ≥4 Hz power fraction,
and the optional shared-bin spectral phase estimate. The browser UI uses signed lag
for panning; it does not mistake the optional spectral angle for a lead. The readout
distinguishes raw |r| from calibrated sync and shows the scaled sync floor; the full
simulated 95th-percentile cutoff, not that scaled floor, gates reported lag.

Node (24 in CI) executes the exact inline JavaScript with the same 60 windows passed
to Python by `test_browser_parity.py`. On the 48 seeded unrelated persistent pairs,
raw |r| reached 0.30 in 39 windows; calibrated sync reached 0.30 in 2, and a lag was
reported in 4. This is a small synthetic regression set, not an independent estimate
of false alarms, a significance guarantee across rolling windows, or validation on
real rooms, microphones, or Wi-Fi. Regular rhythms can yield competing peaks, and
common drivers or inverted relationships can still align. A lead does not show cause.

The separate offline Chromium smoke test checks a local `file://` open, keyboard
controls, the two signed lag directions, chance withholding, changing canvas pixels,
opt-in audio and mute, and absence of network/device calls. It checks audio state,
not sound quality. Run it with Playwright installed and an available Chromium:

```sh
python -m pip install playwright==1.62.0
python check_offline_browser.py "$(command -v google-chrome)"
```

The standalone edition still uses only simulated inputs and refreshes its analysis
five times per second; it is not the live server's 30 Hz stream. Its rule-based Telex
reports on explicit scenario changes rather than running the live debate triggers.
There are no new
runtime dependencies, permissions, network calls, or model requests for the HTML.
The existing Atlas deployment and any previously downloaded ZIP are separate copies.

### Validation of this build

- Clean Python 3.12 environment: requirements installed and all six tests passed.
- Loopback smoke test: 33.3 ms median telemetry interval with the rules fallback and again with a deliberately delayed Ollama-compatible endpoint. Each run received four ordered receipts; a foreign origin was rejected.
- Chromium: recovered the demo's +233 ms lead, rendered both canvases, enabled WebAudio, and verified Hold/Resume. At 360 px there was no horizontal overflow. A synthetic webcam and a 440 Hz mic file exercised capture; the pitch read 440 Hz, and Stop ended both tracks and closed the audio context.
- A physical camera/mic, human listening on speakers/headphones, and a downloaded Ollama model were not tested. The delayed test endpoint only verifies the app's request/response and scheduling contract.

### Validation of the Wi-Fi layer

- 26 unit tests pass (Python 3.13): ESP32 and Nexmon parsing, Linux and Windows signal strength (Windows through a stand-in for the Native Wifi API), a UDP round trip, record and replay, the server's Wi-Fi mode, and walking against still in simulated rooms. Across 20 simulated rooms there were no wrong motion or still calls outside the 3 s after each change.
- With `SIGNAL_WIFI=synthetic`, a Wi-Fi + mic WebSocket session got live Wi-Fi status at 100 packets per second, filled the five-second window, and flagged the simulated walk. The smoke test still passes.
- Not tested: any real radio (ESP32, Nexmon, Intel 5300, or a laptop adapter on Windows or Linux) and the new button in a browser. Thresholds come from simulation and may need tuning on real hardware.
