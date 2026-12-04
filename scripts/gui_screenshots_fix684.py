"""Screenshots of phase 6.8 fix 4 (Playwright, --browser mode, Windows dialogs mocked). ONE browser, closed at the end.

A throwaway project fix684 (pymtex): the JU02 1000x1000 crop (display name with Greek letters / accents to show the
safe file names) loaded, reconstructed, texture + KAM computed, a polyline 'scratch' drawn.
Shows: alpha IPF key default TSL, export dialog name parts / final name / Rebuild name / file exists -> rename,
result (figure) export names, scratch repair width profile + warning + suggested width, automatic update of the
dependent results, the 'out of date' bar when it is off, Settings App card (theme, auto update) and scale bar 'None',
dark theme (EBSD tab, Files tab, Settings, export dialog, Claude panel).

Usage:  python scripts/gui_screenshots_fix684.py [--out projects/_gui_screenshots/fix684] [--port 8117] [--reuse]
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
from gui_screenshots import REPO, Run, inp, mark, wait_idle  # noqa: E402

CROPS = REPO / "data" / "test" / "crops"
C1000 = next(CROPS.glob("*JU02*_crop1000.ang"))
MID = "JU02_c1000"
SHOWN = "JU02 β grains 50µm (Matěj)"
SCRATCH = [(30.0, 160.0), (95.0, 105.0), (175.0, 40.0)]       # um, a made-up scratch across the 1000 crop


def prepare(work: Path) -> None:
    env_backup = dict(os.environ)
    os.environ["TI64_PROJECTS_DIR"] = str(work / "projects")
    os.environ["TI64_PREFS"] = str(work / "prefs" / "preferences.json")
    sys.path.insert(0, str(REPO / "python"))
    from ti64app import service
    from ti64app.annotations import Annotation, save_map_annotations
    from ti64app.project import Project
    from ti64app.sample import SampleInfo

    t = time.time()
    p = Project.create("fix684", base=work / "projects")
    p.save_sample_info(SampleInfo(id="JU02"))
    service.run(p, "sample.set", {"map_id": MID, "specimen_id": "JU02", "map_file": str(C1000),
                                  "input_state": "oim_cleaned", "build_direction": {"angle_deg": 270.0}})
    p.update_file(MID, indexing="hough", indexing_asked=True, display_name=SHOWN)
    service.run(p, "ebsd.load", {"map_id": MID})
    service.run(p, "recon.run", {"map_id": MID, "params": {"orMode": "burgers"}})
    service.run(p, "texture.run", {"map_id": MID})
    service.run(p, "grains.calc", {"map_id": MID})
    service.run(p, "map.compute", {"map_id": MID, "kind": "kam"})
    save_map_annotations(p, MID, [Annotation(map_id=MID, type="polyline", xy=SCRATCH, text="scratch")])
    (work / "exports").mkdir(exist_ok=True)
    gs = p.gui_state()
    gs.update(selected_file=MID, mtab={MID: "alpha"},
              export_path={MID: {"path": str(work / "exports" / "x.png")}})
    p.save_gui_state(gs)
    service.release_project(p)
    print(f"  prepared in {time.time() - t:.0f} s")
    os.environ.clear()
    os.environ.update(env_backup)


def flow(r: Run, page, base: str) -> None:
    step0 = r.step

    def step(name, fn):                                  # a failed step must not leave its dialog open
        def run():
            for _ in range(3):
                if page.locator(".q-dialog").count():
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(400)
            fn()
        step0(name, run)
    r.step = step

    def open_project(name: str):
        page.goto(base + "/")
        wait_idle(page, 800)
        if not mark(page, "home_open").is_visible():
            mark(page, "project_menu").click()
            mark(page, "close_project").click()
            wait_idle(page, 1200)
        mark(page, "home_open").click()
        page.locator(".q-menu .q-item", has_text=name).first.click()
        wait_idle(page, 1500)

    def open_ebsd(wait_ms: int = 2500):
        page.goto(base + "/files")
        wait_idle(page, 1000)
        page.get_by_text(SHOWN, exact=True).first.click()
        wait_idle(page, 800)
        mark(page, "open_tool").click()
        mark(page, "map_viewer").wait_for(timeout=900_000)
        wait_idle(page, 2000)
        page.wait_for_timeout(wait_ms)

    def section(key: str, scroll_to: str | None = None):
        mark(page, f"sec_{key}").click()
        page.wait_for_timeout(800)
        mark(page, scroll_to or f"sec_{key}").scroll_into_view_if_needed()
        page.wait_for_timeout(400)

    def settings_open(scroll_to: str | None = None):
        mark(page, "settings_gear").click()
        mark(page, "settings_dialog").wait_for()
        page.wait_for_timeout(700)
        if scroll_to:
            mark(page, scroll_to).scroll_into_view_if_needed()
            page.wait_for_timeout(400)

    r.step("open project", lambda: open_project("fix684"))

    # ---- item 3: default IPF key ---------------------------------------------------------------------------------
    def ipf_key():
        open_ebsd(4000)
        section("ipf", "ipf_key_alpha")
        r.shot("ipf_section_alpha_default_tsl_key")
    r.step("ipf key", ipf_key)

    # ---- items 4, 7, 8: export dialog names --------------------------------------------------------------------
    def export_names():
        mark(page, "export_btn").click()
        mark(page, "export_dialog").wait_for()
        page.wait_for_timeout(1500)
        mark(page, "exp_name_parts").scroll_into_view_if_needed()
        r.shot("export_png_default_name_parts_final_name")
        mark(page, "exp_part_annotations").click()
        page.wait_for_timeout(600)
        r.shot("export_annotations_part_unticked_name_updates")
        inp(page, "exp_dest").fill(str(Path(inp(page, "exp_dest").input_value()).parent / "my figure α.png"))
        inp(page, "exp_dest").press("Tab")
        page.wait_for_timeout(800)
        r.shot("export_manual_name_rebuild_button_safe_final_name")
        mark(page, "exp_rebuild_name").click()
        page.wait_for_timeout(600)
        mark(page, "run_export").click()
        wait_idle(page, 3000)
        page.wait_for_timeout(1500)
        r.shot("export_done_notification")
        mark(page, "export_btn").click()
        mark(page, "export_dialog").wait_for()
        page.wait_for_timeout(1200)
        mark(page, "run_export").click()
        mark(page, "exp_exists").wait_for()
        page.wait_for_timeout(600)
        r.shot("export_file_exists_overwrite_or_rename_next_free")
        mark(page, "exp_exists_rename").click()
        wait_idle(page, 3000)
        page.wait_for_timeout(1500)
        r.shot("export_renamed_to_name_2")
    r.step("export names", export_names)

    # ---- item 7: figure export names ---------------------------------------------------------------------------
    def result_export():
        mark(page, "rtab_pf").click()
        wait_idle(page, 3000)
        page.wait_for_timeout(2500)
        mark(page, "export_pf").click()
        mark(page, "result_export_dialog").wait_for()
        page.wait_for_timeout(1000)
        r.shot("figure_export_pf_name_parts")
        page.keyboard.press("Escape")
        page.wait_for_timeout(600)
        mark(page, "mtab_alpha").click()
        wait_idle(page, 2500)
    r.step("result export", result_export)

    # ---- item 1: scratch width profile; item 2: automatic update ------------------------------------------------
    def scratch():
        section("scratch", "scratch_preview")
        inp(page, "scratch_width_um").fill("20")
        inp(page, "scratch_width_um").press("Tab")
        mark(page, "scratch_preview").click()
        wait_idle(page, 3000)
        page.wait_for_timeout(2500)
        mark(page, "scratch_profile").scroll_into_view_if_needed()
        page.wait_for_timeout(500)
        r.shot("scratch_preview_profile_suggested_width_warning")
        if mark(page, "scratch_use_width").count():
            mark(page, "scratch_use_width").click()
            page.wait_for_timeout(800)
            r.shot("scratch_suggested_width_used_warning_gone")
        mark(page, "run_scratch").click()
        page.wait_for_timeout(4000)
        r.shot("scratch_applied_dependent_results_updating")
        wait_idle(page, 3000, 900)
        page.wait_for_timeout(2000)
        r.shot("scratch_applied_updated_automatically_notification")
    r.step("scratch repair + automatic update", scratch)

    def deps_bar():
        settings_open("settings_app")
        mark(page, "settings_auto_update").click()
        page.wait_for_timeout(500)
        r.shot("settings_app_card_auto_update_off")
        page.keyboard.press("Escape")
        page.wait_for_timeout(800)
        section("scratch", "run_scratch")
        mark(page, "scratch_preview").click()
        wait_idle(page, 3000)
        mark(page, "run_scratch").click()
        wait_idle(page, 3000, 900)
        page.wait_for_timeout(2000)
        mark(page, "deps_bar").scroll_into_view_if_needed()
        r.shot("out_of_date_bar_with_update_button")
        mark(page, "deps_update").click()
        wait_idle(page, 3000, 900)
        page.wait_for_timeout(1500)
        r.shot("out_of_date_bar_after_update")
        settings_open("settings_app")
        mark(page, "settings_auto_update").click()
        page.keyboard.press("Escape")
        page.wait_for_timeout(600)
    r.step("out-of-date bar", deps_bar)

    # ---- item 6: scale bar 'None' ------------------------------------------------------------------------------
    def scale_bar():
        settings_open("settings_scale_bar")
        r.shot("settings_scale_bar_default_with_none_option")
        mark(page, "set_sb_style").get_by_text("None (no scale bar)").click()
        page.wait_for_timeout(700)
        r.shot("settings_scale_bar_none_selected")
        mark(page, "set_sb_style").get_by_text("App", exact=False).first.click()
        page.wait_for_timeout(500)
        page.keyboard.press("Escape")
        page.wait_for_timeout(600)
    r.step("scale bar none", scale_bar)

    # ---- item 5: dark theme ------------------------------------------------------------------------------------
    def dark():
        settings_open("settings_app")
        mark(page, "settings_theme").get_by_text("Dark", exact=True).click()
        page.wait_for_timeout(1200)
        r.shot("dark_settings_dialog_app_card")
        mark(page, "settings_ipf").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        r.shot("dark_settings_dialog_ipf_style")
        page.keyboard.press("Escape")
        page.wait_for_timeout(1000)
        r.shot("dark_ebsd_tab")
        section("recon", "run_recon")
        r.shot("dark_ebsd_tab_reconstruction_section")
        mark(page, "export_btn").click()
        mark(page, "export_dialog").wait_for()
        page.wait_for_timeout(1500)
        r.shot("dark_export_dialog")
        mark(page, "exp_cancel").click()
        page.wait_for_timeout(600)
        mark(page, "rtab_results").click()
        wait_idle(page, 2500)
        page.wait_for_timeout(1500)
        r.shot("dark_results_tab")
        mark(page, "claude_btn").click()
        page.wait_for_timeout(2000)
        r.shot("dark_claude_panel")
        mark(page, "claude_close").click()
        page.wait_for_timeout(600)
        page.goto(base + "/files")
        wait_idle(page, 1500)
        r.shot("dark_files_tab")
        page.goto(base + "/stitch")
        wait_idle(page, 1500)
        r.shot("dark_stitch_tab")
        settings_open("settings_app")
        mark(page, "settings_theme").get_by_text("Light", exact=True).click()
        page.wait_for_timeout(1000)
        r.shot("light_settings_dialog_app_card")
        mark(page, "settings_theme").get_by_text("System (Windows)", exact=True).click()
        page.wait_for_timeout(600)
        page.keyboard.press("Escape")
    r.step("dark theme", dark)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(REPO / "projects" / "_gui_screenshots" / "fix684"))
    ap.add_argument("--work", default=str(REPO / "projects" / "_gui_demo_fix684"))
    ap.add_argument("--port", type=int, default=8117)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--reuse", action="store_true")
    a = ap.parse_args()
    out, work = Path(a.out), Path(a.work)
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("*.png"):
        f.unlink()
    if not (a.reuse and (work / "projects" / "fix684").is_dir()):
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
        prepare(work)
    for f in (work / "exports").glob("*"):
        f.unlink()
    mock = work / "dialogs.json"
    mock.write_text('{"queue": []}', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST")}
    env.update(PYTHONPATH=str(REPO / "python"), TI64_MOCK_DIALOGS=str(mock),
               TI64_PROJECTS_DIR=str(work / "projects"), TI64_PREFS=str(work / "prefs" / "preferences.json"),
               TI64_CRASH_DIR=str(work / "crashes"), CLAUDE_CONFIG_DIR=str(work / "claude_cfg"),
               TI64_CLAUDE_EXE="none")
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
            try:
                page = br.new_page(viewport={"width": 1920, "height": 1032})
                page.set_default_timeout(90_000)
                r = Run(page, out, mock)
                flow(r, page, base)
            finally:
                br.close()                                   # one browser, always closed (memory rule)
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
    print(f"\n{r.n} screenshots in {out}; {len(r.failed)} failed steps; {len(errs)} page errors")
    print("exports:", sorted(f.name for f in (work / "exports").glob("*")))
    for f in r.failed:
        print("  FAILED", f)
    for x in r.logs:
        print("  ", x)
    return len(r.failed) + len(errs)


if __name__ == "__main__":
    sys.exit(main())
