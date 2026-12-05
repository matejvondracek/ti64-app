"""Screenshots of phase 6.8 fix 5 (Playwright, --browser mode, Windows dialogs mocked). ONE browser, closed at the end.

A throwaway project fix685 (pymtex): the JU02 1000x1000 crop loaded + reconstructed (no annotations), the JU02 300 crop
with annotations, and the RI02 300 crop with a reconstruction recorded as computed by MATLAB while MATLAB is turned
off (TI64_MATLAB_OFF). A stand-in 'claude' (a .bat printing a long answer) fills the Claude panel's terminal.
Shows: export Include options that follow the map + scale bar option, size estimate from compressed samples, real
size after the export, annotations offered only when present, prior-beta GB overlay off by default, the
'MATLAB not available' message with 'Reconstruct with pymtex', the map refitted when the Claude panel opens / closes,
and every panel / dialog in the dark theme (accent, spin arrows, scrollbars, 'Delete all steps…').

Usage:  python scripts/gui_screenshots_fix685.py [--out projects/_gui_screenshots/fix685] [--port 8118] [--reuse]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gui_screenshots import REPO, Run, empty_folder, inp, mark, safe_work_folder, wait_idle  # noqa: E402

CROPS = REPO / "data" / "test" / "crops"
C1000 = next(CROPS.glob("*JU02*_crop1000.ang"))
C300 = next(CROPS.glob("*JU02*_crop300.ang"))
C300B = next(CROPS.glob("*RI02*_crop300.ang"))
MID, MID2, MID3 = "JU02_c1000", "JU02_c300", "RI02_c300"
SHOWN = {MID: "JU02_microstructure", MID2: "JU02_annotated", MID3: "RI02_matlab_recon"}
FAKE_CLAUDE = r"""@echo off
if "%~1"=="--version" goto ver
if "%~1"=="auth" goto auth
for /L %%i in (1,1,150) do echo  Line %%i of a long answer in the Claude panel (stand-in for Claude Code in the screenshots).
pause >nul
goto :eof
:ver
echo 2.1.0 (Claude Code)
goto :eof
:auth
echo {"loggedIn": true, "authMethod": "claude.ai", "subscriptionType": "pro"}
"""


def prepare(work: Path) -> None:
    env_backup = dict(os.environ)
    os.environ["TI64_PROJECTS_DIR"] = str(work / "projects")
    os.environ["TI64_PREFS"] = str(work / "prefs" / "preferences.json")
    sys.path.insert(0, str(REPO / "python"))
    from ti64app import service
    from ti64app.annotations import Annotation, save_map_annotations
    from ti64app.project import Project
    from ti64app.recipe import RecipeStep
    from ti64app.sample import SampleInfo

    t = time.time()
    p = Project.create("fix685", base=work / "projects")
    p.save_sample_info(SampleInfo(id="JU02"))
    for mid, f in ((MID, C1000), (MID2, C300), (MID3, C300B)):
        service.run(p, "sample.set", {"map_id": mid, "specimen_id": "JU02", "map_file": str(f),
                                      "input_state": "oim_cleaned", "build_direction": {"angle_deg": 270.0}})
        p.update_file(mid, indexing="hough", indexing_asked=True, display_name=SHOWN[mid])
        service.run(p, "ebsd.load", {"map_id": mid})
    service.run(p, "recon.run", {"map_id": MID, "params": {"orMode": "burgers"}})
    service.run(p, "texture.run", {"map_id": MID})
    save_map_annotations(p, MID2, [Annotation(map_id=MID2, type="text", xy=[(10.0, 12.0)], text="crack tip"),
                                   Annotation(map_id=MID2, type="arrow", xy=[(30.0, 30.0), (15.0, 15.0)])])
    r = p.recipe()                                  # a reconstruction recorded as MATLAB's (MATLAB off in this run)
    r.steps.append(RecipeStep(op="recon.run", backend="matlab", params={"map_id": MID3}))
    p.save_recipe(r)
    (work / "exports").mkdir(exist_ok=True)
    gs = p.gui_state()
    gs.update(selected_file=MID, mtab={MID: "alpha"}, export_folder=str(work / "exports"))
    p.save_gui_state(gs)
    service.release_project(p)
    (work / "claude.bat").write_text(FAKE_CLAUDE, encoding="ascii")
    print(f"  prepared in {time.time() - t:.0f} s")
    os.environ.clear()
    os.environ.update(env_backup)


def flow(r: Run, page, base: str, work: Path) -> None:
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

    def open_ebsd(mid: str, wait_ms: int = 2500, viewer: bool = True):
        page.goto(base + "/files")
        wait_idle(page, 1000)
        page.get_by_text(SHOWN[mid], exact=True).first.click()
        wait_idle(page, 800)
        mark(page, "open_tool").click()
        if viewer:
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

    def export_open():
        mark(page, "export_btn").click()
        mark(page, "export_dialog").wait_for()
        page.wait_for_timeout(2000)

    r.step("open project", lambda: open_project("fix685"))

    # ---- items 7 + 9: Include follows the map, scale bar option, size from compressed samples, real size -------
    def export_include():
        open_ebsd(MID, 4000)
        export_open()
        mark(page, "exp_include").scroll_into_view_if_needed()
        r.shot("export_no_overlays_no_annotations_scale_bar_ticked_size_from_samples")
        mark(page, "exp_scale_bar").click()
        page.wait_for_timeout(700)
        r.shot("export_scale_bar_unticked_name_without_scale")
        mark(page, "exp_scale_bar").click()
        page.wait_for_timeout(500)
        mark(page, "exp_mode").click()
        page.locator(".q-menu .q-item", has_text="8×").first.click()
        page.wait_for_timeout(1500)
        r.shot("export_8x_size_estimate_from_samples")
        mark(page, "run_export").click()
        page.wait_for_timeout(2500)
        wait_idle(page, 2000)
        r.shot("export_done_real_file_size_in_notification")
    r.step("export include + size", export_include)

    def export_annotated():
        open_ebsd(MID2, 3000)
        export_open()
        mark(page, "exp_include").scroll_into_view_if_needed()
        r.shot("export_map_with_annotations_offered_and_ticked")
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
    r.step("export annotated map", export_annotated)

    # ---- fix 6.8.5+6 item 8: a folder that does not exist / cannot be written ---------------------------------------
    def folder_problem_shots(prefix: str):
        """Save as in a folder under a FILE (cannot be created): the warning under Save as, then 'Use the project's
        exports folder' clears it."""
        dest = inp(page, "exp_dest")
        dest.fill(str(work / "not_a_folder" / "sub" / "map.png"))
        dest.blur()
        page.wait_for_timeout(800)
        mark(page, "exp_folder_problem").wait_for()
        mark(page, "exp_folder_problem").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        r.shot(f"{prefix}export_folder_cannot_be_used_warning")
        mark(page, "exp_use_project_folder").click()
        page.wait_for_timeout(800)
        if mark(page, "exp_folder_problem").is_visible():
            raise AssertionError("the folder warning stays after 'Use the project's exports folder'")
        mark(page, "exp_dest").scroll_into_view_if_needed()
        r.shot(f"{prefix}export_folder_project_exports_used")

    def export_folder():
        open_ebsd(MID2, 3000)
        export_open()
        folder_problem_shots("")
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
    r.step("export folder unusable", export_folder)

    # ---- item 14: prior-beta GB overlay off by default -----------------------------------------------------------
    def beta_tab():
        open_ebsd(MID, 3000)
        mark(page, "mtab_beta").click()
        wait_idle(page, 3000)
        page.wait_for_timeout(3000)
        r.shot("prior_beta_tab_no_gb_overlay_by_default")
        mark(page, "viewer_overlays").click()
        page.wait_for_timeout(800)
        r.shot("prior_beta_overlay_menu_nothing_ticked")
        page.keyboard.press("Escape")
        page.wait_for_timeout(400)
    r.step("prior beta overlay default", beta_tab)

    # ---- item 16: refit when the Claude panel opens / closes -------------------------------------------------------
    def claude_refit():
        mark(page, "mtab_alpha").click()
        wait_idle(page, 2500)
        page.wait_for_timeout(1500)
        r.shot("map_before_claude_panel")
        mark(page, "claude_btn").click()
        page.wait_for_timeout(4000)
        r.shot("claude_panel_open_map_refitted_to_new_width")
        mark(page, "claude_close").click()
        page.wait_for_timeout(2000)
        r.shot("claude_panel_closed_map_refitted_back")
    r.step("claude panel refit", claude_refit)

    # ---- item 13: MATLAB reconstruction while MATLAB is not available ---------------------------------------------
    def matlab_recon():
        open_ebsd(MID3, 2500)
        mark(page, "mtab_beta").click()
        page.wait_for_timeout(4000)
        wait_idle(page, 2000)
        r.shot("matlab_recon_engine_unavailable_message_reconstruct_with_pymtex")
    r.step("matlab reconstruction message", matlab_recon)

    # ---- item 15: dark theme, every panel / dialog -----------------------------------------------------------------
    def dark():
        open_ebsd(MID, 3000)
        settings_open()
        mark(page, "settings_theme").get_by_text("Dark", exact=True).click()
        page.wait_for_timeout(1200)
        r.shot("dark_settings_dialog_top_scrollbar")
        mark(page, "settings_ipf").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        r.shot("dark_settings_dialog_ipf_style")
        mark(page, "settings_scale_bar").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        r.shot("dark_settings_dialog_scale_bar_number_fields")
        page.keyboard.press("Escape")
        page.wait_for_timeout(1000)
        r.shot("dark_ebsd_tab_compare_to_original_accent_history_delete_all")
        section("recon", "run_recon")
        page.locator('[data-testid="sec_recon"] input[type=number]').first.hover()
        page.wait_for_timeout(500)
        r.shot("dark_reconstruction_section_number_spin_arrows")
        export_open()
        r.shot("dark_export_dialog_top")
        folder_problem_shots("dark_")
        mark(page, "exp_mode").click()
        page.locator(".q-menu .q-item", has_text="size in pixels").first.click()
        page.wait_for_timeout(800)
        inp(page, "exp_px_w").hover()
        page.wait_for_timeout(400)
        r.shot("dark_export_dialog_pixel_fields_spin_arrows")
        mark(page, "run_export").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        r.shot("dark_export_dialog_scrolled_scrollbar")
        mark(page, "exp_cancel").click()
        page.wait_for_timeout(600)
        mark(page, "delete_all_steps").click()
        page.wait_for_timeout(1000)
        r.shot("dark_delete_all_steps_dialog")
        page.keyboard.press("Escape")
        page.wait_for_timeout(600)
        mark(page, "rtab_pf").click()
        wait_idle(page, 3000)
        page.wait_for_timeout(2500)
        r.shot("dark_pole_figures_tab")
        if mark(page, "export_pf").count():
            mark(page, "export_pf").click()
            mark(page, "result_export_dialog").wait_for()
            page.wait_for_timeout(800)
            r.shot("dark_figure_export_dialog")
            page.keyboard.press("Escape")
            page.wait_for_timeout(500)
        mark(page, "rtab_results").click()
        wait_idle(page, 2000)
        r.shot("dark_results_tab")
        mark(page, "mtab_beta").click()            # the alpha tab has no grains here: Overlays is disabled there
        wait_idle(page, 2000)
        mark(page, "viewer_overlays").click()
        page.wait_for_timeout(700)
        r.shot("dark_overlay_menu")
        page.keyboard.press("Escape")
        page.wait_for_timeout(400)
        mark(page, "claude_btn").click()
        page.wait_for_timeout(7000)
        r.shot("dark_claude_panel_terminal_scrollbar")
        mark(page, "claude_close").click()
        page.wait_for_timeout(800)
        mark(page, "feedback_btn").click()
        page.wait_for_timeout(1000)
        r.shot("dark_feedback_dialog")
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
        page.goto(base + "/files")
        wait_idle(page, 1500)
        page.get_by_text(SHOWN[MID], exact=True).first.click()
        page.wait_for_timeout(800)
        r.shot("dark_files_tab_map_sheet")
        mark(page, "new_sample").click()
        page.wait_for_timeout(800)
        r.shot("dark_new_sample_dialog")
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
        mark(page, "remove_file").click()
        page.wait_for_timeout(800)
        r.shot("dark_remove_file_dialog")
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
        for tab in ("view", "crack", "stitch"):
            page.goto(base + f"/{tab}")
            wait_idle(page, 1500)
            page.wait_for_timeout(1000)
            r.shot(f"dark_{tab}_tab")
        mark(page, "project_menu").click()
        page.wait_for_timeout(600)
        r.shot("dark_project_menu")
        page.keyboard.press("Escape")
        settings_open()
        mark(page, "settings_theme").get_by_text("System (Windows)", exact=True).click()
        page.wait_for_timeout(600)
        page.keyboard.press("Escape")
    r.step("dark theme", dark)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(REPO / "projects" / "_gui_screenshots" / "fix685"))
    ap.add_argument("--work", default=str(REPO / "projects" / "_gui_demo_fix685"))
    ap.add_argument("--port", type=int, default=8118)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--reuse", action="store_true")
    a = ap.parse_args()
    out, work = empty_folder(a.out), safe_work_folder(a.work)
    if not (a.reuse and (work / "projects" / "fix685").is_dir()):
        empty_folder(work)
        prepare(work)
    for f in (work / "exports").glob("*"):
        f.unlink()
    (work / "not_a_folder").write_text("a file where the export folder would be", encoding="utf-8")
    mock = work / "dialogs.json"
    mock.write_text('{"queue": []}', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST")}
    env.update(PYTHONPATH=str(REPO / "python"), TI64_MOCK_DIALOGS=str(mock),
               TI64_PROJECTS_DIR=str(work / "projects"), TI64_PREFS=str(work / "prefs" / "preferences.json"),
               TI64_CRASH_DIR=str(work / "crashes"), CLAUDE_CONFIG_DIR=str(work / "claude_cfg"),
               TI64_CLAUDE_EXE=str(work / "claude.bat"), TI64_MATLAB_OFF="1",
               TI64_PICTURES_DIR=str(work / "pictures"))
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
                flow(r, page, base, work)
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
