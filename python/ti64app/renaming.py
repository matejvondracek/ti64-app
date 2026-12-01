"""Rename a linked file ON DISK and keep the project working (fix 6.8.2 item 7).

The user renames a file from the Files tab ('Rename file…') or Claude with the MCP tool rename_file (plan first, then
apply after the user confirmed). What happens:

- the file and its sidecars are renamed in their folder: the JEOL .txt next to an SEM image (<image>.txt) and the
  PRIAS exports next to an .ang (<map>_prias*.txt, io/prias.py), so they keep matching their file;
- every place of the project that stores the old absolute path is rewritten: files.json (the link), recipe.json (map
  sheets recorded as sample.set steps, step inputs, stitch tile lists ...), export_log.json, views.json,
  gui_state.json, annotations.json and the undo snapshots in .history/undo/ (an undo after the rename must not bring
  the old path back). The file's content does not change, so its results stay current (no step becomes stale);
- it is NOT an undo entry (it changes the disk): rename it back to undo it.

Refused with a plain-language reason: the file is missing, the new name is empty / not a valid Windows file name /
changes the extension, a file with the new name (or a sidecar's new name) exists already, or Windows does not let the
file be renamed (open in another program). A partly done rename is rolled back. Other projects that link the same file
(under the projects folder or in the recent-projects list) would lose the link; plan_rename lists them.

data/ is read-only for the app EXCEPT for this explicit rename by the user (CLAUDE.md).
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from .project import Project, projects_dir, read_json, recent_projects, write_json

_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
PROJECT_JSON = ("files.json", "recipe.json", "export_log.json", "views.json", "gui_state.json", "annotations.json")


def _key(path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def target_name(old: Path, new_name: str) -> str:
    """The new file name: the extension of the file is kept (added when left out); never a path."""
    n = (new_name or "").strip()
    if not n:
        raise ValueError("the new file name is empty")
    if _BAD.search(n):
        raise ValueError('a file name cannot contain \\ / : * ? " < > | (and no folder: the file stays in its folder)')
    if n.endswith((".", " ")):
        raise ValueError("a file name cannot end with a dot or a space")
    if Path(n).suffix.lower() != old.suffix.lower():
        n += old.suffix
    if Path(n).stem.upper() in _RESERVED:
        raise ValueError(f"{Path(n).stem} is a reserved name on Windows")
    if len(n) > 240:
        raise ValueError("the file name is too long")
    return n


def sidecars(path: Path, new_name: str) -> list[tuple[Path, Path]]:
    """(old, new) of the files that belong to `path` by name: the JEOL .txt of an SEM image, the PRIAS exports of an
    .ang (<stem>_prias*.txt, same folder)."""
    new = path.with_name(new_name)
    out: list[tuple[Path, Path]] = []
    s = path.suffix.lower()
    if s == ".ang":
        from .io import prias  # noqa: PLC0415

        for f in prias.find_files(path):
            out.append((f, f.with_name(new.stem + f.name[len(path.stem):])))
    elif s != ".txt":
        try:
            names = os.listdir(path.parent)
        except OSError:
            names = []
        for n in names:                          # <image>.txt / .TXT (bse.find_sidecar)
            if n.lower() == path.stem.lower() + ".txt" and (path.parent / n).is_file():
                out.append((path.parent / n, new.with_name(new.stem + Path(n).suffix)))
    return out


def other_projects(project: Project, path: str | Path) -> list[dict]:
    """Other projects (projects folder + recent projects) that link the same file: they lose the link after a rename
    (Files tab > Find missing finds it only by the OLD name, so they would have to relink it by hand)."""
    key = _key(path)
    me = _key(project.root)
    roots: dict[str, Path] = {}
    base = projects_dir()
    if base.is_dir():
        for d in base.iterdir():
            if (d / "project.json").is_file():
                roots[_key(d)] = d
    for r in recent_projects(50):
        roots.setdefault(_key(r), Path(r))
    out = []
    for k, root in sorted(roots.items()):
        if k == me:
            continue
        try:
            files = (read_json(root / "files.json", {}) or {}).get("files", [])
        except (OSError, ValueError):
            continue
        ids = [f.get("id") for f in files if isinstance(f, dict) and _key(f.get("file", "")) == key]
        if ids:
            try:
                name = (read_json(root / "project.json", {}) or {}).get("name") or root.name
            except (OSError, ValueError):
                name = root.name
            out.append({"project": name, "root": str(root), "map_ids": ids})
    return out


def plan_rename(project: Project, map_id: str, new_name: str) -> dict:
    """What a rename would do, without doing it: {map_id, old, new, sidecars: [[old, new]], other_projects, ok,
    problem}. ok = False with `problem` (plain language) when it would be refused."""
    m = project.file(map_id)
    if m is None:
        raise KeyError(f"no file {map_id!r} in the project")
    old = Path(m.file)
    out: dict = {"map_id": map_id, "old": str(old), "new": None, "sidecars": [], "other_projects": [], "ok": False,
                 "problem": None}
    try:
        name = target_name(old, new_name)
    except ValueError as e:
        out["problem"] = str(e)
        return out
    new = old.with_name(name)
    out["new"] = str(new)
    if not old.is_file():
        out["problem"] = (f"{old.name} is missing (moved or renamed outside the app); relink it first with "
                          "'Find missing…' on the Files tab")
        return out
    if name == old.name:
        out["problem"] = "the new name is the same as the current one"
        return out
    pairs = sidecars(old, name)
    out["sidecars"] = [[str(a), str(b)] for a, b in pairs]
    for a, b in [(old, new), *pairs]:
        if b.exists() and _key(a) != _key(b):              # a case-only change is the same file on Windows
            out["problem"] = f"a file named {b.name} exists already in {b.parent}; choose another name"
            return out
    out["other_projects"] = other_projects(project, old)
    out["ok"] = True
    return out


def _rename(a: Path, b: Path) -> None:
    """os.rename with a short retry (Windows: a virus scanner / indexer may hold the file for a moment); a case-only
    change goes through a temporary name."""
    last = None
    for i in range(5):
        try:
            if _key(a) == _key(b):
                tmp = a.with_name(f"{a.name}.rename-{os.getpid()}")
                os.rename(a, tmp)
                os.rename(tmp, b)
            else:
                os.rename(a, b)
            return
        except PermissionError as e:
            last = e
            time.sleep(0.1 * (i + 1))
    raise PermissionError(f"Windows does not let the app rename {a.name}: it is open in another program (OIM "
                          "Analysis, an image viewer, MATLAB, Explorer preview?). Close it and try again.") from last


def rewrite_paths(obj, mapping: dict[str, str]):
    """(new object, number of strings replaced): every string equal to an old path (case-insensitive, normalised) is
    replaced by its new path, at any depth."""
    n = 0

    def walk(v):
        nonlocal n
        if isinstance(v, str):
            if len(v) > 3 and ("\\" in v or "/" in v):
                new = mapping.get(_key(v))
                if new is not None:
                    n += 1
                    return new
            return v
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        return v
    return walk(obj), n


def _rewrite_file(f: Path, mapping: dict[str, str]) -> int:
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    new, n = rewrite_paths(data, mapping)
    if n:
        write_json(f, new)
    return n


def update_project_paths(project: Project, mapping: dict[str, str]) -> dict[str, int]:
    """Rewrite old -> new absolute paths in the project's state files and undo snapshots. {file: replacements}."""
    mapping = {_key(k): str(v) for k, v in mapping.items()}
    done: dict[str, int] = {}
    files = [project.root / n for n in PROJECT_JSON]
    undo = project.history_dir / "undo"
    if undo.is_dir():
        files += sorted(undo.glob("*/*.json"))
    for f in files:
        if f.is_file():
            n = _rewrite_file(f, mapping)
            if n:
                done[str(f.relative_to(project.root))] = n
    return done


def rename_file(project: Project, map_id: str, new_name: str) -> dict:
    """Rename a linked file (+ its sidecars) on disk and update every stored path of the project. Returns the plan
    (old, new, sidecars, other_projects) + {renamed: [[old, new]], updated: {state file: replacements}}. Raises
    FileExistsError / PermissionError / ValueError / FileNotFoundError with a plain-language reason."""
    plan = plan_rename(project, map_id, new_name)
    if not plan["ok"]:
        prob = plan["problem"] or "cannot rename"
        exc = (FileExistsError if "exists already" in prob else FileNotFoundError if "missing" in prob
               else ValueError)
        raise exc(prob)
    pairs = [(Path(plan["old"]), Path(plan["new"]))] + [(Path(a), Path(b)) for a, b in plan["sidecars"]]
    done: list[tuple[Path, Path]] = []
    try:
        for a, b in pairs:
            _rename(a, b)
            done.append((a, b))
    except Exception:
        for a, b in reversed(done):              # roll back: never leave a file renamed without its sidecar
            try:
                _rename(b, a)
            except OSError:
                pass
        raise
    plan["renamed"] = [[str(a), str(b)] for a, b in done]
    plan["updated"] = update_project_paths(project, {str(a): str(b) for a, b in done})
    return plan
