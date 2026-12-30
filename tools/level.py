"""Evens the programs' loudness: measures with choice_level and sets each program's Output (tools/gains.json).
    python tools/level.py        (builds the native library first and between rounds)"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sdk = root.parents[1]
TARGET = -16.0
exe = sdk / "briefs/requests-2026-12-25-tools/choice_level.exe"
gains = root / "tools/gains.json"
env = dict(os.environ, MPC_PLUGIN_FOLDER=str(root))
build = [sys.executable, str(sdk / "tools/build.py"), str(root), "--target", "native"]


def make():
    subprocess.run([sys.executable, str(root / "tools/spec.py")], check=True, stdout=subprocess.DEVNULL)
    subprocess.run(build, check=True, stdout=subprocess.DEVNULL)


make()
for rnd in range(4):
    out = subprocess.run([str(exe), str(root / "build/native/shardz.dll"), "programs"], capture_output=True, text=True, env=env).stdout
    rows = re.findall(r"^(.{24}) +(-?[\d.]+) dB +peak ([\d.]+)", out, re.M)
    db = [float(r[1]) for r in rows]
    print("round %d: %d programs, %.1f .. %.1f dB, max peak %.2f" % (rnd, len(db), min(db), max(db), max(float(r[2]) for r in rows)))
    if (max(db) - min(db) < 2.0 and rnd) or rnd == 3:
        print(out)
        break
    old = json.loads(gains.read_text()) if gains.exists() else {}
    for name, d, peak in rows:
        v = old.get(name.strip(), 0.0)
        step = TARGET - float(d)
        step = min(step, 20 * __import__("math").log10(0.89 / max(float(peak), 1e-3)))      # leave headroom
        old[name.strip()] = round(max(-24.0, min(12.0, v + step)), 1)
    gains.write_text(json.dumps(old, indent=1) + "\n")
    make()
