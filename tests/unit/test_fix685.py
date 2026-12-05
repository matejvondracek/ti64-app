"""Phase 6.8 fix 5: export include options follow the map, native exports without background edge rows, PNG size
from compressed samples, the MCP export tools use the Export dialog's default name / folder, the new Claude panel
tools (annotations, scratch band preview, crack overlay, link files, refresh stale steps, exported files, docs), a
MATLAB reconstruction is drawn by MATLAB (or a clear EngineUnavailable), prior-beta GB overlay off by default, dark
theme contrast."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from tests.conftest import sample_params
from ti64app import service

MID = "JU02_c300"


@pytest.fixture
def loaded(project, crop300_ju02):
    service.run(project, "sample.set", sample_params(crop300_ju02))
    load = service.apply(project, "ebsd.load", {"map_id": MID})
    return project, load


def _edge_background(path: Path, bg=(255, 255, 255)) -> dict:
    a = np.asarray(Image.open(path).convert("RGB"))
    m = (a == np.asarray(bg, np.uint8)).all(-1)
    return {"top": bool(m[0].all()), "bottom": bool(m[-1].all()), "left": bool(m[:, 0].all()),
            "right": bool(m[:, -1].all())}


# ---- item 8: no background-only rows / columns at the edges ---------------------------------------------------------
@pytest.mark.parametrize("rows", [7, 300, 1073])
@pytest.mark.parametrize("scale", [1, 2, 4, 8])
def test_hex_grid_has_no_background_edges(rows, scale):
    """Report 1325: 1073 hex rows of 0.3 um gave 930 square pixels whose last row centre was below the map."""
    from ti64app.raster import cell_layout, colour_image, hexagon_grid, trim_jagged

    dx = 0.3
    dy = dx * np.sqrt(3) / 2
    cols = 40
    x, y = [], []
    for r in range(rows):
        n = cols if r % 2 == 0 else cols - 1
        x += [dx * (c + (0.5 if r % 2 else 0.0)) for c in range(n)]
        y += [round(r * dy, 5)] * n
    L = cell_layout(np.array(x), np.array(y), "hex")
    colors = np.tile(np.array([[200, 30, 30, 255]], np.uint8), (len(x), 1))
    g = hexagon_grid(L, scale)
    g, _, _ = trim_jagged(L, g, hexagons=True)
    img = colour_image(L, g, colors, hexagons=True)
    bg = (img[..., :3] == 255).all(-1)
    assert not bg[0].all() and not bg[-1].all() and not bg[:, 0].all() and not bg[:, -1].all()
    assert abs(g.H * g.py - L.height_um) <= g.py / 2 + 1e-9        # pixel centres inside the map


@pytest.mark.parametrize("mode,scale", [("native", 2), ("scale", 2), ("scale", 4), ("raw", 2)])
@pytest.mark.parametrize("crop", [True, False])
def test_exported_map_has_no_background_edges(loaded, mode, scale, crop):
    p, _ = loaded
    prm = {"map_id": MID, "layer": {"kind": "phase", "ni_color": "black"}, "mode": mode, "scale": scale,
           "format": "png", "crop_hex_edges": crop, "legends": []}
    step, _e = service.export(p, "export.map", prm)
    edges = _edge_background(p.root / step.outputs["export"].path)
    assert not any(edges.values()), edges


# ---- item 9: size estimate from compressed samples -------------------------------------------------------------------
@pytest.mark.parametrize("mode,scale", [("native", 2), ("scale", 4)])
def test_png_size_estimate_close_to_real(loaded, mode, scale):
    from ti64app import layers as lay
    from ti64app.raster import size_estimate

    p, _ = loaded
    L = lay.get_layer(p, MID, lay.LayerParams(kind="ipf"))
    prm = {"map_id": MID, "layer": {"kind": "ipf"}, "mode": mode, "scale": scale, "format": "png",
           "crop_hex_edges": False, "legends": []}
    step, _e = service.export(p, "export.map", prm)
    f = p.root / step.outputs["export"].path
    W, H = Image.open(f).size
    k = 1 if mode == "native" else scale
    est = size_estimate(L.layout, L.colors, L.layout.dx / k, W, H, "png", hexagons=True)
    real = f.stat().st_size
    assert 0.5 * real < est["bytes"] < 2.0 * real, (est, real)
    assert est["low"] <= est["bytes"] <= est["high"]


def test_image_size_estimate():
    from ti64app.raster import image_size_estimate

    rng = np.random.default_rng(1)
    img = (rng.normal(120, 10, (800, 1000)).clip(0, 255)).astype(np.uint8)
    est = image_size_estimate(img, 500, 400, "png")
    import io
    buf = io.BytesIO()
    Image.fromarray(img).resize((500, 400), Image.BOX).save(buf, "PNG")
    assert 0.5 * len(buf.getvalue()) < est["bytes"] < 2.0 * len(buf.getvalue())


# ---- items 7 / 10: export names and folders ---------------------------------------------------------------------
def test_map_name_parts_follow_the_map(loaded):
    from ti64app import exportdefaults as ed
    from ti64app.legends import default_item

    p, _ = loaded
    prm = {"map_id": MID, "layer": {"kind": "ipf"}, "overlays": [], "annotations": True, "format": "png",
           "mode": "native", "legends": []}
    keys = [pt.key for pt in ed.map_name_parts(p, prm)]
    assert "annotations" not in keys and "scale" not in keys           # the map has none of them (reports 1246, 1249)
    prm["legends"] = [default_item("scale_bar").model_dump(mode="json")]
    service.run(p, "annotations.set", {"map_id": MID, "items": [{"map_id": MID, "type": "text", "xy": [[5, 5]],
                                                                  "text": "A"}]})
    keys = [pt.key for pt in ed.map_name_parts(p, prm)]
    assert "annotations" in keys and "scale" in keys
    assert ed.map_stem(p, prm).endswith("_IPF_scale_annotations_native_resolution")


def test_resolve_target(tmp_path):
    from ti64app.exportdefaults import resolve_target

    t, info = resolve_target(None, tmp_path, "a_IPF", ".png")
    assert t == tmp_path / "a_IPF.png" and info["default_folder"] == str(tmp_path)
    t.write_bytes(b"x")
    t2, info = resolve_target(None, tmp_path, "a_IPF", ".png")
    assert t2.name == "a_IPF_2.png" and "renamed" in info                 # a default name never overwrites
    sub = tmp_path / "sub"
    sub.mkdir()
    assert resolve_target(str(sub), tmp_path, "a_IPF", ".png")[0] == sub / "a_IPF.png"   # file = a folder
    assert resolve_target(str(tmp_path / "x.png"), tmp_path, "a", ".png")[0] == tmp_path / "x.png"


def test_mcp_export_map_default_name_and_folder(loaded, monkeypatch, tmp_path):
    """Reports 1329 / 1333: export_map without file goes to the Export dialog's folder with its default name; get_view
    reports both; a second export does not overwrite the first; export_again to a folder keeps the name."""
    from ti64app import mcp_server as m
    from ti64app.settings import pictures_dir

    p, _ = loaded
    name = p.root.name
    monkeypatch.setattr(m, "_project", lambda n, create=False: p)
    v = m.get_view(project=name, map_id=MID)
    d = v["export_default"]
    assert d["folder"] == str(pictures_dir()) and d["name"].endswith(".png") and d["name_parts"]
    r = m.export_map(project=name, map_id=MID)
    assert Path(r["file"]).parent == pictures_dir() and Path(r["file"]).name == d["name"]
    r2 = m.export_map(project=name, map_id=MID)
    assert Path(r2["file"]).name != Path(r["file"]).name and "renamed" in r2
    r3 = m.export_map(project=name, map_id=MID, mode="scale", scale=4)
    assert "4x_resolution" in Path(r3["file"]).name                     # resolutions do not collide
    out = tmp_path / "pics"
    out.mkdir()
    r4 = m.export_again(project=name, export_id=r["export_id"], file=str(out))
    assert Path(r4["file"]) == out / Path(r["file"]).name


def test_dialog_and_tools_share_the_folder(loaded):
    from ti64app import exportdefaults as ed
    from ti64app.gui.state import GuiState

    p, _ = loaded
    gs = GuiState(p)
    folder = p.root / "my_exports"
    folder.mkdir()
    gs.set("export_path", MID, {"path": str(folder / "x.png"), "kind": "ipf"})   # what the dialog remembers
    assert ed.default_folder(p, MID) == folder


# ---- item 11: panel tools ---------------------------------------------------------------------------------------
def test_edit_annotations_add_change_delete(loaded, monkeypatch):
    from ti64app import mcp_server as m
    from ti64app.annotations import load_annotations

    p, _ = loaded
    monkeypatch.setattr(m, "_project", lambda n, create=False: p)
    r = m.edit_annotations(project="x", map_id=MID, add=[
        m.AnnotationIn(type="text", xy=[(5, 5)], text="A"),
        m.AnnotationIn(type="roi_rect", xy=[(0, 0), (20, 20)], text="R1"),
        m.AnnotationIn(type="crack", xy=[(1, 1), (30, 25)])])
    ids = r["added"]
    assert len(ids) == 3 and len(load_annotations(p, MID)) == 3
    m.edit_annotations(project="x", map_id=MID, change=[m.AnnotationEdit(id=ids[0], text="B")],
                       delete=[ids[2]])
    a = {x.id: x for x in load_annotations(p, MID)}
    assert a[ids[0]].text == "B" and ids[2] not in a and ids[1] in a
    assert service.undo(p)                                             # one step each: undoable
    assert len(load_annotations(p, MID)) == 3
    with pytest.raises(ValueError):
        m.edit_annotations(project="x", map_id=MID, delete=["nope"])


def test_scratch_band_preview_and_crack_overlay(loaded, monkeypatch):
    from ti64app import mcp_server as m

    p, _ = loaded
    monkeypatch.setattr(m, "_project", lambda n, create=False: p)
    out = m.scratch_band_preview(project="x", map_id=MID, polyline=[(5, 5), (50, 40)], width_um=4)
    info = json.loads(out[0].text)
    assert info["n_band"] > 0 and out[1].data[:4] == b"\x89PNG"
    with pytest.raises(ValueError, match="No crack path is drawn"):          # nothing to show yet: a plain message
        m.crack_overlay(project="x", map_id=MID, show=True)
    m.edit_annotations(project="x", map_id=MID, add=[m.AnnotationIn(type="crack", xy=[(5, 5), (30, 20), (50, 40)])])
    v = m.crack_overlay(project="x", map_id=MID, show=True)            # set_view's result: {view, notes}
    assert "crack" in v["view"]["overlays"]
    assert "crack" not in m.crack_overlay(project="x", map_id=MID, show=False)["view"]["overlays"]


def test_refresh_stale(loaded):
    p, _ = loaded
    g = service.apply(p, "grains.calc", {"map_id": MID, "grains": {"hagb_deg": 15}})
    r = p.recipe()
    r.mark_stale(lambda s: s.id == g.id)
    p.save_recipe(r)
    res = service.refresh_stale(p, MID)
    assert res["failed"] == [] and [o for o, _n in res["updated"]] == [g.id]
    assert not any(s.stale for s in p.recipe().steps if s.op == "grains.calc")


def test_manage_export(loaded, tmp_path):
    from ti64app import exportdefaults as ed
    from ti64app import exportlog

    p, _ = loaded
    t = tmp_path / "a.png"
    _s, e = service.export(p, "export.map", {"map_id": MID, "layer": {"kind": "ipf"}, "format": "png"}, target=t)
    r = ed.manage_export(p, e.id, "rename", new_name="b")
    assert Path(r["file"]).name == "b.png" and not t.exists()
    other = tmp_path / "other"
    other.mkdir()
    r = ed.manage_export(p, e.id, "move", folder=str(other))
    assert Path(r["file"]) == other / "b.png"
    (tmp_path / "c.png").write_bytes(b"keep")
    (tmp_path / "b.png").write_bytes(b"x")
    with pytest.raises(FileExistsError):                          # never overwrites
        ed.manage_export(p, e.id, "move", folder=str(tmp_path))
    assert (tmp_path / "b.png").read_bytes() == b"x"
    ed.manage_export(p, e.id, "delete")
    assert not (other / "b.png").exists() and exportlog.get(p.root, e.id).file == ""
    assert (tmp_path / "c.png").read_bytes() == b"keep"
    with pytest.raises(ValueError):
        ed.manage_export(p, e.id, "delete")                    # nothing saved any more: refused


def test_link_files(project, monkeypatch, tmp_path):
    from ti64app import mcp_server as m

    monkeypatch.setattr(m, "_project", lambda n, create=False: project)
    img = tmp_path / "x_BED-C_001.bmp"
    Image.new("L", (8, 8)).save(img)
    r = m.link_files(project="x", files=[str(img)])
    assert r["linked"][0]["file"].lower() == str(img).lower()
    with pytest.raises(ValueError):
        m.link_files(project="x", files=[str(tmp_path / "a.ang")])


# ---- item 12: documentation ---------------------------------------------------------------------------------------
def test_read_docs():
    from ti64app import mcp_server as m

    pages = {x["page"] for x in m.read_docs()["pages"]}
    assert {"documentation.md", "docs/decisions.md", "docs/beta_reconstruction_method.md"} <= pages
    hits = m.read_docs(query="merge threshold")["hits"]
    assert hits and all("page" in h and "line" in h for h in hits)
    r = m.read_docs(page="decisions.md")
    assert r["text"] and r["from_line"] == 1
    with pytest.raises(KeyError):
        m.read_docs(page="nothing.md")


# ---- panel permissions ---------------------------------------------------------------------------------------------
def test_panel_permissions(tmp_path):
    from ti64app import claude_chat as c

    for t in ("edit_annotations", "scratch_repair", "crack_overlay", "create_project", "projects", "link_map",
              "link_files", "compare_backends", "set_figure_style", "set_figure_settings", "set_backend",
              "refresh_stale", "replay_project", "manage_export", "read_docs", "scratch_band_preview"):
        assert t in c.TOOLS_ALLOWED, t
    d, why = c.gate(None, "mcp__ti64__manage_export", {"project": "p", "export_id": "e1", "action": "delete"})
    assert d == "ask" and "DELETE" in why
    assert c.gate(None, "mcp__ti64__edit_annotations", {"map_id": "m", "delete": ["a"]})[0] == "ask"
    assert c.gate(None, "mcp__ti64__read_docs", {})[0] == "allow"
    assert c.gate(None, "mcp__ti64__export_map", {"project": "p", "file": str(tmp_path)})[0] == "allow"   # a folder


# ---- item 13: a MATLAB reconstruction is drawn by MATLAB --------------------------------------------------------
def test_recon_layer_uses_its_engine(loaded, monkeypatch):
    from ti64app import layers as lay
    from ti64app.backends import get_backend
    from ti64app.recipe import RecipeStep

    p, _ = loaded
    r = p.recipe()
    r.steps.append(RecipeStep(op="recon.run", backend="matlab", params={"map_id": MID}))
    p.save_recipe(r)
    rid = r.steps[-1].id
    assert lay.layer_backend(p, MID, lay.LayerParams(kind="parent_ipf")) == "matlab"
    assert lay.layer_backend(p, MID, lay.LayerParams(kind="ipf")) is None
    be = get_backend("matlab")
    monkeypatch.setattr(type(be), "unavailable_reason", lambda self: "MATLAB is not installed")
    with pytest.raises(lay.EngineUnavailable) as ei:
        lay.get_layer(p, MID, lay.LayerParams(kind="parent_ipf"))
    assert ei.value.backend == "matlab" and ei.value.step_id == rid and "not available" in str(ei.value)


# ---- item 14: prior-beta GB off by default -------------------------------------------------------------------------
def test_beta_gb_off_by_default(loaded):
    from ti64app import viewstate

    p, _ = loaded
    assert viewstate.export_params(p, MID, "beta")["overlays"] == []


# ---- item 15: dark theme contrast ----------------------------------------------------------------------------------
def test_dark_theme_contrast():
    from ti64app.gui import theme

    def lum(h):
        h = h.lstrip("#")
        c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    for a, b in theme.DARK_PAIRS:
        hi, lo = sorted((lum(a), lum(b)), reverse=True)
        assert (hi + 0.05) / (lo + 0.05) >= 4.5, (a, b)
    assert "color-scheme: dark" in theme.DARK_CSS and ".text-primary" in theme.DARK_CSS
    assert "scrollbar-color" in theme.DARK_CSS and ".xterm-viewport" in theme.CSS
