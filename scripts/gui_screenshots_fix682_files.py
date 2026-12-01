"""Screenshots of phase 6.8 fix 2, items 7 / 8 / 12 (Playwright, --browser mode, Windows dialogs mocked).

A throwaway project fix682_files (pymtex) links COPIES of small files in <work>/copies (never renames anything in
data/): JU04_area1.ang + its PRIAS export (JU04_area1_prias.txt.txt), one JEOL SEM image + .txt, and taken.ang (a
name that is already used). A second project fix682_other links the same .ang copy (the rename dialog lists it).

Screens (prefix files_): file list + map sheet, right-click menu, Display name dialog, the list showing the display
name with the file name in the details, Rename dialog (preview with the sidecar and the other project; a taken name),
the confirmation, the list after the rename, the EBSD 'Sample / file' list with the display name, the Export dialog
(default name from the display name; after an export with Enter the remembered path), the probe status line and its
hover text.

Usage:  python scripts/gui_screenshots_fix682_files.py [--out projects/_gui_screenshots/fix682] [--port 8114]
                                                       [--headed] [--reuse]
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

SRC_ANG = REPO / "data" / "JU04" / "EBSD" / "JU04_area1.ang"
SRC_PRIAS = REPO / "data" / "JU04" / "EBSD" / "JU04_area1_prias.txt.txt"
SRC_IMG = REPO / "data" / "test" / "stitch" / "9771_MVH1_JU05_BED-C_2.bmp"


def prepare(work: Path) -> None:
    env_backup = dict(os.environ)
    os.environ["TI64_PROJECTS_DIR"] = str(work / "projects")
    os.environ["TI64_PREFS"] = str(work / "prefs" / "preferences.json")
    sys.path.insert(0, str(REPO / "python"))
    from ti64app import service
    from ti64app.project import Project
    from ti64app.sample import SampleInfo

    t = time.time()
    cp = work / "copies"
    cp.mkdir(parents=True)
    for f in (SRC_ANG, SRC_PRIAS, SRC_IMG, SRC_IMG.with_suffix(".txt")):
        shutil.copy2(f, cp / f.name)                     # copies only: the rename never touches data/
    (cp / "taken.ang").write_text("# a file whose name is already used\n", encoding="latin-1")
    p = Project.create("fix682_files", base=work / "projects")
    p.save_sample_info(SampleInfo(id="JU04"))
    m = "JU04_area1"
    service.run(p, "sample.set", {"map_id": m, "specimen_id": "JU04", "map_file": str(cp / SRC_ANG.name),
                                  "input_state": "raw"})
    p.update_file(m, indexing="hough", indexing_asked=True)
    service.run(p, "ebsd.load", {"map_id": m})
    p.add_files([cp / SRC_IMG.name], "JU04")
    gs = p.gui_state()
    gs.update(files_sel=["file", m], selected_file=m)
    p.save_gui_state(gs)
    service.release_project(p)
    q = Project.create("fix682_other", base=work / "projects")
    q.add_files([cp / SRC_ANG.name])
    print(f"  prepared in {time.time() - t:.0f} s")
    os.environ.clear()
    os.environ.update(env_backup)


def flow(r: Run, page, base: str, work: Path) -> None:
    cp = work / "copies"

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

    r.step("open project", lambda: open_project("fix682_files"))

    def files_names():
        page.goto(base + "/files")
        wait_idle(page, 1500)
        mark(page, "file_JU04_area1").click()
        wait_idle(page, 1500)
        r.shot("list_and_map_sheet_before")
        mark(page, "file_JU04_area1").click(button="right")
        page.wait_for_timeout(600)
        r.shot("right_click_display_name_and_rename_file")
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
        mark(page, "sheet_display_name").click()
        mark(page, "display_name_dialog").wait_for()
        inp(page, "dn_input").fill("JU04 tension, area 1")
        page.wait_for_timeout(400)
        r.shot("display_name_dialog")
        inp(page, "dn_input").press("Enter")
        wait_idle(page, 1200)
        r.shot("list_shows_display_name_file_name_in_details")
        mark(page, "file_meta").scroll_into_view_if_needed()
        page.wait_for_timeout(400)
        r.shot("details_file_name_and_display_name_rows")
    r.step("display name", files_names)

    def rename():
        mark(page, "props_panel").evaluate("e => e.scrollTop = 0")
        mark(page, "sheet_rename").click()
        mark(page, "rename_dialog").wait_for()
        inp(page, "rn_input").fill("taken")
        page.wait_for_timeout(800)
        r.shot("rename_dialog_name_taken_refused")
        inp(page, "rn_input").fill("JU04_tension_area1")
        page.wait_for_timeout(800)
        r.shot("rename_dialog_preview_sidecar_and_other_project")
        inp(page, "rn_input").press("Enter")
        page.wait_for_timeout(700)
        r.shot("rename_confirmation")
        mark(page, "confirm_ok").click()
        wait_idle(page, 1500)
        r.shot("after_rename_link_follows")
        print("  copies now:", sorted(x.name for x in cp.iterdir()))
    r.step("rename", rename)

    def ebsd():
        mark(page, "open_tool").click()
        mark(page, "map_viewer").wait_for(timeout=600_000)
        wait_idle(page, 2500)
        mark(page, "ebsd_file").click()
        page.wait_for_timeout(600)
        r.shot("ebsd_sample_file_list_shows_display_name")
        page.keyboard.press("Escape")
        page.wait_for_timeout(300)
    r.step("ebsd selector", ebsd)

    def export():
        out = work / "exports"
        out.mkdir(exist_ok=True)
        mark(page, "export_btn").click()
        mark(page, "export_dialog").wait_for()
        page.wait_for_timeout(800)
        r.shot("export_dialog_default_name_from_display_name")
        inp(page, "exp_dest").fill(str(out / "Fig 3a JU04 tension_ipf.png"))
        inp(page, "exp_dest").press("Enter")                 # Enter = Export
        wait_idle(page, 1500)
        page.wait_for_timeout(1200)
        r.shot("export_started_with_enter")
        print("  exported:", sorted(x.name for x in out.iterdir()))
        page.wait_for_timeout(4000)
        mark(page, "export_btn").click()
        mark(page, "export_dialog").wait_for()
        page.wait_for_timeout(800)
        mark(page, "exp_dest").hover()
        page.wait_for_timeout(900)
        r.shot("export_dialog_remembered_path_for_this_map")
        mark(page, "exp_cancel").click()
        page.wait_for_timeout(500)
    r.step("export dialog", export)

    def probe():
        choose(page, "viewer_tool", "probe")
        page.wait_for_timeout(500)
        page.evaluate("getElement(window.ti64Viewer).$emit('probe', {xy: [[20.0, 14.9]]})")
        page.wait_for_timeout(2500)
        r.shot("probe_status_line_short")
        mark(page, "viewer_status").hover()
        page.wait_for_timeout(1200)
        r.shot("probe_status_line_hover_text")
    r.step("probe", probe)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(REPO / "projects" / "_gui_screenshots" / "fix682"))
    ap.add_argument("--work", default=str(REPO / "projects" / "_gui_demo_fix682"))
    ap.add_argument("--port", type=int, default=8114)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--reuse", action="store_true")
    a = ap.parse_args()
    out, work = Path(a.out), Path(a.work)
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("files_*.png"):
        f.unlink()
    if not (a.reuse and (work / "projects" / "fix682_files").is_dir()):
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
            page.set_default_timeout(60_000)
            r = Run(page, out, mock)

            def shot(name: str, full: bool = False) -> None:     # files_NN_<name>.png (prefix files_)
                r.n += 1
                f = out / f"files_{r.n:02d}_{name}.png"
                page.screenshot(path=str(f), full_page=full)
                print(f"  saved {f.name}")
            r.shot = shot
            flow(r, page, base, work)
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
