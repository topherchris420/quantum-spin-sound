#!/usr/bin/env python3
"""
E.A.T. Cymatic Tribunal: a local-first, four-layer instrument.

    Layer 1  Live capture       webcam motion energy  -> Stream_A
                                microphone energy     -> Stream_B   (5 s ring buffers at 30 Hz)
    Layer 2  DRR lead-lag       sliding cross-correlation -> sync_score, phase_lag, tension_index
                                (broadcast over a WebSocket every 33 ms)
    Layer 3  R.A.I.N. tribunal  James, Jasmine, Luca and Elena debate each signal shift
                                through a local Ollama model, or a rule-based mock when Ollama is absent
    Layer 4  Orpheus / ECHO     index.html: cymatic plate, WebAudio drone, telex receipt log

Run:  python server.py            then open http://127.0.0.1:8000

Capture sources (choose with --source, or switch live from the page):
    local      OpenCV webcam + sounddevice microphone, captured here in Python
    browser    the page captures camera and mic with getUserMedia and streams features here
    synthetic  generated performer signals that cycle through coupled, leading, lagging,
               decoupled and jittery scenes (for demos and machines without a camera)
    auto       local if both camera and mic open, otherwise browser (default)
"""
from __future__ import annotations

import argparse
import asyncio
import contextlib
import ipaddress
import json
import logging
import math
import os
import random
import re
import threading
import time
import webbrowser
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional
from urllib.parse import urlparse

import httpx
import numpy as np
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from scipy import signal as sps

try:  # optional: local webcam capture
    import cv2  # type: ignore
except Exception:  # pragma: no cover - depends on the machine
    cv2 = None

try:  # optional: local microphone capture (raises OSError when PortAudio is missing)
    import sounddevice as sd  # type: ignore
except Exception:  # pragma: no cover - depends on the machine
    sd = None

log = logging.getLogger("eat")
HERE = Path(__file__).resolve().parent

# --------------------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------------------
SAMPLE_HZ = 30
BUFFER_SECONDS = 5.0
BUFFER_LEN = int(SAMPLE_HZ * BUFFER_SECONDS)  # 150 samples per stream
MAX_LAG_S = 1.0                               # lead-lag search range, +/- seconds
TENSION_WINDOW = 2 * SAMPLE_HZ                # last 2 s for jitter
MIN_FILL = 2 * SAMPLE_HZ                      # analyse once 2 s of data exist
TENSION_THRESHOLD = 0.75
TENSION_REARM = 0.60                          # tension must stay below this for 2 s before it can fire again
SYNC_SHIFT = 0.40
SYNC_REARM = 0.32                             # a sync swing must settle below this before it can fire again
SYNC_SHIFT_WINDOW_S = 3.0
DEBATE_COOLDOWN_S = 8.0


# --------------------------------------------------------------------------------------
# Layer 1 : capture
# --------------------------------------------------------------------------------------
class RingBuffer:
    """Fixed-length float ring buffer that returns samples oldest-first."""

    def __init__(self, size: int):
        self.size = size
        self.data = np.zeros(size, dtype=np.float64)
        self.index = 0
        self.count = 0

    def push(self, value: float) -> None:
        self.data[self.index] = value
        self.index = (self.index + 1) % self.size
        self.count = min(self.count + 1, self.size)

    def array(self) -> np.ndarray:
        if self.count < self.size:
            return self.data[: self.count].copy()
        return np.concatenate((self.data[self.index:], self.data[: self.index]))

    def clear(self) -> None:
        self.data[:] = 0.0
        self.index = 0
        self.count = 0


class AdaptiveNormalizer:
    """Maps a raw sensor level to 0..1 against a slowly tracked noise floor and peak.

    The floor follows quiet periods quickly and loud periods slowly, so a still room or a
    silent mic sits near 0 and the loudest recent gesture sits near 1.
    """

    def __init__(self, min_range: float, peak_decay: float = 0.9985):
        self.min_range = min_range
        self.peak_decay = peak_decay
        self.floor: Optional[float] = None
        self.peak: Optional[float] = None

    def __call__(self, x: float) -> float:
        if not math.isfinite(x):
            x = 0.0
        if self.floor is None:
            self.floor, self.peak = x, x + self.min_range
        if x < self.floor:
            self.floor += (x - self.floor) * 0.2
        else:
            self.floor += (x - self.floor) * 0.0015
        self.peak = max(x, self.floor + self.min_range,
                        self.floor + (self.peak - self.floor) * self.peak_decay)
        return float(np.clip((x - self.floor) / (self.peak - self.floor), 0.0, 1.0))


def estimate_pitch(samples: np.ndarray, rate: int, fmin: float = 60.0, fmax: float = 1000.0) -> float:
    """Autocorrelation pitch estimate in Hz, or 0.0 when the frame is unvoiced or quiet."""
    x = np.asarray(samples, dtype=np.float64)
    if x.size < 256:
        return 0.0
    x = x - x.mean()
    if np.sqrt(np.mean(x * x)) < 1e-3:
        return 0.0
    x = x * np.hanning(x.size)
    spectrum = np.fft.rfft(x, n=2 * x.size)
    ac = np.fft.irfft(spectrum * np.conj(spectrum))[: x.size]
    if ac[0] <= 0:
        return 0.0
    lo, hi = int(rate / fmax), min(int(rate / fmin), x.size - 2)
    if hi <= lo + 2:
        return 0.0
    k = lo + int(np.argmax(ac[lo:hi]))
    if ac[k] / ac[0] < 0.30:
        return 0.0
    a, b, c = ac[k - 1], ac[k], ac[k + 1]  # parabolic refinement
    denom = a - 2 * b + c
    shift = 0.5 * (a - c) / denom if denom != 0 else 0.0
    return float(rate / (k + shift))


class CaptureSource:
    name = "none"

    def start(self) -> None: ...
    def stop(self) -> None: ...

    def read(self) -> tuple[float, float, float]:
        """Return (motion 0..1, audio 0..1, pitch Hz) for this 33 ms tick."""
        return 0.0, 0.0, 0.0

    def describe(self) -> dict:
        return {"source": self.name}


class LocalCapture(CaptureSource):
    """Webcam frame differencing (OpenCV) plus microphone RMS and pitch (sounddevice)."""

    name = "local"
    AUDIO_RATE = 16000
    AUDIO_BLOCK = 512

    def __init__(self, camera_index: int = 0, mic_device: Optional[str] = None):
        self.camera_index = camera_index
        self.mic_device = mic_device
        self._cap = None
        self._stream = None
        self._running = False
        self._video_thread: Optional[threading.Thread] = None
        self._motion_raw = 0.0
        self._audio_lock = threading.Lock()
        self._audio_tail = np.zeros(2048, dtype=np.float32)
        self._rms_raw = 0.0
        self._motion_norm = AdaptiveNormalizer(min_range=0.004)
        self._audio_norm = AdaptiveNormalizer(min_range=12.0)  # works in dB
        self.camera_ok = False
        self.mic_ok = False

    def start(self) -> None:
        if cv2 is None:
            raise RuntimeError("OpenCV is not installed (pip install opencv-python)")
        if sd is None:
            raise RuntimeError("sounddevice/PortAudio is not available")
        cap = cv2.VideoCapture(self.camera_index)
        ok, frame = cap.read() if cap.isOpened() else (False, None)
        if not ok or frame is None:
            cap.release()
            raise RuntimeError(f"camera {self.camera_index} could not be opened")
        self._cap = cap
        self.camera_ok = True
        try:
            device = int(self.mic_device) if self.mic_device and self.mic_device.isdigit() else self.mic_device
            self._stream = sd.InputStream(samplerate=self.AUDIO_RATE, channels=1, dtype="float32",
                                          blocksize=self.AUDIO_BLOCK, device=device,
                                          callback=self._on_audio)
            self._stream.start()
            self.mic_ok = True
        except Exception as exc:
            cap.release()
            self._cap = None
            self.camera_ok = False
            raise RuntimeError(f"microphone could not be opened: {exc}") from exc
        self._running = True
        self._video_thread = threading.Thread(target=self._video_loop, name="video", daemon=True)
        self._video_thread.start()

    def stop(self) -> None:
        self._running = False
        if self._video_thread:
            self._video_thread.join(timeout=1.0)
        if self._stream is not None:
            with contextlib.suppress(Exception):
                self._stream.stop()
                self._stream.close()
        if self._cap is not None:
            with contextlib.suppress(Exception):
                self._cap.release()
        self._stream = self._cap = None
        self.camera_ok = self.mic_ok = False

    def _video_loop(self) -> None:
        prev = None
        while self._running and self._cap is not None:
            ok, frame = self._cap.read()
            if not ok:
                time.sleep(0.01)
                continue
            gray = cv2.cvtColor(cv2.resize(frame, (160, 120)), cv2.COLOR_BGR2GRAY)
            gray = cv2.GaussianBlur(gray, (5, 5), 0)
            if prev is not None:
                self._motion_raw = float(cv2.absdiff(gray, prev).mean()) / 255.0
            prev = gray

    def _on_audio(self, indata, frames, time_info, status) -> None:  # sounddevice thread
        mono = indata[:, 0]
        with self._audio_lock:
            n = mono.size
            self._audio_tail = np.concatenate((self._audio_tail[n:], mono))
            self._rms_raw = float(np.sqrt(np.mean(mono.astype(np.float64) ** 2)))

    def read(self) -> tuple[float, float, float]:
        with self._audio_lock:
            rms = self._rms_raw
            tail = self._audio_tail.copy()
        db = 20.0 * math.log10(rms + 1e-7)
        audio = self._audio_norm(db)
        pitch = estimate_pitch(tail[-1024:], self.AUDIO_RATE) if audio > 0.15 else 0.0
        return self._motion_norm(self._motion_raw), audio, pitch

    def describe(self) -> dict:
        return {"source": self.name, "camera": self.camera_index, "camera_ok": self.camera_ok,
                "mic_ok": self.mic_ok}


class BrowserCapture(CaptureSource):
    """Features computed by the page (getUserMedia) and sent over the WebSocket."""

    name = "browser"
    STALE_S = 0.5

    def __init__(self):
        self._motion_norm = AdaptiveNormalizer(min_range=0.004)
        self._audio_norm = AdaptiveNormalizer(min_range=12.0)
        self._motion = 0.0
        self._audio = 0.0
        self._pitch = 0.0
        self._last = 0.0
        self.feeds = 0

    def feed(self, motion: float, rms: float, pitch: float = 0.0) -> None:
        motion = float(motion) if math.isfinite(float(motion)) else 0.0
        rms = max(float(rms) if math.isfinite(float(rms)) else 0.0, 0.0)
        self._motion = self._motion_norm(motion)
        self._audio = self._audio_norm(20.0 * math.log10(rms + 1e-7))
        self._pitch = float(pitch) if math.isfinite(float(pitch)) and 40 < float(pitch) < 2000 else 0.0
        self._last = time.monotonic()
        self.feeds += 1

    def read(self) -> tuple[float, float, float]:
        if time.monotonic() - self._last > self.STALE_S:
            self._motion *= 0.9
            self._audio *= 0.9
            self._pitch = 0.0
        return self._motion, self._audio, self._pitch

    def describe(self) -> dict:
        live = time.monotonic() - self._last <= self.STALE_S
        return {"source": self.name, "receiving": live}


class SyntheticCapture(CaptureSource):
    """A generated performer: a breathing rhythm plus gestures, cycling through scenes."""

    name = "synthetic"
    SCENES = ("coupled", "motion_leads", "sound_leads", "decoupled", "jitter")
    SCENE_SECONDS = 10.0

    def __init__(self, seed: int = 7, scene: Optional[str] = None, clock: Callable[[], float] = time.monotonic):
        self.rng = np.random.default_rng(seed)
        self.fixed_scene = scene
        self.clock = clock
        self.t0 = clock()

    def scene(self) -> str:
        if self.fixed_scene:
            return self.fixed_scene
        k = int((self.clock() - self.t0) / self.SCENE_SECONDS) % len(self.SCENES)
        return self.SCENES[k]

    @staticmethod
    def _performer(t: float) -> float:
        breath = 0.5 + 0.28 * math.sin(2 * math.pi * 0.27 * t)
        gesture = 0.18 * math.sin(2 * math.pi * 0.83 * t + 1.1) * (0.5 + 0.5 * math.sin(2 * math.pi * 0.11 * t))
        return breath + gesture

    def read(self) -> tuple[float, float, float]:
        t = self.clock() - self.t0
        scene = self.scene()
        noise = lambda s: float(self.rng.normal(0.0, s))  # noqa: E731
        base = self._performer(t)
        if scene == "coupled":
            a, b = base + noise(0.02), self._performer(t - 0.08) + noise(0.02)
        elif scene == "motion_leads":
            a, b = base + noise(0.02), self._performer(t - 0.45) + noise(0.02)
        elif scene == "sound_leads":
            a, b = self._performer(t - 0.45) + noise(0.02), base + noise(0.02)
        elif scene == "decoupled":
            a = 0.5 + 0.3 * math.sin(2 * math.pi * 0.61 * t + 0.4) + noise(0.05)
            b = 0.5 + 0.3 * math.sin(2 * math.pi * 0.19 * t + 2.0) + noise(0.05)
        else:  # jitter: coupled but trembling at high frequency
            tremor = 0.22 * math.copysign(1.0, math.sin(2 * math.pi * 9.0 * t))
            a = base + tremor + noise(0.15)
            b = self._performer(t - 0.08) + tremor + noise(0.15)
        pitch = 110.0 * 2 ** (np.clip(b, 0, 1) * 12 / 12)
        return float(np.clip(a, 0, 1)), float(np.clip(b, 0, 1)), float(pitch)

    def describe(self) -> dict:
        return {"source": self.name, "scene": self.scene()}


# --------------------------------------------------------------------------------------
# Layer 2 : DRR lead-lag engine
# --------------------------------------------------------------------------------------
def _activity(x: np.ndarray, scale: float) -> float:
    """0..1 gate that is ~0 for a flat stream and 1 once its spread exceeds `scale`."""
    return float(np.clip(np.std(x) / scale, 0.0, 1.0)) if x.size else 0.0


def _hf_ratio(x: np.ndarray) -> float:
    """std of the first difference over sqrt(2)*std: ~0 for smooth motion, ~1 for white jitter."""
    if x.size < 4:
        return 0.0
    s = np.std(x)
    if s < 1e-9:
        return 0.0
    return float(np.clip(np.std(np.diff(x)) / (math.sqrt(2.0) * s), 0.0, 1.0))


def lagged_pearson(a: np.ndarray, b: np.ndarray, max_lag: int) -> tuple[np.ndarray, np.ndarray]:
    """Pearson correlation of b against a shifted by each lag in [-max_lag, max_lag].

    Each lag is standardised over its own overlap (not the whole window), so slow rhythms whose
    period is comparable to the 5 s window do not bias the peak. corr[k] > 0 at lag > 0 means
    b[t] follows a[t - lag]: motion leads sound.
    """
    n = min(a.size, b.size)
    lags = np.arange(-max_lag, max_lag + 1)
    corr = np.zeros(lags.size)
    for i, lag in enumerate(lags):
        if lag >= 0:
            x, y = a[: n - lag], b[lag:n]
        else:
            x, y = a[-lag:n], b[: n + lag]
        if x.size < 8:
            continue
        x = x - x.mean()
        y = y - y.mean()
        denom = math.sqrt(float(np.dot(x, x)) * float(np.dot(y, y)))
        corr[i] = float(np.dot(x, y)) / denom if denom > 1e-12 else 0.0
    return lags, corr


def autocorrelation(x: np.ndarray, max_lag: int) -> np.ndarray:
    """Sample autocorrelation at lags 1..max_lag of an already detrended series."""
    x = x - x.mean()
    d = float(np.dot(x, x))
    if d < 1e-18:
        return np.zeros(max_lag)
    return np.array([float(np.dot(x[:-k], x[k:])) / d for k in range(1, max_lag + 1)])


# Chance level for the peak |r| between two UNRELATED streams in one 5 s window.
#
# Persistent signals (slow breathing, swaying, drifting levels) have few independent samples in
# five seconds, so two unrelated ones routinely correlate at 0.4-0.8 somewhere in the +/-1 s lag
# search. The chance level therefore depends on how persistent the two streams are, which we
# summarise with Bartlett's variance inflation 1 + 2*sum(w_k * rho_a(k) * rho_b(k)) (a tapered
# sum over lags 1..40 of the two sample autocorrelations).
#
# CHANCE_TABLE maps log(inflation) to the 95th percentile of the peak |r| over +/-30 lags, measured
# on 12,000 simulated unrelated pairs of 150 samples (white noise, AR(1) with phi 0-0.985, slow
# rhythms and mixtures; regenerate with bench/calibrate_null.py). Windows shorter than 150 samples
# scale it by sqrt(150 / n).
CHANCE_ACF_LAGS = 40
# The bar sits at 0.85 x the 95th percentile: at the full 95th, a shared breathing rhythm (0.25 Hz,
# under two cycles per window) averaged only 0.16 sync, too dull to drive the plate; at 0.85 it
# averages 0.40 while unrelated streams still read 0.3 or more in at most a few percent of windows
# (see bench/RESULTS.md).
CHANCE_SCALE = 0.85
CHANCE_TABLE_LOG_INFLATION = np.array([-0.479, -0.244, -0.112, -0.038, 0.008, 0.057, 0.159, 0.331, 0.634, 1.058, 1.391, 1.625, 1.865, 2.184])
CHANCE_TABLE_R95 = np.array([0.208, 0.238, 0.256, 0.270, 0.282, 0.289, 0.291, 0.315, 0.359, 0.430, 0.492, 0.540, 0.616, 0.763])


def variance_inflation(a: np.ndarray, b: np.ndarray, max_lag: int = CHANCE_ACF_LAGS) -> float:
    k = max(1, min(max_lag, a.size // 3))
    ra, rb = autocorrelation(a, k), autocorrelation(b, k)
    taper = 1.0 - np.arange(1, k + 1) / (k + 1)
    return float(max(0.25, 1.0 + 2.0 * np.sum(taper * ra * rb)))


def chance_level(a: np.ndarray, b: np.ndarray) -> float:
    """95th percentile of peak |r| expected from unrelated streams like these (a, b detrended)."""
    r95 = float(np.interp(math.log(variance_inflation(a, b)), CHANCE_TABLE_LOG_INFLATION, CHANCE_TABLE_R95))
    return float(min(0.95, CHANCE_SCALE * r95 * math.sqrt(BUFFER_LEN / max(a.size, 8))))


def dominant_frequency(x: np.ndarray, hz: float = SAMPLE_HZ) -> float:
    """Strongest frequency (Hz) between 0.1 Hz and Nyquist, by Welch's method."""
    if x.size < 32 or np.std(x) < 1e-9:
        return 0.0
    f, p = sps.welch(sps.detrend(x), fs=hz, nperseg=min(128, x.size))
    keep = f >= 0.1
    if not np.any(keep):
        return 0.0
    return float(f[keep][np.argmax(p[keep])])


def analyze(a: np.ndarray, b: np.ndarray, hz: float = SAMPLE_HZ, max_lag_s: float = MAX_LAG_S,
            tension_window: int = TENSION_WINDOW) -> dict:
    """Lead-lag analysis of Stream_A (motion) against Stream_B (sound).

    Returns normalized metrics in 0..1:
      sync_score     how far the peak |cross-correlation| within +/- max_lag_s rises above chance:
                     (|r| - chance) / (1 - chance), times both streams' activity gate, where chance
                     is 0.85 x the level two unrelated streams with the same persistence reach 95%
                     of the time. Unrelated streams mostly read 0; a perfect match reads 1.
      phase_lag      0.5 in phase, toward 1.0 motion leads sound, toward 0.0 sound leads motion;
                     pulled toward 0.5 when sync is weak, since a lag between unrelated streams
                     means nothing
      tension_index  high-frequency jitter of the two streams over the last `tension_window`
    plus raw lag_ms (positive = motion leads), the signed peak correlation, the chance level, the
    uncalibrated |r| x gate (sync_raw), and per-stream diagnostics.
    """
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    n = min(a.size, b.size)
    out = {"sync_score": 0.0, "phase_lag": 0.5, "tension_index": 0.0, "lag_ms": 0.0,
           "correlation": 0.0, "chance_r": 0.0, "sync_raw": 0.0, "activity_a": 0.0, "activity_b": 0.0,
           "hf_a": 0.0, "hf_b": 0.0, "dominant_hz": 0.0}
    if n < 8:
        return out
    a, b = a[-n:], b[-n:]
    act_a, act_b = _activity(a, 0.05), _activity(b, 0.05)
    out["activity_a"], out["activity_b"] = act_a, act_b

    max_lag = max(1, min(int(round(max_lag_s * hz)), n // 3))
    # Remove each window's linear drift first: a slowly drifting level (auto-exposure, the
    # normaliser settling) in both streams otherwise reads as shared motion.
    da, db = sps.detrend(a), sps.detrend(b)
    lags, corr = lagged_pearson(da, db, max_lag)
    if corr.size and np.any(corr != 0):
        k = int(np.argmax(np.abs(corr)))
        peak = float(corr[k])
        shift = 0.0
        if 0 < k < corr.size - 1:                  # parabolic sub-sample refinement
            y0, y1, y2 = np.abs(corr[k - 1]), np.abs(corr[k]), np.abs(corr[k + 1])
            denom = y0 - 2 * y1 + y2
            shift = float(np.clip(0.5 * (y0 - y2) / denom, -0.5, 0.5)) if denom != 0 else 0.0
        lag_s = (lags[k] + shift) / hz              # >0: B follows A, so motion leads sound
        gate = min(act_a, act_b)
        chance = chance_level(da, db)
        evidence = float(np.clip((abs(peak) - chance) / (1.0 - chance), 0.0, 1.0))
        sync = evidence * gate
        raw_phase = float(np.clip(0.5 + lag_s / (2 * max_lag / hz), 0.0, 1.0))
        out.update(sync_score=sync, correlation=peak, lag_ms=lag_s * 1000.0, chance_r=chance,
                   sync_raw=float(np.clip(abs(peak), 0.0, 1.0)) * gate,
                   phase_lag=0.5 + (raw_phase - 0.5) * min(1.0, 2.0 * sync))

    w = min(tension_window, n)
    ra, rb = a[-w:], b[-w:]
    out["hf_a"], out["hf_b"] = _hf_ratio(ra), _hf_ratio(rb)
    # Jitter of the combined two-channel signal: each channel's high-frequency share, weighted by
    # how far that channel is above its noise floor, so a still, silent room reads near zero.
    tension = 0.5 * (out["hf_a"] * _activity(ra, 0.04) + out["hf_b"] * _activity(rb, 0.04))
    combined = 0.5 * (ra + rb)
    out["tension_index"] = float(np.clip(tension, 0.0, 1.0))
    out["dominant_hz"] = dominant_frequency(combined, hz)
    return out


class LeadLagEngine:
    """Holds the two 5 s ring buffers and produces smoothed metrics each tick."""

    SMOOTH = {"sync_score": 0.35, "phase_lag": 0.30, "tension_index": 0.5}

    def __init__(self, hz: int = SAMPLE_HZ, seconds: float = BUFFER_SECONDS):
        self.hz = hz
        self.stream_a = RingBuffer(int(hz * seconds))
        self.stream_b = RingBuffer(int(hz * seconds))
        self.state = {"sync_score": 0.0, "phase_lag": 0.5, "tension_index": 0.0}
        self.last: dict = analyze(np.zeros(0), np.zeros(0))

    def reset(self) -> None:
        self.stream_a.clear()
        self.stream_b.clear()
        self.state = {"sync_score": 0.0, "phase_lag": 0.5, "tension_index": 0.0}

    @property
    def ready(self) -> bool:
        """Enough data to draw (2 s)."""
        return self.stream_a.count >= MIN_FILL

    @property
    def full(self) -> bool:
        """The whole 5 s window is filled; only then are sync shifts trusted for debates."""
        return self.stream_a.count >= self.stream_a.size

    def step(self, motion: float, audio: float) -> dict:
        self.stream_a.push(motion)
        self.stream_b.push(audio)
        if not self.ready:
            return {**self.last, **self.state, "ready": False, "full": False}
        raw = analyze(self.stream_a.array(), self.stream_b.array(), self.hz)
        for key, alpha in self.SMOOTH.items():
            self.state[key] += alpha * (raw[key] - self.state[key])
        self.last = raw
        return {**raw, **self.state, "ready": True, "full": self.full}


@dataclass
class TriggerDetector:
    """Decides when the tribunal convenes.

    Tension: fires when tension_index reaches 0.75, then stays quiet until tension has stayed
    below 0.60 for 2 s, so a value hovering at the threshold does not call a debate every
    cooldown. A
    crossing that lands inside the 8 s cooldown is kept and fires when the cooldown ends, if
    tension is still high. Tension can fire once 2 s of data exist.

    Sync: fires when sync_score moves more than 0.40 within 3 s, measured on 1 s averages, and the
    move runs between "no evidence" (0.20 or below) and "clear evidence" (0.60 or above). Coupling
    between very slow signals is estimated with wide error in a 5 s window, so without this anchor
    the estimate wandering between 0.4 and 0.9 called debates about nothing. After firing it waits
    until the 3 s range settles below 0.32. Sync shifts count only once the full 5 s window is
    filled, because shorter windows give noisier correlations.
    """

    tension_threshold: float = TENSION_THRESHOLD
    tension_rearm: float = TENSION_REARM
    sync_shift: float = SYNC_SHIFT
    sync_rearm: float = SYNC_REARM
    window_s: float = SYNC_SHIFT_WINDOW_S
    average_s: float = 1.0
    sync_low: float = 0.2
    cooldown_s: float = DEBATE_COOLDOWN_S
    history: deque = field(default_factory=deque)
    last_fire: float = -1e9
    tension_armed: bool = True
    sync_armed: bool = True
    calm_since: Optional[float] = None
    rearm_calm_s: float = 2.0

    def _averaged(self) -> list[float]:
        """1 s trailing means of sync over the 3 s window (one per tick once 0.5 s exists)."""
        times = [t for t, _ in self.history]
        vals = np.array([v for _, v in self.history])
        out = []
        start = 0
        for i, t in enumerate(times):
            while times[start] < t - self.average_s:
                start += 1
            if t - times[0] >= self.average_s:
                out.append(float(vals[start:i + 1].mean()))
        return out

    def update(self, t: float, sync: float, tension: float, full: bool = True) -> Optional[dict]:
        if full:
            self.history.append((t, sync))
            while self.history and t - self.history[0][0] > self.window_s:
                self.history.popleft()
        else:                                      # tension needs only 2 s; sync waits for 5 s
            self.history.clear()
        values = self._averaged() if self.history else []
        hi, lo = (max(values), min(values)) if values else (0.0, 0.0)
        if tension < self.tension_rearm:            # re-arm after 2 s of continuous calm
            self.calm_since = t if self.calm_since is None else self.calm_since
            if t - self.calm_since >= self.rearm_calm_s:
                self.tension_armed = True
        else:
            self.calm_since = None
        if hi - lo < self.sync_rearm:
            self.sync_armed = True
        if t - self.last_fire < self.cooldown_s:
            return None
        reason = None
        if self.tension_armed and tension >= self.tension_threshold:
            reason = {"kind": "tension", "detail": f"tension_index {tension:.2f} crossed {self.tension_threshold:.2f}"}
            self.tension_armed = False
        elif self.sync_armed and hi - lo > self.sync_shift and lo <= self.sync_low \
                and hi >= self.sync_low + self.sync_shift:
            i_hi = max(range(len(values)), key=values.__getitem__)
            i_lo = min(range(len(values)), key=values.__getitem__)
            direction = "rose" if i_hi > i_lo else "fell"
            reason = {"kind": "sync_shift", "direction": direction,
                      "detail": f"sync_score {direction} {hi - lo:.2f} within {self.window_s:.0f} s "
                                f"({values[min(i_hi, i_lo)]:.2f} to {values[max(i_hi, i_lo)]:.2f})"}
            self.sync_armed = False
        if reason is None:
            return None
        self.last_fire = t
        return reason


# --------------------------------------------------------------------------------------
# Layer 3 : R.A.I.N. Lab tribunal
# --------------------------------------------------------------------------------------
AGENTS = [
    {"name": "JAMES", "role": "Hypothesis",
     "brief": "You are James, the hypothesis lead. Propose the single most likely physical or behavioral "
              "event in the room that just caused this signal shift."},
    {"name": "JASMINE", "role": "Hardware / Physics",
     "brief": "You are Jasmine, the hardware and physics critic. Judge whether James's observation is real "
              "or could be sensor, lighting, compression or room noise, citing the numbers."},
    {"name": "LUCA", "role": "Geometry / Resonance",
     "brief": "You are Luca, the geometer. Describe the phase relationship between motion and sound in wave "
              "and geometric terms (phase angle, Lissajous figure, standing waves, modes)."},
    {"name": "ELENA", "role": "Logic / Verification",
     "brief": "You are Elena, the verifier. Issue a strict verdict on James's hypothesis given Jasmine's and "
              "Luca's points. Your reply MUST begin with exactly one word: PASS, FAIL or UNCERTAIN."},
]
VERDICTS = ("PASS", "FAIL", "UNCERTAIN")


def describe_lag(lag_ms: float, sync: float) -> str:
    if sync < 0.25:
        return "no reliable lead or lag (streams weakly coupled)"
    if abs(lag_ms) < 60:
        return f"in phase (offset {lag_ms:+.0f} ms)"
    return f"motion leads sound by {lag_ms:.0f} ms" if lag_ms > 0 else f"sound leads motion by {-lag_ms:.0f} ms"


def build_snapshot(metrics: dict, trigger: dict, sync_history: list[float], source: dict) -> dict:
    return {
        "trigger": trigger,
        "sync_score": round(metrics.get("sync_score", 0.0), 3),
        "phase_lag": round(metrics.get("phase_lag", 0.5), 3),
        "tension_index": round(metrics.get("tension_index", 0.0), 3),
        "lag_ms": round(metrics.get("lag_ms", 0.0), 1),
        "correlation": round(metrics.get("correlation", 0.0), 3),
        "chance_r": round(metrics.get("chance_r", 0.0), 3),
        "activity_motion": round(metrics.get("activity_a", 0.0), 3),
        "activity_sound": round(metrics.get("activity_b", 0.0), 3),
        "jitter_motion": round(metrics.get("hf_a", 0.0), 3),
        "jitter_sound": round(metrics.get("hf_b", 0.0), 3),
        "dominant_hz": round(metrics.get("dominant_hz", 0.0), 3),
        "pitch_hz": round(metrics.get("pitch_hz", 0.0), 1),
        "sync_3s_ago": round(sync_history[0], 3) if sync_history else None,
        "lag_reading": describe_lag(metrics.get("lag_ms", 0.0), metrics.get("sync_score", 0.0)),
        "source": source,
        "time": time.strftime("%H:%M:%S"),
    }


def format_prompt(agent: dict, snap: dict, transcript: list[dict]) -> str:
    lines = [
        agent["brief"],
        "",
        "Instrument: a webcam measures motion energy (Stream_A) and a microphone measures sound/breath "
        "energy (Stream_B), sampled at 30 Hz over a 5 s window.",
        "Telemetry snapshot (all scores 0..1):",
        f"- trigger: {snap['trigger'].get('detail')}",
        f"- sync_score: {snap['sync_score']} (3 s ago: {snap['sync_3s_ago']}); peak correlation {snap['correlation']} "
        f"against a chance level of {snap.get('chance_r', 0.0)} for unrelated streams this persistent "
        f"(sync_score is how far the correlation clears chance)",
        f"- phase_lag: {snap['phase_lag']} ({snap['lag_reading']}; 0.5 = in phase, >0.5 motion leads, <0.5 sound leads)",
        f"- tension_index: {snap['tension_index']} (high-frequency jitter; debate threshold 0.75)",
        f"- activity above noise floor: motion {snap['activity_motion']}, sound {snap['activity_sound']}",
        f"- jitter per stream: motion {snap['jitter_motion']}, sound {snap['jitter_sound']}",
        f"- dominant rhythm: {snap['dominant_hz']} Hz; voice pitch: {snap['pitch_hz']} Hz (0 = unvoiced)",
    ]
    if transcript:
        lines += ["", "Tribunal so far:"] + [f"{t['agent']} ({t['role']}): {t['text']}" for t in transcript]
    lines += ["", "Answer in 1-2 concise sentences (under 45 words). No preamble, no lists, no quotation marks."]
    return "\n".join(lines)


def tidy(text: str, limit: int = 340) -> str:
    text = re.sub(r"\s+", " ", (text or "").replace("*", "")).strip().strip('"').strip()
    sentences = re.split(r"(?<=[.!?])\s+", text)
    text = " ".join(sentences[:2]).strip()
    if len(text) > limit:
        text = text[: limit - 1].rsplit(" ", 1)[0] + "…"
    return text


def extract_verdict(text: str) -> Optional[str]:
    m = re.search(r"\b(PASS|FAIL|UNCERTAIN)\b", text.upper())
    return m.group(1) if m else None


class MockTribunal:
    """Rule-based stand-in used when Ollama is not reachable. Every line is derived from the numbers."""

    def __init__(self, seed: Optional[int] = None):
        self.rng = random.Random(seed)

    @staticmethod
    def evidence(snap: dict) -> dict:
        act_m, act_s = snap["activity_motion"], snap["activity_sound"]
        lag, sync, tension = snap["lag_ms"], snap["sync_score"], snap["tension_index"]
        floor_noise = min(act_m, act_s) < 0.3
        single_channel_jitter = abs(snap["jitter_motion"] - snap["jitter_sound"]) > 0.35
        edge_lag = abs(lag) > 0.9 * MAX_LAG_S * 1000
        dom = snap["dominant_hz"]
        period_ms = 1000.0 / dom if dom > 0.05 else 0.0
        phase_deg = (360.0 * lag / period_ms) if period_ms else 0.0
        return {"floor_noise": floor_noise, "single_channel_jitter": single_channel_jitter,
                "edge_lag": edge_lag, "period_ms": period_ms, "phase_deg": phase_deg,
                "coupled": sync >= 0.5, "tense": tension >= TENSION_THRESHOLD}

    def speak(self, agent: str, snap: dict, transcript: list[dict]) -> str:
        ev = self.evidence(snap)
        lag, sync, tension = snap["lag_ms"], snap["sync_score"], snap["tension_index"]
        kind = snap["trigger"].get("kind")
        direction = snap["trigger"].get("direction")
        pick = self.rng.choice

        if agent == "JAMES":
            if kind == "tension":
                src = "motion" if snap["jitter_motion"] > snap["jitter_sound"] else "sound"
                what = pick(["a shiver or tremor", "a burst of laughter", "a rapid hand flutter"]) if src == "motion" \
                    else pick(["a stuttered breath", "a rattling exhale", "a quick run of percussive syllables"])
                return (f"Tension hit {tension:.2f} with the jitter strongest in {src}, so I propose {what} "
                        f"broke the smooth rhythm in the last second.")
            if direction == "rose":
                lead = describe_lag(lag, sync)
                return (f"Sync rose to {sync:.2f}: the performer began moving in time with their breath or voice, "
                        f"{lead}, like a deliberate gesture timed to an exhale.")
            if direction == "fell":
                return (f"Sync fell to {sync:.2f}, so I propose the performer froze while still breathing or "
                        f"speaking, or kept moving in silence.")
            return f"Telemetry shows sync {sync:.2f} and tension {tension:.2f}; I propose a change of gesture."

        if agent == "JASMINE":
            if ev["floor_noise"]:
                weak = "motion" if snap["activity_motion"] < snap["activity_sound"] else "sound"
                return (f"The {weak} channel sits only {min(snap['activity_motion'], snap['activity_sound']):.2f} "
                        f"above its noise floor, so this could be sensor grain, exposure drift or room hum.")
            if ev["tense"] and ev["single_channel_jitter"]:
                return ("The jitter lives in one channel only, which smells like camera flicker or mic "
                        "clipping rather than a body event; check lighting and input gain.")
            if ev["edge_lag"]:
                return (f"A lag of {lag:.0f} ms sits at the edge of the search window, so periodic aliasing "
                        f"could fake it.")
            return (f"Both channels are well above the floor (motion {snap['activity_motion']:.2f}, "
                    f"sound {snap['activity_sound']:.2f}), so I read this as a real event, not noise.")

        if agent == "LUCA":
            if not ev["coupled"]:
                return (f"With correlation {snap['correlation']:.2f} the two waves drift independently, a "
                        f"Lissajous figure that never closes; no stable phase exists to describe.")
            if ev["period_ms"]:
                shape = "a thin diagonal line" if abs(ev["phase_deg"]) < 20 else (
                    "an open ellipse" if abs(ev["phase_deg"]) < 70 else "a near circle")
                mode = " and the plate is jumping to higher modes" if ev["tense"] else ""
                return (f"At {snap['dominant_hz']:.2f} Hz that lag is about {ev['phase_deg']:+.0f} degrees of "
                        f"phase, drawing {shape} between motion and sound{mode}.")
            return f"The streams are coupled at {sync:.2f} {describe_lag(lag, sync)}, a standing wave with fixed nodes."

        # ELENA
        if ev["floor_noise"] or (ev["tense"] and ev["single_channel_jitter"]):
            verdict, why = "FAIL", "Jasmine's noise objection is not ruled out by the data"
        elif kind == "tension" and ev["tense"]:
            verdict, why = "PASS", f"tension {tension:.2f} is above threshold on both active channels"
        elif kind == "sync_shift" and snap.get("sync_3s_ago") is not None and \
                abs(sync - snap["sync_3s_ago"]) >= 0.3 and ((direction == "rose") == (sync > snap["sync_3s_ago"])):
            verdict, why = "PASS", (f"sync moved from {snap['sync_3s_ago']:.2f} to {sync:.2f} in the stated "
                                    f"direction with both channels active")
        else:
            verdict, why = "UNCERTAIN", "the evidence does not separate the hypothesis from alternatives"
        return f"{verdict}: {why}."


class OllamaClient:
    """Minimal async client for Ollama's /api/tags and /api/generate."""

    PREFERRED = ("llama3.2", "mistral")

    def __init__(self, base_url: str = "http://localhost:11434", model: Optional[str] = None,
                 timeout: float = 60.0):
        self.base_url = base_url.rstrip("/")
        self.requested = model
        self.model: Optional[str] = None
        self.available = False
        self.detail = "not probed"
        self.timeout = timeout
        host = urlparse(self.base_url).hostname or ""
        try:
            loopback = ipaddress.ip_address(host).is_loopback
        except ValueError:
            loopback = host == "localhost"
        # The local model should remain usable on machines with a system
        # proxy. Explicit non-loopback endpoints still honor proxy settings.
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=2.0),
                                         trust_env=not loopback)

    async def close(self) -> None:
        await self._client.aclose()

    async def probe(self) -> bool:
        try:
            r = await self._client.get(f"{self.base_url}/api/tags", timeout=2.0)
            r.raise_for_status()
            names = [m.get("name", "") for m in r.json().get("models", [])]
        except Exception as exc:
            self.available, self.model = False, None
            self.detail = f"Ollama not reachable at {self.base_url} ({type(exc).__name__})"
            return False
        chosen = None
        wants = [self.requested] if self.requested else list(self.PREFERRED)
        for want in wants:
            chosen = next((n for n in names if n == want or n.split(":")[0] == want), None)
            if chosen:
                break
        if chosen is None and not self.requested and names:
            chosen = names[0]
        if chosen is None:
            self.available, self.model = False, None
            need = self.requested or "llama3.2"
            self.detail = f"Ollama is running but model '{need}' is not pulled (ollama pull {need})"
            return False
        self.available, self.model = True, chosen
        self.detail = f"Ollama model {chosen}"
        return True

    async def generate(self, prompt: str) -> str:
        if not self.model:
            raise RuntimeError("no Ollama model selected")
        payload = {"model": self.model, "prompt": prompt, "stream": False,
                   "options": {"temperature": 0.6, "num_predict": 96}}
        r = await self._client.post(f"{self.base_url}/api/generate", json=payload)
        r.raise_for_status()
        return r.json().get("response", "")


class Tribunal:
    """Background debate loop. Accepts at most one queued debate while one is running."""

    def __init__(self, broadcast: Callable[[dict], Awaitable[None]], ollama: Optional[OllamaClient],
                 force_mock: bool = False, mock_seed: Optional[int] = None):
        self.broadcast = broadcast
        self.ollama = ollama
        self.force_mock = force_mock
        self.mock = MockTribunal(mock_seed)
        self.queue: asyncio.Queue = asyncio.Queue(maxsize=1)
        self.busy = False
        self.count = 0

    @property
    def mode(self) -> str:
        if self.force_mock or not self.ollama or not self.ollama.available:
            return "mock"
        return "ollama"

    def describe(self) -> dict:
        return {"mode": self.mode, "model": self.ollama.model if self.mode == "ollama" else None,
                "detail": "mock mode forced (--mock)" if self.force_mock else
                (self.ollama.detail if self.ollama else "no Ollama client"),
                "busy": self.busy, "debates": self.count}

    def submit(self, snapshot: dict) -> bool:
        try:
            self.queue.put_nowait(snapshot)
            return True
        except asyncio.QueueFull:
            return False

    async def run(self) -> None:
        while True:
            snap = await self.queue.get()
            self.busy = True
            try:
                await self.debate(snap)
            except Exception:  # keep the loop alive whatever happens
                log.exception("tribunal debate failed")
            finally:
                self.busy = False

    async def speak(self, agent: dict, snap: dict, transcript: list[dict]) -> tuple[str, str]:
        if self.mode == "ollama":
            try:
                text = tidy(await self.ollama.generate(format_prompt(agent, snap, transcript)))
                if text:
                    return text, "ollama"
            except Exception as exc:
                log.warning("Ollama call failed for %s: %s; using mock line", agent["name"], exc)
        return tidy(self.mock.speak(agent["name"], snap, transcript)), "mock"

    async def debate(self, snap: dict) -> list[dict]:
        self.count += 1
        debate_id = self.count
        await self.broadcast({"type": "debate_start", "id": debate_id, "snapshot": snap,
                              "mode": self.mode, "model": self.ollama.model if self.mode == "ollama" else None})
        transcript: list[dict] = []
        for agent in AGENTS:
            text, source = await self.speak(agent, snap, transcript)
            entry = {"agent": agent["name"], "role": agent["role"], "text": text, "via": source}
            if agent["name"] == "ELENA":
                verdict = extract_verdict(text)
                if verdict is None:
                    verdict = "UNCERTAIN"
                    entry["text"] = f"UNCERTAIN: {text}"
                entry["verdict"] = verdict
            transcript.append(entry)
            await self.broadcast({"type": "tribunal", "id": debate_id, **entry})
        await self.broadcast({"type": "debate_end", "id": debate_id,
                              "verdict": transcript[-1].get("verdict")})
        return transcript


# --------------------------------------------------------------------------------------
# Server: hub, telemetry loop, FastAPI app
# --------------------------------------------------------------------------------------
@dataclass
class Config:
    host: str = "127.0.0.1"
    port: int = 8000
    source: str = "auto"
    camera: int = 0
    mic: Optional[str] = None
    ollama_url: str = os.environ.get("OLLAMA_URL", "http://localhost:11434")
    model: Optional[str] = os.environ.get("OLLAMA_MODEL") or None
    force_mock: bool = False
    synthetic_scene: Optional[str] = None
    probe_interval: float = 20.0


class Hub:
    def __init__(self):
        self.clients: set[WebSocket] = set()

    async def broadcast(self, message: dict) -> None:
        if not self.clients:
            return
        text = json.dumps(message, separators=(",", ":"))

        async def send(ws: WebSocket) -> Optional[WebSocket]:
            try:
                await asyncio.wait_for(ws.send_text(text), timeout=0.5)
                return None
            except Exception:
                return ws

        dead = await asyncio.gather(*(send(ws) for ws in list(self.clients)))
        for ws in dead:
            if ws is not None:
                self.clients.discard(ws)


class Instrument:
    """Owns the capture source, the engine, the trigger detector and the tribunal."""

    def __init__(self, config: Config):
        self.config = config
        self.hub = Hub()
        self.engine = LeadLagEngine()
        self.trigger = TriggerDetector()
        self.ollama = None if config.force_mock else OllamaClient(config.ollama_url, config.model)
        self.tribunal = Tribunal(self.hub.broadcast, self.ollama, force_mock=config.force_mock)
        self.browser = BrowserCapture()
        self.source: CaptureSource = CaptureSource()
        self.source_note = ""
        self.metrics: dict = {}
        self.seq = 0
        self.tasks: list[asyncio.Task] = []
        self.sync_history: deque = deque(maxlen=int(SAMPLE_HZ * SYNC_SHIFT_WINDOW_S))
        self.tick_ms = 0.0

    # ---- source management -------------------------------------------------------
    async def set_source(self, name: str) -> tuple[bool, str]:
        name = (name or "auto").lower()
        if name not in ("auto", "local", "browser", "synthetic"):
            return False, f"unknown source '{name}'"
        old = self.source
        candidate: Optional[CaptureSource] = None
        note = ""
        if name in ("auto", "local"):
            local = LocalCapture(self.config.camera, self.config.mic)
            try:
                await asyncio.to_thread(local.start)
                candidate, note = local, "camera and microphone open"
            except Exception as exc:
                note = str(exc)
                if name == "local":
                    return False, f"local capture failed: {note}"
                candidate, note = self.browser, f"local capture unavailable ({note}); press START to capture in the browser"
        elif name == "browser":
            candidate, note = self.browser, "press START to share camera and microphone from the page"
        else:
            candidate, note = SyntheticCapture(scene=self.config.synthetic_scene), "generated performer, cycling scenes"
        if old is not candidate:
            with contextlib.suppress(Exception):
                await asyncio.to_thread(old.stop)
        self.source, self.source_note = candidate, note
        self.engine.reset()
        self.trigger = TriggerDetector()
        self.sync_history.clear()
        log.info("capture source: %s (%s)", candidate.name, note)
        await self.hub.broadcast({"type": "status", **self.status()})
        return True, note

    def status(self) -> dict:
        return {"capture": {**self.source.describe(), "note": self.source_note},
                "tribunal": self.tribunal.describe(), "clients": len(self.hub.clients),
                "tick_ms": round(self.tick_ms, 2), "optional": {"opencv": cv2 is not None,
                                                                "sounddevice": sd is not None}}

    def hello(self) -> dict:
        return {"type": "hello", "config": {"hz": SAMPLE_HZ, "buffer_seconds": BUFFER_SECONDS,
                                            "max_lag_ms": MAX_LAG_S * 1000,
                                            "tension_threshold": TENSION_THRESHOLD,
                                            "sync_shift": SYNC_SHIFT, "sync_window_s": SYNC_SHIFT_WINDOW_S},
                **self.status()}

    # ---- loops -------------------------------------------------------------------
    def tick(self, now: float) -> Optional[dict]:
        """One 33 ms step: sample, analyse, maybe trigger. Returns the telemetry message."""
        motion, audio, pitch = self.source.read()
        m = self.engine.step(motion, audio)
        m["pitch_hz"] = pitch
        self.metrics = m
        self.sync_history.append(m["sync_score"])
        if m.get("ready"):
            reason = self.trigger.update(now, m["sync_score"], m["tension_index"], full=bool(m.get("full")))
            if reason:
                snap = build_snapshot(m, reason, list(self.sync_history), self.source.describe())
                if not self.tribunal.submit(snap):
                    log.info("tribunal busy; skipped trigger: %s", reason["detail"])
        self.seq += 1
        return {"type": "telemetry", "seq": self.seq, "t": round(now, 3),
                "sync_score": round(m["sync_score"], 4), "phase_lag": round(m["phase_lag"], 4),
                "tension_index": round(m["tension_index"], 4), "lag_ms": round(m.get("lag_ms", 0.0), 1),
                "a": round(motion, 4), "b": round(audio, 4), "pitch_hz": round(pitch, 1),
                "ready": bool(m.get("ready"))}

    async def telemetry_loop(self) -> None:
        loop = asyncio.get_running_loop()
        period = 1.0 / SAMPLE_HZ
        next_t = loop.time()
        while True:
            start = loop.time()
            try:
                msg = self.tick(start)
                await self.hub.broadcast(msg)
            except Exception:
                log.exception("telemetry tick failed")
            self.tick_ms = (loop.time() - start) * 1000.0
            next_t += period
            delay = next_t - loop.time()
            if delay < -0.25:  # fell far behind (laptop slept): resynchronise
                next_t = loop.time()
                delay = 0
            await asyncio.sleep(max(0.0, delay))

    async def status_loop(self) -> None:
        last_probe = -1e9
        loop = asyncio.get_running_loop()
        while True:
            if self.ollama is not None and loop.time() - last_probe >= self.config.probe_interval:
                was = (self.ollama.available, self.ollama.model)
                await self.ollama.probe()
                last_probe = loop.time()
                if was != (self.ollama.available, self.ollama.model):
                    log.info("tribunal: %s", self.ollama.detail)
            await self.hub.broadcast({"type": "status", **self.status()})
            await asyncio.sleep(1.0)

    async def start(self) -> None:
        if self.ollama is not None:
            await self.ollama.probe()
        log.info("tribunal: %s", self.ollama.detail if self.ollama is not None else "mock mode forced")
        await self.set_source(self.config.source)
        self.tasks = [asyncio.create_task(self.telemetry_loop(), name="telemetry"),
                      asyncio.create_task(self.status_loop(), name="status"),
                      asyncio.create_task(self.tribunal.run(), name="tribunal")]

    async def stop(self) -> None:
        for task in self.tasks:
            task.cancel()
        for task in self.tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task
        with contextlib.suppress(Exception):
            await asyncio.to_thread(self.source.stop)
        if self.ollama is not None:
            await self.ollama.close()

    async def convene(self, note: str = "manual convene from the control panel") -> bool:
        m = self.metrics or {}
        if not m.get("ready"):
            return False
        snap = build_snapshot(m, {"kind": "manual", "detail": note}, list(self.sync_history),
                              self.source.describe())
        return self.tribunal.submit(snap)


def origin_allowed(origin: Optional[str]) -> bool:
    """Only pages served from this machine may connect (blocks other websites from the socket)."""
    if not origin or origin == "null":
        return True
    host = (urlparse(origin).hostname or "").lower()
    return host in ("localhost", "127.0.0.1", "::1", "[::1]")


def create_app(config: Optional[Config] = None) -> FastAPI:
    config = config or Config()
    instrument = Instrument(config)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        await instrument.start()
        try:
            yield
        finally:
            await instrument.stop()

    app = FastAPI(title="E.A.T. Cymatic Tribunal", lifespan=lifespan)
    app.state.instrument = instrument

    @app.get("/")
    async def index():
        return FileResponse(HERE / "index.html", media_type="text/html")

    @app.get("/api/status")
    async def status():
        return JSONResponse(instrument.status())

    @app.websocket("/ws")
    async def ws_endpoint(ws: WebSocket):
        if not origin_allowed(ws.headers.get("origin")):
            await ws.close(code=1008)
            return
        await ws.accept()
        instrument.hub.clients.add(ws)
        try:
            await ws.send_text(json.dumps(instrument.hello()))
            while True:
                raw = await ws.receive_text()
                try:
                    msg = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                kind = msg.get("type")
                if kind == "samples":
                    if instrument.source is instrument.browser:
                        instrument.browser.feed(msg.get("motion", 0.0), msg.get("rms", 0.0), msg.get("pitch", 0.0))
                elif kind == "set_source":
                    ok, note = await instrument.set_source(str(msg.get("source", "auto")))
                    await ws.send_text(json.dumps({"type": "notice", "ok": ok, "text": note}))
                elif kind == "convene":
                    ok = await instrument.convene()
                    await ws.send_text(json.dumps({"type": "notice", "ok": ok,
                                                   "text": "tribunal convened" if ok else
                                                   "tribunal busy or buffers still filling"}))
        except WebSocketDisconnect:
            pass
        except Exception:
            log.exception("websocket error")
        finally:
            instrument.hub.clients.discard(ws)

    return app


def main() -> None:
    p = argparse.ArgumentParser(description="E.A.T. Cymatic Tribunal: local-first four-layer prototype")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--source", default="auto", choices=["auto", "local", "browser", "synthetic"])
    p.add_argument("--camera", type=int, default=0, help="OpenCV camera index (local source)")
    p.add_argument("--mic", default=None, help="sounddevice input device name or index (local source)")
    p.add_argument("--model", default=os.environ.get("OLLAMA_MODEL"),
                   help="Ollama model (default: llama3.2, else mistral, else first pulled model)")
    p.add_argument("--ollama-url", default=os.environ.get("OLLAMA_URL", "http://localhost:11434"))
    p.add_argument("--mock", action="store_true", help="force the rule-based mock tribunal")
    p.add_argument("--scene", default=None, choices=list(SyntheticCapture.SCENES),
                   help="hold the synthetic source on one scene")
    p.add_argument("--open", action="store_true", help="open the page in the default browser")
    p.add_argument("--log-level", default="info")
    args = p.parse_args()

    logging.basicConfig(level=args.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = Config(host=args.host, port=args.port, source=args.source, camera=args.camera, mic=args.mic,
                    ollama_url=args.ollama_url, model=args.model, force_mock=args.mock,
                    synthetic_scene=args.scene)
    url = f"http://{'127.0.0.1' if args.host in ('0.0.0.0', '::') else args.host}:{args.port}"
    print(f"\n  E.A.T. Cymatic Tribunal  ->  {url}\n")
    if args.open:
        threading.Timer(1.2, lambda: webbrowser.open(url)).start()
    import uvicorn
    uvicorn.run(create_app(config), host=args.host, port=args.port, log_level=args.log_level.lower(),
                ws_ping_interval=20)


if __name__ == "__main__":
    main()
