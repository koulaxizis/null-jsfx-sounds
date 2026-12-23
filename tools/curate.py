#!/usr/bin/env python3
"""Build one sample set of null-jsfx-sounds from its recipe.

    tools/curate.py recipes/kits/unruly-sticks.json [--src DIR]

A recipe names a source (a public git repository with a CC0 or CC-BY licence, pinned to a
commit), the hits or notes to take from it and how to mix their microphones. Two sources are our
own MIT sounds: one of the NULL JSFX instruments played note by note ("plugin", with ysfx), or
the modal synthesis of tools/modal.py at a pinned commit of this repository ("tool"; the kit
Found Objects), whose pads carry a "modal" spec instead of a file. The script
fetches only the files it needs (a blob-less clone in --src, default ~/.cache/null-jsfx-sounds),
decodes them with ffmpeg at 44.1 kHz, mixes the microphones to stereo, trims the silence,
normalises the whole set to a -1 dBFS peak, and writes

    sets/kits|keys/<id>.flac every zone one after another, stereo, 24-bit, 44.1 kHz
    sets/kits|keys/<id>.txt  the zone map (FORMAT.md), plain numbers for JSFX file_var()
    sets/kits|keys/<id>.json name, source, licence and the zones in words

and updates sources.json (the licence ledger) with the set's checksums. Nothing else is read
or written. Run it again after changing a recipe; the output only depends on the recipe and
the pinned source commit.
"""
import argparse, fnmatch, hashlib, json, os, re, subprocess, sys
import numpy as np

SR = 44100
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALLOWED = {"CC0-1.0", "CC-BY-3.0", "CC-BY-4.0", "PD", "MIT", "Unlicense"}
FORMAT_VERSION = 1


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, **kw)


class Source:
    """A pinned public git repository, cloned without blobs; files are fetched on demand."""

    def __init__(self, spec, cache):
        self.url, self.commit = spec["repo"], spec["commit"]
        name = self.url.rstrip("/").split("/")[-1]
        self.dir = os.path.join(cache, name)
        if not os.path.isdir(os.path.join(self.dir, ".git")):
            os.makedirs(cache, exist_ok=True)
            run(["git", "clone", "--filter=blob:none", "--no-checkout", self.url, self.dir])
            run(["git", "-C", self.dir, "config", "gc.auto", "0"])
        head = run(["git", "-C", self.dir, "rev-parse", "HEAD"]).stdout.decode().strip()
        if head != self.commit:
            run(["git", "-C", self.dir, "fetch", "--filter=blob:none", "origin", self.commit])
        self.files = run(["git", "-C", self.dir, "ls-tree", "-r", "--name-only", self.commit]
                         ).stdout.decode().splitlines()
        self.blobs = os.path.join(self.dir, ".blobs")
        os.makedirs(self.blobs, exist_ok=True)

    def match(self, pattern):
        return sorted(f for f in self.files if fnmatch.fnmatchcase(f, pattern))

    def local(self, path):
        local = os.path.join(self.blobs, path.replace("/", "__"))
        if not os.path.exists(local):
            data = run(["git", "-C", self.dir, "show", f"{self.commit}:{path}"]).stdout
            with open(local, "wb") as f:
                f.write(data)
        return local

    def loop(self, path):
        """The first sustain loop of a WAV's smpl chunk, as (start, end) frames at 44.1 kHz with
        end exclusive, or None."""
        d = open(self.local(path), "rb").read()
        if d[:4] != b"RIFF" or d[8:12] != b"WAVE":
            return None
        i, rate, found = 12, SR, None
        while i + 8 <= len(d):
            cid, size = d[i:i + 4], int.from_bytes(d[i + 4:i + 8], "little")
            if cid == b"fmt ":
                rate = int.from_bytes(d[i + 12:i + 16], "little")
            if cid == b"smpl" and int.from_bytes(d[i + 36:i + 40], "little") > 0:
                a = int.from_bytes(d[i + 52:i + 56], "little")
                b = int.from_bytes(d[i + 56:i + 60], "little")
                found = (a, b + 1)
            i += 8 + size + (size & 1)
        if not found:
            return None
        return tuple(int(round(v * SR / rate)) for v in found)

    def read(self, path):
        """The file decoded to float64 frames at 44.1 kHz, shape (n, channels)."""
        local = self.local(path)
        ch = int(run(["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_entries",
                      "stream=channels", "-of", "csv=p=0", local]).stdout.decode().split()[0])
        raw = run(["ffmpeg", "-v", "error", "-i", local, "-ar", str(SR), "-f", "f64le",
                   "-acodec", "pcm_f64le", "-"]).stdout
        return np.frombuffer(raw, dtype="<f8").reshape(-1, ch).copy()


class RenderSource:
    """One of our own MIT instruments in koulaxizis/null-jsfx, pinned to a commit, played one
    note at a time with ysfx (tools/render_oneshot.cpp)."""

    def __init__(self, spec, cache, ysfx):
        self.commit, self.plugin = spec["commit"], spec["plugin"]
        self.dir = os.path.join(cache, "null-jsfx-render", self.commit[:12])
        os.makedirs(self.dir, exist_ok=True)
        self.path = os.path.join(self.dir, os.path.basename(self.plugin))
        if not os.path.exists(self.path):
            repo = spec.get("local", os.path.join(ROOT, "..", "null-jsfx"))
            data = run(["git", "-C", repo, "show", f"{self.commit}:{self.plugin}"]).stdout
            open(self.path, "wb").write(data)
        self.exe = os.path.join(cache, "render_oneshot")
        src = os.path.join(ROOT, "tools", "render_oneshot.cpp")
        if not os.path.exists(self.exe) or os.path.getmtime(src) > os.path.getmtime(self.exe):
            run(["g++", "-O2", "-std=c++17", "-I", os.path.join(ysfx, "include"), src,
                 os.path.join(ysfx, "build", "libysfx.a"), "-lpthread", "-ldl", "-o", self.exe])

    def render(self, note, vel, seconds, sliders):
        args = [self.exe, self.path, str(note), str(vel), str(seconds)]
        args += [f"{k}={v}" for k, v in sorted(sliders.items(), key=lambda kv: int(kv[0]))]
        return np.frombuffer(run(args).stdout, dtype="<f8").reshape(-1, 2).copy()


class ModalSource:
    """Our own modal synthesis (tools/modal.py, MIT) at the commit the recipe pins, so a set
    rebuilds the same after the tool changes: every pad with "modal" is struck by it."""

    def __init__(self, spec, cache):
        self.commit = spec["commit"]
        code = run(["git", "-C", ROOT, "show", f"{self.commit}:{spec['tool']}"]).stdout.decode()
        scope = {"__name__": "modal_" + self.commit[:12]}
        exec(compile(code, f"{spec['tool']}@{self.commit[:12]}", "exec"), scope)
        self.strike = scope["strike"]

    def render(self, spec, vel, rr, seconds):
        return self.strike(spec, vel, rr, seconds)


def mic_of(path, pattern):
    """What the pattern's {mic} stood for in path (a microphone folder or a name suffix)."""
    if "{mic}" not in pattern:
        return None
    rx = re.escape(pattern).replace(re.escape("{mic}"), "([^/]+?)").replace(r"\*", "[^/]*")
    m = re.fullmatch(rx, path)
    return m.group(1) if m else None


def mix_hit(src, recipe, pattern, mics):
    """Every microphone file of one hit, mixed to stereo by the recipe's mic table."""
    glob = pattern.replace("{mic}", "*")
    paths = src.match(glob)
    if not paths:
        raise SystemExit(f"no file matches {glob}")
    out = None
    for p in paths:
        mic = mic_of(p, pattern)
        rule = mics.get(mic, mics.get("*")) if mic else [1.0, 0.0]
        if rule is None:
            continue
        x = src.read(p)
        if x.shape[1] == 2:
            st = x * (rule[0] if isinstance(rule, list) else 1.0)
        elif rule == "left":
            st = np.column_stack([x[:, 0], np.zeros(len(x))])
        elif rule == "right":
            st = np.column_stack([np.zeros(len(x)), x[:, 0]])
        else:
            g, pan = rule
            st = np.column_stack([x[:, 0] * g * min(1.0, 1.0 - pan), x[:, 0] * g * min(1.0, 1.0 + pan)])
        if out is None:
            out = st
        else:
            n = max(len(out), len(st))
            out = np.pad(out, ((0, n - len(out)), (0, 0))) + np.pad(st, ((0, n - len(st)), (0, 0)))
    return out


def trim(x, max_s, floor_db=-60.0, head_db=-50.0, fade_ms=10.0):
    """Cut the silence before the hit (1 ms kept) and the tail under floor_db of the peak,
    at most max_s seconds, with a short fade-out at the cut."""
    a = np.max(np.abs(x), axis=1)
    peak = a.max()
    if peak <= 0:
        raise SystemExit("silent sample")
    on = np.nonzero(a >= peak * 10 ** (head_db / 20))[0][0]
    start = max(0, on - int(0.001 * SR))
    loud = np.nonzero(a >= peak * 10 ** (floor_db / 20))[0]
    end = min(loud[-1] + 1, start + int(max_s * SR))
    y = x[start:end].copy()
    nf = min(len(y), int(fade_ms * SR / 1000))
    if nf:
        y[-nf:] *= np.linspace(1.0, 0.0, nf)[:, None]
    return y


def onset(x, head_db=-50.0):
    """The frame trim() starts at: 1 ms before the signal first reaches head_db of its peak."""
    a = np.max(np.abs(x), axis=1)
    on = np.nonzero(a >= a.max() * 10 ** (head_db / 20))[0][0]
    return max(0, on - int(0.001 * SR))


def ncorr(t, m, lo, hi):
    """Normalised correlation of template t with every window of m ending at lo..hi-1, and the
    level of each window over the template's, in dB."""
    n = len(t)
    seg = m[lo - n:hi]
    size = 1 << int(np.ceil(np.log2(len(seg) + n)))
    c = np.fft.irfft(np.fft.rfft(seg, size) * np.conj(np.fft.rfft(t, size)), size)[:len(seg) - n + 1]
    e = np.concatenate([[0.0], np.cumsum(seg * seg)])
    win = np.sqrt(np.maximum(e[n:] - e[:-n], 1e-30))
    tn = np.sqrt(np.sum(t * t)) + 1e-30
    return c / (win * tn), 20 * np.log10(win / tn)


def env_db(m, w=int(0.05 * SR)):
    """The level of m in dB, every w frames (one value per window)."""
    n = len(m) // w
    return 20 * np.log10(np.sqrt((m[:n * w].reshape(n, w) ** 2).mean(axis=1)) + 1e-9)


def bake_loop(y, s, e, X):
    """y cut at the loop end e, its last X frames crossfaded into the X frames before the loop
    start s, so the jump from e to s is seamless: a linear crossfade when the two windows are
    alike, an equal-power one when not (an ensemble with vibrato), so the level holds."""
    X = min(X, s, e - s)
    out = y[:e].copy()
    if X <= 0:
        return out, 1.0
    a, b = y[s - X:s].mean(axis=1), y[e - X:e].mean(axis=1)
    corr = float(np.dot(a, b) / (np.sqrt(np.dot(a, a) * np.dot(b, b)) + 1e-30))
    w = np.linspace(0.0, 1.0, X, endpoint=False)[:, None]
    if corr >= 0.8:
        fo, fi = 1.0 - w, w
    else:
        fo, fi = np.cos(0.5 * np.pi * w), np.sin(0.5 * np.pi * w)
    out[e - X:e] = y[e - X:e] * fo + y[s - X:s] * fi
    return out, corr


def auto_loop(y, spec):
    """A sustain loop for a note that has none: the loop start s (from from_s on) and end e
    (about len_s later) whose crossfade windows (xfade_s before each) are most alike in shape
    and level, among them the one whose level moves least inside the loop, so it does not pump
    on every pass. Returns the audio baked by bake_loop and (s, e) and the windows' likeness."""
    m = y.mean(axis=1)
    X = int(spec.get("xfade_s", 0.15) * SR)
    L = int(spec.get("len_s", 1.0) * SR)
    s0 = max(X, int(spec.get("from_s", 0.8) * SR))
    env = env_db(m)
    w = int(0.05 * SR)
    best = (-1e9, 0, 0)
    for k in range(8):
        s = s0 + k * int(0.04 * SR)
        lo = s + int(0.75 * L)
        hi = min(len(m) - 4, s + int(1.25 * L))
        if hi - lo < 64:
            continue
        c, db = ncorr(m[s - X:s], m, lo, hi)
        score = c - 0.1 * np.abs(db)
        for j in np.argsort(score)[-24:]:
            e = lo + int(j)
            body = env[s // w:max(s // w + 1, e // w)]
            ripple = float(body.max() - body.min())
            sc = float(score[j]) - spec.get("ripple_w", 0.03) * ripple
            if sc > best[0]:
                best = (sc, s, e)
    _, s, e = best
    if e == 0:
        raise SystemExit("note too short for its loop")
    out, corr = bake_loop(y, s, e, X)
    return out, (s, e), corr


def vel_ranges(n):
    return [(127 * i // n + 1, 127 * (i + 1) // n) for i in range(n)]


def collect_kit(recipe, src, mics):
    """A kit: one pad per key, its velocity layers and round robins named in the recipe."""
    zones, audio = [], []
    for pad in recipe["zones"]:
        vls, rrs = pad.get("vl", [None]), pad.get("rr", [None])
        for li, (vlo, vhi) in enumerate(vel_ranges(len(vls))):
            for ri, rr in enumerate(rrs):
                if "modal" in pad:
                    x = src.render(pad["modal"], vls[li] or 127, rr or ri + 1, pad.get("max_s", 3.0) + 1.0)
                    x = trim(x * 10 ** (pad.get("gain_db", 0.0) / 20), pad.get("max_s", 3.0))
                    zones.append({"name": pad["name"], "key_lo": pad["key"], "key_hi": pad["key"],
                                  "root": pad["key"], "vel_lo": vlo, "vel_hi": vhi, "rr": ri + 1,
                                  "len": len(x), "choke": pad.get("choke", 0),
                                  "file": f"{pad.get('object', pad['name'])}, velocity {vls[li]}, take {ri + 1}"})
                    audio.append(x)
                    continue
                if "render" in pad:
                    rd = pad["render"]
                    x = src.render(rd.get("note", pad["key"]), vls[li] or 127, pad.get("max_s", 3.0) + 1.0,
                                   {**recipe.get("sliders", {}), **rd.get("sliders", {})})
                    x = trim(x * 10 ** (pad.get("gain_db", 0.0) / 20), pad.get("max_s", 3.0))
                    zones.append({"name": pad["name"], "key_lo": pad["key"], "key_hi": pad["key"],
                                  "root": pad["key"], "vel_lo": vlo, "vel_hi": vhi, "rr": ri + 1,
                                  "len": len(x), "choke": pad.get("choke", 0),
                                  "file": f"note {rd.get('note', pad['key'])} {rd.get('sliders', {})}"})
                    audio.append(x)
                    continue
                vl = vls[li]
                if pad.get("rr_from_vl"):
                    # no round robins in the source: the next softer velocity layer stands in
                    vl, rr = vl - rr, None
                pat = pad["file"].replace("{vl}", str(vl)).replace("{rr}", str(rr))
                x = mix_hit(src, recipe, pat, mics) * 10 ** (pad.get("gain_db", 0.0) / 20)
                x = trim(x, pad.get("max_s", recipe.get("max_s", 3.0)))
                zones.append({"name": pad["name"], "key_lo": pad.get("key_lo", pad["key"]),
                              "key_hi": pad.get("key_hi", pad["key"]), "root": pad.get("root", pad["key"]),
                              "vel_lo": vlo, "vel_hi": vhi, "rr": ri + 1, "len": len(x),
                              "choke": pad.get("choke", 0), "file": pat})
                audio.append(x)
    return zones, audio


NOTE_PC = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
TOKEN_RX = {"note": r"(?P<note>[A-Ga-g][#b]?-?\d+)", "vl": r"(?P<vl>[A-Za-z0-9]+?)", "rr": r"(?P<rr>\d+)"}


def note_midi(name, octave):
    """A note name (C4, F#2, Ab1, a-1) as a MIDI key; octave is what the source's octave 0 adds
    (1 when its C4 is key 60)."""
    m = re.fullmatch(r"([A-Ga-g])([#b]?)(-?\d+)", name)
    pc = NOTE_PC[m.group(1).lower()] + {"#": 1, "b": -1, "": 0}[m.group(2)]
    return 12 * (int(m.group(3)) + octave) + pc


def pattern_rx(pattern):
    """The recipe's file pattern as a regex: {note}, {vl}, {rr} captured, {mic} and * free."""
    rx = re.escape(pattern).replace(re.escape("*"), "[^/]*")
    rx = rx.replace(re.escape("{mic}"), "[^/]+?")
    for tok, sub in TOKEN_RX.items():
        rx = rx.replace(re.escape("{" + tok + "}"), sub, 1).replace(re.escape("{" + tok + "}"), f"(?P={tok})")
    return re.compile(rx)


def pitch_hz(x, root):
    """The fundamental of a note near its start (harmonic product spectrum), searched within an
    octave and a half around the expected pitch and a further octave either way, to catch an
    octave misnamed in the source."""
    m = x.mean(axis=1)
    a = int(0.03 * SR)
    seg = m[a:a + int(0.5 * SR)]
    if len(seg) < 2048:
        seg = m[:int(0.5 * SR)]
    n = 1 << 18
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), n))
    hps = spec.copy()
    for h in (2, 3):
        d = spec[::h]
        hps[:len(d)] *= d
        hps[len(d):] = 0
    f = np.fft.rfftfreq(n, 1.0 / SR)
    want = 440.0 * 2 ** ((root - 69) / 12)
    band = (f > want / 2.8) & (f < want * 2.8) & (f > 20)
    i = np.argmax(np.where(band, hps, 0))
    return f[i]


def collect_keys(recipe, src, mics):
    """A multisampled instrument: the notes the pattern finds, thinned to a root every min_gap
    semitones, each root over the keys nearest to it (a key between two roots takes the higher,
    pitched down), its velocity layers (softest first) and up to max_rr round robins.

    "parts" lists several sources of one instrument (a string section: cellos, violas, violins),
    each with its own file pattern, octave, layers and the range of roots it gives; they share
    the keyboard. "loop" gives the notes a sustain loop: {"mode": "smpl"} takes the loop of the
    WAV files (crossfaded over xfade_s, 0.05 s by default), {"mode": "auto", "from_s", "len_s", "xfade_s"} finds one (auto_loop); a looped
    note ends at its loop end, followed by the three frames at its loop start, so the 4-point
    interpolation reads across the jump."""
    parts = recipe.get("parts") or [recipe]
    found = {}
    for pi, part in enumerate(parts):
        pat = part["file"]
        rx = pattern_rx(pat)
        octave = part.get("octave", recipe.get("octave", 1))
        lo_root, hi_root = part.get("roots", recipe.get("roots", [0, 127]))
        for f in src.match(re.sub(r"\{(note|vl|rr|mic)\}", "*", pat)):
            m = rx.fullmatch(f)
            if not m:
                continue
            g = m.groupdict()
            key = note_midi(g["note"], octave)
            if not lo_root <= key <= hi_root:
                continue
            if key in found and found[key][0] != pi:
                continue
            found.setdefault(key, (pi, {}))[1].setdefault(g.get("vl"), {})[g.get("rr")] = g
    avail = sorted(found)
    if not avail:
        raise SystemExit(f"no note matches {parts[0]['file']}")
    gap = recipe.get("min_gap", 1)
    roots = [avail[0]]
    for k in avail[1:]:
        if k - roots[-1] >= gap:
            roots.append(k)
    if roots[-1] != avail[-1] and avail[-1] - roots[-1] >= gap / 2:
        roots.append(avail[-1])
    max_rr = recipe.get("max_rr", 1)
    klo, khi = recipe.get("keys", [21, 108])
    s0, s1 = recipe.get("max_s", [4.0, 2.0]) if isinstance(recipe.get("max_s"), list) else [recipe.get("max_s", 3.0)] * 2
    loop = recipe.get("loop")
    nlayers = len(parts[0].get("layers", recipe.get("layers", [None])))
    zones, audio, offsets, corrs = [], [], [], []
    for ri, r in enumerate(roots):
        lo = klo if ri == 0 else (roots[ri - 1] + r) // 2 + 1
        hi = khi if ri == len(roots) - 1 else (r + roots[ri + 1]) // 2
        t = (r - roots[0]) / max(1, roots[-1] - roots[0])
        max_s = s0 * (s1 / s0) ** t
        pi, have = found[r]
        part = parts[pi]
        pat = part["file"]
        layers = part.get("layers", recipe.get("layers", [None]))
        pmics = part.get("mics", mics)
        for li, (vlo, vhi) in enumerate(vel_ranges(nlayers)):
            vl = layers[li]
            if vl not in have:
                # the source misses this layer at this note: the nearest layer it has stands in
                near = sorted((abs(layers.index(v) - li), layers.index(v)) for v in have if v in layers)
                vl = layers[near[0][1]]
            rrs = sorted(have[vl], key=lambda v: int(v) if v and v.isdigit() else 0)[:max_rr]
            for rn, rr in enumerate(rrs):
                g = have[vl][rr]
                path = pat
                for tok in ("note", "vl", "rr"):
                    if g.get(tok) is not None:
                        path = path.replace("{" + tok + "}", g[tok])
                gain_db = recipe.get("gain_db", 0.0) + (part.get("gain_db", 0.0) if part is not recipe else 0.0)
                x = mix_hit(src, recipe, path, pmics) * 10 ** (gain_db / 20)
                lp = None
                if loop:
                    a = onset(x)
                    if loop["mode"] == "smpl":
                        sl = src.loop(src.match(path.replace("{mic}", "*"))[0])
                        if sl is None:
                            raise SystemExit(f"{path} has no loop")
                        ls, le = int(sl[0] - a), int(sl[1] - a)
                        x, c = bake_loop(x[a:], ls, le, int(loop.get("xfade_s", 0.05) * SR))
                        corrs.append(c)
                    else:
                        x, (ls, le), c = auto_loop(x[a:], loop)
                        ls, le = int(ls), int(le)
                        corrs.append(c)
                    x = np.concatenate([x, x[ls:ls + 3]])
                    lp = (ls, le - ls)
                else:
                    x = trim(x, max_s, floor_db=recipe.get("floor_db", -60.0))
                f0 = pitch_hz(x, r)
                offsets.append(12 * np.log2(f0 / (440.0 * 2 ** ((r - 69) / 12))))
                zones.append({"name": f"key {r} layer {vl}", "key_lo": lo, "key_hi": hi, "root": r,
                              "vel_lo": vlo, "vel_hi": vhi, "rr": rn + 1, "len": len(x), "choke": 0,
                              "loop_start": lp[0] if lp else 0, "loop_len": lp[1] if lp else 0,
                              "file": path})
                audio.append(x)
    if corrs:
        print(f"{recipe['id']}: auto loops, crossfade likeness min {min(corrs):.3f} median {float(np.median(corrs)):.3f}")
    if recipe.get("even", True):
        # recordings rarely keep a layer's loudness from note to note: each zone is brought to
        # the median peak of its layer, so a layer plays evenly over the keyboard and the
        # layers keep their steps
        layer = [(z["vel_lo"]) for z in zones]
        peaks = [np.abs(a).max() for a in audio]
        for lv in set(layer):
            idx = [i for i, l in enumerate(layer) if l == lv]
            target = float(np.median([peaks[i] for i in idx]))
            for i in idx:
                audio[i] = audio[i] * (target / peaks[i])
    med = float(np.median(offsets))
    # the detector can take the second harmonic of a deep piano note, or miss the weak
    # fundamental of a high one: an octave away counts as in tune, the median catches a
    # misnamed octave
    o = np.array(offsets)
    off = int(np.sum(np.abs(o - 12 * np.round(o / 12)) > 0.5))
    print(f"{recipe['id']}: roots {roots[0]}..{roots[-1]} ({len(roots)}), pitch median {med:+.2f} st, "
          f"{off} of {len(offsets)} notes more than 50 cents from a whole octave of their name")
    if abs(med) > 0.5 and recipe.get("pitch_check", True):
        raise SystemExit(f"{recipe['id']}: the notes sound {med:+.2f} semitones from their names; "
                         f"check the recipe's octave")
    return zones, audio


def build(recipe_path, cache, ysfx):
    recipe = json.load(open(recipe_path))
    lic = recipe["source"]["licence"]
    if lic not in ALLOWED:
        raise SystemExit(f"licence {lic} is not allowed")
    src = (RenderSource(recipe["source"], cache, ysfx) if "plugin" in recipe["source"]
           else ModalSource(recipe["source"], cache) if "tool" in recipe["source"]
           else Source(recipe["source"], cache))
    mics = recipe.get("mics", {})
    if recipe["kind"] == "keys":
        zones, audio = collect_keys(recipe, src, mics)
    else:
        zones, audio = collect_kit(recipe, src, mics)
    total = sum(len(a) for a in audio)
    budget = int(recipe.get("budget_s", 120) * SR)
    if total > budget:
        raise SystemExit(f"{total / SR:.1f} s of audio, over the budget of {budget / SR:.0f} s")
    peak = max(np.abs(a).max() for a in audio)
    g = 10 ** (-1.0 / 20) / peak
    pos = 0
    for z, a in zip(zones, audio):
        z["start"] = pos
        pos += len(a)
    allx = np.concatenate(audio) * g
    kind = recipe["kind"]
    outdir = os.path.join(ROOT, "sets", {"kit": "kits", "keys": "keys"}[kind])
    os.makedirs(outdir, exist_ok=True)
    base = os.path.join(outdir, recipe["id"])
    pcm = np.clip(np.round(allx * 8388607.0), -8388608, 8388607).astype("<i4")
    run(["ffmpeg", "-v", "error", "-y", "-f", "s32le", "-ar", str(SR), "-ac", "2", "-i", "-",
         "-c:a", "flac", "-sample_fmt", "s32", "-bits_per_raw_sample", "24",
         "-compression_level", "8", "-map_metadata", "-1", "-fflags", "+bitexact",
         "-flags:a", "+bitexact", base + ".flac"], input=(pcm << 8).tobytes())
    with open(base + ".txt", "w") as f:
        f.write(f"{FORMAT_VERSION}\n{SR}\n2\n{total}\n{len(zones)}\n")
        for z in zones:
            f.write(",".join(str(z.get(k, 0)) for k in ("key_lo", "key_hi", "root", "vel_lo", "vel_hi",
                                                  "rr", "start", "len", "loop_start", "loop_len",
                                                  "choke")) + "\n")
    meta = {k: recipe[k] for k in ("id", "name", "kind")}
    meta["source"] = recipe["source"]
    meta["seconds"] = round(total / SR, 2)
    meta["zones"] = [{k: z[k] for k in ("name", "key_lo", "key_hi", "root", "vel_lo", "vel_hi",
                                         "rr", "start", "len", "loop_start", "loop_len", "choke", "file")
                      if k in z} for z in zones]
    json.dump(meta, open(base + ".json", "w"), indent=1)
    ledger_path = os.path.join(ROOT, "sources.json")
    ledger = json.load(open(ledger_path)) if os.path.exists(ledger_path) else {"sets": {}}
    ledger["sets"][recipe["id"]] = {
        "name": recipe["name"], "kind": kind, "recipe": os.path.relpath(recipe_path, ROOT),
        "source": recipe["source"],
        "files": {os.path.relpath(base + e, ROOT): hashlib.sha256(open(base + e, "rb").read()).hexdigest()
                  for e in (".flac", ".txt")}}
    ledger["sets"] = dict(sorted(ledger["sets"].items()))
    json.dump(ledger, open(ledger_path, "w"), indent=1)
    print(f"{recipe['id']}: {len(zones)} zones, {total / SR:.1f} s, "
          f"{os.path.getsize(base + '.flac') / 1e6:.1f} MB")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("recipes", nargs="+")
    ap.add_argument("--src", default=os.path.expanduser("~/.cache/null-jsfx-sounds"))
    ap.add_argument("--ysfx", default=os.path.join(ROOT, "..", "null-jsfx", "tests", ".build", "ysfx"),
                    help="a built ysfx (null-jsfx tests/run.sh --build-only), for rendered sets")
    a = ap.parse_args()
    for r in a.recipes:
        build(r, a.src, a.ysfx)
