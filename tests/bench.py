"""CPU of the 16-voice case, with parts switched off, for one or more libraries.  python tests/bench.py [a.dll b.dll]"""
import sys
import time
from pathlib import Path

root = Path(__file__).resolve().parents[1]
src = (root / "tests/test.py").read_text().split("# ---- files for the tests")[0]
libs = sys.argv[1:] or [str(root / "build/native/shardz.dll")]
base = dict(crush=20, eqlo=3, eqmid=-3, eqhi=3, filt=1, echo=30, verb=30, pitch=7, apan=50)
cases = {"all": {}, "no crush": dict(crush=0), "no EQ": dict(eqlo=0, eqmid=0, eqhi=0, filt=0), "no sends/pan": dict(echo=0, verb=0, apan=0),
         "pitch 0": dict(pitch=0), "idle": None}
for path in libs:
    exec(compile(src.replace('root / "build/native/shardz.dll"', repr(path)), "host", "exec"))
    out = []
    for name, change in cases.items():
        p = Plug(sample="Glass Air", slices=16, playback="Continuous")
        for i in range(1, 17):
            p.set(**{"s%d_%s" % (i, k): v for k, v in dict(base, **(change or {})).items()})
        if change is not None:
            p.midi(*[(0x90, 36 + i, 100) for i in range(16)])
        p.run(0.5)
        best = 1e9
        for _ in range(8):
            t0 = time.perf_counter()
            p.run(1.0)
            best = min(best, time.perf_counter() - t0)
        out.append("%s %.2f%%" % (name, best * 100))
        p.close()
    print(Path(path).name, " | ".join(out))
