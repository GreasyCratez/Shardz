"""Makes the built-in sounds in Content/Samples from nothing but arithmetic (no recordings). python tools/make_content.py
Each is one 4 s bar pair at 120 bpm with an event on every eighth (16 of 0.25 s) or quarter, so equal slicing fits."""
import struct
from pathlib import Path

import numpy as np

SR = 44100
out = Path(__file__).resolve().parents[1] / "Content/Samples"
out.mkdir(parents=True, exist_ok=True)
rng = np.random.default_rng(7)
TOTAL = 4 * SR


def t_of(n):
    return np.arange(n) / SR


def midi(n):
    return 440.0 * 2 ** ((n - 69) / 12)


def place(buf, x, at):
    a = int(at * SR)
    x = x[: max(0, len(buf) - a)]
    buf[a:a + len(x)] += x


def edge(x, a=0.002, r=0.008):
    na, nr = max(1, int(a * SR)), max(1, int(r * SR))
    x[:na] *= np.linspace(0, 1, na)
    x[-nr:] *= np.linspace(1, 0, nr)
    return x


def onepole(x, hz):
    k = 1 - np.exp(-2 * np.pi * hz / SR)
    y, s = np.empty_like(x), 0.0
    for i, v in enumerate(x):
        s += k * (v - s)
        y[i] = s
    return y


def reson(x, f, bw):
    r = np.exp(-np.pi * bw / SR)
    a1, a2 = -2 * r * np.cos(2 * np.pi * f / SR), r * r
    g = (1 - r * r) * np.sin(2 * np.pi * f / SR)
    y = np.empty_like(x)
    y1 = y2 = 0.0
    for i, v in enumerate(x):
        o = g * v - a1 * y1 - a2 * y2
        y[i] = o
        y2, y1 = y1, o
    return y


def saw(f, n, phase=0.0):
    """band-limited saw by summing harmonics"""
    t = t_of(n)
    y = np.zeros(n)
    for h in range(1, int(9000 / f) + 1):
        y += np.sin(2 * np.pi * h * (f * t + phase)) / h
    return y * 0.55


def kick():
    n = int(0.24 * SR)
    t = t_of(n)
    f = 48 + 110 * np.exp(-t * 34)
    return edge(np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 13) + 0.2 * rng.standard_normal(n) * np.exp(-t * 500), 0.001)


def snare():
    n = int(0.23 * SR)
    t = t_of(n)
    noise = rng.standard_normal(n)
    noise = noise - onepole(noise, 1400)
    return edge(0.55 * noise * np.exp(-t * 17) + 0.55 * np.sin(2 * np.pi * 186 * t) * np.exp(-t * 24), 0.001)


def hat(long=False):
    n = int((0.2 if long else 0.08) * SR)
    t = t_of(n)
    noise = rng.standard_normal(n)
    noise = noise - onepole(noise, 7000)
    return edge(0.28 * noise * np.exp(-t * (16 if long else 60)), 0.001)


def breakloop():
    b = np.zeros(TOTAL)
    pattern = ["k", "h", "s", "h", "kh", "k", "s", "o", "k", "h", "s", "hs", "k", "kh", "s", "o"]
    for i, step in enumerate(pattern):
        for c in step:
            x = {"k": kick, "s": snare, "h": hat}[c]() if c != "o" else hat(True)
            place(b, x * (0.6 if c == "s" and i == 11 else 1.0), i * 0.25)
    return b


def vocal():
    b = np.zeros(TOTAL)
    vowels = [(730, 1090, 2440), (270, 2290, 3010), (300, 870, 2240), (530, 1840, 2480), (570, 840, 2410), (660, 1720, 2410),
              (390, 1990, 2550), (440, 1020, 2240)]
    notes = [57, 60, 64, 62, 55, 59, 62, 57]
    for i, (fs, note) in enumerate(zip(vowels, notes)):
        n = int(0.47 * SR)
        t = t_of(n)
        f0 = midi(note) * (1 + 0.008 * np.sin(2 * np.pi * 5.5 * t) * np.clip(t * 5, 0, 1))
        ph = np.cumsum(f0) / SR
        src = sum(np.sin(2 * np.pi * h * ph) / h for h in range(1, 40)) + 0.03 * rng.standard_normal(n)
        y = sum(reson(src, f, bw) * g for f, bw, g in zip(fs, (80, 100, 140), (1.0, 0.6, 0.35)))
        place(b, edge(y / np.abs(y).max() * np.clip(t * 60, 0, 1) * np.exp(-t * 2.2), 0.004, 0.04), i * 0.5)
    return b


def stabs():
    b = np.zeros((TOTAL, 2))
    chords = [(48, 55, 63, 67), (48, 56, 63, 68), (51, 58, 65, 70), (46, 53, 62, 65), (48, 55, 63, 70), (44, 51, 60, 63),
              (41, 53, 60, 68), (43, 55, 62, 71)]
    for i, c in enumerate(chords):
        n = int(0.47 * SR)
        t = t_of(n)
        for side, det in ((0, 0.997), (1, 1.003)):
            y = sum(saw(midi(k) * det, n, rng.random()) for k in c)
            y = onepole(onepole(y, 3200), 4200) * np.exp(-t * 4.5)
            a = int(i * 0.5 * SR)
            b[a:a + n, side] += edge(y, 0.003, 0.03)
    return b


def plucks():
    b = np.zeros(TOTAL)
    notes = [60, 63, 67, 70, 72, 70, 67, 63, 58, 62, 65, 69, 70, 69, 65, 62]
    for i, k in enumerate(notes):
        f = midi(k)
        period = SR / f
        n = int(0.245 * SR)
        N = int(period)
        line = rng.uniform(-1, 1, N)
        line -= line.mean()
        y = np.empty(n)
        for s in range(n):
            y[s] = line[s % N]
            line[s % N] = 0.497 * (line[s % N] + line[(s + 1) % N])
        place(b, edge(onepole(y, 6000), 0.001, 0.02), i * 0.25)
    return b


def bells():
    b = np.zeros(TOTAL)
    for i, k in enumerate([72, 79, 75, 84, 74, 81, 77, 86]):
        n = int(0.49 * SR)
        t = t_of(n)
        f = midi(k)
        y = sum(g * np.sin(2 * np.pi * f * r * t) * np.exp(-t * d) for r, g, d in ((1, 1, 5), (2.76, 0.45, 9), (5.4, 0.2, 16), (0.5, 0.25, 4)))
        place(b, edge(y, 0.002, 0.05), i * 0.5)
    return b


def bass():
    b = np.zeros(TOTAL)
    for i, k in enumerate([36, 36, 39, 41, 43, 41, 39, 34]):
        n = int(0.47 * SR)
        t = t_of(n)
        f = midi(k)
        y = saw(f, n)
        y = onepole(onepole(y, 900), 1600) + 0.7 * np.sin(2 * np.pi * f * t)
        place(b, edge(y * (0.4 + 0.6 * np.exp(-t * 6)), 0.004, 0.04), i * 0.5)
    return b


def air():
    t = t_of(TOTAL)
    b = np.zeros((TOTAL, 2))
    for side in (0, 1):
        for k, g in ((60, 1), (67, 0.7), (72, 0.6), (74, 0.45), (79, 0.3), (86, 0.18), (91, 0.1)):
            f = midi(k) * (1 + (side - 0.5) * 0.003 * rng.random())
            lfo = 0.6 + 0.4 * np.sin(2 * np.pi * (rng.integers(1, 9) * 0.25) * t + rng.random() * 6.28)
            b[:, side] += g * lfo * np.sin(2 * np.pi * f * t + rng.random() * 6.28)
        noise = rng.standard_normal(TOTAL)
        noise = noise - onepole(noise, 5000)
        b[:, side] += 0.12 * noise * (0.5 + 0.5 * np.sin(2 * np.pi * 0.5 * t + side * 2))
        edge(b[:, side], 0.01, 0.01)
    return b


def save(name, x, peak):
    x = np.atleast_2d(x.T).T
    # equal loudness (loudest 400 ms) for every sound, never past the peak given
    e = np.convolve((x ** 2).mean(1), np.ones(17640) / 17640, "valid")
    x = x * min(0.125 / np.sqrt(e.max()), peak / np.abs(x).max())
    data = (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()
    ch = x.shape[1]
    hdr = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, ch, SR, SR * ch * 2, ch * 2, 16)
    (out / (name + " 120bpm.wav")).write_bytes(hdr + b"data" + struct.pack("<I", len(data)) + data)


save("Break Loop", breakloop(), 0.89)
save("Vocal Chop", vocal(), 0.89)
save("Chord Stabs", stabs(), 0.89)
save("Pluck Riff", plucks(), 0.89)
save("Bell Line", bells(), 0.89)
save("Bass Walk", bass(), 0.89)
save("Glass Air", air(), 0.89)
print("7 sounds, %d bytes" % sum(p.stat().st_size for p in out.glob("*.wav")))
