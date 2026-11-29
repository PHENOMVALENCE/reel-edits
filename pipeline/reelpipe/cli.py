"""``reel`` command-line interface."""
from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .project import DEFAULT_CONFIG, Project, write_json


def _log(msg):
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def cmd_new(a):
    p = Project(a.project).ensure()
    if not p.config_path.exists():
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        cfg["name"] = a.name or p.root.name
        write_json(p.config_path, cfg, indent=2)
    for d in ("music", "voice", "brand"):
        (p.root / d).mkdir(exist_ok=True)
    print(f"Project ready at {p.root}\n  1. edit {p.config_path.name} (music, voices, brand, brief)\n"
          f"  2. drop clips into {p.inbox}\n  3. run: reel run {a.project}   or keep it running: reel watch {a.project}")


def cmd_ingest(a):
    from .ingest import ingest
    ids = ingest(Project(a.project), log=_log)
    print(f"{len(ids)} clip(s) added")


def cmd_review(a):
    from . import director
    p = Project(a.project); cfg = p.config()
    cat = p.catalog()
    ids = list(cat["clips"]) if a.all else [c for c, v in cat["clips"].items() if not v.get("review")]
    director.review_clips(p, cfg, ids, log=_log)


def cmd_analyze(a):
    from .pipeline import music_analysis
    from .speech import transcribe
    p = Project(a.project); cfg = p.config()
    m = music_analysis(p, cfg, _log)
    print(json.dumps({k: v for k, v in m.items() if k != "bars_db"}, indent=1))
    if a.transcribe:
        for v in cfg.get("voices", []):
            out = p.path(v.get("transcript") or f"voice/{v['id']}.json")
            if out.exists():
                continue
            _log(f"transcribing {v['audio']} (this can take a while) ...")
            segs = transcribe(p.path(v["audio"]), a.model)
            write_json(out, {"segments": segs})
            _log(f"wrote {out}")


def cmd_plan(a):
    from .pipeline import make_plan, music_analysis
    p = Project(a.project); cfg = p.config()
    rev, edl, fixes = make_plan(p, cfg, music_analysis(p, cfg, _log), a.planner, a.feedback or "", _log)
    print(f"wrote {p.plan_path(rev)}")


def cmd_render(a):
    from .pipeline import music_analysis, qc, render_rev, timeline_for
    from .render import Renderer
    p = Project(a.project); cfg = p.config()
    rev = a.rev or (p.revisions() or [None])[-1]
    if not rev:
        sys.exit("no plan yet: run `reel plan` first")
    music = music_analysis(p, cfg, _log)
    if a.stills:
        edl = json.loads(p.plan_path(rev).read_text())
        r = Renderer(p, timeline_for(p, edl, music, cfg), cfg)
        out = r.stills(r.review_times(), p.renders / f"rev-{rev:04d}-stills.png")
        print(f"wrote {out}"); return
    out = render_rev(p, cfg, rev, music, _log)
    rep = qc(p, cfg, out)
    print(json.dumps(rep, indent=1))


def cmd_run(a):
    from .pipeline import cycle
    out = cycle(Project(a.project), a.planner, a.feedback or "", _log)
    if out:
        print(f"done: {out}")


def cmd_watch(a):
    from .pipeline import watch
    watch(Project(a.project), a.planner, _log)


def cmd_status(a):
    p = Project(a.project); cat = p.catalog()
    revs = p.revisions()
    print(f"{p.root}\n  clips: {len(cat['clips'])} ({sum(1 for c in cat['clips'].values() if c.get('review'))} reviewed)\n"
          f"  inbox: {len([x for x in p.inbox.glob('*') if x.is_file()]) if p.inbox.exists() else 0} waiting\n"
          f"  plans: {revs[-5:] if revs else 'none'}")
    for r in revs[-3:]:
        qc = p.render_path(r, "qc.json")
        if qc.exists():
            q = json.loads(qc.read_text()); print(f"  rev {r}: {q['duration']:.1f}s {q['lufs']} LUFS {q['warnings'] or ''}")


def cmd_doctor(a):
    ok = True
    for tool in ("ffmpeg", "ffprobe"):
        path = shutil.which(tool); print(f"{tool:10} {'ok ' + path if path else 'MISSING'}"); ok &= bool(path)
    claude = shutil.which("claude")
    print(f"{'claude':10} {'ok ' + claude if claude else 'MISSING (npm install -g @anthropic-ai/claude-code)'}")
    if claude:
        v = subprocess.run([claude, "--version"], capture_output=True, text=True).stdout.strip()
        print(f"{'':10} {v}")
    try:
        import pocketsphinx  # noqa: F401
        print(f"{'align':10} ok (exact caption timing)")
    except ImportError:
        print(f"{'align':10} not installed (pip install 'reelpipe[align]' for exact caption timing)")
    try:
        import faster_whisper  # noqa: F401
        print(f"{'transcribe':10} ok")
    except ImportError:
        print(f"{'transcribe':10} not installed (optional; supply .srt/.txt transcripts instead)")
    if a.live and claude:
        from .director.claude import claude_env
        print("checking Claude Code login with a tiny request ...")
        p = subprocess.run([claude, "-p", "Reply with the single word: ready", "--output-format", "json"],
                           capture_output=True, text=True, env=claude_env("subscription"), timeout=120)
        try:
            out = json.loads(p.stdout); print(f"{'claude':10} {'ok' if not out.get('is_error') else 'ERROR'}: {str(out.get('result'))[:120]}")
        except json.JSONDecodeError:
            print(f"{'claude':10} ERROR: {(p.stdout or p.stderr)[:300]}"); ok = False
    sys.exit(0 if ok else 1)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="reel", description="Claude-directed highlight reel pipeline")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def add(name, fn, help_):
        s = sub.add_parser(name, help=help_); s.set_defaults(fn=fn)
        if name != "doctor":
            s.add_argument("project", help="project folder")
        return s

    s = add("new", cmd_new, "create a project folder"); s.add_argument("--name")
    add("ingest", cmd_ingest, "move settled inbox clips into the project and analyse them")
    s = add("review", cmd_review, "have Claude review clips (new ones by default)"); s.add_argument("--all", action="store_true")
    s = add("analyze", cmd_analyze, "analyse music; optionally transcribe voice sources")
    s.add_argument("--transcribe", action="store_true"); s.add_argument("--model", default="small")
    for name, fn, h in (("plan", cmd_plan, "write a new plan revision"), ("run", cmd_run, "ingest, review, plan, critique, render, QC"),
                        ("watch", cmd_watch, "keep running and re-edit whenever new clips settle in the inbox")):
        s = add(name, fn, h)
        s.add_argument("--planner", choices=["claude", "rules"], default="claude")
        if name != "watch":
            s.add_argument("--feedback", help="notes for Claude, e.g. 'shorter intro, no clip C004'")
    s = add("render", cmd_render, "render a plan revision"); s.add_argument("--rev", type=int); s.add_argument("--stills", action="store_true")
    add("status", cmd_status, "show clips, plans and recent renders")
    s = add("doctor", cmd_doctor, "check ffmpeg, Claude Code and optional extras"); s.add_argument("--live", action="store_true", help="make one tiny Claude request")
    a = ap.parse_args(argv)
    a.fn(a)


if __name__ == "__main__":
    main()
