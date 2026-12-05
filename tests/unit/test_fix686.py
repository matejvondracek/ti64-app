"""Phase 6.8 fix 5+6: running in the Sandboxie box without MATLAB (detection, no engine start, test guard), test data
found in the read-only data folder, export folders that do not exist / cannot be written, and the screenshot scripts'
folder guard."""
from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path

import pytest

from tests.conftest import sample_params
from ti64app import service

REPO = Path(__file__).resolve().parents[2]
MID = "JU02_c300"


# ---- item 3: MATLAB unusable -> unavailable, never started --------------------------------------------------------------
def test_no_matlab_env_makes_backend_unavailable(monkeypatch):
    from ti64app.backends import backend_status
    from ti64app.backends import matlab_backend as mb

    monkeypatch.setenv("TI64_NO_MATLAB", "1")
    reason = backend_status()["matlab"]
    assert "not available" in reason and "pymtex" in reason
    assert not mb.MatlabBackend().is_available()


def test_sandboxie_detected_without_starting_matlab(project, crop300_ju02, monkeypatch):
    from ti64app.backends import matlab_backend as mb
    from ti64app.backends.base import BackendUnavailable

    monkeypatch.delenv("TI64_NO_MATLAB", raising=False)
    monkeypatch.setattr(mb, "in_sandboxie", lambda: True)
    be = mb.MatlabBackend()
    assert "Sandboxie" in be.unavailable_reason() and "5201" in be.unavailable_reason()
    service.run(project, "sample.set", sample_params(crop300_ju02))
    with pytest.raises(BackendUnavailable, match="Sandboxie"):      # refused before the engine (guard not reached)
        service.run(project, "ebsd.load", {"map_id": MID}, backend="matlab")


def test_in_sandboxie_matches_the_loaded_dll():
    import ctypes

    from ti64app.backends.matlab_backend import in_sandboxie

    loaded = bool(ctypes.windll.kernel32.GetModuleHandleW("SbieDll.dll")) if os.name == "nt" else False
    assert in_sandboxie() is loaded


def test_matlab_only_step_offers_pymtex(project, crop300_ju02, monkeypatch):
    """A step on the matlab backend without MATLAB: a plain message that names pymtex and where to switch."""
    from ti64app.backends.base import BackendUnavailable
    from ti64app.gui.state import plain_error

    monkeypatch.setenv("TI64_NO_MATLAB", "1")
    service.run(project, "sample.set", sample_params(crop300_ju02))
    with pytest.raises(BackendUnavailable) as ei:
        service.run(project, "ebsd.load", {"map_id": MID}, backend="matlab")
    msg = plain_error(ei.value)
    assert "pymtex" in msg and "Settings" in msg and "Analysis backend" in msg


# ---- item 4: the test guard ---------------------------------------------------------------------------------------------
def test_unmarked_test_cannot_start_the_engine():
    """This test is not marked matlab: reaching MatlabBackend.engine() fails it with a clear message (pytest's Failed
    is not an Exception, so no `except Exception` in the app can swallow it)."""
    from _pytest.outcomes import Failed

    from ti64app.backends.matlab_backend import MatlabBackend

    with pytest.raises(Failed, match="not marked matlab"):
        MatlabBackend().engine()


@pytest.mark.matlab
def test_marked_test_is_skipped_in_the_box():
    """Runs only outside the box (it is skipped inside with the reason from conftest)."""
    from ti64app.backends.matlab_backend import in_sandboxie

    assert not in_sandboxie()


def test_runner_skips_matlab_group_in_the_box(monkeypatch):
    sys.path.insert(0, str(REPO / "scripts"))
    import run_tests

    monkeypatch.setenv("TI64_NO_MATLAB", "1")
    assert run_tests._matlab_blocked()
    monkeypatch.delenv("TI64_NO_MATLAB")
    from ti64app.backends.matlab_backend import in_sandboxie

    assert bool(run_tests._matlab_blocked()) is in_sandboxie()


# ---- item 5: data helper ------------------------------------------------------------------------------------------------
def test_find_data_uses_equivalents_and_names_missing_files(tmp_path, monkeypatch):
    import tests.conftest as cf

    (tmp_path / "JU09" / "EBSD").mkdir(parents=True)
    (tmp_path / "JU09" / "EBSD" / "MVH1_JU09_Area 1_Rescan.ang").write_text("x", encoding="utf-8")
    monkeypatch.setenv("TI64_DATA_DIR", str(tmp_path))
    cf._listing.cache_clear()
    try:
        assert cf.find_data("JU09", "EBSD/JU09_area1.ang", "EBSD/*Area 1_Rescan.ang").name == \
            "MVH1_JU09_Area 1_Rescan.ang"
        assert cf.data_files("JU09", "ebsd/*.ANG")                         # case ignored
        with pytest.raises(pytest.skip.Exception, match=r"missing data: JU09/EBSD/JU09_area2\.ang"):
            cf.find_data("JU09", "EBSD/JU09_area2.ang")
        with pytest.raises(pytest.skip.Exception, match="folder JU08/SE_BSE"):
            cf.sample_folder("JU08", "SE_BSE")
    finally:
        cf._listing.cache_clear()


def test_numba_cache_is_outside_site_packages():
    import ti64app  # noqa: F401

    d = os.environ["NUMBA_CACHE_DIR"]
    assert "site-packages" not in d.lower()


# ---- item 8: export folders ---------------------------------------------------------------------------------------------
def test_folder_problem(tmp_path, monkeypatch):
    from ti64app import exportdefaults as ed

    assert ed.folder_problem(tmp_path) == ""
    assert "does not exist" in ed.folder_problem(tmp_path / "nope")
    assert not (tmp_path / "nope").exists()                                 # the dialog only checks
    assert ed.folder_problem(tmp_path / "new", create=True) == "" and (tmp_path / "new").is_dir()
    blocker = tmp_path / "a_file"
    blocker.write_text("x", encoding="utf-8")
    assert "cannot be created" in ed.folder_problem(blocker / "sub", create=True)

    def deny(*_a, **_k):
        raise PermissionError(13, "Access is denied")
    monkeypatch.setattr(os, "open", deny)
    assert "cannot be written" in ed.folder_problem(tmp_path)
    assert list(tmp_path.glob(".ti64_write_test_*")) == []


@pytest.fixture
def loaded(project, crop300_ju02):
    service.run(project, "sample.set", sample_params(crop300_ju02))
    service.apply(project, "ebsd.load", {"map_id": MID})
    return project


def test_export_to_unusable_folder_writes_nothing(loaded, tmp_path):
    from ti64app import exportlog
    from ti64app.exportdefaults import ExportFolderUnusable

    blocker = tmp_path / "a_file"
    blocker.write_text("x", encoding="utf-8")
    n_before = len(exportlog.load(loaded.root))
    with pytest.raises(ExportFolderUnusable) as ei:
        service.export(loaded, "export.map", {"map_id": MID, "layer": {"kind": "phase"}}, target=blocker / "s" / "m.png")
    assert str(loaded.root / "exports") in str(ei.value) and "Nothing was written" in str(ei.value)
    assert len(exportlog.load(loaded.root)) == n_before


def test_export_copy_is_whole_or_nothing(loaded, tmp_path, monkeypatch):
    t = tmp_path / "out" / "m.png"

    real = os.replace

    def broken(src, dst):                    # only the final rename of the copy fails (the project's own writes work)
        if str(src).endswith(".part"):
            raise OSError(28, "No space left on device")
        return real(src, dst)
    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(OSError, match="nothing was written"):
        service.export(loaded, "export.map", {"map_id": MID, "layer": {"kind": "phase"}}, target=t)
    assert not t.exists() and list(t.parent.glob("*.part")) == []


def test_mcp_export_with_missing_pictures_folder_offers_project_folder(loaded, tmp_path, monkeypatch):
    from ti64app import mcp_server as m

    blocker = tmp_path / "pictures_is_a_file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("TI64_PICTURES_DIR", str(blocker / "Pictures"))
    monkeypatch.setattr(m, "_project", lambda n, create=False: loaded)
    with pytest.raises(ValueError, match="project's exports folder") as ei:
        m.export_map(project="x", map_id=MID)
    assert str(loaded.root / "exports") in str(ei.value)
    out = m.export_map(project="x", map_id=MID, file=str(loaded.root / "exports") + "\\")
    assert Path(out["file"]).is_file() and Path(out["file"]).parent == loaded.root / "exports"


# ---- item 7: screenshot scripts never empty folders outside the repo / temp -------------------------------------------
def test_screenshot_scripts_refuse_foreign_folders(tmp_path):
    sys.path.insert(0, str(REPO / "scripts"))
    from gui_screenshots import safe_work_folder

    assert safe_work_folder(REPO / "projects" / "_x") == (REPO / "projects" / "_x").resolve()
    assert safe_work_folder(tmp_path / "w") == (tmp_path / "w").resolve()
    for bad in (REPO, REPO / "data" / "test", REPO / "tests", Path("G:/SEM_data/JU04"), Path.home() / "Documents"):
        with pytest.raises(SystemExit, match="refusing to empty"):
            safe_work_folder(bad)


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_export_dialog_names_unusable_folder(loaded, tmp_path, monkeypatch):
    """The Export dialog shows the folder problem with 'Use the project's exports folder' (simulated user)."""
    from nicegui.testing.user_simulation import user_simulation

    from tests.unit.test_gui_pages import MAIN
    from ti64app import exportlog
    from ti64app.gui import app as gui
    from ti64app.gui import dialogs

    blocker = tmp_path / "pictures_is_a_file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("TI64_PICTURES_DIR", str(blocker / "Pictures"))
    monkeypatch.setenv("TI64_PROJECTS_DIR", str(loaded.root.parent))
    gui.STATE["project"] = None
    dialogs.MOCK = []
    try:
        async with user_simulation(main_file=MAIN) as user:
            sys.modules["ti64app.gui.app"].STATE["project"] = loaded.name
            await user.open("/ebsd")
            await user.should_see(marker="map_viewer", retries=200)
            user.find(marker="export_btn").click()
            await user.should_see(marker="export_dialog")
            await user.should_see("Cannot save here")
            user.find(marker="exp_use_project_folder").click()
            await user.should_not_see("Cannot save here")
            user.find(marker="run_export").click()
            for _ in range(600):                   # ('Exported' alone also matches the dialog's 'Exported extent')
                if exportlog.load(loaded.root):
                    break
                await asyncio.sleep(0.1)
    finally:
        gui.STATE["project"] = None
        dialogs.MOCK = None
    e = exportlog.load(loaded.root)[-1]
    assert Path(e.file).parent == loaded.root / "exports" and Path(e.file).is_file()


def test_gui_css_is_never_stat_as_a_file():
    """ui.add_css(text) stats the CSS text as a file name, which crashes the process inside Sandboxie (access
    violation in its file hook): the GUI adds CSS only through theme.add_style (ui.add_css stays as its fallback)."""
    gui = REPO / "python" / "ti64app" / "gui"
    calls = {f.name: f.read_text(encoding="utf-8").count("ui.add_css(") for f in gui.glob("*.py")}
    assert {k: v for k, v in calls.items() if v} == {"theme.py": 1}
