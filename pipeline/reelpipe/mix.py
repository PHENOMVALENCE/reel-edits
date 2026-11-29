"""Audio mix: music arranged onto the timeline, voice lines, ducking, synthesized SFX, loudness."""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import scipy.signal as ss

from .media import load_audio

SR = 48000
_rng = np.random.default_rng(7)


def _tv_lowpass(x, fc):
    out = np.zeros_like(x); zi = None
    for i in range(0, len(x), 512):
        f = fc(i / SR); b, a = ss.butter(2, min(f, 22000) / (SR / 2))
        if zi is None:
            zi = np.stack([ss.lfilter_zi(b, a) * x[0, c] for c in range(2)])
        for c in range(2):
            out[i:i + 512, c], zi[c] = ss.lfilter(b, a, x[i:i + 512, c], zi=zi[c])
    return out


def _sweep_noise(dur, f0, f1, shape):
    n = int(dur * SR); x = _rng.standard_normal(n); y = np.zeros(n); zi = None
    for i in range(0, n, 256):
        f = f0 * (f1 / f0) ** (i / n); b, a = ss.butter(2, [f * 0.7 / (SR / 2), min(f * 1.4, 20000) / (SR / 2)], btype="band")
        if zi is None:
            zi = np.zeros(max(len(a), len(b)) - 1)
        y[i:i + 256], zi = ss.lfilter(b, a, x[i:i + 256], zi=zi)
    return y / (np.abs(y).max() + 1e-9) * shape(np.linspace(0, 1, n))


def _boom(dur=1.6, f0=80, f1=30):
    n = int(dur * SR); tt = np.arange(n) / SR; f = f1 + (f0 - f1) * np.exp(-tt * 6)
    y = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-tt * 2.6)
    k = int(0.012 * SR); y[:k] += _rng.standard_normal(k) * 0.6 * np.linspace(1, 0, k)
    return y


def mix(tl: dict, music_path: Path | None, voice_audio: dict, out: Path, voice_gain=1.4) -> Path:
    N = int(tl["total"] * SR); t = np.arange(N) / SR
    mm = np.zeros((N, 2)); vv = np.zeros((N, 2)); sfx = np.zeros((N, 2))
    xf = int(0.012 * SR)

    def put(buf, seg, t0, fin=True, fout=True):
        seg = seg.copy()
        if len(seg) > 2 * xf:
            if fin: seg[:xf] *= np.linspace(0, 1, xf)[:, None]
            if fout: seg[-xf:] *= np.linspace(1, 0, xf)[:, None]
        i = int(t0 * SR); e = min(N, i + len(seg))
        if e > i:
            buf[i:e] += seg[:e - i]

    def place(sig, tt, gain=1.0):
        i = int(tt * SR); sig = np.repeat(sig.reshape(-1, 1), 2, 1)
        if i < 0:
            sig = sig[-i:]; i = 0
        e = min(N, i + len(sig))
        if e > i:
            sfx[i:e] += gain * sig[:e - i]

    if music_path and tl["music"]:
        song = load_audio(music_path, SR, channels=2)
        for k, seg in enumerate(tl["music"]):
            d = seg["t1"] - seg["t0"]
            a = song[int(seg["from"] * SR):int((seg["from"] + d) * SR)]
            if len(a) == 0:
                continue
            nxt = tl["music"][k + 1] if k + 1 < len(tl["music"]) else None
            joined_next = nxt is not None and nxt["mode"] == "main" and seg["mode"] == "main"
            if seg["mode"] == "build":
                a = _tv_lowpass(a, lambda tt: 900 * (20000 / 900) ** min(1, tt / max(d, 0.1))) * np.linspace(0.7, 1, len(a))[:, None]
                put(mm, a, seg["t0"], fin=False)
            elif seg["mode"] in ("pad", "pad_lowpass"):
                if seg["mode"] == "pad_lowpass":
                    a = _tv_lowpass(a, lambda tt: 450)
                g = np.clip((np.arange(len(a)) / SR - 0.5) / 1.2, 0, 1) * (1.1 if seg["mode"] == "pad" else 0.22)
                put(mm, a * g[:, None], seg["t0"])
            else:
                put(mm, a, seg["t0"], fin=seg["mode"] != "main" or k == 0 or tl["music"][k - 1]["mode"] != "main",
                    fout=not joined_next and seg["mode"] != "end")
    # voice lines + ducking of the music under lines in main/end sections
    duck = np.ones(N)
    for v in tl["voices"]:
        src = voice_audio[v["id"]]
        x = load_audio(src["path"], SR, start=v["start"], dur=v["end"] - v["start"], channels=1)
        x = _clean_voice(x)
        f = int(0.02 * SR)
        if len(x) > 2 * f:
            x[:f] *= np.linspace(0, 1, f); x[-f:] *= np.linspace(1, 0, f)
        st = np.repeat(x.reshape(-1, 1), 2, 1)
        put(vv, st, v["t0"], fin=False, fout=False)
        if v["role"] == "pad":   # a touch of hall reverb on the opening line
            L = int(1.6 * SR); ir = _rng.standard_normal(L) * np.exp(-np.arange(L) / SR * 3.5) * 0.012
            wet = ss.fftconvolve(x, ir); put(vv, np.repeat(wet.reshape(-1, 1), 2, 1) * 0.6, v["t0"], fin=False)
        else:
            a = v["t0"] - 0.35; d = v["t0"] + (v["end"] - v["start"])
            g = np.ones(N)
            g = np.where((t >= a) & (t < a + 0.35), 1 - (t - a) / 0.35 * 0.82, g)
            g = np.where((t >= a + 0.35) & (t < d + 0.1), 0.18, g)
            g = np.where((t >= d + 0.1) & (t < d + 0.7), 0.18 + (t - d - 0.1) / 0.6 * 0.82, g)
            duck = np.minimum(duck, g)
    if (duck < 1).any():
        lp = np.stack([ss.sosfilt(ss.butter(2, 3000 / (SR / 2), output="sos"), mm[:, c]) for c in range(2)], 1)
        w = ((1 - duck) / 0.82)[:, None]; mm = (mm * (1 - w) + lp * w) * duck[:, None]
    # SFX at structural moments
    secs = tl["sections"]
    for i, s in enumerate(secs):
        if s["kind"] == "montage":
            for sh in tl["shots"]:
                if s["t0"] < sh["t0"] < s["t1"]:
                    place(_sweep_noise(0.2, 5000, 900, lambda u: np.sin(np.pi * u) ** 2), sh["t0"] - 0.07, 0.045)
        if i and s["role"] == "pad" and secs[i - 1]["role"] == "build":
            place(_sweep_noise(1.8, 250, 8000, lambda u: u ** 2.4), s["t0"] - 1.8, 0.2); place(_boom(2.2, 85, 28), s["t0"], 1.0)
        elif i and s["kind"] == "title":
            place(_sweep_noise(1.6, 300, 7000, lambda u: u ** 2.5), s["t0"] - 1.6, 0.2); place(_boom(1.4, 75, 32), s["t0"], 0.75)
        elif i and s["kind"] == "end":
            place(_boom(2.0, 60, 28), s["t0"], 0.5)
        elif i and s["kind"] in ("showcase", "voice"):
            place(_sweep_noise(0.55, 4000, 400, lambda u: np.sin(np.pi * u) ** 1.6), s["t0"] - 0.33, 0.12)
    mix_ = mm * 0.85 + vv * voice_gain + sfx
    fo = int(1.5 * SR)
    if N > fo:
        mix_[-fo:] *= np.linspace(1, 0, fo)[:, None]
    raw = out.with_suffix(".f32")
    np.clip(mix_, -1, 1).astype(np.float32).tofile(raw)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", str(raw),
                    "-af", "loudnorm=I=-14:TP=-1.0:LRA=11", "-ar", "48000", "-c:a", "pcm_s16le", str(out)], check=True)
    raw.unlink(missing_ok=True)
    return out


def _clean_voice(x: np.ndarray) -> np.ndarray:
    """High-pass, gentle compression and level for speech."""
    x = ss.sosfilt(ss.butter(2, 90 / (SR / 2), "high", output="sos"), x)
    x = ss.sosfilt(ss.butter(2, 9000 / (SR / 2), output="sos"), x)
    env = np.sqrt(np.convolve(x ** 2, np.ones(480) / 480, "same")) + 1e-6
    thr = 10 ** (-24 / 20); gain = np.where(env > thr, (thr / env) ** (1 - 1 / 4), 1.0)
    gain = np.convolve(gain, np.ones(240) / 240, "same")
    y = x * gain
    rms = np.sqrt((y ** 2).mean()) + 1e-9
    return y * (10 ** (-18 / 20) / rms)
