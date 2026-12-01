"""Screenshots of phase 6.8 fix 2, items 1-6 and 11 (Playwright, --browser mode, Windows dialogs mocked).

A throwaway project fix682_recon (pymtex): the JU02 1000x1000 crop reconstructed (prior-beta tab: parent IPF with the
untransformed alpha grey / black / alpha IPF, the legend rows, removed noise filled / not filled, the variant map) and
the JU02 300x300 crop with its KAM map and the 'MTEX with axes' scale bar (8 pt; arrows chosen; the legend-style
editor). Also the 'Map colours' section (renamed), the reconstruction section with 'reconsider left-over grains' and
its summary, and Settings > Figure style.

Usage:  python scripts/gui_screenshots_fix682_recon.py [--out projects/_gui_screenshots/fix682] [--port 8115]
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


def prepare(work: Path) -> None:
    env_backup = dict(os.environ)
    os.environ["TI64_PROJECTS_DIR"] = str(work / "projects")
    os.environ["TI64_PREFS"] = str(work / "prefs" / "preferences.json")
    sys.path.insert(0, str(REPO / "python"))
    from ti64app import service
    from ti64app.legends import default_item
    from ti64app.project import Project
    from ti64app.sample import SampleInfo

    t = time.time()
    p = Project.create("fix682_recon", base=work / "projects")
    p.save_sample_info(SampleInfo(id="JU02"))
    for m, f in (("JU02_c1000", C1000), ("JU02_c300", C300)):
        service.run(p, "sample.set", {"map_id": m, "specimen_id": "JU02", "map_file": str(f),
                                      "input_state": "oim_cleaned", "build_direction": {"angle_deg": 270.0}})
        p.update_file(m, indexing="hough", indexing_asked=True)
        service.run(p, "ebsd.load", {"map_id": m})
    service.run(p, "recon.run", {"map_id": "JU02_c1000", "params": {"orMode": "burgers"}})
    service.run(p, "grains.calc", {"map_id": "JU02_c300"})
    service.run(p, "map.compute", {"map_id": "JU02_c300", "kind": "kam"})
    cb = default_item("colorbar").model_dump(mode="json")
    sb = default_item("scale_bar").model_copy(update={"style": "mtex_axes", "length_um": 10.0}).model_dump(mode="json")
    gs = p.gui_state()
    gs.update(selected_file="JU02_c1000", mtab={"JU02_c1000": "beta", "JU02_c300": "alpha"},
              layer={"JU02_c1000": {"beta": "parent_ipf"}, "JU02_c300": {"alpha": "kam"}},
              legends={"JU02_c1000": {"beta": [cb]}, "JU02_c300": {"alpha": [sb]}})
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

    r.step("open project", lambda: open_project("fix682_recon"))

    def prior_beta():
        open_ebsd(C1000.name, 4000)
        mark(page, "mtab_beta").click()
        wait_idle(page, 4000)
        mark(page, "sec_ipf").click()
        page.wait_for_timeout(800)
        mark(page, "untransformed_color").scroll_into_view_if_needed()
        page.wait_for_timeout(1500)
        r.shot("prior_beta_untransformed_grey_default_legend_map_colours_section")
        choose(page, "untransformed_color", "black")
        wait_idle(page, 4000)
        r.shot("untransformed_alpha_black")
        choose(page, "untransformed_color", "α IPF colours")
        wait_idle(page, 5000)
        r.shot("untransformed_alpha_in_alpha_ipf_colours")
        choose(page, "untransformed_color", "grey")
        wait_idle(page, 3000)
        mark(page, "filled_noise").click()
        wait_idle(page, 4000)
        r.shot("removed_noise_not_filled_shown_as_not_indexed")
        mark(page, "filled_noise").click()
        wait_idle(page, 3000)
        choose(page, "viewer_kind", "α variant ID")
        wait_idle(page, 5000)
        r.shot("variant_map_untransformed_grey")
        choose(page, "viewer_kind", "prior β IPF")
        wait_idle(page, 3000)
    r.step("prior beta display", prior_beta)

    def recon_section():
        mark(page, "sec_recon").click()
        page.wait_for_timeout(800)
        mark(page, "recon_reconsider").click()
        page.wait_for_timeout(500)
        mark(page, "recon_reconsider").scroll_into_view_if_needed()
        r.shot("reconstruction_section_reconsider_left_over_grains")
        mark(page, "run_recon").click()
        wait_idle(page, 3000, 900)
        page.wait_for_timeout(3000)
        mark(page, "rtab_results").click()
        page.wait_for_timeout(2500)
        tbl = mark(page, "recon_summary")
        if tbl.count():
            tbl.scroll_into_view_if_needed()
        page.wait_for_timeout(600)
        r.shot("reconstruction_summary_untransformed_filled_second_round")
    r.step("reconstruction section", recon_section)

    def legends():
        open_ebsd(C300.name, 4000)
        mark(page, "mtab_alpha").click()
        wait_idle(page, 4000)
        r.shot("kam_scale_bar_mtex_axes_8pt")
        mark(page, "legend_layout").click()
        page.wait_for_timeout(900)
        r.shot("legend_layout_text_size_arrows_style_button")
        mark(page, "sb_axis_y").click()
        page.wait_for_timeout(2500)
        r.shot("scale_bar_only_x_and_z_arrows")
        mark(page, "legend_style_scale_bar").click()
        mark(page, "legend_style_dialog").wait_for()
        page.wait_for_timeout(800)
        r.shot("legend_style_editor_scale_bar")
        inp(page, "ls_font_pt").fill("12")
        inp(page, "ls_font_pt").press("Tab")
        page.wait_for_timeout(2500)
        r.shot("legend_style_editor_12pt_applied")
        mark(page, "ls_close").click()
        page.wait_for_timeout(500)
        mark(page, "legend_btn_colorbar").click()
        wait_idle(page, 2500)
        mark(page, "legend_layout").click()
        page.wait_for_timeout(800)
        mark(page, "legend_style_colorbar").click()
        mark(page, "legend_style_dialog").wait_for()
        choose(page, "ls_orientation", "vertical")
        page.wait_for_timeout(600)
        inp(page, "ls_ticks").fill("5")
        inp(page, "ls_ticks").press("Tab")
        page.wait_for_timeout(2500)
        r.shot("legend_style_editor_colour_bar_vertical_5_ticks")
        mark(page, "ls_close").click()
        page.wait_for_timeout(1500)
        page.keyboard.press("Escape")
        page.wait_for_timeout(1000)
        r.shot("kam_with_12pt_scale_bar_and_vertical_colour_bar")
    r.step("legends", legends)

    def settings():
        mark(page, "settings_gear").click()
        page.wait_for_timeout(1200)
        mark(page, "settings_untransformed").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        r.shot("settings_figure_style_prior_beta_defaults")
        page.keyboard.press("Escape")
    r.step("settings", settings)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(REPO / "projects" / "_gui_screenshots" / "fix682"))
    ap.add_argument("--work", default=str(REPO / "projects" / "_gui_demo_fix682_recon"))
    ap.add_argument("--port", type=int, default=8115)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--reuse", action="store_true")
    a = ap.parse_args()
    out, work = Path(a.out), Path(a.work)
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("recon_*.png"):
        f.unlink()
    if not (a.reuse and (work / "projects" / "fix682_recon").is_dir()):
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

            def shot(name: str, full: bool = False) -> None:     # recon_NN_<name>.png
                r.n += 1
                f = out / f"recon_{r.n:02d}_{name}.png"
                page.screenshot(path=str(f), full_page=full)
                print(f"  saved {f.name}")
            r.shot = shot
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
