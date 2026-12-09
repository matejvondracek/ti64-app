"""Claude panel, GUI-independent part (phase 6.8): YOUR Claude Code, run interactively in a terminal on the right of
the app window (gui/claude_panel.py), signed in with your own Claude plan. The app only hosts the terminal; nothing
here calls the Claude API itself (docs/decisions.md D38: why a terminal and not the Agent SDK).

Per project, everything lives in <project>/chat/ (projects/ is git-ignored):
  mcp.json        the only MCP server Claude Code gets: the app's ti64 server, run with TI64_ACTOR=claude (its steps are
                  recipe steps tagged "by Claude", undoable) and TI64_PROJECTS_DIR = the project's parent folder
  settings.json   hooks: UserPromptSubmit adds the app state (project, sample, map, tab, recipe summary) to every turn;
                  PreToolUse allows the ti64 tools, asks before deleting / overwriting / runs of about a minute or more
  session.json    the Claude Code session of this project (resumed when the panel opens again; "New chat" = new one)
  conversation_<id>.md  a readable copy of each session (from Claude Code's transcript)

Claude Code is started with no built-in tools (--tools ""), no other MCP servers (--strict-mcp-config), no settings
files of yours (--setting-sources ""), no CLAUDE.md / memory files, and only the ti64 tools TOOLS_ALLOWED (the others
are disallowed). Its transcript stays where Claude Code keeps it (~/.claude/projects/<encoded chat folder>/), on this
machine only.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from datetime import datetime
from pathlib import Path

from .settings import REPO_ROOT, load_settings

SERVER = "ti64"
# the ti64 tools the panel may use (phase 6.8 item 3: list files, load, cleanup, grains, reconstruction, grain size,
# texture, elastic, export, read results, undo / redo); every other tool of the server is disallowed
TOOLS_READ = ("list_backends", "get_settings", "project_summary", "get_step", "get_sample_sheet", "map_directions",
              "viewer_layers", "recipe_history", "export_log", "get_annotations", "elastic_presets", "verify_outputs",
              # fix 6.8.1 items 8 / 11: the view as the user sees it, files of the project, SEM image sets
              "get_view", "view_screenshot", "open_file", "scan_sem_images",
              # fix 6.8.5 items 11-12: projects, documentation, band preview of a scratch repair
              "projects", "read_docs", "scratch_band_preview", "list_operations")
TOOLS_RUN = ("load_map", "cleanup_map", "clean_map_step", "add_default_cleanup", "calc_grains", "compute_map",
             "check_or_refinement", "reconstruct_beta", "recon_figure", "recon_sweep", "grain_size", "grain_size_figure", "texture",
             "elastic_properties", "sample_youngs_modulus", "make_figure", "export_map", "export_odf",
             "export_again",
             # fix 6.8.1 items 8-13: view, exports like the GUI, sheets, files, stitching, reports
             "set_view", "export_result", "set_map_sheet", "set_sample_sheet", "auto_assign_files", "assign_file",
             "stitch", "export_stitch", "save_report",
             # fix 6.8.5 item 11 (report 1331): annotations / ROIs, scratch repair, crack overlay, projects and
             # linking, compare backends, figure style and settings, project backend, stale steps, exported files
             "edit_annotations", "set_annotations", "scratch_repair", "crack_overlay", "create_project", "link_map",
             "link_files", "compare_backends", "set_figure_style", "set_figure_settings", "set_backend",
             "refresh_stale", "replay_project", "manage_export")
TOOLS_ASK = ("set_map_sheet", "set_sample_sheet", "save_report",       # always shown to the user before they run
             "set_figure_settings", "set_backend", "create_project", "link_map", "link_files", "set_annotations",
             "manage_export", "refresh_stale")
TOOLS_UNDO = ("undo", "redo")
TOOLS_ALLOWED = TOOLS_READ + TOOLS_RUN + TOOLS_UNDO
LONG_S = 60.0                     # ask before a run expected to take about this long or longer

# rough run time per million measurements (s) when the project has no earlier run of the same step on that map;
# measured on the JU02 / JU04 maps with pymtex (MATLAB: x 1.5 + engine start)
SECONDS_PER_MPT = {"load_map": 15, "cleanup_map": 25, "clean_map_step": 8, "add_default_cleanup": 30,
                   "calc_grains": 15, "compute_map": 20, "reconstruct_beta": 40, "recon_figure": 8,
                   "check_or_refinement": 20,
                   "recon_sweep": 400, "grain_size": 10, "grain_size_figure": 4, "texture": 25,
                   "elastic_properties": 30, "sample_youngs_modulus": 30, "make_figure": 5, "export_map": 4,
                   "export_odf": 2, "export_again": 4, "compare_backends": 120, "replay_project": 200,
                   "scratch_repair": 60}
OP_OF_TOOL = {"load_map": "ebsd.load", "cleanup_map": "ebsd.cleanup", "clean_map_step": "ebsd.clean",
              "calc_grains": "grains.calc", "compute_map": "map.compute", "reconstruct_beta": "recon.run",
              "check_or_refinement": "recon.or_check",
              "recon_sweep": "recon.sweep", "grain_size": "grainsize.run", "texture": "texture.run",
              "elastic_properties": "elastic.run"}
BYTES_PER_POINT = 85              # TSL .ang text, per measurement (for the size of a map from its file size)

SYSTEM_APPEND = """You are the Claude panel inside the Ti64 EBSD/BSE app (EBSD + BSE analysis of EBM Ti-6Al-4V: \
alpha + retained beta). The user sees this terminal on the right of the app window and the app itself on the left.
- Work only through the ti64 tools. Pass project=<the project folder name> from the app state that is added to each \
message; the app state also says which map, sample and tab the user is looking at - use that map unless told otherwise.
- Every analysis you run becomes a recipe step tagged "by Claude" in the app's History; the user can undo it. Say \
which steps you ran.
- Never guess physical inputs (build direction, input state raw / OIM-cleaned, 4-point-bending geometry, map axes and \
labels, position, indexing method, material). set_map_sheet / set_sample_sheet only with values the user gave in this \
chat, exactly as given; if one is missing, ask (or say where to enter it: Files tab, map / sample sheet). The app asks \
the user to confirm every sheet change; it is undoable.
- Figures (make_figure, recon_figure, grain_size_figure) are display, not recipe steps: they appear on the EBSD tab's \
Results tab tagged "by Claude" and return a view_id.
- Before exporting or describing a map, look at the view: get_view (map kind, legends with position / size / bar \
length, not-indexed colour) or view_screenshot. export_map uses the on-screen layout by default (same as the Export \
button); change the layout with set_view rather than export options.
- read_docs: the app's documentation (how-to, decisions with DOIs, the prior-beta method); read it before answering "how do I ..." questions or saying a feature does not exist.
- Exports without file= go where the Export dialog would save them (its default folder and name scheme; get_view export_default shows both); file= may be a folder. manage_export renames / moves / deletes ONLY exported files; ask before deleting. scratch_band_preview shows the band before scratch_repair.
- open_file reads project files and outputs (images, CSV / XLSX / TXT). auto_assign_files: show the proposal first, \
then apply. save_report: only after the user agreed; show them the description.
- Orientation relationship: reconstructions use ideal Burgers unless the user chooses the refined OR. \
check_or_refinement refines it and returns dev_deg: always tell the user that angle (and that it is the value of the \
backend used). Use or_choice='refined' only when the user asked for it; above 5 deg it is not recommended: say so and \
ask before passing refined_above_5deg_confirmed=true. If the report says failed=true, tell the user "OR refinement \
failed - Burgers kept" with fail_reason; the refined OR cannot be used then.
- Units: um, deg, MPa. Long steps on full maps take 10 s - 3 min; say so before starting them.
- Keep answers short and concrete; give numbers with units and the step id they come from."""


# ---- Claude Code on this PC ------------------------------------------------------------------------------------------
def claude_exe() -> str | None:
    """claude.exe: TI64_CLAUDE_EXE (tests; 'none' = not installed), Settings > Claude panel path, else PATH, else the
    native installer's place (~/.local/bin)."""
    forced = os.environ.get("TI64_CLAUDE_EXE")
    if forced:
        return forced if forced.lower() != "none" and Path(forced).is_file() else None
    p = load_settings().claude.claude_path
    if p and Path(p).is_file():
        return p
    found = shutil.which("claude")
    if found:
        return found
    for c in (Path.home() / ".local" / "bin" / "claude.exe", Path.home() / ".local" / "bin" / "claude"):
        if c.is_file():
            return str(c)
    return None


def _run(args: list[str], timeout: float = 25, cwd: str | None = None) -> subprocess.CompletedProcess:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                          cwd=cwd, creationflags=flags, stdin=subprocess.DEVNULL)


def status() -> dict:
    """Is Claude Code installed and signed in? Costs no usage (claude --version, claude auth status --json).
    {installed, path, version, logged_in, auth_method, plan, message}; never the e-mail address."""
    exe = claude_exe()
    out: dict = {"installed": bool(exe), "path": exe, "version": None, "logged_in": False, "auth_method": None,
                 "plan": None, "message": ""}
    if not exe:
        out["message"] = ("Claude Code is not installed (claude.exe not found on PATH or in ~/.local/bin). Install it "
                          "from https://code.claude.com, sign in with your Claude account, then press 'Check again'.")
        return out
    try:
        v = _run([exe, "--version"], 20)
        out["version"] = (v.stdout or "").strip().split(" ")[0] or None
        a = _run([exe, "auth", "status", "--json"], 25)
        d = json.loads(a.stdout or "{}")
    except (OSError, subprocess.TimeoutExpired, ValueError) as e:
        out["message"] = f"Claude Code did not answer ({type(e).__name__}: {e}). Run 'claude' once in a terminal."
        return out
    out["logged_in"] = bool(d.get("loggedIn"))
    out["auth_method"] = d.get("authMethod")
    out["plan"] = d.get("subscriptionType") or d.get("planTier")
    out["projects_dir"] = d.get("projectsDirectory")
    if not out["logged_in"]:
        out["message"] = ("Claude Code is installed but not signed in. Open a terminal, run 'claude' and sign in with "
                          "your Claude account (/login), then press 'Check again'.")
    return out


def test_connection() -> dict:
    """One tiny real request ('Reply with OK') through Claude Code, with no tools: proves the sign-in works. Uses a
    little of your plan's usage. {ok, reply, seconds, message}."""
    import time  # noqa: PLC0415

    exe = claude_exe()
    if not exe:
        return {"ok": False, "reply": "", "seconds": 0.0, "message": "Claude Code is not installed."}
    t0 = time.perf_counter()
    try:
        r = _run([exe, "-p", "Reply with the single word OK.", "--tools", "", "--strict-mcp-config",
                  "--setting-sources", "", "--no-session-persistence", "--model", "haiku"], 120,
                 cwd=str(Path.home()))
    except (OSError, subprocess.TimeoutExpired) as e:
        return {"ok": False, "reply": "", "seconds": round(time.perf_counter() - t0, 1),
                "message": f"No answer from Claude Code: {type(e).__name__}: {e}"}
    reply = (r.stdout or "").strip()
    ok = r.returncode == 0 and "ok" in reply.lower()
    return {"ok": ok, "reply": reply[:200], "seconds": round(time.perf_counter() - t0, 1),
            "message": "" if ok else ((r.stderr or reply or "no output").strip()[:400])}


# ---- per project: chat folder, launch files, session --------------------------------------------------------------
def chat_dir(project_root: Path) -> Path:
    d = Path(project_root) / "chat"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _mcp_command() -> tuple[str, list[str]]:
    exe = Path(sys.executable).with_name("Scripts") / "ti64.exe"
    if not exe.is_file():
        exe = Path(sys.executable).parent / "Scripts" / "ti64.exe"
    if exe.is_file():
        return str(exe), ["mcp"]
    return sys.executable, ["-m", "ti64app.cli", "mcp"]


def _python() -> str:
    """python.exe (not pythonw.exe) for the hooks: Claude Code reads their stdout."""
    p = Path(sys.executable)
    if p.name.lower() == "pythonw.exe" and p.with_name("python.exe").is_file():
        return str(p.with_name("python.exe"))
    return str(p)


def write_launch_files(project_root: Path) -> dict[str, Path]:
    """chat/mcp.json and chat/settings.json for this project (rewritten at every start)."""
    from .project import write_json  # noqa: PLC0415

    root = Path(project_root)
    d = chat_dir(root)
    cmd, args = _mcp_command()
    env = {"TI64_PROJECTS_DIR": str(root.parent), "TI64_ACTOR": "claude",
           "PYTHONPATH": str(REPO_ROOT / "python")}
    for k in ("TI64_PREFS", "TI64_SETTINGS"):
        if os.environ.get(k):
            env[k] = os.environ[k]
    write_json(d / "mcp.json", {"mcpServers": {SERVER: {"type": "stdio", "command": cmd, "args": args, "env": env}}})
    hook = lambda event: {"type": "command", "command": _python(),  # noqa: E731
                          "args": ["-m", "ti64app.claude_hook", event], "timeout": 30}
    write_json(d / "settings.json", {
        "hooks": {"UserPromptSubmit": [{"hooks": [hook("prompt")]}],
                  "PreToolUse": [{"matcher": f"mcp__{SERVER}__.*", "hooks": [hook("pretool")]}]}})
    return {"mcp": d / "mcp.json", "settings": d / "settings.json"}


def session_file(project_root: Path) -> Path:
    return chat_dir(project_root) / "session.json"


def load_session(project_root: Path) -> dict:
    f = session_file(project_root)
    try:
        return json.loads(f.read_text(encoding="utf-8")) if f.is_file() else {}
    except (OSError, ValueError):
        return {}


def new_session(project_root: Path) -> dict:
    """'New chat': a new session id for this project (the old conversation stays on disk and in its readable copy)."""
    from .project import write_json  # noqa: PLC0415

    s = {"session_id": str(uuid.uuid4()), "created": datetime.now().isoformat(timespec="seconds"),
         "started": False}
    write_json(session_file(project_root), s)
    return s


def transcript_path(project_root: Path, session_id: str, projects_dir: str | Path | None = None) -> Path:
    """Claude Code's transcript of a session: <claude projects dir>/<chat folder with every non-alphanumeric
    character replaced by '-'>/<session id>.jsonl (code.claude.com/docs/en/agent-sdk/sessions)."""
    base = Path(projects_dir) if projects_dir else (
        Path(os.environ["CLAUDE_CONFIG_DIR"]) / "projects" if os.environ.get("CLAUDE_CONFIG_DIR")
        else Path.home() / ".claude" / "projects")
    enc = re.sub(r"[^A-Za-z0-9]", "-", str(chat_dir(project_root).resolve()))
    d = base / enc
    if len(enc) > 200 and not d.is_dir():                   # long names are truncated + hashed by Claude Code
        hits = [x for x in base.glob(enc[:200] + "*") if x.is_dir()]
        if hits:
            d = hits[0]
    return d / f"{session_id}.jsonl"


def launch(project_root: Path, cols: int = 100, rows: int = 30) -> dict:
    """What to start for this project's chat: {argv, cwd, env, session_id, resume}. Resumes the stored session if
    Claude Code has its transcript, else starts it under the stored (or a new) id."""
    root = Path(project_root)
    exe = claude_exe()
    if not exe:
        raise FileNotFoundError("Claude Code (claude.exe) is not installed")
    files = write_launch_files(root)
    s = load_session(root) or new_session(root)
    sid = s["session_id"]
    resume = transcript_path(root, sid).is_file()
    st = load_settings().claude
    disallowed = [f"mcp__{SERVER}__{t}" for t in _server_tools() if t not in TOOLS_ALLOWED]
    # --permission-mode manual: Claude Code asks before every call the hook does not allow (no auto-mode classifier
    # deciding instead of the user)
    argv = [exe, "--tools", "", "--strict-mcp-config", "--mcp-config", str(files["mcp"]),
            "--settings", str(files["settings"]), "--setting-sources", "", "--permission-mode", "manual",
            "--append-system-prompt", SYSTEM_APPEND, "-n", f"ti64: {root.name}"]
    if disallowed:
        argv += ["--disallowedTools", ",".join(disallowed)]
    if st.model:
        argv += ["--model", st.model]
    argv += ["--resume", sid] if resume else ["--session-id", sid]
    # a clean, top-level Claude Code: nothing inherited from a Claude Code session the app may have been started from
    # (CLAUDECODE, CLAUDE_CODE_CHILD_SESSION, ... turned off transcript saving); CLAUDE_CONFIG_DIR (where the user's
    # Claude Code keeps its login and sessions) is kept
    base_env = {k: v for k, v in os.environ.items()
                if not (k.upper().startswith(("CLAUDE", "CLAUDECODE")) and k.upper() != "CLAUDE_CONFIG_DIR")}
    env = {**base_env, "TI64_PROJECT_ROOT": str(root), "PYTHONPATH": str(REPO_ROOT / "python"),
           "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
           "CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS": "1", "CLAUDE_CODE_DISABLE_TERMINAL_TITLE": "1",
           "COLUMNS": str(cols), "LINES": str(rows)}
    for k in ("TI64_ACTOR", "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):   # plan login only (phase 6.8 item 2)
        env.pop(k, None)
    from .project import write_json  # noqa: PLC0415

    write_json(session_file(root), {**s, "started": True, "model": st.model or "default",
                                    "last_start": datetime.now().isoformat(timespec="seconds")})
    return {"argv": argv, "cwd": str(chat_dir(root)), "env": env, "session_id": sid, "resume": resume}


def _server_tools() -> list[str]:
    """Names of every tool of the ti64 MCP server (read from its source; importing it would start nothing, but is
    slow)."""
    src = (Path(__file__).parent / "mcp_server.py").read_text(encoding="utf-8")
    return re.findall(r"@server\.tool\(\)\s*\ndef (\w+)\(", src)


# ---- transcript: tokens, readable copy ----------------------------------------------------------------------------
def read_transcript(path: Path) -> list[dict]:
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        continue
    except OSError:
        pass
    return out


def token_use(entries: list[dict]) -> dict:
    """Tokens of a chat, summed over Claude's answers (each answer counted once): input (uncached), cache read,
    cache write, output, turns."""
    seen: dict[str, dict] = {}
    for e in entries:
        m = e.get("message") if isinstance(e.get("message"), dict) else None
        if e.get("type") != "assistant" or not m or not isinstance(m.get("usage"), dict):
            continue
        seen[m.get("id") or e.get("uuid") or str(len(seen))] = m["usage"]
    tot = {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0, "answers": len(seen), "context": 0}
    if seen:                                    # the context of the newest request = what the next one re-sends
        u = list(seen.values())[-1]
        tot["context"] = sum(int(u.get(k) or 0) for k in ("input_tokens", "cache_read_input_tokens",
                                                          "cache_creation_input_tokens"))
    for u in seen.values():
        tot["input"] += int(u.get("input_tokens") or 0)
        tot["cache_read"] += int(u.get("cache_read_input_tokens") or 0)
        tot["cache_write"] += int(u.get("cache_creation_input_tokens") or 0)
        tot["output"] += int(u.get("output_tokens") or 0)
    tot["turns"] = sum(1 for e in entries if e.get("type") == "user" and _user_text(e))
    return tot


def _user_text(e: dict) -> str:
    m = e.get("message") or {}
    c = m.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
    return ""


def fmt_tokens(t: dict) -> str:
    k = lambda n: f"{n / 1000:.1f} k" if n >= 1000 else str(n)  # noqa: E731
    tin = t["input"] + t["cache_read"] + t["cache_write"]
    avg = tin / t["answers"] if t.get("answers") else 0
    return (f"context {k(t.get('context', 0))} · this chat: {k(tin)} in ({k(t['cache_read'])} from cache) · "
            f"{k(t['output'])} out · {t['answers']} answers (avg {k(round(avg))} in)")


# the tooltip of the token line (fix 6.8.1 item 14, report 2238_question)
TOKENS_TIP = ("How to read these numbers: every request to Claude re-sends the whole context: Claude Code's "
              "instructions, the list of the app's ti64 tools and the chat so far (your messages, Claude's answers, "
              "tool results). 'context' = the size of that context in the newest request, i.e. what the next one "
              "sends again. 'in' adds up the context of EVERY request of this chat, so it grows quickly: 20 answers "
              "with about 45 k context each are about 900 k in. 'from cache' is the part re-used unchanged from the "
              "previous request (prompt caching): it counts much less against your plan's usage limits than new "
              "input. 'out' = what Claude wrote. 'avg' = 'in' per answer. A tool call is a separate answer, so one "
              "reply of yours can be several answers. 'New chat' starts again from a small context. Claude Code's "
              "/usage and /context (type them in the terminal) show its own view.")


def readable(entries: list[dict], title: str) -> str:
    """The conversation as Markdown: your messages, Claude's text, one line per tool call."""
    L = [f"# {title}", ""]
    for e in entries:
        m = e.get("message") or {}
        if e.get("type") == "user":
            txt = _user_text(e).strip()
            if txt and not e.get("isMeta"):
                L += [f"**You** ({(e.get('timestamp') or '')[:19].replace('T', ' ')}):", "", txt, ""]
        elif e.get("type") == "assistant":
            for b in m.get("content") or []:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "text" and b.get("text", "").strip():
                    L += ["**Claude:**", "", b["text"].strip(), ""]
                elif b.get("type") == "tool_use":
                    name = str(b.get("name", "")).replace(f"mcp__{SERVER}__", "")
                    args = json.dumps(b.get("input") or {}, ensure_ascii=False)
                    L += [f"- tool `{name}` {args[:300]}", ""]
    return "\n".join(L)


def sync_readable(project_root: Path) -> dict | None:
    """Update chat/conversation_<id8>.md from Claude Code's transcript (if it changed) and return the token use."""
    s = load_session(project_root)
    if not s.get("session_id"):
        return None
    tp = transcript_path(project_root, s["session_id"])
    if not tp.is_file():
        return {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0, "answers": 0, "turns": 0}
    entries = read_transcript(tp)
    out = chat_dir(project_root) / f"conversation_{s['session_id'][:8]}.md"
    try:
        if not out.is_file() or out.stat().st_mtime < tp.stat().st_mtime:
            from .project import atomic_write_text  # noqa: PLC0415

            atomic_write_text(out, readable(entries, f"Claude chat {s['session_id']} "
                                                     f"(project {Path(project_root).name})"))
    except OSError:
        pass
    return token_use(entries)


# ---- the app state added to every turn (UserPromptSubmit hook) ----------------------------------------------------
TAB_NAMES = {"/files": "Files", "/view": "View", "/ebsd": "EBSD", "/crack": "Crack", "/stitch": "Stitch"}


def context_text(project_root: Path) -> str:
    """Current project, sample, map, tab and a short recipe summary, from the project's files (gui_state.json is
    written by the GUI as the user moves around). Short: it goes into every turn."""
    from collections import Counter  # noqa: PLC0415

    from .project import Project  # noqa: PLC0415

    p = Project.open(Path(project_root))
    info = p.info()
    gs = p.gui_state()
    tab = gs.get("tab") or "/files"
    mid = gs.get("selected_file")
    m = p.file(mid) if mid else None
    L = ["[ti64 app state, added automatically to this message]",
         f"Project: {info.name} (pass project=\"{p.root.name}\" to the ti64 tools); backend {info.backend}."]
    where = f"Tab: {TAB_NAMES.get(tab, tab)}."
    if m is not None:
        mt = (gs.get("mtab") or {}).get(m.id, "alpha")
        kinds = (gs.get("layer") or {}).get(m.id) or {}
        where += (f" Map: {m.id}" + (f" '{m.display_name}'" if getattr(m, "display_name", None) else "")
                  + f" (file {Path(m.file).name}, sample {m.sample_id or 'unassigned'}, "
                  f"{'missing file' if not Path(m.file).is_file() else 'linked'})")
        if tab == "/ebsd":
            where += f"; map tab {'prior beta' if mt == 'beta' else 'Map (alpha)'}"
            if kinds.get(mt):
                where += f", shown: {kinds[mt]}"
        where += "."
    L.append(where)
    from .recovery import SHEET_OPS, counts_text, recipe_counts  # noqa: PLC0415

    steps = p.recipe().steps
    live = [s for s in steps if not s.stale and s.op not in SHEET_OPS]
    # the same counting as History and project_summary (fix 6.8.1 item 4): map-sheet entries are not steps
    L.append(f"Recipe: {counts_text(recipe_counts(steps))}.")
    per_map: dict[str, Counter] = {}
    for s in live:
        per_map.setdefault(s.params.get("map_id") or "-", Counter())[s.op] += 1
    for k, c in list(per_map.items())[:6]:
        L.append(f"  {k}: " + ", ".join(f"{op}{f' x{n}' if n > 1 else ''}" for op, n in c.items()))
    tail = [f"{s.op} {s.params.get('map_id', '')} ({s.id}{', by Claude' if s.actor == 'claude' else ''})".strip()
            for s in live[-3:]]
    if tail:
        L.append("Last steps: " + "; ".join(tail) + ".")
    return "\n".join(L)


# ---- ask before deleting, overwriting or long runs (PreToolUse hook) ------------------------------------------------
def estimate_seconds(project_root: Path, tool: str, args: dict) -> float | None:
    """Expected run time of a ti64 tool call: the longest earlier run of the same step on the same map in this
    project, else SECONDS_PER_MPT x the map's size (MATLAB x 1.5). None = no estimate (read-only / unknown map)."""
    from .project import Project  # noqa: PLC0415

    if tool not in SECONDS_PER_MPT:
        return None
    try:
        p = Project.open(Path(project_root))
    except Exception:  # noqa: BLE001
        return None
    mid = args.get("map_id")
    op = OP_OF_TOOL.get(tool)
    if op and mid:
        past = [s.metrics.get("seconds", 0.0) for s in p.recipe().steps
                if s.op == op and s.params.get("map_id") == mid]
        if past:
            return float(max(past))
    if tool == "sample_youngs_modulus":
        mids = [m.id for m in p.files() if m.kind == "ang" and m.sample_id == args.get("sample_id")]
    else:
        mids = [mid] if mid else []
    npts = 0.0
    for k in mids:
        m = p.file(k)
        if m is not None and m.size:
            npts += m.size / BYTES_PER_POINT
    if not npts:
        return None
    sec = SECONDS_PER_MPT[tool] * npts / 1e6
    if (args.get("backend") or p.info().backend) == "matlab":
        sec *= 1.5
    if tool == "recon_sweep":
        grid = args.get("grid") or {}
        n = 1
        for v in grid.values() if isinstance(grid, dict) else []:
            n *= max(1, len(v) if isinstance(v, (list, tuple)) else 1)
        sec *= max(1, n) / 4
    return sec


def gate(project_root: Path | None, tool_name: str, args: dict) -> tuple[str, str]:
    """('allow' | 'ask' | 'deny', reason) for one tool call of the panel."""
    if not tool_name.startswith(f"mcp__{SERVER}__"):
        return "deny", "Only the app's ti64 tools are available in this panel."
    tool = tool_name.split("__", 2)[2]
    if tool not in TOOLS_ALLOWED:
        return "deny", f"'{tool}' is not available to Claude in this app (use the app itself for it)."
    if tool in TOOLS_UNDO:
        return "ask", (f"Claude wants to {tool} the last action of the project"
                       + (" (it is removed from the recipe; redo brings it back)." if tool == "undo" else "."))
    if tool in TOOLS_ASK:
        vals = {k: v for k, v in args.items() if k != "project" and v is not None}
        if tool == "manage_export" and args.get("action") == "delete":       # Claude asks before deleting
            return "ask", (f"Claude wants to DELETE the exported file of export {args.get('export_id')} from disk "
                           "(the copy kept in the project stays; 'Export again' can write it again).")
        what = {"save_report": "save a report for Claude (reports folder)",
                "set_map_sheet": f"change the map sheet of {args.get('map_id')}",
                "set_sample_sheet": f"change the sample sheet of {args.get('sample_id')}",
                "set_figure_settings": "change the Settings figure defaults (all projects)",
                "set_backend": "switch the default backend" + (f" of project {args.get('project')}"
                                                               if args.get("project") else ""),
                "create_project": f"create the project {args.get('name')!r}",
                "link_map": f"link the map {args.get('map_file')}",
                "link_files": "link files to the project",
                "set_annotations": f"replace ALL annotations / ROIs of {args.get('map_id')} (undoable)",
                "manage_export": f"{args.get('action')} the exported file of export {args.get('export_id')}",
                "refresh_stale": "re-run the stale steps" + (f" of {args.get('map_id')}" if args.get("map_id")
                                                             else " of the project") + " (undoable)"}[tool]
        return "ask", f"Claude wants to {what}: " + json.dumps(vals, ensure_ascii=False)[:600]
    if tool == "auto_assign_files" and args.get("apply"):
        return "ask", ("Claude wants to assign files to samples: "
                       + (json.dumps(args.get("assignments"), ensure_ascii=False)[:600] if args.get("assignments")
                          else "the proposal shown (suggested from the file / folder names)") + " (undoable).")
    if tool == "edit_annotations" and args.get("delete"):
        return "ask", (f"Claude wants to delete {len(args['delete'])} annotation(s) / ROI(s) of {args.get('map_id')}: "
                       + ", ".join(map(str, args["delete"])) + " (undoable).")
    if tool == "scratch_repair" and not (args.get("preview") or args.get("profile")):
        return "ask", (f"Claude wants to repair a scratch on {args.get('map_id')} (experimental; width "
                       f"{args.get('width_um', 5)} um; undoable; dependent results are re-run).")
    target = args.get("file")
    if tool in ("export_odf", "export_again", "export_map", "export_result", "export_stitch") and target \
            and Path(target).is_file():                   # a folder: the default name, never overwriting
        return "ask", f"This overwrites the existing file {target}."
    if tool == "export_again" and not target and project_root:
        try:
            from .exportlog import load as load_log  # noqa: PLC0415

            e = next((x for x in load_log(Path(project_root)) if x.id == args.get("export_id")), None)
            if e is not None and e.file and Path(e.file).exists():
                return "ask", f"This writes the export again to {e.file}, overwriting it."
        except Exception:  # noqa: BLE001
            pass
    if project_root:
        sec = estimate_seconds(Path(project_root), tool, args)
        if sec is not None and sec >= LONG_S:
            mins = sec / 60
            return "ask", (f"'{tool}' on {args.get('map_id') or args.get('sample_id') or 'this project'} will "
                           f"probably take {'about %d min' % round(mins) if mins >= 1.5 else 'about a minute'} "
                           "(the app stays usable meanwhile).")
    return "allow", ""
