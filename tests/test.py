"""Drives the built native library as a host would.   python tests/test.py   (build the native library first)"""
import ctypes as C
import os
import shutil
import struct
import sys
import time
import wave
from pathlib import Path

import numpy as np

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "tools"))
import spec  # noqa: E402

TMP = root / "build/testdata"
shutil.rmtree(TMP, ignore_errors=True)
(TMP / "Shardz Samples").mkdir(parents=True)
os.environ["MPC_PLUGIN_FOLDER"] = str(root)
os.environ["MPC_USER_FOLDER"] = str(TMP)

SR, B = 44100, 128
ID = spec.IDS.index


class AE(C.Structure):
    pass


DISP = C.CFUNCTYPE(C.c_ssize_t, C.POINTER(AE), C.c_int32, C.c_int32, C.c_ssize_t, C.c_void_p, C.c_float)
SETP = C.CFUNCTYPE(None, C.POINTER(AE), C.c_int32, C.c_float)
GETP = C.CFUNCTYPE(C.c_float, C.POINTER(AE), C.c_int32)
PROC = C.CFUNCTYPE(None, C.POINTER(AE), C.c_void_p, C.c_void_p, C.c_int32)
AE._fields_ = [("magic", C.c_int32), ("dispatcher", DISP), ("process", C.c_void_p), ("setParameter", SETP), ("getParameter", GETP),
               ("numPrograms", C.c_int32), ("numParams", C.c_int32), ("numInputs", C.c_int32), ("numOutputs", C.c_int32),
               ("flags", C.c_int32), ("r1", C.c_ssize_t), ("r2", C.c_ssize_t), ("initialDelay", C.c_int32), ("a", C.c_int32),
               ("b", C.c_int32), ("c", C.c_float), ("object", C.c_void_p), ("user", C.c_void_p), ("uid", C.c_int32),
               ("version", C.c_int32), ("processReplacing", PROC)]


class TimeInfo(C.Structure):
    _fields_ = [("samplePos", C.c_double), ("sampleRate", C.c_double), ("nano", C.c_double), ("ppq", C.c_double), ("tempo", C.c_double),
                ("bar", C.c_double), ("cs", C.c_double), ("ce", C.c_double), ("num", C.c_int32), ("den", C.c_int32),
                ("smpte", C.c_int32), ("rate", C.c_int32), ("clock", C.c_int32), ("flags", C.c_int32)]


class Midi(C.Structure):
    _fields_ = [("type", C.c_int32), ("size", C.c_int32), ("delta", C.c_int32), ("flags", C.c_int32), ("len", C.c_int32),
                ("off", C.c_int32), ("data", C.c_ubyte * 4), ("detune", C.c_byte), ("vel", C.c_byte), ("r1", C.c_byte), ("r2", C.c_byte)]


class Events(C.Structure):
    _fields_ = [("n", C.c_int32), ("reserved", C.c_ssize_t), ("events", C.c_void_p * 32)]


HOST = C.CFUNCTYPE(C.c_ssize_t, C.c_void_p, C.c_int32, C.c_int32, C.c_ssize_t, C.c_void_p, C.c_float)
FAILS, NOTES = [], []


def check(ok, text):
    print(("ok   " if ok else "FAIL ") + text, flush=True)
    if not ok:
        FAILS.append(text)


lib = C.CDLL(str(root / "build/native/shardz.dll"))
lib.VSTPluginMain.restype = C.POINTER(AE)
lib.VSTPluginMain.argtypes = [HOST]


class Plug:
    def __init__(self, tempo=120.0, sr=SR, quiet=True, **kw):
        self.reports, self.sr, self.tempo, self.pos = [], sr, tempo, 0
        self.ti = TimeInfo(sampleRate=sr, tempo=tempo, num=4, den=4, flags=(1 << 1) | (1 << 9) | (1 << 10))

        def host(e, op, index, value, ptr, opt):
            if op == 1:
                return 2400
            if op == 0:
                self.reports.append(index)
            if op == 7:
                return C.addressof(self.ti)
            return 0

        self.cb = HOST(host)
        self.e = lib.VSTPluginMain(self.cb)
        self.a = self.e.contents
        self.d(0)
        self.d(10, opt=sr)
        self.d(11, value=B)
        self.d(12, value=1)
        self.set(**kw)
        if quiet:
            self.run(2.05)      # past the quiet time after a load
            time.sleep(0.01)

    def close(self):
        self.d(1)

    def d(self, op, index=0, value=0, ptr=None, opt=0.0):
        return self.a.dispatcher(self.e, op, index, value, ptr, opt)

    def set(self, **kw):
        for k, v in kw.items():
            p = spec.PARAMS[ID(k)]
            kind, lo, hi = p[2], p[3], p[4]
            if isinstance(v, str):
                v = p[6]["choices"].index(v)
            n = np.log(v / lo) / np.log(hi / lo) if kind == "log" else (v - lo) / (hi - lo)
            self.a.setParameter(self.e, ID(k), float(n))

    def get(self, k):
        p = spec.PARAMS[ID(k)]
        n = self.a.getParameter(self.e, ID(k))
        v = p[3] * (p[4] / p[3]) ** n if p[2] == "log" else p[3] + n * (p[4] - p[3])
        return int(round(v)) if p[2] in ("int", "bool", "choice") else v

    def text(self, k):
        b = C.create_string_buffer(256)
        self.d(7, index=ID(k), ptr=C.cast(b, C.c_void_p))
        return b.value.decode()

    def midi(self, *msgs):
        self.ms = [Midi(type=1, size=C.sizeof(Midi), data=(C.c_ubyte * 4)(*m, 0)) for m in msgs]
        ev = Events(n=len(msgs))
        for i, m in enumerate(self.ms):
            ev.events[i] = C.addressof(m)
        self.ev = ev
        self.d(25, ptr=C.addressof(ev))

    def on(self, note, vel=127):
        self.midi((0x90, note, vel))

    def off(self, note):
        self.midi((0x80, note, 0))

    def run(self, seconds, stereo=False, pause=0.0):
        outl, outr = [], []
        l, r = (C.c_float * B)(), (C.c_float * B)()
        chans = (C.c_void_p * 2)(C.addressof(l), C.addressof(r))
        for _ in range(max(1, int(seconds * self.sr / B))):
            self.ti.ppq = self.pos / self.sr * self.tempo / 60
            self.ti.samplePos = self.pos
            self.a.processReplacing(self.e, chans, chans, B)
            self.pos += B
            outl.append(np.array(l))
            outr.append(np.array(r))
            if pause:
                time.sleep(pause)
        x = np.concatenate(outl).astype(float)
        return (x, np.concatenate(outr).astype(float)) if stereo else x

    def state(self):
        ptr = C.c_void_p()
        n = self.d(23, ptr=C.cast(C.byref(ptr), C.c_void_p))
        return C.string_at(ptr, n)

    def restore(self, blob):
        buf = C.create_string_buffer(blob, len(blob))
        self.d(24, value=len(blob), ptr=C.cast(buf, C.c_void_p))

    def file(self, path, wait=0.4):
        """as a saved project with this file of the player's"""
        self.set(sample="My File")
        blob = self.state()
        old = blob.rfind(b"SHR1")
        head = blob[:old - 4]
        p = str(path).replace("\\", "/").encode()
        extra = b"SHR1" + struct.pack("<I", len(p)) + p
        self.restore(head + struct.pack("<I", len(extra)) + extra)
        self.run(0.01)
        time.sleep(wait)
        self.run(2.05)


def write_wav(path, x, sr=SR):
    x = np.atleast_2d(np.asarray(x).T).T
    with wave.open(str(path), "wb") as w:
        w.setnchannels(x.shape[1])
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32767).astype("<i2").tobytes())


def db(v):
    return 20 * np.log10(max(float(v), 1e-12))


def rms(x):
    return db(np.sqrt(np.mean(np.square(x))))


def freq(x, sr=SR):
    w = np.hanning(len(x))
    a = np.abs(np.fft.rfft(x * w, 1 << 16))
    return np.argmax(a) * sr / (1 << 16)


PLAIN = dict(sample="My File", volume=0, echo_level=100, verb_level=100, release=20, attack=0.5)

# ---- files for the tests ------------------------------------------------------------------------------------------------
t = np.arange(SR * 2) / SR
write_wav(TMP / "sine.wav", 0.5 * np.sin(2 * np.pi * 437 * t))
n = SR // 2
chirps = []
for i in range(4):       # slice i: a rising sweep round its own pitch
    f = np.linspace(400 + 600 * i, 700 + 600 * i, n)
    c = 0.5 * np.sin(2 * np.pi * np.cumsum(f) / SR)
    c[:80] *= np.linspace(0, 1, 80)
    c[-80:] *= np.linspace(1, 0, 80)
    chirps.append(c)
write_wav(TMP / "four.wav", np.concatenate(chirps))
write_wav(TMP / "high.wav", 0.5 * np.sin(2 * np.pi * 15000 * t))
write_wav(TMP / "mid.wav", 0.5 * np.sin(2 * np.pi * 1000 * t))

# ---- load, silence, programs --------------------------------------------------------------------------------------------
p = Plug(quiet=False)
check(np.abs(p.run(1.0)).max() == 0, "silent after loading")
p.on(36)
check(np.abs(p.run(0.3)).max() > 0.05, "pad 1 (note 36) plays at once")
check(p.a.numPrograms == len(spec.PROGRAMS) >= 28, "%d programs" % p.a.numPrograms)
bad, silent = [], []
p.run(2)
for k in range(p.a.numPrograms):
    p.midi((0xB0, 123, 0))
    p.run(0.05)
    p.d(2, value=k)
    p.run(0.05)
    p.midi((0x90, 36, 100), (0x90, 60, 100))
    x, y = p.run(1.5, stereo=True)
    if not np.isfinite(x + y).all() or max(np.abs(x).max(), np.abs(y).max()) > 1.0:
        bad.append(k)
    if rms(x) < -45:
        silent.append(spec.PROGRAMS[k][0])
check(not bad and not silent, "every program sounds, finite, within full scale (bad %s, quiet %s)" % (bad, silent))
p.midi((0xB0, 123, 0))
x = p.run(0.5)
check(np.abs(x[SR // 50:]).max() < 1e-5, "all-notes-off ends voices and tails")
p.close()

# ---- joins --------------------------------------------------------------------------------------------------------------
p = Plug(**PLAIN)
p.file(TMP / "sine.wav")
p.set(slices=8, playback="Continuous")
p.on(36)
x = p.run(3.0)[2000:]
step = np.abs(np.diff(x)).max() / (np.abs(x).max() * 2 * np.pi * 437 / SR)
check(step < 1.35, "Continuous loop joins: largest step %.2f x the sine's own" % step)
p.midi((0xB0, 123, 0)); p.run(0.1)
p.set(playback="Evolving")
p.on(36)
x = p.run(6.0)[2000:]
step = np.abs(np.diff(x)).max() / (np.abs(x).max() * 2 * np.pi * 437 / SR)
check(step < 1.35, "Evolving turns and slice changes: largest step %.2f" % step)

# ---- evolving order ------------------------------------------------------------------------------------------------------
p.midi((0xB0, 123, 0)); p.run(0.1)
p.file(TMP / "four.wav")
p.set(slices=4, playback="Evolving", keymode="Slice Keys", sustain=100)
p.on(37)          # slice 2
x = p.run(3.4)
seen = []
for k in range(7):
    a, b = int((k * 0.495 + 0.08) * SR), int((k * 0.495 + 0.2) * SR)
    c, d = int((k * 0.495 + 0.3) * SR), int((k * 0.495 + 0.42) * SR)
    f0, f1 = freq(x[a:b]), freq(x[c:d])
    seen.append((int((f0 + f1) / 2 - 400) // 600 + 1, "F" if f1 > f0 else "B"))
want = [(2, "F"), (3, "B"), (3, "F"), (4, "B"), (4, "F"), (1, "B"), (1, "F")]
check(seen == want, "Evolving order from slice 2: %s" % " ".join("%d%s" % s for s in seen))
p.off(37)
x = p.run(0.5)
check(np.abs(x[SR // 5:]).max() < 1e-4, "Evolving stops on release")
p.set(playback="One-Shot", s1_rev=1)
p.on(36)
x = p.run(0.6)
check(freq(x[2000:8000]) > freq(x[14000:20000]), "Reverse plays the slice backwards")
p.set(s1_rev=0)

# ---- pitch: folding, sync ------------------------------------------------------------------------------------------------
p.midi((0xB0, 123, 0)); p.run(0.1)
p.file(TMP / "mid.wav")
p.set(slices=1, s1_pitch=12)
p.on(36); x = p.run(0.6)[4000:20000]
check(abs(freq(x) - 2000) < 5, "+12 doubles the pitch (%.0f Hz)" % freq(x))
ref = rms(x)
p.midi((0xB0, 123, 0)); p.run(0.1)
p.file(TMP / "high.wav")
worst = -999
for pitch, tr in ((12, 0), (7, 0), (12, 24), (12, 7)):
    p.set(s1_pitch=pitch, transpose=tr)
    p.on(36); x = p.run(0.45)[3000:14000]; p.midi((0xB0, 123, 0)); p.run(0.1)
    # 15 kHz read up is above half the rate: whatever is left is folding
    print("     pitch %d transpose %d: %.0f dB" % (pitch, tr, rms(x) - ref))
    worst = max(worst, rms(x) - ref)
check(worst < -50, "pitched-up reads are band-limited: folding %.0f dB" % worst)
p.set(transpose=0, s1_pitch=0, sync=1, sample_bpm=60)
p.file(TMP / "mid.wav"); p.on(36); x = p.run(0.5)[3000:15000]
check(abs(freq(x) - 2000) < 5, "BPM Sync repitches (60 bpm sample at 120: %.0f Hz)" % freq(x))
p.set(sync=0, sample_bpm=39)
p.midi((0xB0, 123, 0)); p.run(0.1)

# ---- per-slice sends, mute, solo -----------------------------------------------------------------------------------------
p.file(TMP / "four.wav")
p.set(slices=4, s1_echo=80, s2_verb=80, echo_fb=60)


def tail(slice_):
    p.midi((0xB0, 123, 0)); p.run(0.1)
    p.on(35 + slice_); x = p.run(1.6); p.off(35 + slice_)
    return rms(x[int(0.62 * SR):int(1.5 * SR)])


a, b, c = tail(1), tail(2), tail(3)
check(a > -40 and b > -55 and c < -90, "sends per slice: echo slice %.0f dB, reverb slice %.0f dB, dry slice %.0f dB after it ends" % (a, b, c))
p.set(s1_echo=0, s2_verb=0, s3_mute=1)
p.midi((0xB0, 123, 0)); p.run(0.1); p.on(38); x = p.run(0.4)
check(np.abs(x).max() < 1e-5, "a muted slice is silent")
p.set(s3_mute=0, s2_solo=1)
p.on(36); x = p.run(0.4)
p.on(37); y = p.run(0.4)
check(np.abs(x).max() < 1e-5 and np.abs(y).max() > 0.05, "Solo silences the others")
p.set(s2_solo=0)

# ---- edit knobs, randomise, programs --------------------------------------------------------------------------------------
p.set(sel="3"); p.run(0.1)
p.set(e_pitch=5, e_crush=40); p.run(0.1)
check(p.get("s3_pitch") == 5 and abs(p.get("s3_crush") - 40) < 0.1 and p.get("s1_pitch") == 0, "edit knobs write the selected slice")
p.set(sel="1"); p.run(0.1)
check(p.get("e_pitch") == 0, "selecting a slice shows its own values")
p.set(s1_pitch=-4); p.run(0.1)
check(p.get("e_pitch") == -4, "edit knobs follow the slice")
p.set(s2_lock=1, s2_pan=10, rnd_rev=1)
p.run(0.1)
before = [(p.get("s%d_pitch" % i), p.get("s2_pan"), p.get("s2_crush")) for i in range(1, 5)]
p.set(randomise=1); p.run(0.3)
after = [(p.get("s%d_pitch" % i), p.get("s2_pan"), p.get("s2_crush")) for i in range(1, 5)]
moved = sum(abs(p.get("s%d_pan" % i)) > 0.5 for i in (1, 3, 4))
check(before == after and moved >= 2 and p.get("randomise") == 0, "Randomise: pitch never, locked slice kept, %d of 3 others panned" % moved)
p.set(clearfx=1); p.run(0.3)
check(p.get("s1_pan") == 0 and abs(p.get("s2_pan") - 10) < 0.1, "Clear FX leaves locked slices")
p.set(sample="My File")
p.d(2, value=spec.PROGRAMS.index(next(x for x in spec.PROGRAMS if x[0] == "Dub Stabs")))
p.run(0.3)
check(p.get("sample") == 0 and p.get("slices") == 4 and p.get("s1_echo") > 50, "a program keeps your own file and slicing (Keep: My File)")
p.set(keep="Preset"); p.d(2, value=0); p.run(0.3)
check(p.get("sample") == 1 and p.get("slices") == 8, "Keep: Preset takes the program's sound")

# ---- state, missing and hostile files ---------------------------------------------------------------------------------------
p.file(TMP / "sine.wav")
p.set(slices=5, s4_pan=-33, sel="4")
p.run(0.2)
blob = p.state()
q = Plug(quiet=False)
q.restore(blob); q.run(0.05); time.sleep(0.4); q.run(2.1)
check(q.get("slices") == 5 and abs(q.get("s4_pan") + 33) < 0.1 and q.text("t_sname") == "sine" and abs(q.get("e_pan") + 33) < 0.1,
      "state round trip (%s)" % q.text("t_sname"))
q.on(36); check(np.abs(q.run(0.3)).max() > 0.05, "and it sounds")
q.close()
os.rename(TMP / "sine.wav", TMP / "gone.wav")
q = Plug(quiet=False)
q.restore(blob); q.run(0.05); time.sleep(0.4); q.run(2.1)
q.on(36)
check(np.abs(q.run(0.3)).max() < 1e-6 and q.text("t_sname") == "sine" and "Missing: sine.wav" in q.text("t_sinfo"),
      "missing file: named (%r / %r), silent" % (q.text("t_sname"), q.text("t_sinfo")))
check(b"sine.wav" in q.state(), "the path stays in the project")
q.close()
(TMP / "junk.wav").write_bytes(os.urandom(5000))
(TMP / "short.wav").write_bytes(b"RIFF\xff\xff\xff\xffWAVEfmt \x10\0\0\0\x01\0")
(TMP / "liar.wav").write_bytes(b"RIFF\0\0\0\0WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 2, 44100, 176400, 4, 16) + b"data" + struct.pack("<I", 0xFFFFFFF0) + b"\x01\x02" * 40)
(TMP / "nan.wav").write_bytes(b"RIFF\0\0\0\0WAVEfmt " + struct.pack("<IHHIIHH", 16, 3, 1, 44100, 176400, 4, 32) + b"data" + struct.pack("<I", 40000) + struct.pack("<f", float("nan")) * 10000)
with open(TMP / "huge.wav", "wb") as fh:
    fh.write(b"RIFF\0\0\0\0WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 2, 44100, 176400, 4, 16) + b"data" + struct.pack("<I", 70 << 20))
    fh.seek((70 << 20) + 43)
    fh.write(b"\0")
q = Plug()
ok = []
for name in ("junk", "short", "liar", "nan", "huge"):
    q.file(TMP / (name + ".wav"))
    q.on(36)
    x = q.run(0.3)
    ok.append(np.isfinite(x).all() and np.abs(x).max() < 1e-6 and ("Refused" in q.text("t_sinfo")))
check(all(ok), "junk, cut-off, lying, NaN and 70 MB files are refused: %s" % ok)
(TMP / "huge.wav").unlink()

# ---- browser and load under a running stream --------------------------------------------------------------------------------
shutil.copy(TMP / "four.wav", TMP / "Shardz Samples" / "my four.wav")


def tap(k):
    q.set(**{k: 0 if q.get(k) > 0.5 else 1})
    q.run(0.02); time.sleep(0.06); q.run(0.02)


time.sleep(2.1)      # keys are ignored for two real seconds after a load
q.set(sample="Bass Walk", playback="Continuous", keymode="Slice Keys")
q.on(36)
q.run(0.2)
lines = [q.text("t_line%d" % i) for i in range(1, 6)]
for _ in range(8):
    if "Shardz Samples" in q.text("t_line3"):
        break
    tap("brdown")
check("Shardz Samples" in q.text("t_line3"), "browser finds the player's folder (%s)" % q.text("t_line3"))
tap("pick3")
if "Shardz Samples" in q.text("t_line3"):      # it was not marked yet (Banks sits above it): the second tap opens
    tap("pick3")
check(q.text("t_line3") == "my four", "and opens it (%s)" % q.text("t_line3"))
q.set(brload=1)
x = q.run(1.0, pause=0.002)
time.sleep(0.2)
y = q.run(0.5)
check(q.get("sample") == 0 and q.text("t_sname") == "my four" and np.isfinite(x).all() and np.abs(np.diff(x)).max() < 0.6,
      "Load while a note loops: swapped, no spike (largest step %.2f)" % np.abs(np.diff(x)).max())
q.on(36)
check(np.abs(q.run(0.3)).max() > 0.05, "the loaded file plays")
for k in range(60):
    q.set(sample=k % 8, slices=1 + k % 16, start=(k * 7) % 100, end=(k * 13) % 100, slicing=k % 2)
    q.on(36 + k % 16)
    x = q.run(0.03)
    if not np.isfinite(x).all():
        break
check(np.isfinite(x).all(), "sounds, slices and trim changed 60 times under playing notes")
q.set(clearfile=1); q.run(0.05); time.sleep(0.2); q.run(0.2)
check(q.get("sample") == 1, "Clear File goes back to the built-in break")

# ---- capture ----------------------------------------------------------------------------------------------------------------
cap = TMP / "Shardz Captures"
q.set(sample="Break Loop", slices=8, start=0, end=100, slicing=0, playback="One-Shot", volume=0)
q.run(0.3)
q.set(capture=1)
q.run(0.05); time.sleep(0.15)
q.on(36)
x, y = q.run(1.0, stereo=True, pause=0.001)
q.set(capture=0)
q.run(0.05); time.sleep(0.2); q.run(0.1)
f = cap / "Shardz Capture 001.wav"
with wave.open(str(f)) as w:
    frames, ch = w.getnframes(), w.getnchannels()
    data = np.frombuffer(w.readframes(frames), "<i2").reshape(-1, 2) / 32767
k = int(np.argmax(np.abs(data[:, 0]) > 1e-3))
j = int(np.argmax(np.abs(x) > 1e-3))
same = np.abs(data[k:k + 20000, 0] - x[j:j + 20000]).max()
check(ch == 2 and frames > SR and same < 2e-4 and "Saved Shardz Capture 001" in q.text("t_status"),
      "capture: %.2f s, equals the output (diff %.5f), says %r" % (frames / SR, same, q.text("t_status")))
first = f.read_bytes()
q.set(capture=1); q.run(0.05); time.sleep(0.15); q.run(0.2); q.set(capture=0); q.run(0.05); time.sleep(0.2)
check((cap / "Shardz Capture 002.wav").exists() and f.read_bytes() == first, "a second capture is 002; 001 untouched")
q.set(capture=1); q.run(0.05); time.sleep(0.15); q.run(0.2); q.set(sample="Bell Line"); time.sleep(0.1); q.run(0.2); time.sleep(0.2); q.run(0.1)
check(q.get("capture") == 0 and (cap / "Shardz Capture 003.wav").stat().st_size > 1000, "changing the sound ends the capture cleanly")
q.set(capture=1); q.run(0.05); time.sleep(0.15)
for _ in range(61):
    q.run(1.0); time.sleep(0.04)
time.sleep(0.3); q.run(0.1)
with wave.open(str(cap / "Shardz Capture 004.wav")) as w:
    secs = w.getnframes() / SR
check(q.get("capture") == 0 and 59.5 < secs <= 60.001, "capture stops itself at 60 s (%.2f s)" % secs)
(TMP / "file").write_text("x")
os.environ["MPC_USER_FOLDER"] = str(TMP / "file")
C.windll.kernel32.SetEnvironmentVariableW("MPC_USER_FOLDER", str(TMP / "file"))
q.set(capture=1); q.run(0.05); time.sleep(0.2); q.run(0.2)
q.on(36)
check(q.get("capture") == 0 and "Cannot write" in q.text("t_status") and np.abs(q.run(0.3)).max() > 0.05,
      "read-only drive: says so (%r) and keeps playing" % q.text("t_status"))
C.windll.kernel32.SetEnvironmentVariableW("MPC_USER_FOLDER", str(TMP))
os.environ["MPC_USER_FOLDER"] = str(TMP)
q.close()


# ---- arp, pulse, keys ----------------------------------------------------------------------------------------------------
def hits(x, frac=0.3):
    env = np.array([np.abs(x[i:i + 220]).max() for i in range(0, len(x) - 220, 220)])
    on = env > frac * env.max()
    return [i * 220 / SR for i in range(1, len(on)) if on[i] and not on[i - 1]]


p = Plug(**PLAIN)
p.file(TMP / "four.wav")
p.set(slices=4, arp=1, arp_rate="1/8", release=2, echo_level=0, verb_level=0)
p.pos = 0
p.midi((0x90, 36, 100), (0x90, 37, 100), (0x90, 38, 100))
x = p.run(2.0)
order = [int(freq(x[int((k * .25 + .02) * SR):int((k * .25 + .18) * SR)]) - 400) // 600 + 1 for k in range(8)]
check(order == [1, 2, 3] * 2 + [1, 2], "Arp Up, one step per 1/8 at 120 bpm: %s" % order)
p.midi((0xB0, 123, 0)); p.run(0.1); p.pos = 0; p.set(arp_dir="Up-Down")
p.midi((0x90, 36, 100), (0x90, 37, 100), (0x90, 38, 100))
x = p.run(2.0)
order = [int(freq(x[int((k * .25 + .02) * SR):int((k * .25 + .18) * SR)]) - 400) // 600 + 1 for k in range(8)]
check(order == [1, 2, 3, 2, 1, 2, 3, 2], "Arp Up-Down: %s" % order)
p.midi((0x80, 36, 0), (0x80, 37, 0), (0x80, 38, 0)); p.run(0.3)
check(np.abs(p.run(0.6)).max() < 1e-4, "arp stops when the keys are up")
p.set(arp=0)
p.file(TMP / "mid.wav")
p.set(slices=1, playback="Continuous", pulse_depth=100, pulse_rate="1/8", pulse_feel="Straight")
p.pos = 0
p.on(36)
n1 = len(hits(p.run(2.0)))
p.set(pulse_feel="Triplet"); p.pos = 0
n2 = len(hits(p.run(2.0)))
check(7 <= n1 <= 9 and 11 <= n2 <= 13, "Pulse 1/8 straight %d and triplet %d gates in 2 s" % (n1, n2))
p.set(pulse_depth=0)
p.midi((0xB0, 123, 0)); p.run(0.1)
p.file(TMP / "mid.wav")
p.set(keymode="Pitch Keys", playback="One-Shot")
p.on(72); x = p.run(0.5)[3000:15000]
check(abs(freq(x) - 2000) < 5, "Pitch Keys: key 72 is an octave up (%.0f Hz)" % freq(x))
p.midi((0xB0, 123, 0)); p.run(0.1)
p.file(TMP / "four.wav")
p.set(slices=4, select="In Order", keymode="Pitch Keys")
order = []
for k in range(5):
    p.on(60); x = p.run(0.3); p.midi((0xB0, 123, 0)); p.run(0.05)
    order.append(int(freq(x[1000:11000]) - 400) // 600 + 1)
check(order == [1, 2, 3, 4, 1], "Selection In Order: %s" % order)
p.set(select="No Repeat")
seq = []
for k in range(24):
    p.on(60); x = p.run(0.15); p.midi((0xB0, 123, 0)); p.run(0.02)
    seq.append(int(freq(x[500:6000]) - 400) // 600 + 1)
check(all(a != b for a, b in zip(seq, seq[1:])) and len(set(seq)) > 2, "Selection No Repeat never repeats (%d slices used)" % len(set(seq)))
p.close()

# ---- attacks, rates, CPU -------------------------------------------------------------------------------------------------------
clicks = np.zeros(SR * 2)
at = [0, 0.31, 0.55, 1.2, 1.37]
for s in at:
    i = int(s * SR)
    clicks[i:i + 4000] += 0.6 * np.random.default_rng(1).standard_normal(4000) * np.exp(-np.arange(4000) / 700)
write_wav(TMP / "hits.wav", clicks)
p = Plug(**PLAIN)
p.file(TMP / "hits.wav")
p.set(slices=5, slicing="Attacks", keymode="Slice Keys", echo_level=0, verb_level=0)
starts = []
for k in range(5):
    p.midi((0xB0, 123, 0)); p.run(0.05)
    p.on(36 + k); x = p.run(1.0)
    starts.append(int(np.argmax(np.abs(x) > 0.1)) / SR)
check(max(starts) < 0.012, "Attacks slicing: every slice starts on a hit (onset within %.1f ms)" % (max(starts) * 1000))
p.close()
for sr in (48000, 96000):
    p = Plug(sr=sr)
    p.on(36)
    x = p.run(0.5)
    check(np.isfinite(x).all() and np.abs(x).max() > 0.05, "runs at %d Hz" % sr)
    p.close()
p = Plug(sample="Glass Air", slices=16, playback="Continuous")
for i in range(1, 17):
    p.set(**{"s%d_%s" % (i, k): v for k, v in (("crush", 20), ("eqlo", 3), ("eqmid", -3), ("eqhi", 3), ("filt", 1), ("echo", 30), ("verb", 30), ("pitch", 7), ("apan", 50))})
p.midi(*[(0x90, 36 + i, 100) for i in range(16)])
p.run(0.5)
best = 1e9
for _ in range(4):
    t0 = time.perf_counter()
    p.run(3.0)
    best = min(best, (time.perf_counter() - t0) / 3.0)
check(best < 0.05, "CPU, 16 voices with every slice effect: %.1f %% of one PC core (with the test host's overhead)" % (best * 100))
p.close()
print("FAILS: %d" % len(FAILS))
sys.exit(1 if FAILS else 0)
