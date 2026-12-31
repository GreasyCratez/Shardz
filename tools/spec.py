"""The one list of parameters and programs. `python tools/spec.py` writes src/sh_params.h.
Order and ids are permanent once released: append only.
Layout: main sound parameters, then 16 x slice fields (all of these are set by a program), then the screen's own:
selected slice and its edit copies, keys, file browser, text and waveform displays."""
import json
from pathlib import Path

N = 16
SAMPLES = ["My File", "Break Loop", "Vocal Chop", "Chord Stabs", "Pluck Riff", "Bell Line", "Bass Walk", "Glass Air"]
RATES = ["1/4", "1/8", "1/8 T", "1/16", "1/16 T", "1/32"]
PRATES = ["1/2", "1/4", "1/8", "1/16", "1/32"]
ECHOT = ["1/16", "1/8", "1/8 D", "1/4", "1/4 D"]

PARAMS = []   # (id, name, kind, min, max, default, extra)


def f(i, n, lo, hi, d, unit="", dec=0):
    PARAMS.append((i, n, "float", lo, hi, d, {"unit": unit, "dec": dec}))


def lg(i, n, lo, hi, d, unit="", dec=1):
    PARAMS.append((i, n, "log", lo, hi, d, {"unit": unit, "dec": dec}))


def it(i, n, lo, hi, d, auto=True):
    PARAMS.append((i, n, "int", lo, hi, d, {"auto": auto}))


def bo(i, n, d=0, auto=True):
    PARAMS.append((i, n, "bool", 0, 1, d, {"auto": auto}))


def ch(i, n, c, d=0, auto=True):
    PARAMS.append((i, n, "choice", 0, len(c) - 1, d, {"choices": c, "auto": auto}))


# ---- main ----
f("volume", "Output", -40, 12, 0, "dB", 1)
ch("sample", "Sample", SAMPLES, 1)
lg("attack", "Attack", 0.5, 2000, 1.2, "ms", 1)      # index 2: moving it redraws nothing
f("start", "Start", 0, 100, 0, "%", 1)
f("end", "End", 0, 100, 100, "%", 1)
it("slices", "Slices", 1, N, 8)
ch("slicing", "Slicing", ["Equal", "Attacks"])
ch("keymode", "Key Mode", ["Pitch Keys", "Slice Keys"], 1)
ch("select", "Selection", ["In Order", "No Repeat", "Random"], 1)
ch("playback", "Playback", ["One-Shot", "Continuous", "Evolving"])
lg("release", "Release", 2, 5000, 120, "ms", 0)
f("sustain", "Sustain", 0, 100, 100, "%")
it("transpose", "Transpose", -24, 24, 0)
bo("sync", "BPM Sync")
it("sample_bpm", "Sample BPM", 39, 240, 39)          # 39 = Auto
bo("arp", "Arp")
ch("arp_rate", "Arp Rate", RATES, 3)
ch("arp_dir", "Arp Direction", ["Up", "Up-Down", "Down-Up", "Random"])
f("pulse_depth", "Pulse Depth", 0, 100, 0, "%")
ch("pulse_rate", "Pulse Rate", PRATES, 3)
ch("pulse_feel", "Pulse Feel", ["Straight", "Dotted", "Triplet"])
f("pulse_swing", "Pulse Swing", 0, 75, 0, "%")
ch("echo_time", "Echo Time", ECHOT, 2)
f("echo_fb", "Echo Repeat", 0, 90, 38, "%")
f("echo_tone", "Echo Tone", 0, 100, 50, "%")
f("echo_level", "Echo Level", 0, 100, 70, "%")
f("verb_size", "Reverb Size", 0, 100, 55, "%")
f("verb_damp", "Reverb Damp", 0, 100, 45, "%")
f("verb_level", "Reverb Level", 0, 100, 70, "%")
bo("rnd_pan", "Rnd Pan", 1)
bo("rnd_apan", "Rnd Auto Pan", 1)
bo("rnd_crush", "Rnd Crush", 1)
bo("rnd_echo", "Rnd Echo", 1)
bo("rnd_verb", "Rnd Reverb", 1)
bo("rnd_eq", "Rnd EQ", 1)
bo("rnd_rev", "Rnd Reverse", 0)
MAIN = len(PARAMS)

# ---- per slice ----
FIELDS = []
_m = len(PARAMS)


def sl(key, name, kind, lo, hi, d, **x):
    FIELDS.append((key, name, kind, lo, hi, d, x))


sl("vol", "Volume", "float", 0, 100, 80, unit="%", dec=0)
sl("pitch", "Pitch", "int", -12, 12, 0)
sl("cents", "Cents", "int", -50, 50, 0)
sl("rev", "Reverse", "bool", 0, 1, 0)
sl("pan", "Pan", "float", -100, 100, 0, unit="", dec=0)
sl("apan", "Auto Pan", "float", 0, 100, 0, unit="%", dec=0)
sl("crush", "Crush", "float", 0, 100, 0, unit="%", dec=0)
sl("echo", "Echo", "float", 0, 100, 0, unit="%", dec=0)
sl("verb", "Reverb", "float", 0, 100, 0, unit="%", dec=0)
sl("eqlo", "EQ Low", "float", -12, 12, 0, unit="dB", dec=1)
sl("eqmid", "EQ Mid", "float", -12, 12, 0, unit="dB", dec=1)
sl("eqhi", "EQ High", "float", -12, 12, 0, unit="dB", dec=1)
sl("filt", "EQ Filter", "choice", 0, 2, 0, choices=["Off", "High Pass", "Low Pass"])
sl("fxon", "FX On", "bool", 0, 1, 1)
sl("mute", "Mute", "bool", 0, 1, 0)
sl("solo", "Solo", "bool", 0, 1, 0)
sl("nstart", "Start Edge", "float", -50, 50, 0, unit="%", dec=0)
sl("nend", "End Edge", "float", -50, 50, 0, unit="%", dec=0)
sl("lock", "Lock", "bool", 0, 1, 0)
for s in range(1, N + 1):
    for key, name, kind, lo, hi, d, x in FIELDS:
        PARAMS.append(("s%d_%s" % (s, key), "S%d %s" % (s, name), kind, lo, hi, d, dict(x)))
SOUND = len(PARAMS)

# ---- screen only (no program sets these) ----
ch("sel", "Slice", [str(k + 1) for k in range(N)], 0, auto=False)
for key, name, kind, lo, hi, d, x in FIELDS:
    PARAMS.append(("e_" + key, name, kind, lo, hi, d, dict(x, auto=False)))
ch("keep", "Keep", ["My File", "Preset"], 0, auto=False)
for i, n in [("audition", "Play Slice"), ("playorig", "Play Original"), ("randomise", "Randomise FX"),
             ("clearfx", "Clear FX"), ("clearfile", "Clear File")]:
    bo(i, n, auto=False)
bo("capture", "Capture", auto=False)
for i, n in [("brup", "Up"), ("brdown", "Down"), ("brback", "Back"), ("brload", "Load")]:
    bo(i, n, auto=False)
for k in range(1, 6):
    bo("pick%d" % k, "Line %d" % k, auto=False)
TEXTS = ["line1", "line2", "line3", "line4", "line5", "path", "status", "sname", "sinfo"]
for t in TEXTS:
    bo("t_" + t, {"status": "Status", "sname": "Sample Name", "sinfo": "Sample Info", "path": "Folder"}.get(t, "List"), auto=False)
COLS = 64
for k in range(COLS):
    it("w%02d" % k, "Wave %d" % (k + 1), 0, 79, 0, auto=False)
# (appended for the 2026-12-30 reskin, display only) slice number and effect dots over the waveform: 0 none,
# else 1 + slice * 16 + lit dots (crush 1, echo 2, reverb 4, pan 8) on the column pair where that slice starts
for k in range(COLS // 2):           # one for every two columns
    it("m%02d" % k, "Mark %d" % (k + 1), 0, 256, 0, auto=False)
# (0.1.1) a file of the Banks folder on a knob, for hosts without a touch screen. 0 = none
it("bank", "Bank", 0, 99, 0)

IDS = [p[0] for p in PARAMS]
assert len(IDS) == len(set(IDS))

# ---- programs -------------------------------------------------------------------------------------------------------
PROGRAMS = []


def prog(name, sample, slices, mode=1, play=0, **kw):
    v = {"sample": SAMPLES.index(sample), "slices": slices, "keymode": mode, "playback": play}
    for k, x in kw.items():
        v[k] = x
    PROGRAMS.append((name, v))


def each(field, values, n):
    return {"s%d_%s" % (i + 1, field): values[i % len(values)] for i in range(n)}


def only(field, table):
    return {"s%d_%s" % (s, field): v for s, v in table.items()}


prog("Init", "Break Loop", 8)
# breaks
prog("Snare Echo", "Break Loop", 8, **only("echo", {3: 55, 7: 70}), echo_time=2, echo_fb=45)
prog("Break Sixteen", "Break Loop", 16, attack=0.5)
prog("Crushed Kit", "Break Loop", 8, **each("crush", [20, 45, 30, 60], 8), **each("eqlo", [3.0, 0.0], 8))
prog("Turnaround", "Break Loop", 8, 1, 2, release=40)
prog("Stutter Arp", "Break Loop", 8, arp=1, arp_rate=3, **only("echo", {2: 30, 4: 30}))
prog("Pulse Break", "Break Loop", 4, 1, 1, pulse_depth=80, pulse_rate=3, pulse_swing=30, release=60)
prog("Wide Kit", "Break Loop", 8, **each("pan", [0, -45, 30, -20, 0, 55, -55, 20], 8), **each("verb", [0, 10, 35, 10], 8))
prog("Backwards Hats", "Break Loop", 16, **each("rev", [0, 1], 16), **each("verb", [0, 25], 16))
prog("Half Tape", "Break Loop", 8, transpose=-7, **each("eqhi", [-3.0], 8), **each("verb", [15], 8))
# voice
prog("Chop Choir", "Vocal Chop", 8, release=200, **each("verb", [40], 8), verb_size=70)
prog("Voice Melody", "Vocal Chop", 8, 0, 1, attack=8, release=300, **each("echo", [25], 8), **each("verb", [30], 8))
prog("Talking Keys", "Vocal Chop", 8, 0, 2, attack=20, release=500, **each("verb", [35], 8))
prog("Vocal Gate", "Vocal Chop", 8, 1, 1, pulse_depth=100, pulse_rate=3, **each("echo", [20], 8), release=120)
prog("Vowel Arp", "Vocal Chop", 8, 0, 0, arp=1, arp_rate=1, arp_dir=1, **each("apan", [70], 8), **each("echo", [35], 8))
# chords
prog("Stab Pads", "Chord Stabs", 8, release=250, **each("verb", [30], 8), **each("apan", [25], 8))
prog("Dub Stabs", "Chord Stabs", 8, echo_time=2, echo_fb=62, echo_tone=35, **each("echo", [60], 8), **each("filt", [1], 8))
prog("Evolving Chords", "Chord Stabs", 8, 1, 2, attack=60, release=900, **each("verb", [55], 8), verb_size=80)
prog("Chord Loop Keys", "Chord Stabs", 8, 0, 1, attack=30, release=600, **each("verb", [30], 8))
prog("Low Pass Soul", "Chord Stabs", 8, **each("filt", [2], 8), **each("crush", [25], 8), **each("eqlo", [3.0], 8), transpose=-3)
# pluck
prog("One Note Harp", "Pluck Riff", 16, 0, 0, **each("echo", [30], 16), **each("verb", [30], 16), select=0)
prog("Pluck Arp", "Pluck Riff", 16, 0, 0, arp=1, arp_rate=3, arp_dir=1, select=0, **each("echo", [35], 16), **each("apan", [60], 16))
prog("Loop Pluck Pad", "Pluck Riff", 8, 0, 1, attack=120, release=900, **each("verb", [60], 8), verb_size=85)
prog("Pluck Wander", "Pluck Riff", 16, 1, 2, release=150, **each("echo", [20], 16))
# bells
prog("Bell Keys", "Bell Line", 8, 0, 0, **each("verb", [45], 8), release=800, verb_size=75)
prog("Bell Rain", "Bell Line", 16, 0, 0, arp=1, arp_rate=4, arp_dir=3, select=2, **each("pan", [-70, 40, -20, 80], 16), **each("verb", [40], 16))
prog("Reverse Bells", "Bell Line", 8, **each("rev", [1], 8), attack=25, **each("verb", [50], 8), verb_size=80)
# bass
prog("Bass Pads", "Bass Walk", 8, release=60, **each("eqlo", [3.0], 8))
prog("Bass Keys", "Bass Walk", 8, 0, 1, attack=3, release=90, select=0, **each("filt", [2], 8))
prog("Bass Sequence", "Bass Walk", 8, 0, 0, arp=1, arp_rate=1, select=0, **each("crush", [15], 8))
# air
prog("Glass Drone", "Glass Air", 4, 1, 2, attack=700, release=2500, **each("verb", [60], 4), verb_size=90)
prog("Glass Keys", "Glass Air", 8, 0, 1, attack=200, release=1500, **each("apan", [50], 8), **each("verb", [45], 8))
prog("Shard Gate", "Glass Air", 8, 0, 1, pulse_depth=90, pulse_rate=3, pulse_feel=2, attack=10, release=300, **each("echo", [40], 8))
prog("Attack Finder", "Pluck Riff", 16, 1, 0, slicing=1, **each("verb", [20], 16))


def write():
    here = Path(__file__).resolve().parents[1]
    gains = json.loads((here / "tools/gains.json").read_text()) if (here / "tools/gains.json").exists() else {}
    kinds = {"float": "kFloat", "log": "kLog", "int": "kInt", "bool": "kBool", "choice": "kChoice"}
    out = ["// written by tools/spec.py. Do not edit; never reorder.", "#pragma once", ""]
    out.append("enum ParamKind { kFloat, kLog, kInt, kBool, kChoice };")
    out.append("struct ParamSpec { const char* id; const char* name; ParamKind kind; float min, max, def; const char* unit; int dec; const char* choices; int automatable; };")
    main_ids = IDS[:MAIN]
    out.append("enum { " + ", ".join("p_" + i for i in main_ids) + ", kMain };")
    out.append("enum { " + ", ".join("f_" + x[0] for x in FIELDS) + ", kFields };")
    out.append("constexpr int kSlices = %d, kSlice0 = %d, kSound = %d, kCols = %d, kNumParams = %d;" % (N, MAIN, SOUND, COLS, len(PARAMS)))
    screen = ["sel", "e_vol", "keep", "audition", "playorig", "randomise", "clearfx", "clearfile", "capture", "brup", "brdown",
              "brback", "brload", "pick1", "t_line1", "t_path", "t_status", "t_sname", "t_sinfo", "w00", "m00", "bank"]
    for s in screen:
        out.append("constexpr int p_%s = %d;" % (s.replace("e_vol", "edit"), IDS.index(s)))
    q = lambda s: json.dumps(s)
    out.append("static const ParamSpec kParams[kNumParams] = {")
    for i, n, k, lo, hi, d, x in PARAMS:
        out.append("  {%s, %s, %s, %sf, %sf, %sf, %s, %d, %s, %d}," % (q(i), q(n), kinds[k], float(lo), float(hi), float(d),
                   q(x.get("unit", "")), x.get("dec", 0), q("|".join(x.get("choices", []))), 1 if x.get("auto", True) else 0))
    out.append("};")
    out.append("constexpr int kNumPrograms = %d;" % len(PROGRAMS))
    out.append("static const char* const kProgramNames[kNumPrograms] = {%s};" % ", ".join(q(n) for n, _ in PROGRAMS))
    out.append("struct ProgramValue { int id; float value; };")
    for k, (name, v) in enumerate(PROGRAMS):
        v = dict(v)
        v["volume"] = gains.get(name, 0.0)
        for key in v:
            assert IDS.index(key) < SOUND, key
        out.append("static const ProgramValue kProg%d[] = {%s};" % (k, ", ".join("{%d, %sf}" % (IDS.index(a), float(b)) for a, b in v.items())))
    out.append("static const ProgramValue* const kPrograms[kNumPrograms] = {%s};" % ", ".join("kProg%d" % k for k in range(len(PROGRAMS))))
    out.append("static const int kProgramSizes[kNumPrograms] = {%s};" % ", ".join(str(len(v) + (0 if "volume" in v else 1)) for _, v in PROGRAMS))
    text = "\n".join(out) + "\n"
    path = here / "src/sh_params.h"
    if not path.exists() or path.read_text() != text:
        path.write_text(text, newline="\n")


if __name__ == "__main__":
    write()
    print("%d parameters (%d in programs), %d programs" % (len(PARAMS), SOUND, len(PROGRAMS)))
