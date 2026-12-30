"""Renders every program and a 16-voice case with two libraries and prints the difference.
    python tests/compare.py before.dll after.dll"""
import sys
from pathlib import Path

import numpy as np

root = Path(__file__).resolve().parents[1]
__file__ = str(root / "tests/test.py")
src = Path(__file__).read_text().split("# ---- files for the tests")[0]


def renders(path):
    env = {"__file__": __file__, "__name__": "host"}
    exec(compile(src.replace('root / "build/native/shardz.dll"', repr(path)), "host", "exec"), env)
    Plug, spec = env["Plug"], env["spec"]
    out = {}
    for k, (name, _) in enumerate(spec.PROGRAMS):
        p = Plug(quiet=False)
        p.d(2, value=k)          # picked before the first block, so nothing is gliding
        xs = []
        for notes in ((36,), (38, 41), (60,), (39, 43, 46)):
            p.midi(*[(0x90, n, 100) for n in notes])
            xs.append(p.run(1.0, stereo=True))
            p.midi(*[(0x80, n, 0) for n in notes])
            xs.append(p.run(0.3, stereo=True))
        xs.append(p.run(2.0, stereo=True))
        p.close()
        out[name] = np.array([np.concatenate([x[c] for x in xs]) for c in (0, 1)])
    p = Plug(quiet=False, sample="Glass Air", slices=16, playback="Continuous")
    for i in range(1, 17):
        p.set(**{"s%d_%s" % (i, k): v for k, v in dict(crush=20, eqlo=3, eqmid=-3, eqhi=3, filt=1, echo=30, verb=30, pitch=7, apan=50).items()})
    p.midi(*[(0x90, 36 + i, 100) for i in range(16)])
    out["16 voices, every effect"] = np.array(p.run(6.0, stereo=True))
    p.close()
    return out


a, b = renders(sys.argv[1]), renders(sys.argv[2])
rows = []
for name in a:
    peak = np.abs(a[name]).max()
    d = np.abs(a[name] - b[name]).max()
    rows.append((20 * np.log10(d / peak + 1e-12), name, d, peak))
rows.sort(reverse=True)
for r in rows[:6]:
    print("  %-26s largest difference %.2e of peak %.2f = %.0f dB" % (r[1], r[2], r[3], r[0]))
print("%d renders, worst difference %.0f dB below the peak, %d bit-exact" % (len(rows), rows[0][0], sum(r[2] == 0 for r in rows)))
