"""Screenshots of phase 6.8 fix 1 on real maps (Playwright, --browser mode, Windows dialogs mocked).

Project fix681_demo (pymtex):
  JU02_c1000  JU02 crop1000: load, grains, reconstruction, grain size, texture, a histogram and a map figure drawn
              "by Claude" (TI64_ACTOR), and a deleted reconstruction (History > Deleted steps > Restore)
  JU02_c300   JU02 crop300 whose input state was changed: stale steps (Delete stale steps lists them first)
  JU04_area1  raw APEX map, cleaned with the raw preset (CI threshold: the low-CI points become not indexed) for the
              not-indexed colour; scale bar 5 um MTEX with axes (the map is about 34 um wide)
A fake Claude Code transcript (CLAUDE_CONFIG_DIR in the work folder) gives the panel header token numbers.

Screens: Results rebuilt after opening the tab (cards 'by Claude') | Deleted steps + Restore | Delete stale steps
dialog with the list | not-indexed colour per map (Maps and IPF key) and in Settings | scale bar size limit message |
set_view from the Claude panel redraws the view | Claude panel header: tokens + tooltip, neutral icon.
Exports of the real maps with not-indexed colours (pymtex pixel export, pymtex + MATLAB figures) go to <out>/exports.

Usage:  python scripts/gui_screenshots_fix681.py [--out projects/_screens_fix681] [--port 8112] [--headed] [--reuse]
                                                 [--only word ...] [--no-matlab]
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from gui_screenshots import REPO, Run, choose, inp, mark, wait_idle  # noqa: E402,F401

JU04 = REPO / "data" / "JU04" / "EBSD" / "JU04_area1.ang"
CROP = next(iter(sorted((REPO / "data" / "test" / "crops").glob("*JU02*_crop1000.ang"))), None)
CROP300 = next(iter(sorted((REPO / "data" / "test" / "crops").glob("*JU02*_crop300.ang"))), None)


def prepare(work: Path) -> None:
    env_backup = dict(os.environ)
    os.environ["TI64_PROJECTS_DIR"] = str(work / "projects")
    os.environ["TI64_PREFS"] = str(work / "prefs" / "preferences.json")
    sys.path.insert(0, str(REPO / "python"))
    from ti64app import service
    from ti64app.project import Project
    from ti64app.sample import SampleInfo

    t = time.time()
    p = Project.create("fix681_demo", base=work / "projects")
    p.save_sample_info(SampleInfo(id="JU02"))
    p.save_sample_info(SampleInfo(id="JU04"))
    m = "JU02_c1000"
    service.run(p, "sample.set", {"map_id": m, "specimen_id": "JU02", "map_file": str(CROP),
                                  "input_state": "oim_cleaned", "build_direction": {"angle_deg": 270.0}})
    p.update_file(m, indexing="spherical", indexing_asked=True)
    service.run(p, "ebsd.load", {"map_id": m})
    service.run(p, "grains.calc", {"map_id": m})
    r1 = service.run(p, "recon.run", {"map_id": m, "params": {"orMode": "burgers"}})
    service.delete_steps(p, [r1.id], "delete step")                 # -> History > Deleted steps
    service.run(p, "recon.run", {"map_id": m})
    service.ACTOR = "claude"                                        # as the Claude panel's server
    service.run(p, "grainsize.run", {"map_id": m, "target": "alpha"})
    service.run(p, "texture.run", {"map_id": m, "phase": "alpha"})
    service.apply(p, "grainsize.figure", {"map_id": m, "kind": "alpha_ecd"})
    service.apply(p, "figure", {"map_id": m, "kind": "ci"})
    service.ACTOR = None
    m3 = "JU02_c300"
    service.run(p, "sample.set", {"map_id": m3, "specimen_id": "JU02", "map_file": str(CROP300),
                                  "input_state": "oim_cleaned"})
    p.update_file(m3, indexing="spherical", indexing_asked=True)
    service.run(p, "ebsd.load", {"map_id": m3})
    service.run(p, "grains.calc", {"map_id": m3})
    service.run(p, "map.compute", {"map_id": m3, "kind": "kam"})
    p.update_file(m3, input_state="raw")                            # its steps become stale
    service.run(p, "ebsd.load", {"map_id": m3})
    m4 = "JU04_area1"
    service.run(p, "sample.set", {"map_id": m4, "specimen_id": "JU04", "map_file": str(JU04), "input_state": "raw"})
    p.update_file(m4, indexing="hough", indexing_asked=True)
    service.run(p, "ebsd.load", {"map_id": m4})
    c = service.run(p, "ebsd.cleanup", {"map_id": m4})
    import numpy as np  # noqa: PLC0415

    with np.load(p.root / c.outputs["ebsd"].path) as z:
        print(f"  JU04_area1 after cleanup: {int((z['phase'] == 0).sum())} not-indexed points of {z['phase'].size}")
    gs = p.gui_state()
    gs["legends"] = {m4: {"alpha": [{"kind": "scale_bar", "x": 0.02, "y": 0.8, "w": 0.25, "frame": "map",
                                     "anchor": "bl", "margin": None, "auto": False, "style": "mtex_axes",
                                     "length_um": 5, "opacity": None}]}}
    p.save_gui_state(gs)
    service.release_project(p)
    # a Claude Code transcript with token use, where the panel reads it (CLAUDE_CONFIG_DIR of the GUI process)
    from ti64app import claude_chat as cc

    s = cc.new_session(p.root)
    os.environ["CLAUDE_CONFIG_DIR"] = str(work / "claude_cfg")
    tp = cc.transcript_path(p.root, s["session_id"])
    tp.parent.mkdir(parents=True, exist_ok=True)
    with open(tp, "w", encoding="utf-8") as fh:
        for i in range(1, 21):
            fh.write(json.dumps({"type": "user", "message": {"content": f"question {i}"}}) + "\n")
            fh.write(json.dumps({"type": "assistant", "message": {"id": f"m{i}", "usage": {
                "input_tokens": 3, "cache_read_input_tokens": 38000 + 1200 * i,
                "cache_creation_input_tokens": 1500, "output_tokens": 460}}}) + "\n")
    print(f"  prepared in {time.time() - t:.0f} s")
    os.environ.clear()
    os.environ.update(env_backup)


def real_exports(work: Path, out: Path, matlab: bool) -> None:
    """Not-indexed colours on the real maps: JU04_area1 (raw APEX), pymtex pixel export and figures of both
    backends; JU02 full map pixel export (OIM-cleaned)."""
    env_backup = dict(os.environ)
    os.environ["TI64_PROJECTS_DIR"] = str(work / "projects")
    os.environ["TI64_PREFS"] = str(work / "prefs" / "preferences.json")
    sys.path.insert(0, str(REPO / "python"))
    from ti64app import service
    from ti64app.project import Project

    ex = out / "exports"
    ex.mkdir(parents=True, exist_ok=True)
    p = Project.open(work / "projects" / "fix681_demo")
    m4 = "JU04_area1"
    for col in ("black", "#ff00ff", "transparent"):
        tag = col.lstrip("#")
        service.export(p, "export.map", {"map_id": m4, "layer": {"kind": "ipf", "ni_color": col}, "mode": "native",
                                         "format": "png", "crop_hex_edges": True},
                       target=ex / f"JU04_area1_ipf_native_ni_{tag}.png")
        print(f"  exported JU04_area1 ni {col} (pymtex, native)")
    service.export(p, "export.map", {"map_id": m4, "layer": {"kind": "ci", "ni_color": "black"}, "mode": "width",
                                     "width_mm": 120, "dpi": 300, "format": "png"},
                   target=ex / "JU04_area1_ci_figure_pymtex_ni_black.png")
    print("  exported JU04_area1 CI figure, ni black (pymtex)")
    if matlab:
        try:
            service.run(p, "ebsd.load", {"map_id": m4}, backend="matlab")
            service.run(p, "ebsd.cleanup", {"map_id": m4}, backend="matlab")
            service.export(p, "export.map", {"map_id": m4, "layer": {"kind": "ci", "ni_color": "black"},
                                             "mode": "width", "width_mm": 120, "dpi": 300, "format": "png"},
                           backend="matlab", target=ex / "JU04_area1_ci_figure_matlab_ni_black.png")
            service.export(p, "export.map", {"map_id": m4, "layer": {"kind": "ipf", "ni_color": "#ff00ff"},
                                             "mode": "width", "width_mm": 120, "dpi": 300, "format": "png"},
                           backend="matlab", target=ex / "JU04_area1_ipf_figure_matlab_ni_magenta.png")
            print("  exported JU04_area1 CI / IPF figures (MATLAB)")
        except Exception as e:  # noqa: BLE001
            print(f"  MATLAB export failed: {type(e).__name__}: {e}")
    service.release_project(p)
    os.environ.clear()
    os.environ.update(env_backup)


def flow(r: Run, page, base: str, out: Path, work: Path, only: set[str] | None = None) -> None:
    step_ = r.step
    r.step = lambda name, fn: step_(name, fn) if (not only or name.startswith("open")
                                                    or any(o.lower() in name.lower() for o in only)) else None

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

    r.step("open demo project", lambda: open_project("fix681_demo"))

    # ---- items 2 / 3: Results rebuilt from the project files, figures by Claude --------------------------------------
    def results():
        open_ebsd(CROP.name)
        mark(page, "rtab_results").click()
        page.wait_for_timeout(2500)
        r.shot("results_rebuilt_on_open_grains_recon_grainsize_texture")
        page.locator('[data-testid^="result_by_claude_"]').first.scroll_into_view_if_needed()
        page.wait_for_timeout(800)
        r.shot("results_grain_size_and_texture_run_by_claude_tagged")
        mark(page, "results_panel").hover()                   # a Quasar scroll area: scroll it with the wheel
        page.mouse.wheel(0, 30000)
        page.wait_for_timeout(1200)
        r.shot("results_figures_drawn_by_claude_tagged_at_the_bottom")
        mark(page, "tab_files").click()                         # leave and come back (report 2233)
        wait_idle(page, 1000)
        mark(page, "tab_ebsd").click()
        wait_idle(page, 2500)
        mark(page, "rtab_results").click()
        page.wait_for_timeout(2000)
        r.shot("results_still_there_after_leaving_and_reopening_the_tab")
    r.step("results panel", results)

    # ---- item 1: deleted steps + restore ------------------------------------------------------------------------------
    def deleted():
        mark(page, "mtab_alpha").click()
        wait_idle(page, 1500)
        mark(page, "mtab_beta").click()
        wait_idle(page, 2500)
        mark(page, "deleted_steps").click()
        page.wait_for_timeout(800)
        mark(page, "deleted_steps").scroll_into_view_if_needed()
        r.shot("history_deleted_steps_list_with_restore")
        page.locator('[data-testid^="restore_"]').first.click()
        page.wait_for_timeout(1500)
        r.shot("history_reconstruction_restored_next_to_the_current_one")
    r.step("deleted steps restore", deleted)

    # ---- item 1: Delete stale steps lists every step first ------------------------------------------------------------
    def stale():
        open_ebsd(CROP300.name)
        mark(page, "delete_stale_steps").click()
        mark(page, "delete_dialog").wait_for()
        page.wait_for_timeout(600)
        r.shot("delete_stale_steps_dialog_lists_map_operation_backend_time")
        mark(page, "delete_whole").click()
        page.wait_for_timeout(600)
        r.shot("delete_stale_steps_whole_project_list")
        mark(page, "delete_cancel").click()
    r.step("delete stale dialog", stale)

    # ---- item 5: not-indexed colour per map + Settings ------------------------------------------------------------------
    def ni():
        open_ebsd("JU04_area1.ang", 3000)
        mark(page, "sec_ipf").click()
        page.wait_for_timeout(600)
        mark(page, "ni_color").scroll_into_view_if_needed()
        r.shot("maps_and_ipf_key_not_indexed_default_white")
        choose(page, "ni_color", "black")
        wait_idle(page, 2500)
        r.shot("not_indexed_black_on_the_map")
        choose(page, "ni_color", "custom colour")
        page.wait_for_timeout(500)
        inp(page, "ni_color_custom").fill("#ff00ff")
        inp(page, "ni_color_custom").press("Enter")
        wait_idle(page, 2500)
        r.shot("not_indexed_custom_magenta")
        choose(page, "ni_color", "transparent")
        wait_idle(page, 2500)
        r.shot("not_indexed_transparent_background_shows")
        mark(page, "settings_gear").click()
        page.wait_for_timeout(1200)
        mark(page, "settings_ni_color").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        r.shot("settings_figure_style_not_indexed_default_and_backend_note")
        page.keyboard.press("Escape")
        page.wait_for_timeout(500)
    r.step("not indexed colour", ni)

    # ---- item 6: scale bar size limit ---------------------------------------------------------------------------------
    def scalebar():
        mark(page, "legend_layout").click()
        page.wait_for_timeout(700)
        mark(page, "sb_size").scroll_into_view_if_needed()
        r.shot("legend_layout_bar_5um_size_field_minimum")
        inp(page, "sb_size").fill("5")
        inp(page, "sb_size").press("Tab")
        page.wait_for_timeout(1500)
        r.shot("scale_bar_size_stopped_at_minimum_bottom_message")
        page.wait_for_timeout(5500)                              # the first message goes away
        inp(page, "sb_length").fill("100")
        inp(page, "sb_length").press("Tab")
        page.wait_for_timeout(2000)
        r.shot("scale_bar_100um_refused_longer_than_the_map_bottom_message")
        page.keyboard.press("Escape")
        page.wait_for_timeout(400)
    r.step("scale bar minimum", scalebar)

    # ---- item 8: set_view from the Claude panel redraws the view ---------------------------------------------------------
    def setview():
        sys.path.insert(0, str(REPO / "python"))
        os.environ["TI64_PROJECTS_DIR"] = str(work / "projects")
        from ti64app import mcp_server

        r.shot("view_before_set_view")
        out_ = mcp_server.set_view(project="fix681_demo", map_id="JU04_area1",
                                   legends={"scale_bar": {"anchor": "tr", "style": "app", "length_um": 10}},
                                   ni_color="grey")
        (out / "set_view_result.json").write_text(json.dumps(out_, indent=1, default=str), encoding="utf-8")
        page.wait_for_timeout(4000)
        wait_idle(page, 1500)
        r.shot("view_after_set_view_scale_bar_top_right_10um_ni_grey")
        v = mcp_server.get_view(project="fix681_demo")
        (out / "get_view_result.json").write_text(json.dumps(v, indent=1, default=str), encoding="utf-8")
        shot = mcp_server.view_screenshot(project="fix681_demo")
        img = shot[-1]
        (out / "view_screenshot_tool_result.png").write_bytes(img.data)
        (out / "view_screenshot_tool_note.txt").write_text(shot[0].text, encoding="utf-8")
        print("  view_screenshot:", shot[0].text[:120])
    r.step("set_view redraws", setview)

    # ---- items 14 / 15: panel header tokens + tooltip, icon ----------------------------------------------------------------
    def panel():
        mark(page, "claude_btn").click()
        page.wait_for_timeout(7000)
        mark(page, "claude_tokens").hover()
        page.wait_for_timeout(1200)
        r.shot("claude_panel_tokens_context_average_tooltip")
        mark(page, "claude_btn").hover()
        page.wait_for_timeout(800)
        r.shot("claude_button_neutral_chat_icon")
        mark(page, "claude_btn").click()
    r.step("claude panel header", panel)

    # ---- item 2: a backend comparison is a result card (also after a restart) -------------------------------------------
    def compare():
        mark(page, "sec_compare").click()
        page.wait_for_timeout(600)
        choose(page, "cmp_op", "ebsd.cleanup")
        page.wait_for_timeout(600)
        mark(page, "cmp_run").click()
        mark(page, "cmp_result").wait_for(timeout=900_000)
        page.wait_for_timeout(1500)
        mark(page, "cmp_result").scroll_into_view_if_needed()
        r.shot("compare_backends_card_on_the_results_tab")
        mark(page, "tab_files").click()
        wait_idle(page, 1000)
        mark(page, "tab_ebsd").click()
        wait_idle(page, 2500)
        mark(page, "rtab_results").click()
        page.wait_for_timeout(2000)
        mark(page, "cmp_result").scroll_into_view_if_needed()
        r.shot("compare_backends_card_still_there_after_reopening")
    r.step("compare backends card", compare)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(REPO / "projects" / "_screens_fix681"))
    ap.add_argument("--work", default=str(REPO / "projects" / "_gui_demo_fix681"))
    ap.add_argument("--port", type=int, default=8112)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--reuse", action="store_true")
    ap.add_argument("--no-matlab", action="store_true")
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    out, work = Path(a.out), Path(a.work)
    if out.exists() and not a.only:
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    if not (a.reuse and (work / "projects" / "fix681_demo").is_dir()):
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
        prepare(work)
    if not a.only or "exports" in a.only:
        real_exports(work, out, not a.no_matlab)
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
            page.set_default_timeout(60_000)
            r = Run(page, out, mock)
            flow(r, page, base, out, work, set(a.only) if a.only else None)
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
