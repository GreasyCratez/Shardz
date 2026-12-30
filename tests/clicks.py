"""Steps every control on a held quiet sine and looks for lone steps.  python tests/clicks.py [library]

Two ways: jumps (there, half way and back), and for the filter, echo time, EQ high, pulse depth, pitch and transpose
a slow turn in 1 % steps every 10 ms. A lone step is a second difference over 6 times the median of the 440 samples
round it and over 0.0006.

Left out by name: Crush. It holds samples and rounds them, so its output is steps by design (standing still too).
Pitch and Transpose: a jumped pitch keeps the read position, so the wave goes on from the same value and only its
slope changes, which a second difference sees as a corner. That is what a pitch jump is. For these two a point is only
a failure if the wave itself jumps: a first difference over 1.1 times the largest one in the 20 ms either side."""
import sys
from pathlib import Path

import numpy as np

root = Path(__file__).resolve().parents[1]
src = (root / "tests/test.py").read_text().split("# ---- load, silence")[0]
if len(sys.argv) > 1:
    src = src.replace('root / "build/native/shardz.dll"', repr(sys.argv[1]))
__file__ = str(root / "tests/test.py")
exec(compile(src, "host", "exec"))

CRUSH = {"e_crush", "s1_crush"}
SLOPE = {"e_pitch", "s1_pitch", "transpose"}
FINE = ["e_filt", "s1_filt", "echo_time", "e_eqhi", "s1_eqhi", "pulse_depth", "e_pitch", "s1_pitch", "transpose"]


def steps(x, slope):
    d = np.abs(np.diff(x, 2))
    win = np.lib.stride_tricks.sliding_window_view(np.pad(d, (220, 219), mode="edge"), 440)
    bad = np.flatnonzero(d > 0.0006)
    out = [(i, d[i] / (np.median(win[i]) + 1e-9), d[i]) for i in bad]
    out = [o for o in out if o[1] > 6]
    if slope:
        v = np.abs(np.diff(x))
        near = int(0.02 * SR)

        def jumps(i):
            here = v[i:i + 2].max()
            left, right = v[max(0, i - near):max(1, i)], v[i + 2:i + 2 + near]
            return here > 1.1 * max(left.max(initial=0), right.max(initial=0))
        out = [o for o in out if jumps(o[0])]
    return out


write_wav(TMP / "quiet.wav", 0.2 * np.sin(2 * np.pi * 437 * np.arange(SR * 2) / SR))
skip = {"sample", "sel", "keep", "audition", "playorig", "randomise", "clearfx", "clearfile", "capture"}
names = [i for i in spec.IDS if i not in skip and not i.startswith(("br", "pick", "t_", "w")) and not (i[0] == "m" and i[1:].isdigit()) or i in ("release", "verb_level", "verb_size", "verb_damp")]
names = [n for n in names if not (n.startswith("s") and n[1:3].isdigit()) and n not in CRUSH]
worst, tried = [], 0


def restart(p):
    p.off(36)
    p.run(0.05)
    p.midi((0xB0, 123, 0))
    p.run(0.3)
    p.on(36)
    p.run(0.4)


def judge(xs, name, wet, how):
    global tried
    tried += 1
    hit = []
    for ch in (0, 1):
        hit += steps(np.concatenate([x[ch] for x in xs]), name in SLOPE)
    if hit:
        i, r, d = max(hit, key=lambda o: o[2])
        worst.append((float(d), name, wet, how, round(float(r)), round(i / SR, 3), len(hit)))


for wet in (False, True):
    p = Plug(sample="My File", keymode="Slice Keys")
    p.file(TMP / "quiet.wav")
    p.set(slices=1, playback="Continuous", attack=5)
    if wet:
        p.set(e_echo=60, e_rev=60)
        p.run(0.3)
    p.on(36)
    p.run(1.0)
    for name in names:
        k = spec.IDS.index(name)
        old = p.a.getParameter(p.e, k)
        xs = [p.run(0.1, stereo=True)]
        for v in (1.0 if old < 0.5 else 0.0, 0.5, old):
            p.a.setParameter(p.e, k, float(v))
            xs.append(p.run(0.25, stereo=True))
        judge(xs, name, wet, "jump")
        restart(p)
    for name in FINE:
        k = spec.IDS.index(name)
        old = p.a.getParameter(p.e, k)
        p.a.setParameter(p.e, k, 0.0)
        p.run(3.0)          # the echo of the note's own start has died away
        xs = [p.run(0.1, stereo=True)]
        for step in list(range(1, 101)) + list(range(99, -1, -1)):
            p.a.setParameter(p.e, k, step / 100.0)
            xs.append(p.run(0.01, stereo=True))
        xs.append(p.run(0.2, stereo=True))
        judge(xs, name, wet, "1% turn")
        p.a.setParameter(p.e, k, old)
        restart(p)
    p.close()
print(tried, "control cases,", len(worst), "with a lone step")
for w in sorted(worst, reverse=True):
    print("  step %.4f  %-11s wet=%-5s %-7s x%d  at %.3f s  (%d points)" % w)
