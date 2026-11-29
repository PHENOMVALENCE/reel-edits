"""Run Claude Code headless (``claude -p``) for one structured director step.

Authentication
--------------
``auth = "subscription"`` (default) uses your own Claude Pro/Max/Team login: either the one
``claude`` stores after you sign in once on this machine, or ``CLAUDE_CODE_OAUTH_TOKEN`` from
``claude setup-token``. API-key variables are removed from the child environment, because
``claude -p`` would otherwise prefer them over the subscription.
``auth = "api-key"`` uses ``ANTHROPIC_API_KEY`` (Claude Console billing) instead.
``auth = "auto"`` leaves the environment as is (Claude Code's own precedence applies).

The CLI is the unmodified Claude Code binary. Run this pipeline for your own reels; Anthropic's
terms do not allow offering a service that routes other people's requests through your
subscription (use API keys for that). See docs/pipeline.md.

Safety
------
Claude only gets the Read tool (``--allowedTools Read`` with ``--permission-mode dontAsk``), the
working directory is the project folder, and every call is logged under ``logs/``.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from pathlib import Path

SYSTEM_PROMPT = Path(__file__).with_name("system.md")


class ClaudeError(RuntimeError):
    pass


_HELP: dict[str, str] = {}


def _supports(exe: str, flag: str) -> bool:
    """True when ``claude --help`` lists ``flag`` (flags differ between Claude Code versions)."""
    if exe not in _HELP:
        try:
            _HELP[exe] = subprocess.run([exe, "--help"], capture_output=True, text=True, timeout=30).stdout
        except Exception:
            _HELP[exe] = ""
    return flag in _HELP[exe]


def claude_env(auth: str) -> dict:
    env = dict(os.environ)
    if auth == "subscription":
        for k in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL"):
            env.pop(k, None)
    elif auth == "api-key" and not env.get("ANTHROPIC_API_KEY"):
        raise ClaudeError("auth is 'api-key' but ANTHROPIC_API_KEY is not set")
    return env


def run_step(step: str, prompt: str, schema: dict, cwd: Path, cfg: dict, log_dir: Path,
             binary: str | None = None) -> dict:
    """Run one step and return its ``structured_output``. Raises ClaudeError on failure."""
    c = cfg.get("claude", {})
    exe = binary or c.get("binary") or os.environ.get("REEL_CLAUDE_BIN") or "claude"
    if not shutil.which(exe) and not Path(exe).exists():
        raise ClaudeError(f"'{exe}' not found. Install Claude Code: npm install -g @anthropic-ai/claude-code")
    args = [exe, "-p", prompt,
            "--output-format", "json",
            "--json-schema", json.dumps(schema),
            "--append-system-prompt", SYSTEM_PROMPT.read_text(),
            "--allowedTools", "Read",
            "--permission-mode", "dontAsk"]
    if c.get("max_turns") and _supports(exe, "--max-turns"):
        args += ["--max-turns", str(int(c["max_turns"]))]
    if c.get("model"):
        args += ["--model", c["model"]]
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    t0 = time.time()
    try:
        p = subprocess.run(args, cwd=cwd, env=claude_env(c.get("auth", "subscription")), capture_output=True,
                           text=True, timeout=int(c.get("timeout_s", 900)))
    except subprocess.TimeoutExpired as e:
        raise ClaudeError(f"{step}: timed out after {e.timeout}s") from e
    log = {"step": step, "seconds": round(time.time() - t0, 1), "returncode": p.returncode,
           "stderr": p.stderr[-4000:], "prompt": prompt}
    try:
        out = json.loads(p.stdout)
    except json.JSONDecodeError:
        log["stdout"] = p.stdout[-4000:]
        (log_dir / f"claude-{step}-{stamp}.json").write_text(json.dumps(log, indent=1))
        raise ClaudeError(f"{step}: Claude Code did not return JSON (exit {p.returncode}): {p.stdout[-300:] or p.stderr[-300:]}")
    log["response"] = {k: out.get(k) for k in ("is_error", "subtype", "result", "total_cost_usd", "usage", "session_id", "num_turns")}
    (log_dir / f"claude-{step}-{stamp}.json").write_text(json.dumps(log, indent=1, default=str))
    if out.get("is_error") or p.returncode != 0:
        msg = str(out.get("result") or out.get("subtype") or p.stderr)[-400:]
        hint = ""
        if "login" in msg.lower() or "auth" in msg.lower():
            hint = " Run `claude` once and sign in, or set CLAUDE_CODE_OAUTH_TOKEN from `claude setup-token`."
        raise ClaudeError(f"{step}: {msg}{hint}")
    so = out.get("structured_output")
    if so is None:
        raise ClaudeError(f"{step}: no structured output (Claude may have declined): {str(out.get('result'))[:300]}")
    return so
