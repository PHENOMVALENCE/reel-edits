"""ffprobe/ffmpeg helpers: probing, proxies, contact sheets and motion profiles.

All subprocess calls pass argument lists (never a shell string), so file names are not
interpreted by a shell.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from pathlib import Path

import numpy as np

FFMPEG = "ffmpeg"
FFPROBE = "ffprobe"


def run(args, **kw):
    return subprocess.run(args, check=True, capture_output=True, **kw)


def sha256(path: Path, limit: int | None = None) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        read = 0
        while chunk := f.read(1 << 20):
            h.update(chunk); read += len(chunk)
            if limit and read >= limit:
                break
    return h.hexdigest()


def probe(path: Path) -> dict:
    """Return duration, display size (rotation applied), fps, HDR transfer and audio presence."""
    out = run([FFPROBE, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)]).stdout
    info = json.loads(out)
    v = next((s for s in info.get("streams", []) if s.get("codec_type") == "video"), None)
    a = next((s for s in info.get("streams", []) if s.get("codec_type") == "audio"), None)
    if v is None:
        raise ValueError(f"no video stream in {path.name}")
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    if "rotate" in (v.get("tags") or {}):
        rot = int(v["tags"]["rotate"])
    if abs(rot) % 180 == 90:
        w, h = h, w
    num, den = (v.get("avg_frame_rate") or v.get("r_frame_rate") or "30/1").split("/")
    fps = float(num) / float(den or 1) if float(den or 1) else 30.0
    if fps <= 1 or fps > 480:
        num, den = v.get("r_frame_rate", "30/1").split("/"); fps = float(num) / float(den)
    dur = float(info.get("format", {}).get("duration") or v.get("duration") or 0)
    return {
        "width": w, "height": h, "fps": round(fps, 3), "duration": round(dur, 3),
        "codec": v.get("codec_name"), "hdr": v.get("color_transfer") in ("arib-std-b67", "smpte2084"),
        "transfer": v.get("color_transfer"), "has_audio": a is not None,
        "lowres": min(w, h) < 720,
    }


def make_proxy(src: Path, dst: Path, w=540, h=960):
    dst.parent.mkdir(parents=True, exist_ok=True)
    run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-vf",
         f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=30",
         "-c:v", "libx264", "-preset", "ultrafast", "-crf", "26", "-an", str(dst)])


def contact_sheet(proxy: Path, dst: Path, label: str, n=12, tile_w=150):
    """One row of ``n`` evenly spaced, timestamped frames with the clip id as a header."""
    dur = probe(proxy)["duration"] or 1
    run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-i", str(proxy), "-vf",
         f"fps={n}/{dur:.3f},scale={tile_w}:-1,drawtext=text='%{{pts\\:hms}}':fontcolor=yellow:fontsize=14:x=4:y=4,"
         f"tile={n}x1,pad=iw:ih+24:0:24:color=black,drawtext=text='{label}':fontcolor=white:fontsize=17:x=4:y=4",
         "-frames:v", "1", str(dst)])


def motion_profile(proxy: Path, step=0.5) -> list[float]:
    """Mean absolute frame difference per ``step`` seconds (camera + subject motion)."""
    out = run([FFMPEG, "-hide_banner", "-i", str(proxy), "-vf",
               f"fps={1/step*2:.3f},scale=96:170,format=gray", "-f", "rawvideo", "-pix_fmt", "gray", "-"]).stdout
    fw, fh = 96, 170
    n = len(out) // (fw * fh)
    if n < 2:
        return []
    fr = np.frombuffer(out[: n * fw * fh], np.uint8).reshape(n, fh, fw).astype(np.float32)
    d = np.abs(np.diff(fr, axis=0)).mean(axis=(1, 2))
    d = d[: len(d) // 2 * 2].reshape(-1, 2).mean(1) if len(d) >= 2 else d
    return [round(float(x), 1) for x in d]


def stack_sheets(paths: list[Path], dst: Path, per_image=6) -> list[Path]:
    """Stack single-row sheets vertically, ``per_image`` rows per output image."""
    outs = []
    for i in range(0, len(paths), per_image):
        group = paths[i:i + per_image]
        o = dst.with_name(f"{dst.stem}_{i // per_image + 1:02d}{dst.suffix}")
        args = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y"]
        for p in group:
            args += ["-i", str(p)]
        if len(group) == 1:
            args += ["-frames:v", "1", str(o)]
        else:
            # pad rows to a common width before stacking
            fl = ";".join(f"[{k}]pad=1800:ih:0:0:color=black[r{k}]" for k in range(len(group)))
            fl += ";" + "".join(f"[r{k}]" for k in range(len(group))) + f"vstack={len(group)}"
            args += ["-filter_complex", fl, "-frames:v", "1", str(o)]
        run(args); outs.append(o)
    return outs


def extract_audio(src: Path, dst: Path, sr=16000, start=None, dur=None):
    args = [FFMPEG, "-hide_banner", "-loglevel", "error", "-y"]
    if start is not None:
        args += ["-ss", f"{start:.3f}"]
    if dur is not None:
        args += ["-t", f"{dur:.3f}"]
    args += ["-i", str(src), "-ac", "1", "-ar", str(sr), str(dst)]
    run(args)


def load_audio(src: Path, sr=22050, start=None, dur=None, channels=1) -> np.ndarray:
    args = [FFMPEG, "-hide_banner", "-loglevel", "error"]
    if start is not None:
        args += ["-ss", f"{start:.3f}"]
    if dur is not None:
        args += ["-t", f"{dur:.3f}"]
    args += ["-i", str(src), "-ac", str(channels), "-ar", str(sr), "-f", "f32le", "-"]
    x = np.frombuffer(run(args).stdout, np.float32)
    return x.reshape(-1, channels).copy() if channels > 1 else x.copy()
