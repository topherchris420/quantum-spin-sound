"""Tests for wifi_motion.py. Needs only numpy; no radio hardware."""
import os
import socket
import struct
import tempfile
import threading
import time
import unittest

import numpy as np

import wifi_motion as w


def run_room(seconds=60, hz=100, seed=7, room=None):
    """Feed the detector a simulated room and collect (t, walking, state)."""
    room = room or w.SyntheticRoom(seed=seed, hz=hz)
    d = w.MotionDetector()
    rows = []
    for k in range(int(seconds * hz)):
        t = k / hz
        d.push(t, room.frame(t))
        if k % max(1, hz // 30) == 0:
            rows.append((t, room.walking(t), d.evaluate(t)))
    return rows


def settled(t):
    """Skip the first seconds and 3 s around each walk/still change."""
    u = t % 20
    return t > 4 and min(abs(u - 6), abs(u - 13), u, abs(u - 20)) > 3


def free_udp_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def feed(d, seconds, hz, amplitude, noise=0.06, start=0.0, seed=1):
    """Frames with packet noise plus an optional slow ripple; returns the flags."""
    rng, base, flags = np.random.default_rng(seed), np.full(52, 20.0), []
    phase = np.linspace(0, 6, 52)
    for k in range(int(seconds * hz)):
        t = start + k / hz
        d.push(t, base * (1 + amplitude * np.sin(2 * np.pi * 1.0 * t + phase) + noise * rng.standard_normal(52)))
        flags.append(d.evaluate(t)["moving"])
    return flags


class MovementFlagTests(unittest.TestCase):
    def test_noise_alone_is_still(self):
        self.assertLess(np.mean(feed(w.MotionDetector(), 60, 20, 0.0, noise=0.12)), 0.01)

    def test_weak_walking_over_noise_is_motion(self):
        d = w.MotionDetector()
        feed(d, 30, 20, 0.0)
        flags = feed(d, 30, 20, 0.22, start=30)
        self.assertGreater(np.mean(flags[40:]), 0.95)
        self.assertLess(np.mean(feed(d, 10, 20, 0.0, start=60)[60:]), 0.01)

    def test_a_fan_becomes_the_usual_state(self):
        d = w.MotionDetector()
        flags = feed(d, 240, 20, 0.3)
        self.assertTrue(flags[60 * 20])
        self.assertFalse(any(flags[-20 * 20:]))
        feed(d, 5, 20, 0.0, start=240)            # fan off, room quiet
        self.assertTrue(feed(d, 5, 20, 0.3, start=245)[-1])

    def test_a_quiet_minute_lets_it_notice_weaker_walking(self):
        d = w.MotionDetector()
        feed(d, 61, 50, 0.0)
        self.assertLess(d.state(61)["trigger"], 0.08)
        self.assertGreater(np.mean(feed(d, 30, 50, 0.13, start=61)[150:]), 0.95)

    def test_slow_changes_count_as_movement(self):
        rng, d, flags = np.random.default_rng(5), w.MotionDetector(), []
        phase = np.linspace(0, 6, 52)
        for k in range(100 * 50):
            t, sway = k / 50, 0.08 if k >= 70 * 50 else 0.0      # one sway every 4 s
            d.push(t, 20 * (1 + sway * np.sin(2 * np.pi * t / 4 + phase) + 0.05 * rng.standard_normal(52)))
            flags.append(d.evaluate(t)["moving"])
        self.assertLess(np.mean(flags[60 * 50:70 * 50]), 0.01)
        self.assertGreater(np.mean(flags[75 * 50:]), 0.95)

    def test_movement_in_the_first_minute_keeps_the_fixed_trigger(self):
        d = w.MotionDetector()
        flags = feed(d, 61, 50, 0.3)
        self.assertTrue(all(flags[200:]))
        self.assertEqual(d.state(61)["trigger"], w.MOVE_ON)

    def test_a_learned_room_stays_quiet(self):
        d = w.MotionDetector()
        feed(d, 61, 50, 0.0)
        self.assertLess(np.mean(feed(d, 300, 50, 0.0, start=61, seed=2)), 0.01)

    def test_too_few_packets_make_no_claim(self):
        d = w.MotionDetector()
        self.assertFalse(any(feed(d, 30, 5, 0.4)))
        self.assertIsNone(d.state(29.8)["movement"])


class ParsingTests(unittest.TestCase):
    def test_esp_csi_line(self):
        values = ",".join(str(v) for v in [3, 4] * 26 + [0, 0] * 6)
        line = ('CSI_DATA,12,aa:bb:cc:dd:ee:ff,-47,11,1,7,1,1,1,0,0,0,0,-95,0,6,0,123456,0,92,0,128,1,'
                f'"[{values}]"\r\n')
        amps, rssi = w.parse_esp32_line(line)
        self.assertEqual(len(amps), 32)
        self.assertTrue(np.allclose(amps[:26], 5))
        self.assertTrue(np.allclose(amps[26:], 0))
        self.assertEqual(rssi, -47)

    def test_esp32_csi_tool_line(self):
        values = " ".join(str(v) for v in [-6, 8] * 64)
        line = f"noise before CSI_DATA,AP,3C:71:BF:6D:2A:78,-63,0,0,0,0,0,0,0,0,0,0,-92,0,1,0,0,0,128,[{values} ]"
        amps, rssi = w.parse_esp32_line(line)
        self.assertEqual(len(amps), 64)
        self.assertTrue(np.allclose(amps, 10))
        self.assertEqual(rssi, -63)

    def test_bad_lines(self):
        for line in ("", "hello", "CSI_DATA,1,2,3", "CSI_DATA,a,b,-40,[1 2 3]", "CSI_DATA,a,b,-40,[1 x 3 4]",
                     "CSI_DATA,a,b,-40,[400 1 2 3]", None, 42):
            with self.subTest(line=line):
                self.assertIsNone(w.parse_esp32_line(line))

    def test_nexmon_packet(self):
        nfft = 64
        csi = np.zeros((nfft, 2), dtype="<i2")
        csi[:, 0] = np.arange(nfft)          # real part = bin index, imag 0
        header = struct.pack("<HbB6sHHHH", 0x1111, -58, 0x08, b"\x01" * 6, 7, 0, 0x1006, 0x4345)
        self.assertEqual(len(header), w.NEXMON_HEADER)
        amps, rssi = w.parse_nexmon(header + csi.tobytes())
        self.assertEqual(rssi, -58)
        self.assertEqual(len(amps), nfft)
        self.assertTrue(np.allclose(amps, np.fft.fftshift(np.arange(nfft))))
        self.assertIsNone(w.parse_nexmon(b"\x00\x00" + header[2:] + csi.tobytes()))
        self.assertIsNone(w.parse_nexmon(header + b"\x00" * 3))
        with self.assertRaises(ValueError):
            w.parse_nexmon(header + csi.tobytes(), chip="4358")

    def test_proc_wireless(self):
        text = ("Inter-| sta-|   Quality        |   Discarded packets               | Missed | WE\n"
                " face | tus | link level noise |  nwid  crypt   frag  retry   misc | beacon | 22\n"
                "wlp2s0: 0000   54.  -56.  -256        0      0      0      0     12        0\n"
                " wlan1: 0000   40.  200.  -256        0      0      0      0      0        0\n")
        self.assertEqual(w.parse_proc_wireless(text, "wlp2s0"), -56)
        self.assertEqual(w.parse_proc_wireless(text, "wlan1"), -56)   # 200 as an unsigned byte
        self.assertIsNone(w.parse_proc_wireless(text, "eth0"))
        self.assertEqual(w.parse_proc_wireless(text, "auto"), -56)

    def test_specs(self):
        self.assertEqual(w.parse_spec(None).kind, "off")
        s = w.parse_spec("esp32-serial:COM4,baud=115200")
        self.assertEqual((s.kind, s.target, s.options["baud"]), ("esp32-serial", "COM4", "115200"))
        s = w.parse_spec("esp32-udp:5566,from=192.168.1.40")
        self.assertEqual((s.target, s.options["from"]), ("5566", "192.168.1.40"))
        self.assertEqual(w.parse_spec(r"replay:C:\captures\kitchen.csv,loop=1").target, r"C:\captures\kitchen.csv")
        self.assertEqual(w.parse_spec("synthetic,seed=3").options["seed"], "3")
        self.assertEqual(w.parse_spec("rssi").target, "auto")
        for bad in ("camera", "esp32-serial", "esp32-udp:abc", "esp32-udp:70000", "nexmon-udp:5500,chip=4358",
                    "esp32-udp:5566,from=nowhere", "esp32-serial:/dev/ttyUSB0,baud=fast"):
            with self.subTest(spec=bad), self.assertRaises((ValueError, OSError)):
                w.parse_spec(bad)


class DetectorTests(unittest.TestCase):
    def test_walking_and_still_separate(self):
        for hz in (100, 30):
            with self.subTest(hz=hz):
                rows = [r for r in run_room(hz=hz) if settled(r[0])]
                walk = [s for _, walking, s in rows if walking]
                still = [s for _, walking, s in rows if not walking]
                self.assertTrue(all(s["moving"] for s in walk))
                self.assertFalse(any(s["moving"] for s in still))
                self.assertGreater(np.mean([s["motion"] for s in walk]), .8)
                self.assertLess(np.mean([s["motion"] for s in still]), .05)
                self.assertTrue(all(s["state"] == "live" for s in walk + still))

    def test_long_walk_is_not_learned_as_quiet(self):
        class LongWalk(w.SyntheticRoom):
            @staticmethod
            def walking(t):
                return 10 <= t < 100
        rows = run_room(seconds=110, hz=50, room=LongWalk(seed=9, hz=50))
        walk = [s for t, _, s in rows if 13 <= t < 100]
        self.assertTrue(all(s["moving"] for s in walk))
        self.assertGreater(min(s["motion"] for s in walk[-30:]), .8)
        self.assertFalse(any(s["moving"] for t, _, s in rows if t >= 104))

    def test_gain_jumps_alone_are_not_motion(self):
        class StillRoom(w.SyntheticRoom):
            @staticmethod
            def walking(t):
                return False
        room = StillRoom(seed=11)
        d = w.MotionDetector()
        flagged = []
        for k in range(3000):
            t = k / 100
            if k % 50 == 0:                 # a hard gain jump every half second
                room.gain = 1.6 if room.gain < 1.2 else 0.8
            d.push(t, room.frame(t))
            if t > 3:
                flagged.append(d.evaluate(t)["moving"])
        self.assertFalse(any(flagged))

    def test_warmup_stale_and_widths(self):
        d = w.MotionDetector()
        self.assertEqual(d.evaluate(0)["state"], "waiting")
        room = w.SyntheticRoom(seed=2)
        for k in range(150):
            d.push(k / 100, room.frame(k / 100))
        s = d.evaluate(1.49)
        self.assertEqual(s["state"], "calibrating")
        self.assertFalse(s["moving"])
        self.assertFalse(d.push(1.5, np.ones(10)))           # different width
        self.assertFalse(d.push(1.0, room.frame(1.0)))       # time going backwards
        self.assertFalse(d.push(1.6, [np.nan] * 52))
        self.assertEqual(d.dropped, 3)
        s = d.evaluate(3.0)
        self.assertEqual((s["state"], s["motion"], s["moving"]), ("stale", 0, False))
        self.assertEqual(s["subcarriers"], 52)

    def test_single_channel_rssi_style(self):
        d = w.MotionDetector()
        rng = np.random.default_rng(1)
        states = {}
        for k in range(1600):              # 80 s at 20 Hz, 1 dB steps
            t = k / 20
            moving = 40 <= t < 60
            level = -55 + (rng.normal(0, 4) if moving else rng.normal(0, .4))
            d.push(t, [10 ** (round(level) / 20)])
            states[t] = d.evaluate(t)
        self.assertTrue(states[55.0]["moving"])
        self.assertFalse(states[35.0]["moving"])
        self.assertFalse(states[75.0]["moving"])


class SensorTests(unittest.TestCase):
    def test_udp_esp32_end_to_end(self):
        port = free_udp_port()
        sensor = w.WifiSensor(f"esp32-udp:{port},host=127.0.0.1,from=127.0.0.1").start()
        room = w.SyntheticRoom(seed=5)
        try:
            for _ in range(100):
                if sensor.bound:
                    break
                time.sleep(.02)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as tx:
                start = time.monotonic()
                for k in range(300):
                    amps = room.frame(k / 100)
                    iq = np.clip(np.round(amps / 2), -127, 127).astype(int)
                    data = ",".join(f"0,{v}" for v in iq)
                    tx.sendto(f'CSI_DATA,1,aa:bb:cc:dd:ee:ff,-50,11,"[{data}]"\n'.encode(), ("127.0.0.1", port))
                    time.sleep(max(0, start + (k + 1) / 100 - time.monotonic()))
            s = sensor.read()
            self.assertEqual(s["state"], "live", s)
            self.assertEqual(s["subcarriers"], 52)
            self.assertEqual(s["rssi"], -50)
            self.assertGreater(s["rate_hz"], 50)
            self.assertIsNotNone(sensor.level())
        finally:
            sensor.stop()

    def test_udp_ignores_other_senders(self):
        port = free_udp_port()
        sensor = w.WifiSensor(f"esp32-udp:{port},host=127.0.0.1,from=10.9.8.7").start()
        try:
            for _ in range(100):
                if sensor.bound:
                    break
                time.sleep(.02)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as tx:
                for _ in range(30):
                    tx.sendto(b'CSI_DATA,1,x,-50,"[1,2,3,4,5,6]"\n', ("127.0.0.1", port))
            time.sleep(.2)
            self.assertEqual(sensor.read()["state"], "waiting")
            self.assertIsNone(sensor.level())
        finally:
            sensor.stop()

    def test_record_then_replay(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "room.csv")
            sensor = w.WifiSensor("synthetic,seed=4", record=path).start()
            time.sleep(1.2)
            sensor.stop()
            with open(path, encoding="utf-8") as fh:
                rows = fh.read().splitlines()
            self.assertGreater(len(rows), 60)
            self.assertEqual(len(rows[0].split(",")), 53)
            stop = threading.Event()
            frames = list(w.read_replay(path, stop))
            self.assertEqual(len(frames), len(rows))
            self.assertEqual(len(frames[0][1]), 52)
            self.assertGreater(frames[-1][0] - frames[0][0], .9)

    def test_rssi_reader_from_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "wireless")
            with open(path, "w") as fh:
                fh.write("header\nheader\nwlan0: 0000   54.  -61.  -256  0 0 0 0 0 0\n")
            stop = threading.Event()
            frames = w.read_rssi("wlan0", stop, hz=200, path=path)
            first = next(frames)
            stop.set()
            self.assertEqual(first[2], -61)
            self.assertAlmostEqual(first[1][0], 10 ** (-61 / 20))
            with self.assertRaises(RuntimeError):
                next(w.read_rssi("eth9", threading.Event(), path=path))

    def test_windows_adapter_choice_and_reader(self):
        class FakeWlan:
            closed = False
            def __init__(self, levels): self.levels = iter(levels)
            def interfaces(self):
                desc = "Qualcomm FastConnect 6900 Wi-Fi 6E Dual Band Simultaneous (DBS) WiFiCx Network Adapter"
                return [("guid-a", desc, False), ("guid-b", desc, True)]
            def rssi(self, guid):
                assert guid == "guid-b"
                return next(self.levels, None)
            def close(self): FakeWlan.closed = True
        adapters = FakeWlan([]).interfaces()
        self.assertEqual(w.pick_adapter(adapters, "auto")[0], "guid-b")
        self.assertEqual(w.pick_adapter(adapters, "0")[0], "guid-a")
        self.assertEqual(w.pick_adapter(adapters, "fastconnect")[0], "guid-a")
        with self.assertRaises(RuntimeError):
            w.pick_adapter(adapters, "intel")
        with self.assertRaises(RuntimeError):
            w.pick_adapter([], "auto")
        stop = threading.Event()
        frames = []
        with self.assertRaisesRegex(RuntimeError, "stopped reporting"):
            # After the last reading the adapter goes quiet, which is reported.
            for frame in w.read_rssi_windows("auto", stop, hz=1000, wlan=FakeWlan([-48, -49, None, -51])):
                frames.append(frame)
        self.assertEqual([f[2] for f in frames], [-48, -49, -51])
        self.assertTrue(FakeWlan.closed)

    def test_bad_source_reports_error(self):
        sensor = w.WifiSensor("replay:/nonexistent/capture.csv").start()
        sensor.thread.join(2)
        self.assertEqual(sensor.read()["state"], "error")
        self.assertIsNone(sensor.level())
        self.assertEqual(w.WifiSensor("off").status(), dict(source="off", label="off", state="off"))


if __name__ == "__main__":
    unittest.main()
