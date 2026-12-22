"""Wi-Fi motion sensing for Signal Room: movement from your own radio channel, no camera.

People moving in a room change how Wi-Fi bounces between a transmitter and a
receiver. Radios that expose channel state information (CSI) report the
amplitude of every subcarrier for every packet, so a still room gives a steady
pattern and a moving body makes it fluctuate. This module reads those reports
from hardware on your own network, turns them into a 0..1 motion level at the
instrument's 30 Hz, and keeps a hysteresis "motion / still" flag.

Sources (pass one spec string, for example with SIGNAL_WIFI):

  esp32-serial:/dev/ttyUSB0[,baud=921600]   ESP32 running Espressif esp-csi or
                                            ESP32-CSI-Tool, printing CSI_DATA lines
  esp32-udp:5566[,from=192.168.1.40]        the same CSI_DATA lines sent over UDP
  nexmon-udp:5500[,from=...][,chip=43455c0] Nexmon CSI frames (Raspberry Pi 3B+/4)
  rssi[:auto|wlan0|<adapter name>]          signal strength only (low fidelity), on
                                            Linux (/proc/net/wireless) or Windows
                                            (Native Wifi API, any adapter)
  replay:capture.csv[,loop=1]               a recording made with --record, or any
                                            "t,amp1,amp2,..." CSV (e.g. Intel 5300
                                            logs exported with csiread)
  synthetic[,seed=7]                        a simulated room for trying it out
  off

Only numpy is needed, plus pyserial for esp32-serial. Nothing is saved unless
you run this file with --record. Run `python wifi_motion.py SPEC` to watch the
meter without the rest of Signal Room.

Method. Each frame is divided by its own mean amplitude, which cancels the
automatic gain control jumps that cheap radios make. Over a short window, the
spread of each subcarrier through time (its coefficient of variation) is
averaged across subcarriers; that is the raw motion energy. (The window is
0.6 s, so the level runs about DELAY_S behind the movement; Signal Room shifts
the mic by the same amount before comparing them.) A noise floor
follows the quiet level (it falls quickly and rises slowly), and the motion
level is how far the energy sits above that floor. The lag-1 autocorrelation of
the subcarrier amplitudes, the statistic used by WiDetect (Zhang et al., IEEE
JSAC 2019), is reported too: noise alone leaves it near 0, while a moving body
makes successive packets alike and pushes it up. When the packet rate is high
enough for it to mean something, it also has to agree before the flag says motion.
"""
from __future__ import annotations

import argparse
import csv
import math
import os
import re
import socket
import struct
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Iterator, Optional

import numpy as np

WINDOW_S = 0.6          # motion energy window
SMOOTH_S = 0.1          # smoothing of the motion level
DELAY_S = WINDOW_S / 2 + SMOOTH_S   # roughly how late the level is behind the movement
KEEP_S = 3.0            # frames kept in memory
STALE_S = 1.0           # no frame for this long -> stale
WARMUP_S = 2.0          # floor settles during the first seconds
MAX_SUB = 512           # widest frame accepted (ESP32 HT40 LLTF+HT-LTF+STBC is 192 pairs)
ACF_RATE_HZ = 40.0      # below this the autocorrelation gate is not used
ON_LEVEL, OFF_LEVEL, OFF_HOLD_S = 0.35, 0.20, 1.5
ACF_MIN = 0.25
FLOOR_Q = 0.2           # the floor tracks this quantile of the quiet energy
FLOOR_RATE = 0.5        # log units per second (x6 while warming up)
FLOOR_HOLD_S = 120.0    # motion longer than this starts to count as the new normal
# The motion flag, for radios with many subcarriers. Settings come from recordings
# listed in bench/RESULTS.md and were fixed before the final test there.
MOVE_WINDOW_S = 1.0     # window for one noise-corrected movement reading
MOVE_AVERAGE_S = 3.0    # readings are averaged this long: walking lasts, noise cancels
MOVE_ON = 0.14          # trigger until the room is learned, and the highest it can be
MOVE_LEAST = 0.04       # the lowest it can be
MOVE_OFF_RATIO = math.sqrt(0.5)     # the flag goes off below half the trigger's power
QUIET_S, QUIET_SD = 60.0, 4.0       # learn the first minute: its average plus this many SDs
STRONG = 4.0            # total energy this many floors up is movement even if packets are too
                        # far apart to look alike (fast walking at 20-30 packets/s)
MIN_FLOOR = 0.002       # coefficient of variation; 0.05 for one channel (RSSI's 1 dB steps)

NEXMON_MAGIC = 0x1111
NEXMON_HEADER = 18


# ---------------------------------------------------------------- parsing ----

_ARRAY = re.compile(r"\[([^\[\]]*)\]")


def parse_esp32_line(line: str) -> Optional[tuple[np.ndarray, Optional[float]]]:
    """Parse one CSI_DATA line into (subcarrier amplitudes, rssi).

    Both common firmwares print CSI_DATA,<fields>,[<int8 values>]: Espressif's
    esp-csi separates the values with commas inside quotes, ESP32-CSI-Tool with
    spaces. Values come in (imaginary, real) pairs; the amplitude does not
    depend on the order. The fourth field is the RSSI in both.
    """
    if not isinstance(line, str) or "CSI_DATA" not in line:
        return None
    line = line[line.index("CSI_DATA"):].strip()
    found = _ARRAY.findall(line)
    if not found:
        return None
    try:
        raw = [int(v) for v in re.split(r"[\s,]+", found[-1].strip()) if v]
    except ValueError:
        return None
    if len(raw) < 4 or len(raw) % 2 or len(raw) > 2 * MAX_SUB:
        return None
    pairs = np.asarray(raw, dtype=float).reshape(-1, 2)
    if np.abs(pairs).max() > 128:
        return None
    amps = np.hypot(pairs[:, 0], pairs[:, 1])
    rssi = None
    fields = line.split(",")
    if len(fields) > 3:
        try:
            value = float(fields[3])
            if -120 <= value <= 0:
                rssi = value
        except ValueError:
            pass
    return amps, rssi


def parse_nexmon(payload: bytes, chip: str = "43455c0") -> Optional[tuple[np.ndarray, Optional[float]]]:
    """Decode one nexmon_csi UDP payload into (subcarrier amplitudes, rssi).

    Layout from the nexmon_csi README: magic 0x1111 (2 bytes), RSSI (int8),
    frame control (1), source MAC (6), sequence (2), core and spatial stream
    (2), chanspec (2), chip version (2), then nfft complex values. Only the
    int16 real/imaginary layout of the bcm43455c0 (Raspberry Pi 3B+ and 4) is
    decoded here; the bcm4339 and bcm4358 use a packed float format.
    """
    if chip != "43455c0":
        raise ValueError("only chip=43455c0 (Raspberry Pi 3B+/4) is decoded")
    if len(payload) < NEXMON_HEADER + 16 or (len(payload) - NEXMON_HEADER) % 4:
        return None
    magic, rssi = struct.unpack_from("<Hb", payload, 0)
    if magic != NEXMON_MAGIC:
        return None
    values = np.frombuffer(payload, dtype="<i2", offset=NEXMON_HEADER).astype(float).reshape(-1, 2)
    if len(values) > MAX_SUB:
        return None
    amps = np.hypot(values[:, 0], values[:, 1])
    # Nexmon orders bins 0..N-1 with negative frequencies in the upper half.
    amps = np.fft.fftshift(amps)
    return amps, (float(rssi) if -120 <= rssi <= 0 else None)


def parse_proc_wireless(text: str, iface: str) -> Optional[float]:
    """Signal level (dBm) for iface ("auto" = the first listed) from the
    contents of /proc/net/wireless."""
    for row in text.splitlines():
        if ":" not in row:
            continue
        name, rest = row.split(":", 1)
        if iface != "auto" and name.strip() != iface:
            continue
        if iface == "auto" and not rest.split()[:1]:
            continue
        parts = rest.split()
        if len(parts) < 3:
            return None
        try:
            level = float(parts[2].rstrip("."))
        except ValueError:
            return None
        if level > 0:           # some drivers report an unsigned byte
            level -= 256
        return level if -120 <= level < 0 else None
    return None


# ---------------------------------------------------------------- detector ---

class MotionDetector:
    """Turns timestamped amplitude frames into a motion level and a motion flag."""

    def __init__(self, sensitivity: float = 3.0, quiet_s: float = QUIET_S):
        self.quiet_s = float(quiet_s)          # learn the room for this long
        self.sensitivity = float(sensitivity)  # energy this many floors above the floor -> 1.0
        self.frames: deque = deque()
        self.width: Optional[int] = None
        self.floor: Optional[float] = None
        self.first_t: Optional[float] = None
        self.last_t: Optional[float] = None
        self.level = 0.0
        self.moving = False
        self.moving_since: Optional[float] = None
        self.below_since: Optional[float] = None
        self.rssi: Optional[float] = None
        self.dropped = 0
        self._last_eval: Optional[float] = None
        self.trigger = MOVE_ON      # movement that counts as motion in this room
        self.learned = False        # True once the first minute has set the trigger
        self._readings: deque = deque()     # (time, movement power) over MOVE_AVERAGE_S
        self._quiet: list = []
        self.usual = 0.0            # movement that has gone on so long it is the new normal
        self._view = dict(energy=None, acf=None, rate_hz=0.0, raw_level=0.0, movement=None)

    def reset(self) -> None:
        self.__init__(self.sensitivity, self.quiet_s)

    def push(self, t: float, amps, rssi: Optional[float] = None) -> bool:
        amps = np.asarray(amps, dtype=float).ravel()
        if amps.size == 0 or amps.size > MAX_SUB or not np.all(np.isfinite(amps)):
            self.dropped += 1
            return False
        if self.width is None:
            self.width = amps.size
        elif amps.size != self.width:
            # A different packet format (bandwidth, STBC) is a different
            # channel description; keep the one we started with.
            self.dropped += 1
            return False
        if self.last_t is not None and t <= self.last_t:
            self.dropped += 1
            return False
        if self.last_t is not None and t - self.last_t > STALE_S:
            self.frames.clear()
        self.frames.append((t, amps))
        if self.first_t is None:
            self.first_t = t
        self.last_t = t
        if rssi is not None:
            self.rssi = rssi
        while self.frames and self.frames[0][0] < t - KEEP_S:
            self.frames.popleft()
        return True

    def _measure(self, now: float) -> tuple[Optional[float], Optional[float], float]:
        recent = [(t, a) for t, a in self.frames if t >= now - WINDOW_S]
        if len(recent) < 8:
            return None, None, 0.0
        span = recent[-1][0] - recent[0][0]
        rate = (len(recent) - 1) / span if span > 0 else 0.0
        x = np.stack([a for _, a in recent])
        if x.shape[1] > 1:
            # Drop guard, null and DC bins: they carry no signal.
            med = np.median(x, axis=0)
            x = x[:, med > 0.05 * max(float(np.median(med)), 1e-9)]
            if x.shape[1] == 0:
                return None, None, rate
            # Cancel automatic gain jumps frame by frame.
            x = x / np.maximum(x.mean(axis=1, keepdims=True), 1e-9)
        mean = x.mean(axis=0)
        centred = x - mean
        std = centred.std(axis=0)
        energy = float(np.mean(std / np.maximum(np.abs(mean), 1e-9)))
        power = (centred ** 2).sum(axis=0)
        live = power > 1e-12
        acf = None
        if live.any():
            acf = float(np.mean((centred[1:, live] * centred[:-1, live]).sum(axis=0) / power[live]))
        return energy, acf, rate

    def _movement(self, now: float) -> Optional[float]:
        """Power of the slow, sustained part of the channel's variation.

        Packet noise is unrelated from one frame to the next, so it averages out
        of the lag-1 autocovariance; a moving body changes successive frames
        alike and stays in. It can be slightly negative in a still room, which
        is what lets noise cancel when readings are averaged. None means too few
        frames, or a single channel.
        """
        x = [a for t, a in self.frames if t > now - MOVE_WINDOW_S]
        if len(x) < 8 or (self.width or 0) < 2:
            return None
        x = np.stack(x)
        med = np.median(x, axis=0)
        x = x[:, med > 0.05 * max(float(np.median(med)), 1e-9)]
        if x.shape[1] == 0:
            return None
        x = x / np.maximum(x.mean(axis=1, keepdims=True), 1e-9)
        mean = x.mean(axis=0)
        c = (x - mean) / np.maximum(mean, 1e-9)
        return float(np.mean((c[1:] * c[:-1]).sum(axis=0))) / (len(c) - 1)

    def _flag_movement(self, now: float, dt: float) -> None:
        """Set the motion flag from the noise-corrected measure."""
        reading = self._movement(now)
        if reading is None:
            self._readings.clear()
            self._view["movement"] = None
            self.moving, self.moving_since = False, None
            return
        self._readings.append((now, reading))
        while self._readings[0][0] <= now - MOVE_AVERAGE_S:
            self._readings.popleft()
        power = sum(v for _, v in self._readings) / len(self._readings)
        m = math.sqrt(max(power, 0.0))
        self._view["movement"] = m
        self._learn(now, power)
        # Movement lasting minutes (a fan) becomes the usual state of the room.
        # The usual level drops at once when the room gets quieter.
        if m < self.usual:
            self.usual = m
        elif self.moving and now - (self.moving_since or now) >= FLOOR_HOLD_S:
            self.usual += (m - self.usual) * min(1.0, dt / 10.0)
        extra = 2.0 * self.usual if self.usual > self.trigger * MOVE_OFF_RATIO / 2 else 0.0
        energy = self._view["energy"]
        strong = energy is not None and self.floor is not None and energy >= STRONG * self.floor
        if not self.moving:
            if (m >= max(self.trigger, extra) or strong) and not self.warming(now):
                self.moving, self.moving_since = True, now
        elif m < MOVE_OFF_RATIO * max(self.trigger, extra) and not strong:
            self.moving, self.moving_since = False, None

    def _learn(self, now: float, power: float) -> None:
        """Set the trigger from the first minute, which should be a quiet one.

        Movement during that minute spreads the readings and pushes the trigger
        up to MOVE_ON, so a room learned badly is no worse than one not learned.
        """
        if self.learned:
            return
        if now - self.first_t <= self.quiet_s:
            if now - self.first_t >= MOVE_WINDOW_S + MOVE_AVERAGE_S:
                self._quiet.append(power)
        elif len(self._quiet) >= 100:
            level = float(np.mean(self._quiet) + QUIET_SD * np.std(self._quiet))
            self.trigger = math.sqrt(min(max(level, MOVE_LEAST ** 2), MOVE_ON ** 2))
            self.learned, self._quiet = True, []

    def evaluate(self, now: float) -> dict:
        """Update and return the state at time now (seconds, same clock as push)."""
        if self.last_t is None:
            return self.state(now)
        if self._last_eval is not None and now <= self._last_eval:
            return self.state(now)
        dt = 0.0 if self._last_eval is None else min(now - self._last_eval, 1.0)
        self._last_eval = now
        if now - self.last_t > STALE_S:
            self.level, self.moving, self.below_since = 0.0, False, None
            self._view.update(energy=None, acf=None, rate_hz=0.0, raw_level=0.0, movement=None)
            return self.state(now)
        energy, acf, rate = self._measure(now)
        self._view.update(energy=energy, acf=acf, rate_hz=rate)
        many = (self.width or 0) > 1
        if many:
            self._flag_movement(now, dt)
        if energy is None:
            return self.state(now)
        least = MIN_FLOOR if (self.width or 0) > 1 else 0.05
        if self.floor is None:
            self.floor = max(energy, least)
        else:
            # Track a low quantile of the energy in log units: step down
            # (1 - q) and up q, scaled by the rate, so the floor settles where
            # a fraction q of quiet readings fall below it. While someone is
            # moving it does not rise at all, unless the "motion" has lasted
            # minutes (a fan switched on is the new quiet room).
            rate = FLOOR_RATE * (6 if self.warming(now) else 1) * dt
            if energy < self.floor:
                step = -(1 - FLOOR_Q) * rate
            elif self.moving and now - (self.moving_since or now) < FLOOR_HOLD_S:
                step = 0.0
            else:
                step = FLOOR_Q * rate
            target = math.log(max(energy, least))
            current = math.log(self.floor)
            current = max(current + step, target) if step < 0 else min(current + step, target) if step > 0 else current
            self.floor = max(math.exp(current), least)
        raw = float(np.clip((energy / self.floor - 1.0) / self.sensitivity, 0.0, 1.0))
        self._view["raw_level"] = raw
        self.level += min(1.0, dt / SMOOTH_S) * (raw - self.level)
        if many:
            return self.state(now)
        # One number per packet (signal strength only) keeps the floor-based rule.
        acf_ok = acf is None or rate < ACF_RATE_HZ or acf >= ACF_MIN
        if not self.moving:
            if raw >= ON_LEVEL and acf_ok and not self.warming(now):
                self.moving, self.below_since, self.moving_since = True, None, now
        elif raw < OFF_LEVEL or not acf_ok:
            self.below_since = now if self.below_since is None else self.below_since
            if now - self.below_since >= OFF_HOLD_S:
                self.moving, self.below_since, self.moving_since = False, None, None
        else:
            self.below_since = None
        return self.state(now)

    def warming(self, now: float) -> bool:
        return self.first_t is None or now - self.first_t < WARMUP_S

    def state(self, now: float) -> dict:
        if self.last_t is None:
            phase = "waiting"
        elif now - self.last_t > STALE_S:
            phase = "stale"
        elif self.warming(now) or self._view["energy"] is None:
            phase = "calibrating"
        else:
            phase = "live"
        def r(v, n=4):
            return None if v is None else round(float(v), n)
        return dict(state=phase, motion=round(self.level if phase == "live" else 0.0, 4),
                    moving=bool(self.moving and phase == "live"),
                    energy=r(self._view["energy"]), floor=r(self.floor), acf=r(self._view["acf"], 3),
                    movement=r(self._view["movement"]), trigger=r(self.trigger), learned=self.learned, rate_hz=round(self._view["rate_hz"], 1), subcarriers=self.width,
                    rssi=self.rssi, dropped=self.dropped)


# ---------------------------------------------------------------- readers ----
# Each reader is a generator of (timestamp, amplitudes, rssi). Timestamps come
# from time.monotonic() at arrival unless the source carries its own.

Frame = tuple[float, np.ndarray, Optional[float]]


def read_serial(port: str, baud: int, stop: threading.Event) -> Iterator[Frame]:
    try:
        import serial  # pyserial
    except ImportError as exc:
        raise RuntimeError("esp32-serial needs pyserial: pip install pyserial") from exc
    with serial.Serial(port, baudrate=baud, timeout=0.5) as link:
        while not stop.is_set():
            raw = link.readline()
            if not raw:
                continue
            parsed = parse_esp32_line(raw.decode("ascii", "ignore"))
            if parsed:
                yield (time.monotonic(), *parsed)


def read_udp(port: int, parse: Callable[[bytes], list], stop: threading.Event,
             host: str = "0.0.0.0", allow_from: Optional[str] = None,
             ready: Optional[Callable[[tuple], None]] = None) -> Iterator[Frame]:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        sock.settimeout(0.5)
        if ready:
            ready(sock.getsockname())
        while not stop.is_set():
            try:
                payload, (sender, _) = sock.recvfrom(4096)
            except socket.timeout:
                continue
            if allow_from and sender != allow_from:
                continue
            now = time.monotonic()
            for parsed in parse(payload):
                if parsed:
                    yield (now, *parsed)


def esp32_datagram(payload: bytes) -> list:
    return [parse_esp32_line(line) for line in payload.decode("ascii", "ignore").splitlines()]


WLAN_INTF_OPCODE_RSSI = 0x10000102
WLAN_CONNECTED = 1


class WindowsWlan:
    """Minimal Native Wifi API (wlanapi.dll) wrapper: list adapters, read RSSI.

    Works with any Windows Wi-Fi adapter, but gives only the signal strength
    the driver reports (a whole dBm, refreshed as often as the driver likes),
    never channel state information.
    """

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ctypes, self.wintypes = ctypes, wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD),
                        ("Data3", wintypes.WORD), ("Data4", ctypes.c_ubyte * 8)]

        class INFO(ctypes.Structure):
            _fields_ = [("guid", GUID), ("desc", ctypes.c_wchar * 256), ("state", wintypes.DWORD)]

        self.GUID, self.INFO = GUID, INFO
        self.api = ctypes.WinDLL("wlanapi.dll")
        self.handle = wintypes.HANDLE()
        version = wintypes.DWORD()
        code = self.api.WlanOpenHandle(2, None, ctypes.byref(version), ctypes.byref(self.handle))
        if code:
            raise RuntimeError(f"Windows Wi-Fi service unavailable (WlanOpenHandle error {code})")

    def interfaces(self) -> list:
        """[(guid, description, connected)] for every Wi-Fi adapter."""
        ctypes, wintypes = self.ctypes, self.wintypes
        pointer = ctypes.c_void_p()
        code = self.api.WlanEnumInterfaces(self.handle, None, ctypes.byref(pointer))
        if code:
            raise RuntimeError(f"could not list Wi-Fi adapters (error {code})")
        try:
            count = wintypes.DWORD.from_address(pointer.value).value
            first = pointer.value + 8          # after dwNumberOfItems and dwIndex
            out = []
            for i in range(count):
                info = self.INFO.from_address(first + i * ctypes.sizeof(self.INFO))
                out.append((self.GUID.from_buffer_copy(bytes(info.guid)), info.desc,
                            info.state == WLAN_CONNECTED))
            return out
        finally:
            self.api.WlanFreeMemory(pointer)

    def rssi(self, guid) -> Optional[float]:
        ctypes, wintypes = self.ctypes, self.wintypes
        size, data, kind = wintypes.DWORD(), ctypes.c_void_p(), wintypes.DWORD()
        code = self.api.WlanQueryInterface(self.handle, ctypes.byref(guid), WLAN_INTF_OPCODE_RSSI, None,
                                           ctypes.byref(size), ctypes.byref(data), ctypes.byref(kind))
        if code or not data.value:
            return None
        try:
            return float(ctypes.c_long.from_address(data.value).value)
        finally:
            self.api.WlanFreeMemory(data)

    def close(self) -> None:
        self.api.WlanCloseHandle(self.handle, None)


def pick_adapter(adapters: list, target: str):
    """Choose an adapter from WindowsWlan.interfaces(): "auto" is the first
    connected one, a number is its position, other text matches the name."""
    if not adapters:
        raise RuntimeError("no Wi-Fi adapter found")
    if target == "auto":
        chosen = [a for a in adapters if a[2]][:1]
    elif target.isdigit():
        chosen = adapters[int(target):int(target) + 1]
    else:
        chosen = [a for a in adapters if target.lower() in a[1].lower()][:1]
    if not chosen:
        names = "; ".join(f"{i}: {a[1]}{' (connected)' if a[2] else ''}" for i, a in enumerate(adapters))
        raise RuntimeError(f"no connected Wi-Fi adapter matches '{target}'. Adapters: {names}")
    return chosen[0]


def read_rssi_windows(target: str, stop: threading.Event, hz: float = 20.0,
                      wlan=None) -> Iterator[Frame]:
    wlan = wlan or WindowsWlan()
    try:
        guid, _, _ = pick_adapter(wlan.interfaces(), target)
        misses = 0
        while not stop.is_set():
            level = wlan.rssi(guid)
            if level is not None and -120 <= level < 0:
                misses = 0
                yield time.monotonic(), np.array([10 ** (level / 20)]), level
            else:
                misses += 1
                if misses >= 3 * hz:
                    raise RuntimeError("the Wi-Fi adapter stopped reporting signal strength; is it still connected?")
            stop.wait(1 / hz)
    finally:
        wlan.close()


def read_rssi(iface: str, stop: threading.Event, hz: float = 20.0,
              path: str = "/proc/net/wireless") -> Iterator[Frame]:
    if os.name == "nt":
        yield from read_rssi_windows(iface or "auto", stop, hz)
        return
    if not os.path.exists(path):
        raise RuntimeError("rssi works on Linux and Windows; on this system use an ESP32 or Nexmon source")
    last = None
    while not stop.is_set():
        with open(path, encoding="ascii", errors="ignore") as fh:
            level = parse_proc_wireless(fh.read(), iface)
        if level is None and last is None:
            raise RuntimeError(f"no signal level for {iface} in {path}; is it connected?")
        if level is not None:
            last = level
            # Treat the linear power as a single-"subcarrier" amplitude.
            yield time.monotonic(), np.array([10 ** (level / 20)]), level
        stop.wait(1 / hz)


def read_replay(path: str, stop: threading.Event, loop: bool = False,
                rate_hz: float = 100.0) -> Iterator[Frame]:
    """Replay a recording in real time. CSV rows are t,amp1,amp2,...; raw
    CSI_DATA logs carry no clock, so they are paced at rate_hz."""
    while True:
        rows: list = []
        with open(path, encoding="utf-8", errors="ignore") as fh:
            for line in fh:
                if "CSI_DATA" in line:
                    parsed = parse_esp32_line(line)
                    if parsed:
                        rows.append((len(rows) / rate_hz, *parsed))
                    continue
                cells = [c.strip() for c in line.split(",")]
                try:
                    values = [float(c) for c in cells if c]
                except ValueError:
                    continue            # header or comment
                if len(values) >= 2:
                    rows.append((values[0], np.array(values[1:]), None))
        if not rows:
            raise RuntimeError(f"{path} has no CSI rows")
        start, origin = time.monotonic(), rows[0][0]
        for t, amps, rssi in rows:
            wait = start + (t - origin) - time.monotonic()
            if wait > 0 and stop.wait(wait):
                return
            if stop.is_set():
                return
            yield time.monotonic(), amps, rssi
        if not loop:
            return


class SyntheticRoom:
    """A simulated link: fixed multipath, a person who walks some of the time,
    receiver noise and occasional gain jumps. For demos and tests only."""

    def __init__(self, seed: int = 7, n_sub: int = 52, hz: float = 100.0):
        rng = np.random.default_rng(seed)
        self.rng, self.n_sub, self.hz = rng, n_sub, hz
        f = (np.arange(n_sub) - n_sub / 2) * 312.5e3
        self.f = f
        delays = rng.uniform(5e-9, 80e-9, 6)
        gains = rng.uniform(0.2, 1.0, 6) * np.exp(1j * rng.uniform(0, 2 * np.pi, 6))
        self.static = (gains[None, :] * np.exp(-2j * np.pi * f[:, None] * delays[None, :])).sum(axis=1)
        self.gain = 1.0

    @staticmethod
    def walking(t: float) -> bool:
        u = t % 20.0
        return 6.0 <= u < 13.0

    def frame(self, t: float) -> np.ndarray:
        h = self.static.copy()
        if self.walking(t):
            # Body path whose length changes as the person walks (~1 m/s),
            # with a slow sway so its strength changes too.
            length = 3.0 + 0.8 * np.sin(2 * np.pi * 0.11 * t) + 0.25 * np.sin(2 * np.pi * 0.5 * t)
            phase = 2 * np.pi * (2.437e9 + self.f) * length / 3e8
            h = h + (0.35 + 0.1 * np.sin(2 * np.pi * 0.7 * t)) * np.exp(-1j * phase)
        else:
            # Still room: a person breathing or a fan barely moves the channel.
            h = h + 0.004 * np.exp(-1j * 2 * np.pi * 0.25 * t)
        if self.rng.random() < 0.01:
            self.gain = float(self.rng.choice([0.7, 1.0, 1.4]))
        noise = (self.rng.normal(0, 0.012, self.n_sub) + 1j * self.rng.normal(0, 0.012, self.n_sub))
        return np.abs(self.gain * (h + noise)) * 20


def read_synthetic(stop: threading.Event, seed: int = 7, hz: float = 100.0) -> Iterator[Frame]:
    room = SyntheticRoom(seed=seed, hz=hz)
    start = time.monotonic()
    k = 0
    while not stop.is_set():
        t = k / hz
        wait = start + t - time.monotonic()
        if wait > 0 and stop.wait(wait):
            return
        yield time.monotonic(), room.frame(t), -52.0
        k += 1


# ---------------------------------------------------------------- spec -------

KINDS = ("off", "synthetic", "esp32-serial", "esp32-udp", "nexmon-udp", "rssi", "replay")
LABELS = {"synthetic": "simulated room", "esp32-serial": "ESP32 CSI (serial)",
          "esp32-udp": "ESP32 CSI (UDP)", "nexmon-udp": "Nexmon CSI (UDP)",
          "rssi": "signal strength only", "replay": "recording", "off": "off"}


@dataclass
class Spec:
    kind: str
    target: str = ""
    options: dict = field(default_factory=dict)

    @property
    def label(self) -> str:
        return LABELS[self.kind]


def parse_spec(text: Optional[str]) -> Spec:
    text = (text or "off").strip()
    match = re.match(r"([A-Za-z0-9-]+)\s*([:,]?)(.*)$", text, re.S)
    if not match:
        raise ValueError(f"unreadable Wi-Fi source '{text}'")
    kind, sep, rest = match.group(1).lower(), match.group(2), match.group(3)
    if sep == ",":
        rest = "," + rest          # options only, no target
    if kind not in KINDS:
        raise ValueError(f"unknown Wi-Fi source '{kind}'; use one of {', '.join(KINDS)}")
    parts = [p.strip() for p in rest.split(",")] if rest else []
    target, options = "", {}
    for i, part in enumerate(parts):
        if "=" in part and not (i == 0 and kind == "replay"):
            key, _, value = part.partition("=")
            options[key.strip().lower()] = value.strip()
        elif i == 0:
            target = part
        elif part:
            raise ValueError(f"unexpected '{part}' in Wi-Fi source")
    if kind in ("synthetic", "off") and target:
        raise ValueError(f"{kind} takes no target (synthetic takes options, like synthetic,seed=3)")
    if kind == "rssi" and not target:
        target = "auto"
    if kind in ("esp32-serial", "replay") and not target:
        raise ValueError(f"{kind} needs a target, like {kind}:{'/dev/ttyUSB0' if kind == 'esp32-serial' else 'wlan0' if kind == 'rssi' else 'capture.csv'}")
    if kind in ("esp32-udp", "nexmon-udp"):
        if not target.isdigit() or not 0 < int(target) < 65536:
            raise ValueError(f"{kind} needs a UDP port, like {kind}:{5566 if kind == 'esp32-udp' else 5500}")
        if "from" in options:
            socket.inet_aton(options["from"])     # raises OSError on a bad address
    if kind == "nexmon-udp" and options.get("chip", "43455c0") != "43455c0":
        raise ValueError("nexmon-udp decodes only chip=43455c0 (Raspberry Pi 3B+/4) for now")
    if "baud" in options and not options["baud"].isdigit():
        raise ValueError("baud must be a number")
    return Spec(kind, target, options)


def open_reader(spec: Spec, stop: threading.Event, ready=None) -> Iterator[Frame]:
    o = spec.options
    if spec.kind == "synthetic":
        return read_synthetic(stop, seed=int(o.get("seed", 7)))
    if spec.kind == "esp32-serial":
        return read_serial(spec.target, int(o.get("baud", 921600)), stop)
    if spec.kind == "esp32-udp":
        return read_udp(int(spec.target), esp32_datagram, stop, host=o.get("host", "0.0.0.0"),
                        allow_from=o.get("from"), ready=ready)
    if spec.kind == "nexmon-udp":
        chip = o.get("chip", "43455c0")
        return read_udp(int(spec.target), lambda p: [parse_nexmon(p, chip)], stop,
                        host=o.get("host", "0.0.0.0"), allow_from=o.get("from"), ready=ready)
    if spec.kind == "rssi":
        return read_rssi(spec.target, stop)
    if spec.kind == "replay":
        return read_replay(spec.target, stop, loop=o.get("loop", "0") in ("1", "true", "yes"))
    raise ValueError("Wi-Fi sensing is off")


# ---------------------------------------------------------------- sensor -----

class WifiSensor:
    """Runs one reader on a background thread and answers on any thread."""

    def __init__(self, spec, sensitivity: Optional[float] = None, record: Optional[str] = None):
        self.spec = spec if isinstance(spec, Spec) else parse_spec(spec)
        self.detector = MotionDetector(sensitivity or float(self.spec.options.get("sensitivity", 3.0)))
        self.lock = threading.Lock()
        self.stop_event = threading.Event()
        self.thread: Optional[threading.Thread] = None
        self.error: Optional[str] = None
        self.record = record
        self.bound: Optional[tuple] = None

    @property
    def enabled(self) -> bool:
        return self.spec.kind != "off"

    def start(self) -> "WifiSensor":
        if self.enabled and self.thread is None:
            self.thread = threading.Thread(target=self._run, name="wifi-motion", daemon=True)
            self.thread.start()
        return self

    def stop(self, timeout: float = 2.0) -> None:
        self.stop_event.set()
        if self.thread:
            self.thread.join(timeout)

    def _ready(self, address) -> None:
        self.bound = address

    def _run(self) -> None:
        writer = handle = None
        try:
            if self.record:
                handle = open(self.record, "w", newline="", encoding="utf-8")
                writer = csv.writer(handle)
            for t, amps, rssi in open_reader(self.spec, self.stop_event, ready=self._ready):
                with self.lock:
                    ok = self.detector.push(t, amps, rssi)
                if ok and writer:
                    writer.writerow([f"{t:.4f}", *(f"{a:.3f}" for a in amps)])
            if not self.stop_event.is_set() and self.spec.kind != "replay":
                self.error = "the source stopped sending"
        except Exception as exc:  # report, don't crash the instrument
            self.error = str(exc) or exc.__class__.__name__
        finally:
            if handle:
                handle.close()

    def read(self, now: Optional[float] = None) -> dict:
        now = time.monotonic() if now is None else now
        with self.lock:
            out = self.detector.evaluate(now)
        if self.error:
            out = dict(out, state="error")
        return dict(out, source=self.spec.kind, label=self.spec.label, error=self.error)

    def level(self, now: Optional[float] = None) -> Optional[float]:
        """Motion level for Stream A, or None when there is no live reading."""
        s = self.read(now)
        return s["motion"] if s["state"] == "live" else None

    def status(self) -> dict:
        if not self.enabled:
            return dict(source="off", label="off", state="off")
        return self.read()


# ---------------------------------------------------------------- CLI --------

def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Watch the Wi-Fi motion meter on its own.")
    p.add_argument("spec", help="source, e.g. esp32-serial:/dev/ttyUSB0 or synthetic")
    p.add_argument("--record", help="also save amplitudes to this CSV (for replay:...)")
    p.add_argument("--seconds", type=float, default=0, help="stop after this long (0 = until Ctrl+C)")
    args = p.parse_args(argv)
    try:
        sensor = WifiSensor(args.spec, record=args.record).start()
    except (ValueError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print("Keep the room still for the first few seconds while the floor settles. Ctrl+C stops.")
    end = time.monotonic() + args.seconds if args.seconds else math.inf
    try:
        while time.monotonic() < end:
            s = sensor.read()
            if s["state"] == "error":
                print(f"\nerror: {s['error']}", file=sys.stderr)
                return 1
            bar = "#" * int(30 * s["motion"])
            print(f"\r{s['state']:<11} {'MOTION' if s['moving'] else 'still ':<6} |{bar:<30}| "
                  f"{s['motion']:.2f}  {s['rate_hz']:5.1f} pkt/s  acf {s['acf'] if s['acf'] is not None else '-':>6}",
                  end="", flush=True)
            time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        sensor.stop()
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
