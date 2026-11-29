"""Project folder layout and configuration (``reel.json``)."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

ASSETS = Path(__file__).parent / "assets"

DEFAULT_CONFIG = {
    "name": "My reel",
    "target_seconds": 60,
    "width": 1080,
    "height": 1920,
    "fps": 30,
    "brief": "",
    "music": None,                    # path relative to the project, e.g. "music/song.mp3"
    "voices": [],                     # [{"id": "sermon", "audio": "voice/sermon.m4a", "transcript": "voice/sermon.srt"}]
    "voice_lines": [],                # fixed lines for the rules planner (Claude picks its own from transcripts)
    "flash_words": [],                # words flickered over the opening montage, e.g. ["WORSHIP", "WORD"]
    "style": {
        "grade": "warm-moody",        # file in assets/grades or a raw ffmpeg filter string
        "accent": [249, 222, 16],     # RGB used for key caption words and highlights
        "target_luma": 78,            # per-shot brightness normalisation target (0-255)
        "allow_fx": ["zin", "whip", "shake", "push", "blur", "dark", "rgb", "spin"],
        "montage_only_fx": ["rgb", "spin"],
    },
    "brand": {
        "watermark": None,            # white PNG with alpha, shown top-right
        "watermark_text": "",
        "title_image": None,          # PNG with alpha for the title slam
        "title_text": "",             # used when there is no title image
        "presenter": "",              # small line under the title, e.g. the church name
        "end_card": {
            "logo": None,             # PNG with alpha (tinted with the accent colour)
            "pills": [],              # [{"icon": "pin"|"clock"|"calendar"|"globe", "lines": ["..."]}]
            "cta": "",
        },
    },
    "claude": {
        "auth": "subscription",       # subscription (your Claude login) | api-key | auto
        "binary": "claude",
        "model": "",                  # empty = Claude Code default; e.g. "opus" or "sonnet"
        "max_turns": 12,
        "review_passes": 1,
        "timeout_s": 900,
    },
    "watch": {"poll_s": 10, "settle_s": 120},
}

VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".webm", ".avi", ".3gp"}


def deep_merge(base: dict, extra: dict) -> dict:
    out = dict(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge(out[k], v)
        else:
            out[k] = v
    return out


@dataclass
class Project:
    root: Path

    def __post_init__(self):
        self.root = Path(self.root).resolve()

    # ---- layout -------------------------------------------------------------
    @property
    def inbox(self): return self.root / "inbox"
    @property
    def media(self): return self.root / "media"
    @property
    def work(self): return self.root / "work"
    @property
    def proxies(self): return self.work / "proxies"
    @property
    def sheets(self): return self.work / "sheets"
    @property
    def analysis(self): return self.work / "analysis"
    @property
    def plans(self): return self.root / "plans"
    @property
    def renders(self): return self.root / "renders"
    @property
    def logs(self): return self.root / "logs"
    @property
    def catalog_path(self): return self.work / "catalog.json"
    @property
    def config_path(self): return self.root / "reel.json"

    def ensure(self):
        for d in (self.inbox, self.media, self.proxies, self.sheets, self.analysis, self.plans, self.renders, self.logs):
            d.mkdir(parents=True, exist_ok=True)
        return self

    # ---- config ---------------------------------------------------------------
    def config(self) -> dict:
        user = json.loads(self.config_path.read_text()) if self.config_path.exists() else {}
        return deep_merge(DEFAULT_CONFIG, user)

    def path(self, rel: str | None) -> Path | None:
        if not rel:
            return None
        p = Path(rel).expanduser()
        if p.is_absolute():
            return p
        p = (self.root / p).resolve()
        if not p.is_relative_to(self.root):
            raise ValueError(f"relative path escapes the project folder: {rel}")
        return p

    # ---- catalog ----------------------------------------------------------------
    def catalog(self) -> dict:
        if self.catalog_path.exists():
            return json.loads(self.catalog_path.read_text())
        return {"clips": {}}

    def save_catalog(self, cat: dict):
        write_json(self.catalog_path, cat)

    # ---- revisions --------------------------------------------------------------
    def revisions(self) -> list[int]:
        revs = []
        for p in self.plans.glob("rev-*.json"):
            m = re.fullmatch(r"rev-(\d{4})\.json", p.name)
            if m:
                revs.append(int(m.group(1)))
        return sorted(revs)

    def plan_path(self, rev: int) -> Path:
        return self.plans / f"rev-{rev:04d}.json"

    def render_path(self, rev: int, suffix="mp4") -> Path:
        return self.renders / f"rev-{rev:04d}.{suffix}"

    def latest_plan(self) -> tuple[int, dict] | tuple[None, None]:
        revs = self.revisions()
        if not revs:
            return None, None
        return revs[-1], json.loads(self.plan_path(revs[-1]).read_text())


def write_json(path: Path, data, indent=1):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=indent, ensure_ascii=False))
    os.replace(tmp, path)


def grade_filter(cfg: dict) -> str:
    g = cfg["style"].get("grade") or ""
    f = ASSETS / "grades" / f"{g}.txt"
    if f.exists():
        return f.read_text().strip()
    return g  # raw ffmpeg filter string (or empty)
