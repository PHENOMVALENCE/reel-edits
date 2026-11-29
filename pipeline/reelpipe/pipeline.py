"""Orchestration: ingest → review → analyse → plan → critique → render → mix → QC."""
from __future__ import annotations

import json
import time
from pathlib import Path

from . import director
from .ingest import ingest, pending_files
from .media import probe, run, sha256
from .mix import mix
from .music import analyse as analyse_music, default_grid
from .plan import build_timeline, normalize, rules_plan
from .project import Project, write_json
from .render import Renderer, attach_captions
from .speech import _norm, align, load_transcript, words_of


# ----------------------------------------------------------------------------- analysis
def music_analysis(proj: Project, cfg: dict, log=print) -> dict:
    mp = proj.path(cfg.get("music"))
    if not mp:
        return default_grid()
    if not mp.exists():
        raise FileNotFoundError(f"music file not found: {mp}")
    cache = proj.analysis / "music.json"
    digest = sha256(mp, limit=8 << 20)
    if cache.exists():
        m = json.loads(cache.read_text())
        if m.get("sha") == digest:
            return m
    log(f"analysing music {mp.name} ...")
    m = analyse_music(mp); m["sha"] = digest
    write_json(cache, m)
    log(f"music: {m['bpm']} pulses/min, {m['beats_per_bar']}/bar, drop {m['drop']}s, breakdown {m['breakdown']}, end {m['end']}s")
    return m


def voice_sources(proj: Project, cfg: dict) -> dict:
    out = {}
    for v in cfg.get("voices", []):
        out[v["id"]] = {"path": proj.path(v["audio"]), "transcript": proj.path(v.get("transcript")) if v.get("transcript") else None}
    for cid, c in proj.catalog()["clips"].items():
        if c.get("has_audio"):
            out[f"clip:{cid}"] = {"path": proj.media / c["file"], "transcript": proj.analysis / f"transcript-{cid}.json"}
    return out


def refine_voice_lines(proj: Project, edl: dict, sources: dict, log=print) -> list[str]:
    """Locate each line's exact words inside its window and time every word."""
    notes = []
    for v in edl.get("voice_lines", []):
        src = sources.get(v["source"])
        if not src or not src["path"] or not Path(src["path"]).exists():
            raise ValueError(f"voice line {v['id']}: unknown or missing source '{v['source']}'")
        start, end = float(v["start"]), float(v["end"])
        want = [_norm(w) for w in words_of(v["text"]) if _norm(w)]
        # candidate windows, tightest first: the director's text, the transcript cues inside the
        # window, then the cues touching it
        cands = []
        if v.get("window_text"):
            cands.append((start, end, v["window_text"]))
        if src.get("transcript") and Path(src["transcript"]).exists():
            segs = load_transcript(Path(src["transcript"]))
            inner = [s_ for s_ in segs if s_["start"] >= start - 0.3 and s_["end"] <= end + 0.3]
            touch = [s_ for s_ in segs if s_["end"] > start + 0.2 and s_["start"] < end - 0.2]
            for group in (inner, touch):
                if group:
                    cands.append((min(start, group[0]["start"]), max(end, group[-1]["end"]), " ".join(s_["text"] for s_ in group)))
        cands.append((start, end, v["text"]))
        words = exact = hit = None
        for (a_, b_, txt_) in cands:
            ws, ex = align(Path(src["path"]), a_, b_, txt_)
            norm = [_norm(w["w"]) for w in ws]
            h = next((i for i in range(len(norm) - len(want) + 1) if norm[i:i + len(want)] == want), None)
            if h is not None and (ex or words is None):
                words, exact, hit = ws, ex, h
                if ex:
                    break
        if hit is None:
            raise ValueError(f"voice line {v['id']}: its text was not found in the transcript window {start:.1f}-{end:.1f}s")
        sel = words[hit:hit + len(want)]
        # keep the display spelling and punctuation from the requested text
        display = [tok for tok in v["text"].split() if _norm(tok)]
        if len(display) == len(sel):
            for w, disp in zip(sel, display):
                w["w"] = disp
        v["start"] = round(max(0.0, sel[0]["t"] - 0.08), 3)
        v["end"] = round(sel[-1]["end"] + 0.12, 3)
        v["words"] = sel; v["aligned"] = exact
        if not exact:
            notes.append(f"{v['id']}: word timing approximate (install reelpipe[align] for exact captions)")
        log(f"voice {v['id']}: {v['end'] - v['start']:.1f}s '{v['text'][:60]}'" + ("" if exact else " (approximate timing)"))
    return notes


# ----------------------------------------------------------------------------- plan + render
def make_plan(proj: Project, cfg: dict, music: dict, planner="claude", feedback="", log=print) -> tuple[int, dict, list[str]]:
    prev = proj.latest_plan()
    prev = prev if prev[0] else None
    if planner == "claude":
        edl = director.plan_edit(proj, cfg, music, prev, feedback)
        fixes = refine_voice_lines(proj, edl, voice_sources(proj, cfg), log)
    else:
        # time the configured lines first so the rules planner sizes sections from real lengths
        lines = {"voice_lines": json.loads(json.dumps(cfg.get("voice_lines") or []))}
        fixes = refine_voice_lines(proj, lines, voice_sources(proj, cfg), log)
        edl = rules_plan(proj.catalog(), music, cfg, lines["voice_lines"])
    edl, nfix = normalize(edl, proj.catalog(), music, cfg)
    fixes += nfix
    rev = (proj.revisions() or [0])[-1] + 1
    edl["meta"] = {"rev": rev, "planner": planner, "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "fixes": fixes,
                   "clips": sorted(proj.catalog()["clips"])}
    write_json(proj.plan_path(rev), edl)
    log(f"plan rev {rev} ({planner}): {len(edl['sections'])} sections, {sum(len(s['shots']) for s in edl['sections'])} shots"
        + (f", {len(fixes)} fixes" if fixes else ""))
    return rev, edl, fixes


def timeline_for(proj: Project, edl: dict, music: dict, cfg: dict) -> dict:
    tl = build_timeline(edl, proj.catalog(), music, cfg)
    return attach_captions(tl, {v["id"]: v.get("words") for v in edl["voice_lines"]})


def render_rev(proj: Project, cfg: dict, rev: int, music: dict, log=print) -> Path:
    edl = json.loads(proj.plan_path(rev).read_text())
    tl = timeline_for(proj, edl, music, cfg)
    write_json(proj.renders / f"rev-{rev:04d}.timeline.json", tl)
    audio = proj.renders / f"rev-{rev:04d}.wav"
    srcs = voice_sources(proj, cfg)
    mix(tl, proj.path(cfg.get("music")), {v["id"]: srcs[v["source"]] for v in tl["voices"]}, audio)
    out = proj.render_path(rev)
    Renderer(proj, tl, cfg).render(out, audio, progress=log)
    audio.unlink(missing_ok=True)
    return out


def critique_loop(proj: Project, cfg: dict, rev: int, edl: dict, fixes: list[str], music: dict, log=print) -> tuple[int, dict]:
    for _ in range(int(cfg["claude"].get("review_passes", 1))):
        tl = timeline_for(proj, edl, music, cfg)
        r = Renderer(proj, tl, cfg)
        times = r.review_times(); strips = []
        rdir = proj.work / "review"; rdir.mkdir(parents=True, exist_ok=True)
        for k in range(0, len(times), 24):
            strips.append(r.stills(times[k:k + 24], rdir / f"rev-{rev:04d}-{k // 24 + 1}.png"))
        verdict = director.critique(proj, cfg, rev, strips, fixes)
        write_json(proj.plans / f"rev-{rev:04d}.review.json", verdict)
        log(f"critique rev {rev}: {verdict['verdict']} ({len(verdict.get('issues', []))} issues)")
        if verdict["verdict"] == "ship" or not verdict.get("plan"):
            break
        new = verdict["plan"]
        fixes = refine_voice_lines(proj, new, voice_sources(proj, cfg), log)
        edl, nfix = normalize(new, proj.catalog(), music, cfg); fixes += nfix
        rev += 1
        edl["meta"] = {"rev": rev, "planner": "claude-critique", "created": time.strftime("%Y-%m-%dT%H:%M:%S"), "fixes": fixes,
                       "clips": sorted(proj.catalog()["clips"])}
        write_json(proj.plan_path(rev), edl)
    return rev, edl


def qc(proj: Project, cfg: dict, out: Path) -> dict:
    info = probe(out)
    loud = run(["ffmpeg", "-hide_banner", "-i", str(out), "-af", "ebur128=peak=true", "-f", "null", "-"]).stderr.decode(errors="replace")
    import re
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", loud)
    lufs = float(m[-1]) if m else None
    target = float(cfg["target_seconds"])
    warnings = []
    if abs(info["duration"] - target) > 0.25 * target:
        warnings.append(f"length {info['duration']:.1f}s is far from the {target:.0f}s target")
    if (info["width"], info["height"]) != (cfg["width"], cfg["height"]):
        warnings.append(f"size {info['width']}x{info['height']} != {cfg['width']}x{cfg['height']}")
    if lufs is not None and not (-16.5 <= lufs <= -11.5):
        warnings.append(f"loudness {lufs} LUFS outside -16.5..-11.5")
    if not info["has_audio"]:
        warnings.append("no audio stream")
    rep = {"file": out.name, "duration": info["duration"], "size": [info["width"], info["height"]], "fps": info["fps"],
           "lufs": lufs, "warnings": warnings}
    write_json(out.with_suffix(".qc.json"), rep)
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(out), "-vf", "fps=1.5,scale=110:-1,tile=14x8",
         "-frames:v", "1", str(out.with_suffix(".sheet.png"))])
    return rep


def cycle(proj: Project, planner="claude", feedback="", log=print) -> Path | None:
    """One full pass. Returns the rendered file, or None when there is nothing to edit."""
    cfg = proj.config(); proj.ensure()
    new = ingest(proj, log=log)
    cat = proj.catalog()
    if not cat["clips"]:
        log("no clips yet: drop files into inbox/"); return None
    unreviewed = [cid for cid, c in cat["clips"].items() if not c.get("review")]
    if planner == "claude" and unreviewed:
        director.review_clips(proj, cfg, unreviewed, log=log)
    music = music_analysis(proj, cfg, log)
    rev, edl, fixes = make_plan(proj, cfg, music, planner, feedback, log)
    if planner == "claude" and cfg["claude"].get("review_passes", 1):
        rev, edl = critique_loop(proj, cfg, rev, edl, fixes, music, log)
    out = render_rev(proj, cfg, rev, music, log)
    rep = qc(proj, cfg, out)
    log(f"rendered {out.relative_to(proj.root)}: {rep['duration']:.1f}s, {rep['lufs']} LUFS"
        + ("" if not rep["warnings"] else f"; warnings: {'; '.join(rep['warnings'])}"))
    return out


def watch(proj: Project, planner="claude", log=print):
    """Keep editing as clips arrive: when the inbox has new files and nothing new has arrived for
    ``watch.settle_s`` seconds, run a cycle and publish a new revision."""
    cfg = proj.config(); proj.ensure()
    poll, settle = cfg["watch"]["poll_s"], cfg["watch"]["settle_s"]
    lock = proj.root / ".reel.lock"
    if lock.exists() and time.time() - lock.stat().st_mtime < 6 * 3600:
        raise RuntimeError(f"another watcher holds {lock}; delete it if that process is gone")
    lock.write_text(str(time.time()))
    log(f"watching {proj.inbox} (settle {settle}s). Ctrl+C to stop.")
    last_sig, last_change = None, time.time()
    try:
        while True:
            files = pending_files(proj)
            sig = tuple((p.name, p.stat().st_size) for p in files)
            if sig != last_sig:
                last_sig, last_change = sig, time.time()
            if files and time.time() - last_change >= settle:
                log(f"{len(files)} new clip(s) settled; editing ...")
                try:
                    cycle(proj, planner, log=log)
                except Exception as e:   # keep watching; the failure is logged for the next attempt
                    log(f"cycle failed: {e}")
                    (proj.logs / f"error-{time.strftime('%Y%m%d-%H%M%S')}.txt").write_text(repr(e))
                last_sig = None
            lock.write_text(str(time.time()))
            time.sleep(poll)
    finally:
        lock.unlink(missing_ok=True)
