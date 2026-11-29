"""Edit decision lists (EDL): validation, beat-grid fitting, music arrangement, timeline.

The director (Claude or the rules planner) writes an EDL in musical units:

    sections[]: kind (montage|voice|title|showcase|end), bars, optional voice line id,
                flash_words, text overlays, and shots[] measured in beats.
    voice_lines[]: spans of a voice source with their exact words and emphasis words.

``normalize`` repairs anything out of range so a plan can always render, and returns the
list of fixes it made. ``build_timeline`` turns the normalised EDL into absolute times for
the renderer and the mixer, arranging the song around the sections:

    build  (opening montage)   the bars leading into the drop, cut off right before it
    pad    (voice before title) the quiet breakdown, so the first spoken line stands alone
    main   (title onward)      continuous from the drop; a bar-aligned skip, hidden under the
                               last ducked voice line, makes the song's real ending land on
    end    (end card)          the final groove bar and its tail
"""
from __future__ import annotations

import math
from copy import deepcopy

KINDS = ("montage", "voice", "title", "showcase", "end")
SPEEDS = (0.25, 0.5, 1, 2, 4)            # k = output duration / source duration (2 = half-speed slow motion)
ALL_FX = ("zin", "whip", "shake", "push", "blur", "dark", "rgb", "spin")
TEXT_STYLES = ("sans", "key", "italic", "small")


# ----------------------------------------------------------------------------- helpers
def _snap(x: float, q: float) -> float:
    return max(q, round(x / q) * q)


def _speed(k: float, fps: float) -> float:
    k = min(SPEEDS, key=lambda s: abs(s - (k or 1)))
    if k > 2 and fps < 100:           # quarter speed needs real high-frame-rate footage
        k = 2
    return k                          # half speed below 50 fps is frame-blended by the renderer


def section_roles(sections: list[dict]) -> list[str]:
    roles, seen_main = [], False
    for s in sections:
        if s["kind"] == "end":
            roles.append("end")
        elif s["kind"] == "title" or seen_main:
            seen_main = True; roles.append("main")
        elif s["kind"] == "montage":
            roles.append("build")
        else:
            roles.append("pad")
    if not seen_main:   # no title: everything after the opening montage plays from the drop
        roles = ["build" if r == "build" and i == 0 else ("end" if r == "end" else "main") for i, r in enumerate(roles)]
    return roles


# ----------------------------------------------------------------------------- normalise
def normalize(edl: dict, catalog: dict, grid: dict, cfg: dict) -> tuple[dict, list[str]]:
    edl = deepcopy(edl); fixes = []
    clips = catalog["clips"]
    beat, bpb = grid["beat"], grid["beats_per_bar"]; bar = beat * bpb
    allow = set(cfg["style"].get("allow_fx", ALL_FX)); montage_only = set(cfg["style"].get("montage_only_fx", []))
    lines = {v["id"]: v for v in edl.get("voice_lines", [])}
    for v in lines.values():
        if v["end"] <= v["start"]:
            raise ValueError(f"voice line {v['id']} has end <= start")
        v.setdefault("emphasis", [])
    secs = [s for s in edl.get("sections", []) if s.get("kind") in KINDS]
    if len(secs) != len(edl.get("sections", [])):
        fixes.append("dropped sections with unknown kind")
    if not secs or secs[-1]["kind"] != "end":
        secs.append({"kind": "end", "bars": 2, "shots": []}); fixes.append("added an end section")
    roles = section_roles(secs)
    for s, role in zip(secs, roles):
        s["role"] = role
        s["bars"] = max(1, int(round(s.get("bars", 2))))
        vid = s.get("voice")
        if vid and vid not in lines:
            fixes.append(f"section voice {vid} not in voice_lines; removed"); s["voice"] = vid = None
        if vid:
            lead = 0.45 if role == "pad" else 0.25
            need = (lines[vid]["end"] - lines[vid]["start"]) + lead + 0.35
            nb = math.ceil(need / bar)
            if nb > s["bars"]:
                fixes.append(f"{s['kind']} section lengthened to {nb} bars to fit voice {vid}"); s["bars"] = nb
        q = 0.25 if s["kind"] == "montage" else 0.5
        total = s["bars"] * bpb
        shots = []
        for sh in s.get("shots", []):
            cid = sh.get("clip")
            if cid not in clips:
                fixes.append(f"unknown clip {cid} removed"); continue
            c = clips[cid]
            sh = dict(sh)
            sh["beats"] = _snap(float(sh.get("beats", 2)), q)
            sh["speed"] = _speed(float(sh.get("speed", 1)), c["fps"])
            sh["zoom"] = min(2.2, max(1.0, float(sh.get("zoom", 1.0))))
            sh["cx"] = min(1.0, max(0.0, float(sh.get("cx", 0.5))))
            sh["cy"] = min(1.0, max(0.0, float(sh.get("cy", 0.5))))
            fx = [f for f in sh.get("fx", []) if f in allow and (s["kind"] == "montage" or f not in montage_only)]
            if len(fx) != len(sh.get("fx", [])):
                fixes.append(f"{cid}: removed disallowed fx")
            sh["fx"] = fx
            shots.append(sh)
        if s["kind"] == "end" and not shots:
            any_clip = next(iter(clips))
            shots = [{"clip": any_clip, "src": 0.0, "beats": total, "speed": 1, "zoom": 1, "cx": .5, "cy": .5, "fx": []}]
        if not shots:
            raise ValueError(f"{s['kind']} section has no usable shots")
        # fit shot lengths to the section exactly
        acc, fitted = 0.0, []
        for sh in shots:
            if acc >= total - 1e-6:
                fixes.append(f"{s['kind']}: trimmed trailing shots to fit {s['bars']} bars"); break
            sh["beats"] = min(sh["beats"], total - acc); acc += sh["beats"]; fitted.append(sh)
        if acc < total - 1e-6:
            fitted[-1]["beats"] += total - acc
            fixes.append(f"{s['kind']}: last shot extended to fill {s['bars']} bars")
        # keep each source span inside its clip
        for sh in fitted:
            c = clips[sh["clip"]]
            out_len = sh["beats"] * beat
            while sh["speed"] < 1 and out_len / sh["speed"] > c["duration"] - 0.1:
                sh["speed"] = SPEEDS[SPEEDS.index(sh["speed"]) + 1]
            span = out_len / sh["speed"]
            src = float(sh.get("src", 0))
            if span > c["duration"] - 0.05:
                sh["speed"] = max(sh["speed"], 1); span = out_len / sh["speed"]
            hi = max(0.0, c["duration"] - span - 0.05)
            if src > hi or src < 0:
                fixes.append(f"{sh['clip']}: src {src:.2f}s moved to fit"); src = min(max(0.0, src), hi)
            sh["src"] = round(src, 3)
        s["shots"] = fitted
        for t in s.get("text", []):
            for ln in t.get("lines", []):
                if ln.get("style") not in TEXT_STYLES:
                    ln["style"] = "sans"
    edl["sections"] = secs
    edl["voice_lines"] = list(lines.values())
    edl["grid"] = {"beat": beat, "beats_per_bar": bpb}
    return edl, fixes


# ----------------------------------------------------------------------------- timeline
def build_timeline(edl: dict, catalog: dict, music: dict | None, cfg: dict) -> dict:
    beat, bpb = edl["grid"]["beat"], edl["grid"]["beats_per_bar"]; bar = beat * bpb
    lines = {v["id"]: v for v in edl["voice_lines"]}
    t = 0.0; shots, sections, voices, texts, flashes = [], [], [], [], []
    for s in edl["sections"]:
        t0 = t; t1 = t + s["bars"] * bar
        sections.append({"kind": s["kind"], "role": s["role"], "t0": round(t0, 4), "t1": round(t1, 4),
                         "flash_words": s.get("flash_words", []), "letterbox": s.get("letterbox", s["role"] == "pad" and bool(s.get("voice")))})
        tt = t0
        for i, sh in enumerate(s["shots"]):
            d = sh["beats"] * beat
            shots.append({"t0": round(tt, 4), "t1": round(tt + d, 4), "clip": sh["clip"], "src": sh["src"], "k": sh["speed"],
                          "zoom": sh["zoom"], "cx": sh["cx"], "cy": sh["cy"], "fx": {f: 1 for f in sh["fx"]},
                          "section": s["kind"]})
            if s["kind"] == "montage" and i:
                flashes.append((round(tt, 4), 1 if sh["beats"] < 1 else 2, 0.4))
            tt += d
        if s.get("voice"):
            v = lines[s["voice"]]
            lead = 0.45 if s["role"] == "pad" else 0.25
            voices.append({"id": v["id"], "source": v["source"], "start": v["start"], "end": v["end"],
                           "t0": round(t0 + lead, 4), "role": s["role"], "text": v.get("text", ""),
                           "emphasis": v.get("emphasis", [])})
        for txt in s.get("text", []):
            at = t0 + float(txt.get("at_beat", 0)) * beat; st = float(txt.get("stagger_beats", 1)) * beat
            hold = t0 + float(txt["hold_beats"]) * beat if txt.get("hold_beats") else t1
            texts.append({"t_in": [round(at + i * st, 4) for i in range(len(txt["lines"]))], "t_out": round(min(hold, t1) - 0.06, 4),
                          "lines": txt["lines"]})
        if t0 > 0:
            flashes.append((round(t0, 4), 3 if s["role"] in ("main", "end") else 2, 0.7 if s["kind"] in ("title", "end") else 0.5))
        t = t1
    total = t
    # the beat of black before the first pad section (fake-out before the boom)
    tl = {"total": round(total + 0.0, 4), "beat": beat, "bar": bar, "shots": shots, "sections": sections,
          "voices": voices, "texts": texts, "flashes": flashes}
    tl["music"] = arrange_music(sections, music, voices) if music and music.get("file") else []
    end = next(s for s in sections if s["kind"] == "end")
    tl["end_card"] = [end["t0"], end["t1"]]
    title = next((s for s in sections if s["kind"] == "title"), None)
    tl["title"] = [title["t0"], title["t1"]] if title else None
    tl["watermark"] = [title["t1"] if title else sections[0]["t1"], end["t0"]]
    return tl


def arrange_music(sections: list[dict], m: dict, voices: list[dict]) -> list[dict]:
    """Map timeline sections onto song time. Returns segments {t0, t1, from, mode}."""
    bar = m["bar"]
    drop = m.get("drop") if m.get("drop") is not None else m["bar0"] + 4 * bar
    end_song = m.get("end") or (m["duration"] - 4 * bar)
    segs = []
    build = [s for s in sections if s["role"] == "build"]
    pads = [s for s in sections if s["role"] == "pad"]
    mains = [s for s in sections if s["role"] == "main"]
    ends = [s for s in sections if s["role"] == "end"]
    if build:
        b0, b1 = build[0]["t0"], build[-1]["t1"]
        segs.append({"t0": b0, "t1": b1, "from": max(0.0, drop - (b1 - b0)), "mode": "build"})
    if pads:
        p0, p1 = pads[0]["t0"], pads[-1]["t1"]
        if m.get("breakdown"):
            bd_end = m["breakdown"][1]
            segs.append({"t0": p0, "t1": p1, "from": max(0.0, bd_end - (p1 - p0)), "mode": "pad"})
        else:
            segs.append({"t0": p0, "t1": p1, "from": max(0.0, drop - (p1 - p0)), "mode": "pad_lowpass"})
    if mains:
        m0, m1 = mains[0]["t0"], mains[-1]["t1"]
        L = m1 - m0
        skip = end_song - (drop + L)
        skip = round(skip / bar) * bar
        if abs(skip) < bar / 2:
            segs.append({"t0": m0, "t1": m1, "from": drop, "mode": "main"})
        else:
            # hide the jump under the last ducked voice line inside the main stretch, on a bar line
            jt = None
            for v in reversed(voices):
                if v["role"] == "main":
                    mid = v["t0"] + (v["end"] - v["start"]) / 2
                    jt = m0 + round((mid - m0) / bar) * bar; break
            if jt is None or not (m0 < jt < m1):
                jt = m1          # jump exactly at the end card (a bar line)
            segs.append({"t0": m0, "t1": jt, "from": drop, "mode": "main"})
            if jt < m1:
                segs.append({"t0": jt, "t1": m1, "from": drop + (jt - m0) + skip, "mode": "main"})
    if ends:
        e0, e1 = ends[0]["t0"], ends[-1]["t1"]
        segs.append({"t0": e0, "t1": e1, "from": end_song, "mode": "end"})
    for s in segs:
        s["t0"], s["t1"], s["from"] = round(s["t0"], 4), round(s["t1"], 4), round(max(0.0, s["from"]), 4)
    return segs


# ----------------------------------------------------------------------------- rules planner
def rules_plan(catalog: dict, grid: dict, cfg: dict, voice_lines: list[dict] | None = None) -> dict:
    """A deterministic plan used when Claude is unavailable: montage → voice → title →
    chronological showcase with voice lines interleaved → end card."""
    beat, bpb = grid["beat"], grid["beats_per_bar"]; bar = beat * bpb
    clips = sorted(catalog["clips"].values(), key=lambda c: (c.get("original_name", ""), c["id"]))
    if not clips:
        raise ValueError("no clips to plan with")

    def best(c, i=0):
        rv = c.get("review") or {}
        bm = rv.get("best") or []
        if bm:
            m = bm[i % len(bm)]; return float(m[0] if isinstance(m, list) else m.get("start", 0))
        mo = c.get("motion") or []
        if mo:
            j = max(range(len(mo)), key=lambda k: mo[k]); return max(0.0, j * 0.5 - 0.5)
        return c["duration"] * 0.3

    hi_fps = lambda c: c["fps"] >= 50
    voice_lines = voice_lines or []
    sections = []
    pulses_per_cut = 1 if bpb == 4 else 1
    # montage: 2 bars of single-beat cuts, 1 bar of half-beat cuts
    sh = []
    fx_cycle = ["zin", "whip", "rgb", "zin", "spin", "whip"]
    for i in range(2 * bpb):
        c = clips[i % len(clips)]
        sh.append({"clip": c["id"], "src": best(c, i), "beats": pulses_per_cut, "speed": 0.25 if hi_fps(c) else 0.5, "fx": [fx_cycle[i % 6]]})
    for i in range(2 * bpb):
        c = clips[(i + 3) % len(clips)]
        sh.append({"clip": c["id"], "src": best(c, i + 1), "beats": 0.5, "speed": 0.25 if hi_fps(c) else 0.5, "fx": ["zin"]})
    sections.append({"kind": "montage", "bars": 3, "shots": sh, "flash_words": cfg.get("flash_words", [])})
    vl = list(voice_lines)
    rot = {"i": 0}

    def voice_section(v, lead):
        nb = math.ceil((v["end"] - v["start"] + lead + 0.35) / bar)
        shots = []
        for b_ in range(nb):                       # one shot per bar, rotating through the footage
            c = clips[(rot["i"] * 5 + 2) % len(clips)]; rot["i"] += 1
            shots.append({"clip": c["id"], "src": best(c, b_), "beats": bpb, "speed": 1, "fx": ["push"]})
        return {"kind": "voice", "bars": nb, "voice": v["id"], "shots": shots}

    if vl:
        sections.append(voice_section(vl.pop(0), 0.45))
    tc = max(clips, key=lambda c: c["duration"])
    sections.append({"kind": "title", "bars": max(1, round(3.0 / bar)), "shots": [{"clip": tc["id"], "src": best(tc), "beats": 99, "speed": 2 if hi_fps(tc) else 1, "fx": ["shake"]}]})
    target = float(cfg.get("target_seconds", 60))
    used = sum(s["bars"] for s in sections) * bar + 2 * bar
    remaining = max(4 * bar, target - used - sum(math.ceil((v["end"] - v["start"] + 0.6) / bar) * bar for v in vl))
    n_show = max(1, len(vl) + 1)
    per = max(2, round(remaining / n_show / bar))
    idx = 0
    for k in range(n_show):
        shots = []
        for j in range(per * bpb // (2 if bpb == 4 else 3)):
            c = clips[idx % len(clips)]; idx += 1
            shots.append({"clip": c["id"], "src": best(c, j), "beats": 2 if bpb == 4 else 3,
                          "speed": 2 if hi_fps(c) else 1, "fx": ["zin" if j % 2 == 0 else "whip"]})
        sections.append({"kind": "showcase", "bars": per, "shots": shots})
        if vl:
            sections.append(voice_section(vl.pop(0), 0.25))
    ec = clips[-1]
    sections.append({"kind": "end", "bars": 2, "shots": [{"clip": ec["id"], "src": best(ec), "beats": 2 * bpb, "speed": 1, "fx": ["blur", "dark"]}]})
    return {"title": cfg.get("name", "Reel"), "notes": "rules planner (no Claude)", "voice_lines": voice_lines, "sections": sections}
