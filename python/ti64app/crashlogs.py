"""Copies of MATLAB engine crash dumps and logs for Claude (phase 6.7 fix 2, report 1922).

On every engine crash the app copies the engine log (matlab-engine-<pid>.log) and the crash dump
(matlab_crash_dump.<pid>-<n>) from %APPDATA%/ti64app/logs/ into <repo>/logs/matlab/<date>_<dump name>/ (git-ignored:
`logs/`), with the user name, home paths, host name and the licence / entitlement number / session key removed, so
Claude can read them from the repository. The dump's stack trace (and the assertion / fault line) goes into the error
list of 'Save report for Claude' (breadcrumbs), so the report itself shows where MATLAB died.
"""
from __future__ import annotations

import getpass
import os
import re
from datetime import datetime
from pathlib import Path

from .settings import REPO_ROOT

CRASH_DIR = REPO_ROOT / "logs" / "matlab"
# "Key : value" lines of a MATLAB crash dump whose value identifies the user / machine / licence
_PRIVATE_KEYS = re.compile(r"^(\s*(?:MATLAB )?(?:Entitlement ID|License(?: Number)?|Licen[cs]e(?: Number)?|"
                           r"Session Key|Host ?Name|User ?Name|Login(?: Name)?|Computer Name|Machine Name|"
                           r"MAC Address|Host ID|Activation Key)\s*:\s*)(.+)$", re.IGNORECASE | re.MULTILINE)
_USERS_PATH = re.compile(r"([A-Za-z]:[\\/]+Users[\\/]+)([^\\/\s:\"']+)", re.IGNORECASE)


def _private_words() -> list[str]:
    words = set()
    for w in (os.environ.get("USERNAME"), os.environ.get("USER"), os.environ.get("COMPUTERNAME"),
              os.environ.get("USERDOMAIN")):
        if w and len(w) >= 3:
            words.add(w)
    try:
        words.add(getpass.getuser())
    except Exception:  # noqa: BLE001
        pass
    try:
        words.add(Path.home().name)
    except Exception:  # noqa: BLE001
        pass
    return sorted((w for w in words if w and len(w) >= 3), key=len, reverse=True)


def redact(text: str) -> str:
    """Remove the user name, home paths, host name, licence / entitlement numbers and the session key."""
    text = _PRIVATE_KEYS.sub(lambda m: m.group(1) + "<removed>", text)
    text = _USERS_PATH.sub(lambda m: m.group(1) + "<user>", text)
    for w in _private_words():
        text = re.sub(re.escape(w), "<user>", text, flags=re.IGNORECASE)
    return text


def stack_trace(dump_text: str, max_frames: int = 140) -> str:
    """The part of a MATLAB crash dump that says where it died: the fault / assertion line(s), the current thread and
    the frames of 'Stack Trace (captured)' (system paths shortened to the DLL name)."""
    lines = dump_text.splitlines()
    head = [ln.strip() for ln in lines if re.match(r"\s*(Assertion|Abnormal termination|Fault Count|Current Thread"
                                                     r"|Assertion detected|Segmentation|Access violation)", ln)]
    i = next((k for k, ln in enumerate(lines) if ln.strip().startswith("Stack Trace")), None)
    frames = []
    if i is not None:
        for ln in lines[i + 1:]:
            if not ln.strip():
                break
            if re.match(r"\s*\[\s*\d+\]", ln):
                frames.append(re.sub(r"\s+[A-Za-z]:\\[^+\[\]]*?\\([^\\]+?\.(?:dll|exe))", r" \1", ln.rstrip(),
                                     flags=re.IGNORECASE))
        frames = frames[:max_frames]
    # the assertion message is on the line after "Assertion in ..."
    for k, ln in enumerate(lines):
        if ln.strip().startswith("Assertion in") and k + 1 < len(lines) and lines[k + 1].strip():
            head.append(lines[k + 1].strip())
    return "\n".join(head + ([f"Stack Trace ({len(frames)} frames):"] + frames if frames else []))


def collect(crash_dump: str | Path | None, engine_log: str | Path | None, fn: str = "",
            dest: Path | None = None) -> dict:
    """Copy (redacted) the crash dump and the engine log into logs/matlab/<stamp>_<dump>/; returns
    {folder, dump, log, stack} (paths as str, stack = stack_trace of the dump, '' if there is none)."""
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    name = Path(crash_dump).name if crash_dump else f"engine-{Path(engine_log).stem if engine_log else 'unknown'}"
    folder = Path(dest or os.environ.get("TI64_CRASH_DIR") or CRASH_DIR) / f"{stamp}_{name}"
    folder.mkdir(parents=True, exist_ok=True)
    out: dict = {"folder": str(folder), "dump": None, "log": None, "stack": ""}
    for key, src in (("dump", crash_dump), ("log", engine_log)):
        if not src or not Path(src).is_file():
            continue
        try:
            text = Path(src).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        f = folder / (Path(src).name + (".txt" if key == "dump" else ""))
        f.write_text(redact(text), encoding="utf-8")
        out[key] = str(f)
        if key == "dump":
            out["stack"] = redact(stack_trace(text))
    (folder / "README.txt").write_text(
        f"MATLAB engine crash {stamp}" + (f" during {fn}" if fn else "") + ".\nCopied by ti64app (crashlogs.py) with "
        "the user name, paths, host name and licence / entitlement / session key removed.\n", encoding="utf-8")
    return out
