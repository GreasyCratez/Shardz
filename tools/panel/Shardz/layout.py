"""Shardz in the Strataz layout: navy glass, cream titles, the sliced waveform with its trim bar and sixteen levels.
Crush is orange, Echo green, Reverb violet, Pan pink, everywhere: the same four colours as the dots over each slice.
Parameter ids are spec.py's (plugins/Shardz/tools)."""
CREAM, INK, BLUE = (255, 238, 196), (236, 243, 255), (96, 180, 255)
CRUSH, ECHO, VERB, PAN, RED = (255, 170, 88), (96, 222, 152), (162, 164, 255), (250, 128, 204), (255, 112, 116)
FX = dict(crush=CRUSH, echo=ECHO, verb=VERB, pan=PAN)
THEME = dict(ink=INK, soft=(178, 198, 236), line=(78, 110, 166), field=(2, 6, 18, 84), tabtext=(12, 18, 34),
             colours=dict(FX, cream=CREAM, blue=BLUE), badge=["crush", "echo", "verb", "pan"], wordmark=("jura", 33, 8), name=CREAM, name_x=208,
             warm=(226, 240, 255), read=dict(crush=(255, 208, 160), echo=(176, 242, 206), verb=(206, 208, 255), pan=(255, 190, 230)),
             focus=(140, 207, 255), pointer=(246, 251, 255), back="ff060c1c")
MATERIALS = dict(panel=(20, 34, 68), knob=(40, 48, 68), cap=(26, 33, 50), collar=(120, 176, 236), rim=(36, 54, 92), glass=(0.002, 0.004, 0.010),
                 wood=((7, 11, 22), (19, 28, 50), (36, 50, 82)))
BIPOLAR = {"transpose", "e_pitch", "e_cents", "e_pan", "e_eqlo", "e_eqmid", "e_eqhi", "e_nstart", "e_nend"}
MENU = {"sample", "select", "playback", "keymode", "slicing", "echo_time", "arp_rate", "arp_dir", "pulse_rate", "pulse_feel", "e_filt", "keep"}


def key_colours(k, on):
    c = dict(FX, red=RED).get(k.get("c"), BLUE)
    return (tuple(int(v * .88) for v in c), (8, 14, 30)) if on else ((30, 46, 84), tuple(int(v * .35 + w * .65) for v, w in zip(INK, c if k.get("c") else INK)))


def pk(r, x, w, text, c=None):
    return dict(box=(x, 474 + 72 * r, x + w, 536 + 72 * r), text=text, c=c, size=21)


def pick(k):
    x, y = 962 + 67 * (k % 4), 212 + 58 * (k // 4)
    return dict(box=(x, y, x + 59, y + 50), text=str(k + 1), size=25, pid="sel", of=(k, 16))


def tog(c=None):
    return dict(key=dict(c=c, size=25))


WAVE = (58, 98, 490, 424)
SMALL = (962, 98, 1222, 190)
LIST = (58, 98, 622, 418)
PAGES = [
    dict(id="PLAY", key=0, tab=0, sub="one sound, sixteen pieces", x=512, w=236, cols=[
        ("SLICING", "cream", [("slices", "SLICES"), ("select", "ORDER", dict(size=25)), ("playback", "PLAYBACK", dict(size=25)), ("keymode", "KEY MODE", dict(size=25))]),
        ("SAMPLE", "cream", [("sample", "SOUND", dict(size=25)), ("start", "START"), ("end", "END"), ("transpose", "TRANSPOSE")]),
        ("SHAPE", "cream", [("attack", "ATTACK"), ("release", "RELEASE"), ("sustain", "SUSTAIN"), ("volume", "OUTPUT")])],
        frames=[((44, 64, 504, 434), "THE SLICES", "blue"), ((44, 442, 504, 620), "KEYS", "cream")], glasses=[WAVE],
        keys={"playorig": pk(0, 58, 100, "PLAY ALL"), "audition": pk(0, 166, 124, "PLAY SLICE"), "arp": pk(0, 298, 82, "ARP"), "sync": pk(0, 388, 102, "BPM SYNC"),
              "randomise": pk(1, 58, 124, "RANDOM FX"), "clearfx": pk(1, 190, 100, "CLEAR FX"), "capture": pk(1, 298, 192, "CAPTURE", "red")}),
    dict(id="SLICE", key=1, tab=0, sub="pick a slice, then shape it", w=218, cols=[
        ("SOUND", "cream", [("e_vol", "VOLUME"), ("e_pitch", "PITCH"), ("e_cents", "CENTS"), ("e_pan", "PAN", dict(c="pan"))]),
        ("EFFECTS", "cream", [("e_crush", "CRUSH", dict(c="crush")), ("e_echo", "ECHO", dict(c="echo")), ("e_verb", "REVERB", dict(c="verb")), ("e_apan", "AUTO PAN", dict(c="pan"))]),
        ("EQ", "cream", [("e_eqlo", "LOW"), ("e_eqmid", "MID"), ("e_eqhi", "HIGH"), ("e_filt", "FILTER", dict(size=25))]),
        ("EDGES", "cream", [("e_nstart", "START"), ("e_nend", "END"), ("e_rev", "REVERSE", tog()), ("e_lock", "LOCK", tog())])],
        frames=[((948, 64, 1236, 620), "PICK A SLICE", "blue")], glasses=[SMALL],
        keys=dict({"sel%d" % k: pick(k) for k in range(16)},
                  e_fxon=dict(box=(962, 480, 1088, 538), text="FX ON", size=23), e_mute=dict(box=(1096, 480, 1222, 538), text="MUTE", c="red", size=23),
                  e_solo=dict(box=(962, 548, 1088, 606), text="SOLO", size=23), audition=dict(box=(1096, 548, 1222, 606), text="PLAY SLICE", size=23)),
        notes=[(962, 459, ["*THIS SLICE"])]),
    dict(id="LEVELS", key=2, tab=0, sub="how loud each slice is", cols=[
        ("SLICES %d-%d" % (c * 4 + 1, c * 4 + 4), "blue", [("s%d_vol" % (c * 4 + r), "SLICE %d" % (c * 4 + r)) for r in range(1, 5)]) for c in range(4)]),
    dict(id="MUTES", key=2, tab=1, sub="lit means silent", cols=[
        ("SLICES %d-%d" % (c * 4 + 1, c * 4 + 4), "blue", [("s%d_mute" % (c * 4 + r), "MUTE %d" % (c * 4 + r), tog("red")) for r in range(1, 5)]) for c in range(4)]),
    dict(id="FX", key=3, tab=0, sub="echo, room and random effects", cols=[
        ("TAPE ECHO", "echo", [("echo_time", "TIME"), ("echo_fb", "REPEAT"), ("echo_tone", "TONE"), ("echo_level", "LEVEL")]),
        ("REVERB", "verb", [("verb_size", "SIZE"), ("verb_damp", "DAMP"), ("verb_level", "LEVEL")]),
        ("RANDOM MAY CHANGE", "cream", [("rnd_crush", "CRUSH", tog("crush")), ("rnd_echo", "ECHO", tog("echo")), ("rnd_verb", "REVERB", tog("verb")), ("rnd_pan", "PAN", tog("pan"))]),
        ("AND ALSO", "cream", [("rnd_apan", "AUTO PAN", tog("pan")), ("rnd_eq", "EQ", tog()), ("rnd_rev", "REVERSE", tog())])],
        keys={"randomise": dict(box=(960, 503, 1086, 591), text="RANDOM FX", size=23), "clearfx": dict(box=(1094, 503, 1220, 591), text="CLEAR FX", size=23)},
        notes=[(362, 512, ["*RANDOM FX", "Leaves pitch alone and", "skips locked slices."])]),
    dict(id="MOTION", key=4, tab=0, sub="tempo, arp and pulse", cols=[
        ("LOOP SYNC", "cream", [("sync", "BPM SYNC", tog()), ("sample_bpm", "SAMPLE BPM"), ("transpose", "TRANSPOSE")]),
        ("ARP", "cream", [("arp", "ARP", tog()), ("arp_rate", "RATE"), ("arp_dir", "DIRECTION")]),
        ("PULSE", "cream", [("pulse_rate", "RATE"), ("pulse_depth", "DEPTH"), ("pulse_feel", "FEEL"), ("pulse_swing", "SWING")])],
        frames=[((944, 64, 1236, 620), "GOOD TO KNOW", "cream")],
        notes=[(962, 126, ["*BPM SYNC", "Speeds the sample up or", "down to fit the tempo.", "The pitch moves too.", "", "*ARP", "Steps through the keys", "you hold.", "",
                           "*PULSE", "Chops the volume in", "time. FEEL makes it", "dotted or triplet."])]),
    dict(id="FILE", key=5, tab=0, sub="load a sound, keep a take", x=644, w=236, more=[["bank"]], cols=[   # more: Q-Links with nothing drawn
        ("SOUND", "cream", [("sample", "SOUND", dict(size=25)), ("keep", "KEEP", dict(size=25)), ("slicing", "CUT BY", dict(size=25)), ("slices", "SLICES")])],
        frames=[((44, 64, 636, 620), "FILES", "blue"), ((888, 64, 1236, 620), "NOW LOADED", "blue")], glasses=[LIST, (902, 98, 1222, 176)],
        keys=dict({p: dict(box=(58 + 143 * n, 440, 58 + 143 * n + 135, 506), text=t, size=25) for n, (p, t) in enumerate((("brup", "UP"), ("brdown", "DOWN"), ("brback", "BACK"), ("brload", "LOAD")))},
                  playorig=dict(box=(904, 198, 1220, 262), text="PLAY ALL", size=25), capture=dict(box=(904, 274, 1220, 338), text="CAPTURE", c="red", size=25),
                  clearfile=dict(box=(904, 350, 1220, 414), text="CLEAR FILE", size=25)),
        notes=[(904, 446, ["*CAPTURE", "Records what you hear, up", "to 60 seconds, to the drive", "in Shardz Captures."]),
               (62, 586, ["Tap a line to mark it. Tap again to open a folder."])]),
]
