"""Graphics primitives: fonts, cached text images with shadow/glow, PNG overlays, blending."""
from __future__ import annotations

import functools
import math

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from ..project import ASSETS

FONTS = ASSETS / "fonts"
F_DISPLAY = str(FONTS / "Anton-Regular.ttf")                  # condensed bold caps
F_SANS = str(FONTS / "Montserrat-Variable.ttf")               # clean sans (variable weight)
F_SERIF_I = str(FONTS / "PlayfairDisplay-Italic-Variable.ttf")  # elegant italic connector words
WHITE = (255, 255, 255)
INK = (22, 18, 14)


def clamp(x, a=0.0, b=1.0):
    return max(a, min(b, x))


def eo(u):   # ease-out cubic
    u = clamp(u); return 1 - (1 - u) ** 3


def eoe(u):  # ease-out expo
    u = clamp(u); return 1 if u >= 1 else 1 - 2 ** (-10 * u)


def eio(u):  # smoothstep
    u = clamp(u); return 3 * u * u - 2 * u * u * u


@functools.lru_cache(maxsize=64)
def font(path: str, size: int, var: str | None = None):
    f = ImageFont.truetype(path, size)
    if var:
        try:
            f.set_variation_by_name(var)
        except Exception:
            pass
    return f


@functools.lru_cache(maxsize=1024)
def text_img(text: str, path: str, size: int, fill=WHITE, track=0, var=None, glow=0, glowc=(255, 205, 40), glowa=0.8):
    f = font(path, size, var)
    widths = [f.getlength(ch) for ch in text]
    wsum = sum(widths) + track * max(0, len(text) - 1)
    asc, desc = f.getmetrics(); pad = glow * 3 + 12
    im = Image.new("RGBA", (int(wsum) + 2 * pad, asc + desc + 2 * pad), (0, 0, 0, 0))
    d = ImageDraw.Draw(im); x = pad
    for ch, w in zip(text, widths):
        d.text((x, pad), ch, font=f, fill=tuple(fill) + (255,)); x += w + track
    a = im.split()[3]
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    if tuple(fill) != INK:   # soft drop shadow for legibility on busy footage
        sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
        sh.putalpha(a.filter(ImageFilter.GaussianBlur(max(4, size // 22))).point(lambda v: int(v * 0.55)))
        out.alpha_composite(sh, (0, max(2, size // 40)))
    if glow:
        g = Image.new("RGBA", im.size, tuple(glowc) + (0,))
        g.putalpha(a.filter(ImageFilter.GaussianBlur(glow)).point(lambda v: int(v * glowa * 0.75)))
        out.alpha_composite(g)
    out.alpha_composite(im)
    bbox = out.getbbox()
    return out.crop(bbox) if bbox else out


@functools.lru_cache(maxsize=32)
def png(path: str, width: int, glow=0, glowc=(255, 205, 40), tint: tuple | None = None):
    im = Image.open(path).convert("RGBA")
    im = im.resize((width, max(1, int(im.size[1] * width / im.size[0]))), Image.LANCZOS)
    if tint:
        t = Image.new("RGBA", im.size, tuple(tint) + (0,)); t.putalpha(im.split()[3]); im = t
    if glow:
        pad = glow * 3
        big = Image.new("RGBA", (im.size[0] + 2 * pad, im.size[1] + 2 * pad), (0, 0, 0, 0)); big.alpha_composite(im, (pad, pad))
        a = big.split()[3]
        g = Image.new("RGBA", big.size, tuple(glowc) + (0,)); g.putalpha(a.filter(ImageFilter.GaussianBlur(glow)).point(lambda v: int(v * 0.8)))
        sh = Image.new("RGBA", big.size, (0, 0, 0, 0)); sh.putalpha(a.filter(ImageFilter.GaussianBlur(8)).point(lambda v: int(v * 0.5)))
        out = Image.new("RGBA", big.size, (0, 0, 0, 0)); out.alpha_composite(sh, (0, 5)); out.alpha_composite(g); out.alpha_composite(big)
        im = out
    return im


def blend(frame: np.ndarray, im: Image.Image, cx: float, cy: float, alpha=1.0, scale=1.0, mode="normal"):
    """Composite a PIL RGBA image centred at (cx, cy) onto a BGR frame in place."""
    if alpha <= 0.003:
        return
    H, W = frame.shape[:2]
    if abs(scale - 1) > 0.002:
        im = im.resize((max(1, int(im.size[0] * scale)), max(1, int(im.size[1] * scale))), Image.BILINEAR)
    a = np.asarray(im); h, w = a.shape[:2]
    x0 = int(round(cx - w / 2)); y0 = int(round(cy - h / 2))
    xa, ya, xb, yb = max(0, x0), max(0, y0), min(W, x0 + w), min(H, y0 + h)
    if xa >= xb or ya >= yb:
        return
    sub = a[ya - y0:yb - y0, xa - x0:xb - x0]
    rgb = sub[..., 2::-1].astype(np.float32)
    al = sub[..., 3:4].astype(np.float32) / 255 * alpha
    reg = frame[ya:yb, xa:xb].astype(np.float32)
    reg = reg + rgb * al if mode == "add" else reg * (1 - al) + rgb * al
    frame[ya:yb, xa:xb] = np.clip(reg, 0, 255).astype(np.uint8)


def fill(frame, color, alpha):
    if alpha > 0.003:
        frame[:] = np.clip(frame.astype(np.float32) * (1 - alpha) + np.array(color[::-1], np.float32) * alpha, 0, 255).astype(np.uint8)


@functools.lru_cache(maxsize=2)
def leak_img(color=(255, 150, 40)):
    s = 1400; y, x = np.mgrid[0:s, 0:s] / s - .5; r = np.sqrt(x * x + y * y)
    a = np.clip(1 - r / .5, 0, 1) ** 2.2
    im = np.zeros((s, s, 4), np.uint8); im[..., 0], im[..., 1], im[..., 2] = color; im[..., 3] = (a * 255).astype(np.uint8)
    return Image.fromarray(im, "RGBA")


_PARTS = np.random.default_rng(3).uniform(0, 1, (70, 4))


def particles(frame, t, t0, strength=1.0, color=(255, 190, 60)):
    H, W = frame.shape[:2]
    layer = np.zeros((H, W, 3), np.float32)
    for x, y, s, ph in _PARTS:
        yy = (y * H - (t - t0) * (40 + 60 * s)) % H; xx = x * W + 18 * math.sin((t + ph * 6) * 1.3)
        tw = 0.5 + 0.5 * math.sin(t * 5 + ph * 20)
        cv2.circle(layer, (int(xx), int(yy)), int(2 + 4 * s), (color[2] * tw, color[1] * tw, color[0] * tw), -1)
    frame[:] = np.clip(frame + cv2.GaussianBlur(layer, (0, 0), 2.2) * strength, 0, 255).astype(np.uint8)


def pop(t, t_in, t_out, dur_in=0.14, dur_out=0.16, s0=1.18):
    """(alpha, scale) for an element that pops in at t_in and out at t_out."""
    if t < t_in or t > t_out:
        return 0.0, 1.0
    u = (t - t_in) / dur_in; v = (t_out - t) / dur_out
    sc = 1 + (s0 - 1) * (1 - eo(u))
    if v < 1:
        sc *= 1 + 0.08 * (1 - v)
    return clamp(min(1, u * 1.6, v)), sc


def flash_alpha(t, at, frames, strength, fps=30):
    d = (t - at) * fps
    return strength * (1 - d / frames) if 0 <= d < frames else 0.0
