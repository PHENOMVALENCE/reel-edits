import json
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from reelpipe.project import DEFAULT_CONFIG, Project, deep_merge, write_json  # noqa: E402


def synth_music(path: Path, pulse=0.5, bpb=4, bars=40, drop_bar=20, sr=22050):
    """Kick on each downbeat, hats on pulses, a quiet breakdown before ``drop_bar`` and a bass
    line that enters exactly on it."""
    n = int((bars * bpb * pulse + 4) * sr); x = np.zeros(n, np.float32); t = np.arange(n) / sr
    for b in range(bars):
        quiet = drop_bar - 4 <= b < drop_bar
        for p in range(bpb):
            i = int((b * bpb + p) * pulse * sr)
            L = int(0.08 * sr); env = np.exp(-np.arange(L) / sr * 40)
            hat = np.random.default_rng(b * 10 + p).standard_normal(L) * env * (0.05 if quiet else 0.15)
            x[i:i + L] += hat.astype(np.float32)
            if p == 0 and not quiet:
                k = int(0.25 * sr); kt = np.arange(k) / sr
                x[i:i + k] += (np.sin(2 * np.pi * (50 + 80 * np.exp(-kt * 30)) * kt) * np.exp(-kt * 9) * 0.9).astype(np.float32)
    bass_on = (t >= drop_bar * bpb * pulse) & (t < bars * bpb * pulse - 4 * bpb * pulse)
    x += (np.sin(2 * np.pi * 55 * t) * 0.35 * bass_on).astype(np.float32)
    raw = path.with_suffix(".f32"); x.tofile(raw)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", "1", "-i", str(raw),
                    "-ac", "2", str(path)], check=True)
    raw.unlink()
    return path


def synth_clip(path: Path, color: str, dur=6, fps=30, size="1080x1920"):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                    f"testsrc2=size={size}:rate={fps}:duration={dur}", "-f", "lavfi", "-i", f"color=c={color}:size={size}:d={dur}",
                    "-f", "lavfi", "-i", f"sine=frequency=220:duration={dur}",
                    "-filter_complex", "[0][1]blend=all_mode=overlay:all_opacity=0.5", "-c:v", "libx264", "-preset", "ultrafast",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(path)], check=True)
    return path


@pytest.fixture
def project(tmp_path):
    p = Project(tmp_path / "proj").ensure()
    write_json(p.config_path, deep_merge(DEFAULT_CONFIG, {"name": "Test reel", "target_seconds": 20}))
    return p


def fake_catalog(n=4, dur=8.0, fps=30.0):
    return {"clips": {f"C{i:03d}": {"id": f"C{i:03d}", "file": f"C{i:03d}.mp4", "original_name": f"clip{i}.mp4", "duration": dur,
                                   "fps": fps, "width": 1080, "height": 1920, "lowres": False, "has_audio": True, "motion": [1, 2, 3],
                                   "review": None} for i in range(1, n + 1)}}


GRID4 = {"beat": 0.5, "beats_per_bar": 4, "bar": 2.0, "bpm": 120, "bar0": 0.0, "file": "song.mp3", "duration": 120.0,
         "drop": 40.0, "breakdown": [32.0, 40.0], "end": 100.0}


@pytest.fixture
def cfg():
    return json.loads(json.dumps(DEFAULT_CONFIG))
