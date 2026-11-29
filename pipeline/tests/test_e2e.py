"""End to end on synthetic media: inbox → ingest → rules plan → render → QC (no Claude needed)."""
import json

import pytest
from conftest import synth_clip, synth_music

from reelpipe.media import probe
from reelpipe.pipeline import cycle
from reelpipe.project import write_json


@pytest.mark.slow
def test_cycle_rules(project):
    for i, c in enumerate(["red", "blue", "green", "orange", "purple"]):
        synth_clip(project.inbox / f"clip{i}.mp4", c, dur=5)
    (project.root / "music").mkdir(exist_ok=True)
    synth_music(project.root / "music" / "song.wav", pulse=0.5, bpb=4, bars=40, drop_bar=16)
    cfg = json.loads(project.config_path.read_text())
    cfg.update({"music": "music/song.wav", "target_seconds": 24, "flash_words": ["ONE", "TWO"]})
    cfg["brand"].update({"title_text": "Test Reel", "end_card": {"pills": [{"icon": "clock", "lines": ["10AM"]}], "cta": "See you"}})
    write_json(project.config_path, cfg)
    out = cycle(project, planner="rules", log=lambda *_: None)
    assert out and out.exists()
    info = probe(out)
    assert (info["width"], info["height"]) == (1080, 1920) and info["has_audio"]
    qc = json.loads(out.with_suffix(".qc.json").read_text())
    assert 15 <= qc["duration"] <= 40
    assert -16.5 <= qc["lufs"] <= -11.5
    # a second cycle with a new clip creates a new revision (continuous ingest)
    synth_clip(project.inbox / "late.mp4", "yellow", dur=5)
    out2 = cycle(project, planner="rules", log=lambda *_: None)
    assert out2.name == "rev-0002.mp4"
    assert len(project.catalog()["clips"]) == 6
