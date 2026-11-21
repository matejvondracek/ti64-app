"""What the Results tab of the EBSD tab shows for a map (fix 6.8.1 items 2 and 3, reports 2223 / 2233).

The Results panel is rebuilt from the project files whenever the tab, map or project opens (and after an app
restart), instead of only holding the cards of steps run in the current session:
- the CURRENT (non-stale) recipe steps of the map that have a result to show (reconstruction summary, sweep table,
  grain-size summary, grains summary, texture pole figures / IPFs, elastic figure, OIM comparisons), and
- every saved figure of the map (views.json: map figures, IPF keys, reconstruction figures, grain-size histograms),
  tagged "by Claude" when the Claude panel drew it.
Items come oldest first (the newest at the bottom, as when they are added live). Cards the user removed with
"Delete from Results" (summaries: display only) are listed in gui_state.json results_hidden.{map} and left out.
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

from . import views
from .project import Project

# op -> (output name to show as an image, or None for a summary block, block kind, title)
STEP_RESULTS: dict[str, tuple[str | None, str, str]] = {
    "recon.run": (None, "recon", "Reconstruction"),
    "recon.sweep": (None, "sweep", "Parameter sweep"),
    "grainsize.run": (None, "grainsize", "Grain size"),
    "grains.calc": (None, "grains", "Grains and boundaries"),
    "texture.run": ("pf", "texture", "Texture: pole figures"),
    "elastic.run": ("figure", "elastic", "Elastic properties"),
    "grainsize.compare_oim": ("comparison", "image", "Grain size vs OIM"),
    "compare.oim": ("comparison", "image", "Comparison with OIM"),
    "compare.backends": (None, "compare", "Compare backends"),
}


def _map_of(s) -> str | None:
    """The map of a step; compare.backends keeps the compared step's parameters under 'params'."""
    return s.params.get("map_id") or (s.params.get("params") or {}).get("map_id")
FIG_TITLES = {"figure": "{kind} figure", "recon.figure": "{kind}", "grainsize.figure": "{kind}"}


def _aware(ts: str) -> datetime:
    return views._aware(ts)


def hidden(project: Project, map_id: str) -> set[str]:
    return set(((project.gui_state().get("results_hidden") or {}).get(map_id)) or [])


def items(project: Project, map_id: str, labels: dict[str, str] | None = None) -> list[dict]:
    """Result cards of a map: [{id, kind 'image' | 'block', block, path, title, op, backend, by_claude, view, time,
    step (RecipeStep or view step)}], oldest first. `labels` = display names of figure kinds (GUI labels)."""
    labels = labels or {}
    out: list[dict] = []
    hide = hidden(project, map_id)
    for s in project.recipe().steps:
        if s.stale or s.op not in STEP_RESULTS or _map_of(s) != map_id or s.id in hide:
            continue
        out_name, block, title = STEP_RESULTS[s.op]
        path = None
        if out_name is not None:
            ref = s.outputs.get(out_name)
            if ref is None or not (project.root / ref.path).is_file():
                continue
            path = project.root / ref.path
        if s.op == "texture.run":
            title = f"Texture ({s.params.get('phase') or 'alpha'}): pole figures"
        if s.op == "compare.backends":
            title = f"Compare backends: {s.params.get('op')}"
        out.append({"id": s.id, "kind": "image" if path is not None else "block", "block": block, "path": path,
                    "title": f"{title} {s.id} ({s.backend or 'no backend'})", "op": s.op, "backend": s.backend,
                    "by_claude": s.actor == "claude", "view": False, "time": _aware(s.timestamp), "step": s})
        if s.op == "texture.run" and "ipf" in s.outputs and (project.root / s.outputs["ipf"].path).is_file():
            out.append({"id": s.id + ":ipf", "kind": "image", "block": "texture",
                        "path": project.root / s.outputs["ipf"].path,
                        "title": f"Texture ({s.params.get('phase') or 'alpha'}): inverse pole figures {s.id} "
                                 f"({s.backend})", "op": s.op, "backend": s.backend, "by_claude": s.actor == "claude",
                        "view": False, "time": _aware(s.timestamp), "step": s})
    for e in views.figures(project.root, map_id):
        if e["id"] in hide:
            continue
        kind = str((e.get("params") or {}).get("kind") or "")
        title = FIG_TITLES.get(e["op"], "{kind}").format(kind=labels.get(kind, kind or e["op"]))
        out.append({"id": e["id"], "kind": "image", "block": "figure",
                    "path": Path(project.root) / e["outputs"]["figure"]["path"],
                    "title": f"{title} ({e.get('backend') or 'no backend'})", "op": e["op"], "backend": e.get("backend"),
                    "by_claude": e.get("actor") == "claude", "view": True, "time": _aware(e.get("date", "")),
                    "step": views.step(project.root, e["id"])})
    return sorted(out, key=lambda d: d["time"])


def hide(project: Project, map_id: str, item_id: str) -> None:
    """'Delete from Results' of a summary card: it stays hidden after the panel is rebuilt (display state)."""
    gs = project.gui_state()
    h = gs.setdefault("results_hidden", {}).setdefault(map_id, [])
    if item_id not in h:
        h.append(item_id)
    project.save_gui_state(gs)
