"""Screenshots of phase 6.8 fix 8 (Playwright, --browser mode, Windows dialogs mocked). ONE browser, closed at the end.

A throwaway project fix688 (pymtex): the JU02 1000x1000 crop loaded, its KAM computed and an OR check run; a second
map whose file does not exist. Shows: the 'Orientation relationship' box of 'Prior-β reconstruction' (check result,
Burgers / Refined toggle, the OR line under the section title, the > 5° warning), the Style button and menu, the
Style dialog (size, MTEX colour-bar look, title with its default, all fonts), the colour map choice, the export
dialog's legend options and name, scratch-repair options, the feedback dialog keeping its draft, the missing-file
message, and every tab in the dark theme (with measured contrast of the accent text and icons).

Usage:  python scripts/gui_screenshots_fix688.py [--out projects/_gui_screenshots/fix688] [--port 8119] [--reuse]
"""
from __future__ import annotations

import argparse
import json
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
MID, MISS = "JU02_c1000", "JU02_missing"
SHOWN = {MID: "JU02_microstructure", MISS: "JU02_moved_file"}


def prepare(work: Path) -> None:
    env_backup = dict(os.environ)
    os.environ["TI64_PROJECTS_DIR"] = str(work / "projects")
    os.environ["TI64_PREFS"] = str(work / "prefs" / "preferences.json")
    sys.path.insert(0, str(REPO / "python"))
    from ti64app import service
    from ti64app.project import Project
    from ti64app.sample import SampleInfo

    t = time.time()
    p = Project.create("fix688", base=work / "projects")
    p.save_sample_info(SampleInfo(id="JU02"))
    gone = work / "moved" / "JU02_moved.ang"
    gone.parent.mkdir(parents=True, exist_ok=True)
    gone.write_bytes(C1000.read_bytes()[:4096])
    for mid, f in ((MID, C1000), (MISS, gone)):
        service.run(p, "sample.set", {"map_id": mid, "specimen_id": "JU02", "map_file": str(f),
                                      "input_state": "oim_cleaned", "build_direction": {"angle_deg": 270.0}})
        p.update_file(mid, indexing="hough", indexing_asked=True, display_name=SHOWN[mid])
    gone.unlink()
    service.apply(p, "ebsd.load", {"map_id": MID})
    service.apply(p, "grains.calc", {"map_id": MID})
    service.apply(p, "map.compute", {"map_id": MID, "kind": "kam"})
    service.apply(p, "recon.or_check", {"map_id": MID})
    (work / "exports").mkdir(exist_ok=True)
    gs = p.gui_state()
    gs.update(selected_file=MID, mtab={MID: "alpha"}, export_folder=str(work / "exports"))
    p.save_gui_state(gs)
    service.release_project(p)
    print(f"  prepared in {time.time() - t:.0f} s")
    os.environ.clear()
    os.environ.update(env_backup)


PROBE = """() => {
  const lum = (c) => { const m = c.match(/[\\d.]+/g).map(Number).slice(0, 3).map(v => v / 255)
      .map(v => v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4));
    return 0.2126 * m[0] + 0.7152 * m[1] + 0.0722 * m[2]; };
  const bg = (el) => { while (el) { const b = getComputedStyle(el).backgroundColor;
      if (b && !b.startsWith('rgba(0, 0, 0, 0)') && b !== 'transparent') return b; el = el.parentElement; }
    return 'rgb(255,255,255)'; };
  const ratio = (a, b) => { const x = lum(a), y = lum(b); return (Math.max(x, y) + 0.05) / (Math.min(x, y) + 0.05); };
  const out = [];
  const pick = (sel, name, n = 3) => document.querySelectorAll(sel).forEach((el, i) => { if (i >= n) return;
    const c = getComputedStyle(el).color; out.push({name, text: (el.innerText || '').slice(0, 30), color: c,
      bg: bg(el), ratio: +ratio(c, bg(el)).toFixed(2)}); });
  pick('[data-testid="compare_original"]', 'Compare to original');
  pick('.ti-section .q-expansion-item__container .q-icon.text-primary', 'section icon', 4);
  pick('[data-testid="viewer_overlays"]', 'Overlays button');
  pick('[data-testid="legend_layout"]', 'Style button');
  pick('[data-testid^="legend_btn_"] .q-icon', 'legend toggle icon', 3);
  pick('[data-testid="hist_toggle"] .q-icon, .q-btn.text-primary .q-icon', 'toolbar icon', 4);
  pick('.ti-muted', 'muted text', 2);
  return out;
}"""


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

    def theme(name: str):
        mark(page, "settings_gear").click()
        mark(page, "settings_dialog").wait_for()
        page.wait_for_timeout(600)
        mark(page, "settings_theme").get_by_text(name, exact=True).click()
        page.wait_for_timeout(1000)
        page.keyboard.press("Escape")
        page.wait_for_timeout(800)

    def kind(label: str):
        mark(page, "viewer_kind").click()
        page.locator(".q-menu .q-item", has_text=label).first.click()
        wait_idle(page, 2500)
        page.wait_for_timeout(2500)

    r.step("open project", lambda: open_project("fix688"))

    # ---- items 1-3: OR check and choice ------------------------------------------------------------------------
    def or_box():
        open_ebsd(MID, 3000)
        section("recon", "or_box")
        r.shot("recon_or_box_check_result_burgers_in_use")
        mark(page, "or_toggle").click()
        page.wait_for_timeout(1200)
        mark(page, "or_box").scroll_into_view_if_needed()
        r.shot("recon_or_box_refined_chosen")
        mark(page, "sec_recon").click()                       # collapsed: the OR line under the title
        page.wait_for_timeout(800)
        mark(page, "sec_recon").scroll_into_view_if_needed()
        r.shot("recon_section_collapsed_or_line_under_title")
        mark(page, "sec_recon").click()
        page.wait_for_timeout(600)
        mark(page, "or_toggle").click()                       # back to Burgers
        page.wait_for_timeout(600)
        mark(page, "sec_scratch").click()
        page.wait_for_timeout(800)
        mark(page, "scratch_only_damaged").scroll_into_view_if_needed()
        r.shot("scratch_repair_only_damaged_ci_limit")
    r.step("OR box", or_box)

    # ---- minimum reconstructed beta grain size (2026-12-08) -------------------------------------------------------
    def min_ecd():
        section("recon", "recon_minParentECD")
        mark(page, "recon_minParentECD").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        r.shot("recon_min_beta_grain_size_off")
        inp(page, "recon_minParentECD").fill("10")
        page.wait_for_timeout(800)
        mark(page, "recon_minParentHost").click()
        page.locator(".q-menu .q-item", has_text="orientation").first.click()
        page.wait_for_timeout(600)
        # 2026-12-09: untransformed alpha grains < 50 px (px | µm toggle)
        inp(page, "recon_minChildECD").fill("50")
        mark(page, "recon_minChildUnit").get_by_text("px", exact=True).click()
        page.wait_for_timeout(800)
        mark(page, "recon_minParentECD").scroll_into_view_if_needed()
        r.shot("recon_min_beta_10um_by_orientation_alpha_50px")
        mark(page, "run_recon").click()
        page.locator(".q-notification", has_text=" done (").first.wait_for(timeout=900_000)
        wait_idle(page, 3000)
        r.shot("recon_applied_with_min_size")
        page.get_by_text("Results", exact=True).first.click()
        wait_idle(page, 2500)
        page.get_by_text("merged", exact=False).first.scroll_into_view_if_needed()
        page.wait_for_timeout(9000)                           # the notifications have gone
        r.shot("results_beta_grains_merged_row")
        page.get_by_text("Map", exact=True).first.click()
        page.wait_for_timeout(1000)
    r.step("minimum beta grain size", min_ecd)

    # ---- item 10: Style button + menu + dialog, colour map, export -----------------------------------------------
    def style():
        kind("KAM")
        mark(page, "legend_btn_colorbar").click()
        page.wait_for_timeout(1500)
        r.shot("toolbar_style_button_kam_colour_bar")
        mark(page, "legend_layout").click()
        page.wait_for_timeout(800)
        if not mark(page, "legend_style_colorbar").count():    # it was on already (--reuse): switch it on again
            page.keyboard.press("Escape")
            mark(page, "legend_btn_colorbar").click()
            page.wait_for_timeout(1500)
            mark(page, "legend_layout").click()
            page.wait_for_timeout(800)
        r.shot("style_menu_opaque_no_scale_bar_fields")
        mark(page, "legend_style_colorbar").click()
        mark(page, "legend_style_dialog").wait_for()
        page.wait_for_timeout(800)
        r.shot("style_dialog_colour_bar_size_title_default_mtex_button")
        mark(page, "ls_mtex_preset").click()
        page.wait_for_timeout(500)
        if mark(page, "ls_size_auto").get_attribute("aria-checked") == "true":
            mark(page, "ls_size_auto").click()
            page.wait_for_timeout(400)
        inp(page, "ls_size").fill("45")
        page.wait_for_timeout(1500)
        r.shot("style_dialog_after_mtex_look_and_size_45")
        mark(page, "ls_font").click()
        page.wait_for_timeout(800)
        page.mouse.wheel(0, 600)
        page.wait_for_timeout(500)
        r.shot("style_dialog_font_list_scrolled_all_fonts")
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
        mark(page, "ls_close").click()
        page.wait_for_timeout(1500)
        r.shot("kam_map_mtex_colour_bar_45_percent")
        mark(page, "legend_layout").click()
        page.wait_for_timeout(600)
        mark(page, "legend_style_scale_bar").click()
        mark(page, "legend_style_dialog").wait_for()
        page.wait_for_timeout(800)
        r.shot("style_dialog_scale_bar_style_and_length_inside")
        mark(page, "ls_close").click()
        page.wait_for_timeout(600)
        section("ipf", "map_cmap" if mark(page, "map_cmap").count() else "sec_ipf")
        sel = page.locator('[data-testid$="_cmap"]').first
        sel.scroll_into_view_if_needed()
        sel.click()
        page.wait_for_timeout(600)
        r.shot("map_colours_colour_map_list")
        page.locator(".q-menu .q-item", has_text="parula (MATLAB only)").first.click()
        page.wait_for_timeout(1200)
        r.shot("parula_not_available_in_pymtex_notice")
        sel.click()
        page.wait_for_timeout(500)
        page.locator(".q-menu .q-item", has_text="inferno").first.click()
        page.wait_for_timeout(500)
        mark(page, "viewer_apply").click()
        wait_idle(page, 3000)
        page.wait_for_timeout(3000)
        r.shot("kam_map_inferno_colour_map")
        mark(page, "export_btn").click()
        mark(page, "export_dialog").wait_for()
        page.wait_for_timeout(2000)
        mark(page, "exp_include").scroll_into_view_if_needed()
        r.shot("export_include_colour_bar_name_scale_colourbar")
        mark(page, "exp_colorbar").click()
        page.wait_for_timeout(800)
        r.shot("export_colour_bar_unticked_name_without_colourbar")
        mark(page, "exp_cancel").click()
        page.wait_for_timeout(500)
    r.step("style and legends", style)

    # ---- item 11: feedback draft kept -----------------------------------------------------------------------------
    def feedback():
        mark(page, "feedback_btn").click()
        page.wait_for_timeout(800)
        r.shot("feedback_dialog_bug_placeholder")
        page.get_by_text("Idea", exact=True).first.click()
        page.wait_for_timeout(400)
        page.locator(".q-dialog textarea").first.fill("Draft text that must survive closing the dialog.")
        r.shot("feedback_dialog_idea_placeholder_and_text")
        page.keyboard.press("Escape")
        page.wait_for_timeout(600)
        mark(page, "feedback_btn").click()
        page.wait_for_timeout(800)
        r.shot("feedback_dialog_reopened_draft_kept")
        page.keyboard.press("Escape")
        page.wait_for_timeout(400)
    r.step("feedback draft", feedback)

    # ---- item 12: missing map file ------------------------------------------------------------------------------
    def missing():
        page.goto(base + "/files")
        wait_idle(page, 1000)
        page.get_by_text(SHOWN[MISS], exact=True).first.click()
        page.wait_for_timeout(800)
        r.shot("files_tab_missing_file_find_missing")
        page.goto(base + "/ebsd")
        wait_idle(page, 2000)
        mark(page, "ebsd_file").click()
        page.locator(".q-menu .q-item", has_text=SHOWN[MISS]).first.click()
        page.wait_for_timeout(2500)
        r.shot("ebsd_tab_missing_file_no_error_find_missing")
    r.step("missing file", missing)

    # ---- item 9: dark theme, every tab, measured contrast ----------------------------------------------------------
    def dark():
        open_ebsd(MID, 3000)
        theme("Dark")
        res = page.evaluate(PROBE)
        (r.out / "dark_contrast.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
        for x in res:
            print("   contrast", x)
        r.shot("dark_ebsd_tab")
        section("recon", "or_box")
        r.shot("dark_recon_or_box")
        mark(page, "legend_layout").click()
        page.wait_for_timeout(700)
        r.shot("dark_style_menu")
        page.keyboard.press("Escape")
        page.wait_for_timeout(400)
        for tab in ("files", "view", "crack", "stitch"):
            page.goto(base + f"/{tab}")
            wait_idle(page, 1500)
            page.wait_for_timeout(1200)
            r.shot(f"dark_{tab}_tab")
        page.goto(base + "/")
        wait_idle(page, 1200)
        r.shot("dark_home")
        theme("System (Windows)")
    r.step("dark theme", dark)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(REPO / "projects" / "_gui_screenshots" / "fix688"))
    ap.add_argument("--work", default=str(REPO / "projects" / "_gui_demo_fix688"))
    ap.add_argument("--port", type=int, default=8119)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--only", default="")
    a = ap.parse_args()
    out, work = empty_folder(a.out), safe_work_folder(a.work)
    if not (a.reuse and (work / "projects" / "fix688").is_dir()):
        empty_folder(work)
        prepare(work)
    for f in (work / "exports").glob("*"):
        f.unlink()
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
                r.out = out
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
    for f in r.failed:
        print("  FAILED", f)
    for x in r.logs:
        print("  ", x)
    return len(r.failed) + len(errs)


if __name__ == "__main__":
    sys.exit(main())
