"""Tests for the capture, lead-lag, trigger, tribunal and WebSocket layers (no hardware needed)."""
import asyncio
import json
import math
import sys
import threading
import time
from pathlib import Path

import numpy as np
import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import server as s  # noqa: E402

HZ = s.SAMPLE_HZ


def run_scene(scene: str, seconds: float = 10.0) -> list[dict]:
    clock = [0.0]
    src = s.SyntheticCapture(scene=scene, clock=lambda: clock[0], seed=3)
    eng = s.LeadLagEngine()
    out = []
    for i in range(int(seconds * HZ)):
        clock[0] = i / HZ
        a, b, _ = src.read()
        out.append(eng.step(a, b))
    return out


def tail_mean(rows, key, n=60):
    return float(np.mean([r[key] for r in rows[-n:]]))


# ---- Layer 1 ---------------------------------------------------------------------------
def test_ring_buffer_keeps_last_five_seconds_in_order():
    rb = s.RingBuffer(s.BUFFER_LEN)
    assert s.BUFFER_LEN == 150
    for i in range(400):
        rb.push(i)
    arr = rb.array()
    assert arr.size == 150 and arr[0] == 250 and arr[-1] == 399


def test_adaptive_normalizer_maps_floor_to_zero_and_peaks_to_one():
    norm = s.AdaptiveNormalizer(min_range=0.01)
    quiet = [norm(0.002 + 0.0005 * math.sin(i)) for i in range(300)]
    loud = norm(0.08)
    assert max(quiet[-50:]) < 0.2
    assert loud > 0.95


def test_pitch_estimate_finds_a_sung_note():
    rate = 16000
    t = np.arange(1024) / rate
    tone = 0.4 * np.sin(2 * np.pi * 220 * t) + 0.1 * np.sin(2 * np.pi * 440 * t)
    assert abs(s.estimate_pitch(tone, rate) - 220) < 4
    assert s.estimate_pitch(np.random.default_rng(0).normal(0, 1e-4, 1024), rate) == 0.0


def test_browser_capture_normalizes_and_goes_quiet_when_stale():
    cap = s.BrowserCapture()
    for i in range(120):
        cap.feed(0.01 + 0.03 * (i % 30 > 15), 0.001 + 0.05 * (i % 20 > 10), 180.0)
    m, a, p = cap.read()
    assert 0 <= m <= 1 and 0 <= a <= 1 and p == 180.0
    cap._last -= 2.0
    for _ in range(40):
        m, a, p = cap.read()
    assert m < 0.05 and a < 0.05 and p == 0.0


def test_local_capture_reports_a_clear_error_without_devices():
    local = s.LocalCapture(camera_index=99)
    with pytest.raises(RuntimeError):
        local.start()


# ---- Layer 2 ---------------------------------------------------------------------------
def test_coupled_streams_score_high_sync_in_phase():
    rows = run_scene("coupled")
    assert tail_mean(rows, "sync_score") > 0.85
    assert 0.45 < tail_mean(rows, "phase_lag") < 0.6
    assert tail_mean(rows, "tension_index") < 0.4


def test_motion_leading_and_sound_leading_are_told_apart():
    lead = run_scene("motion_leads")
    follow = run_scene("sound_leads")
    assert tail_mean(lead, "phase_lag") > 0.65
    assert tail_mean(follow, "phase_lag") < 0.35
    assert abs(tail_mean(lead, "lag_ms") - 450) < 80
    assert abs(tail_mean(follow, "lag_ms") + 450) < 80


def test_decoupled_streams_score_low_sync():
    rows = run_scene("decoupled")
    assert tail_mean(rows, "sync_score") < 0.45


def test_jitter_scene_drives_tension_over_threshold():
    rows = run_scene("jitter")
    assert tail_mean(rows, "tension_index") > s.TENSION_THRESHOLD


def test_flat_noise_floor_reads_calm_and_uncoupled():
    rng = np.random.default_rng(1)
    m = s.analyze(0.01 * rng.random(150), 0.01 * rng.random(150))
    assert m["sync_score"] < 0.2 and m["tension_index"] < 0.2


def test_metrics_stay_in_unit_range_for_arbitrary_input():
    rng = np.random.default_rng(2)
    for _ in range(50):
        m = s.analyze(rng.random(150) * rng.random(), rng.random(150) ** 3)
        for key in ("sync_score", "phase_lag", "tension_index"):
            assert 0.0 <= m[key] <= 1.0


def test_known_delay_is_recovered_to_within_one_sample():
    t = np.arange(150) / HZ
    a = 0.5 + 0.3 * np.sin(2 * np.pi * 0.6 * t) + 0.1 * np.sin(2 * np.pi * 1.7 * t)
    b = 0.5 + 0.3 * np.sin(2 * np.pi * 0.6 * (t - 0.2)) + 0.1 * np.sin(2 * np.pi * 1.7 * (t - 0.2))
    m = s.analyze(a, b)
    assert abs(m["lag_ms"] - 200) < 1000 / HZ


def test_analysis_is_fast_enough_for_33ms_ticks():
    rng = np.random.default_rng(3)
    a, b = rng.random(150), rng.random(150)
    start = time.perf_counter()
    for _ in range(200):
        s.analyze(a, b)
    per_tick_ms = (time.perf_counter() - start) / 200 * 1000
    assert per_tick_ms < 10, per_tick_ms


# ---- triggers ----------------------------------------------------------------------------
def test_trigger_fires_on_tension_crossing_then_respects_cooldown():
    det = s.TriggerDetector()
    assert det.update(0.0, 0.5, 0.5) is None
    r = det.update(0.033, 0.5, 0.8)
    assert r and r["kind"] == "tension"
    assert det.update(1.0, 0.5, 0.5) is None
    assert det.update(1.1, 0.5, 0.9) is None          # inside the 8 s cooldown, and not re-armed
    for i in range(75):                               # 2.5 s of calm below 0.60 re-arms it
        assert det.update(20.0 + i / 30, 0.5, 0.5) is None
    assert det.update(22.6, 0.5, 0.9)["kind"] == "tension"


def test_trigger_fires_on_sync_shift_within_three_seconds_only():
    det = s.TriggerDetector()
    for i in range(60):                       # slow drift over 6 s: no trigger
        assert det.update(i * 0.1, 0.3 + i * 0.005, 0.1) is None
    det2 = s.TriggerDetector()
    det2.update(0.0, 0.9, 0.1)
    r = None
    for i in range(1, 60):                            # falls from 0.9 to near 0 in 1.5 s, then stays
        r = r or det2.update(i * 0.05, max(0.0, 0.9 - i * 0.03), 0.1)
    assert r and r["kind"] == "sync_shift" and r["direction"] == "fell"


def test_synthetic_cycle_produces_debate_triggers():
    clock = [0.0]
    src = s.SyntheticCapture(clock=lambda: clock[0], seed=5)
    eng, det = s.LeadLagEngine(), s.TriggerDetector()
    kinds = []
    for i in range(int(60 * HZ)):
        clock[0] = i / HZ
        a, b, _ = src.read()
        m = eng.step(a, b)
        if m["ready"]:
            r = det.update(clock[0], m["sync_score"], m["tension_index"])
            if r:
                kinds.append(r["kind"])
    assert "tension" in kinds and "sync_shift" in kinds


# ---- Layer 3 -------------------------------------------------------------------------------
def make_snapshot(kind="tension", direction=None, **over):
    metrics = {"sync_score": 0.82, "phase_lag": 0.62, "tension_index": 0.81, "lag_ms": 240.0,
               "correlation": 0.85, "activity_a": 0.9, "activity_b": 0.8, "hf_a": 0.9, "hf_b": 0.8,
               "dominant_hz": 0.5, "pitch_hz": 180.0}
    metrics.update(over)
    trig = {"kind": kind, "detail": "test"}
    if direction:
        trig["direction"] = direction
    return s.build_snapshot(metrics, trig, [0.3], {"source": "synthetic"})


@pytest.mark.parametrize("snap,expected", [
    (make_snapshot(), "PASS"),
    (make_snapshot(activity_a=0.1), "FAIL"),
    (make_snapshot(kind="sync_shift", direction="rose"), "PASS"),
    (make_snapshot(kind="sync_shift", direction="rose", sync_score=0.2), "UNCERTAIN"),
])
def test_mock_tribunal_runs_four_agents_with_a_reasoned_verdict(snap, expected):
    sent = []

    async def broadcast(msg):
        sent.append(msg)

    async def go():
        trib = s.Tribunal(broadcast, None, force_mock=True, mock_seed=1)
        return await trib.debate(snap)

    transcript = asyncio.run(go())
    assert [t["agent"] for t in transcript] == ["JAMES", "JASMINE", "LUCA", "ELENA"]
    assert all(t["text"] and len(t["text"]) < 360 for t in transcript)
    assert transcript[-1]["verdict"] == expected
    assert transcript[-1]["text"].startswith(expected)
    assert [m["type"] for m in sent] == ["debate_start"] + ["tribunal"] * 4 + ["debate_end"]


def test_prompt_carries_the_telemetry_and_prior_turns():
    snap = make_snapshot()
    prompt = s.format_prompt(s.AGENTS[3], snap, [{"agent": "JAMES", "role": "Hypothesis", "text": "A shiver."}])
    assert "PASS, FAIL or UNCERTAIN" in prompt and "tension_index: 0.81" in prompt and "A shiver." in prompt


def test_tidy_and_verdict_extraction():
    assert s.tidy("**Hello** there.  Second one!  Third.") == "Hello there. Second one!"
    assert s.extract_verdict("Verdict: pass, because") == "PASS"
    assert s.extract_verdict("no idea") is None


class FakeOllama:
    """A real HTTP server that speaks Ollama's /api/tags and /api/generate, on a free port."""

    def __init__(self, models=("llama3.2:latest",), fail_generate=False):
        app = FastAPI()
        self.prompts = []

        @app.get("/api/tags")
        async def tags():
            return {"models": [{"name": m} for m in models]}

        @app.post("/api/generate")
        async def generate(body: dict):
            if fail_generate:
                return {"error": "boom"}, 500
            self.prompts.append(body)
            prompt = body["prompt"]
            if "Elena" in prompt:
                return {"response": "UNCERTAIN. The jitter could be either a shiver or camera flicker."}
            return {"response": f"Model line for {body['model']}. Extra sentence. A third sentence."}

        self.config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="error")
        self.server = uvicorn.Server(self.config)
        self.thread = threading.Thread(target=self.server.run, daemon=True)

    def __enter__(self):
        self.thread.start()
        while not self.server.started:
            time.sleep(0.02)
        port = self.server.servers[0].sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        return self

    def __exit__(self, *exc):
        self.server.should_exit = True
        self.thread.join(timeout=5)


def test_loopback_ollama_does_not_use_proxy_environment(monkeypatch):
    monkeypatch.setenv("ALL_PROXY", "http://127.0.0.1:1")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:1")
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    with FakeOllama() as fake:
        async def probe():
            client = s.OllamaClient(fake.url)
            try:
                return await client.probe()
            finally:
                await client.close()
        assert asyncio.run(probe())


@pytest.mark.parametrize(("url", "trust_env"), [
    ("http://localhost:11434", False),
    ("http://127.0.0.2:11434", False),
    ("http://[::1]:11434", False),
    ("https://model.example.invalid", True),
])
def test_ollama_transport_policy(monkeypatch, url, trust_env):
    observed = {}
    monkeypatch.setattr(s.httpx, "AsyncClient", lambda **kwargs: observed.update(kwargs))
    s.OllamaClient(url)
    assert observed["trust_env"] is trust_env


def test_forced_mock_does_not_construct_model_client(monkeypatch):
    def unavailable(*args, **kwargs):
        pytest.fail("mock mode must not create a model client")
    monkeypatch.setattr(s, "OllamaClient", unavailable)
    inst = s.Instrument(s.Config(force_mock=True, source="synthetic"))
    assert inst.status()["tribunal"]["mode"] == "mock"


def test_ollama_path_end_to_end_against_an_http_fake():
    with FakeOllama() as fake:
        sent = []

        async def broadcast(msg):
            sent.append(msg)

        async def go():
            client = s.OllamaClient(fake.url)
            assert await client.probe() and client.model == "llama3.2:latest"
            trib = s.Tribunal(broadcast, client)
            assert trib.mode == "ollama"
            out = await trib.debate(make_snapshot())
            await client.close()
            return out

        transcript = asyncio.run(go())
    assert all(t["via"] == "ollama" for t in transcript)
    assert transcript[0]["text"] == "Model line for llama3.2:latest. Extra sentence."
    assert transcript[-1]["verdict"] == "UNCERTAIN"
    assert len(fake.prompts) == 4 and "JAMES (Hypothesis)" in fake.prompts[3]["prompt"]
    assert fake.prompts[0]["stream"] is False


def test_ollama_probe_falls_back_when_absent_or_model_missing():
    async def go():
        absent = s.OllamaClient("http://127.0.0.1:9")
        assert not await absent.probe() and "not reachable" in absent.detail
        await absent.close()

    asyncio.run(go())
    with FakeOllama(models=("phi3:mini",)) as fake:
        async def go2():
            c = s.OllamaClient(fake.url, model="mistral")
            ok = await c.probe()
            await c.close()
            return ok, c.detail
        ok, detail = asyncio.run(go2())
    assert not ok and "ollama pull mistral" in detail


# ---- server + WebSocket -------------------------------------------------------------------------
def test_websocket_streams_telemetry_at_about_30hz_and_runs_a_mock_debate():
    cfg = s.Config(source="synthetic", force_mock=True, synthetic_scene="jitter")
    app = s.create_app(cfg)
    with TestClient(app) as client:
        assert client.get("/").status_code == 200
        status = client.get("/api/status").json()
        assert status["capture"]["source"] == "synthetic" and status["tribunal"]["mode"] == "mock"
        with client.websocket_connect("/ws") as ws:
            hello = json.loads(ws.receive_text())
            assert hello["type"] == "hello" and hello["config"]["hz"] == 30
            times, kinds, tribunal = [], set(), []
            deadline = time.time() + 12
            while time.time() < deadline and len(tribunal) < 4:
                msg = json.loads(ws.receive_text())
                kinds.add(msg["type"])
                if msg["type"] == "telemetry":
                    times.append(time.time())
                    for key in ("sync_score", "phase_lag", "tension_index"):
                        assert 0.0 <= msg[key] <= 1.0
                elif msg["type"] == "tribunal":
                    tribunal.append(msg)
            assert len(tribunal) == 4, kinds
            assert tribunal[-1]["agent"] == "ELENA" and tribunal[-1]["verdict"] in s.VERDICTS
            gaps = np.diff(times[-60:])
            assert 0.02 < float(np.median(gaps)) < 0.05


def test_websocket_accepts_browser_samples_and_source_switches():
    app = s.create_app(s.Config(source="browser", force_mock=True))
    with TestClient(app) as client:
        with client.websocket_connect("/ws") as ws:
            json.loads(ws.receive_text())
            for i in range(90):
                ws.send_text(json.dumps({"type": "samples", "motion": 0.02 * (i % 10), "rms": 0.01 * (i % 7),
                                         "pitch": 200}))
            ws.send_text(json.dumps({"type": "set_source", "source": "synthetic"}))
            notice = None
            for _ in range(400):
                msg = json.loads(ws.receive_text())
                if msg["type"] == "notice":
                    notice = msg
                    break
            assert notice and notice["ok"]
        inst = app.state.instrument
        assert inst.browser.feeds > 0 and inst.source.name == "synthetic"


def test_websocket_rejects_foreign_origins():
    assert s.origin_allowed("http://localhost:8000") and s.origin_allowed(None)
    assert not s.origin_allowed("https://evil.example")
    app = s.create_app(s.Config(source="synthetic", force_mock=True))
    with TestClient(app) as client:
        with pytest.raises(Exception):
            with client.websocket_connect("/ws", headers={"origin": "https://evil.example"}) as ws:
                ws.receive_text()


# ---- calibration (December 19 follow-up) ---------------------------------------------------------
def _ar1(phi, n, rng, burn=300):
    e = rng.normal(size=n + burn)
    x = np.empty(n + burn)
    x[0] = e[0]
    for i in range(1, n + burn):
        x[i] = phi * x[i - 1] + e[i]
    return x[burn:]


def _scaled(x):
    return 0.5 + 0.1 * (x - x.mean()) / x.std()


@pytest.mark.parametrize("phi", [0.0, 0.5, 0.9, 0.97])
def test_unrelated_persistent_streams_rarely_read_as_synchronized(phi):
    rng = np.random.default_rng(int(phi * 100) + 11)
    sync = np.array([s.analyze(_scaled(_ar1(phi, 150, rng)), _scaled(_ar1(phi, 150, rng)))["sync_score"]
                     for _ in range(200)])
    assert np.mean(sync >= 0.3) <= 0.05          # was 88% at phi 0.9 before calibration
    assert np.mean(sync) < 0.05


def test_chance_level_rises_with_persistence_and_with_shorter_windows():
    rng = np.random.default_rng(4)
    white = s.chance_level(rng.normal(size=150), rng.normal(size=150))
    slow = s.chance_level(_ar1(0.97, 150, rng), _ar1(0.97, 150, rng))
    short = s.chance_level(rng.normal(size=60), rng.normal(size=60))
    assert 0.15 < white < 0.3 < slow < 0.95
    assert short > white


def test_calibration_table_is_monotone_and_matches_white_noise_theory():
    assert np.all(np.diff(s.CHANCE_TABLE_LOG_INFLATION) > 0)
    assert np.all(np.diff(s.CHANCE_TABLE_R95) >= 0)
    # 95th percentile of the peak |r| over 61 lags of 150 white samples is about 0.28
    assert abs(float(np.interp(0.0, s.CHANCE_TABLE_LOG_INFLATION, s.CHANCE_TABLE_R95)) - 0.28) < 0.02


def test_strong_coupling_still_reads_high_with_the_right_lag():
    rng = np.random.default_rng(8)
    base = _ar1(0.9, 160, rng)
    a = base[9:159]
    b = 0.95 * base[:150] / base.std() + 0.31 * rng.normal(size=150)
    m = s.analyze(_scaled(a), _scaled(b))
    assert m["sync_score"] > 0.6 and abs(m["lag_ms"] - 300) < 1000 / HZ
    assert m["sync_raw"] >= m["sync_score"] and 0 < m["chance_r"] < 1


def test_tension_hovering_at_threshold_fires_once_until_it_calms():
    det = s.TriggerDetector()
    fires = []
    for i in range(30 * 60):                       # a minute of tension flickering 0.70-0.80
        t = i / 30
        r = det.update(t, 0.5, 0.75 + 0.05 * math.sin(i * 1.7), full=True)
        if r:
            fires.append(r["kind"])
    assert fires == ["tension"]
    for i in range(75):                            # 2.5 s of calm re-arms it
        det.update(60 + i / 30, 0.5, 0.3, full=True)
    assert det.update(63.0, 0.5, 0.8, full=True)["kind"] == "tension"


def test_tension_crossing_inside_cooldown_is_held_until_cooldown_ends():
    det = s.TriggerDetector()
    det.last_fire = 0.0                            # a debate just started
    assert det.update(1.0, 0.5, 0.9, full=True) is None
    r = None
    t = 1.0
    while r is None and t < 12:
        t += 1 / 30
        r = det.update(t, 0.5, 0.9, full=True)
    assert r["kind"] == "tension" and 8.0 <= t < 8.1


def test_sync_shift_needs_a_full_window_and_a_move_between_evidence_levels():
    det = s.TriggerDetector()
    for i in range(60):                            # big swing while the window is still filling
        assert det.update(i / 30, 0.0 if i < 30 else 0.9, 0.1, full=False) is None
    det = s.TriggerDetector()
    fired = [det.update(i / 30, 0.45 if (i // 45) % 2 else 0.9, 0.1, full=True) for i in range(300)]
    assert not any(fired)                          # 0.45 <-> 0.9 swings stay inside "clear evidence"
    det = s.TriggerDetector()
    r = None
    for i in range(150):
        r = r or det.update(i / 30, 0.05 if i < 60 else 0.85, 0.1, full=True)
    assert r and r["kind"] == "sync_shift" and r["direction"] == "rose"
