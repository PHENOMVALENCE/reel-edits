"""Render a timeline to MP4 (or to preview stills)."""
from __future__ import annotations

import subprocess
from copy import deepcopy
from pathlib import Path

import cv2
import numpy as np

from ..project import Project, grade_filter
from ..speech import chunk_words
from .fx import ShotReader, normalize_luma, shot_frame
from .overlays import Overlays


def prepare(tl: dict, catalog: dict) -> dict:
    """Section treatments that the plan does not spell out."""
    tl = deepcopy(tl)
    secs = tl["sections"]
    for i, s in enumerate(secs):
        nxt = secs[i + 1] if i + 1 < len(secs) else None
        if s["role"] == "build" and nxt and nxt["role"] == "pad":
            # a beat of black before the boom (the montage cuts off right before the drop)
            last = max((sh for sh in tl["shots"] if sh["t0"] < s["t1"] <= sh["t1"] + 1e-6), key=lambda sh: sh["t0"])
            cut = s["t1"] - tl["beat"]
            if last["t0"] < cut:
                black = dict(last, t0=round(cut, 4), fx={"black": 1}, no_norm=True)
                last["t1"] = round(cut, 4)
                tl["shots"].insert(tl["shots"].index(last) + 1, black)
            else:
                last["fx"] = {"black": 1}; last["no_norm"] = True
    for sh in tl["shots"]:
        if sh["section"] == "title":
            sh["post_dark"] = 0.5; sh["fx"].setdefault("blur", 3.5); sh["no_norm"] = True
            sh["fx"]["shake"] = 1
        elif sh["section"] == "end":
            sh["fx"] = {"blur": 22.0, "push": 1}; sh["post_dark"] = 0.42; sh["no_norm"] = True
        elif sh["fx"].pop("dark", None):
            sh["post_dark"] = 0.85
    tl["shots"].sort(key=lambda sh: sh["t0"])
    return tl


def attach_captions(tl: dict, voice_words: dict) -> dict:
    """Map each voice line's aligned words (source seconds) onto the reel timeline."""
    caps = []
    for v in tl["voices"]:
        words = voice_words.get(v["id"])
        if not words:
            continue
        off = v["t0"] - v["start"]
        emph = {e.lower().strip(".,!?") for e in v.get("emphasis", [])}
        chunks = chunk_words(words, emph)
        for ch in chunks:
            ch["t0"] = round(ch["t0"] + off, 3); ch["t1"] = round(ch["t1"] + off, 3)
            for w in ch["words"]:
                w["tl"] = round(w["t"] + off, 3)
        # never let a caption run past its section
        sec_end = next((s["t1"] for s in tl["sections"] if s["t0"] <= v["t0"] < s["t1"]), tl["total"])
        for ch in chunks:
            ch["t1"] = min(ch["t1"], sec_end - 0.08)
        caps.append({"id": v["id"], "chunks": [c for c in chunks if c["t1"] > c["t0"]]})
    tl["captions"] = caps
    return tl


class Renderer:
    def __init__(self, proj: Project, tl: dict, cfg: dict):
        self.proj, self.cfg = proj, cfg
        self.cat = proj.catalog()["clips"]
        self.tl = prepare(tl, self.cat)
        self.W, self.H, self.fps = cfg["width"], cfg["height"], cfg["fps"]
        self.grade = grade_filter(cfg)
        self.ov = Overlays(self.tl, cfg, proj.path, self.W, self.H)
        self.target = float(cfg["style"].get("target_luma", 78))

    def shot_at(self, t):
        for sh in self.tl["shots"]:
            if sh["t0"] <= t < sh["t1"]:
                return sh
        return self.tl["shots"][-1]

    def reader(self, sh):
        c = self.cat[sh["clip"]]
        return ShotReader(sh, str(self.proj.media / c["file"]), c["fps"], c.get("lowres", False), self.grade, self.W, self.H)

    def frame(self, sh, rd, t):
        f = shot_frame(sh, rd, t, self.W, self.H, self.fps)
        if not sh["fx"].get("black"):
            f = normalize_luma(sh, f, self.target)
        if sh.get("post_dark"):
            f = cv2.convertScaleAbs(f, alpha=sh["post_dark"])
        f = f.copy(); self.ov.draw(f, t)
        return f

    def render(self, out: Path, audio: Path | None, crf=20, progress=print):
        args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
                "-s", f"{self.W}x{self.H}", "-r", str(self.fps), "-i", "-"]
        if audio:
            args += ["-i", str(audio)]
        args += ["-c:v", "libx264", "-preset", "medium", "-crf", str(crf), "-pix_fmt", "yuv420p", "-profile:v", "high"]
        if audio:
            args += ["-c:a", "aac", "-b:a", "256k", "-shortest"]
        args += ["-movflags", "+faststart", str(out)]
        enc = subprocess.Popen(args, stdin=subprocess.PIPE)
        cur = rd = None
        n_total = int(round(self.tl["total"] * self.fps))
        try:
            for n in range(n_total):
                t = n / self.fps; sh = self.shot_at(t)
                if sh is not cur:
                    if rd:
                        rd.close()
                    cur, rd = sh, self.reader(sh)
                enc.stdin.write(self.frame(sh, rd, t).tobytes())
                if n % 150 == 0:
                    progress(f"render {n}/{n_total} frames")
        finally:
            if rd:
                rd.close()
            enc.stdin.close(); enc.wait()
        if enc.returncode:
            raise RuntimeError("ffmpeg encode failed")
        return out

    def stills(self, times: list[float], out: Path, per_row=8, size=(270, 480)) -> Path:
        ims = []
        for t in times:
            sh = self.shot_at(t); rd = self.reader(sh)
            try:
                f = self.frame(sh, rd, t)
            finally:
                rd.close()
            im = cv2.resize(f, size, interpolation=cv2.INTER_AREA)
            sec = next((s["kind"] for s in self.tl["sections"] if s["t0"] <= t < s["t1"]), "")
            cv2.putText(im, f"{t:.1f}s {sec}", (6, 22), cv2.FONT_HERSHEY_SIMPLEX, .55, (0, 255, 255), 2)
            ims.append(im)
        blank = np.zeros_like(ims[0])
        rows = [np.hstack(ims[i:i + per_row] + [blank] * (per_row - len(ims[i:i + per_row]))) for i in range(0, len(ims), per_row)]
        cv2.imwrite(str(out), np.vstack(rows))
        return out

    def review_times(self) -> list[float]:
        ts = [round((sh["t0"] + sh["t1"]) / 2, 2) for sh in self.tl["shots"] if sh["t1"] - sh["t0"] >= 0.6]
        for cap in self.tl.get("captions", []):
            ts += [round(ch["t1"] - 0.15, 2) for ch in cap["chunks"]]
        ts += [self.tl["end_card"][0] + 1.6]
        return sorted(set(ts))[:48]
