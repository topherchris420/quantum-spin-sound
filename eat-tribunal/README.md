# E.A.T. Cymatic Tribunal

A local-first instrument in the spirit of Bell Labs' Experiments in Art and Technology. Your movement and your breath become two signals; a lead-lag engine measures how they couple; four R.A.I.N. Lab agents debate each shift; and the result plays back as a Chladni plate and a harmonic drone.

Everything runs on one machine. Camera and microphone data never leave it.

```
Layer 1  Live capture       webcam motion energy -> Stream_A, mic energy + pitch -> Stream_B
                            5 s ring buffers at 30 Hz
Layer 2  DRR lead-lag       per-lag Pearson cross-correlation, every 33 ms over a WebSocket:
                            sync_score, phase_lag, tension_index (all 0..1)
Layer 3  R.A.I.N. tribunal  James (hypothesis), Jasmine (hardware), Luca (geometry), Elena (verdict)
                            via local Ollama, or a rule-based mock when Ollama is not running
Layer 4  Orpheus / ECHO     WebGL Chladni plate (2D fallback), WebAudio drone, telex receipt log
```

## Folder structure

```
eat-tribunal/
├── server.py              # Layers 1-3 + FastAPI/WebSocket server (serves index.html)
├── index.html             # Layer 4: self-contained page (no build step, no CDN)
├── requirements.txt       # runtime dependencies
├── requirements-dev.txt   # + pytest
├── README.md
├── bench/
│   ├── benchmark.py       # false sync, detection power, triggers, latency, cost; before/after
│   ├── calibrate_null.py  # regenerates the chance table in server.py
│   └── RESULTS.md         # December 19 calibration numbers
└── tests/
    └── test_server.py     # tests: buffers, lead-lag math, calibration, triggers, tribunal, Ollama, WebSocket
```

## Run it

Python 3.10 or newer.

```bash
cd eat-tribunal
python3 -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### First run: generated signals, no devices

```bash
python server.py --source synthetic --mock --open
```

Press **START**. The generated performer moves through several signal relationships, and the Telex uses the rule-based mock. This mode does not open the camera, microphone or Ollama. Start here to learn the display before using a live input.

### Optional: use a local model or live capture

Start Ollama in a second terminal (optional; without it the tribunal runs in mock mode):

```bash
ollama serve                         # skip if the Ollama app is already running
ollama pull llama3.2                 # or: ollama pull mistral
```

Run the instrument:

```bash
python server.py --open              # then press START on the page
```

Open http://127.0.0.1:8000 if the page doesn't open by itself. Headphones keep the drone out of the microphone.

### Capture sources

| `--source` | What it does |
|---|---|
| `auto` (default) | Uses `local` if the camera and mic both open, otherwise `browser` |
| `local` | OpenCV webcam frame differencing and sounddevice microphone, captured in Python |
| `browser` | The page captures camera and mic with getUserMedia and streams features to the server |
| `synthetic` | A generated performer cycling through coupled, motion-leads, sound-leads, decoupled and jitter scenes every 10 s. Good for a first look with no hardware |

You can also switch sources live from the Capture menu.

Other options: `--camera 1`, `--mic "MacBook Pro Microphone"`, `--model mistral`, `--ollama-url http://host:11434`, `--mock`, `--scene jitter`, `--port 8001`.

Notes for laptops:
- **macOS:** the first `local` run asks for Camera and Microphone permission for your terminal app. If you decline, use `--source browser`.
- **Linux:** sounddevice needs PortAudio: `sudo apt install libportaudio2`.
- Without OpenCV or PortAudio the server still runs; capture moves to the browser.

## What the numbers mean

- **sync_score:** how far the peak correlation between the two streams (within ±1 s of lag) clears chance. Slow signals like breathing and swaying have few independent samples in 5 seconds, so two unrelated ones routinely correlate at 0.4 to 0.8 somewhere in the lag search. The engine estimates that chance level for the streams in front of it from how persistent they are (Bartlett's variance inflation, looked up in a table calibrated on 12,000 simulated unrelated pairs). Then sync = (|r| − chance) / (1 − chance), times how far the quieter stream is above its noise floor. Unrelated streams mostly read 0; a perfect match reads 1. The raw correlation and the chance level are also sent, as `correlation`, `chance_r` and `sync_raw`.
- **phase_lag:** 0.5 is in phase; toward 1.0 motion leads sound; toward 0.0 sound leads motion. It is pulled toward 0.5 when sync is weak, because a lag between uncoupled streams means nothing. The raw `lag_ms` (positive = motion leads) is also sent.
- **tension_index:** over the last 2 s, each stream's high-frequency share (std of the first difference over √2·std; ~0 for smooth motion, ~1 for white jitter), weighted by activity and averaged.

The tribunal convenes when:

- **tension** reaches 0.75. It then waits until tension has stayed below 0.60 for 2 s before it can fire again, so jitter hovering at the threshold doesn't call a debate every few seconds. A crossing during another debate's 8 s cooldown fires when the cooldown ends, if tension is still high.
- **sync** moves more than 0.40 within 3 s, on 1 s averages, between "no evidence" (0.20 or below) and "clear evidence" (0.60 or above). It counts only once the full 5 s window is filled.

There is an 8 s cooldown between debates and at most one queued debate. "Convene now" calls one by hand.

### Calibration

`bench/benchmark.py` measures false synchronization, detection power, false and missed debates, latency and cost on synthetic streams, and can compare two versions of `server.py`. `bench/calibrate_null.py` regenerates the chance table. The December 19 before-and-after numbers are in [bench/RESULTS.md](bench/RESULTS.md).

## WebSocket protocol (`/ws`)

Server to page: `hello`, `status` (1 Hz), `telemetry` (30 Hz: `sync_score`, `phase_lag`, `tension_index`, `lag_ms`, `a`, `b`, `pitch_hz`), `debate_start`, `tribunal` (one per agent, Elena's carries `verdict`), `debate_end`, `notice`.

Page to server: `samples` (browser capture), `set_source`, `convene`.

Only pages served from localhost may connect, so other websites can't read the stream.

## Tests

```bash
pip install -r requirements-dev.txt
python -m pytest -q
```

The tests run without a camera, mic or Ollama. They drive the engine with synthetic streams of known delay, check the triggers, run the mock tribunal end to end, run the Ollama code path against a local HTTP server that speaks Ollama's API, and check 30 Hz telemetry over a real WebSocket.
