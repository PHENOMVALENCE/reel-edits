"""Section overlays: montage words, letterbox, title slam, kinetic text, captions, watermark
and the end card."""
from __future__ import annotations

import functools

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .gfx import (F_DISPLAY, F_SANS, F_SERIF_I, WHITE, blend, clamp, eio, eo, eoe, fill, leak_img, particles, pop, png,
                  text_img)


class Overlays:
    def __init__(self, tl: dict, cfg: dict, proj_path, W: int, H: int):
        self.tl, self.cfg, self.W, self.H = tl, cfg, W, H
        self.accent = tuple(cfg["style"]["accent"])
        b = cfg["brand"]
        self.title_img = str(proj_path(b["title_image"])) if b.get("title_image") else None
        self.title_text = b.get("title_text") or cfg.get("name", "")
        self.presenter = b.get("presenter", "")
        self.watermark = str(proj_path(b["watermark"])) if b.get("watermark") else None
        self.watermark_text = b.get("watermark_text", "")
        ec = b.get("end_card", {})
        self.end_logo = str(proj_path(ec["logo"])) if ec.get("logo") else None
        self.end_pills = ec.get("pills", [])
        self.end_cta = ec.get("cta", "")

    # -------------------------------------------------------------------- styles
    def styled(self, text, style, size_scale=1.0):
        A = self.accent
        if style == "key":
            return text_img(text.upper(), F_DISPLAY, int(150 * size_scale), A, 5, glow=16, glowc=A)
        if style == "italic":
            return text_img(text, F_SERIF_I, int(96 * size_scale), WHITE)
        if style == "small":
            return text_img(text.upper(), F_SANS, int(30 * size_scale), WHITE, 8, "SemiBold")
        return text_img(text.upper(), F_SANS, int(64 * size_scale), WHITE, 12, "Bold")

    def title_graphic(self, width=900):
        if self.title_img:
            return png(self.title_img, width, glow=24, glowc=self.accent)
        words = self.title_text.upper().split()
        # stack the title into up to three lines in the display face
        lines, cur = [], ""
        for w in words:
            if len(cur) + len(w) > 12 and cur:
                lines.append(cur); cur = w
            else:
                cur = (cur + " " + w).strip()
        lines.append(cur)
        ims = [text_img(l, F_DISPLAY, 190, self.accent, 4, glow=18, glowc=self.accent) for l in lines[:3]]
        wmax = max(i.size[0] for i in ims); h = sum(i.size[1] for i in ims) - 20 * (len(ims) - 1)
        out = Image.new("RGBA", (wmax, h), (0, 0, 0, 0)); y = 0
        for i in ims:
            out.alpha_composite(i, ((wmax - i.size[0]) // 2, y)); y += i.size[1] - 20
        if out.size[0] > width:
            out = out.resize((width, int(out.size[1] * width / out.size[0])), Image.LANCZOS)
        return out

    # -------------------------------------------------------------------- draw
    def draw(self, f: np.ndarray, t: float):
        W, H, tl = self.W, self.H, self.tl
        for s in tl["sections"]:
            if not (s["t0"] <= t < s["t1"]):
                continue
            if s["kind"] == "montage":
                self.montage(f, t, s)
            if s.get("letterbox"):
                rel = t - s["t0"]; bh = int(150 * eo(rel / 0.4) * clamp((s["t1"] - t) / 0.2))
                if bh > 0:
                    f[:bh] = 0; f[H - bh:] = 0
        if tl["title"] and tl["title"][0] <= t < tl["title"][1]:
            self.title(f, t, *tl["title"])
        for tx in tl["texts"]:
            if tx["t_in"][0] <= t <= tx["t_out"]:
                self.kinetic(f, t, tx)
        self.captions(f, t)
        e0, e1 = tl["end_card"]
        if t >= e0:
            self.end_card(f, t - e0, e1 - e0)
        w0, w1 = tl["watermark"]
        if w0 <= t < w1 and (self.watermark or self.watermark_text):
            a = clamp((t - w0) / .3) * clamp((w1 - t) / .15) * 0.92
            x = W - 70
            if self.watermark:
                ic = png(self.watermark, 62); blend(f, ic, x - ic.size[0] / 2, 110, a); x -= ic.size[0] + 16
            if self.watermark_text:
                tx = text_img(self.watermark_text.upper(), F_SANS, 24, WHITE, 5, "Bold"); blend(f, tx, x - tx.size[0] / 2, 110, a)
        from .gfx import flash_alpha
        fa = max([flash_alpha(t, at, n, s, self.cfg["fps"]) for at, n, s in tl["flashes"]] + [0])
        if fa:
            fill(f, (255, 248, 235), fa)

    def montage(self, f, t, s):
        words = s.get("flash_words") or []
        if t - s["t0"] < 0.25:
            fill(f, (0, 0, 0), 1 - (t - s["t0"]) / 0.25)
        if not words:
            return
        shots = [sh for sh in self.tl["shots"] if sh["section"] == "montage" and s["t0"] <= sh["t0"] < s["t1"] and not sh["fx"].get("black")]
        for i, sh in enumerate(shots):
            if sh["t0"] <= t < sh["t1"]:
                wd = words[i % len(words)]
                al, sc = pop(t, sh["t0"], sh["t1"] - 0.02, dur_in=0.06, dur_out=0.04, s0=1.25)
                col = self.accent if (i % 2 and sh["t1"] - sh["t0"] < 0.3) else WHITE
                blend(f, text_img(wd.upper(), F_DISPLAY, 190 if len(wd) < 9 else 160, col, 6), self.W / 2, self.H / 2, al, sc)

    def title(self, f, t, t0, t1):
        rel, D = t - t0, t1 - t0
        blend(f, leak_img(), 200 + 700 * eio(rel / D), 600, alpha=.2, mode="add")
        particles(f, t, t0, 0.6, self.accent)
        u = rel / 0.42; out = clamp((rel - (D - 0.3)) / 0.3); sc = (1 + 0.35 * (1 - eoe(u))) * (1 + 0.12 * out)
        g = self.title_graphic()
        blend(f, g, self.W / 2, 900, clamp(u * 2) * (1 - out), sc)
        s = clamp((rel - 0.55) / 0.8)
        if 0 < s < 1:   # shine sweep across the title
            a = np.asarray(g)[..., 3].astype(np.float32) / 255
            h, w = a.shape; yy, xx = np.mgrid[0:h, 0:w]; pos = -300 + (w + 600) * s
            band = np.clip(1 - np.abs((xx + yy * 0.5) - pos) / 90, 0, 1)
            sh = np.zeros((h, w, 4), np.uint8); sh[..., :3] = 255; sh[..., 3] = (a * band * 200).astype(np.uint8)
            blend(f, Image.fromarray(sh, "RGBA"), self.W / 2, 900, 1 - out, sc, "add")
        if self.presenter:
            blend(f, text_img(self.presenter.upper(), F_SANS, 30, WHITE, 10, "Bold"), self.W / 2, 900 + g.size[1] / 2 + 70,
                  clamp((rel - .5) / .3) * (1 - out))

    def kinetic(self, f, t, tx):
        ims = [self.styled(ln["text"], ln["style"], 1.4 if ln["style"] == "key" else 1.0) for ln in tx["lines"]]
        hs = [i.size[1] for i in ims]; y = self.H / 2 - (sum(hs) - 14 * (len(ims) - 1)) / 2
        for im, ti, h in zip(ims, tx["t_in"], hs):
            al, sc = pop(t, ti, tx["t_out"], s0=1.25)
            blend(f, im, self.W / 2, y + h / 2, al, sc); y += h - 14

    def captions(self, f, t):
        A = self.accent
        for cap in self.tl.get("captions", []):
            for ch in cap["chunks"]:
                if not (ch["t0"] - 0.02 <= t < ch["t1"]):
                    continue
                out = clamp((t - (ch["t1"] - 0.12)) / 0.12)
                imgs = []
                for w in ch["words"]:
                    if w["style"] == "key":
                        im = text_img(w["w"].upper(), F_DISPLAY, 128, A, 3, glow=14, glowc=A)
                    elif w["style"] == "italic":
                        im = text_img(w["w"], F_SERIF_I, 74, WHITE)
                    else:
                        im = text_img(w["w"].upper(), F_SANS, 62, WHITE, 2, "ExtraBold")
                    imgs.append((im, w["tl"]))
                rows, cur, ws = [], [], 0
                for im, tt in imgs:
                    wd = im.size[0] + 18
                    if cur and ws + wd > 920:
                        rows.append(cur); cur, ws = [], 0
                    cur.append((im, tt)); ws += wd
                if cur:
                    rows.append(cur)
                hts = [max(i.size[1] for i, _ in r) for r in rows]
                y = 1330 - (sum(hts) + 10 * (len(rows) - 1)) / 2
                for r, h in zip(rows, hts):
                    x = self.W / 2 - (sum(i.size[0] + 18 for i, _ in r) - 18) / 2
                    for im, tt in r:
                        if t >= tt:
                            u = (t - tt) / 0.12
                            blend(f, im, x + im.size[0] / 2, y + h / 2 + 18 * (1 - eo(u)), clamp(u * 1.5) * (1 - out), 1 + 0.12 * (1 - eo(u)))
                        x += im.size[0] + 18
                    y += h + 10

    # -------------------------------------------------------------------- end card
    def end_card(self, f, rel, dur):
        A = self.accent
        particles(f, rel + 100, 100, 0.45, A)
        ap = lambda t0, d=0.4: (clamp((rel - t0) / d), 30 * (1 - eo(clamp((rel - t0) / d))))
        y = 740
        if self.end_logo:
            u = clamp(rel / 0.5)
            blend(f, png(self.end_logo, 720, tint=A), self.W / 2, y, u, 1 + 0.1 * (1 - eoe(u)))
        else:
            u = clamp(rel / 0.5); blend(f, self.title_graphic(760), self.W / 2, y, u, 1 + 0.1 * (1 - eoe(u)))
        a, _ = ap(0.3, 0.3); ln = int(260 * a)
        if ln > 2:
            f[880:886, self.W // 2 - ln // 2:self.W // 2 + ln // 2] = A[::-1]
        yy = 1010
        for i, p in enumerate(self.end_pills[:3]):
            lines = tuple(p.get("lines", []))
            h = 150 if len(lines) > 1 else 110
            a, dy = ap(0.45 + 0.2 * i)
            blend(f, pill(p.get("icon", "pin"), lines, 840 if len(lines) > 1 else 600, h, 46 if len(lines) > 1 else 56, A), self.W / 2, yy + dy, a)
            yy += h + 40
        if self.end_cta:
            a, dy = ap(0.45 + 0.2 * len(self.end_pills[:3]))
            blend(f, text_img(self.end_cta.upper(), F_SANS, 40, WHITE, 12, "Bold"), self.W / 2, yy + 10 + dy, a)
        fill(f, (0, 0, 0), clamp((rel - (dur - 1.2)) / 1.2))


def icon(kind: str, d: int, A) -> Image.Image:
    s = 4; D = d * s; im = Image.new("RGBA", (D, D), (0, 0, 0, 0)); g = ImageDraw.Draw(im)
    k = (15, 12, 8, 255); Y = tuple(A) + (255,)
    g.ellipse((0, 0, D - 1, D - 1), fill=Y); g.ellipse((D * .08, D * .08, D * .92, D * .92), outline=k, width=int(D * .035))
    cx = cy = D / 2
    if kind == "pin":
        cy, r = D * .42, D * .17
        g.ellipse((cx - r, cy - r, cx + r, cy + r), fill=k); g.polygon([(cx - r * .92, cy + r * .4), (cx + r * .92, cy + r * .4), (cx, D * .75)], fill=k)
        g.ellipse((cx - r * .42, cy - r * .42, cx + r * .42, cy + r * .42), fill=Y)
    elif kind == "calendar":
        g.rectangle((D * .3, D * .32, D * .7, D * .7), outline=k, width=int(D * .05)); g.line((D * .3, D * .42, D * .7, D * .42), fill=k, width=int(D * .05))
    elif kind == "globe":
        r = D * .26; g.ellipse((cx - r, cy - r, cx + r, cy + r), outline=k, width=int(D * .04))
        g.ellipse((cx - r * .45, cy - r, cx + r * .45, cy + r), outline=k, width=int(D * .03)); g.line((cx - r, cy, cx + r, cy), fill=k, width=int(D * .03))
    else:  # clock
        r = D * .26; w = int(D * .05)
        g.ellipse((cx - r, cy - r, cx + r, cy + r), outline=k, width=w)
        g.line((cx, cy, cx, cy - r * .62), fill=k, width=w); g.line((cx, cy, cx + r * .5, cy + r * .12), fill=k, width=w)
    return im.resize((d, d), Image.LANCZOS)


@functools.lru_cache(maxsize=8)
def pill(kind, lines, w, h, size, A):
    s = 3; im = Image.new("RGBA", (w * s, h * s), (0, 0, 0, 0)); g = ImageDraw.Draw(im)
    g.rounded_rectangle((3 * s, 3 * s, w * s - 3 * s, h * s - 3 * s), radius=h * s // 2, fill=(8, 8, 10, 165), outline=tuple(A) + (255,), width=5 * s)
    im = im.resize((w, h), Image.LANCZOS)
    ic = icon(kind, int(h * 0.66), A); im.alpha_composite(ic, (int(h * 0.2), (h - ic.size[1]) // 2))
    x0 = int(h * 0.2) + ic.size[0] + 26
    ims = [text_img(l, F_SANS, size, tuple(A), 0, "Bold") for l in lines]
    tot = sum(i.size[1] for i in ims) + 6 * (len(ims) - 1); y = (h - tot) // 2
    for i in ims:
        im.alpha_composite(i, (x0, y)); y += i.size[1] + 6
    return im
