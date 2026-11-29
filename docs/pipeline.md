# Claude reel pipeline

`pipeline/` is a command-line worker that keeps taking in raw clips (typically 10–20 s phone
videos of one event) and turns them into a finished 9:16 highlight reel with a strong opening,
a story that flows in order, motion graphics, word-by-word captions of a speaker, and a branded
end card. Claude Code is the editor: it looks at contact sheets of every clip, plans the edit,
and reviews the draft before it ships. It runs on your own Claude subscription.

It complements the phone app in the rest of this repository. The phone app is for one-off reels
made by hand on a device. The pipeline is for a folder that keeps filling up (a team uploading
clips during a service or an event) and for the heavier look: slow motion, kinetic type, speaker
captions and a mixed soundtrack.

```mermaid
flowchart LR
  I["inbox/ (new clips)"] --> G["Ingest: dedupe, probe, proxies, contact sheets, motion"]
  G --> R["Claude reviews clips (shot, moment, best moments, crop)"]
  M["Music"] --> A["Analysis: pulse, meter, drop, breakdown, ending"]
  V["Speech + transcript"] --> P
  R --> P["Claude plans an EDL"]
  A --> P
  P --> N["Validate and fit to the beat grid; align voice lines word by word"]
  N --> C["Claude critiques a frame strip of the draft"]
  C -->|revise| N
  C -->|ship| X["Render: effects, captions, graphics + mix"]
  X --> Q["QC: length, size, loudness, contact sheet"]
  Q --> O["renders/rev-NNNN.mp4"]
```

## Requirements

- Python 3.10+, FFmpeg/FFprobe on `PATH`.
- [Claude Code](https://code.claude.com/docs/en/overview) (`npm install -g @anthropic-ai/claude-code`), signed in with a Claude **Pro, Max, Team or Enterprise** plan.
- Optional: `pocketsphinx` for exact caption timing (`pip install "./pipeline[align]"`) and `faster-whisper` for local transcription when you have no transcript (`[transcribe]`).

```sh
pip install -e "./pipeline[align]"
reel doctor            # checks ffmpeg, Claude Code and the optional extras
reel doctor --live     # also sends one tiny request to confirm your Claude login
```

## Connecting your Claude subscription

The pipeline drives the unmodified Claude Code CLI in headless mode (`claude -p`). Claude Code
authenticates with your claude.ai account, so usage counts against your plan, not an API bill.

1. **On your own computer:** run `claude` once and sign in with your claude.ai account. The login
   is stored by Claude Code (Keychain on macOS, `~/.claude/.credentials.json` on Linux/Windows).
2. **On a server or other headless machine:** run `claude setup-token` on any machine with a
   browser. It prints a one-year token for your subscription; set it where the pipeline runs as
   `CLAUDE_CODE_OAUTH_TOKEN`. Keep it secret (a secrets manager or a `0600` env file, never git).

`claude.auth` in `reel.json` controls which credential is used:

| `auth` | Behaviour |
| --- | --- |
| `subscription` (default) | Removes `ANTHROPIC_API_KEY`/`ANTHROPIC_AUTH_TOKEN` from the child process, because `claude -p` would otherwise prefer an API key over your login. |
| `api-key` | Uses `ANTHROPIC_API_KEY` (Claude Console billing). Use this for anything that is not your own, ordinary use. |
| `auto` | Leaves the environment alone; Claude Code's own precedence applies. |

The pipeline never passes `--bare`, because bare mode ignores subscription logins and
`CLAUDE_CODE_OAUTH_TOKEN`.

**Terms that apply.** Subscription (OAuth) login is meant for the subscriber's own, ordinary use
of Claude Code, and plan usage limits assume ordinary individual use. Running this pipeline for
your own church, ministry or team's reels fits that. Turning it into a service where other people
submit clips and your subscription does their editing does not: Anthropic doesn't allow routing
other users' requests through Free, Pro or Max credentials. For that, give each user their own
Claude login or use API keys. See Claude Code's [legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
page ("Authentication and credential use") and [authentication](https://code.claude.com/docs/en/authentication) page.

## Quick start

```sh
reel new projects/sunday-2026-11-22 --name "Kingdom: The Light of the World"
cd projects/sunday-2026-11-22
# put the song in music/, the sermon recording and its .srt/.txt transcript in voice/,
# logo/title PNGs in brand/, then edit reel.json (see below)
cp ~/Downloads/*.mp4 inbox/
reel run .                 # ingest → review → plan → critique → render → QC
open renders/rev-0001.mp4
```

Keep it running while clips arrive:

```sh
reel watch .               # re-edits whenever new clips settle in inbox/ for watch.settle_s seconds
```

Each pass writes a new revision. Claude revises the previous plan rather than starting over,
so the structure and voice lines stay stable while new footage is folded in.

Other commands: `reel ingest`, `reel review [--all]`, `reel analyze [--transcribe]`,
`reel plan [--feedback "..."]`, `reel render [--rev N] [--stills]`, `reel status`.
`--planner rules` runs everything without Claude (a deterministic baseline plan), which is
also what the end-to-end test uses.

### Giving notes

```sh
reel run . --feedback "Shorter opening montage, drop C014, end on the clapping shot"
```

The notes go to Claude with the previous plan; the result is a new revision.

## Project folder

```
reel.json            configuration (below)
inbox/               drop new clips here (inbox/rejected/ holds unreadable files with a reason)
media/               ingested originals, renamed C001.mp4, C002.mov, ...
music/ voice/ brand/ your inputs (any paths work; these are conventions)
work/catalog.json    every clip: probe data, motion profile, Claude's review
work/proxies/ work/sheets/   540x960 proxies and timestamped contact sheets
work/analysis/       music.json (grid and anchors), transcripts
work/review/         frame strips Claude critiques
plans/rev-NNNN.json  each EDL revision (+ .review.json with Claude's critique)
renders/rev-NNNN.mp4 output (+ .qc.json, .sheet.png, .timeline.json)
logs/                one JSON log per Claude call (prompt, cost, session id, errors)
```

## `reel.json`

```json
{
  "name": "Kingdom: The Light of the World",
  "target_seconds": 60,
  "brief": "Sunday service highlight. Show the service in order; end with location and time.",
  "music": "music/light-has-come.mp3",
  "voices": [{"id": "sermon", "audio": "voice/sermon.m4a", "transcript": "voice/sermon.srt"}],
  "flash_words": ["WORSHIP", "WORD", "PRAYER", "FELLOWSHIP"],
  "style": {"grade": "warm-moody", "accent": [249, 222, 16], "target_luma": 78},
  "brand": {
    "watermark": "brand/logo_icon.png", "watermark_text": "CROSSLIFE",
    "title_image": "brand/title.png", "presenter": "Crosslife Mission Network",
    "end_card": {
      "logo": "brand/logo_white.png",
      "pills": [{"icon": "pin", "lines": ["Kinondoni Manyanya,", "Eastern Star Complex"]},
                {"icon": "clock", "lines": ["10AM – 02PM"]}],
      "cta": "Join us this Sunday"
    }
  },
  "claude": {"auth": "subscription", "model": "", "review_passes": 1, "timeout_s": 900},
  "watch": {"poll_s": 10, "settle_s": 120}
}
```

- `music`: the analysis finds the pulse, the meter (4/4 or 6/8), the bar grid, the **drop**
  (the downbeat where sustained bass enters after the deepest contrast), the quiet
  **breakdown** before it, and where the groove **ends**. You never pick song times by hand.
- `voices`: long recordings (a sermon) or clips with speech. A transcript (`.srt`, timestamped
  `.txt`, or JSON segments) lets Claude choose lines; `reel analyze --transcribe` makes one
  locally with faster-whisper.
- `style.grade`: a file in `reelpipe/assets/grades/` or a raw FFmpeg filter chain.
  `style.allow_fx` and `style.montage_only_fx` restrict the effects Claude can use.
- `brand`: PNGs with transparency. Logos are recoloured to the accent on the end card. Without a
  `title_image`, `title_text` is set in the display face.
- `claude.model`: empty uses Claude Code's default; `"opus"` or `"sonnet"` also work.
  `review_passes: 0` skips the critique step.

## How a reel is built

### 1. Ingest
New inbox files are processed once their size stops changing. Duplicates (same SHA-256) are
dropped, unreadable files go to `inbox/rejected/`. Each clip gets an id, a probe (true frame rate
from the frame count, so phones that label 30 fps clips as "120 fps" are handled), a 540×960
proxy, a 12-frame timestamped contact sheet and a motion profile.

### 2. Claude reviews the clips
Contact sheets are stacked six clips per image. Claude reads them with the `Read` tool only
and returns, per clip: shot type, subject, which moment of the event it shows, quality, whether
it is usable, 1–3 best moments with energy and a "hero" flag, and a 9:16 crop for wide shots.
Only new clips are reviewed, so each pass stays cheap.

### 3. Claude plans an EDL
Claude gets the catalogue, the music grid, the transcripts, the brief and the brand, plus the
house style in `reelpipe/director/system.md`. It returns an **EDL**: voice lines quoted verbatim
from the transcript, and sections measured in bars, each with shots measured in beats:

```json
{"kind": "showcase", "bars": 6, "shots": [
  {"clip": "C005", "src": 12.35, "beats": 4, "speed": 2, "zoom": 1.7, "cx": 0.58, "cy": 0.47, "fx": ["zin"]}]}
```

Section kinds and how the soundtrack follows them:

| Kind | Role | Music |
| --- | --- | --- |
| `montage` | Fast-forwarded micro-clips, beat and half-beat cuts, flicker words | The build into the drop, cut off a beat early (black + boom) |
| `voice` (before the title) | Opening line with letterbox bars | The quiet breakdown, so the line stands alone |
| `title` | Title slam with shine sweep and particles | The drop |
| `showcase` / `voice` | The event in order, voice lines between | Continuous from the drop; ducked and low-passed under speech |
| `end` | Blurred background, logo, pills, call to action | The song's last groove bar and its tail |

When the song is longer than the reel, a skip of whole bars is hidden under the last ducked
voice line, so the song's real ending lands on the end card.

`reelpipe/plan.py` validates every plan before anything renders. It drops unknown clips and
disallowed effects, caps speeds (quarter speed only from 100 fps footage; half speed on 30 fps
footage is frame-blended), keeps every source span inside its clip, makes shot beats add up to
each section exactly, lengthens voice sections to fit their lines, and adds an end card if it is
missing. Every fix is recorded in the plan's `meta.fixes` and shown to Claude in the critique.

### 4. Voice lines and captions
Claude gives a line's exact sentence and the transcript cue it came from. The pipeline aligns
the cue's text to the audio with pocketsphinx, locates the sentence inside it, trims the line to
its first and last word, and keeps a timestamp for every word. Captions pop in word by word in
time with the speech. Emphasis words are set large in the accent colour, short connecting words
in an italic serif, and the rest in a bold sans. Captions never show words that aren't spoken.
Without pocketsphinx, word times are spread by syllable count and the plan notes that timing
is approximate.

### 5. Critique
The draft is rendered as frame strips (one frame per shot plus caption moments), each frame
stamped with its time and section. Claude checks the hook, pacing, story order, framing, repeats,
caption legibility, colour consistency and the end card, then either ships the plan or returns a
corrected one as the next revision.

### 6. Render, mix, QC
Each shot is decoded at 1188×2112 with the grade applied, then transformed per frame. That
covers the push-in, zoom punch with radial blur, whip with motion blur, impact shake, spin and RGB
split, and every shot's brightness is matched to `target_luma`. Graphics are composited per
frame. The mix places the song segments, the voice lines (with hall reverb on the opening line),
ducking and synthesized risers, booms and whooshes, then normalizes to −14 LUFS. QC checks the
length, size, loudness and audio stream, and writes a contact sheet.

## Running it continuously

`reel watch` holds a lock file so two watchers can't edit the same project. Run it under a
process manager so it restarts after reboots.

**systemd (Linux):**

```ini
# ~/.config/systemd/user/reel@.service
[Unit]
Description=Reel pipeline for %i
[Service]
WorkingDirectory=%h/reels/%i
EnvironmentFile=%h/.config/reel/claude.env   # CLAUDE_CODE_OAUTH_TOKEN=...  (chmod 600)
ExecStart=%h/.local/bin/reel watch .
Restart=on-failure
[Install]
WantedBy=default.target
```

`systemctl --user enable --now reel@sunday-2026-11-22`

**macOS:** sign in with `claude` once, then run `reel watch` in a terminal, or add a
LaunchAgent with the same command.

To feed the inbox from a shared folder (Google Drive, Dropbox, a phone sync app), point the sync
client at `inbox/`. Files are processed only after they stop growing, so partial uploads are
safe.

## Costs and limits

Each pass makes one review call per 12 new clips, one planning call and one critique call
(`review_passes`). On a subscription this counts toward your plan's usage limits; on an API key,
`logs/claude-*.json` records the estimated cost of each call (`total_cost_usd`). Rendering a 60 s
reel takes about 5–6 minutes on 2 CPU cores and is free.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `Not logged in` / `Login expired` | Run `claude` and sign in, or set a fresh `CLAUDE_CODE_OAUTH_TOKEN` from `claude setup-token`. |
| Calls bill the API instead of the plan | Keep `claude.auth` as `subscription`; check that no `apiKeyHelper` is set in your Claude Code settings. |
| `voice line … text was not found` | The sentence isn't in that transcript window verbatim. Fix the transcript or the line. |
| Captions marked approximate | `pip install "reelpipe[align]"`. |
| Drop or ending in the wrong place | Check `work/analysis/music.json`; delete it and re-run after replacing the song. |
| A clip in `inbox/rejected/` | Read the `.txt` next to it (unreadable file, no video stream or under 0.5 s). |

## Tests

```sh
cd pipeline && pip install -e ".[dev,align]"
pytest -m "not slow"     # plan validation, music arrangement, grid analysis, transcripts, Claude wrapper
pytest -m slow           # end to end on synthetic clips and music (renders two revisions)
```

The Claude wrapper is tested against a fake `claude` executable. The tests check that
subscription mode strips API keys, that only `Read` is allowed, the schema and model flags,
and the error paths. A live call is up to you: `reel doctor --live`.
