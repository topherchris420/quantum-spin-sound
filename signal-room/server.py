"""Signal Room: an instrument for comparing two streams, not proving a cause."""
import asyncio
from collections import deque
from contextlib import asynccontextmanager
import json
import os
import sys
import webbrowser
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware
import httpx
import numpy as np
from scipy import signal
import uvicorn

import wifi_motion

HZ = 30
N = 5 * HZ
MAX_LAG = 15
OLLAMA = "http://127.0.0.1:11434/api/generate"
MODELS = {"llama3.2", "mistral"}
MODEL = os.environ.get("SIGNAL_MODEL", "llama3.2")
if MODEL not in MODELS:
    raise ValueError("SIGNAL_MODEL must be llama3.2 or mistral (local models only)")
FORCE_RULES = os.environ.get("SIGNAL_MOCK") == "1"
PORT = int(os.environ.get("SIGNAL_PORT", "8000"))
# Optional Wi-Fi motion source for Stream A (see wifi_motion.py), e.g.
# SIGNAL_WIFI=esp32-serial:/dev/ttyUSB0. Off unless set.
WIFI = wifi_motion.WifiSensor(os.environ.get("SIGNAL_WIFI", "off"))


@asynccontextmanager
async def lifespan(_app):
    WIFI.start()
    try:
        yield
    finally:
        await asyncio.to_thread(WIFI.stop)


app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self' ws://127.0.0.1:* ws://localhost:*; img-src 'self'; media-src 'self' blob:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'",
    "Permissions-Policy": "camera=(self), microphone=(self)",
    "Cache-Control": "no-store",
}
ROLES = (
    ("James", "Hypothesis", "Suggest one possible physical or behavioral explanation. Use conditional language."),
    ("Jasmine", "Hardware / Physics", "Challenge James with a plausible artifact, common driver, or other confound."),
    ("Luca", "Geometry / Resonance", "Explain the reported timing and signed correlation; don't invent a phase measurement."),
    ("Elena", "Logic / Verification", "Evaluate James. Begin with PASS, FAIL, or UNCERTAIN. PASS needs independent evidence, which this packet lacks. Identify a control experiment."),
)


@app.get("/")
async def index():
    return FileResponse(Path(__file__).with_name("index.html"), headers=HEADERS)


@app.get("/config")
async def config():
    return JSONResponse({"wifi": wifi_status()}, headers=HEADERS)


def wifi_status():
    return WIFI.status() if WIFI.enabled else None


def bounded(x, hi=1.0):
    if type(x) in (float, int) and -hi <= x <= hi:
        return float(x)
    return None


def analyze(a, b):
    """Positive lag means A(t) best aligns with B(t+lag); absolute Pearson strength."""
    x, y = map(lambda seq: np.asarray(seq, dtype=float), (a, b))
    out = dict(sync_score=0.0, phase_lag=.5, tension_index=0.0,
               lag_ms=None, correlation=None, phase_deg=None, phase_hz=None, quality="quiet / flat")
    if min(np.std(x), np.std(y)) < .002:
        return out
    # Z-score each envelope before measuring the fraction of power above 4 Hz.
    z = np.stack([(v - v.mean()) / v.std() for v in (x, y)])
    freq, power = signal.periodogram(z, fs=HZ, window="hann", axis=-1)
    ratio = float(np.mean(power[:, freq >= 4].sum(axis=1) / np.maximum(power.sum(axis=1), 1e-12)))
    out["tension_index"] = round(float(np.clip(ratio, 0, 1)), 4)
    # Fixed overlap at every lag: do not give edge lags a smaller sample size.
    lags = np.arange(-MAX_LAG, MAX_LAG + 1)
    mid = np.arange(MAX_LAG, len(x) - MAX_LAG)
    xx = x[mid] - x[mid].mean()
    yy = y[mid[None, :] + lags[:, None]].copy()
    yy -= yy.mean(axis=1, keepdims=True)
    corr = (yy @ xx) / np.maximum(np.linalg.norm(yy, axis=1) * np.linalg.norm(xx), 1e-12)
    # Prefer the smallest lag on essentially equal peaks; surface distant rivals.
    peak = np.abs(corr).max()
    candidates = np.flatnonzero(np.abs(corr) >= peak - .002)
    k = int(candidates[np.argmin(np.abs(lags[candidates]))])
    lag, r = int(lags[k]), float(np.clip(corr[k], -1, 1))
    rivals = (np.abs(lags - lag) >= 4) & (np.abs(corr) >= abs(r) - .035)
    out.update(sync_score=round(abs(r), 4), correlation=round(r, 4))
    if abs(r) < .30:
        out["quality"] = "weak match"
        return out
    if rivals.any():
        out["quality"] = "ambiguous lag"
    else:
        out.update(phase_lag=round(.5 + lag / (2 * MAX_LAG), 4),
                   lag_ms=round(1000 * lag / HZ), quality="observable lag")
    # Optional narrow-band estimate: phase of B relative to A at a shared
    # dominant low-frequency envelope bin, using three overlapping segments.
    opts = dict(fs=HZ, nperseg=75, noverlap=38)
    f, pxy = signal.csd(z[0], z[1], **opts)
    _, pxx = signal.welch(z[0], **opts)
    _, pyy = signal.welch(z[1], **opts)
    band = np.flatnonzero((f >= .6) & (f <= 3))
    if band.size:
        j = int(band[np.argmax(np.abs(pxy[band]))])
        coherence = abs(pxy[j])**2 / max(float(pxx[j] * pyy[j]), 1e-12)
        if coherence >= .85 and min(pxx[j]/max(pxx.sum(),1e-12), pyy[j]/max(pyy.sum(),1e-12)) >= .20:
            out.update(phase_deg=round(float(np.angle(pxy[j], deg=True))), phase_hz=round(float(f[j]), 2))
    return out


class Stream:
    def __init__(self):
        self.rows = deque(maxlen=300)  # Up to ~5 seconds, at most 300 packets.
        self.received = None
        self.source = None
        self.pitch = None
        self.mic = deque(maxlen=64)  # recent (t, b) for the Wi-Fi delay shift

    def ingest(self, data, now):
        if not isinstance(data, dict) or data.get("source") not in ("demo", "live", "wifi"):
            return
        a, b, t = bounded(data.get("a")), bounded(data.get("b")), bounded(data.get("t"), 1e8)
        if data["source"] == "wifi":
            # Stream A comes from the server's own Wi-Fi sensor, not the page.
            # Its level trails the movement by about DELAY_S, so pair it with
            # the mic reading from that long ago.
            a = WIFI.level() if WIFI.enabled else None
            if b is None or t is None:
                return
            if self.mic and t <= self.mic[-1][0]:
                return
            self.mic.append((t, b))
            t -= wifi_motion.DELAY_S
            if t < self.mic[0][0]:
                return
            times, values = zip(*self.mic)
            b = float(np.interp(t, times, values))
        if None in (a, b, t) or min(a,b,t) < 0:
            return
        if self.rows and (self.source != data["source"] or now-self.received > .45):
            self.rows.clear()
        if self.rows:
            dt = t - self.rows[-1][0]
            if dt <= 0 or dt < .008:
                return
            if dt > .22:
                self.rows.clear()
        self.source = data["source"]
        self.pitch = bounded(data.get("pitch_hz"), 1200)
        if self.pitch is not None and self.pitch < 60:
            self.pitch = None
        self.rows.append((t, a, b))
        self.received = now
        while len(self.rows) > 2 and self.rows[1][0] < t - 5:
            self.rows.popleft()

    def snapshot(self, now):
        base = dict(sync_score=0.0, phase_lag=.5, tension_index=0.0, lag_ms=None,
                    phase_deg=None, phase_hz=None, correlation=None, quality="waiting for samples",
                    progress=0.0, trace=[], source=self.source, pitch_hz=None, wifi=wifi_status())
        if not self.rows or now - self.received > .5:
            return base
        arr = np.array(self.rows)
        span = arr[-1, 0] - arr[0, 0]
        base.update(progress=(1.0 if span >= (N-1)/HZ else min(.999, round(span / ((N-1)/HZ), 3))), pitch_hz=self.pitch,
                    quality="filling five-second window", trace=np.round(arr[-N:, 1:], 3).tolist())
        if span >= (N-1)/HZ:
            grid = arr[-1, 0] - np.arange(N-1, -1, -1) / HZ
            a, b = [np.interp(grid, arr[:, 0], arr[:, i]) for i in (1, 2)]
            base.update(analyze(a,b), trace=np.round(np.stack((a,b), axis=1),3).tolist())
        return base


class Trigger:
    def __init__(self):
        self.history = deque()
        self.high = False
        self.next = 0
        self.shifted = False

    def check(self, m, now):
        if m["progress"] < 1 or m["quality"] in ("waiting for samples", "filling five-second window"):
            self.history.clear()
            self.high = self.shifted = False
            return None
        before = self.high
        if m["tension_index"] < .65:
            self.high = False
        crossed = m["tension_index"] >= .75 and not before
        self.high |= m["tension_index"] >= .75
        while self.history and now - self.history[0][0] > 3:
            self.history.popleft()
        change = max((abs(m["sync_score"] - value) for _, value in self.history), default=0)
        self.history.append((now, m["sync_score"]))
        shifted = change > .4 and not self.shifted
        self.shifted = change > .4 or (self.shifted and change > .32)
        if now >= self.next and (crossed or shifted):
            self.next = now + 5
            return "tension crossed 0.75" if crossed else "sync shifted >0.40 within 3 s"
        return None


def rules(i, m):
    lag, sync, phase = m["lag_ms"], m["sync_score"], m["phase_deg"]
    wifi = m.get("source") == "wifi"
    motion = "Wi-Fi motion" if wifi else "motion"
    direction = (f"{motion} leads sound" if lag and lag > 0 else
                 f"sound leads {motion}" if lag and lag < 0 else "no resolved lead")
    return (
        (("Someone moving in the room may also be making the sound, so the radio channel and the mic share a beat."
          if wifi else "A repeated gesture and sound may be sharing a beat.") if sync >= .45 else
         "The interaction may have changed, or one sensor may be picking up a different source."),
        ("Check for a fan, a pet, a door, or another device's traffic shaking the Wi-Fi channel, and for room noise in the mic. "
         "A shared cue can align both without one driving the other." if wifi else
         "Check auto-exposure, mic gain and room noise. A shared cue can align both sensors without one driving the other."),
        (f"The best match suggests {direction} ({abs(lag)} ms)." if lag else
         f"There is {direction}; the peak match is {sync:.2f}.") +
        (f" B relative to A measures {phase:+d}° at {m['phase_hz']:.1f} Hz." if phase is not None else ""),
        ("UNCERTAIN: This comparison cannot assign a cause. Repeat with nobody moving, then with the mic muted at the source."
         if wifi else
         "UNCERTAIN: This comparison cannot assign a cause. Repeat with the camera still, then with the mic muted at the source."),
    )[i]


def concise(reply):
    if not isinstance(reply, str):
        return ""
    return " ".join(reply.split())[:360]


async def tribunal(queue, receipts, client):
    """One sequential debate at a time per session; newest waiting event wins."""
    while True:
        ticket, reason, m = await queue.get()
        history = []
        degraded = FORCE_RULES
        for i, (name, title, instruction) in enumerate(ROLES):
            mode, line = "rules", rules(i,m)
            if not degraded:
                packet = json.dumps({"trigger":reason, "numeric_telemetry":m, "prior_roles":history})
                try:
                    async with asyncio.timeout(15):
                        res = await client.post(OLLAMA, json={
                            "model": MODEL, "stream": False, "prompt": packet,
                            "system": instruction + " Write 1–2 short sentences. Work only from the packet. "
                            "It contains envelope statistics, not images or raw audio. Do not diagnose or infer identity. "
                            "Association does not prove cause. Positive lag means motion leads sound." +
                            (" Here motion is inferred from Wi-Fi channel variation, not a camera; it cannot say who moved."
                             if m.get("source") == "wifi" else ""),
                            "options": {"temperature": .2, "num_predict": 96},
                        })
                        res.raise_for_status()
                        candidate = concise(res.json().get("response"))
                        if not candidate:
                            raise ValueError("empty Ollama response")
                        line, mode = candidate, "ollama"
                except (httpx.HTTPError, TimeoutError, ValueError, TypeError, AttributeError):
                    degraded = True
            if i == 3:
                # An LLM may propose a verdict. The instrument cannot certify
                # the physical cause of an observational two-channel shift.
                advisory = next((v for v in ("PASS","FAIL","UNCERTAIN") if line.upper().startswith(v)), None)
                if advisory != "UNCERTAIN":
                    line = "UNCERTAIN: No independent control was run. Repeat with one input isolated."
            history.append({"role":name, "text":line})
            await receipts.put(dict(type="receipt", ticket=ticket, agent=name, role=title,
                                    message=line, mode=mode, trigger=reason,
                                    verdict="UNCERTAIN" if i == 3 else None))


@app.websocket("/ws")
async def ws(socket: WebSocket):
    host = socket.headers.get("host", "")
    if host not in {f"localhost:{PORT}", f"127.0.0.1:{PORT}"} or socket.headers.get("origin") != f"http://{host}":
        await socket.close(code=1008)
        return
    await socket.accept()
    loop = asyncio.get_running_loop()
    stream, trigger = Stream(), Trigger()
    pending, receipts = asyncio.Queue(1), asyncio.Queue(8)

    async def ingest():
        while True:
            text = await socket.receive_text()
            if len(text) > 512:
                await socket.close(code=1009)
                return
            try:
                stream.ingest(json.loads(text), loop.time())
            except (ValueError, RecursionError):
                pass

    async def emit():
        tick, number = loop.time(), 0
        while True:
            now = loop.time()
            m = stream.snapshot(now)
            reason = trigger.check(m,now)
            if reason:
                number += 1
                if pending.full():
                    pending.get_nowait()
                pending.put_nowait((number, reason, {k:v for k,v in m.items() if k != "trace"}))
            await socket.send_json(dict(type="telemetry", **m))
            while not receipts.empty():
                await socket.send_json(receipts.get_nowait())
            tick = max(tick + 1/HZ, loop.time())
            await asyncio.sleep(max(0, tick-loop.time()))

    async with httpx.AsyncClient(timeout=14, trust_env=False, follow_redirects=False) as client:
        tasks = [asyncio.create_task(coro) for coro in (ingest(), emit(), tribunal(pending,receipts,client))]
        try:
            done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                task.result()
        except (WebSocketDisconnect, OSError):
            pass
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


class LocalServer(uvicorn.Server):
    async def startup(self, sockets=None):
        await super().startup(sockets=sockets)
        if self.started and "--open-browser" in sys.argv:
            url = f"http://127.0.0.1:{PORT}/"
            print(f"Open {url} if your browser does not open. Keep this window running.", flush=True)
            try:
                await asyncio.to_thread(webbrowser.open, url)
            except (OSError, webbrowser.Error):
                pass


if __name__ == "__main__":
    config = uvicorn.Config(app, host="127.0.0.1", port=PORT, ws="websockets",
                            ws_max_size=2048, ws_max_queue=4, access_log=False)
    LocalServer(config).run()
