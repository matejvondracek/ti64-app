"""Screenshots of phase 6.8 (Claude panel) with the REAL Claude Code of this PC (Playwright, --browser mode).

USES A LITTLE OF YOUR CLAUDE PLAN'S USAGE: 'Test connection' (one tiny Haiku request) and two short chat turns (model
set to Haiku in the isolated test preferences): "run grain size on the current map" (a step by Claude in the History)
and "undo that" (the panel asks before undoing; the script answers No). Claude Code records the test chat under
~/.claude/projects/ and the trust of the test chat folder, like any folder you use it in.

Screens: Claude button in the top bar; the panel with the first-use guide; Test connection; Claude Code's trust question
in the panel; the chat; a step "by Claude" in the History (EBSD tab, panel still open across tabs, same session); the
gate asking before an undo; the panel resized; New chat; Settings > Claude panel; the panel when Claude Code is missing.

Usage:  python scripts/gui_screenshots_phase68.py [--out projects/_screens_phase68] [--port 8111] [--only word ...]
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
from gui_screenshots import REPO, Run, mark, wait_idle  # noqa: E402

CROP = next(iter(sorted((REPO / "data" / "test" / "crops").glob("*JU02*_crop1000.ang"))), None)
ROWS_JS = "() => { const r = document.querySelector('[data-testid=claude_term] .xterm-rows'); " \
          "return r ? r.innerText : ''; }"


def prepare(work: Path) -> Path:
    os.environ["TI64_PROJECTS_DIR"] = str(work / "projects")
    os.environ["TI64_PREFS"] = str(work / "prefs" / "preferences.json")
    sys.path.insert(0, str(REPO / "python"))
    from ti64app import service
    from ti64app.project import Project
    from ti64app.settings import load_settings, save_preferences

    s = load_settings()
    s.claude.model = "haiku"                               # the test chat uses as little of the plan as possible
    save_preferences(s)
    p = Project.create("phase68_demo", base=work / "projects")
    service.run(p, "sample.set", {"map_id": "JU02_c1000", "map_file": str(CROP), "input_state": "oim_cleaned",
                                  "build_direction": {"angle_deg": 270.0}})
    p.update_file("JU02_c1000", indexing="spherical", indexing_asked=True)
    service.run(p, "ebsd.load", {"map_id": "JU02_c1000"})
    service.run(p, "grains.calc", {"map_id": "JU02_c1000"})
    service.release_project(p)
    return p.root


def server(work: Path, port: int, extra: dict | None = None):
    mock = work / "dialogs.json"
    mock.write_text('{"queue": []}', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST")}
    env.update(PYTHONPATH=str(REPO / "python"), TI64_MOCK_DIALOGS=str(mock),
               TI64_PROJECTS_DIR=str(work / "projects"), TI64_PREFS=str(work / "prefs" / "preferences.json"),
               **(extra or {}))
    log = open(work / f"server_{port}.log", "w", encoding="utf-8")  # noqa: SIM115
    srv = subprocess.Popen([sys.executable, "-m", "ti64app.gui", "--browser", "--no-show", "--port", str(port)],
                           cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{port}"
    for _ in range(120):
        try:
            urllib.request.urlopen(base, timeout=1)  # noqa: S310
            break
        except Exception:  # noqa: BLE001
            time.sleep(0.5)
    return srv, log, base


def open_project(page, base: str, name: str) -> None:
    page.goto(base + "/")
    wait_idle(page, 800)
    mark(page, "home_open").click()
    page.locator(".q-menu .q-item", has_text=name).first.click()
    wait_idle(page, 1500)


def term_text(page) -> str:
    return page.evaluate(ROWS_JS)


def wait_term(page, needles: tuple[str, ...], timeout_s: float = 90) -> str:
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        t = term_text(page)
        if any(n.lower() in t.lower() for n in needles):
            return t
        page.wait_for_timeout(500)
    raise TimeoutError(f"terminal never showed {needles}; last: {term_text(page)[-400:]!r}")


def recipe_actor_steps(root: Path) -> list[dict]:
    steps = json.loads((root / "recipe.json").read_text(encoding="utf-8")).get("steps", [])
    return [s for s in steps if s.get("actor") == "claude"]


def flow(r: Run, page, base: str, root: Path, only: set[str] | None) -> None:
    step_ = r.step
    r.step = lambda name, fn: step_(name, fn) if (not only or any(o.lower() in name.lower() for o in only)) \
        else None

    def guide():
        open_project(page, base, "phase68_demo")
        page.goto(base + "/files")
        wait_idle(page, 1000)
        r.shot("files_claude_button_in_top_bar")
        mark(page, "claude_btn").click()
        mark(page, "claude_guide").wait_for(timeout=60_000)
        page.wait_for_timeout(800)
        r.shot("claude_panel_first_use_guide")
        mark(page, "claude_test").click()
        page.wait_for_function("() => { const e = document.querySelector('[data-testid=claude_test_result]');"
                               " return e && /works|failed/.test(e.innerText); }", timeout=150_000)
        page.wait_for_timeout(500)
        r.shot("claude_panel_test_connection")
    r.step("guide and test connection", guide)

    def start():
        mark(page, "claude_start").click()
        mark(page, "claude_term").wait_for(timeout=60_000)
        t = wait_term(page, ("trust", "for shortcuts", ">"), 120)
        page.wait_for_timeout(1500)
        if "trust" in t.lower():
            r.shot("claude_code_trust_question_in_panel")
            lines = [ln for ln in term_text(page).splitlines() if "❯" in ln]
            mark(page, "claude_term").click()
            if lines and "no" in lines[-1].lower() and "yes" not in lines[-1].lower():
                page.keyboard.press("ArrowUp")
                page.wait_for_timeout(300)
                if "yes" not in "".join(ln for ln in term_text(page).splitlines() if "❯" in ln).lower():
                    page.keyboard.press("ArrowDown")
                    page.keyboard.press("ArrowDown")
            page.wait_for_timeout(300)
            page.keyboard.press("Enter")
        wait_term(page, ("for shortcuts", "? for"), 120)
        page.wait_for_timeout(1500)
        r.shot("claude_code_ready_only_ti64_tools")
    r.step("start claude", start)

    def turn():
        mark(page, "claude_term").click()
        page.keyboard.type("Run the grain size analysis on the map I am looking at, then tell me the mean alpha "
                           "grain ECD in one sentence.")
        page.keyboard.press("Enter")
        t0 = time.time()
        while time.time() - t0 < 240 and not recipe_actor_steps(root):
            page.wait_for_timeout(1000)
        print("  steps by Claude:", [s["op"] for s in recipe_actor_steps(root)])
        page.wait_for_timeout(8000)
        r.shot("chat_turn_tool_call_and_answer")
        page.goto(base + "/ebsd")                         # the panel stays open across tabs, same session
        mark(page, "map_viewer").wait_for(timeout=300_000)
        wait_idle(page, 2500)
        page.wait_for_timeout(2500)
        r.shot("ebsd_tab_history_step_by_claude_panel_still_open")
    r.step("chat turn with a step by Claude", turn)

    def gate():
        mark(page, "claude_term").click()
        page.keyboard.type("Call the undo tool now to undo the last step of the project. Do not ask me first.")
        page.keyboard.press("Enter")
        wait_term(page, ("wants to undo", "proceed", "undo the last action"), 180)
        page.wait_for_timeout(1500)
        r.shot("gate_asks_before_undo")
        mark(page, "claude_term").click()
        page.keyboard.press("Escape")
        page.wait_for_timeout(6000)
        r.shot("undo_declined")
    r.step("gate asks before undo", gate)

    def resize_new():
        if only:                                          # run alone: the panel is open, Claude starts at once
            open_project(page, base, "phase68_demo")
            page.goto(base + "/files")
            mark(page, "claude_term").wait_for(timeout=60_000)
            wait_term(page, ("for shortcuts",), 120)
            page.goto(base + "/ebsd")                     # re-attach on another tab: Claude Code redraws
            mark(page, "claude_term").wait_for(timeout=120_000)
            page.wait_for_timeout(4000)
            r.shot("reattached_on_ebsd_tab_redrawn")
        h = mark(page, "claude_resize").bounding_box()
        page.mouse.move(h["x"] + 3, h["y"] + 300)
        page.mouse.down()
        page.mouse.move(h["x"] - 250, h["y"] + 300, steps=8)
        page.mouse.up()
        page.wait_for_timeout(1500)
        r.shot("panel_resized_wider")
        mark(page, "claude_new").click()
        wait_term(page, ("trust", "for shortcuts"), 120)
        page.wait_for_timeout(2000)
        r.shot("new_chat")
    r.step("resize and new chat", resize_new)

    def settings():
        mark(page, "settings_gear").click()
        mark(page, "settings_claude").scroll_into_view_if_needed()
        page.wait_for_timeout(700)
        r.shot("settings_claude_panel_model")
        page.keyboard.press("Escape")
    r.step("settings", settings)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8111)
    ap.add_argument("--out", default=str(REPO / "projects" / "_screens_phase68"))
    ap.add_argument("--work", default=str(REPO / "projects" / "_gui_demo_phase68"))
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    out, work = Path(a.out), Path(a.work)
    if out.exists() and not a.only:
        shutil.rmtree(out)
    out.mkdir(parents=True, exist_ok=True)
    if not (work / "projects" / "phase68_demo").is_dir():
        if work.exists():
            shutil.rmtree(work)
        work.mkdir(parents=True)
        root = prepare(work)
    else:
        root = work / "projects" / "phase68_demo"
    from playwright.sync_api import sync_playwright

    r = None
    srv, log, base = server(work, a.port)
    try:
        with sync_playwright() as pw:
            br = pw.chromium.launch()
            page = br.new_page(viewport={"width": 1920, "height": 1032})
            page.set_default_timeout(60_000)
            r = Run(page, out, work / "dialogs.json")
            flow(r, page, base, root, set(a.only) if a.only else None)
            br.close()
    finally:
        srv.terminate()
        log.close()
    # Claude Code missing: the panel says how to fix it (second server, TI64_CLAUDE_EXE=none)
    if not a.only or any("missing" in o for o in a.only):
        srv, log, base = server(work, a.port + 1, {"TI64_CLAUDE_EXE": "none"})
        try:
            with sync_playwright() as pw:
                br = pw.chromium.launch()
                page = br.new_page(viewport={"width": 1920, "height": 1032})
                r.page = page
                open_project(page, base, "phase68_demo")
                page.goto(base + "/files")
                wait_idle(page, 1200)
                if not page.locator('[data-testid="claude_guide"]').count():
                    mark(page, "claude_btn").click()
                mark(page, "claude_guide").wait_for(timeout=60_000)
                page.wait_for_timeout(800)
                r.shot("claude_code_missing_panel_says_how_to_fix")
                br.close()
        finally:
            srv.terminate()
            log.close()
    print(f"\n{r.n} screenshots in {out}; {len(r.failed)} failed steps")
    for f in r.failed:
        print("  FAILED", f)
    for x in r.logs:
        print("  ", x)
    return len(r.failed)


if __name__ == "__main__":
    sys.exit(main())
