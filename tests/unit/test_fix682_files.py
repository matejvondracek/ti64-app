"""Phase 6.8 fix 2, items 7 / 8 / 12 (reports 2026-11-22 18:38 idea, 2026-11-27 13:50 idea):
7  'Rename file…' renames a linked file ON DISK with its sidecars and the project follows; 'Display name…' shows
   another name everywhere in the app (one helper) and starts export names;
8  the export dialog remembers the last path per map, Enter exports, the JSON settings stay in the project;
12 the probe status line shows only 'Euler (...)°', the explanation is its hover text.
Rename tests work on COPIES / dummy files in tmp_path (never on data/)."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest
from nicegui.testing.user_simulation import user_simulation

from tests.conftest import sample_params
from ti64app import exportlog, history, renaming, service
from ti64app.exportlog import ExportEntry
from ti64app.project import Project
from ti64app.recipe import FileInput, RecipeStep
from ti64app.sample import MapInfo, display_name, export_stem, file_label

from .test_gui_pages import MAIN


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.fixture(autouse=True)
def _reset_state():
    from ti64app.gui import app as gui
    from ti64app.gui import dialogs

    gui.STATE["project"] = None
    dialogs.MOCK = []
    yield
    gui.STATE["project"] = None
    dialogs.MOCK = None


def _open(ref):
    sys.modules["ti64app.gui.app"].STATE["project"] = str(ref)


@pytest.fixture
def files(tmp_path):
    """Dummy files in a temp 'data' folder: an .ang with a PRIAS export, an SEM image with its JEOL .txt."""
    d = tmp_path / "data"
    d.mkdir()
    (d / "JU04_area1.ang").write_text("# dummy ang\n0 0 0 0 0 1 1 1 1 1\n", encoding="latin-1")
    (d / "JU04_area1_prias.txt").write_text("# Column 3: Grayscale value - PRIAS Top Strip\n", encoding="utf-8")
    (d / "9445_JU04_BED-C_1.bmp").write_bytes(b"BM" + b"\0" * 64)
    (d / "9445_JU04_BED-C_1.txt").write_text("$CM_SIGNAL BED-C\n", encoding="utf-8")
    return d


@pytest.fixture
def linked(tmp_path, files):
    p = Project.create("fix682", base=tmp_path / "projects")
    a, img = p.add_files([files / "JU04_area1.ang", files / "9445_JU04_BED-C_1.bmp"])
    # places that store the absolute path: a recorded map sheet, step inputs (also the PRIAS file), an export log entry
    # with the image path, the GUI state, and an undo snapshot taken before the rename
    r = p.recipe()
    r.add(RecipeStep(op="sample.set", params={"map_id": a.id, "map_file": a.file, "input_state": "raw"}))
    r.add(RecipeStep(op="ebsd.load", params={"map_id": a.id},
                     inputs=[FileInput(path=a.file, fingerprint="x"),
                             FileInput(path=str(files / "JU04_area1_prias.txt"), fingerprint="y")]))
    p.save_recipe(r)
    exportlog.append(p.root, ExportEntry(op="sem.export", params={"image": img.file, "detector": "BSE"}))
    p.save_gui_state({"view_source": img.file, "selected_file": a.id})
    from ti64app import panel_ops

    panel_ops.edit_map_sheet(p, a.id, {"notes": "before the rename"})        # undo entry with the old paths
    return p, a, img


# ---- item 7: rename on disk ---------------------------------------------------------------------------------------
def test_rename_ang_with_prias_updates_every_path(linked, files):
    p, a, img = linked
    plan = renaming.plan_rename(p, a.id, "JU04 tension area 1")
    assert plan["ok"] and plan["new"].endswith("JU04 tension area 1.ang")           # extension kept
    assert [Path(b).name for _, b in plan["sidecars"]] == ["JU04 tension area 1_prias.txt"]
    res = renaming.rename_file(p, a.id, "JU04 tension area 1")
    new = files / "JU04 tension area 1.ang"
    assert new.is_file() and (files / "JU04 tension area 1_prias.txt").is_file()
    assert not (files / "JU04_area1.ang").exists() and not (files / "JU04_area1_prias.txt").exists()
    assert p.file(a.id).file == str(new) and p.file(a.id).id == a.id               # same map ID, new link
    steps = p.recipe().steps
    assert steps[0].params["map_file"] == str(new) and steps[1].inputs[0].path == str(new)
    assert steps[1].inputs[1].path == str(files / "JU04 tension area 1_prias.txt")
    assert not any(s.stale for s in steps)                                         # same content: results kept
    assert "files.json" in res["updated"] and "recipe.json" in res["updated"]
    # an undo after the rename must not bring the old path back (the snapshots were rewritten)
    assert history.undo(p)
    assert p.file(a.id).file == str(new) and p.file(a.id).notes == ""
    assert Project.file_status(p.file(a.id)) == "ok"
    assert old_path_nowhere(p, files / "JU04_area1.ang")


def old_path_nowhere(p: Project, old: Path) -> bool:
    key = os.path.normcase(str(old))
    for f in [*p.root.glob("*.json"), *(p.history_dir / "undo").glob("*/*.json")]:
        if f.name == "stack.json":
            continue
        if key.replace("\\", "\\\\") in os.path.normcase(f.read_text(encoding="utf-8")):
            return False
    return True


def test_rename_image_with_jeol_txt_and_export_log(linked, files):
    p, a, img = linked
    renaming.rename_file(p, img.id, "BSE overview 1.bmp")
    new = files / "BSE overview 1.bmp"
    assert new.is_file() and (files / "BSE overview 1.txt").is_file()
    assert not (files / "9445_JU04_BED-C_1.txt").exists()
    assert exportlog.load(p.root)[0].params["image"] == str(new)                     # export again finds it
    assert p.gui_state()["view_source"] == str(new)


def test_rename_refusals(linked, files):
    p, a, img = linked
    (files / "taken.ang").write_text("x")
    with pytest.raises(FileExistsError, match="exists already"):
        renaming.rename_file(p, a.id, "taken")
    (files / "other_prias.txt").write_text("x")                                     # the sidecar's new name is taken
    plan = renaming.plan_rename(p, a.id, "other")
    assert not plan["ok"] and "other_prias.txt exists already" in plan["problem"]
    for bad in ("", "a/b", "a:b", "x?", "name."):
        assert not renaming.plan_rename(p, a.id, bad)["ok"]
    assert not renaming.plan_rename(p, a.id, "JU04_area1")["ok"]                     # same name
    assert renaming.plan_rename(p, a.id, "new.png")["new"].endswith("new.png.ang")   # the extension never changes
    assert renaming.plan_rename(p, a.id, "ju04_AREA1")["ok"]                         # case-only change is allowed
    (files / "JU04_area1.ang").rename(files / "moved.ang")                           # missing file
    with pytest.raises(FileNotFoundError, match="Find missing"):
        renaming.rename_file(p, a.id, "x")
    assert (files / "JU04_area1_prias.txt").is_file()                               # nothing touched


@pytest.mark.skipif(os.name != "nt", reason="Windows file locking")
def test_rename_locked_file_is_refused_and_rolled_back(linked, files, monkeypatch):
    p, a, img = linked
    monkeypatch.setattr(renaming.time, "sleep", lambda s: None)
    with open(files / "JU04_area1_prias.txt", "rb"):                                # sidecar open in another program
        with pytest.raises(PermissionError, match="open in another program"):
            renaming.rename_file(p, a.id, "renamed")
    assert (files / "JU04_area1.ang").is_file() and not (files / "renamed.ang").exists()   # rolled back
    assert p.file(a.id).file == str(files / "JU04_area1.ang")


def test_rename_case_only(linked, files):
    p, a, img = linked
    renaming.rename_file(p, a.id, "ju04_AREA1")
    assert "ju04_AREA1.ang" in os.listdir(files) and p.file(a.id).file.endswith("ju04_AREA1.ang")


def test_other_projects_linking_the_file_are_listed(linked, files, tmp_path, monkeypatch):
    p, a, img = linked
    monkeypatch.setenv("TI64_PROJECTS_DIR", str(tmp_path / "projects"))
    q = Project.create("other", base=tmp_path / "projects")
    q.add_files([files / "JU04_area1.ang"])
    plan = renaming.plan_rename(p, a.id, "x")
    assert [o["project"] for o in plan["other_projects"]] == ["other"]


def test_mcp_rename_plan_then_apply(linked, files, monkeypatch):
    from ti64app import mcp_server

    p, a, img = linked
    monkeypatch.setattr(mcp_server, "_project", lambda name, create=False: p)
    plan = mcp_server.rename_file("fix682", a.id, "via claude")
    assert plan["ok"] and "next" in plan and (files / "JU04_area1.ang").is_file()      # nothing renamed yet
    mcp_server.rename_file("fix682", a.id, "via claude", apply=True)
    assert (files / "via claude.ang").is_file()


# ---- item 7: display name -----------------------------------------------------------------------------------------
def test_display_name_helpers():
    m = MapInfo(id="JU04_A", file=r"C:\d\MVH1_JU04_Area 1.ang", sample_id="JU04")
    assert display_name(m) == "MVH1_JU04_Area 1.ang" and file_label(m) == "JU04 / MVH1_JU04_Area 1.ang"
    assert export_stem(m, "JU04_A") == "JU04_A"                                       # unchanged without a name
    m2 = m.model_copy(update={"display_name": "tension: area 1.ang"})
    m2 = MapInfo.model_validate(m2.model_dump())
    assert display_name(m2) == "tension: area 1.ang" and file_label(m2) == "JU04 / tension: area 1.ang"
    assert export_stem(m2, "JU04_A") == "tension_ area 1"                            # Windows-safe, no extension
    assert MapInfo(id="x", file="a.ang", display_name="  ").display_name is None
    with pytest.raises(ValueError):
        MapInfo(id="x", file="a.ang", display_name="x" * 121)
    assert display_name(None, "JU04_A") == "JU04_A"


def test_display_name_everywhere(linked, files):
    from ti64app import mcp_server, panel_ops
    from ti64app.gui.ebsd_tab import map_options
    from ti64app.gui.view_tab import view_sources

    p, a, img = linked
    res = panel_ops.edit_map_sheet(p, a.id, {"display_name": "Tension A1"})
    assert res["steps_made_stale"] == 0 and p.file(a.id).file.endswith("JU04_area1.ang")   # file unchanged
    panel_ops.edit_map_sheet(p, img.id, {"display_name": "BSE overview"})
    assert map_options(p)[a.id] == "Unassigned / Tension A1"
    assert view_sources(p)[f"file:{img.id}"] == "Unassigned / BSE overview"
    assert p.summary()["display_names"] == {a.id: "Tension A1", img.id: "BSE overview"}
    assert panel_ops.auto_assign_proposal(p)[0]["display_name"] == "Tension A1"
    assert panel_ops.allowed_path(p, "Tension A1") == files / "JU04_area1.ang"
    old = mcp_server._project
    try:
        mcp_server._project = lambda name, create=False: p
        out = mcp_server.set_map_sheet("fix682", a.id, display_name="")
        assert out["sheet"]["display_name"] is None                                  # cleared: the file name again
    finally:
        mcp_server._project = old
    assert display_name(p.file(a.id)) == "JU04_area1.ang"


def test_display_name_in_export_names_and_json_in_project(project, crop300_ju02, tmp_path):
    service.run(project, "sample.set", sample_params(crop300_ju02))
    service.run(project, "ebsd.load", {"map_id": "JU02_c300"})
    project.update_file("JU02_c300", display_name="JU02 middle")
    step, e = service.export(project, "export.map", {"map_id": "JU02_c300", "layer": {"kind": "ipf"}})
    assert Path(e.project_file).name == "EBMX-1_JU02_middle_ipf.png"                  # default name: display name
    target = tmp_path / "out" / "a.png"
    step, e = service.export(project, "export.map", {"map_id": "JU02_c300", "layer": {"kind": "ci"}}, target=target)
    assert target.is_file() and not target.with_suffix(".json").exists()             # JSON not next to the picture
    side = project.root / e.sidecar
    assert side.is_file() and side.parent == project.root / "exports" / e.id           # ... but with the log entry
    assert json.loads(side.read_text(encoding="utf-8"))["map_id"] == "JU02_c300"
    target.unlink()
    _s, e2 = service.export_again(project, e.id)                                       # export again still works
    assert target.is_file() and (project.root / e2.sidecar).is_file()


# ---- item 8: export path per map -----------------------------------------------------------------------------------
def test_remembered_path(tmp_path):
    from ti64app.gui.export_dialog import remembered_path

    d = tmp_path / "figs"
    d.mkdir()
    assert remembered_path(None, str(tmp_path), "JU04_ipf", ".png", "ipf") == tmp_path / "JU04_ipf.png"
    mem = {"path": str(d / "my name_ipf.tif"), "kind": "ipf"}
    assert remembered_path(mem, str(tmp_path), "JU04_ipf", ".png", "ipf") == d / "my name_ipf.png"
    assert remembered_path(mem, str(tmp_path), "JU04_kam", ".png", "kam") == d / "my name_kam.png"
    mem2 = {"path": str(d / "figure 3.png"), "kind": "ipf"}                            # never the IPF file for KAM
    assert remembered_path(mem2, str(tmp_path), "JU04_kam", ".png", "kam") == d / "JU04_kam.png"
    gone = {"path": str(tmp_path / "deleted" / "x_ipf.png"), "kind": "ipf"}
    assert remembered_path(gone, str(tmp_path), "b", ".png", "ipf") == tmp_path / "x_ipf.png"


@pytest.mark.anyio
async def test_export_dialog_remembers_path_per_map_and_enter_exports(tmp_path, crop300_ju02):
    p = Project.create("g682e", base=tmp_path)
    service.run(p, "sample.set", sample_params(crop300_ju02))
    service.run(p, "ebsd.load", {"map_id": "JU02_c300"})
    out = tmp_path / "figs"
    out.mkdir()
    gs = p.gui_state()
    gs["export_path"] = {"JU02_c300": {"path": str(out / "paper fig 2_ipf.tif"), "kind": "ipf"}}
    p.save_gui_state(gs)
    async with user_simulation(main_file=MAIN) as user:
        _open(p.root)
        await user.open("/ebsd")
        await user.should_see(marker="map_viewer", retries=200)
        user.find(marker="export_btn").click()
        await user.should_see(marker="export_dialog")
        dest = user.find(marker="exp_dest").elements.pop()
        assert dest.value == str(out / "paper fig 2_ipf.png")                         # remembered, current format
        dest.set_value(str(out / "paper fig 3_ipf.png"))
        user.find(marker="exp_dest").trigger("keydown.enter")                          # Enter = Export
        await user.should_see("Exported paper fig 3_ipf.png", retries=300)
    assert (out / "paper fig 3_ipf.png").is_file() and not (out / "paper fig 3_ipf.json").exists()
    q = Project.open(p.root)
    assert q.gui_state()["export_path"]["JU02_c300"] == {"path": str(out / "paper fig 3_ipf.png"), "kind": "ipf"}


# ---- item 12: probe status line --------------------------------------------------------------------------------------
def test_probe_text_short_and_tooltip():
    from ti64app.probe import probe_text, probe_tooltip

    d = {"index": 7, "row": 0, "col": 7, "x_um": 1.4, "y_um": 0.0, "phase": 1, "ci": 0.4, "iq": 70.0, "setting": 2,
         "euler_file_deg": [147.4, 34.1, 98.4], "euler_app_deg": [334.6, 96.2, 188.9], "map_file": r"C:\d\m.ang"}
    t = probe_text(d)
    assert "Euler (334.6, 96.2, 188.9)°" in t and "app frame" not in t and "setting" not in t and "147.4" not in t
    tip = probe_tooltip(d)
    assert "Euler (334.6, 96.2, 188.9)°" in tip and "setting 2" in tip and "File Euler (147.4, 34.1, 98.4)°" in tip
    assert "OIM" in tip and r"C:\d\m.ang" in tip
    d2 = {k: v for k, v in d.items() if k != "euler_app_deg"}                         # no orientation in the app frame
    assert "Euler (147.4, 34.1, 98.4)°" in probe_text(d2)


@pytest.mark.anyio
async def test_probe_status_line_tooltip_in_gui(tmp_path, crop300_ju02):
    p = Project.create("g682p", base=tmp_path)
    service.run(p, "sample.set", sample_params(crop300_ju02))
    service.run(p, "ebsd.load", {"map_id": "JU02_c300"})
    async with user_simulation(main_file=MAIN) as user:
        _open(p.root)
        await user.open("/ebsd")
        await user.should_see(marker="map_viewer", retries=200)
        user.find("map_viewer").trigger("probe", {"type": "probe", "xy": [[10.0, 10.0]]})
        await user.should_see("Euler (", retries=50)
        status = user.find(marker="viewer_status").elements.pop()
        assert "app frame" not in status.text and "file Euler" not in status.text
        tip = user.find(marker="viewer_status_tip").elements.pop()
        assert "setting 2" in tip.text and "File Euler (" in tip.text                  # the explanation: hover text
        user.find("map_viewer").trigger("measure", {"type": "measure", "xy": [[0, 0], [3, 4]]})
        await user.should_see("distance 5.00 µm")
        await user.should_not_see(marker="viewer_status_tip")                         # other text: no stale tooltip


# ---- item 7: Files tab dialogs -----------------------------------------------------------------------------------------
@pytest.mark.anyio
async def test_files_tab_display_name_and_rename_dialogs(linked, files):
    p, a, img = linked
    async with user_simulation(main_file=MAIN) as user:
        _open(p.root)
        await user.open("/files")
        user.find(marker=f"file_{a.id}").click()
        await user.should_see(marker="sheet_display_name")
        user.find(marker="sheet_display_name").click()
        await user.should_see(marker="display_name_dialog")
        user.find(marker="dn_input").type("Tension A1").trigger("keydown.enter")
        await user.should_see("is shown as Tension A1")
        await user.should_see("Unassigned / Tension A1")                                # sheet header
        await user.should_see("File name: JU04_area1.ang")                              # original name in details
        user.find(marker="sheet_rename").click()
        await user.should_see(marker="rename_dialog")
        user.find(marker="rn_input").clear().type("JU04 renamed")
        await user.should_see("JU04 renamed_prias.txt", retries=20)                     # preview with the sidecar
        user.find(marker="rn_go").click()
        await user.should_see("on disk?")                                               # asked once more
        user.find(marker="confirm_ok").click()
        await user.should_see("Renamed JU04_area1.ang", retries=50)
    assert (files / "JU04 renamed.ang").is_file() and (files / "JU04 renamed_prias.txt").is_file()
    q = Project.open(p.root)
    assert q.file(a.id).file == str(files / "JU04 renamed.ang") and q.file(a.id).display_name == "Tension A1"
