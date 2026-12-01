"""Screenshots + browser checks of fix 6.8.2 items 9 / 10: the Claude panel (Playwright, --browser mode).

Claude Code is replaced by a small fake program in the panel's pseudo-terminal (same pywinpty path as the real one):
it prints a long chat, asks for bracketed paste (ESC[?2004h) like Claude Code and keeps an input line at the bottom.
The GUI server runs from this script (--serve) with the fake patched in; every byte the panel sends to the process is
logged to <work>/pty_input.log, which the checks read.

Screens (projects/_gui_screenshots/fix682/panel_*.png): the panel at full HD, at 1366x768 and at half the screen
width (960x1040), with the input line at the bottom; the right-click menu with Copy enabled (selection) and greyed
(no selection). Checks: the bottom row of the terminal is inside the window at each size; Ctrl+V / Ctrl+Shift+V /
Shift+Insert / right-click > Paste paste a multi-line text with a Windows path once, as one bracketed paste; Ctrl+C /
Ctrl+Shift+C / right-click > Copy with a selection put it on the Windows clipboard and send nothing to the process;
Ctrl+C without a selection sends ^C. The user's clipboard text is restored at the end.

Usage:  python scripts/gui_screenshots_fix682_panel.py [--out projects/_gui_screenshots/fix682] [--port 8114] [--headed]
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
from gui_screenshots import REPO, Run, mark, wait_idle  # noqa: E402

FAKE = r'''
import msvcrt, signal, sys, time
signal.signal(signal.SIGINT, lambda *a: print("\r\n[fake Claude] ^C received (interrupt)\r\n> ", end="", flush=True))
w = sys.stdout.write
w("\x1b[?2004h")                                   # bracketed paste on, like Claude Code
w("\x1b[1;33m* Fake Claude Code for the panel screenshots (fix 6.8.2)\x1b[0m\r\n\r\n")
for i in range(1, 61):
    w(f"\x1b[37m{i:3d}  older chat output line: grain size, reconstruction, KAM ... the panel scrolls this part\x1b[0m\r\n")
w("\r\n\x1b[36m--- INPUT LINE (must stay visible at the bottom) ---\x1b[0m\r\n> ")
sys.stdout.flush()
buf = ""
while True:
    c = msvcrt.getwch()
    if c == "\x03":
        w("\r\n[fake Claude] ^C received (interrupt)\r\n> "); sys.stdout.flush(); continue
    if c == "\r" and not buf.endswith("\x1b[201"):
        w(f"\r\n[fake Claude] got {len(buf)} characters\r\n> "); sys.stdout.flush(); buf = ""; continue
    buf += c
    if c.isprintable():
        w(c); sys.stdout.flush()
'''


# ---- server side (--serve): the app with the fake Claude Code ---------------------------------------------------------
def serve(port: int, work: Path) -> None:
    sys.path.insert(0, str(REPO / "python"))
    from ti64app import claude_chat as cc
    from ti64app.gui import claude_panel as cp

    fake = work / "fake_claude.py"
    fake.write_text(FAKE, encoding="utf-8")
    log = work / "pty_input.log"
    cp.claude_status = lambda force=False: {"installed": True, "path": "fake", "version": "fake", "logged_in": True,
                                            "auth_method": "claude.ai", "plan": "test", "message": ""}

    def launch(root, cols=100, rows=30):
        return {"argv": [sys.executable, "-u", str(fake)], "cwd": str(work), "env": dict(os.environ),
                "session_id": "fake", "resume": False}
    cc.launch = launch
    write = cp.Term.write

    def logged(self, data: str) -> None:
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(repr(data) + "\n")
        write(self, data)
    cp.Term.write = logged
    from ti64app.gui.app import main as gui_main

    gui_main(port=port, browser=True, argv=["--browser", "--no-show"])


# ---- client side -----------------------------------------------------------------------------------------------------
def prepare(work: Path) -> None:
    os.environ["TI64_PROJECTS_DIR"] = str(work / "projects")
    os.environ["TI64_PREFS"] = str(work / "prefs" / "preferences.json")
    sys.path.insert(0, str(REPO / "python"))
    from ti64app.project import Project
    from ti64app.settings import load_settings, save_preferences

    s = load_settings()
    s.claude.guide_done = True
    s.claude.panel_width = 560
    save_preferences(s)
    Project.create("fix682_panel", base=work / "projects")


BOTTOM_JS = """() => { const r = document.querySelector('[data-testid=claude_term] .xterm-rows');
  const t = document.querySelector('[data-testid=claude_term] .xterm-screen');
  if (!r || !t) return null; const b = t.getBoundingClientRect();
  const el = getElement(document.querySelector('[data-testid=claude_term]').id.replace('c', ''));
  const term = el && el.terminal;
  return {screen_bottom: b.bottom, win_h: window.innerHeight, rows: term ? term.rows : null,
          cols: term ? term.cols : null, text: r.innerText,
          page_scroll: document.scrollingElement.scrollHeight > window.innerHeight + 1,
          panel_scroll: (() => { const d = document.querySelector("[data-testid=claude_panel] .q-drawer__content")
            || document.querySelector(".q-drawer--right .q-drawer__content");
            return d ? d.scrollHeight > d.clientHeight + 1 : null; })()}; }"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(REPO / "projects" / "_gui_screenshots" / "fix682"))
    ap.add_argument("--work", default=str(REPO / "projects" / "_gui_demo_fix682_panel"))
    ap.add_argument("--port", type=int, default=8114)
    ap.add_argument("--headed", action="store_true")
    ap.add_argument("--serve", action="store_true", help=argparse.SUPPRESS)
    a = ap.parse_args()
    work = Path(a.work)
    if a.serve:
        serve(a.port, work)
        return 0
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    for f in out.glob("*panel_*.png"):
        f.unlink()
    if work.exists():
        shutil.rmtree(work)
    work.mkdir(parents=True)
    prepare(work)
    sys.path.insert(0, str(REPO / "python"))
    from ti64app.gui.claude_panel import clipboard_get, clipboard_set

    saved_clip = clipboard_get()
    mock = work / "dialogs.json"
    mock.write_text('{"queue": []}', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST")}
    env.update(PYTHONPATH=str(REPO / "python"), TI64_MOCK_DIALOGS=str(mock),
               TI64_PROJECTS_DIR=str(work / "projects"), TI64_PREFS=str(work / "prefs" / "preferences.json"),
               TI64_CRASH_DIR=str(work / "crashes"))
    slog = open(work / "server.log", "w", encoding="utf-8")  # noqa: SIM115
    srv = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--serve", "--port", str(a.port),
                            "--work", str(work)], cwd=REPO, env=env, stdout=slog, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{a.port}"
    pty_log = work / "pty_input.log"
    checks: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append((name, bool(ok), detail))
        print(f"  {'OK  ' if ok else 'FAIL'} {name} {detail}")

    def sent_since(n0: int) -> list[str]:
        lines = pty_log.read_text(encoding="utf-8").splitlines() if pty_log.is_file() else []
        return [eval(x) for x in lines[n0:]]  # noqa: S307  (our own repr() lines)

    def n_sent() -> int:
        return len(pty_log.read_text(encoding="utf-8").splitlines()) if pty_log.is_file() else 0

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
            ctx = br.new_context(viewport={"width": 1920, "height": 1032})
            ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=base)
            page = ctx.new_page()
            page.set_default_timeout(60_000)
            r = Run(page, out, mock)

            def shot(name: str) -> None:
                page.screenshot(path=str(out / f"{name}.png"))
                r.n += 1
                print(f"  saved {name}.png")

            def term_state():
                return page.evaluate(BOTTOM_JS)

            def wait_prompt(timeout_s: float = 60) -> dict:
                t0 = time.time()
                while time.time() - t0 < timeout_s:
                    s = term_state()
                    if s and "INPUT LINE" in s["text"]:
                        return s
                    page.wait_for_timeout(400)
                raise TimeoutError("the fake Claude Code never showed its input line")

            def bottom_visible(label: str) -> None:
                page.wait_for_timeout(1200)                 # ResizeObserver -> fit -> pty resize -> redraw
                s = term_state()
                lines = [x for x in s["text"].split("\n")]
                last = next((x for x in reversed(lines) if x.strip()), "")
                check(f"{label}: terminal bottom inside the window", s["screen_bottom"] <= s["win_h"] + 0.5,
                      f"(bottom {s['screen_bottom']:.0f} px, window {s['win_h']} px, {s['cols']}x{s['rows']})")
                check(f"{label}: input line on the last rows", last.strip().startswith(">") or "got" in last
                      or "^C" in last or ">" in last, f"(last row {last.strip()[:60]!r})")
                check(f"{label}: the panel itself does not scroll (only the terminal does)", s["panel_scroll"] is False)
                if s["page_scroll"]:
                    print(f"  note {label}: the page left of the panel is taller than the window (not the panel)")

            def open_panel():
                page.goto(base + "/")
                wait_idle(page, 800)
                mark(page, "home_open").click()
                page.locator(".q-menu .q-item", has_text="fix682_panel").first.click()
                wait_idle(page, 1500)
                mark(page, "claude_btn").click()
                mark(page, "claude_term").wait_for(timeout=60_000)
                wait_prompt()
                bottom_visible("full HD 1920x1032")
                shot("panel_full_hd_1920x1032_input_line_at_bottom")
            r.step("open panel", open_panel)

            def small():
                page.set_viewport_size({"width": 1366, "height": 768})
                bottom_visible("1366x768")
                shot("panel_1366x768_input_line_visible")
                page.set_viewport_size({"width": 960, "height": 1040})
                bottom_visible("half screen 960x1040")
                shot("panel_half_screen_960x1040_input_line_visible")
                page.set_viewport_size({"width": 1366, "height": 600})
                bottom_visible("1366x600 (very low window)")
                shot("panel_1366x600_low_window_input_line_visible")
                page.set_viewport_size({"width": 1366, "height": 768})
                page.wait_for_timeout(1000)
            r.step("small windows", small)

            text = "first line C:\\Users\\me\\My Data\\JU02 map 1.ang\nsecond line D:\\a b\\c.txt\n"
            expect = "first line C:\\Users\\me\\My Data\\JU02 map 1.ang\rsecond line D:\\a b\\c.txt"

            def paste_with(label: str, keys: str | None) -> None:
                clipboard_set(text)
                page.evaluate("(t) => navigator.clipboard.writeText(t)", text)   # the browser's own clipboard too
                mark(page, "claude_term").click()
                n0 = n_sent()
                if keys:
                    page.keyboard.press(keys)
                else:
                    mark(page, "claude_term").click(button="right")
                    mark(page, "claude_ctx_paste").click()
                page.wait_for_timeout(1200)
                got = "".join(sent_since(n0))
                body = got.replace("\x1b[200~", "").replace("\x1b[201~", "")
                check(f"paste {label}: text arrives once, lines joined by CR (one paste)",
                      body == expect, f"(sent {got!r})")
                check(f"paste {label}: bracketed", got.startswith("\x1b[200~") and got.endswith("\x1b[201~"),
                      "(xterm.js brackets only when the program asked for it with ESC[?2004h)")
                page.keyboard.press("Enter")                 # the fake program counts the characters
                page.wait_for_timeout(500)

            def pasting():
                for lab, k in (("Ctrl+V", "Control+V"), ("Ctrl+Shift+V", "Control+Shift+V"),
                               ("Shift+Insert", "Shift+Insert"), ("right-click > Paste", None)):
                    paste_with(lab, k)
            r.step("paste", pasting)

            def select_rows() -> str:
                box = page.locator("[data-testid=claude_term] .xterm-screen").bounding_box()
                y = box["y"] + 60
                page.mouse.move(box["x"] + 10, y)
                page.mouse.down()
                page.mouse.move(box["x"] + box["width"] * 0.6, y + 40, steps=8)
                page.mouse.up()
                return page.evaluate("() => getElement(document.querySelector('[data-testid=claude_term]').id"
                                     ".replace('c', '')).terminal.getSelection()")

            def copying():
                for lab, k in (("Ctrl+C", "Control+C"), ("Ctrl+Shift+C", "Control+Shift+C"),
                               ("right-click > Copy", None)):
                    clipboard_set("before")
                    sel = select_rows()
                    n0 = n_sent()
                    if k:
                        page.keyboard.press(k)
                    else:
                        mark(page, "claude_term").click(button="right", position={"x": 200, "y": 80})
                        page.wait_for_timeout(500)
                        if lab == "right-click > Copy":
                            shot("panel_right_click_menu_copy_paste_with_selection")
                        mark(page, "claude_ctx_copy").click()
                    page.wait_for_timeout(800)
                    clip = clipboard_get()
                    same = bool(sel) and clip is not None and clip.replace("\r\n", "\n") == sel.replace("\r\n", "\n")
                    check(f"copy {lab}: selection on the Windows clipboard", same,
                          f"({len(sel)} chars selected)" + ("" if same
                                                            else f" clipboard {clip!r:.90} selection {sel!r:.90}"))
                    check(f"copy {lab}: nothing sent to Claude Code", not sent_since(n0), f"{sent_since(n0)!r}")
                # Ctrl+C without a selection interrupts
                mark(page, "claude_term").click()
                page.wait_for_timeout(300)
                n0 = n_sent()
                page.keyboard.press("Control+C")
                page.wait_for_timeout(800)
                check("Ctrl+C without a selection goes to the process as ^C", "\x03" in "".join(sent_since(n0)),
                      f"{sent_since(n0)!r}")
                # right-click without a selection: Copy greyed
                mark(page, "claude_term").click(button="right", position={"x": 200, "y": 120})
                page.wait_for_timeout(500)
                dis = mark(page, "claude_ctx_copy").get_attribute("aria-disabled")
                check("right-click without a selection: Copy greyed", dis == "true")
                shot("panel_right_click_menu_no_selection_copy_greyed")
                page.keyboard.press("Escape")
                page.wait_for_timeout(300)
                check("Escape closes the menu", mark(page, "claude_ctx_menu").count() == 0)
                page.wait_for_timeout(1000)
                shot("panel_after_copy_paste_and_interrupt")
            r.step("copy", copying)
            br.close()
    finally:
        srv.terminate()
        try:
            srv.wait(10)
        except subprocess.TimeoutExpired:
            srv.kill()
        slog.close()
        if saved_clip is not None:
            clipboard_set(saved_clip)
    if r is None:
        return 1
    bad = [c for c in checks if not c[1]]
    errs = [x for x in r.logs if "pageerror" in x]
    print(f"\n{r.n} screenshots in {out}; {len(r.failed)} failed steps; {len(bad)} failed checks of {len(checks)}; "
          f"{len(errs)} page errors")
    for f in r.failed:
        print("  FAILED", f)
    for c in bad:
        print("  CHECK FAILED", c[0], c[2])
    for x in r.logs:
        print("  ", x)
    return len(r.failed) + len(bad) + len(errs)


if __name__ == "__main__":
    sys.exit(main())
