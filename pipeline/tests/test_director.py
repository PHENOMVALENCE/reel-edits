"""The Claude Code wrapper, exercised against a fake ``claude`` executable."""
import json
import os
import stat
import sys
from pathlib import Path

import pytest

from reelpipe.director import schemas
from reelpipe.director.claude import ClaudeError, run_step

FAKE = r'''#!{py}
import json, os, sys
log = os.environ["FAKE_LOG"]
if "--help" in sys.argv:
    print("--json-schema --max-turns --allowedTools"); sys.exit(0)
json.dump({{"argv": sys.argv[1:], "has_api_key": "ANTHROPIC_API_KEY" in os.environ, "cwd": os.getcwd()}}, open(log, "w"))
mode = os.environ.get("FAKE_MODE", "ok")
if mode == "ok":
    print(json.dumps({{"type": "result", "is_error": False, "result": "", "structured_output": {{"verdict": "ship", "issues": []}},
                       "total_cost_usd": 0.01, "session_id": "s1"}}))
elif mode == "error":
    print(json.dumps({{"type": "result", "is_error": True, "result": "Not logged in · Please run /login"}})); sys.exit(1)
elif mode == "nojson":
    print("boom")
else:
    print(json.dumps({{"type": "result", "is_error": False, "result": "I can't help with that"}}))
'''


@pytest.fixture
def fake(tmp_path, monkeypatch):
    exe = tmp_path / "claude"
    exe.write_text(FAKE.format(py=sys.executable)); exe.chmod(exe.stat().st_mode | stat.S_IEXEC)
    log = tmp_path / "log.json"
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-be-used")
    return exe, log


def test_subscription_mode_strips_api_key_and_restricts_tools(fake, tmp_path, cfg):
    exe, log = fake
    cfg["claude"]["model"] = "sonnet"
    out = run_step("critique", "hello", schemas.REVIEW, tmp_path, cfg, tmp_path / "logs", binary=str(exe))
    assert out == {"verdict": "ship", "issues": []}
    rec = json.loads(log.read_text())
    assert rec["has_api_key"] is False                     # subscription login, not the API key
    a = rec["argv"]
    assert a[a.index("--allowedTools") + 1] == "Read"
    assert a[a.index("--permission-mode") + 1] == "dontAsk"
    assert json.loads(a[a.index("--json-schema") + 1]) == schemas.REVIEW
    assert a[a.index("--model") + 1] == "sonnet"
    assert "--bare" not in a                               # bare mode would ignore the subscription login
    assert Path(rec["cwd"]).resolve() == tmp_path.resolve()
    assert list((tmp_path / "logs").glob("claude-critique-*.json"))


def test_api_key_mode_keeps_key(fake, tmp_path, cfg):
    exe, log = fake
    cfg["claude"]["auth"] = "api-key"
    run_step("critique", "x", schemas.REVIEW, tmp_path, cfg, tmp_path / "logs", binary=str(exe))
    assert json.loads(log.read_text())["has_api_key"] is True


@pytest.mark.parametrize("mode,msg", [("error", "sign in"), ("nojson", "did not return JSON"), ("refuse", "no structured output")])
def test_errors(fake, tmp_path, cfg, monkeypatch, mode, msg):
    exe, _ = fake
    monkeypatch.setenv("FAKE_MODE", mode)
    with pytest.raises(ClaudeError) as e:
        run_step("plan", "x", schemas.EDL, tmp_path, cfg, tmp_path / "logs", binary=str(exe))
    assert msg in str(e.value)


def test_missing_binary(tmp_path, cfg):
    with pytest.raises(ClaudeError):
        run_step("plan", "x", schemas.EDL, tmp_path, cfg, tmp_path / "logs", binary="/nonexistent/claude")
