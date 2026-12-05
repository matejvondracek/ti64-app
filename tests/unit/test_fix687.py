"""Phase 6.8 fix 7: the exported scale bar is exactly the legends picture at the export's point size (pymtex half of
the conformance test test_fix672, so it is checked inside the box too); scratch repair names the backend before any
other precondition; module-end memory cleanup; no development history in the GUI texts and tool descriptions."""
from __future__ import annotations

import json
import re
from pathlib import Path

import numpy as np
import pytest

from tests.conftest import sample_params
from ti64app import service

REPO = Path(__file__).resolve().parents[2]
MID = "JU02_c300"


@pytest.mark.parametrize("style", ["app", "mtex", "mtex_axes"])
def test_exported_scale_bar_is_the_legend_picture(project, crop300_ju02, style):
    from PIL import Image

    from ti64app.legends import LegendItem, item_image

    service.run(project, "sample.set", sample_params(crop300_ju02))
    service.run(project, "ebsd.load", {"map_id": MID})
    leg = {"kind": "scale_bar", "x": 0.05, "y": 0.05, "w": 0.3, "frame": "image", "style": style, "opacity": 1.0}
    step, _ = service.export(project, "export.map", {"map_id": MID, "mode": "width", "width_mm": 60, "dpi": 150,
                                                     "crop_hex_edges": True, "name": f"sb_{style}", "legends": [leg]})
    side = json.loads((project.root / step.outputs["sidecar"].path).read_text())
    im = np.asarray(Image.open(project.root / step.outputs["export"].path).convert("RGB")).astype(int)
    H, W = im.shape[:2]
    ce = side["cropped_extent_um"]
    view_w = ce[2] - ce[0]
    assert side["legend_pt_um"] == pytest.approx(view_w / (72.0 * 60 / 25.4))   # true points at 60 mm
    bar = item_image(LegendItem(**side["scale_bars"][0]), W, view_w / W,
                     {"pt_um": side["legend_pt_um"], "axes": side["legend_axes"]})
    x, y = int(round(0.05 * W)), int(round(0.05 * H))
    got = im[y + 2:y + bar.height - 2, x + 2:x + bar.width - 2]
    ref = np.asarray(bar.convert("RGB"))[2:-2, 2:-2].astype(int)
    assert np.abs(got - ref).mean() < 1.0


def test_scratch_repair_names_the_backend_first(project, crop300_ju02, monkeypatch):
    """A backend without scratch repair is refused with that reason and the way to pymtex, even when the map has no
    reconstruction yet (that precondition comes second)."""
    from ti64app import ops_repair
    from ti64app.backends.base import BackendFeatureUnavailable

    service.run(project, "sample.set", sample_params(crop300_ju02))
    service.run(project, "ebsd.load", {"map_id": MID})
    monkeypatch.setattr(ops_repair, "SCRATCH_BACKENDS", ())          # pymtex acting as a backend without it
    with pytest.raises(BackendFeatureUnavailable, match="not available in the pymtex backend") as ei:
        service.run(project, "ebsd.scratch_repair", {"map_id": MID, "polyline": [(10.0, 10.0), (50.0, 40.0)],
                                                     "width_um": 2.0})
    assert "Analysis backend" in str(ei.value) and "reconstruction" not in str(ei.value)
    msg = str(BackendFeatureUnavailable("scratch repair", "matlab"))
    assert "Run it with pymtex" in msg


def test_module_cleanup_releases_session_objects(project, crop300_ju02):
    from tests.conftest import module_cleanup

    service.run(project, "sample.set", sample_params(crop300_ju02))
    service.run(project, "ebsd.load", {"map_id": MID})
    assert any(k[0] == str(project.root) for k in service.SESSION)
    assert "released" in module_cleanup(next_uses_matlab=False)
    assert not service.SESSION


# ---- item 8: the app's texts never mention the development history ------------------------------------------------
_HISTORY = re.compile(r"\b(?:phase|fix)\s+\d|coming in phase|report \d{4}|\bD\d{1,2}\b", re.IGNORECASE)


def _user_strings(path: Path) -> list[str]:
    """String literals of a module that can reach the user (not docstrings / bare strings, not CSS / JS code)."""
    import ast

    tree = ast.parse(path.read_text(encoding="utf-8"))
    bare = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)}
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in bare:
            s = node.value
            if "/*" in s or "=>" in s or "function " in s or ("{" in s and ";" in s):     # CSS / JavaScript code
                continue
            out.append(s)
    return out


def test_app_texts_do_not_mention_phases():
    """GUI texts, messages, sidecar notes and report texts say 'not available yet', never 'coming in phase 8' or a
    decision number (comments and docstrings of internal code may)."""
    bad = []
    for f in sorted((REPO / "python" / "ti64app").rglob("*.py")):
        for s in _user_strings(f):
            if _HISTORY.search(s):
                bad.append(f"{f.relative_to(REPO)}: {s[:100]!r}")
    assert not bad, "\n".join(bad)


def test_tool_descriptions_do_not_mention_phases():
    import asyncio

    from ti64app import mcp_server

    tools = asyncio.run(mcp_server.server.list_tools())
    assert tools and not _HISTORY.search(mcp_server.server.instructions or "")
    bad = [f"{t.name}: {_HISTORY.search(t.description or '').group(0)}" for t in tools
           if _HISTORY.search(t.description or "")]
    assert not bad, bad
