"""Shot decoding and per-shot effects.

Each shot is decoded by its own ffmpeg process (crop for zoom, scale with 10 % headroom,
colour grade), then transformed per output frame with sub-pixel affine warps so push-ins,
punch-ins, whips, shakes and spins stay smooth.
"""
from __future__ import annotations

import subprocess

import cv2
import numpy as np

from .gfx import eio, eo

HEADROOM = 1.1


class ShotReader:
    def __init__(self, shot: dict, src_path: str, fps_src: float, lowres: bool, grade: str, W: int, H: int):
        self.shot, self.fps = shot, fps_src
        self.PW, self.PH = int(W * HEADROOM) // 2 * 2, int(H * HEADROOM) // 2 * 2
        span = (shot["t1"] - shot["t0"]) / shot["k"] + 0.15
        z, cx, cy = shot["zoom"], shot["cx"], shot["cy"]
        vf = []
        if z > 1.001:
            vf.append(f"crop=w=iw/{z}:h=ih/{z}:x='min(max({cx}*iw-ow/2,0),iw-ow)':y='min(max({cy}*ih-oh/2,0),ih-oh)'")
        vf.append(f"scale={self.PW}:{self.PH}:force_original_aspect_ratio=increase:flags=lanczos,crop={self.PW}:{self.PH}")
        if lowres:
            vf.append("unsharp=5:5:0.8:5:5:0.0")
        if grade:
            vf.append(grade)
        self.p = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{shot['src']:.3f}", "-t", f"{span:.3f}",
                                   "-i", src_path, "-vf", ",".join(vf), "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        self.idx, self.frame, self.prev = -1, None, None
        self.nbytes = self.PW * self.PH * 3
        # slowed footage below 50 fps gets frame blending, so motion stays fluid instead of stuttering
        self.blend = shot["k"] > 1 and fps_src < 50

    def _advance_to(self, i: int):
        while self.idx < i:
            buf = self.p.stdout.read(self.nbytes)
            if len(buf) < self.nbytes:
                return False
            self.prev, self.frame = self.frame, np.frombuffer(buf, np.uint8).reshape(self.PH, self.PW, 3)
            self.idx += 1
        return True

    def get(self, trel: float):
        pos = trel / self.shot["k"] * self.fps
        if not self.blend:
            self._advance_to(int(pos + 1e-6))
            return self.frame
        i = int(pos); frac = pos - i
        ok = self._advance_to(i + 1)          # keep frames i (prev) and i+1 (frame)
        if not ok or self.prev is None or frac < 0.02:
            return self.prev if (ok and self.prev is not None and frac < 0.02) else self.frame
        return cv2.addWeighted(self.prev, 1 - frac, self.frame, frac, 0)

    def close(self):
        try:
            self.p.stdout.close(); self.p.kill(); self.p.wait(timeout=5)
        except Exception:
            pass


_RNG = np.random.default_rng(3)


def shot_frame(shot: dict, reader: ShotReader, t: float, W: int, H: int, fps: int, extra: dict | None = None) -> np.ndarray:
    """Render one output frame of a shot with its effects. ``extra`` adds section treatments
    (title: darken + soft blur; end card: heavy blur + dark; black beat)."""
    fx = dict(shot["fx"]); fx.update(extra or {})
    if fx.get("black"):
        return np.zeros((H, W, 3), np.uint8)
    trel = t - shot["t0"]; D = max(1e-3, shot["t1"] - shot["t0"])
    src = reader.get(trel)
    if src is None:
        return np.zeros((H, W, 3), np.uint8)
    PW, PH = reader.PW, reader.PH
    fi = int(round(trel * fps))
    push = 0.06 if fx.get("push") else 0.03
    z = 1 + push * eio(trel / D)
    ang = 0.0; dx = dy = 0.0; extra_s = 1.0
    if fx.get("spin") and fi < 8:
        u = eo(fi / 8); ang = 90 * (1 - u); extra_s = 1 + 0.45 * (1 - u)
    if fx.get("shake") and fi < 12:
        a = 26 * (1 - fi / 12) ** 2; dx, dy = _RNG.uniform(-a, a), _RNG.uniform(-a, a)
    if fx.get("whip") and fi < 6:
        dx += 420 * (1 - eo(fi / 6))
    zin = 0.0
    if fx.get("zin") and fi < 6:
        zin = 0.22 * (1 - fi / 6) ** 2; extra_s *= 1 + 0.10 * (1 - eo(fi / 6))
    sc = (W / PW) * z * extra_s

    def M(scale):
        m = cv2.getRotationMatrix2D((PW / 2, PH / 2), ang, scale)
        m[0, 2] += W / 2 - PW / 2 + dx; m[1, 2] += H / 2 - PH / 2 + dy
        return m

    if zin > 0:
        acc = np.zeros((H, W, 3), np.float32)
        for j in range(6):
            acc += cv2.warpAffine(src, M(sc * (1 + zin * j / 6)), (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        out = (acc / 6).astype(np.uint8)
    else:
        out = cv2.warpAffine(src, M(sc), (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
    if fx.get("whip") and fi < 6:
        L = int(150 * (1 - fi / 6)) | 1
        if L > 3:
            out = cv2.filter2D(out, -1, np.full((1, L), 1 / L, np.float32))
    if fx.get("spin") and fi < 8:
        out = cv2.GaussianBlur(out, (0, 0), 6 * (1 - fi / 8) + 0.1)
    blur = fx.get("blur")
    if blur:
        sg = 3.0 if blur is True or blur == 1 else float(blur)
        out = cv2.GaussianBlur(out, (0, 0), sg)
    if fx.get("rgb") and fi < 4:
        s = int(14 * (1 - fi / 4)); out = out.copy()
        out[..., 0] = np.roll(out[..., 0], -s, 1); out[..., 2] = np.roll(out[..., 2], s, 1)
    return out


def normalize_luma(shot: dict, frame: np.ndarray, target: float) -> np.ndarray:
    """Match every shot's brightness to ``target`` (gain measured on the shot's first frame)."""
    if shot.get("no_norm"):
        return frame
    if "gain" not in shot:
        m = float(cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY).mean())
        shot["gain"] = min(1.3, max(0.72, target / max(m, 1.0)))
    return cv2.convertScaleAbs(frame, alpha=shot["gain"])
