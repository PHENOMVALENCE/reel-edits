"""Music analysis: pulse, meter, bar grid and the structural anchors an editor cuts to.

Outputs (all times in seconds of the song):
  beat            pulse period (the unit cuts snap to)
  beats_per_bar   4 for 4/4, 6 for 6/8 or 12/8 grooves, 3 for waltz feel
  bar0            time of a downbeat; bars fall at bar0 + n * bar
  drop            downbeat where the energy steps up most (title slam / first big cut)
  breakdown       (start, end) quiet stretch before the drop (good under a spoken line)
  end             downbeat where the main groove ends (lands on the end card)
  bars            per-bar RMS energy in dB, for the director's reference
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import scipy.signal as ss

from .media import load_audio

SR = 22050
HOP = 512
FPS = SR / HOP


def _spectral_flux(x: np.ndarray):
    n = 2048
    fr = np.lib.stride_tricks.sliding_window_view(x, n)[::HOP]
    S = np.abs(np.fft.rfft(fr * np.hanning(n), axis=1)).astype(np.float32)
    L = np.log1p(S)
    flux = np.maximum(0, np.diff(L, axis=0)).sum(1)
    low = np.maximum(0, np.diff(L[:, 1:10], axis=0)).sum(1)
    z = lambda a: (a - a.mean()) / (a.std() + 1e-9)
    return z(flux), z(low)


def _acf(sig: np.ndarray, lag_s: float) -> float:
    lag = int(round(lag_s * FPS))
    if lag <= 0 or lag >= len(sig):
        return 0.0
    a, b = sig[:-lag], sig[lag:]
    return float((a * b).mean())


def estimate_pulse(flux: np.ndarray, lo=0.27, hi=0.75) -> float:
    """Pulse period by comb filtering the onset envelope over candidate periods."""
    best = (-1e9, 0.5)
    for P in np.arange(lo, hi, 0.001):
        idx_step = P * FPS
        score = 0.0
        for off in np.linspace(0, P, 12, endpoint=False):
            idx = (np.arange(off * FPS, len(flux), idx_step)).astype(int)
            score = max(score, float(flux[idx].mean()))
        # mild preference for periods near 0.35-0.5 s (typical cut pulse)
        score -= 0.15 * abs(np.log2(P / 0.42))
        if score > best[0]:
            best = (score, P)
    # refine
    P0 = best[1]; best = (-1e9, P0)
    for P in np.arange(P0 - 0.004, P0 + 0.004, 0.0002):
        sc = max(float(flux[(np.arange(off * FPS, len(flux), P * FPS)).astype(int)].mean())
                 for off in np.linspace(0, P, 24, endpoint=False))
        if sc > best[0]:
            best = (sc, P)
    return float(best[1])


def estimate_meter(flux: np.ndarray, low: np.ndarray, P: float) -> int:
    """Pulses per bar: the multiple of the pulse at which the kick/bass pattern repeats best.

    Works whether the pulse locked onto the eighth, the quarter or the dotted quarter, and
    tells 4/4 from 6/8 (a 6/8 groove repeats every 6 eighths = 3 x a doubled pulse)."""
    best = (-1e9, 4)
    for m_ in (2, 3, 4, 6, 8, 12):
        bar = m_ * P
        if not 1.2 <= bar <= 3.6:
            continue
        sc = _acf(low, bar) + 0.5 * _acf(flux, bar) + 0.3 * _acf(low, 2 * bar)
        sc -= 0.02 * abs(bar - 2.1)      # tie-break toward ~2 s bars (60-130 bpm in 4/4)
        if sc > best[0]:
            best = (sc, m_)
    return best[1]


def bar_phase(low: np.ndarray, P: float, bpb: int, a: float, b: float) -> float:
    bar = P * bpb; best = (-1e9, 0.0)
    for off in np.arange(0, bar, 1 / FPS):
        ts = np.arange(a + off, b, bar)
        idx = (ts * FPS).astype(int); idx = idx[(idx > 1) & (idx < len(low) - 2)]
        if len(idx) == 0:
            continue
        v = np.mean([low[i - 1:i + 2].max() for i in idx])
        if v > best[0]:
            best = (v, a + off)
    return float(best[1])


def analyse(path: Path) -> dict:
    x = load_audio(path, SR)
    dur = len(x) / SR
    flux, low = _spectral_flux(x)
    mid = (dur * 0.2, dur * 0.8)
    seg = slice(int(mid[0] * FPS), int(mid[1] * FPS))
    P = estimate_pulse(flux[seg])
    bpb = estimate_meter(flux[seg], low[seg], P)
    bar = P * bpb
    ph = bar_phase(low, P, bpb, mid[0], mid[1])
    lowx = ss.sosfilt(ss.butter(4, 150 / (SR / 2), output="sos"), x)

    def lv(sig, t, d):
        s_ = sig[int(t * SR):int((t + d) * SR)]
        return 20 * np.log10(np.sqrt((s_ ** 2).mean()) + 1e-9) if len(s_) else -90.0

    # 1) drop: biggest contrast rise on a half-bar grid (kick patterns alone cannot tell the
    #    downbeat from the half-bar in 6/8, but the drop always lands on a downbeat)
    hb = bar / 2
    h0 = ph - np.floor(ph / hb) * hb
    nh = int((dur - h0) // hb)
    fr = int(0.05 * SR)
    ldb = 20 * np.log10(np.sqrt((lowx[:len(lowx) // fr * fr].reshape(-1, fr) ** 2).mean(1)) + 1e-9)

    def sustain(t, d):   # 30th percentile of 50 ms bass levels: isolated kicks cannot lift it
        seg = ldb[int(t / 0.05):int((t + d) / 0.05)]
        return float(np.percentile(seg, 30)) if len(seg) else -90.0
    Bh = np.array([sustain(h0 + i * hb, hb) for i in range(nh)])
    Eh = np.array([0.6 * lv(x, h0 + i * hb, hb) for i in range(nh)]) + 0.4 * Bh
    win = lambda i: Eh[max(0, i):max(0, i) + 4].mean() if i < nh else -90.0
    loud = np.percentile([win(i) for i in range(nh - 4)], 70) if nh > 8 else Eh.max()
    best, drop_h = -1e9, None
    for i in range(max(8, int(nh * 0.15)), int(nh * 0.85)):
        after = win(i); rise = after - Eh[i - 4:i].mean()
        floor_ = min(win(j) for j in range(max(0, i - 40), i - 3))
        step = Bh[i] - Bh[i - 1]               # the drop is where the bass lands: sharpest bass step
        sc = 0.35 * rise + 0.35 * (after - floor_) + 1.0 * step
        if after >= loud - 4 and rise > 1.5 and sc > best:
            best, drop_h = sc, i
    if drop_h is None:
        drop_h = int(nh * 0.25)
    drop_t = h0 + drop_h * hb
    # snap to the strongest bass onset within ±0.2 s (the half-bar grid can sit a few frames off)
    lo_, hi_ = int((drop_t - 0.2) * FPS), int((drop_t + 0.2) * FPS)
    if 0 < lo_ < hi_ < len(low):
        drop_t = (lo_ + int(np.argmax(low[lo_:hi_]))) / FPS + 1 / FPS
    b0 = drop_t - np.floor(drop_t / bar) * bar          # bar lines anchored on the drop
    nb = int((dur - b0) // bar)
    E = np.array([lv(x, b0 + i * bar, bar) for i in range(nb)])
    B = np.array([lv(lowx, b0 + i * bar, bar) for i in range(nb)])
    score = 0.6 * E + 0.4 * B
    sm = np.convolve(score, np.ones(4) / 4, "same")
    loud_b = np.percentile(sm, 70)
    drop_i = int(round((drop_t - b0) / bar))
    # 2) breakdown: quietest 4-bar run in the 24 bars before the drop
    lo_i, lo_v = max(0, drop_i - 8), 1e9
    for i in range(max(0, drop_i - 24), max(1, drop_i - 3)):
        v = score[i:i + 4].mean()
        if v < lo_v:
            lo_v, lo_i = v, i
    # 3) end: the bar after which the groove never comes back
    end_i = nb - 1
    for i in range(nb - 2, drop_i, -1):
        if sm[i] >= loud_b - 3:
            end_i = i + 1; break
    t = lambda i: round(float(b0 + i * bar), 3)
    return {
        "file": str(path.name), "duration": round(dur, 3), "beat": round(P, 4), "beats_per_bar": bpb,
        "bar": round(bar, 4), "bpm": round(60 / P, 2), "bar0": round(float(b0), 3), "n_bars": int(nb),
        "drop": t(drop_i), "drop_bar": int(drop_i),
        "breakdown": [t(lo_i), t(lo_i + 4)], "breakdown_bar": int(lo_i),
        "end": t(end_i), "end_bar": int(end_i),
        "bars_db": [round(float(v), 1) for v in score],
    }


def default_grid(bpm=120.0, bpb=4) -> dict:
    P = 60 / bpm
    return {"file": None, "duration": 0, "beat": round(P, 4), "beats_per_bar": bpb, "bar": round(P * bpb, 4),
            "bpm": bpm, "bar0": 0.0, "n_bars": 0, "drop": None, "breakdown": None, "end": None, "bars_db": []}
