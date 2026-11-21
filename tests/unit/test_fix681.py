"""Phase 6.8 fix 1 (reports 2026-11-19 22:07 .. 2026-11-21 09:57): backend switch never stale, Delete stale steps
lists and never deletes current steps, restore of deleted steps, one counting, Results rebuilt from the project files,
figures are views (by Claude), not-indexed colour, scale-bar minimum, asyncio noise, the panel's new tools."""
import json
import logging
import threading
import time

import numpy as np
import pytest

from tests.conftest import sample_params
from ti64app import history, service
from ti64app.recipe import RecipeStep

MAP = "JU02_c300"


@pytest.fixture(scope="module")
def chain(tmp_path_factory):
    """JU02 300x300 crop: sheet, load, grains, grain size (pymtex) - shared by the tests that only read it."""
    from tests.conftest import CROPS
    from ti64app.project import Project

    f = sorted(CROPS.glob("*JU02*_crop300.ang"))
    if not f:
        pytest.skip("crops missing (python scripts/make_crops.py)")
    p = Project.create("fix681", base=tmp_path_factory.mktemp("proj"))
    service.run(p, "sample.set", sample_params(f[0], MAP, 270.0))
    service.run(p, "ebsd.load", {"map_id": MAP})
    service.run(p, "grains.calc", {"map_id": MAP})
    service.run(p, "grainsize.run", {"map_id": MAP, "target": "alpha"})
    return p


def _fake(p, op, map_id="M1", backend="pymtex", stale=False, ts=None, params=None):
    r = p.recipe()
    s = RecipeStep(op=op, params={"map_id": map_id, **(params or {})}, backend=backend, stale=stale)
    if ts:
        s.timestamp = ts
    r.add(s)
    p.save_recipe(r)
    return s


# ---- item 1: backend switch, delete stale, restore -------------------------------------------------------------------
def test_backend_switch_keeps_steps_current_and_delete_stale_spares_current(project):
    a = _fake(project, "ebsd.load", ts="2026-01-01T10:00:00+00:00")
    b = _fake(project, "recon.run", ts="2026-01-01T10:01:00+00:00", params={"source": a.id})
    old = _fake(project, "grains.calc", stale=True, ts="2026-01-01T10:02:00+00:00")
    assert service.switch_backend(project, "matlab") == 0
    assert [s.stale for s in project.recipe().steps] == [False, False, True]
    assert history.status(project)["undo"][-1] == "backend -> matlab"
    # asking 'only stale' for a current step never deletes it
    plan = service.plan_delete(project, [a.id, b.id, old.id], only_unused=True)
    assert plan["delete"] == [old.id]
    service.delete_steps(project, [a.id, b.id], "delete stale steps", only_unused=True)
    assert {s.id for s in project.recipe().steps} == {a.id, b.id, old.id}


def test_deleted_steps_are_listed_and_restored_in_time_order(project):
    from ti64app import recovery

    a = _fake(project, "ebsd.load", backend="matlab", ts="2026-01-01T10:00:00+00:00")
    b = _fake(project, "recon.run", backend="matlab", ts="2026-01-01T10:01:00+00:00", params={"source": a.id})
    later = _fake(project, "ebsd.load", ts="2026-01-02T10:00:00+00:00")
    service.delete_steps(project, [a.id, b.id], "delete all steps")
    assert [s.id for s in project.recipe().steps] == [later.id]
    gone = {d["id"]: d for d in recovery.deleted_steps(project)}
    assert set(gone) == {a.id, b.id} and gone[b.id]["deleted_by"].startswith("delete all steps")
    res = recovery.restore_steps(project, [b.id])              # brings the load it uses back too
    assert res["restored"] == [a.id, b.id]
    assert [s.id for s in project.recipe().steps] == [a.id, b.id, later.id]    # time order: newer load stays current
    assert recovery.deleted_steps(project) == []
    assert service.undo(project).startswith("restore 2 deleted steps")
    assert [s.id for s in project.recipe().steps] == [later.id]
    with pytest.raises(KeyError):
        recovery.restore_steps(project, ["nope"])


def test_step_made_stale_only_by_an_old_backend_switch_comes_back_current(project):
    """Recipes from before fix 6.8.1: a switch marked the other backend's steps stale (report 2210)."""
    from ti64app import recovery

    a = _fake(project, "recon.run", backend="matlab")
    before = history.snapshot(project)
    r = project.recipe()
    r.steps[0].stale = True
    project.save_recipe(r)
    history.commit(project, "backend -> pymtex (1 steps stale)", before)
    service.delete_steps(project, [a.id], "delete stale steps", only_unused=True)
    d = recovery.deleted_steps(project)
    assert d[0]["id"] == a.id and d[0]["step"]["stale"] is False
    recovery.restore_steps(project, [a.id])
    assert project.recipe().steps[0].stale is False


# ---- item 4: one way to count ----------------------------------------------------------------------------------------
def test_counts_are_the_same_everywhere(project):
    from ti64app import claude_chat, recovery

    _fake(project, "sample.set", stale=True, backend=None)          # replaced map sheet: not a step
    _fake(project, "sample.set", backend=None)
    _fake(project, "ebsd.load")
    s = _fake(project, "grains.calc")
    r = project.recipe()
    r.step(s.id).actor = "claude"
    project.save_recipe(r)
    c = recovery.recipe_counts(project.recipe().steps)
    assert (c["steps"], c["stale"], c["by_claude"], c["sheet_entries"]) == (2, 0, 1, 2)
    assert project.summary()["counts"] == c
    assert "Recipe: 2 steps (1 by Claude)." in claude_chat.context_text(project.root)


# ---- items 2 / 3: Results from the project files, figures are views --------------------------------------------------
def test_results_rebuilt_from_files_after_reopen(chain, monkeypatch):
    from ti64app import results, views
    from ti64app.project import Project

    monkeypatch.setattr(service, "ACTOR", "claude")
    v = service.apply(chain, "grainsize.figure", {"map_id": MAP, "kind": "alpha_ecd"})
    assert v.id.startswith("v") and all(s.id != v.id for s in chain.recipe().steps)
    f = service.apply(chain, "figure", {"map_id": MAP, "kind": "ci"})       # a map figure is a view too
    assert f.id.startswith("v")
    monkeypatch.setattr(service, "ACTOR", None)
    p2 = Project.open(chain.root)                                          # app restart: nothing in memory
    its = results.items(p2, MAP)
    ids = [i["id"] for i in its]
    assert {"grains", "grainsize"} <= {i["block"] for i in its}
    assert v.id in ids and f.id in ids
    vi = next(i for i in its if i["id"] == v.id)
    assert vi["view"] and vi["by_claude"] and vi["path"].is_file()
    g = next(i for i in its if i["block"] == "grainsize")
    results.hide(p2, MAP, g["id"])                                         # 'Delete from Results' of a summary
    assert g["id"] not in [i["id"] for i in results.items(p2, MAP)]
    assert views.forget(p2.root, f.id) and f.id not in [i["id"] for i in results.items(p2, MAP)]
    assert not (p2.root / "views" / f.id).exists()


def test_old_figure_steps_move_to_views(project):
    from ti64app import views
    from ti64app.project import Project

    s = _fake(project, "figure", params={"kind": "ipf"})
    s2 = _fake(project, "recon.figure", params={"kind": "parent_ipf"})
    Project.open(project.root)                                              # migration on open
    assert project.recipe().steps == []
    assert {s.id, s2.id} <= set(views.load(project.root)["figures"])


def test_mcp_figure_tools_return_view_ids(chain, monkeypatch):
    from ti64app import mcp_server

    monkeypatch.setenv("TI64_PROJECTS_DIR", str(chain.root.parent))
    out = mcp_server.grain_size_figure(project=chain.root.name, map_id=MAP, kind="alpha_ecd")
    assert out["recorded"] is False and out["view_id"].startswith("v") and "step_id" not in out
    g = mcp_server.get_step(project=chain.root.name, step_id=out["view_id"])
    assert g["message"] == "this is a figure (view), not a recipe step"
    with pytest.raises(ValueError, match="neither a recipe step nor a figure"):
        mcp_server.get_step(project=chain.root.name, step_id="zzzz")


# ---- item 5: not-indexed colour ---------------------------------------------------------------------------------------
def test_not_indexed_colour(chain):
    from ti64app import layers
    from ti64app.backends.base import RenderSpec, apply_not_indexed

    assert layers.ni_color_rgb("black") == ("black", (0.0, 0.0, 0.0))
    assert layers.ni_color_rgb("#ff0000")[1] == (1.0, 0.0, 0.0)
    assert layers.ni_color_rgb("transparent")[1] is None
    assert layers.ni_color_rgb(None)[0] == "white"                         # Settings default
    spec = RenderSpec(rgb=np.ones((3, 3)))
    spec.ni_mask, spec.ni_rgb = np.array([True, False, True]), (0.0, 0.0, 0.0)
    c = apply_not_indexed(np.full((3, 4), 255, np.uint8), spec)
    assert c[0].tolist() == [0, 0, 0, 255] and c[1].tolist() == [255, 255, 255, 255]
    spec.ni_transparent = True
    assert apply_not_indexed(np.full((3, 4), 255, np.uint8), spec)[2, 3] == 0
    # on a real map: viewer colours and a pixel export use the map's choice
    L = layers.get_layer(chain, MAP, layers.LayerParams(kind="ci", ni_color="#00ff00"))
    load = service.latest_step(chain, ("ebsd.load",), map_id=MAP)
    with np.load(chain.root / load.outputs["ebsd"].path) as z:
        ni = z["phase"] == 0
    if ni.any():
        assert (L.colors[ni][:, :3] == [0, 255, 0]).all()


# ---- item 6: scale bar minimum ---------------------------------------------------------------------------------------
def test_scale_bar_minimum_box():
    from ti64app.legends import MIN_W, min_scale_bar_w

    assert min_scale_bar_w("mtex_axes", 50, 475.8) == pytest.approx(50 / 0.7 / 475.8)
    assert min_scale_bar_w("app", None, 100) == MIN_W
    assert min_scale_bar_w("app", 1000, 100) == 1.0
    # a bar longer than the map can hold is refused with the longest that fits (screenshot review: 50 um on 34 um)
    from ti64app.legends import bar_too_long, max_bar_length_um

    assert max_bar_length_um("mtex_axes", 34.0) == pytest.approx(23.8)
    assert bar_too_long("app", 20, 34.0) is None and bar_too_long("app", None, 34.0) is None
    assert "longest that fits with its label is 23.8" in bar_too_long("mtex_axes", 50, 34.0)


# ---- item 7: asyncio noise -------------------------------------------------------------------------------------------
def test_client_disconnect_logged_at_debug(caplog):
    from ti64app.logs import install_asyncio_filter

    install_asyncio_filter()
    lg = logging.getLogger("asyncio")
    with caplog.at_level(logging.INFO):
        try:
            raise ConnectionResetError(10054, "An existing connection was forcibly closed by the remote host")
        except ConnectionResetError:
            lg.error("Exception in callback _ProactorBasePipeTransport._call_connection_lost(None)", exc_info=True)
        lg.error("a real asyncio error")
    msgs = [r.getMessage() for r in caplog.records if r.name == "asyncio"]
    assert msgs == ["a real asyncio error"]


# ---- items 8-13: view, export, sheets, files, bridge, panel ------------------------------------------------------------
def test_view_state_and_export_like_the_button(chain):
    from ti64app import viewstate

    gs = chain.gui_state()
    gs.update(selected_file=MAP, layer={MAP: {"alpha": "ci"}}, export={"map": {"format": "png", "res": "2"}},
              legends={MAP: {"alpha": [{"kind": "scale_bar", "x": 0.02, "y": 0.8, "w": 0.3, "frame": "map",
                                        "anchor": "bl", "auto": False, "style": "mtex", "length_um": 10}]}})
    chain.save_gui_state(gs)
    v = viewstate.get_view(chain)
    assert v["map_id"] == MAP and v["map_kind"] == "ci"
    sb = v["legends"][0]
    assert sb["style"] == "mtex" and sb["bar_length_um"] == 10 and sb["position"] == "bottom left"
    prm = viewstate.export_params(chain, MAP)
    assert prm["layer"]["kind"] == "ci" and prm["mode"] == "scale" and prm["scale"] == 2
    assert prm["legends"][0]["length_um"] == 10
    out = viewstate.set_view(chain, MAP, legends={"scale_bar": {"w": 0.01, "length_um": 20}}, ni_color="black")
    sb = out["view"]["legends"][0]
    assert sb["w"] >= sb["min_w"] - 1e-4 and out["notes"]                  # widened to hold the bar, and said so
    assert out["view"]["not_indexed_color"]["colour"] == "black"
    assert chain.gui_state()["view_rev"] >= 1
    with pytest.raises(ValueError):
        viewstate.set_view(chain, MAP, ni_color="purple-ish")
    with pytest.raises(ValueError, match="does not fit this map"):      # the crop is about 60 um wide
        viewstate.set_view(chain, MAP, legends={"scale_bar": {"length_um": 100}})
    assert viewstate.get_view(chain, MAP)["legends"][0]["bar_length_um"] == 20       # unchanged


def test_sheets_assign_open_and_tables(chain, tmp_path):
    from ti64app import panel_ops

    p = chain
    r = panel_ops.edit_map_sheet(p, MAP, {"axes": {"mode": "approximate", "x_label": "L", "y_label": "S",
                                                   "z_label": "T", "build_axis": "y"}, "indexing": "spherical"})
    assert "axes" in r["changed"] and p.file(MAP).axes.x_label == "L" and p.file(MAP).indexing == "spherical"
    assert history.status(p)["undo"][-1].startswith(f"map sheet {MAP}")
    service.undo(p)
    assert p.file(MAP).axes is None or p.file(MAP).axes.x_label != "L"
    s = panel_ops.edit_sample_sheet(p, "EBMX-9", {"material": "Ti-6Al-4V ELI", "bending": {
        "outer_span_mm": 40, "inner_span_mm": 20, "width_mm": 5, "thickness_mm": 3}})
    assert s["created"] and p.sample_info("EBMX-9").bending.inner_span_mm == 20
    panel_ops.assign_files(p, {MAP: "EBMX-9"})
    assert p.file(MAP).sample_id == "EBMX-9"
    assert panel_ops.auto_assign_proposal(p, only_unassigned=False)[0]["map_id"] == MAP
    # open_file: only project files
    gsz = service.latest_step(p, ("grainsize.run",), map_id=MAP)
    txt = panel_ops.open_file(p, gsz.outputs["summary_table"].path, max_chars=50)
    assert txt["kind"] == "text" and "truncated" in txt["note"]
    v = service.apply(p, "grainsize.figure", {"map_id": MAP, "kind": "alpha_ecd"})
    img = panel_ops.open_file(p, v.outputs["figure"].path, max_px=200)
    assert img["kind"] == "image" and img["png"][:4] == b"\x89PNG"
    outside = tmp_path / "secret.txt"
    outside.write_text("no")
    with pytest.raises(PermissionError):
        panel_ops.open_file(p, str(outside))
    # tables as CSV / XLSX, logged in the export log
    e = panel_ops.export_table(p, gsz.id, "csv", tmp_path / "gs.csv")
    assert (tmp_path / "gs.csv").is_file() and e.op == service.RESULT_EXPORT
    g = service.latest_step(p, ("grains.calc",), map_id=MAP)
    panel_ops.export_table(p, g.id, "xlsx", tmp_path / "grains.xlsx")
    assert (tmp_path / "grains.xlsx").is_file()
    _st, again = service.export_again(p, e.id)
    assert again.params["format"] == "csv"


def test_bridge_roundtrip(project):
    from ti64app import bridge

    assert bridge.request(project.root, "x", timeout=0.2) is None           # no window: answers None at once
    bridge.heartbeat(project.root)

    def app():
        for _ in range(50):
            for rid, req in bridge.pending(project.root):
                bridge.answer(project.root, rid, {"echo": req["args"]["v"]})
                return
            time.sleep(0.05)
    t = threading.Thread(target=app)
    t.start()
    assert bridge.request(project.root, "echo", {"v": 3}, timeout=5) == {"echo": 3}
    t.join()


def test_panel_tools_gate_and_tokens(project):
    from ti64app import claude_chat as cc

    for t in ("get_view", "set_view", "view_screenshot", "export_result", "set_map_sheet", "set_sample_sheet",
              "open_file", "auto_assign_files", "assign_file", "stitch", "export_stitch", "save_report"):
        assert t in cc.TOOLS_ALLOWED and t in cc._server_tools()
    assert cc.gate(project.root, "mcp__ti64__save_report", {"category": "bug", "description": "x"})[0] == "ask"
    assert cc.gate(project.root, "mcp__ti64__set_map_sheet", {"map_id": "M", "role": "tension"})[0] == "ask"
    assert cc.gate(project.root, "mcp__ti64__auto_assign_files", {"apply": False})[0] == "allow"
    assert cc.gate(project.root, "mcp__ti64__auto_assign_files", {"apply": True})[0] == "ask"
    assert cc.gate(project.root, "mcp__ti64__get_view", {})[0] == "allow"
    entries = [{"type": "assistant", "message": {"id": f"m{i}", "usage": {
        "input_tokens": 10, "cache_read_input_tokens": 1000 * i, "cache_creation_input_tokens": 5,
        "output_tokens": 7}}} for i in (1, 2)]
    t = cc.token_use(entries)
    assert t["context"] == 2015 and "context 2.0 k" in cc.fmt_tokens(t) and "avg 1.5 k in" in cc.fmt_tokens(t)
    assert "re-sends the whole context" in cc.TOKENS_TIP


def test_tool_schemas_are_compact():
    import asyncio

    from ti64app import mcp_server

    tools = {t.name: t for t in asyncio.run(mcp_server.server.list_tools())}
    s = json.dumps(tools["calc_grains"].input_schema)
    assert '"title"' not in s and '"null"' not in s
    assert "\n" not in tools["calc_grains"].description
    # still validated with the full models: None is accepted for an optional argument
    assert tools["calc_grains"].input_schema["properties"]["source"] == {"type": "string"}
