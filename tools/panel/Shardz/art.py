"""Shardz's own pieces: navy glass broken into shards, and the sliced waveform. The picture shows real controls: the sound,
its cut (START, END, SLICES), each slice's number, effect dots and level, and which slice is picked or playing.
The wave, dots and trim bar come from its first skin (plugins/Shardz/tools/make_skin.py)."""
import json
import struct
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import geom as G

HERE = Path(__file__).parent
IDS = json.loads((HERE / "ids.json").read_text())
SOUNDS = HERE.parents[2] / "Content/Samples"
INK, BLUE, CREAM, S = G.L.INK, (44, 156, 255), G.L.CREAM, 4
DOTS = [G.L.CRUSH, G.L.ECHO, G.L.VERB, G.L.PAN]             # the plugin's bit order
NAMES = []


def index(params):
    assert len(IDS) == len(params)
    NAMES[:] = params[IDS.index("sample")]["choices"]
    return {p: i for i, p in enumerate(IDS)}


def ground(s, n):
    """broken glass: large flat shards a shade apart with hairline edges, and a few stars behind the header"""
    rng = np.random.default_rng(40 + n)
    w, h = G.W, G.H                                         # worked out small, then enlarged: nine times quicker
    pts = rng.uniform((0, 0), (w, h), (34, 2))
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    best, second, who = np.full((h, w), 1e9, np.float32), np.full((h, w), 1e9, np.float32), np.zeros((h, w), np.int16)
    for k, (px, py) in enumerate(pts):
        d = np.hypot((xx - px) * .8 + (yy - py) * .5, (yy - py) * 1.3)
        new = d < best
        second = np.where(new, best, np.minimum(second, d))
        who[new] = k
        best = np.where(new, d, best)
    shade = rng.uniform(-1, 1, len(pts)).astype(np.float32)[who]
    edge = np.clip(1 - (second - best) / 1.3, 0, 1)
    fall = (1.12 - .3 * yy / h)
    a = np.array((23, 40, 80), np.float32) * (fall * (1 + .15 * shade))[..., None] + edge[..., None] * np.array((13, 20, 34), np.float32)
    im = Image.fromarray(np.clip(a, 0, 255).astype(np.uint8)).resize((w * s, h * s), Image.BICUBIC).convert("RGBA")
    w, h = w * s, h * s
    d = ImageDraw.Draw(im)
    for _ in range(80):
        x, y, r = rng.uniform(0, w), rng.choice((rng.uniform(1, 11), rng.uniform(49, 55))) * s, rng.uniform(.4, 1.2) * s
        v = rng.uniform(.3, .9)
        d.ellipse((x - r, y - r, x + r, y + r), fill=tuple(int(40 + (c - 40) * v) for c in (190, 215, 255)) + (255,))
    q = lambda *p: [((180 + x) * s, (y - 1) * s) for x, y in p]          # noqa: E731  the splinter mark
    d.polygon(q((0, 36), (9, 14), (17, 32), (8, 50)), fill=CREAM + (255,))
    d.polygon(q((9, 14), (11, 33), (8, 50), (17, 32)), fill=(196, 174, 130, 255))
    return im


def key_icon(d, pid, x, y, s, ink):
    pass


def bold(size):
    return ImageFont.truetype(str(G.ROOT / "kit/fonts/TitilliumWeb-Bold.ttf"), int(size))


# outside the cut or muted, odd slice, even slice, picked, playing: (header, body, wave, core)
STATES = [((10, 18, 36), (7, 14, 31), (50, 72, 112), (70, 96, 140)),
          ((24, 48, 90), (20, 42, 80), (52, 140, 236), (132, 206, 255)),
          ((14, 32, 54), (10, 26, 46), (44, 142, 222), (128, 208, 250)),
          ((84, 70, 44), (64, 53, 36), (120, 186, 244), (206, 236, 255)),
          ((78, 40, 92), (62, 30, 76), (206, 150, 255), (255, 255, 255))]


def bit(w, h, head, state, level, seed):
    hdr, body, wav, core = STATES[state]
    im = Image.new("RGBA", (w, h), body + (255,))
    d = ImageDraw.Draw(im)
    if head:
        d.rectangle((0, 0, w, head - 1), fill=hdr + (255,))
    mid, half = head + (h - head) / 2, (h - head) / 2 - 3
    top = level / 15 * half + .8
    rng = np.random.default_rng(seed)
    for x in range(w):
        a = min(half, top * (rng.uniform(.6, 1) if rng.random() > .12 else rng.uniform(.9, 1.12)))
        d.line((x, mid - a, x, mid + min(half, a * rng.uniform(.75, 1.1))), fill=wav + (255,))
        c = top * rng.uniform(.26, .5)
        d.line((x, mid - c, x, mid + c), fill=core + (255,))
    return im


def cols(w):
    return [(k * w // 64, (k + 1) * w // 64) for k in range(64)]


def column(cw, h, head, variant):
    """80 frames: state x 16 + level. Frame 0 is clear (nothing reported yet), so the sound's own picture shows"""
    im = Image.new("RGBA", (cw, h * 80))
    for f in range(1, 80):
        im.paste(bit(cw, h, head, f // 16, f % 16, 1000 + variant * 97 + f % 16), (0, f * h))
    return im


def mark(h, n, mask):
    im = Image.new("RGBA", (27 * S, h * S))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 2 * S - 1, h * S), fill=(70, 205, 240, 255))
    d.text((14.5 * S, 12 * S), str(n), font=bold(20 * S), fill=INK, anchor="mm")
    for k in range(4):
        x, y, r = (9.5 + 11 * (k % 2)) * S, (30 + 11 * (k // 2)) * S, 4 * S
        on = mask >> k & 1
        d.ellipse((x - r, y - r, x + r, y + r), fill=(DOTS[k] if on else (6, 12, 28)) + (255,), outline=(DOTS[k] if on else tuple(int(v * .7) for v in DOTS[k])) + (255,), width=S)
    return im.resize((27, h), Image.LANCZOS)


def marks(h):
    im = Image.new("RGBA", (27, h * 257))
    for v in range(1, 257):
        im.paste(mark(h, (v - 1) // 16 + 1, (v - 1) % 16), (0, v * h))
    return im


def peaks(name):
    b = (SOUNDS / (name + " 120bpm.wav")).read_bytes()
    x = np.frombuffer(b[44:], dtype="<i2").reshape(-1, struct.unpack_from("<H", b, 22)[0])[:, 0].astype(float)
    pk = np.array([np.abs(x[c * len(x) // 256:(c + 1) * len(x) // 256]).max() for c in range(256)])
    return np.sqrt(pk / max(pk.max(), 1e-6)).reshape(64, 4).max(1)


def sounds(w, h, head):
    """each sound's own shape in eight slices, until the plugin has reported the real cut"""
    im = Image.new("RGBA", (w, h * len(NAMES)))
    for n, name in enumerate(NAMES):
        t = np.linspace(0, 1, 64)
        pk = peaks(name) if n else .32 + .2 * np.sin(t * 19) ** 2 + .3 * np.sin(t * 7.3) ** 2
        for k, (a, b) in enumerate(cols(w)):
            lv = int(min(15, pk[k] * 15 + .5))
            im.paste(bit(b - a, h, head, 0 if not n else 3 if k < 8 else 1 + (k // 8) % 2, lv, 1000 + k % 4 * 97 + lv), (a, n * h))
        for i in range(8 if n and head else 0):
            im.alpha_composite(mark(head, i + 1, 0), (cols(w)[i * 8][0], n * h))
    return im


def wave(K, x, y, w, h, head):
    K.picture("sound", K.asset("sound_%d.png" % w, lambda: sounds(w, h, head)), len(NAMES), "sample", x, y)
    cw = -(-w // 64)
    files = [K.asset("col_%d_%d.png" % (w, v), lambda v=v: column(cw, h, head, v)) for v in range(4)]
    for k, (a, _) in enumerate(cols(w)):
        a = min(a, w - cw)
        K.picture("wave %d" % (k + 1), files[k % 4], 80, "w%02d" % k, x + a, y)
    if head:
        f = K.asset("marks.png", lambda: marks(head))
        for k in range(32):
            K.picture("mark %d" % (k + 1), f, 257, "m%02d" % k, x + min(cols(w)[2 * k][0], w - 27), y)


def trim(w, end):
    h, n = 14, 101
    im = Image.new("RGBA", (w, h * n))
    d = ImageDraw.Draw(im)
    for f in range(n):
        x, y = round(f / (n - 1) * (w - 12)), f * h
        if end and x + 12 < w:
            d.rectangle((x + 12, y + 5, w - 1, y + 8), fill=(20, 36, 66, 255))
        if not end and x:
            d.rectangle((0, y + 5, x - 1, y + 8), fill=(20, 36, 66, 255))
        d.ellipse((x, y + 1, x + 11, y + 12), fill=(190, 228, 255, 255))
        d.ellipse((x + 3, y + 4, x + 8, y + 9), fill=(40, 130, 240, 255))
    return im


LH = 62


def level():
    im = Image.new("RGBA", (27, LH * 41))
    for f in range(41):
        q = Image.new("RGBA", (27 * S, LH * S))
        d = ImageDraw.Draw(q)
        d.rounded_rectangle((9 * S, S, 18 * S, (LH - 1) * S), 3 * S, fill=(3, 8, 20, 255), outline=(34, 58, 98, 255), width=S)
        y = (LH - 6 - (LH - 12) * f / 40) * S
        d.rounded_rectangle((10 * S, y, 17 * S, (LH - 2) * S), 2 * S, fill=BLUE + (255,))
        d.rounded_rectangle((5 * S, y - 4 * S, 22 * S, y + 4 * S), 2 * S, fill=(214, 226, 246, 255))
        d.line((7 * S, y, 20 * S, y), fill=(52, 68, 98, 255), width=S)
        im.paste(q.resize((27, LH), Image.LANCZOS), (0, f * LH))
    return im


def rest(k):
    """dims a level whose slice is not in use; frame = SLICES - 1"""
    im = Image.new("RGBA", (27, 88 * 16))
    for f in range(k):
        im.paste((4, 9, 22, 196), (0, f * 88, 27, (f + 1) * 88))
    return im


def picked():
    im = Image.new("RGBA", (432, 88 * 16))
    d = ImageDraw.Draw(im)
    for f in range(16):
        d.rounded_rectangle((27 * f, 88 * f, 27 * f + 26, 88 * f + 87), 5, fill=CREAM + (46,), outline=CREAM + (255,), width=2)
    return im


SHOW = {}


def live(page, K):
    if page.id == "PLAY":
        x0, y0, x1, y1 = G.L.WAVE
        w = x1 - x0
        K.text("t_sname", x0 + 8, y0 + 2, 204, 32, 30, INK, "left", "Break Loop")
        K.text("t_sinfo", x0 + 214, y0 + 2, w - 222, 32, 26, (164, 186, 226), "right", "Built in, 4.0 s, 120 bpm")
        K.text("t_status", 720, 16, 330, 32, 28, (170, 222, 255), "right", "")
        d = ImageDraw.Draw(K.bg)
        d.rectangle((x0, y0 + 41, x1 - 1, y0 + 44), fill=BLUE)
        for p in ("start", "end"):
            K.picture("trim " + p, K.asset("trim_%s.png" % p, lambda p=p: trim(w, p == "end")), 101, p, x0, y0 + 36)
        wave(K, x0, y0 + 54, w, 178, 48)
        y = y0 + 237
        K.picture("picked slice", K.asset("picked.png", picked), 16, "sel", x0, y)
        for k in range(16):
            x = x0 + 27 * k
            d.text((x + 13.5, y + 75), str(k + 1), font=bold(18), fill=INK, anchor="mm")
            K.picture("level %d" % (k + 1), K.asset("level.png", level), 41, "s%d_vol" % (k + 1), x, y + 3)
            if k:
                K.picture("rest %d" % (k + 1), K.asset("rest_%d.png" % k, lambda: rest(k)), 16, "slices", x, y)
        K.drag("sel", x0, y0 + 54, w, y1 - y0 - 54)
    elif page.id == "SLICE":
        x0, y0, x1, y1 = G.L.SMALL
        wave(K, x0, y0, x1 - x0, y1 - y0, 0)
    elif page.id == "FILE":
        x0, y0, x1, y1 = G.L.LIST
        K.text("t_path", 180, 65, 442, 28, 27, (178, 198, 236), "right", "Drives and places   1/3")
        d = ImageDraw.Draw(K.bg)
        for k, s in enumerate(("", "", "[Factory Samples]", "[Shardz Samples]", "[Drive]")):
            y = y0 + 64 * k
            if k == 2:
                d.rectangle((x0, y, x1 - 1, y + 63), fill=(24, 58, 112))
                d.rectangle((x0, y, x0 + 5, y + 63), fill=CREAM)
            elif k:
                d.line((x0 + 10, y, x1 - 10, y), fill=(34, 54, 92))
            K.text("t_line%d" % (k + 1), x0 + 20, y, x1 - x0 - 28, 64, 33, INK, "left", s)
            K.hit("pick%d" % (k + 1), x0, y, x1 - x0, 64)
        K.text("t_status", 62, 524, 560, 36, 30, (170, 222, 255), "left", "")
        a, b, c, _ = page.glasses[1]
        K.text("t_sname", a + 12, b + 4, c - a - 20, 38, 33, INK, "left", "Break Loop")
        K.text("t_sinfo", a + 12, b + 40, c - a - 20, 34, 27, (164, 186, 226), "left", "Built in, 4.0 s, 120 bpm")


PROGRAM_MODE = [["slices", "select", "playback", "keymode"], ["sample", "start", "end", "transpose"],
                ["attack", "release", "sustain", "volume"], ["echo_level", "verb_level", "pulse_depth", "arp_rate"]]


def SKIP(pid):
    """per-slice values (set through the e_ controls on SLICE), the displays and the texts"""
    slice_value = pid[0] == "s" and pid.split("_")[0][1:].isdigit() and pid.split("_")[1] not in ("vol", "mute")
    return slice_value or pid == "bank" or pid.startswith("t_") or (pid[0] in "wm" and pid[1:].isdigit())
