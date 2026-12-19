"""Synthetic envelopes at 30 Hz for calibrating and benchmarking Signal Room.

None of these are recordings. They stand in for the kinds of level traces Signal Room
compares: a camera-difference or mic-energy envelope (white noise, AR(1) of several
persistences, slow rhythms), the Wi-Fi motion level (a 0.6 s spread smoothed over 0.1 s,
so it moves slowly and rests at zero when the room is still) and laptop signal strength
(one number held between driver updates, in whole steps).
"""
import numpy as np

HZ = 30


def ar1(phi, n, rng, burn=400):
    e = rng.normal(size=n + burn)
    x = np.empty(n + burn)
    x[0] = e[0]
    for i in range(1, n + burn):
        x[i] = phi * x[i - 1] + e[i]
    return x[burn:]


def rhythm(n, rng, lo=.15, hi=1.2):
    t = np.arange(n) / HZ
    f = rng.uniform(lo, hi, 2)
    ph = rng.uniform(0, 2 * np.pi, 2)
    return (np.sin(2 * np.pi * f[0] * t + ph[0]) + .5 * np.sin(2 * np.pi * f[1] * t + ph[1])
            + rng.uniform(.1, .6) * rng.normal(size=n))


def wifi_level(n, rng, burn=60):
    """Bursts of movement through a 0.6 s spread and 0.1 s smoothing, clipped at the floor."""
    on = np.repeat(rng.random((n + burn) // 15 + 2) < rng.uniform(.3, .8), 15)[:n + burn]
    raw = np.abs(rng.normal(size=n + burn)) * (.2 + on)
    lvl = np.convolve(raw, np.ones(18) / 18, mode="same")
    lvl = np.convolve(lvl, np.ones(3) / 3, mode="same")
    lvl = np.clip(lvl - np.quantile(lvl, rng.uniform(.1, .4)), 0, None)
    return lvl[burn:] + 1e-3 * rng.normal(size=n)


def rssi_steps(n, rng):
    """A slowly wandering level, read every 0.2-1 s and held, in whole steps."""
    hold = int(rng.integers(6, 31))
    walk = ar1(rng.uniform(.9, .99), n // hold + 2, rng)
    steps = np.round(walk * rng.uniform(.6, 1.5))
    return np.repeat(steps, hold)[:n] + 1e-3 * rng.normal(size=n)


def pink(n, rng):
    """1/f noise: outside the families the chance table was built from."""
    spec = np.fft.rfft(rng.normal(size=2 * n))
    f = np.fft.rfftfreq(2 * n)
    f[0] = f[1]
    return np.fft.irfft(spec / np.sqrt(f), 2 * n)[:n]


def taps(n, rng):
    """Sparse irregular taps with a fast decay, like a hand tapping near the mic."""
    x = (rng.random(n) < rng.uniform(.03, .1)) * rng.uniform(.5, 1.5, n)
    return np.convolve(x, np.exp(-np.arange(8) / 2.5))[:n] + .05 * rng.normal(size=n)


CALIBRATION_FAMILIES = ("white", "ar1", "rhythm", "ar1+rhythm", "wifi", "rssi")


def draw(rng, n, family=None):
    family = family or CALIBRATION_FAMILIES[rng.integers(len(CALIBRATION_FAMILIES))]
    if family == "white":
        return rng.normal(size=n)
    if family == "ar1":
        return ar1(rng.uniform(0, .985), n, rng)
    if family == "rhythm":
        return rhythm(n, rng)
    if family == "ar1+rhythm":
        return ar1(rng.uniform(.8, .99), n, rng) + rng.uniform(.2, 1) * rhythm(n, rng)
    if family == "wifi":
        return wifi_level(n, rng)
    if family == "rssi":
        return rssi_steps(n, rng)
    raise ValueError(family)
