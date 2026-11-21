"""Requests from the ti64 MCP server (the Claude panel's process) to the app window (fix 6.8.1 items 8 and 13).

Some tools need the GUI process: a screenshot of the map view exactly as the user sees it, or a report with the
GUI's breadcrumbs and a window screenshot (as 'Save report for Claude'). The MCP server writes
<project>/chat/bridge/<id>.req.json and waits for <id>.res.json; every project page of the app polls that folder
(gui/claude_panel.py) and answers. The app also touches chat/bridge/gui_alive every 2 s, so a tool can tell at once
that no window is open and use its fallback instead of waiting.
"""
from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

ALIVE_S = 6.0


def _dir(root: Path) -> Path:
    d = Path(root) / "chat" / "bridge"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _write(f: Path, data: dict) -> None:
    tmp = f.with_name(f".{f.name}.tmp")
    tmp.write_text(json.dumps(data, default=str), encoding="utf-8")
    tmp.replace(f)


# ---- app side -------------------------------------------------------------------------------------------------------
def heartbeat(root: Path) -> None:
    f = _dir(root) / "gui_alive"
    try:
        f.write_text(str(time.time()), encoding="utf-8")
    except OSError:
        pass


def pending(root: Path) -> list[tuple[str, dict]]:
    out = []
    d = Path(root) / "chat" / "bridge"
    if not d.is_dir():
        return out
    for f in sorted(d.glob("*.req.json")):
        try:
            out.append((f.name[:-len(".req.json")], json.loads(f.read_text(encoding="utf-8"))))
        except (OSError, ValueError):
            continue
    return out


def answer(root: Path, rid: str, data: dict) -> None:
    d = _dir(root)
    _write(d / f"{rid}.res.json", data)
    (d / f"{rid}.req.json").unlink(missing_ok=True)


# ---- MCP side -------------------------------------------------------------------------------------------------------
def gui_alive(root: Path) -> bool:
    f = Path(root) / "chat" / "bridge" / "gui_alive"
    try:
        return time.time() - f.stat().st_mtime < ALIVE_S
    except OSError:
        return False


def request(root: Path, kind: str, args: dict | None = None, timeout: float = 20.0) -> dict | None:
    """Ask the app window; its answer (dict), or None when no window answered in time."""
    if not gui_alive(root):
        return None
    d = _dir(root)
    rid = uuid.uuid4().hex[:12]
    req, res = d / f"{rid}.req.json", d / f"{rid}.res.json"
    _write(req, {"kind": kind, "args": args or {}, "time": time.time()})
    t_end = time.time() + timeout
    while time.time() < t_end:
        if res.is_file():
            try:
                out = json.loads(res.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                time.sleep(0.05)
                continue
            res.unlink(missing_ok=True)
            return out
        time.sleep(0.1)
    req.unlink(missing_ok=True)
    return None
