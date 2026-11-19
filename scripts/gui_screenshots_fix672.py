"""Screenshots of phase 6.7 fix 2 on real maps (Playwright, --browser mode, Windows dialogs mocked).

Project fix672_demo (pymtex): JU04_area1 (raw APEX, hex grid with short rows, map axes approximate L / S / T) at its
real place; JU02 crop1000; JU04_area2 / JU04_area3 linked at an old folder that is then deleted (missing, as in report
1925; JU04_area2 has a map sheet and a loaded map in the recipe). Project fix672_matlab (MATLAB backend): JU02 crop1000
with a prior-beta reconstruction by MATLAB (report 1922: IPF key on the prior-beta map).

Screens: replay this map / whole project with a missing map (Relocate / Skip) | remove a missing file (steps stale or
deleted) + Undo | Find missing in the data folders (JU04 maps found in data/JU04/EBSD) + relink | export dialog with
'crop jagged hex edges' and its edge previews + exported PNGs (projects/_screens_fix672/exports) | scale bar styles on
the map, the Legend layout menu, Settings > Scale bar | Settings: MATLAB software OpenGL | Rename project | MATLAB IPF
key on the prior-beta map.

Usage:  python scripts/gui_screenshots_fix672.py [--out projects/_screens_fix672] [--port 8109] [--headed] [--reuse]
                                                 [--only word ...]
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gui_screenshots import REPO, Run, choose, inp, mark, wait_idle  # noqa: E402

JU04 = REPO / "data" / "JU04" / "EBSD"
CROP = next(iter(sorted((REPO / "data" / "test" / "crops").glob("*JU02*_crop1000.ang"))), None)


def prepare(work: Path) -> None:
    env_backup = dict(os.environ)
    os.environ["TI64_PROJECTS_DIR"] = str(work / "projects")
    os.environ["TI64_PREFS"] = str(work / "prefs" / "preferences.json")
    sys.path.insert(0, str(REPO / "python"))
    from ti64app import service
    from ti64app.project import Project
    from ti64app.sample import MapAxes, SampleInfo

    t = time.time()
    p = Project.create("fix672_demo", base=work / "projects")
    p.save_sample_info(SampleInfo(id="JU04"))
    service.run(p, "sample.set", {"map_id": "JU04_area1", "specimen_id": "JU04",
                                  "map_file": str(JU04 / "JU04_area1.ang"), "input_state": "raw"})
    p.update_file("JU04_area1", input_state="raw", indexing="hough", indexing_asked=True,
                  axes=MapAxes(mode="approximate", x_label="L", y_label="S", z_label="T", build_axis="y"))
    service.run(p, "ebsd.load", {"map_id": "JU04_area1"})
    service.run(p, "sample.set", {"map_id": "JU02_c1000", "map_file": str(CROP), "input_state": "oim_cleaned"})
    p.update_file("JU02_c1000", indexing="spherical", indexing_asked=True)
    service.run(p, "ebsd.load", {"map_id": "JU02_c1000"})
    service.run(p, "grains.calc", {"map_id": "JU02_c1000"})
    old = work / "data_old" / "JU04"                       # the folder the JU04 maps were moved out of
    old.mkdir(parents=True)
    for a in ("area2", "area3"):
        shutil.copy2(JU04 / f"JU04_{a}.ang", old / f"JU04_{a}.ang")
    service.run(p, "sample.set", {"map_id": "JU04_area2", "specimen_id": "JU04",
                                  "map_file": str(old / "JU04_area2.ang"), "input_state": "raw"})
    p.update_file("JU04_area2", indexing="hough", indexing_asked=True)
    service.run(p, "ebsd.load", {"map_id": "JU04_area2"})
    m3 = p.add_files([old / "JU04_area3.ang"], "JU04")[0]
    p.update_file(m3.id, indexing="hough", indexing_asked=True)
    service.release_project(p)
    shutil.rmtree(work / "data_old")                       # moved away: both files are missing now
    # the old folder sits next to the repo's data folder in a real project; here the data folders are found from
    # JU04_area1 (data/JU04/EBSD -> data/JU04), which contains the moved maps
    q = Project.create("fix672_matlab", base=work / "projects", backend="matlab")
    service.run(q, "sample.set", {"map_id": "JU02_c1000", "map_file": str(CROP), "input_state": "oim_cleaned",
                                  "build_direction": {"angle_deg": 270.0}})
    service.run(q, "ebsd.load", {"map_id": "JU02_c1000"}, backend="matlab")
    service.run(q, "grains.calc", {"map_id": "JU02_c1000"}, backend="matlab")
    service.run(q, "recon.run", {"map_id": "JU02_c1000"}, backend="matlab")
    service.release_project(q)
    print(f"  prepared in {time.time() - t:.0f} s")
    os.environ.clear()
    os.environ.update(env_backup)


def flow(r: Run, page, base: str, out: Path, only: set[str] | None = None, demo: str = "fix672_demo") -> None:
    step_ = r.step
    r.step = lambda name, fn: step_(name, fn) if (not only or name.startswith("open")
                                                    or any(o.lower() in name.lower() for o in only)) else None

    def open_project(name: str):
        page.goto(base + "/")
        wait_idle(page, 800)
        if not mark(page, "home_open").is_visible():          # a project is open: close it first
            mark(page, "project_menu").click()
            mark(page, "close_project").click()
            wait_idle(page, 1200)
        mark(page, "home_open").click()
        page.locator(".q-menu .q-item", has_text=name).first.click()
        wait_idle(page, 1500)

    def files_sel(name: str):
        page.goto(base + "/files")
        wait_idle(page, 1000)
        page.get_by_text(name, exact=True).first.click()
        wait_idle(page, 800)
        page.wait_for_timeout(1500)

    def open_ebsd(name: str, wait_ms: int = 2500):
        files_sel(name)
        mark(page, "open_tool").click()
        mark(page, "map_viewer").wait_for(timeout=900_000)
        wait_idle(page, 2000)
        page.wait_for_timeout(wait_ms)

    r.step("open demo project", lambda: open_project(demo))

    # ---- item 3: replay this map / whole project, missing map -> Relocate / Skip ----------------------------------
    def replay():
        open_ebsd("EBM_Ti64_JU02_C_Area 3_OIM Map 1_Rescan_Rescan_cleaned_crop1000.ang")
        page.get_by_text("Replay and recipe files", exact=True).first.click()
        page.wait_for_timeout(800)
        mark(page, "replay_scope").scroll_into_view_if_needed()
        r.shot("history_replay_scope_this_map_default")
        mark(page, "replay").click()
        mark(page, "replay_result").wait_for(timeout=600_000)
        wait_idle(page, 1000)
        mark(page, "replay_result").scroll_into_view_if_needed()
        r.shot("replay_this_map_only_JU02_no_JU04_needed")
        mark(page, "replay_scope").get_by_text("whole project").click()
        mark(page, "replay").click()
        mark(page, "replay_missing").wait_for()
        page.wait_for_timeout(600)
        r.shot("replay_whole_project_missing_map_relocate_or_skip")
        mark(page, "rm_go").click()
        page.wait_for_timeout(1500)
        mark(page, "replay_skipped").wait_for(timeout=900_000)
        wait_idle(page, 1000)
        mark(page, "replay_skipped").scroll_into_view_if_needed()
        r.shot("replay_whole_project_rest_replayed_missing_skipped")
    r.step("replay scope and missing maps", replay)

    # ---- item 1: remove a missing file (its steps stale or deleted), undo ------------------------------------------
    def remove_missing():
        page.goto(base + "/files")
        wait_idle(page, 1200)
        r.shot("files_two_missing_JU04_maps")
        mark(page, "file_JU04_area2").click(button="right")
        page.wait_for_timeout(600)
        r.shot("files_right_click_remove_from_project")
        mark(page, "remove_JU04_area2").click()
        mark(page, "remove_dialog").wait_for()
        page.wait_for_timeout(500)
        r.shot("remove_missing_file_dialog_steps_stale_or_delete")
        mark(page, "confirm_ok").click()
        mark(page, "undo_bar").wait_for()
        page.wait_for_timeout(800)
        r.shot("removed_missing_file_undo_bar")
        mark(page, "undo_remove").click()
        page.wait_for_timeout(1200)
        mark(page, "file_JU04_area2").wait_for()
        r.shot("undo_brings_the_file_back")
    r.step("remove a missing file", remove_missing)

    # ---- item 2: find missing in the data folders, relink with one click ---------------------------------------------
    def find_missing():
        page.goto(base + "/files")
        wait_idle(page, 1000)
        mark(page, "relocate_all").click()
        mark(page, "relocate_dialog").wait_for(timeout=120_000)
        wait_idle(page, 800)
        r.shot("find_missing_proposed_paths_data_JU04_EBSD")
        mark(page, "reloc_go").click()
        page.wait_for_timeout(1500)
        wait_idle(page, 800)
        r.shot("relinked_all_results_kept")
    r.step("find missing and relink", find_missing)

    # ---- item 5: export dialog with crop jagged hex edges ----------------------------------------------------------
    def export_crop():
        open_ebsd("JU04_area1.ang", 3000)
        mark(page, "export_btn").click()
        mark(page, "export_dialog").wait_for()
        choose(page, "exp_mode", "2×")
        page.mouse.move(5, 600)                           # no hover tooltip over the previews
        page.wait_for_timeout(1200)
        r.shot("export_dialog_crop_hex_edges_on_2x_previews")
        mark(page, "exp_crop_hex").click()
        page.mouse.move(5, 600)
        page.wait_for_timeout(1200)
        r.shot("export_dialog_crop_off_jagged_edges_kept")
        mark(page, "exp_crop_hex").click()
        choose(page, "exp_mode", "8×")
        page.mouse.move(5, 600)
        page.wait_for_timeout(1500)
        r.shot("export_dialog_crop_on_8x_hexagons_previews")
        choose(page, "exp_mode", "2×")
        target = out / "exports" / "JU04_area1_ipf_2x_cropped.png"
        target.parent.mkdir(parents=True, exist_ok=True)
        inp(page, "exp_dest").fill(str(target))
        mark(page, "run_export").click()
        page.get_by_text("Exported JU04_area1_ipf_2x_cropped.png").first.wait_for(timeout=300_000)
        page.wait_for_timeout(800)
    r.step("export crop hex edges", export_crop)

    # ---- item 6: scale bar styles --------------------------------------------------------------------------------
    def scale_bars():
        if only:
            open_ebsd("JU04_area1.ang", 3000)
        mark(page, "legend_layout").click()
        mark(page, "legend_layout_body").wait_for()
        page.wait_for_timeout(600)
        r.shot("legend_layout_menu_scale_bar_style_length_size_opacity")
        for style, label in (("mtex", "MTEX simple"), ("mtex_axes", "MTEX with axes"), ("app", "App")):
            choose(page, "sb_style", label)
            page.wait_for_timeout(500)
            page.keyboard.press("Escape")
            page.wait_for_timeout(1500)
            r.shot(f"map_scale_bar_{style}")
            mark(page, "export_btn").click()
            mark(page, "export_dialog").wait_for()
            choose(page, "exp_mode", "width in mm at DPI")
            inp(page, "exp_wmm").fill("120")
            inp(page, "exp_dpi").fill("300")
            target = out / "exports" / f"JU04_area1_ipf_scale_bar_{style}.png"
            inp(page, "exp_dest").fill(str(target))
            mark(page, "run_export").click()
            page.get_by_text(f"Exported {target.name}").first.wait_for(timeout=300_000)
            page.wait_for_timeout(500)
            mark(page, "legend_layout").click()
            mark(page, "legend_layout_body").wait_for()
            page.wait_for_timeout(400)
        inp(page, "sb_length").fill("20")
        page.wait_for_timeout(1500)
        page.keyboard.press("Escape")
        page.wait_for_timeout(1500)
        r.shot("map_scale_bar_typed_length_20um")
    r.step("scale bar styles", scale_bars)

    def settings():
        mark(page, "settings_gear").click()
        mark(page, "settings_scale_bar").scroll_into_view_if_needed()
        page.wait_for_timeout(700)
        r.shot("settings_scale_bar_default_app")
        mark(page, "set_sb_style").get_by_text("MTEX with axes", exact=False).click()
        page.wait_for_timeout(1000)
        r.shot("settings_scale_bar_default_mtex_axes_preview")
        mark(page, "set_sb_style").get_by_text("App (", exact=False).click()
        page.wait_for_timeout(500)
        mark(page, "settings_backend").scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        r.shot("settings_backend_matlab_software_opengl")
        page.keyboard.press("Escape")
    r.step("settings scale bar and Matlab engine", settings)

    # ---- item 7: rename project ------------------------------------------------------------------------------------
    def rename():
        page.goto(base + "/files")
        wait_idle(page, 1000)
        mark(page, "project_menu").click()
        page.wait_for_timeout(500)
        r.shot("project_menu_rename")
        mark(page, "rename_project").click()
        mark(page, "rename_dialog").wait_for()
        inp(page, "rename_name").fill("Article 1 (JU04 + JU02)")
        mark(page, "rename_folder").get_by_text("rename the folder too").click()
        page.wait_for_timeout(500)
        r.shot("rename_dialog_folder_too")
        mark(page, "rename_go").click()
        page.wait_for_timeout(2500)
        wait_idle(page, 1000)
        r.shot("renamed_project_title_and_files")
    r.step("rename project", rename)

    # ---- item 4: MATLAB IPF key on the prior-beta map -----------------------------------------------------------------
    def matlab_key():
        open_project("fix672_matlab")
        open_ebsd("EBM_Ti64_JU02_C_Area 3_OIM Map 1_Rescan_Rescan_cleaned_crop1000.ang", 4000)
        mark(page, "mtab_beta").click()
        page.wait_for_timeout(3000)
        wait_idle(page, 3000)
        for _ in range(3):                                 # report 1922: three clicks on the key button
            mark(page, "legend_btn_ipf_key").click()
            page.wait_for_timeout(1500)
        mark(page, "legend_ipf_key").wait_for(timeout=600_000)
        page.wait_for_function("() => { const i = document.querySelector('[data-testid=legend_ipf_key] img');"
                               " return i && i.complete && i.naturalWidth > 0; }", timeout=600_000)
        wait_idle(page, 1500)
        r.shot("matlab_prior_beta_ipf_key_drawn_no_crash")
    r.step("MATLAB IPF key on prior beta", matlab_key)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8109)
    ap.add_argument("--out", default=str(REPO / "projects" / "_screens_fix672"))
    ap.add_argument("--work", default=str(REPO / "projects" / "_gui_demo_fix672"))
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--reuse", action="store_true", help="keep the prepared projects of an earlier run")
    ap.add_argument("--only", nargs="*", help="run only the steps whose name contains one of these words")
    a = ap.parse_args()
    out, work = Path(a.out), Path(a.work)
    if out.exists() and not a.only:
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    if not (a.reuse and (work / "projects" / "fix672_matlab").is_dir()):
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
        prepare(work)
    mock = work / "dialogs.json"
    mock.write_text('{"queue": []}', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST")}
    env.update(PYTHONPATH=str(REPO / "python"), TI64_MOCK_DIALOGS=str(mock),
               TI64_PROJECTS_DIR=str(work / "projects"), TI64_PREFS=str(work / "prefs" / "preferences.json"),
               TI64_CRASH_DIR=str(work / "crashes"))
    log = open(work / "server.log", "w", encoding="utf-8")  # noqa: SIM115
    srv = subprocess.Popen([sys.executable, "-m", "ti64app.gui", "--browser", "--no-show", "--port", str(a.port)],
                           cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{a.port}"
    r = None
    try:
        for _ in range(120):
            try:
                urllib.request.urlopen(base, timeout=1)  # noqa: S310
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.5)
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            br = pw.chromium.launch(headless=not a.headed)
            page = br.new_page(viewport={"width": 1920, "height": 1032})
            page.set_default_timeout(60_000)
            r = Run(page, out, mock)
            demo = "fix672_demo" if (work / "projects" / "fix672_demo").is_dir() else "Article 1 (JU04 + JU02)"
            flow(r, page, base, out, set(a.only) if a.only else None, demo)
            br.close()
    finally:
        srv.terminate()
        try:
            srv.wait(10)
        except subprocess.TimeoutExpired:
            srv.kill()
        log.close()
    if r is None:
        return 1
    errs = [x for x in r.logs if "pageerror" in x]
    crashed = "died during" in (work / "server.log").read_text(encoding="utf-8", errors="replace")
    print(f"\n{r.n} screenshots in {out}; {len(r.failed)} failed steps; {len(errs)} page errors; "
          f"MATLAB crash: {crashed}")
    for f in r.failed:
        print("  FAILED", f)
    for x in r.logs:
        print("  ", x)
    return len(r.failed) + len(errs) + int(crashed)


if __name__ == "__main__":
    sys.exit(main())
