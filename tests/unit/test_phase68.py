"""Phase 6.8 (Claude panel): launch files and arguments (only the ti64 tools, no built-in tools, no settings files of
the user, plan login), the ask-before gate, the two hooks, token use / readable copy from a transcript, the context of
each turn, steps tagged "by Claude". Nothing here starts Claude Code or uses any of the plan's usage."""
from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import sample_params
from ti64app import claude_chat as cc
from ti64app import claude_hook, service
from ti64app.project import Project

MID = "JU02_c300"


@pytest.fixture
def fake_claude(tmp_path, monkeypatch):
    exe = tmp_path / "bin" / "claude.exe"
    exe.parent.mkdir()
    exe.write_text("")
    monkeypatch.setattr(cc, "claude_exe", lambda: str(exe))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude_cfg"))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-pass")
    monkeypatch.setenv("CLAUDE_CODE_CHILD_SESSION", "1")           # as when the app runs under a Claude Code session
    monkeypatch.setenv("CLAUDECODE", "1")
    return exe


def test_server_tools_and_allowed_subset():
    tools = cc._server_tools()
    assert len(tools) > 40 and set(cc.TOOLS_ALLOWED) <= set(tools)
    for t in ("remove_file", "rename_project", "run_operation", "run_recipe"):
        assert t in tools and t not in cc.TOOLS_ALLOWED
    # fix 6.8.5 item 11: settings / backend changes are offered to the panel, but always asked first (D43)
    for t in ("set_figure_settings", "set_backend", "manage_export"):
        assert t in cc.TOOLS_ALLOWED and t in cc.TOOLS_ASK


def test_launch_only_ti64_tools_plan_login(project, fake_claude):
    spec = cc.launch(project.root)
    a = spec["argv"]
    assert a[a.index("--tools") + 1] == "" and "--strict-mcp-config" in a
    assert a[a.index("--setting-sources") + 1] == "" and a[a.index("--permission-mode") + 1] == "manual"
    dis = a[a.index("--disallowedTools") + 1].split(",")
    assert "mcp__ti64__remove_file" in dis and "mcp__ti64__load_map" not in dis
    assert "--session-id" in a and "--resume" not in a                 # no transcript yet: a new session
    cmdline = subprocess.list2cmdline(a)
    assert '--tools ""' in cmdline and '--setting-sources ""' in cmdline   # empty arguments survive (pywinpty)
    env = spec["env"]
    assert "ANTHROPIC_API_KEY" not in env and env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"
    assert "CLAUDE_CODE_CHILD_SESSION" not in env and "CLAUDECODE" not in env      # a clean top-level session
    assert env["CLAUDE_CONFIG_DIR"].endswith("claude_cfg")                          # the user's config is kept
    assert env["TI64_PROJECT_ROOT"] == str(project.root) and spec["cwd"] == str(project.root / "chat")
    mcp = json.loads((project.root / "chat" / "mcp.json").read_text())["mcpServers"]["ti64"]
    assert mcp["env"]["TI64_ACTOR"] == "claude" and mcp["env"]["TI64_PROJECTS_DIR"] == str(project.root.parent)
    hooks = json.loads((project.root / "chat" / "settings.json").read_text())["hooks"]
    pre = hooks["PreToolUse"][0]
    assert pre["matcher"] == "mcp__ti64__.*" and pre["hooks"][0]["args"][-1] == "pretool"
    assert hooks["UserPromptSubmit"][0]["hooks"][0]["command"].lower().endswith("python.exe")


def test_session_resumed_then_new_chat(project, fake_claude):
    sid = cc.launch(project.root)["session_id"]
    tp = cc.transcript_path(project.root, sid)
    tp.parent.mkdir(parents=True)
    tp.write_text('{"type": "user"}\n')
    spec = cc.launch(project.root)
    assert spec["resume"] and spec["argv"][spec["argv"].index("--resume") + 1] == sid
    new = cc.new_session(project.root)["session_id"]
    spec = cc.launch(project.root)
    assert new != sid and not spec["resume"] and spec["session_id"] == new


def test_transcript_path_encoding(project, fake_claude):
    p = cc.transcript_path(project.root, "abc")
    enc = p.parent.name
    assert all(c.isalnum() or c == "-" for c in enc) and p.name == "abc.jsonl"


TRANSCRIPT = [
    {"type": "user", "message": {"role": "user", "content": "Load the map"}, "timestamp": "2026-11-20T10:00:00Z"},
    {"type": "assistant", "message": {"id": "m1", "content": [{"type": "text", "text": "Loading."}],
                                      "usage": {"input_tokens": 10, "output_tokens": 5,
                                                "cache_read_input_tokens": 1000}}},
    {"type": "assistant", "message": {"id": "m1", "content": [{"type": "tool_use", "name": "mcp__ti64__load_map",
                                                               "input": {"map_id": MID}}],
                                      "usage": {"input_tokens": 10, "output_tokens": 20,
                                                "cache_read_input_tokens": 1000}}},
    {"type": "user", "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]}},
    {"type": "assistant", "message": {"id": "m2", "content": [{"type": "text", "text": "Done: 90 000 points."}],
                                      "usage": {"input_tokens": 3, "output_tokens": 7,
                                                "cache_creation_input_tokens": 50}}},
]


def test_token_use_and_readable_copy():
    t = cc.token_use(TRANSCRIPT)
    # context = the newest request's input (3 + 50), fix 6.8.1 item 14
    assert t == {"input": 13, "cache_read": 1000, "cache_write": 50, "output": 27, "answers": 2, "turns": 1,
                 "context": 53}
    txt = cc.fmt_tokens(t)
    assert "1.1 k in" in txt and "context 53" in txt and "avg 532 in" in txt
    md = cc.readable(TRANSCRIPT, "chat")
    assert "**You**" in md and "Load the map" in md and "tool `load_map`" in md and "90 000 points" in md


def test_sync_readable_writes_copy(project, fake_claude):
    sid = cc.new_session(project.root)["session_id"]
    tp = cc.transcript_path(project.root, sid)
    tp.parent.mkdir(parents=True)
    tp.write_text("\n".join(json.dumps(e) for e in TRANSCRIPT))
    t = cc.sync_readable(project.root)
    assert t["output"] == 27 and (project.root / "chat" / f"conversation_{sid[:8]}.md").is_file()


def test_context_text(project, crop300_ju02):
    service.run(project, "sample.set", sample_params(crop300_ju02))
    project.save_gui_state({"tab": "/ebsd", "selected_file": MID, "mtab": {MID: "beta"},
                            "layer": {MID: {"beta": "parent_ipf"}}})
    txt = cc.context_text(project.root)
    assert f'project="{project.root.name}"' in txt and "Tab: EBSD" in txt and f"Map: {MID}" in txt
    # map sheets are not counted as steps (fix 6.8.1 item 4: same count as History)
    assert "prior beta" in txt and "parent_ipf" in txt and "Recipe: 0 steps" in txt


def test_gate(project, crop300_ju02):
    service.run(project, "sample.set", sample_params(crop300_ju02))
    r = project.root
    assert cc.gate(r, "Bash", {})[0] == "deny"
    assert cc.gate(r, "mcp__ti64__remove_file", {})[0] == "deny"
    assert cc.gate(r, "mcp__ti64__project_summary", {})[0] == "allow"
    assert cc.gate(r, "mcp__ti64__undo", {})[0] == "ask"
    assert cc.gate(r, "mcp__ti64__load_map", {"map_id": MID})[0] == "allow"        # 90 k points: seconds
    project.update_file(MID, size=2_600_000 * cc.BYTES_PER_POINT)                  # as a full map
    d, why = cc.gate(r, "mcp__ti64__reconstruct_beta", {"map_id": MID})
    assert d == "ask" and "min" in why
    target = r / "x.txt"
    target.write_text("old")
    assert cc.gate(r, "mcp__ti64__export_odf", {"file": str(target)})[0] == "ask"


def test_gate_uses_earlier_run_time(project, crop300_ju02):
    service.run(project, "sample.set", sample_params(crop300_ju02))
    s = service.run(project, "ebsd.load", {"map_id": MID})
    r = project.recipe()
    r.step(s.id).metrics["seconds"] = 95.0
    project.save_recipe(r)
    assert cc.estimate_seconds(project.root, "load_map", {"map_id": MID}) == 95.0


def _hook(event, payload, monkeypatch, root):
    monkeypatch.setenv("TI64_PROJECT_ROOT", str(root))
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    out = io.StringIO()
    monkeypatch.setattr(sys, "stdout", out)
    assert claude_hook.main([event]) == 0
    return json.loads(out.getvalue())["hookSpecificOutput"]


def test_hooks(project, crop300_ju02, monkeypatch):
    service.run(project, "sample.set", sample_params(crop300_ju02))
    o = _hook("prompt", {"prompt": "hi"}, monkeypatch, project.root)
    assert o["hookEventName"] == "UserPromptSubmit" and project.root.name in o["additionalContext"]
    o = _hook("pretool", {"tool_name": "mcp__ti64__undo", "tool_input": {}}, monkeypatch, project.root)
    assert o["permissionDecision"] == "ask" and o["permissionDecisionReason"]
    o = _hook("pretool", {"tool_name": "mcp__ti64__get_step", "tool_input": {}}, monkeypatch, project.root)
    assert o == {"hookEventName": "PreToolUse", "permissionDecision": "allow"}


def test_hook_never_fails(monkeypatch, tmp_path):
    monkeypatch.setenv("TI64_PROJECT_ROOT", str(tmp_path / "nope"))
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    assert claude_hook.main(["prompt"]) == 0


def test_steps_tagged_by_claude(project, crop300_ju02, monkeypatch):
    from ti64app import history

    service.run(project, "sample.set", sample_params(crop300_ju02))
    monkeypatch.setattr(service, "ACTOR", "claude")
    s = service.run(project, "ebsd.load", {"map_id": MID})
    assert project.recipe().step(s.id).actor == "claude"
    assert history.status(project)["undo"][-1].endswith("by Claude")
    assert "ebsd.load" in service.undo(project)                           # undoable like any step
    assert all(x.id != s.id for x in Project.open(project.root).recipe().steps)


# ---- GUI (simulated user): button, panel, guide when Claude Code is missing ------------------------------------------
@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_claude_button_opens_panel_missing_claude(tmp_path, monkeypatch):
    from nicegui.testing.user_simulation import user_simulation

    from ti64app.gui import app as gui
    from ti64app.gui import claude_panel

    from .test_gui_pages import MAIN

    monkeypatch.setenv("TI64_CLAUDE_EXE", "none")
    claude_panel._STATUS.update(t=0.0, value=None)
    p = Project.create("cp", base=tmp_path)
    gui.STATE["project"] = None
    try:
        async with user_simulation(main_file=MAIN) as user:
            sys.modules["ti64app.gui.app"].STATE["project"] = str(p.root)
            await user.open("/files")
            await user.should_see(marker="claude_btn")
            user.find(marker="claude_btn").click()
            await user.should_see(marker="claude_guide", retries=50)
            await user.should_see("Claude Code is not installed")
            assert p.gui_state().get("claude_open") is True                 # stays open across tabs
            await user.open("/ebsd")
            await user.should_see(marker="claude_guide", retries=50)
    finally:
        gui.STATE["project"] = None
        claude_panel._STATUS.update(t=0.0, value=None)
