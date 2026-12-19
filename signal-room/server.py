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


# Chance level for the peak |r| between two UNRELATED streams in one five-second window.
#
# Slow, persistent envelopes (a swaying hand, a drifting mic level, the smoothed Wi-Fi
# motion level) hold few independent samples in five seconds, so two unrelated ones often
# correlate at 0.4 to 0.8 somewhere in the +/-500 ms search. The chance level depends on
# how persistent the two streams are, summarised by Bartlett's variance inflation
# 1 + 2 * sum(w_k * rho_a(k) * rho_b(k)), a tapered sum over lags 1..40 of the two
# windows' autocorrelations. CHANCE_TABLE maps log(inflation) to the 95th percentile of
# peak |r| over +/-15 lags, computed exactly as analyze() does, for 12,000 simulated
# unrelated pairs (regenerate with bench/calibrate_null.py).
CHANCE_ACF_LAGS = 40
# sync_score is (|r| - CHANCE_SCALE * r95) / (1 - CHANCE_SCALE * r95). See bench/RESULTS.md
# for why the bar sits at this fraction of the 95th percentile.
CHANCE_SCALE = 0.85
CHANCE_TABLE_LOG_INFLATION = np.array([-0.530, -0.256, -0.086, 0.015, 0.144, 0.427, 0.916, 1.351, 1.609, 1.819, 2.002, 2.171, 2.326, 2.496])
CHANCE_TABLE_R95 = np.array([0.209, 0.235, 0.251, 0.280, 0.293, 0.325, 0.396, 0.470, 0.541, 0.603, 0.655, 0.702, 0.757, 0.847])
LAGS = np.arange(-MAX_LAG, MAX_LAG + 1)
_t = np.arange(N - 2 * MAX_LAG, dtype=float)
# Orthonormal basis for a constant and a straight line over one overlap.
_BASIS = np.linalg.qr(np.stack((np.ones_like(_t), _t - _t.mean()), axis=1))[0]


def lagged_corr(x, y):
    """Fixed-overlap Pearson r of A(t) against B(t+lag) for every lag in +/-MAX_LAG.

    Every lag uses the same 120 samples of A and a 120-sample slice of B, and each slice
    has its own straight-line trend removed, so a shared drift in level (auto-exposure,
    mic gain settling) does not read as shared motion while an exact copy still reads 1.
    """
    mid = np.arange(MAX_LAG, len(x) - MAX_LAG)
    xx = x[mid]
    yy = y[mid[None, :] + LAGS[:, None]]
    if len(mid) == _BASIS.shape[0]:
        basis = _BASIS
    else:
        t = np.arange(len(mid), dtype=float)
        basis = np.linalg.qr(np.stack((np.ones_like(t), t - t.mean()), axis=1))[0]
    xx = xx - basis @ (basis.T @ xx)
    yy = yy - (yy @ basis) @ basis.T
    return (yy @ xx) / np.maximum(np.linalg.norm(yy, axis=1) * np.linalg.norm(xx), 1e-12)


def autocorrelation(x, max_lag):
    """Sample autocorrelation at lags 1..max_lag of an already detrended series."""
    x = x - x.mean()
    d = float(x @ x)
    if d < 1e-18:
        return np.zeros(max_lag)
    return np.array([float(x[:-k] @ x[k:]) / d for k in range(1, max_lag + 1)])


def variance_inflation(x, y, max_lag=CHANCE_ACF_LAGS):
    """Bartlett's inflation of var(r) for two unrelated series with these autocorrelations."""
    k = max(1, min(max_lag, len(x) // 3))
    taper = 1 - np.arange(1, k + 1) / (k + 1)
    return float(max(.25, 1 + 2 * np.sum(taper * autocorrelation(x, k) * autocorrelation(y, k))))


def chance_r95(x, y):
    """Peak |r| that unrelated streams this persistent reach 95% of the time (x, y detrended)."""
    return float(np.interp(np.log(variance_inflation(x, y)), CHANCE_TABLE_LOG_INFLATION, CHANCE_TABLE_R95))


def analyze(a, b):
    """Positive lag means A(t) best aligns with B(t+lag).

    sync_score is how far the peak |r| rises above the chance level for unrelated streams
    as persistent as these two, from 0 (within chance) to 1 (an exact match).
    """
    x, y = map(lambda seq: np.asarray(seq, dtype=float), (a, b))
    out = dict(sync_score=0.0, phase_lag=.5, tension_index=0.0, lag_ms=None, correlation=None,
               chance_r=None, sync_raw=None, phase_deg=None, phase_hz=None, quality="quiet / flat")
    if min(np.std(x), np.std(y)) < .002:
        return out
    # Z-score each envelope before measuring the fraction of power above 4 Hz.
    z = np.stack([(v - v.mean()) / v.std() for v in (x, y)])
    freq, power = signal.periodogram(z, fs=HZ, window="hann", axis=-1)
    ratio = float(np.mean(power[:, freq >= 4].sum(axis=1) / np.maximum(power.sum(axis=1), 1e-12)))
    out["tension_index"] = round(float(np.clip(ratio, 0, 1)), 4)
    corr = lagged_corr(x, y)
    # Prefer the smallest lag on essentially equal peaks; surface distant rivals.
    peak = np.abs(corr).max()
    candidates = np.flatnonzero(np.abs(corr) >= peak - .002)
    k = int(candidates[np.argmin(np.abs(LAGS[candidates]))])
    lag, r = int(LAGS[k]), float(np.clip(corr[k], -1, 1))
    rivals = (np.abs(LAGS - lag) >= 4) & (np.abs(corr) >= abs(r) - .035)
    r95 = chance_r95(signal.detrend(x), signal.detrend(y))
    chance = min(.95, CHANCE_SCALE * r95)
    sync = float(np.clip((abs(r) - chance) / (1 - chance), 0, 1))
    out.update(sync_score=round(sync, 4), correlation=round(r, 4), chance_r=round(chance, 4),
               sync_raw=round(abs(r), 4))
    # A lead or lag is reported only when the match beats what unrelated streams like
    # these reach 95% of the time; below that a "best lag" is mostly noise.
    if abs(r) < r95:
        out["quality"] = "within chance"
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
                    phase_deg=None, phase_hz=None, correlation=None, chance_r=None, sync_raw=None, quality="waiting for samples",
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
    """Decides when the tribunal convenes. Both rules count only once the 5 s window is full.

    Tension fires when tension_index reaches 0.75, then stays quiet until tension has stayed
    below 0.60 for 2 s, so a value hovering near the threshold doesn't call a debate every
    cooldown. A crossing that lands inside the cooldown is kept and fires when the cooldown
    ends, if tension is still high.

    Sync fires when sync_score, averaged over 1.5 s, moves more than 0.40 within 3 s and the
    move runs between "no evidence" (0.20 or below) and "clear evidence" (0.60 or above).
    Coupling between slow signals is estimated with wide error in five seconds, so without
    that anchor the score wandering between 0.4 and 0.9 called debates about nothing. The
    Tribunal averages over 1 s; Signal Room's 4 s overlap makes its score noisier, and at 1 s
    steady coupling called more stray debates than before (bench/RESULTS.md). After firing it
    waits until the 3 s range of averages settles below 0.32.
    """

    TENSION_ON, TENSION_REARM, CALM_S = .75, .60, 2.0
    SYNC_SHIFT, SYNC_LOW, SYNC_REARM, WINDOW_S, AVERAGE_S = .40, .20, .32, 3.0, 1.5
    COOLDOWN_S = 5.0

    def __init__(self):
        self.history = deque()
        self.next = 0
        self.tension_armed = self.sync_armed = True
        self.calm_since = None

    def averages(self):
        """Trailing AVERAGE_S means of sync across the 3 s history, once AVERAGE_S of it exists."""
        times = [t for t, _ in self.history]
        vals = np.array([v for _, v in self.history])
        out, start = [], 0
        for i, t in enumerate(times):
            while times[start] < t - self.AVERAGE_S:
                start += 1
            if t - times[0] >= self.AVERAGE_S:
                out.append(float(vals[start:i + 1].mean()))
        return out

    def check(self, m, now):
        if m["progress"] < 1 or m["quality"] in ("waiting for samples", "filling five-second window"):
            self.history.clear()
            self.tension_armed = self.sync_armed = True
            self.calm_since = None
            return None
        tension = m["tension_index"]
        if tension < self.TENSION_REARM:
            self.calm_since = now if self.calm_since is None else self.calm_since
            if now - self.calm_since >= self.CALM_S:
                self.tension_armed = True
        else:
            self.calm_since = None
        self.history.append((now, m["sync_score"]))
        while self.history and now - self.history[0][0] > self.WINDOW_S:
            self.history.popleft()
        values = self.averages()
        hi, lo = (max(values), min(values)) if values else (0.0, 0.0)
        if hi - lo < self.SYNC_REARM:
            self.sync_armed = True
        if now < self.next:
            return None
        if self.tension_armed and tension >= self.TENSION_ON:
            self.tension_armed = False
            self.next = now + self.COOLDOWN_S
            return "tension crossed 0.75"
        if (self.sync_armed and hi - lo > self.SYNC_SHIFT and lo <= self.SYNC_LOW
                and hi >= self.SYNC_LOW + self.SYNC_SHIFT):
            self.sync_armed = False
            self.next = now + self.COOLDOWN_S
            i_hi, i_lo = values.index(hi), values.index(lo)
            first, last = (lo, hi) if i_hi > i_lo else (hi, lo)
            direction = "rose" if i_hi > i_lo else "fell"
            return f"sync shifted: {direction} {first:.2f} to {last:.2f} within 3 s"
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
         f"There is {direction}; the match is {sync:.2f} above chance, on a 0 to 1 scale.") +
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
