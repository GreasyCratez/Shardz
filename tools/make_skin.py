"""Shardz skin: the Q-Link panel (vertical columns of four, one cell for every knob, one live picture).
    python tools/make_skin.py             the live skin over the finished plates (seconds)
    python tools/make_skin.py --render    print and 3D plates first (Blender 5.1, minutes); needed after a change to layout.py
panel/Shardz/layout.py = pages, columns, colours; panel/Shardz/art.py = the live picture; panel/kit = shared print, bake and skin.
Writes skins/, docs/skin-preview/ and build/tile_art.png. The Greasy.wtf mark is printed with panel/kit/gc_mark.py."""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

here = Path(__file__).resolve().parent
root, panel = here.parent, here / "panel"
mine = panel / "Shardz"
sys.path.insert(0, str(here))
import spec  # noqa: E402

data = json.loads((root / "build/params.json").read_text(encoding="utf8"))
for p, s in zip(data["params"], spec.PARAMS, strict=True):          # a list of plain numbers reads as whole numbers there
    if s[2] == "choice":
        p["kind"], p["choices"] = "choice", s[6]["choices"]
(mine / "params.json").write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf8", newline="\n")
env = dict(os.environ, STUDY="Shardz", PYTHONUTF8="1", PYTHONDONTWRITEBYTECODE="1", MPC_SDK=os.environ.get("MPC_SDK", str(root.parents[1])))
if "--render" in sys.argv:
    blender = os.environ.get("BLENDER", r"C:\Program Files\Blender Foundation\Blender 5.1\blender.exe")
    subprocess.run([sys.executable, "kit/paint.py"], cwd=panel, env=env, check=True)
    subprocess.run([blender, "-b", "--python-exit-code", "1", "-P", "kit/bake.py", "--", "--all"], cwd=panel, env=env, check=True)
subprocess.run([sys.executable, "kit/skin.py"], cwd=panel, env=env, check=True)
for made, to in (("skins", root / "skins"), ("preview", root / "docs/skin-preview")):
    shutil.rmtree(to, ignore_errors=True)
    shutil.copytree(mine / made, to)
    shutil.rmtree(mine / made)
shutil.copyfile(mine / "tile_art.png", root / "build/tile_art.png")
