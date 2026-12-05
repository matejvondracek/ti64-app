"""Phase 6.8 fix 3 (pymtex, crops / synthetic): single-result steps replace earlier ones, map colours kept per map,
export resolution / SVG, Miller-Bravais labels, elastic figure options and porosity, scratch repair."""
from __future__ import annotations

import pytest

from tests.conftest import sample_params
from ti64app import history, service
from ti64app.recipe import references
from ti64app.recovery import deleted_steps, restore_steps

MID = "JU02_c300"


@pytest.fixture
def loaded(project, crop300_ju02):
    service.run(project, "sample.set", sample_params(crop300_ju02))
    load = service.apply(project, "ebsd.load", {"map_id": MID})
    return project, load


def _ids(p):
    return [s.id for s in p.recipe().steps if s.params.get("map_id") == MID and s.op != "sample.set"]


# ---- item 1: single results ---------------------------------------------------------------------------------------
def test_single_key():
    p = None
    assert service.single_key(p, "texture.run", {"map_id": "m", "phase": "beta", "region": "roi", "roi_id": "r1"}) \
        == ("texture.run", "beta", "roi", "r1")
    assert service.single_key(p, "texture.run", {"map_id": "m"}) == ("texture.run", "alpha", "map", None)
    assert service.single_key(p, "elastic.run", {"map_id": "m", "region": "map", "roi_id": "x"}) \
        == ("elastic.run", "alpha", "map", None)
    assert service.single_key(p, "ebsd.clean", {"map_id": "m", "operation": "void_fill"}) is None
    assert service.single_key(p, "map.compute", {"map_id": "m", "kind": "kam"}) == ("map.compute", "kam")


def test_single_result_replaces_across_other_steps(loaded):
    p, load = loaded
    g1 = service.apply(p, "grains.calc", {"map_id": MID, "grains": {"hagb_deg": 15}})
    k1 = service.apply(p, "map.compute", {"map_id": MID, "kind": "kam"})
    c = service.apply(p, "ebsd.clean", {"map_id": MID, "operation": "noise_removal", "params": {}})
    k2 = service.apply(p, "map.compute", {"map_id": MID, "kind": "kam"})     # steps in between: still replaces k1
    assert _ids(p) == [load.id, g1.id, c.id, k2.id]
    assert k2.metrics["superseded"] == 1
    assert "supersedes" in history.status(p)["undo"][-1]
    gone = {d["id"] for d in deleted_steps(p)}
    assert k1.id in gone                                                      # History > Deleted steps
    service.undo(p)
    assert _ids(p) == [load.id, g1.id, k1.id, c.id]
    service.redo(p)
    restore_steps(p, [k1.id])                                                 # restore puts it back in time order
    assert k1.id in _ids(p)


def test_single_result_marks_users_stale(loaded):
    p, load = loaded
    g1 = service.apply(p, "grains.calc", {"map_id": MID, "grains": {"hagb_deg": 15}})
    gs = service.apply(p, "grainsize.run", {"map_id": MID})
    steps = p.recipe().steps
    known = {s.id for s in steps}
    assert g1.id in references(p.recipe().step(gs.id), known)               # grain size uses the grains
    g2 = service.apply(p, "grains.calc", {"map_id": MID, "grains": {"hagb_deg": 10}})
    ids = _ids(p)
    assert g1.id not in ids and g2.id in ids
    users = [s for s in p.recipe().steps if s.id in ids and g1.id in references(s, known)]
    assert all(s.stale for s in users)
    if users:
        assert g2.metrics["made_stale"] >= 1
        gs2 = service.apply(p, "grainsize.run", {"map_id": MID})              # applying again removes the stale one
        assert [s.id for s in p.recipe().steps if s.op == "grainsize.run"] == [gs2.id]


def test_replay_never_supersedes(loaded):
    p, load = loaded
    service.run(p, "grains.calc", {"map_id": MID})
    a = service.run(p, "map.compute", {"map_id": MID, "kind": "kam"})
    b = service.run(p, "map.compute", {"map_id": MID, "kind": "kam"})
    assert a.id in _ids(p) and b.id in _ids(p)


# ---- item 2: map colours per map ----------------------------------------------------------------------------------
def test_map_colours_helpers():
    from ti64app import viewstate as vst

    gs = {"drafts": {"ipf": {"key_alpha": "ipfTSLKey", "cmin": 0, "cmax": 3}}}
    assert vst.map_colours(gs, "A") == {"key_alpha": "ipfTSLKey"}           # old project-wide drafts: fallback
    vst.set_map_colours(gs, "A", "kam", key_alpha="ipfHSVKey", opacity=0.5, cmin=0.0, cmax=2.0)
    vst.set_map_colours(gs, "B", "kam", lw=3.0)
    assert vst.map_colours(gs, "A")["key_alpha"] == "ipfHSVKey" and vst.map_colours(gs, "A")["opacity"] == 0.5
    assert vst.clim_of(gs, "A", "kam") == (0.0, 2.0) and vst.clim_of(gs, "A", "iq") is None
    assert vst.clim_of(gs, "B", "kam") is None and vst.map_colours(gs, "B")["lw"] == 3.0
    vst.set_map_colours(gs, "A", "kam", cmin=None, cmax=None, opacity=None)
    assert vst.clim_of(gs, "A", "kam") is None and "opacity" not in vst.map_colours(gs, "A")
    with pytest.raises(ValueError):
        vst.set_map_colours(gs, "A", None, colour="red")


def test_map_colours_survive_reopen_and_feed_exports(loaded):
    from ti64app import viewstate as vst

    p, _ = loaded
    vst.set_view(p, MID, "alpha", map_colours_={"key_alpha": "ipfTSLKey", "dir_alpha": "X", "opacity": 0.7})
    from ti64app.project import Project

    q = Project.open(p.root)                                                    # 'restart'
    v = vst.get_view(q, MID, "alpha")
    assert v["map_colours"]["key_alpha"] == "ipfTSLKey" and v["map_colours"]["opacity"] == 0.7
    assert v["ipf_keys"]["Ti (alpha)"] == {"key": "ipfTSLKey", "direction": "X", "custom_vector": None}
    prm = vst.export_params(q, MID, "alpha")
    assert prm["layer"]["ipf_keys"]["Ti (alpha)"]["key"] == "ipfTSLKey"


@pytest.mark.anyio
async def test_gui_map_colours_restored(tmp_path, crop300_ju02):
    import sys

    from nicegui.testing.user_simulation import user_simulation

    from ti64app.project import Project

    from .test_gui_pages import MAIN

    p = Project.create("g683c", base=tmp_path)
    service.run(p, "sample.set", sample_params(crop300_ju02))
    service.run(p, "ebsd.load", {"map_id": MID})
    async with user_simulation(main_file=MAIN) as user:
        sys.modules["ti64app.gui.app"].STATE["project"] = str(p.root)
        await user.open("/ebsd")
        await user.should_see(marker="map_viewer", retries=200)
        user.find(marker="sec_ipf").click()
        user.find(marker="ipf_key_alpha").elements.pop().set_value("ipfHSVKey")
        user.find(marker="ipf_opacity").elements.pop().set_value(0.6)
        user.find(marker="ipf_lw").elements.pop().set_value(2.5)
        user.find(marker="viewer_apply").click()                               # Apply never clears them now
        await user.should_see("figure ipf done", retries=300)
    gs = Project.open(p.root).gui_state()
    assert gs["map_colours"][MID] == {"key_alpha": "ipfHSVKey", "opacity": 0.6, "lw": 2.5}
    async with user_simulation(main_file=MAIN) as user:                        # 'restart' + open the map again
        sys.modules["ti64app.gui.app"].STATE["project"] = str(p.root)
        await user.open("/ebsd")
        await user.should_see(marker="map_viewer", retries=200)
        assert user.find(marker="ipf_key_alpha").elements.pop().value == "ipfHSVKey"
        assert user.find(marker="ipf_opacity").elements.pop().value == 0.6
        assert user.find(marker="ipf_lw").elements.pop().value == 2.5


# ---- items 4-6: export resolution, raw grid, vector SVG -------------------------------------------------------------
def test_hex_native_true_aspect_and_raw(loaded, tmp_path):
    import json

    p, _load = loaded
    px = {}
    for name, extra in {"native": {"mode": "native"}, "raw": {"mode": "raw"}}.items():
        _s, e = service.export(p, "export.map", {"map_id": MID, "layer": {"kind": "ipf"}, "format": "png", **extra},
                               target=tmp_path / f"{name}.png")
        side = json.loads((p.root / e.sidecar).read_text(encoding="utf-8"))
        px[name] = side["pixel_size_um"]
    assert abs(px["native"][0] - px["native"][1]) < 1e-6                 # square pixels on the hex grid: true aspect
    assert abs(px["raw"][0] - px["raw"][1]) > 1e-3                        # 1 px per point: distorted pixels


def test_svg_is_vector_and_estimated(loaded, tmp_path):
    import json

    from ti64app.ops_export import svg_estimate

    p, _load = loaded
    prm = {"map_id": MID, "layer": {"kind": "ipf"}, "format": "svg", "mode": "width", "width_mm": 100}
    est = svg_estimate(p, prm)
    assert est["bytes"] > 0
    _s, e = service.export(p, "export.map", prm, target=tmp_path / "m.svg")
    txt = (tmp_path / "m.svg").read_text(encoding="utf-8")
    assert "<path" in txt and "data:image/png" not in txt.split("</clipPath>", 1)[-1][:2000]
    side = json.loads((p.root / e.sidecar).read_text(encoding="utf-8"))
    assert 0.5 < side["vector"]["bytes"] / est["bytes"] < 2.0


# ---- item 7: Miller-Bravais labels ----------------------------------------------------------------------------------
def test_miller_labels():
    from ti64app import miller

    assert miller.title("{10-10}") == r"$1\ 0\ \bar{1}\ 0$"
    assert miller.title("{0001}", "unicode") == "0 0 0 1"
    assert miller.title("{11-20}", "latex") == r"$1\,1\,\bar{2}\,0$"
    assert miller.direction("2-1-10", "unicode") == "[2 1̅ 1̅ 0]"
    assert miller.title("S") == "S"                                       # not an index: unchanged


# ---- items 10, 11: figure style -------------------------------------------------------------------------------------
def test_figstyle_view_basis_and_labels(project):
    import numpy as np

    from ti64app import figstyle as fs
    from ti64app.project import Project

    B = fs.view_basis("+z", "+y")
    assert np.allclose(B[2], [-1, 0, 0])                                  # right x up = out (right-handed)
    assert fs.view_labels({"x": "S = BD", "y": "L", "z": "T"}, B) == {"x": "T", "y": "L", "z": "−S = BD"}
    L = {"x": "x (right)", "y": "y (down)", "z": "z (into the screen)"}     # negative axis: direction flipped
    assert [fs.axis_label(L, a) for a in ("-x", "-y", "-z")] == ["−x (left)", "−y (up)", "−z (out of the screen)"]
    with pytest.raises(ValueError):
        fs.view_basis("+x", "-x")
    with pytest.raises(ValueError):
        fs.FigStyle(colormap="rainbowish")
    st = fs.set_project_style(project, "elastic", colormap="viridis", cbar_height=0.5, view_up="+z")
    assert fs.project_style(project, "elastic") == st
    assert fs.project_style(project, "pf").colormap == "turbo"            # per figure type
    fs.save_as_default("pf", fs.FigStyle(colormap="jet"))
    p2 = Project.create("new", base=project.root.parent)
    assert fs.project_style(p2, "pf").colormap == "jet"                   # new projects start from the default


# ---- item 12: porosity ----------------------------------------------------------------------------------------------
def test_porosity_mori_tanaka_isotropic():
    import numpy as np

    from ti64app import elastic as el

    K, G, phi = 110.0, 44.0, 0.1
    lam = K - 2 * G / 3
    C = np.zeros((6, 6))
    C[:3, :3] = lam
    C[range(3), range(3)] = lam + 2 * G
    C[3, 3] = C[4, 4] = C[5, 5] = G
    Kp, Gp = el.hill_KG(el.porous_stiffness(C, phi))
    assert Kp == pytest.approx(K * (1 - phi) / (1 + phi * 3 * K / (4 * G)), rel=1e-9)
    assert Gp == pytest.approx(G * (1 - phi) / (1 + phi * 6 * (K + 2 * G) / (9 * K + 8 * G)), rel=1e-9)
    assert np.allclose(el.porous_stiffness(C, 0.0), C)


def test_elastic_two_figures_porosity_and_style(loaded, tmp_path):
    import json

    from ti64app import figstyle as fs

    p, _load = loaded
    service.apply(p, "grains.calc", {"map_id": MID})
    e5 = service.apply(p, "elastic.run", {"map_id": MID, "bootstrap_runs": 10, "porosity_pct": 5})
    assert {"projection", "sphere"} <= set(e5.outputs) and "figure" not in e5.outputs
    s5 = json.loads((p.root / e5.outputs["summary"].path).read_text(encoding="utf-8"))
    assert s5["porosity_pct"] == 5 and s5["density_g_cm3"] == pytest.approx(4.43 * 0.95, abs=1e-3)
    r = s5["E_table"][0]
    assert 0.85 < r["E_hill"] / r["E_hill_dense"] < 0.93                 # about -10 % for 5 % spherical pores
    assert any("doi:10.1016/0001-6160(73)90064-3" in n for n in s5["notes"])
    assert e5.params["style"]["elastic"]["colormap"] == "turbo"            # the style it was drawn with
    assert service.styled_figure(p, e5, "projection") == p.root / e5.outputs["projection"].path
    fs.set_project_style(p, "elastic", colormap="viridis", show_values=False, view_right="+y", view_up="+z")
    b = service.styled_figure(p, e5, "sphere")
    assert b.is_file() and "figstyle" in str(b)                           # drawn again, cached, nothing recorded
    n_steps = len(p.recipe().steps)
    ent = service.export_result(p, e5.id, "png", tmp_path / "proj.png", "projection")
    assert ent.params["style"]["elastic"]["colormap"] == "viridis" and len(p.recipe().steps) == n_steps
    with pytest.raises(ValueError):
        service.render_figure_as(p, e5.id, "png", None)                   # choose projection / sphere


def test_texture_style_redraw(loaded):
    from ti64app import figstyle as fs

    p, _load = loaded
    t = service.apply(p, "texture.run", {"map_id": MID})
    assert t.params["style"]["pf"]["cbar_height"] == 0.8
    fs.set_project_style(p, "pf", colormap="gray", cbar_height=0.4)
    f = service.styled_figure(p, t, "pf")
    assert f.is_file() and f != p.root / t.outputs["pf"].path


# ---- item 13: scratch repair (experimental) -------------------------------------------------------------------------
def test_scratch_repair_band_geometry():
    import numpy as np

    from ti64app import scratch as sc

    x, y = np.meshgrid(np.arange(0, 10, 0.5), np.arange(0, 10, 0.5))
    x, y = x.ravel(), y.ravel()
    line = [(0, 5), (10, 5)]
    m = sc.band_mask(x, y, line, 2.0)
    assert set(np.unique(y[m])) == {4.0, 4.5, 5.0, 5.5, 6.0}
    with pytest.raises(ValueError):
        sc.band_mask(x, y, [(0, 0)], 1.0)
    # filling the parents from both sides: fix 6.8.4, tests/unit/test_fix684_scratch.py


def test_scratch_repair_step_undo_and_matlab(loaded):
    import json

    import numpy as np

    from ti64app import layers as lay
    from ti64app.recipe import current_map_step

    p, _load = loaded
    service.apply(p, "recon.run", {"map_id": MID})
    line = [(10.0, 10.0), (50.0, 40.0)]
    before = current_map_step(p.recipe().steps, MID)
    orig = np.load(p.root / before.outputs["ebsd"].path)["quat"].copy()
    s = service.apply(p, "ebsd.scratch_repair", {"map_id": MID, "polyline": line, "width_um": 2.0,
                                                 "min_parent_um2": 0})
    rep = json.loads((p.root / s.outputs["report"].path).read_text(encoding="utf-8"))
    assert rep["experimental"] and rep["n_band"] > 0 and rep["n_repaired"] > 0
    assert current_map_step(p.recipe().steps, MID).id == s.id              # the repaired map is the current map
    z = np.load(p.root / s.outputs["ebsd"].path)
    assert int(z["prop_repaired"].sum()) == rep["n_repaired"]
    assert np.array_equal(np.load(p.root / before.outputs["ebsd"].path)["quat"], orig, equal_nan=True)
    rs2 = service.apply(p, "recon.run", {"map_id": MID})                   # reconstruct the repaired map
    assert rs2.params["source"] == s.id
    assert not p.recipe().step(s.id).stale                                 # replacing the old recon keeps the repair
    L = lay.get_layer(p, MID, lay.LayerParams(kind="ipf"))
    assert any(str(l_).startswith("repaired (experimental)") for l_, _c in L.info["legend"])
    service.undo(p)
    service.undo(p)
    assert current_map_step(p.recipe().steps, MID).id == before.id


@pytest.mark.matlab
def test_scratch_repair_not_in_matlab(loaded):
    with pytest.raises(Exception, match="not available in the matlab backend|unavailable"):
        service.run(loaded[0], "ebsd.scratch_repair", {"map_id": MID, "polyline": [(10.0, 10.0), (50.0, 40.0)],
                                                       "width_um": 2.0}, backend="matlab")


@pytest.mark.anyio
async def test_gui_elastic_figures_options_and_scratch_section(tmp_path, crop300_ju02):
    import sys

    from nicegui.testing.user_simulation import user_simulation

    from ti64app import figstyle as fs
    from ti64app.annotations import Annotation, AnnotationSet, annotations_path
    from ti64app.project import Project

    from .test_gui_pages import MAIN

    p = Project.create("g683e", base=tmp_path)
    service.run(p, "sample.set", sample_params(crop300_ju02))
    service.run(p, "ebsd.load", {"map_id": MID})
    service.run(p, "grains.calc", {"map_id": MID})
    service.run(p, "elastic.run", {"map_id": MID, "bootstrap_runs": 5, "porosity_pct": 2})
    annotations_path(p).write_text(AnnotationSet(items=[Annotation(map_id=MID, type="line", text="scratch",
                                                                   xy=[(5.0, 5.0), (40.0, 30.0)])])
                                   .model_dump_json(), encoding="utf-8")
    async with user_simulation(main_file=MAIN) as user:
        sys.modules["ti64app.gui.app"].STATE["project"] = str(p.root)
        await user.open("/ebsd")
        await user.should_see(marker="map_viewer", retries=200)
        user.find(marker="rtab_elastic").click()
        await user.should_see(marker="projection_image", retries=100)
        await user.should_see(marker="sphere_image")
        await user.should_see(marker="export_elastic_projection")
        await user.should_see(marker="export_elastic_sphere")
        await user.should_see(marker="figopt_elastic")
        await user.should_see(marker="elastic_stats")
        user.find(marker="fig_cmap_elastic").elements.pop().set_value("viridis")
        await user.should_see(marker="fig_out", retries=50)
        assert fs.project_style(Project.open(p.root), "elastic").colormap == "viridis"
        user.find(marker="sec_elastic").click()
        await user.should_see(marker="elastic_porosity_pct")
        user.find(marker="sec_scratch").click()
        await user.should_see(marker="scratch_line")
        assert "scratch" in str(user.find(marker="scratch_line").elements.pop().options)
        user.find(marker="scratch_preview").click()
        await user.should_see("points in the band", retries=100)
