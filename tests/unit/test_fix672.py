"""Phase 6.7 fix 2 (pymtex, crops): removing a (missing) file with its steps stale / deleted + undo, Find missing in
the project's data folders (name + size, first MB for repeated names) keeping the results of the same file, replay
of one map's chain, missing files skipped (never abort), project rename, hex-edge crop, scale-bar styles,
MATLAB crash dump copies."""
from __future__ import annotations

import shutil

import pytest

from tests.conftest import sample_params
from ti64app import service
from ti64app.project import Project

MID = "JU02_c300"


def _two_maps(project, crop300_ju02, tmp_path):
    """Two maps: JU02_c300 at its data path and a copy 'moved_map.ang' in tmp/data/A (later moved to data/A/sub)."""
    d = tmp_path / "data" / "A"
    d.mkdir(parents=True)
    other = d / "moved_map.ang"
    shutil.copy2(crop300_ju02, other)
    service.run(project, "sample.set", sample_params(crop300_ju02))
    service.run(project, "ebsd.load", {"map_id": MID})
    service.run(project, "sample.set", sample_params(other, map_id="MOV"))
    service.run(project, "ebsd.load", {"map_id": "MOV"})
    service.run(project, "grains.calc", {"map_id": "MOV"})
    return other


# ---- item 1: remove a missing file, ask about its steps, undo ---------------------------------------------------
@pytest.mark.parametrize("action", ["stale", "delete"])
def test_remove_missing_file_steps_stale_or_deleted_and_undo(project, crop300_ju02, tmp_path, action):
    other = _two_maps(project, crop300_ju02, tmp_path)
    other.unlink()                                                    # the file is missing now
    used = [s.id for s in service.steps_using_file(project, "MOV")]
    assert len(used) == 3                                             # sheet, load, grains
    assert all(s.params.get("map_id") == "MOV" for s in service.steps_using_file(project, "MOV"))
    n_before = len(project.recipe().steps)
    res = service.remove_file(project, "MOV", action)
    assert project.file("MOV") is None and res["steps"] == used
    steps = {s.id: s for s in project.recipe().steps}
    if action == "stale":
        assert all(steps[i].stale for i in used) and len(steps) == n_before
    else:
        assert not set(used) & set(steps) and len(steps) == n_before - 3
    assert not any(s.stale for s in project.recipe().steps if s.params.get("map_id") == MID)   # other map untouched
    assert "remove file moved_map.ang" in service.undo(project)
    assert project.file("MOV") is not None                            # undo brings the file and its steps back
    assert {s.id for s in project.recipe().steps if not s.stale} >= set(used)


def test_stable_runs_without_await():
    """Report 1925: a stable() handler called inside a lambda tuple never ran (coroutine not awaited)."""
    import asyncio

    from ti64app.gui import state

    ran = []

    import contextlib

    class _Client:                                                    # stand-in for nicegui's page client
        layout = contextlib.nullcontext()

    async def main():
        from nicegui import context, core

        core.loop = asyncio.get_running_loop()
        orig = type(context).client
        type(context).client = property(lambda self: _Client)
        try:
            h = state.stable(lambda x: ran.append(x))
        finally:
            type(context).client = orig
        _ = (None, h(1))                                              # as in lambda: (select(...), remove())
        await asyncio.sleep(0.05)
    asyncio.run(main())
    assert ran == [1]


# ---- item 2: find missing in the data folders, relink keeps results --------------------------------------------
def test_find_missing_in_data_folders_and_relink_keeps_results(project, crop300_ju02, tmp_path):
    other = _two_maps(project, crop300_ju02, tmp_path)
    new = tmp_path / "data" / "A" / "EBSD" / other.name               # moved one level down (as JU04 -> JU04/EBSD)
    new.parent.mkdir()
    shutil.move(other, new)
    decoy = tmp_path / "data" / "B" / other.name                      # same name, other size: never proposed
    decoy.parent.mkdir()
    decoy.write_text("not the map")
    assert Project.file_status(project.file("MOV")) == "missing"
    roots = project.data_folders()
    assert any(r == (tmp_path / "data").resolve() for r in roots)     # folder of the file and one level above
    found = project.find_missing()
    assert found == {"MOV": [str(new)]}
    res = service.relink_files(project, {"MOV": found["MOV"][0]})
    assert res == {"relinked": ["MOV"], "stale": 0}                    # same file: results kept
    assert project.file("MOV").file == str(new)
    assert not any(s.stale for s in project.recipe().steps)
    assert "relink 1 file" in service.undo(project)
    assert project.file("MOV").file == str(other)


def test_find_missing_repeated_names_first_mb(project, crop300_ju02, tmp_path):
    other = _two_maps(project, crop300_ju02, tmp_path)
    data = other.read_bytes()
    other.unlink()
    a, b = tmp_path / "data" / "X" / other.name, tmp_path / "data" / "Y" / other.name
    for f, body in ((a, data[:5] + b"X" + data[6:]), (b, data)):                 # same name and size; only b is the same file
        f.parent.mkdir(parents=True)
        f.write_bytes(body)
    assert project.file("MOV").head_hash
    assert project.find_missing(tmp_path / "data")["MOV"][0] == str(b)


def test_relink_other_file_marks_stale(project, crop300_ju02, tmp_path):
    other = _two_maps(project, crop300_ju02, tmp_path)
    data = other.read_bytes()
    other.unlink()
    f = tmp_path / "data" / "Z" / other.name
    f.parent.mkdir(parents=True)
    f.write_bytes(data + b"\n")                                       # a different file
    res = service.relink_files(project, {"MOV": str(f)})
    assert res["stale"] >= 2


# ---- item 3: replay the current map's chain, missing files never abort ------------------------------------------
def test_replay_current_map_only_and_missing_file_skipped(project, crop300_ju02, tmp_path):
    other = _two_maps(project, crop300_ju02, tmp_path)
    other.unlink()
    plan = service.replay_plan(project, MID)
    assert plan["maps"] == [MID] and plan["missing"] == {}
    rep = service.replay(project, map_id=MID)                         # report 1919: JU02 replayed without JU04
    assert {r.map_id for r in rep.steps} == {MID} and not rep.skipped_missing and rep.ok
    plan = service.replay_plan(project)
    assert set(plan["missing"]) == {"MOV"}
    rep = service.replay(project)                                     # whole project: MOV skipped, the rest runs
    assert rep.missing_maps.keys() == {"MOV"} and len(rep.skipped_missing) == 3
    assert {r.map_id for r in rep.steps} == {MID}


def test_replay_uses_relinked_path(project, crop300_ju02, tmp_path):
    other = _two_maps(project, crop300_ju02, tmp_path)
    new = tmp_path / "data" / "A" / "EBSD" / other.name
    new.parent.mkdir()
    shutil.move(other, new)
    service.relink_files(project, {"MOV": str(new)})
    assert service.replay_plan(project, "MOV")["missing"] == {}
    rep = service.replay(project, map_id="MOV")
    assert [r.op for r in rep.steps] == ["sample.set", "ebsd.load", "grains.calc"] and not rep.input_changes


def test_replay_skip_maps(project, crop300_ju02, tmp_path):
    _two_maps(project, crop300_ju02, tmp_path)
    rep = service.replay(project, skip_maps=["MOV"])
    assert {r.map_id for r in rep.steps} == {MID} and len(rep.skipped_missing) == 3 and not rep.missing_maps


# ---- item 4: MATLAB crash copies, headless figures -----------------------------------------------------------------
DUMP = r"""--------------------------------------------------------------------------------
                Assertion detected at 2026-11-19 19:21:48 +0100
--------------------------------------------------------------------------------
Configuration:
  MATLAB Entitlement ID    : 1234567
  Session Key              : abcdefsessionkey
  MATLAB Root              : C:\Users\{user}\MATLAB\R2025b
  Process ID               : 1856
Assertion in __cdecl foundation::catapult::control::session::Session::~Session(void) at Session.cpp line 363:
TransportState::Closed == monitor_->state()

Current Thread: 'MCR 0 interpreter thread' id 4824

Stack Trace (captured):
[  0] 0x00007ffd3a99b573 C:\Program Files\MATLAB\R2025b\bin\win64\libmwfl.dll+00046451 foundation::core::diag::terminate
[  1] 0x00007ffc97d1bb0e C:\Program Files\MATLAB\R2025b\bin\win64\webwindow.dll+00178958 webwindow::webwindow+00001230

end
"""


def test_crash_copies_redacted_with_stack(tmp_path, monkeypatch):
    import os

    from ti64app import crashlogs

    user = os.environ.get("USERNAME") or "someone"
    dump = tmp_path / "matlab_crash_dump.1856-1"
    dump.write_text(DUMP.replace("{user}", user))
    log = tmp_path / "matlab-engine-77.log"
    log.write_text(f"started by {user} in C:\\Users\\{user}\\x\n")
    c = crashlogs.collect(dump, log, "ti64.renderKey", dest=tmp_path / "out")
    for f in (c["dump"], c["log"]):
        text = open(f, encoding="utf-8").read()
        assert user.lower() not in text.lower() and "1234567" not in text and "abcdefsessionkey" not in text
    assert "Session::~Session" in c["stack"] and "webwindow.dll" in c["stack"] and "TransportState" in c["stack"]
    assert "Program Files" not in c["stack"]


@pytest.mark.matlab
@pytest.mark.slow
def test_matlab_ipf_key_and_texture_figures_stay_hidden(crop300_ju02, tmp_path):
    """Report 1922: plot(key) made the invisible key figure visible (MTEX mtexFigure uses DefaultFigureVisible), which
    in the -nodesktop engine starts a MATLAB window process and crashed MATLAB. Now the root default is 'off' and
    saveFigure refuses a visible figure (ti64:plot:visible)."""
    from ti64app.backends import get_backend
    from ti64app.backends.base import LoadParams

    be = get_backend("matlab")
    if not be.is_available():
        pytest.skip(be.unavailable_reason())
    h = be.load_ebsd(LoadParams(file=crop300_ju02, input_state="oim_cleaned"))
    assert be.call("evalc", "disp(char(get(groot, 'DefaultFigureVisible')))").strip() == "off"
    for ph, key in (("Ti (beta)", "ipfHKLKey"), ("Ti (alpha)", "ipfTSLKey"), ("Ti (beta)", "ipfHSVKey")):
        f = be.render_key(h, ph, key, [0, 0, 1], tmp_path / f"{ph[4:-1]}_{key}.png", 150)
        assert f.stat().st_size > 1000
    assert be.call("evalc", "disp(numel(findall(groot, 'Type', 'figure', 'Visible', 'on')))").strip() == "0"
    assert be.restarts == 0


# ---- item 7: rename project ------------------------------------------------------------------------------------------
def test_rename_project_name_only_and_folder(tmp_path, crop300_ju02, monkeypatch):
    from ti64app import history
    from ti64app.project import add_recent, recent_projects

    p = Project.create("Article 1", base=tmp_path)
    service.run(p, "sample.set", sample_params(crop300_ju02))
    service.run(p, "ebsd.load", {"map_id": MID})
    add_recent(p.root)
    q = service.rename_project(p, "Paper A")                         # display name only
    assert q.root == p.root and q.info().name == "Paper A"
    crop = q.root / "maps" / "c.ang"                                 # a file linked inside the project (crop)
    crop.parent.mkdir()
    shutil.copy2(crop300_ju02, crop)
    q.add_files([crop])
    key = (str(q.root), q.recipe().steps[-1].id, "pymtex")
    assert key in service.SESSION                                    # the loaded map is alive
    r = service.rename_project(q, "Paper: B?", rename_folder=True)
    assert r.root == tmp_path / "Paper_ B_" and not p.root.exists() and r.info().name == "Paper: B?"
    assert str(r.root) in recent_projects() and str(p.root) not in recent_projects()
    assert (str(r.root), key[1], "pymtex") in service.SESSION and key not in service.SESSION
    assert Project.file_status(r.file(MID)) == "ok" and r.file("c").file == str(r.root / "maps" / "c.ang")
    assert len(r.recipe().steps) == 2 and history.status(r)["undo"]  # recipe and undo history moved along
    service.undo(r)                                                  # undo of a step keeps the new name
    assert r.info().name == "Paper: B?"
    (tmp_path / "Taken").mkdir()
    with pytest.raises(FileExistsError):
        service.rename_project(r, "Taken", rename_folder=True)


# ---- item 5: crop jagged hex edges ------------------------------------------------------------------------------------
def _hex_layout():
    import numpy as np

    from ti64app.raster import cell_layout

    dx = 0.2
    dy = dx * np.sqrt(3) / 2
    xs, ys = [], []
    for r in range(6):                                # even rows 8 measurements, odd rows 7 shifted by dx/2
        n, off = (8, 0.0) if r % 2 == 0 else (7, dx / 2)
        xs += [off + c * dx for c in range(n)]
        ys += [r * dy] * n
    return cell_layout(np.array(xs), np.array(ys), "hex"), dx


def test_hex_crop_x_and_trim_all_scales():
    import numpy as np

    from ti64app.raster import exact_grid, hex_crop_x, hexagon_grid, index_image, trim_jagged

    L, dx = _hex_layout()
    x0, x1, _, _ = L.extent
    cx = hex_crop_x(L)
    assert np.allclose(cx, (x0 + dx / 2, x1 - dx / 2))         # half a cell at each side
    for k, hexa, cut in ((1, False, (0, 1)), (2, False, (1, 1)), (4, True, (2, 2)), (8, True, (4, 4))):
        g = hexagon_grid(L, k) if hexa else exact_grid(L, k)
        g2, cl, cr = trim_jagged(L, g, hexa)
        assert (cl, cr) == cut, (k, cl, cr)
        idx = index_image(L, g2, hexagons=hexa)
        inner = idx[k:-k] if hexa else idx                         # hexagon points at top / bottom stay
        assert (inner[:, 0] >= 0).all() and (inner[:, -1] >= 0).all()   # straight left / right edges


def test_export_crop_hex_edges_real_map(project, crop300_ju02, tmp_path):
    """JU02 crop (hex grid): native export one column narrower (the short rows' empty pixel on the right), 2x one
    pixel less on each side, the sidecar records the cut; legends stay inside."""
    import json

    from PIL import Image

    service.run(project, "sample.set", sample_params(crop300_ju02))
    service.run(project, "ebsd.load", {"map_id": MID})
    out = {}
    for crop in (False, True):
        for scale in ("raw", 2):
            prm = {"map_id": MID, "mode": "raw" if scale == "raw" else "scale", "scale": 2,
                   "crop_hex_edges": crop, "name": f"e_{crop}_{scale}",
                   "legends": [{"kind": "scale_bar", "x": 0.0, "y": 0.9, "w": 0.3, "frame": "map", "anchor": "bl",
                                "style": "mtex_axes"}]}
            step, _e = service.export(project, "export.map", prm)
            f = project.root / step.outputs["export"].path
            side = json.loads((project.root / step.outputs["sidecar"].path).read_text())
            out[(crop, scale)] = (Image.open(f).size, side)
    # the crop file has rows of equal length (crop_ang): odd rows stick out half a cell on the right. At 1x they are
    # drawn dx/2 left, so nothing is jagged; at 2x half a cell is cut at each side
    # (fix 6.8.3 item 4: the old 1 px per point layout is the 'raw' mode now; native resamples to square pixels)
    (w0, h0), _ = out[(False, "raw")]
    (w1, h1), s1 = out[(True, "raw")]
    assert (w1, h1) == (w0, h0) and s1["crop_hex_edges"] and s1["hex_edge_cut_px"] == [0, 0]
    (w2, _), _ = out[(False, 2)]
    (w3, _), s3 = out[(True, 2)]
    assert w3 == w2 - 2 and s3["hex_edge_cut_px"] == [1, 1]
    assert s3["legends"][0]["style"] == "mtex_axes" and s3["cropped_extent_um"]


# ---- item 6: scale bar styles ------------------------------------------------------------------------------------------
@pytest.mark.parametrize("style", ["app", "mtex", "mtex_axes"])
def test_scale_bar_styles_scale_with_resolution(style):
    import numpy as np

    from ti64app.legends import bar_length, scale_bar_image

    a = scale_bar_image(200, 0.5, style, None, None, ["L", "S", "T"])
    b = scale_bar_image(800, 0.125, style, None, None, ["L", "S", "T"])     # the same bar at 4x the resolution
    # fix 6.8.2: sizes in points, so rounding of the parts adds a few pixels at 4x
    assert abs(b.width - 4 * a.width) <= 4 and abs(b.height - 4 * a.height) <= 6
    small = np.asarray(b.resize(a.size)).astype(float)
    assert np.abs(small[..., 3] - np.asarray(a)[..., 3].astype(float)).mean() < 12   # same picture
    assert bar_length(200, 0.5, style)[0] == bar_length(800, 0.125, style)[0]
    L, bar, W = bar_length(200, 0.5, style, 150.0)                      # typed length longer than the box
    # fix 6.8.2: the box fits its content - the 300 px bar plus padding, never clipped
    assert L == 150.0 and W > 200 and 300 < scale_bar_image(200, 0.5, style, 150.0).width < 340


def test_scale_bar_default_from_settings_and_in_region(monkeypatch):
    from ti64app import legends
    from ti64app.settings import ScaleBarSettings, load_settings, save_preferences

    s = load_settings()
    s.figure.scale_bar_style = ScaleBarSettings(style="mtex", length_um=50, corner="top-right", size=1.5,
                                                opacity=0.4)
    save_preferences(s)
    it = legends.default_item("scale_bar")
    assert (it.style, it.length_um, it.anchor, it.opacity, it.auto) == ("mtex", 50, "tr", 0.4, False)
    assert abs(it.w - 0.33) < 1e-9
    out = legends.in_region([it.model_copy(update={"x": 0.6, "y": 0.05})], (0, 100, 0, 100), (0, 0, 100, 100))
    assert out[0].style == "mtex" and out[0].length_um == 50                # style kept when placed in a region


def test_figure_export_without_gui_legends_uses_styled_scale_bar(project, crop300_ju02):
    """MCP / CLI figure exports (no GUI legends): the scale bar comes from legends.scale_bar_image in the Settings
    style, not from the backend; title / colour bar stay the backend's."""
    import json

    from ti64app.settings import ScaleBarSettings, load_settings, save_preferences

    s = load_settings()
    s.figure.scale_bar_style = ScaleBarSettings(style="mtex_axes")
    save_preferences(s)
    service.run(project, "sample.set", sample_params(crop300_ju02))
    service.run(project, "ebsd.load", {"map_id": MID})
    step, _e = service.export(project, "export.map", {"map_id": MID, "mode": "width", "width_mm": 60, "dpi": 150,
                                                      "scale_bar": True})
    side = json.loads((project.root / step.outputs["sidecar"].path).read_text())
    assert side["scale_bars"][0]["style"] == "mtex_axes"
    assert "legends" not in step.params or not step.params.get("legends")
