import copy

import pytest
from conftest import GRID4, fake_catalog

from reelpipe.plan import arrange_music, build_timeline, normalize, rules_plan, section_roles


def edl(sections, lines=()):
    return {"title": "t", "notes": "", "voice_lines": list(lines), "sections": sections}


def test_shots_fit_section_exactly(cfg):
    e = edl([{"kind": "showcase", "bars": 2, "shots": [{"clip": "C001", "src": 0, "beats": 3}, {"clip": "C002", "src": 0, "beats": 3},
                                                        {"clip": "C003", "src": 0, "beats": 3}]},
             {"kind": "end", "bars": 1, "shots": [{"clip": "C004", "src": 0, "beats": 1}]}])
    out, fixes = normalize(e, fake_catalog(), GRID4, cfg)
    beats = [sh["beats"] for sh in out["sections"][0]["shots"]]
    assert sum(beats) == 8 and beats == [3, 3, 2]
    assert sum(sh["beats"] for sh in out["sections"][1]["shots"]) == 4
    assert any("trimmed" in f or "extended" in f for f in fixes)


def test_unknown_clip_disallowed_fx_and_speed_caps(cfg):
    cfg["style"]["allow_fx"] = ["zin", "whip", "push", "rgb"]
    e = edl([{"kind": "showcase", "bars": 1, "shots": [
        {"clip": "NOPE", "src": 0, "beats": 2},
        {"clip": "C001", "src": 0, "beats": 4, "speed": 4, "fx": ["rgb", "shake", "zin"]}]},
        {"kind": "end", "bars": 1, "shots": []}])
    out, fixes = normalize(e, fake_catalog(fps=30), GRID4, cfg)
    sh = out["sections"][0]["shots"][0]
    assert sh["clip"] == "C001"
    assert sh["fx"] == ["zin"]              # rgb is montage-only, shake not allowed
    assert sh["speed"] == 2                 # quarter speed needs >= 100 fps footage
    assert any("unknown clip" in f for f in fixes)


def test_src_is_moved_inside_clip(cfg):
    e = edl([{"kind": "showcase", "bars": 1, "shots": [{"clip": "C001", "src": 7.9, "beats": 4, "speed": 1}]},
             {"kind": "end", "bars": 1, "shots": [{"clip": "C002", "src": 0, "beats": 4}]}])
    out, _ = normalize(e, fake_catalog(dur=8.0), GRID4, cfg)
    sh = out["sections"][0]["shots"][0]
    assert sh["src"] + 2.0 <= 8.0


def test_voice_section_grows_to_fit_line(cfg):
    line = {"id": "L1", "source": "s", "start": 10.0, "end": 17.0, "text": "x"}
    e = edl([{"kind": "voice", "bars": 1, "voice": "L1", "shots": [{"clip": "C001", "src": 0, "beats": 4}]},
             {"kind": "end", "bars": 1, "shots": [{"clip": "C002", "src": 0, "beats": 4}]}], [line])
    out, fixes = normalize(e, fake_catalog(), GRID4, cfg)
    assert out["sections"][0]["bars"] * 2.0 >= 7.0 + 0.45
    assert any("lengthened" in f for f in fixes)


def test_roles():
    secs = [{"kind": k} for k in ("montage", "voice", "title", "showcase", "voice", "end")]
    assert section_roles(secs) == ["build", "pad", "main", "main", "main", "end"]


def test_music_arrangement_hides_skip_under_voice_and_lands_ending(cfg):
    lines = [{"id": "L1", "source": "s", "start": 0, "end": 5, "text": "a"}, {"id": "L2", "source": "s", "start": 0, "end": 5, "text": "b"}]
    secs = [{"kind": "montage", "bars": 3, "shots": [{"clip": "C001", "src": 0, "beats": 12}]},
            {"kind": "voice", "bars": 4, "voice": "L1", "shots": [{"clip": "C002", "src": 0, "beats": 16}]},
            {"kind": "title", "bars": 2, "shots": [{"clip": "C003", "src": 0, "beats": 8}]},
            {"kind": "showcase", "bars": 4, "shots": [{"clip": "C001", "src": 0, "beats": 16}]},
            {"kind": "voice", "bars": 4, "voice": "L2", "shots": [{"clip": "C002", "src": 0, "beats": 16}]},
            {"kind": "showcase", "bars": 2, "shots": [{"clip": "C003", "src": 0, "beats": 8}]},
            {"kind": "end", "bars": 2, "shots": [{"clip": "C004", "src": 0, "beats": 8}]}]
    out, _ = normalize(edl(secs, lines), fake_catalog(), GRID4, cfg)
    tl = build_timeline(out, fake_catalog(), GRID4, cfg)
    segs = tl["music"]
    build, pad = segs[0], segs[1]
    assert build["mode"] == "build" and abs(build["from"] + (build["t1"] - build["t0"]) - GRID4["drop"]) < 1e-6
    assert pad["mode"] == "pad" and abs(pad["from"] + (pad["t1"] - pad["t0"]) - GRID4["breakdown"][1]) < 1e-6
    mains = [s for s in segs if s["mode"] == "main"]
    assert mains[0]["from"] == GRID4["drop"]
    assert len(mains) == 2                          # one hidden skip
    jump = mains[1]["t0"]
    v2 = next(v for v in tl["voices"] if v["id"] == "L2")
    assert v2["t0"] <= jump <= v2["t0"] + 5          # under the second voice line
    assert abs((jump % 2.0)) < 1e-6 or abs(jump % 2.0 - 2.0) < 1e-6   # on a bar line
    # the song position just before the end section equals the song's end bar
    assert abs(mains[1]["from"] + (mains[1]["t1"] - mains[1]["t0"]) - GRID4["end"]) < 1e-6
    assert segs[-1]["mode"] == "end" and segs[-1]["from"] == GRID4["end"]


def test_rules_plan_is_valid_and_near_target(cfg):
    cfg["target_seconds"] = 40
    cat = fake_catalog(6)
    e = rules_plan(cat, GRID4, cfg, [])
    out, _ = normalize(e, cat, GRID4, cfg)
    total = sum(s["bars"] for s in out["sections"]) * 2.0
    assert 30 <= total <= 52
    assert out["sections"][0]["kind"] == "montage" and out["sections"][-1]["kind"] == "end"


def test_end_section_added_when_missing(cfg):
    e = edl([{"kind": "showcase", "bars": 1, "shots": [{"clip": "C001", "src": 0, "beats": 4}]}])
    out, fixes = normalize(e, fake_catalog(), GRID4, cfg)
    assert out["sections"][-1]["kind"] == "end"


def test_empty_section_raises(cfg):
    e = edl([{"kind": "showcase", "bars": 1, "shots": [{"clip": "BAD", "src": 0, "beats": 4}]}])
    with pytest.raises(ValueError):
        normalize(e, fake_catalog(), GRID4, cfg)
