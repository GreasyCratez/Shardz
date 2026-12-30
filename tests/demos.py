"""Renders drums, an 808, chords, bass and a drone to build/demos/ and a spectrogram sheet.  python tests/demos.py"""
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

root = Path(__file__).resolve().parents[1]
src = (root / "tests/test.py").read_text().split("# ---- files for the tests")[0]
exec(compile(src, "host", "exec"))
out = root / "build/demos"
out.mkdir(parents=True, exist_ok=True)
t = np.arange(int(SR * 0.5)) / SR
hits = [0.8 * np.sin(2 * np.pi * np.cumsum(f * (1 + 1.5 * np.exp(-t * 40))) / SR) * np.exp(-t * 5) * np.minimum(1, t * 900) * np.minimum(1, (0.5 - t) * 100)
        for f in (43.65, 55.0, 65.4, 49.0)]
write_wav(TMP / "808.wav", np.concatenate(hits))


def seq(p, notes, step, length):
    xs = []
    for n in notes:
        ns = n if isinstance(n, (tuple, list)) else (n,)
        p.midi(*[(0x90, k, 100) for k in ns])
        xs.append(p.run(step * length, stereo=True))
        p.midi(*[(0x80, k, 0) for k in ns])
        xs.append(p.run(step * (1 - length), stereo=True))
    xs.append(p.run(1.5, stereo=True))
    return np.stack([np.concatenate([x[0] for x in xs]), np.concatenate([x[1] for x in xs])], 1)


def prog(name):
    p = Plug()
    p.d(2, value=[n for n, _ in spec.PROGRAMS].index(name))
    p.run(0.1)
    return p


demos = {}
demos["drums"] = seq(prog("Init"), [36, 37, 38, 39, 40, 41, 42, 43] * 2, 0.25, 0.9)
demos["drums_fx"] = seq(prog("Crushed Kit"), [36, 40, 38, 42, 36, 36, 38, 43], 0.25, 0.9)
p = Plug(sample="My File", slices=4)
p.file(TMP / "808.wav")
demos["808"] = seq(p, [36, 37, 38, 39], 0.5, 0.95)
demos["chord"] = seq(prog("Stab Pads"), [36, 38, 41, 43], 0.5, 0.95)
demos["bass"] = seq(prog("Bass Pads"), [36, 36, 38, 39, 40, 41, 42, 43], 0.5, 0.9)
demos["evolving"] = seq(prog("Evolving Chords"), [(36,), (39,)], 4.0, 0.9)
demos["voice_keys"] = seq(prog("Voice Melody"), [60, 63, 67, 72, 48], 0.5, 0.9)
sheet = Image.new("RGB", (1200, 180 * len(demos)))
for row, (name, x) in enumerate(demos.items()):
    write_wav(out / (name + ".wav"), x)
    m = x.mean(1)
    n = 2048
    win = np.hanning(n)
    frames = np.array([np.abs(np.fft.rfft(m[i:i + n] * win)) / (n / 4) for i in range(0, len(m) - n, 512)])
    f = np.fft.rfftfreq(n, 1 / SR)
    rows = np.clip(np.searchsorted(f, np.geomspace(30, 20000, 180)), 0, len(f) - 1)
    img = np.clip((20 * np.log10(frames[:, rows] + 1e-9) + 90) / 90, 0, 1).T[::-1]
    pic = Image.fromarray((np.stack([img ** 1.5, img, np.sqrt(img)], 2) * 255).astype(np.uint8)).resize((1200, 180))
    ImageDraw.Draw(pic).text((6, 4), name, fill=(255, 255, 255))
    sheet.paste(pic, (0, row * 180))
    spec_ = np.abs(np.fft.rfft(m)) ** 2
    fr = np.fft.rfftfreq(len(m), 1 / SR)
    band = lambda a, b: 10 * np.log10(spec_[(fr >= a) & (fr < b)].sum() / spec_.sum() + 1e-12)
    print("%-10s peak %.2f  rms %6.1f dB  <120 %5.1f  120-2k %5.1f  2k-8k %5.1f  >8k %5.1f  L/R diff %5.1f dB  largest step %.2f"
          % (name, np.abs(x).max(), rms(m), band(0, 120), band(120, 2000), band(2000, 8000), band(8000, 30000),
             rms(x[:, 0] - x[:, 1]) - rms(m), np.abs(np.diff(x, axis=0)).max()))
sheet.save(out / "spectrograms.png")
