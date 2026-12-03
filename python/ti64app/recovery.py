"""Counting and recovering recipe steps (fix 6.8.1 items 1 and 4).

- recipe_counts(): ONE way to count the steps of a project, used by History, the Claude panel's app state and
  project_summary. Map-sheet entries (sample.set) are not results and are not listed in History (the Files tab shows
  the sheet), so they are counted separately ("sheet_entries"), never as steps or stale steps.
- deleted_steps() / restore_steps(): steps that are no longer in the recipe but are still in the undo snapshots
  (.history/undo/) with their output files still in outputs/, and putting them back as ONE undo entry. Undo only goes
  back in order; this brings a deleted step back without undoing the work done since.
"""
from __future__ import annotations

import json
from datetime import datetime

from . import history
from .project import Project
from .recipe import RecipeStep, references

SHEET_OPS = ("sample.set",)


def recipe_counts(steps) -> dict:
    """{steps, stale, current, by_claude, sheet_entries, stale_sheet_entries} of a list of RecipeSteps."""
    res = [s for s in steps if s.op not in SHEET_OPS]
    sheets = [s for s in steps if s.op in SHEET_OPS]
    n_stale = sum(1 for s in res if s.stale)
    return {"steps": len(res), "stale": n_stale, "current": len(res) - n_stale,
            "by_claude": sum(1 for s in res if s.actor == "claude"),
            "sheet_entries": len(sheets), "stale_sheet_entries": sum(1 for s in sheets if s.stale)}


def counts_text(c: dict) -> str:
    """'5 steps (1 stale, 3 by Claude)' - the same wording in History and the Claude panel."""
    extra = [f"{c['stale']} stale"] if c["stale"] else []
    if c.get("by_claude"):
        extra.append(f"{c['by_claude']} by Claude")
    return f"{c['steps']} step{'' if c['steps'] == 1 else 's'}" + (f" ({', '.join(extra)})" if extra else "")


def _snap_steps(project: Project, sid: str) -> dict[str, dict]:
    f = project.history_dir / "undo" / sid / "recipe.json"
    try:
        return {s["id"]: s for s in json.loads(f.read_text(encoding="utf-8")).get("steps", [])}
    except (OSError, ValueError):
        return {}


def _outputs_exist(project: Project, step: dict) -> bool:
    outs = step.get("outputs") or {}
    return all((project.root / o["path"]).exists() for o in outs.values())


def _snap_time(project: Project, sid: str) -> str:
    try:
        t = (project.history_dir / "undo" / sid).stat().st_mtime
        return datetime.fromtimestamp(t).isoformat(timespec="seconds")
    except OSError:
        return ""


def deleted_steps(project: Project) -> list[dict]:
    """Steps removed from the recipe by an action still on the undo stack, not in the recipe now, whose output files
    are all still on disk. Newest deletion first:
    [{id, op, map_id, backend, timestamp, deleted_by (undo label), deleted_at, step (dict as before deletion)}]."""
    from .views import VIEW_OPS  # noqa: PLC0415

    current = {s.id for s in project.recipe().steps}
    out: dict[str, dict] = {}
    entries = history._load(project)["undo"]
    cache: dict[str, dict] = {}

    def snap(sid: str) -> dict:
        if sid not in cache:
            cache[sid] = _snap_steps(project, sid)
        return cache[sid]
    for e in entries:                                             # oldest first: a later deletion wins
        if ", replaces " in e["label"]:                           # re-applied with new parameters: not a deletion
            continue                                              # (', supersedes ' = a replaced single result: is)
        before, after = snap(e["before"]), snap(e["after"])
        for i in set(before) - set(after):
            s = before[i]
            if i in current or s.get("op") in VIEW_OPS or not _outputs_exist(project, s):
                continue
            out[i] = {"id": i, "op": s.get("op"), "map_id": (s.get("params") or {}).get("map_id"),
                      "backend": s.get("backend"), "timestamp": s.get("timestamp", ""), "deleted_by": e["label"],
                      "deleted_at": _snap_time(project, e["after"]), "step": s, "_entry": e}
    # a step made stale ONLY by a backend switch (before fix 6.8.1 a switch did that) comes back current
    for d in out.values():
        if d["step"].get("stale") and _stale_by_backend_switch(entries, snap, d["id"]):
            d["step"] = {**d["step"], "stale": False}
        d.pop("_entry", None)
    return sorted(out.values(), key=lambda d: (d["deleted_at"], d["timestamp"]), reverse=True)


def _stale_by_backend_switch(entries: list[dict], snap, sid: str) -> bool:
    """True if the step went from current to stale in a 'backend -> ...' undo entry and in no other one."""
    became = []
    for e in entries:
        b, a = snap(e["before"]).get(sid), snap(e["after"]).get(sid)
        if b is not None and a is not None and not b.get("stale") and a.get("stale"):
            became.append(e["label"])
    return bool(became) and all(lab.startswith("backend ->") for lab in became)


def restore_steps(project: Project, ids: list[str]) -> dict:
    """Put deleted steps back into the recipe (ONE undo entry). Deleted steps they use come back with them. Each goes
    to its place in time order, so a newer step of the same map stays the current one. Returns {restored: [ids]}."""
    avail = {d["id"]: d for d in deleted_steps(project)}
    missing = [i for i in ids if i not in avail]
    if missing:
        raise KeyError(f"not restorable (not deleted, or its files are gone): {', '.join(missing)}")
    r = project.recipe()
    have = {s.id for s in r.steps}
    want: list[str] = []

    def add(i: str) -> None:
        if i in want or i in have:
            return
        st = RecipeStep.model_validate(avail[i]["step"])
        for dep in references(st, set(avail) | have):
            if dep in avail:
                add(dep)
        want.append(i)
    for i in ids:
        add(i)
    before = history.snapshot(project)
    for i in sorted(want, key=lambda k: avail[k]["timestamp"]):
        st = RecipeStep.model_validate(avail[i]["step"])
        pos = next((k for k, s in enumerate(r.steps) if s.timestamp > st.timestamp), len(r.steps))
        r.steps.insert(pos, st)
    project.save_recipe(r)
    history.commit(project, f"restore {len(want)} deleted step{'s' if len(want) != 1 else ''} "
                            f"({', '.join(want)})", before)
    return {"restored": want}


def step_line(s) -> dict:
    """map, operation, backend, time of a step (RecipeStep or dict) for lists shown before deleting / restoring."""
    d = s if isinstance(s, dict) else s.model_dump(mode="json")
    return {"id": d["id"], "map_id": (d.get("params") or {}).get("map_id") or "-", "op": d.get("op"),
            "backend": d.get("backend") or "no backend", "time": _local(d.get("timestamp", "")),
            "stale": bool(d.get("stale"))}


def _local(ts: str) -> str:
    try:
        return datetime.fromisoformat(ts).astimezone().strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return ts or ""


__all__ = ["recipe_counts", "counts_text", "deleted_steps", "restore_steps", "step_line", "SHEET_OPS"]
