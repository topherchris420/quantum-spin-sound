# Signal Room
**Vers3Dynamics / Projects Beyond Art · Instrument 01**

A localhost-only audiovisual instrument in the spirit of Experiments in Art and Technology. Move a hand, make a sound, and compare the two traces. The standing-wave plate responds immediately; the R.A.I.N. Telex prints four perspectives when the signals change sharply.

```text
Signal-Room/
├── README.md
├── requirements.txt
├── Start Signal Room.cmd
├── Try Signal Room.html
├── launch.py
├── server.py
├── index.html
├── test_signal_room.py
└── smoke_test.py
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

`sync_score` is the magnitude of the best fixed-overlap Pearson cross-correlation over ±500 ms; the signed coefficient is also shown. `phase_lag` maps −500 to +500 ms onto 0–1. Positive signed lag means motion leads sound; 0.5 is either zero lag or the safe neutral value when lag cannot be resolved. Distinguish those with nullable `lag_ms`. `phase_deg` is a separate wrapped phase angle for B relative to A at a shared spectral bin, estimated from overlapping segments and withheld when our heuristic gates are not met. `tension_index` is the mean fraction of each normalized envelope's power at or above 4 Hz. All three primary metrics are 0–1. Flat signals suppress analysis; periodic near-ties suppress the lead estimate, and a sufficiently strong anti-correlation can still give high sync.

The tribunal triggers when tension crosses 0.75 or sync moves by more than 0.40 against a measurement within the preceding three seconds. Back-to-back triggers may be suppressed during cooldown or coalesced into the newest waiting event. Receipts are hypotheses, not findings. The instrument explicitly reports **UNCERTAIN** on physical causes because neither a causal intervention nor an independent control exists in the snapshot. Phase/coherence gates and trigger thresholds are heuristics, not significance tests. Timing includes sensor and browser pipeline delays; use calibrated equipment and independent controls for measured physical delays. The plate is a simulation, not footage or a measurement of a vibrating plate.

The app serves only loopback, rejects cross-origin WebSockets and saves no captures or receipts. Only summary telemetry and prior turns in the current debate are sent to the loopback Ollama process. If Ollama is shared, separately configured, or logged, its own settings still apply. Use only on a trusted personal machine and don't publish or forward the local port.

## 4. Verify

In the virtual environment, run:

```sh
python -m unittest -v
python smoke_test.py
```

On Windows, either activate the environment or replace `python` in those two commands with `.\.venv\Scripts\python.exe`. The smoke test starts its own loopback server and a delayed Ollama-compatible test endpoint, so stop any existing Signal Room and Ollama processes on ports 8000 and 11434 first. The test also checks fallback with no Ollama, WebSocket origin rejection, 30 Hz delivery, and the ordering of the four receipts.

### Validation of this build

- Clean Python 3.12 environment: requirements installed and all six tests passed.
- Loopback smoke test: 33.3 ms median telemetry interval with the rules fallback and again with a deliberately delayed Ollama-compatible endpoint. Each run received four ordered receipts; a foreign origin was rejected.
- Chromium: recovered the demo's +233 ms lead, rendered both canvases, enabled WebAudio, and verified Hold/Resume. At 360 px there was no horizontal overflow. A synthetic webcam and a 440 Hz mic file exercised capture; the pitch read 440 Hz, and Stop ended both tracks and closed the audio context.
- A physical camera/mic, human listening on speakers/headphones, and a downloaded Ollama model were not tested. The delayed test endpoint only verifies the app's request/response and scheduling contract.
