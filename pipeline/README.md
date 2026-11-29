# reelpipe

Claude-directed pipeline that turns a stream of raw 10–20 s clips into a finished 9:16
highlight reel: a fast montage hook, the speaker's strongest line, a title slam on the music's
drop, the event in order, word-by-word captions, and a branded end card. Claude Code edits it
on your own Claude subscription.

```sh
pip install -e ".[align]"        # needs Python 3.10+, FFmpeg, and Claude Code signed in
reel doctor --live
reel new ~/reels/sunday && cd ~/reels/sunday
# add music/, voice/ (recording + .srt), brand/ PNGs; edit reel.json
cp ~/Downloads/*.mp4 inbox/
reel run .                        # or: reel watch .   (re-edits as clips keep arriving)
```

Full guide: [docs/pipeline.md](../docs/pipeline.md).

| Module | What it does |
| --- | --- |
| `ingest.py`, `media.py` | Inbox watching, dedupe, probing, proxies, contact sheets, motion |
| `music.py` | Pulse, meter, bar grid, drop / breakdown / ending detection |
| `speech.py` | Transcripts, optional transcription, forced alignment, caption chunks |
| `director/` | Claude Code steps (review, plan, critique), schemas, house style prompt |
| `plan.py` | EDL validation, beat-grid fitting, music arrangement, rules planner |
| `render/` | Shot effects, overlays (montage words, title, kinetic text, captions, end card) |
| `mix.py` | Music segments, voice, ducking, SFX, loudness |
| `pipeline.py`, `cli.py` | Orchestration, QC, watch mode, `reel` command |

Fonts in `reelpipe/assets/fonts` (Anton, Montserrat, Playfair Display) are under the SIL Open
Font License; the licence files sit next to them.
