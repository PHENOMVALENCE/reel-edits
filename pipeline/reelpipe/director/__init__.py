"""The director: Claude Code steps that look at the footage and write the edit.

1. ``review_clips``  reads contact sheets and fills in each clip's review (shot type, moment,
                     quality, best moments, crop). Runs on new clips as they arrive.
2. ``plan_edit``     writes (or revises) the EDL from the catalog, music grid, transcripts,
                     brief and brand.
3. ``critique``      reads a contact strip of the rendered draft and either approves it or
                     returns a revised EDL.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..media import stack_sheets
from ..project import Project, write_json
from . import schemas
from .claude import ClaudeError, run_step

__all__ = ["review_clips", "plan_edit", "critique", "ClaudeError"]


def _rel(proj: Project, p: Path) -> str:
    return str(Path(p).resolve().relative_to(proj.root))


def review_clips(proj: Project, cfg: dict, ids: list[str], batch=12, log=print) -> list[str]:
    cat = proj.catalog()
    done = []
    for i in range(0, len(ids), batch):
        group = [cid for cid in ids[i:i + batch] if cid in cat["clips"]]
        if not group:
            continue
        sheets = stack_sheets([proj.sheets / f"{cid}.png" for cid in group], proj.sheets / f"review_{group[0]}.png")
        facts = [{k: cat["clips"][cid][k] for k in ("id", "original_name", "duration", "fps", "width", "height", "lowres", "has_audio", "motion")}
                 for cid in group]
        prompt = (
            "Review new raw clips for the reel.\n"
            f"Read these contact sheet images: {', '.join(_rel(proj, s) for s in sheets)}.\n"
            "Each row is one clip: a header with the clip id and original file name, then 12 evenly spaced frames, "
            "each stamped with its time in the clip (top-left, yellow).\n"
            f"Clip facts (duration s, fps, size, motion per 0.5 s): {json.dumps(facts)}\n"
            f"Project brief: {cfg.get('brief') or '(none)'}\n"
            "For every clip return: shot type, subject, a one-line description, which moment of the event it shows, "
            "quality 1-5, usable true/false with issues, 1-3 best moments (start/end seconds inside the clip, label, "
            "energy, hero=true for slow-motion-worthy peaks), and a crop (zoom/cx/cy) "
            "that frames the subject in 9:16 when the shot is wide."
        )
        out = run_step("review", prompt, schemas.CATALOG, proj.root, cfg, proj.logs)
        cat = proj.catalog()
        for r in out.get("clips", []):
            if r.get("id") in cat["clips"]:
                cat["clips"][r["id"]]["review"] = r; done.append(r["id"])
        proj.save_catalog(cat)
        log(f"reviewed {len(group)} clips")
    return done


def _voice_brief(proj: Project, cfg: dict) -> str:
    out = []
    for v in cfg.get("voices", []):
        t = v.get("transcript")
        tpath = proj.path(t) if t else None
        status = f"transcript at {t}" if tpath and tpath.exists() else "no transcript (do not add voice lines from it)"
        out.append(f"- source '{v['id']}': audio {v.get('audio')}, {status}")
    return "\n".join(out) or "- none (plan without voice lines)"


def plan_edit(proj: Project, cfg: dict, music: dict, previous: tuple[int, dict] | None = None, feedback: str = "") -> dict:
    grid = (f"beat {music['beat']} s, {music['beats_per_bar']} beats per bar, bar {music['bar']} s "
            f"({music['bpm']} pulses/min)")
    if music.get("file"):
        grid += (f". Song anchors: drop at {music['drop']} s, quiet breakdown {music['breakdown']} s, groove ends at "
                 f"{music['end']} s. The renderer maps the song onto your sections automatically.")
    else:
        grid += ". No music track: plan on this grid anyway (cuts stay rhythmic)."
    brand = cfg["brand"]
    prompt = (
        f"Plan the edit of '{cfg['name']}' as an EDL. Target length about {cfg['target_seconds']} s.\n"
        f"Brief: {cfg.get('brief') or '(none)'}\n"
        f"Read the clip catalog: {_rel(proj, proj.catalog_path)} (clip ids, facts and your earlier reviews).\n"
        f"Music grid: {grid}\n"
        f"Voice sources:\n{_voice_brief(proj, cfg)}\n"
        f"Brand: title {'image' if brand.get('title_image') else 'text: ' + repr(brand.get('title_text'))}; "
        f"end card is rendered from brand settings (you only pick its background clip).\n"
    )
    if previous:
        rev, plan = previous
        prompt += (f"This is a revision. The previous plan is {_rel(proj, proj.plan_path(rev))}. Keep what works and fold in "
                   "clips that are not in it yet where they make the story better.\n")
    if feedback:
        prompt += f"Feedback to address: {feedback}\n"
    prompt += "Follow the house style and hard rules in your instructions. Return the full EDL."
    return run_step("plan", prompt, schemas.EDL, proj.root, cfg, proj.logs)


def critique(proj: Project, cfg: dict, rev: int, strips: list[Path], fixes: list[str]) -> dict:
    prompt = (
        f"Review draft rev {rev} of the reel before it ships.\n"
        f"Read the plan {_rel(proj, proj.plan_path(rev))} and these frame strips of the rendered draft: "
        f"{', '.join(_rel(proj, s) for s in strips)} (each frame is stamped with its time in the reel and section).\n"
        f"The validator already made these fixes: {json.dumps(fixes) if fixes else 'none'}.\n"
        "Check the hook, pacing, story order, framing (faces cut off, empty frames), repeated shots, caption "
        "legibility, colour consistency and the end card. If it is good, return verdict 'ship'. Otherwise return "
        "verdict 'revise' with the issues and a full corrected plan."
    )
    return run_step("critique", prompt, schemas.REVIEW, proj.root, cfg, proj.logs)
