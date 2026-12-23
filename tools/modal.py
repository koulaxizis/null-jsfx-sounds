#!/usr/bin/env python3
"""Modal synthesis of struck household objects, for the kit Found Objects (MIT, our own sounds).

    from modal import strike
    x = strike(spec, vel, rr, seconds)     # float64 frames at 44.1 kHz, shape (n, 2)

tools/curate.py calls it for a recipe pad that has "modal": its spec. Nothing is recorded: every
sound is a sum of decaying sine waves (the object's modes) excited by a short contact pulse, with
filtered noise for the contact itself and, for keys, a matchbox or paper, a rattle of many tiny
clicks. The output depends only on the spec, the velocity, the round robin number and this file,
so a recipe rebuilds the same set on any machine (numpy's PCG64 seeded from them).

A spec (all keys optional but "modes" or "noise" or "rattle"):

    "modes":   [[freq_hz, amp, t60_s], ...]   the object's modes
    "drop":    [semitones, time_s]            every mode starts higher and falls to its pitch
                                              (a box or jug whose skin or air is pressed)
    "noise":   [lo_hz, hi_hz, amp, t60_s]     the contact: band-limited noise
    "rattle":  [count, spread_s, lo_hz, hi_hz, amp, t60_s]   tiny clicks after the hit
    "hits":    [[time_s, gain], ...]          several strikes (spoons, a flam), first at 0
    "contact": contact time in ms at full velocity (default 1.0): a softer hit lasts longer,
               so its high modes sound weaker
    "bright":  how much softer hits lose the high modes (default 1.0)
    "jitter":  round robin spread of the mode frequencies in percent (default 0.6)
    "width":   stereo difference of the two channels (0..1, default 0.3)
"""
import numpy as np

SR = 44100


def _rng(spec, vel, rr, salt):
    # FNV-1a of the spec, velocity and round robin: the same inputs draw the same numbers
    key = repr(sorted(spec.items())) + f"|{vel}|{rr}|{salt}"
    h = 1469598103934665603
    for b in key.encode():
        h = ((h ^ b) * 1099511628211) & 0xFFFFFFFFFFFFFFFF
    return np.random.Generator(np.random.PCG64(h))


def _pulse_gain(f, contact_s):
    """The spectrum of a raised-cosine contact pulse of length contact_s at f, 1 at 0 Hz."""
    x = f * contact_s
    with np.errstate(divide="ignore", invalid="ignore"):
        g = np.sinc(x) / (1.0 - x * x)
    g = np.where(np.abs(np.abs(x) - 1.0) < 1e-9, 0.5, g)
    return np.abs(g)


def _bandnoise(rng, n, lo, hi):
    """White noise of n frames kept between lo and hi Hz (FFT brick wall, smoothed edges)."""
    w = rng.standard_normal(n)
    size = 1 << int(np.ceil(np.log2(max(2, n))))
    s = np.fft.rfft(w, size)
    f = np.fft.rfftfreq(size, 1.0 / SR)
    edge = 0.15
    m = np.clip((f - lo * (1 - edge)) / max(1.0, lo * edge * 2), 0, 1) * np.clip((hi * (1 + edge) - f) / max(1.0, hi * edge * 2), 0, 1)
    y = np.fft.irfft(s * m, size)[:n]
    return y / (np.sqrt(np.mean(y * y)) + 1e-12)


def _channel(spec, v, rng, n, ch_offset):
    t = np.arange(n) / SR
    out = np.zeros(n)
    contact = spec.get("contact", 1.0) * 1e-3 / max(0.15, v) ** 0.5
    bright = spec.get("bright", 1.0)
    jit = spec.get("jitter", 0.6) / 100.0
    drop = spec.get("drop")
    if drop:
        st, tau = drop
        bend = 2.0 ** (st * np.exp(-t / max(1e-4, tau)) / 12.0)
        phase_bend = np.cumsum(bend) / SR
    else:
        phase_bend = t
    for f0, amp, t60 in spec.get("modes", []):
        f = f0 * (1.0 + jit * rng.uniform(-1, 1) + ch_offset * 0.0015 * rng.uniform(0.5, 1.0))
        if f >= 0.45 * SR:
            continue
        a = amp * 10 ** (rng.uniform(-1.5, 1.5) / 20)
        a *= _pulse_gain(f, contact)
        # softer hits: the high modes fall further than the contact pulse alone makes them
        a *= v ** (bright * np.log2(1.0 + f / 600.0) * 0.5)
        t60v = t60 * (0.85 + 0.15 * v)
        env = np.exp(-6.907755 * t / max(1e-3, t60v))
        out += a * env * np.sin(2 * np.pi * f * phase_bend + rng.uniform(0, 2 * np.pi))
    nz = spec.get("noise")
    if nz:
        lo, hi, amp, t60 = nz
        hi_v = lo + (hi - lo) * (0.35 + 0.65 * v)
        env = np.exp(-6.907755 * t / max(1e-3, t60))
        att = np.clip(t / 0.0004, 0, 1)
        out += amp * v ** (0.3 * bright) * _bandnoise(rng, n, lo, hi_v) * env * att
    rt = spec.get("rattle")
    if rt:
        count, spread, lo, hi, amp, t60 = rt
        k = int(round(count * (0.5 + 0.5 * v)))
        for _ in range(k):
            at = abs(rng.normal(0, spread * 0.5)) + rng.uniform(0, spread * 0.5)
            i0 = int(at * SR)
            if i0 >= n:
                continue
            f = np.exp(rng.uniform(np.log(lo), np.log(min(hi, 0.45 * SR))))
            m = min(n - i0, int(t60 * SR * 1.2) + 1)
            tt = np.arange(m) / SR
            g = amp * rng.uniform(0.3, 1.0) * np.exp(-at / max(1e-3, spread * 1.5))
            out[i0:i0 + m] += g * np.exp(-6.907755 * tt / t60) * np.sin(2 * np.pi * f * tt + rng.uniform(0, 2 * np.pi))
    return out


def strike(spec, vel, rr, seconds):
    """One hit of the object at MIDI velocity vel (1..127), round robin rr (1..), seconds long,
    as float64 stereo frames."""
    v = max(1, min(127, int(vel))) / 127.0
    n = int(seconds * SR)
    hits = spec.get("hits", [[0.0, 1.0]])
    width = spec.get("width", 0.3)
    rng = _rng(spec, vel, rr, "obj")
    chans = []
    for c in (-1.0, 1.0):
        crng = np.random.Generator(np.random.PCG64(int(rng.integers(1 << 62)) + (0 if c < 0 else 1)))
        x = np.zeros(n)
        for at, g in hits:
            i0 = int(at * SR)
            if i0 < n:
                x[i0:] += g * _channel(spec, v * min(1.0, g) ** 0.25, crng, n - i0, c * width)
        chans.append(x)
    mid = 0.5 * (chans[0] + chans[1])
    side = 0.5 * (chans[0] - chans[1]) * width
    y = np.column_stack([mid + side, mid - side])
    # level: a harder hit is louder (about 30 dB from velocity 1 to 127)
    return y * v ** 1.6
