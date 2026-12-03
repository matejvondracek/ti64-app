"""Screenshots of phase 6.8 fix 3 (Playwright, --browser mode, Windows dialogs mocked).

A throwaway project fix683 (pymtex): the JU02 1000x1000 crop loaded, reconstructed, texture + elastic properties
computed, a polyline 'scratch' drawn; the JU02 300x300 crop loaded (second map for the per-map colours).
Shows: single-result replacement (reconstruction applied again) + History help, map colours kept per map, the export
dialog (native vs raw grid on the hex grid, SVG / PDF options and the SVG size estimate), pole figures / IPFs with the
figure-style row, the two elastic figures with orientation, values and porosity, and the experimental scratch repair
(preview, apply, legend entry).

Usage:  python scripts/gui_screenshots_fix683.py [--out projects/_gui_screenshots/fix683] [--port 8116] [--reuse]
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

CROPS = REPO / "data" / "test" / "crops"
C1000 = next(CROPS.glob("*JU02*_crop1000.ang"))
C300 = next(CROPS.glob("*JU02*_crop300.ang"))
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
    p = Project.create("fix683", base=work / "projects")
    p.save_sample_info(SampleInfo(id="JU02"))
    for m, f in (("JU02_c1000", C1000), ("JU02_c300", C300)):
        service.run(p, "sample.set", {"map_id": m, "specimen_id": "JU02", "map_file": str(f),
                                      "input_state": "oim_cleaned", "build_direction": {"angle_deg": 270.0}})
        p.update_file(m, indexing="hough", indexing_asked=True)
        service.run(p, "ebsd.load", {"map_id": m})
    service.run(p, "recon.run", {"map_id": "JU02_c1000", "params": {"orMode": "burgers"}})
    service.run(p, "texture.run", {"map_id": "JU02_c1000"})
    service.run(p, "elastic.run", {"map_id": "JU02_c1000", "bootstrap_runs": 20, "porosity_pct": 2.0})
    save_map_annotations(p, "JU02_c1000", [Annotation(map_id="JU02_c1000", type="polyline", xy=SCRATCH,
                                                      text="scratch")])
    gs = p.gui_state()
    gs.update(selected_file="JU02_c1000", mtab={"JU02_c1000": "alpha", "JU02_c300": "alpha"})
    p.save_gui_state(gs)
    service.release_project(p)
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

    def open_ebsd(name: str, wait_ms: int = 2500):
        page.goto(base + "/files")
        wait_idle(page, 1000)
        page.get_by_text(name, exact=True).first.click()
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

    r.step("open project", lambda: open_project("fix683"))

    # ---- items 1 and 2: single result replaced; map colours per map ---------------------------------------------------
    def single_and_colours():
        open_ebsd(C1000.name, 4000)
        mark(page, "history_help").hover()
        page.wait_for_timeout(900)
        r.shot("history_help_single_results_replace_earlier_ones")
        section("recon", "run_recon")
        mark(page, "run_recon").click()
        page.wait_for_timeout(1500)
        r.shot("reconstruction_applied_again_notification_replaced")
        wait_idle(page, 3000, 900)
        page.wait_for_timeout(1500)
        r.shot("history_after_replacement_one_reconstruction")
        section("ipf", "ni_color")
        choose(page, "ni_color", "black")
        wait_idle(page, 3000)
        r.shot("map_colours_c1000_not_indexed_black")
        open_ebsd(C300.name, 3000)
        section("ipf", "ni_color")
        r.shot("map_colours_c300_keeps_its_own_default")
        open_ebsd(C1000.name, 3000)
        section("ipf", "ni_color")
        r.shot("map_colours_c1000_black_restored")
    r.step("single results + map colours", single_and_colours)

    # ---- items 4-6: export dialog ------------------------------------------------------------------------------------
    def export():
        mark(page, "export_btn").click()
        mark(page, "export_dialog").wait_for()
        page.wait_for_timeout(1500)
        r.shot("export_png_native_true_aspect")
        choose(page, "exp_mode", "raw grid")
        page.wait_for_timeout(1200)
        r.shot("export_png_raw_grid_warning")
        mark(page, "exp_fmt").get_by_text("SVG", exact=True).click()
        page.wait_for_timeout(2000)
        r.shot("export_svg_width_mm_vector_size_estimate")
        mark(page, "exp_fmt").get_by_text("PDF", exact=True).click()
        page.wait_for_timeout(1500)
        r.shot("export_pdf_options")
        mark(page, "exp_fmt").get_by_text("PNG", exact=True).click()
        page.wait_for_timeout(800)
        choose(page, "exp_mode", "native")
        mark(page, "exp_cancel").click()
        page.wait_for_timeout(800)
    r.step("export dialog", export)

    # ---- items 7, 10: pole figures and IPFs with the figure-style row -------------------------------------------------
    def texture():
        mark(page, "rtab_pf").click()
        wait_idle(page, 3000)
        page.wait_for_timeout(2500)
        r.shot("pole_figures_miller_bravais_titles_style_row")
        choose(page, "fig_cmap_pf", "viridis")
        choose(page, "fig_cbar_pf", "50 %")
        wait_idle(page, 3000)
        page.wait_for_timeout(5000)
        r.shot("pole_figures_viridis_colour_bar_50pct")
        mark(page, "rtab_ipf").click()
        wait_idle(page, 3000)
        page.wait_for_timeout(2500)
        r.shot("inverse_pole_figures_bracket_corner_labels")
    r.step("pole figures", texture)

    # ---- items 8, 9, 11, 12: elastic figures + porosity ---------------------------------------------------------------
    def elastic():
        mark(page, "rtab_elastic").click()
        wait_idle(page, 3000)
        page.wait_for_timeout(3000)
        r.shot("elastic_projection_and_sphere_two_figures")
        mark(page, "elastic_stats").scroll_into_view_if_needed()
        page.wait_for_timeout(600)
        r.shot("elastic_table_dense_column_porosity_density_notes")
        mark(page, "figopt_elastic").scroll_into_view_if_needed()
        mark(page, "fig_up").click()                   # options +x -x +y -y +z -z: up = +z
        page.locator(".q-menu .q-item").nth(4).click()
        wait_idle(page, 2000)
        mark(page, "fig_values").click()
        wait_idle(page, 3000)
        page.wait_for_timeout(8000)
        mark(page, "figopt_elastic").scroll_into_view_if_needed()
        page.wait_for_timeout(600)
        r.shot("elastic_reoriented_z_up_values_hidden_minus_y_up")
        mark(page, "fig_values").click()
        wait_idle(page, 3000)
        page.wait_for_timeout(6000)
        section("elastic", "elastic_porosity_pct")
        r.shot("elastic_section_porosity_field")
        mark(page, "elastic_porosity_pct").hover()
        page.wait_for_timeout(900)
        r.shot("elastic_porosity_tooltip")
    r.step("elastic", elastic)

    # ---- item 13: scratch repair --------------------------------------------------------------------------------------
    def scratch():
        mark(page, "mtab_alpha").click()
        wait_idle(page, 2500)
        section("scratch", "run_scratch")
        r.shot("scratch_repair_section")
        inp(page, "scratch_width_um").fill("4")
        inp(page, "scratch_width_um").press("Tab")
        mark(page, "scratch_preview").click()
        wait_idle(page, 3000)
        page.wait_for_timeout(2500)
        mark(page, "run_scratch").scroll_into_view_if_needed()
        r.shot("scratch_repair_preview_orange_band")
        mark(page, "run_scratch").click()
        wait_idle(page, 3000, 900)
        page.wait_for_timeout(3000)
        mark(page, "scratch_info").scroll_into_view_if_needed()
        r.shot("scratch_repair_applied_summary_history")
        mark(page, "scratch_mark").click()
        wait_idle(page, 3000)
        page.wait_for_timeout(2500)
        r.shot("scratch_repair_repaired_points_cyan_legend")
    r.step("scratch repair", scratch)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(REPO / "projects" / "_gui_screenshots" / "fix683"))
    ap.add_argument("--work", default=str(REPO / "projects" / "_gui_demo_fix683"))
    ap.add_argument("--port", type=int, default=8116)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--reuse", action="store_true")
    a = ap.parse_args()
    out, work = Path(a.out), Path(a.work)
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("*.png"):
        f.unlink()
    if not (a.reuse and (work / "projects" / "fix683").is_dir()):
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
        prepare(work)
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
            page = br.new_page(viewport={"width": 1920, "height": 1032})
            page.set_default_timeout(90_000)
            r = Run(page, out, mock)
            flow(r, page, base)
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
    print(f"\n{r.n} screenshots in {out}; {len(r.failed)} failed steps; {len(errs)} page errors")
    for f in r.failed:
        print("  FAILED", f)
    for x in r.logs:
        print("  ", x)
    return len(r.failed) + len(errs)


if __name__ == "__main__":
    sys.exit(main())
