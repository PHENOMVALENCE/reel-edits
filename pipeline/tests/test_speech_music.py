from pathlib import Path

import pytest
from conftest import synth_music

from reelpipe import music
from reelpipe.speech import chunk_words, parse_srt, parse_timestamped_txt


SRT = """1
00:00:01,000 --> 00:00:04,500
People of God, you are the light of the world.

2
00:00:04,500 --> 00:00:08,000
The world is waiting for you.
"""


def test_parse_srt():
    segs = parse_srt(SRT)
    assert segs[0] == {"start": 1.0, "end": 4.5, "text": "People of God, you are the light of the world."}
    assert segs[1]["start"] == 4.5 and segs[1]["end"] == 8.0


def test_parse_timestamped_txt():
    segs = parse_timestamped_txt("[0:00:05] Hello there.\n[0:01:20] Next part.\n")
    assert segs[0]["start"] == 5 and segs[0]["end"] == 80 and segs[1]["text"] == "Next part."


def test_chunks_and_styles():
    ws = [{"w": w, "t": i * 0.3, "end": i * 0.3 + 0.25} for i, w in enumerate("You are the light of the world. Arise and shine,".split())]
    ch = chunk_words(ws, {"light", "world", "arise", "shine"})
    assert [w["w"] for w in ch[0]["words"]] == "You are the light of the world.".split()   # runs on past "of the"
    styles = {w["w"].strip(".,"): w["style"] for c in ch for w in c["words"]}
    assert styles["light"] == "key" and styles["the"] == "italic" and styles["You"] == "normal"
    assert all(a["t1"] <= b["t0"] + 1e-6 for a, b in zip(ch, ch[1:]))


@pytest.mark.parametrize("pulse,bpb", [(0.5, 4), (0.36, 6)])
def test_music_grid_and_drop(tmp_path, pulse, bpb):
    p = synth_music(tmp_path / "m.wav", pulse=pulse, bpb=bpb, bars=40, drop_bar=20)
    m = music.analyse(p)
    assert abs(m["bar"] - pulse * bpb) / (pulse * bpb) < 0.02
    assert abs(m["drop"] - 20 * bpb * pulse) < 0.25
    assert m["breakdown"][1] <= m["drop"] + 1e-6
