"""skin.py - the live skin over the baked plates, and its pictures.   STUDY=Morsez python kit/skin.py
Writes <Plugin>/skins/ (TUI.json, Q-Links.json, PNGs) and <Plugin>/preview/. Nothing outside this folder is touched."""
import json
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sdk = Path(os.getenv("MPC_SDK", HERE.parents[2]))
sys.path.insert(0, str(sdk / "tools"))
import geom as G  # noqa: E402
sys.path.insert(0, str(G.DIR))
import art  # noqa: E402
from gen_ui import (Obj, obj, entry, component_definition as comp, action, knob_filmstrip_data, overlay_component,  # noqa: E402
                    knob_overlay_data, menu_overlay_data, dump_json, hit_button, HIT_IMAGE)
from knob_indent_line import indent_line_strip  # noqa: E402
from paint import key_file  # noqa: E402,F401

T, L = G.L.THEME, G.L
P = json.loads((G.DIR / "params.json").read_text(encoding="utf8"))["params"]
ID = art.index(P)
OUT, PRE = G.DIR / "skins", G.DIR / "preview"
for p in (OUT, PRE):
    p.mkdir(exist_ok=True)
    for old in p.glob("*.*"):
        old.unlink()
PTR = json.loads((G.CHASSIS / "pointer.json").read_text())
BOX, FRAMES = 72, 101


def font(size, kind="bold"):
    return ImageFont.truetype(str(HERE / "fonts" / ("TitilliumWeb-%s.ttf" % kind.capitalize())), int(round(size)))


def handle(i): return "Parameter %d" % i
def rect(*v): return " ".join(str(int(round(x))) for x in v)
def argb(c): return "ff%02x%02x%02x" % tuple(c[:3])


SHOW = {ID[k]: v for k, v in art.SHOW.items()}
def norm(i): return SHOW.get(i, float(P[i]["default"]))


class Kit:
    """what art.live() may use: bg, asset, picture, drag, font"""
    font = staticmethod(font)

    def __init__(self):
        self.assets, self.tabs, self.links, self.touch = {}, [], [], []
        dark = argb((22, 19, 16))
        self.defs = {"knob overlay": overlay_component("KnobOverlay", knob_overlay_data(False), dark),
                     "bipolar overlay": overlay_component("KnobOverlay", knob_overlay_data(True), dark),
                     "menu overlay": overlay_component("MenuOverlay", menu_overlay_data(), dark)}

    def asset(self, name, make):
        if name not in self.assets:
            self.assets[name] = make()
        return name

    def frame(self, file, n, v):
        im = self.assets[file]
        h, f = im.height // n, min(n - 1, max(0, int(round(v * (n - 1)))))
        return im.crop((0, f * h, im.width, (f + 1) * h))

    def picture(self, name, file, n, pid, x, y):
        im, i = self.assets[file], ID[pid]
        self.kids.append(entry(name, "Image", Obj([("version", 2), ("imageType", "FilmStrip"), ("colour", "0"), ("image", file), ("numFrames", n), ("handleName", "Data")]),
                               rect(x, y, im.width, im.height // n), "No", "Show", "Always", remap=[("Data", handle(i))]))
        self.fg.alpha_composite(self.frame(file, n, norm(i)), (int(x), int(y)))

    def acts(self, over):
        return [action("Mouse Down", "Q-Link", "Data", ""), action("Double Click", "Show Overlay", "Data", over), action("Enter Pressed", "Show Overlay", "Data", over)]

    def drag(self, pid, x, y, w, h):
        self.asset("none.png", lambda: Image.new("RGBA", (8, 16)))
        self.defs["drag"] = comp(self.acts("bipolar overlay"), [entry("knob", "Knob", knob_filmstrip_data("none.png", 2, "Horizontal"), rect(0, 0, w, h), "No", "Show", "Always")], "00000000")
        self.place(P[ID[pid]]["name"] + " drag", "drag", ID[pid], x, y, w, h)

    def place(self, name, key, i, x, y, w, h):
        self.kids.append(entry(name, key, obj(("version", 1), ("handleName", "Data")), rect(x, y, w, h), "Yes", "Hide", "Always", remap=[("Data", handle(i))]))
        self.touch.append((self.page.id, name, x, y, w, h, i))

    def text(self, pid, x, y, w, h, size, colour, just="left", sample=None):
        """live text that takes no touch"""
        i = ID[pid]
        key = "text %d %d %d %s %s" % (size, w, h, argb(colour), just)
        if key not in self.defs:
            label = obj(("version", 1), ("textStyle", obj(("version", 1), ("font", obj(("version", 1), ("name", "Titillium Web"), ("style", "SemiBold"), ("height", float(size)))),
                        ("colour", argb(colour)), ("justification", just + " verticallyCentred"), ("case", "Original"))), ("type", "Value"), ("handleName", "Data"))
            self.defs[key] = comp([], [entry("value", "Label", label, rect(0, 0, w, h), "No", "Show", "Always")], "00000000", ignore_mouse=True)
        self.kids.append(entry(pid + " text", key, obj(("version", 1), ("handleName", "Data")), rect(x, y, w, h), "No", "Show", "Always", remap=[("Data", handle(i))]))
        s = P[i]["display"] if sample is None else sample
        ImageDraw.Draw(self.fg).text((x + (w if just == "right" else 0), y + h / 2), s, font=font(size * .72), fill=tuple(colour), anchor="rm" if just == "right" else "lm")

    def hit(self, pid, x, y, w, h):
        """an unseen key over a drawn or live line"""
        self.asset(HIT_IMAGE, lambda: Image.new("RGBA", (8, 8)))
        self.kids.append(hit_button("tap " + pid, 1, 1, rect(x, y, w, h), remap=[("Data", handle(ID[pid]))]))
        self.touch.append((self.page.id, pid, x, y, w, h, ID[pid]))

    def cell(self, c):
        i = ID[c.pid]
        x0, y0, x1, y1 = c.box
        w, h = x1 - x0, y1 - y0
        over = "menu overlay" if c.pid in L.MENU else "bipolar overlay" if c.pid in L.BIPOLAR else "knob overlay"
        col = T["read"].get(c.colour, T["warm"])
        file = self.asset("pointer.png", lambda: indent_line_strip(BOX, FRAMES, (BOX / 2, BOX / 2 + PTR["dy"]), (PTR["rx"], 0), (0, -PTR["ry"]), sweep=G.SWEEP,
                                                                  rho=(.16, .95), width=.19, depth=1.0, paint=T["pointer"]))
        wx0, wy0, wx1, wy1 = c.window
        kx, ky = c.knob
        tw = wx1 - wx0 - 12
        key = "cell %d %d %d %d %s %s" % (w, tw, kx - x0, c.size, argb(col), over)
        if key not in self.defs:
            label = obj(("version", 1), ("textStyle", obj(("version", 1), ("font", obj(("version", 1), ("name", "Titillium Web"), ("style", "SemiBold"), ("height", float(c.size)))),
                        ("colour", argb(col)), ("justification", "left verticallyCentred"), ("case", "Original"))), ("type", "Value"), ("handleName", "Data"))
            self.defs[key] = comp(self.acts(over), [
                entry("focus", "Focus", obj(("version", 1), ("backgroundColour", "10ffffff"), ("outlineColour", argb(T["focus"])), ("backgroundInset", 1.0), ("outlineThickness", 2.0)),
                      rect(0, 0, w, h), "No", "Show", "WhenFocussed"),
                entry("knob", "Knob", knob_filmstrip_data(file, FRAMES), rect(kx - x0 - BOX / 2, ky - y0 - BOX / 2, BOX, BOX), "No", "Show", "Always"),
                entry("value", "Label", label, rect(wx0 - x0 + 9, wy0 - y0, tw, wy1 - wy0), "No", "Show", "Always")], "00000000")
        self.place(P[i]["name"], key, i, x0, y0, w, h)
        self.fg.alpha_composite(self.frame(file, FRAMES, norm(i)), (int(kx - BOX / 2), int(ky - BOX / 2)))
        f = font(c.size * .72)
        widest = max([P[i]["display"]] + P[i]["choices"], key=f.getlength)
        if f.getlength(widest) > tw:
            print("  tight read-out: %s %s '%s' %d > %d" % (self.page.id, c.pid, widest, f.getlength(widest), tw))
        ImageDraw.Draw(self.fg).text((wx0 + 9, (wy0 + wy1) / 2), P[i]["display"] or "-", font=f, fill=col, anchor="lm")

    def key(self, pid, k):
        """the lit key is cut from the second plate, with 4 px of its surroundings; at rest the plate itself shows"""
        i = ID[k.get("pid", pid)]
        nth, of = k.get("of", (1, 1))                   # one of several keys that share a choice
        x0, y0, x1, y1 = k["box"]
        w, h = x1 - x0, y1 - y0
        slug = "%s_%s" % (self.page.id.lower().replace(" ", ""), pid.lower().replace(" ", ""))
        on = self.asset("lit_%s.png" % slug, lambda: self.lit.crop((x0, y0 - 6, x1, y1 - 2)))
        off = self.asset("rest_%s.png" % slug, lambda: self.plate.crop((x0, y0 - 6, x1, y1 - 2)))
        h2 = h + 4
        data = obj(("version", 2), ("onImage", on), ("offImage", off), ("buttonId", nth), ("numButtonsInGroup", of), ("handleName", "Data"), ("gestureBehaviour", "Instant"))
        name = "key " + slug
        self.defs[name] = comp([], [entry("button", "Button", data, rect(0, 0, w, h2), "No", "Show", "Always")], "00000000")
        self.place(P[i]["name"], name, i, x0, y0 - 6, w, h2)
        if (norm(i) >= .5) if of == 1 else round(norm(i) * (of - 1)) == nth:
            self.fg.alpha_composite(self.assets[on], (x0, y0 - 6))

    def build(self, page):
        self.page, self.kids = page, []
        slug = page.id.lower().replace(" ", "")
        self.plate = Image.open(G.CHASSIS / ("plate_%s.png" % slug)).convert("RGBA")
        self.lit = Image.open(G.CHASSIS / ("plate_%s_lit.png" % slug)).convert("RGBA") if page.keys else None
        self.bg, self.fg = self.plate.copy(), Image.new("RGBA", self.plate.size)
        art.live(page, self)
        for pid, k in page.keys.items():
            self.key(pid, k)
        for c in page.cells:
            self.cell(c)
        groups, boxes = [], []
        for _, _, (x0, y0, x1, y1), col in page.columns:
            groups.append([ID[c if isinstance(c, str) else c.pid] for c in col])
            top = page.keys[col[0]]["box"][1] - 9 if isinstance(col[0], str) else G.ROW0 - 3          # the same gap round a key as round a knob
            end = page.keys[col[-1]]["box"][3] + 1 if isinstance(col[-1], str) else G.ROW0 + G.PITCH * (len(col) - 1) + G.CELL_H + 3
            keys_only = all(isinstance(c, str) for c in col)
            boxes.append(rect(x0 + (13 if keys_only else 3), top, x1 - x0 - (26 if keys_only else 6), end - top))
        n = len(self.tabs)
        file = "page_%d.png" % n
        self.assets[file] = self.bg.convert("RGB")
        fn, sub = page.d["key"], page.d["tab"]
        self.tabs.append(obj(("version", 1), ("tabName", page.id), ("fnKeyIndex", fn), ("fnKeySubIndex", sub),
                             ("componentDefinition", comp([], self.kids, T["back"], bg_image=file)), ("qlinkBoundsData", boxes)))
        self.links.append(obj(("Tab", fn + 1), ("SubTab", sub + 1), ("Bank Direction", "Column"), ("Q-Links", qmap(groups + [[ID[k] for k in c] for c in page.d.get("more", [])]))))
        im = self.bg.copy()
        im.alpha_composite(self.fg)
        im.convert("RGB").save(PRE / ("%d-%s.png" % (n + 1, page.id)))
        d = ImageDraw.Draw(im)
        for b in boxes:
            x, y, w, h = map(int, b.split())
            d.rounded_rectangle((x, y, x + w, y + h), 6, outline=(70, 255, 130), width=3)
        im.convert("RGB").save(PRE / ("%d-%s (Q-Link frames).png" % (n + 1, page.id)))


def qmap(groups):
    q = {13 + c - 4 * r: v for c, col in enumerate(groups) for r, v in enumerate(col)}
    return Obj(("Q-Link %d" % n, q.get(n, -1)) for n in range(1, 17))


K = Kit()
for page in G.PAGES:
    K.build(page)
for a, (pa, na, ax, ay, aw, ah, _) in enumerate(K.touch):
    assert aw >= 48 and ah >= 48 and ax >= 0 and ay >= 0 and ax + aw <= G.W and ay + ah <= G.H, (pa, na, aw, ah)
    for pb, nb, bx, by, bw, bh, _ in K.touch[a + 1:]:
        assert not (pa == pb and ax < bx + bw and bx < ax + aw and ay < by + bh and by < ay + ah), ("touch areas overlap", pa, na, nb)
placed = {t[6] for t in K.touch}
missing = [pid for pid, i in ID.items() if i not in placed and not art.SKIP(pid)]
assert not missing, "on no page: %s" % missing
for name, im in K.assets.items():
    im.save(OUT / name, optimize=True)
mb = sum(im.width * im.height * 4 for im in K.assets.values()) / 1e6
strings = [obj(("key", handle(p["index"])), ("value", p["choices"])) for p in P if p["kind"] == "choice" and p["choices"] and p["index"] in placed]
info = obj(("version", 1), ("type", "CompleteDescription"))
tui = obj(("version", 1), ("componentDefinitions", obj(("version", 2), ("importFiles", []), ("localComponentDefinitions", [obj(("key", k), ("value", v)) for k, v in K.defs.items()]))),
          ("replacementStrings", strings), ("info", info), ("tabs", K.tabs))
q = obj(("version", 4), ("info", info), ("Screen Mode Q-Links", obj(("version", 4), ("map", K.links))), ("Program Mode Q-Links", qmap([[ID[k] for k in c] for c in art.PROGRAM_MODE])))
for fn, data in (("TUI", obj(("pageData", tui))), ("Q-Links", q)):
    (OUT / (fn + ".json")).write_text(dump_json(data) + "\n", encoding="utf8")
print("skin: %s, %d pages, %d images, %.0f MB unpacked, all %d controls placed" % (G.NAME, len(K.tabs), len(K.assets), mb, len(placed)))
