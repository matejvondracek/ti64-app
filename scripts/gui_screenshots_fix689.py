"""Screenshots of phase 6.8 fix 9 (Playwright, --browser mode, Windows dialogs mocked). ONE browser, closed at the end.

A throwaway project fix689 (pymtex): the JU02 1000x1000 crop (OR check ~1 deg, reconstruction with the alpha merge,
ROIs) and JU04 Area 4 from the data folder, linked in place (OR check fails there). Shows:
  item 1  text / number / select fields and the feedback text area, unfocused / focused / invalid, light and dark:
          no orange box inside the fields any more
  item 2  OR box: short warning "OR refinement failed – Burgers kept" (JU04 Area 4), details folded; JU02 ~1 deg
  item 3  Results: 'unreconstructed α grains < … merged' and '… left' rows
  item 4  an ROI drawn past the map edge ends at the edge; selected ROI with handles; resized by a corner handle;
          x / y / width / height typed in 'Annotations and ROIs'; undo
  item 5  export dialog with the ROI 'ROI1' as region: the name has ROI once

Usage:  python scripts/gui_screenshots_fix689.py [--out projects/_gui_screenshots/fix689] [--port 8121] [--reuse]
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
MID, J4 = "JU02_c1000", "JU04_A4"
SHOWN = {MID: "JU02_microstructure", J4: "JU04_area4"}


def _ju04() -> Path:
    sys.path.insert(0, str(REPO / "python"))
    from ti64app.settings import load_settings

    root = Path(os.environ.get("TI64_DATA_DIR") or load_settings().paths.data_dir)
    return next((root / "JU04" / "EBSD").glob("*Area 4*_Rescan_cleaned_cleaned.ang"))


def prepare(work: Path) -> None:
    env_backup = dict(os.environ)
    j4 = _ju04()
    os.environ["TI64_PROJECTS_DIR"] = str(work / "projects")
    os.environ["TI64_PREFS"] = str(work / "prefs" / "preferences.json")
    sys.path.insert(0, str(REPO / "python"))
    from ti64app import service
    from ti64app.project import Project
    from ti64app.sample import SampleInfo

    t = time.time()
    p = Project.create("fix689", base=work / "projects")
    for s in ("JU02", "JU04"):
        p.save_sample_info(SampleInfo(id=s))
    for mid, f, s in ((MID, C1000, "JU02"), (J4, j4, "JU04")):
        service.run(p, "sample.set", {"map_id": mid, "specimen_id": s, "map_file": str(f),
                                      "input_state": "oim_cleaned", "build_direction": {"angle_deg": 270.0}})
        p.update_file(mid, indexing="hough", indexing_asked=True, display_name=SHOWN[mid])
    service.apply(p, "ebsd.load", {"map_id": MID})
    service.apply(p, "recon.or_check", {"map_id": MID})
    service.apply(p, "recon.run", {"map_id": MID, "params": {"sweep": [], "minChildPx": 50, "minParentECD": 10.0}})
    service.apply(p, "ebsd.load", {"map_id": J4})
    service.apply(p, "recon.or_check", {"map_id": J4})
    service.release_project(p)
    (work / "exports").mkdir(exist_ok=True)
    gs = p.gui_state()
    gs.update(selected_file=MID, mtab={MID: "alpha"}, export_folder=str(work / "exports"))
    p.save_gui_state(gs)
    print(f"  prepared in {time.time() - t:.0f} s")
    os.environ.clear()
    os.environ.update(env_backup)


def flow(r: Run, page, base: str) -> None:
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

    def open_ebsd(mid: str, wait_ms: int = 2500):
        page.goto(base + "/files")
        wait_idle(page, 1000)
        page.get_by_text(SHOWN[mid], exact=True).first.click()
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

    def theme(name: str):
        mark(page, "settings_gear").click()
        mark(page, "settings_dialog").wait_for()
        page.wait_for_timeout(600)
        mark(page, "settings_theme").get_by_text(name, exact=True).click()
        page.wait_for_timeout(1000)
        page.keyboard.press("Escape")
        page.wait_for_timeout(800)

    def tool(label: str):
        mark(page, "viewer_tool").click()
        page.locator(".q-menu .q-item", has_text=label).first.click()
        page.wait_for_timeout(500)

    r.step("open project", lambda: open_project("fix689"))
    r.step("open JU02 crop", lambda: open_ebsd(MID, 3000))

    # ---- item 1: fields in both themes ------------------------------------------------------------------------
    def fields(th: str):
        section("recon", "recon_threshold")
        page.mouse.click(1200, 600)                       # nothing focused
        page.wait_for_timeout(400)
        r.shot(f"{th}_fields_unfocused")
        inp(page, "recon_threshold").click()
        page.wait_for_timeout(400)
        r.shot(f"{th}_number_field_focused")
        inp(page, "recon_threshold").fill("-5")
        page.wait_for_timeout(400)
        r.shot(f"{th}_number_field_invalid_minus5_focused")
        page.keyboard.press("Tab")                        # keyboard focus moves on (focus ring where it belongs)
        page.wait_for_timeout(400)
        r.shot(f"{th}_number_invalid_unfocused_next_field_keyboard_focus")
        inp(page, "recon_threshold").fill("5")
        page.keyboard.press("Tab")
        mark(page, "recon_method").focus()
        page.wait_for_timeout(400)
        r.shot(f"{th}_select_focused")
        section("recon")                                  # fold it again
        section("annotations", "ann_text")
        inp(page, "ann_text").click()
        page.wait_for_timeout(400)
        r.shot(f"{th}_text_field_focused")
        section("annotations")
        mark(page, "feedback_btn").click()
        page.wait_for_timeout(900)
        page.locator(".q-dialog textarea").first.click()
        page.wait_for_timeout(400)
        r.shot(f"{th}_feedback_textarea_focused_hint_text")
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
    r.step("fields light", lambda: fields("light"))

    def dark_fields():
        theme("Dark")
        fields("dark")
        theme("System (Windows)")
    r.step("fields dark", dark_fields)

    # ---- item 3: results rows of the alpha merge ----------------------------------------------------------------
    def results():
        mark(page, "mtab_beta").click()
        wait_idle(page, 2500)
        page.get_by_text("Results", exact=True).first.click()
        wait_idle(page, 2500)
        page.get_by_text("unreconstructed α grains left", exact=False).first.scroll_into_view_if_needed()
        page.wait_for_timeout(6000)
        r.shot("results_alpha_merge_merged_and_left_rows")
        page.get_by_text("Map", exact=True).first.click()
        page.wait_for_timeout(800)
        mark(page, "mtab_alpha").click()
        wait_idle(page, 2500)
    r.step("results rows", results)

    # ---- item 2: OR box, JU02 (about 1 deg) ---------------------------------------------------------------------
    def or_ju02():
        section("recon", "or_box")
        r.shot("or_box_ju02_about_1deg_details_folded")
        mark(page, "or_details").click()
        page.wait_for_timeout(600)
        r.shot("or_box_ju02_details_open")
        section("recon")
    r.step("OR box JU02", or_ju02)

    # ---- item 4: ROI ------------------------------------------------------------------------------------------------
    def roi():
        box = mark(page, "map_viewer").bounding_box()
        tool("ROI ▭")
        x0, y0 = box["x"] + 0.45 * box["width"], box["y"] + 0.4 * box["height"]
        page.mouse.click(x0, y0)
        page.mouse.move(box["x"] + box["width"] - 4, box["y"] + box["height"] - 4)
        page.wait_for_timeout(300)
        r.shot("roi_drawing_past_the_map_corner_preview_clipped")
        page.mouse.click(box["x"] + box["width"] - 4, box["y"] + box["height"] - 4)
        wait_idle(page, 2500)
        r.shot("roi_drawn_past_edge_ends_at_the_map_edges")
        tool("pan / zoom")
        page.mouse.click(x0, y0 + 40)                      # on its left edge: selects it
        page.wait_for_timeout(800)
        r.shot("roi_selected_corner_edge_and_move_handles")
        page.mouse.move(x0, y0)
        page.mouse.down()
        page.mouse.move(x0 - 30, y0 - 20, steps=8)
        page.mouse.move(x0 - 60, y0 - 50, steps=8)
        page.mouse.up()
        wait_idle(page, 2500)
        r.shot("roi_resized_by_its_top_left_handle")
        section("annotations", "ann_list")
        mark(page, "ann_list").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        r.shot("annotations_roi_x_y_width_height_fields")
        aid = (mark(page, "ann_list").locator('[data-testid^="roi_geom_"]').first.get_attribute("data-testid")
               .removeprefix("roi_geom_"))
        inp(page, f"roi_x_{aid}").fill("20")
        inp(page, f"roi_y_{aid}").fill("30")
        inp(page, f"roi_w_{aid}").fill("80")
        inp(page, f"roi_h_{aid}").fill("50")
        mark(page, f"roi_apply_{aid}").click()
        wait_idle(page, 2500)
        r.shot("roi_set_to_x20_y30_w80_h50_um")
        mark(page, "undo").click()
        wait_idle(page, 2500)
        r.shot("roi_edit_undone")
        section("annotations")
    r.step("ROI snap and edit", roi)

    # ---- item 5: export name with the ROI -----------------------------------------------------------------------
    def export_name():
        mark(page, "export_btn").click()
        mark(page, "export_dialog").wait_for()
        page.wait_for_timeout(1500)
        mark(page, "exp_region").click()
        page.locator(".q-menu .q-item", has_text="ROI1").first.click()
        page.wait_for_timeout(1200)
        r.shot("export_region_roi1_name_has_roi_once")
        mark(page, "exp_cancel").click()
        page.wait_for_timeout(500)
    r.step("export name", export_name)

    # ---- item 2: OR box, JU04 Area 4 (refinement failed) --------------------------------------------------------
    def or_ju04():
        open_ebsd(J4, 4000)
        section("recon", "or_box")
        r.shot("or_box_ju04_area4_refinement_failed_burgers_kept")
        mark(page, "or_details").click()
        page.wait_for_timeout(600)
        r.shot("or_box_ju04_area4_details_open")
        theme("Dark")
        r.shot("dark_or_box_ju04_area4_failed")
        theme("System (Windows)")
    r.step("OR box JU04 Area 4", or_ju04)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(REPO / "projects" / "_gui_screenshots" / "fix689"))
    ap.add_argument("--work", default=str(REPO / "projects" / "_gui_demo_fix689"))
    ap.add_argument("--port", type=int, default=8121)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--reuse", action="store_true")
    a = ap.parse_args()
    out, work = empty_folder(a.out), safe_work_folder(a.work)
    if not (a.reuse and (work / "projects" / "fix689").is_dir()):
        empty_folder(work)
        prepare(work)
    mock = work / "dialogs.json"
    mock.write_text('{"queue": []}', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST")}
    env.update(PYTHONPATH=str(REPO / "python"), TI64_MOCK_DIALOGS=str(mock),
               TI64_PROJECTS_DIR=str(work / "projects"), TI64_PREFS=str(work / "prefs" / "preferences.json"),
               TI64_CRASH_DIR=str(work / "crashes"), CLAUDE_CONFIG_DIR=str(work / "claude_cfg"),
               TI64_CLAUDE_EXE="none", TI64_MATLAB_OFF="1", TI64_PICTURES_DIR=str(work / "pictures"))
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
    for f in r.failed:
        print("  FAILED", f)
    for x in r.logs:
        print("  ", x)
    return len(r.failed) + len(errs)


if __name__ == "__main__":
    sys.exit(main())
