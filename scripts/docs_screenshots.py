"""Screenshots for documentation.md (docs/img/), WITHOUT measurement data: the repository is public, so only the home
page, an empty project, Settings and menus are shown, never maps or images of samples.

Usage:  python scripts/docs_screenshots.py [--out docs/img] [--work projects/_docs_shots] [--port 8096]
Starts the GUI in browser mode with a fresh, empty projects folder and preferences, takes the pictures with one
Playwright browser (closed at the end) and stops the GUI. Exit code = number of failed steps.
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


# height the page needs so that nothing is scrolled or cut: the document, and every scrolling element's hidden part
_NEEDED_H = """() => {
  let h = document.documentElement.scrollHeight;
  for (const el of document.querySelectorAll('*')) {
    const cs = getComputedStyle(el);
    if (/(auto|scroll)/.test(cs.overflowY) && el.scrollHeight > el.clientHeight + 1)
      h = Math.max(h, window.innerHeight + el.scrollHeight - el.clientHeight);
  }
  return Math.ceil(h);
}"""
WIDTH, MIN_H, MAX_H = 1366, 768, 3200


class DocRun(Run):
    def fit(self) -> int:
        """Make the window as tall as the content (never shorter than 768 px), so a screenshot shows all of it."""
        h = self.page.viewport_size["height"]
        for _ in range(15):              # a dialog is at most 90 % of the window: grows ~10x slower than the window
            need = min(MAX_H, max(MIN_H, int(self.page.evaluate(_NEEDED_H))))
            if need <= h:
                break
            h = need
            self.page.set_viewport_size({"width": WIDTH, "height": h})
            self.page.wait_for_timeout(300)
        return h

    def shot(self, name: str, clip_marks: list[str] | None = None) -> None:
        """docs/img/<name>.png (no running number; documentation.md links these names): the whole page fitted to its
        content, or the box around the given elements (whole elements plus a margin); never cut through an element."""
        self.n += 1
        f = self.out / f"{name}.png"
        self.fit()
        if clip_marks:
            mark(self.page, clip_marks[0]).scroll_into_view_if_needed()
            self.page.wait_for_timeout(300)
            boxes = [b for b in (mark(self.page, m).bounding_box() for m in clip_marks) if b]
            print(f"    window {self.page.viewport_size['height']} px, boxes {[(round(b['y']), round(b['height'])) for b in boxes]}")
            pad = 12
            x0 = max(0, min(b["x"] for b in boxes) - pad)
            y0 = max(0, min(b["y"] for b in boxes) - pad)
            x1 = max(b["x"] + b["width"] for b in boxes) + pad
            y1 = max(b["y"] + b["height"] for b in boxes) + pad
            self.page.screenshot(path=str(f), clip={"x": x0, "y": y0, "width": x1 - x0, "height": y1 - y0},
                                 full_page=True)
        else:
            self.page.screenshot(path=str(f), full_page=True)
        self.page.set_viewport_size({"width": WIDTH, "height": MIN_H})
        print(f"  saved {f.name}")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8096)
    ap.add_argument("--out", default=str(REPO / "docs" / "img"))
    ap.add_argument("--work", default=str(REPO / "projects" / "_docs_shots"))
    a = ap.parse_args()
    out = Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)              # docs/img is kept: only its pictures are replaced
    work = empty_folder(safe_work_folder(a.work))
    mock = work / "dialogs.json"
    mock.write_text('{"queue": []}', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PYTEST")}
    env.update(PYTHONPATH=str(REPO / "python"), TI64_MOCK_DIALOGS=str(mock),
               TI64_PROJECTS_DIR=str(work / "projects"), TI64_PREFS=str(work / "prefs" / "preferences.json"))
    log = open(work / "server.log", "w", encoding="utf-8")  # noqa: SIM115
    srv = subprocess.Popen([sys.executable, "-m", "ti64app.gui", "--browser", "--no-show", "--port", str(a.port)],
                           cwd=REPO, env=env, stdout=log, stderr=subprocess.STDOUT)
    base = f"http://127.0.0.1:{a.port}"
    try:
        for _ in range(120):
            try:
                urllib.request.urlopen(base, timeout=1)  # noqa: S310
                break
            except Exception:  # noqa: BLE001
                time.sleep(0.5)
        from playwright.sync_api import sync_playwright

        with sync_playwright() as pw:
            br = pw.chromium.launch()
            page = br.new_page(viewport={"width": WIDTH, "height": MIN_H})
            page.set_default_timeout(30_000)
            r = DocRun(page, out, mock)

            def home():
                page.goto(base + "/")
                mark(page, "home_title").wait_for()
                page.wait_for_timeout(500)
                r.shot("home")
            r.step("home", home)

            def new_project():
                r.queue(str(work / "projects"))
                mark(page, "home_new").click()
                inp(page, "np_name").fill("Example")
                mark(page, "np_browse").click()
                page.wait_for_timeout(500)
                mark(page, "np_create").click()
                mark(page, "tab_files").wait_for()
                page.wait_for_timeout(800)
                r.shot("files_empty")
            r.step("files tab", new_project)

            def ebsd():
                mark(page, "tab_ebsd").click()
                wait_idle(page, 1000)
                r.shot("ebsd_no_map")
            r.step("ebsd tab", ebsd)

            def settings():
                mark(page, "settings_gear").click()
                mark(page, "settings_dialog").wait_for()
                page.wait_for_timeout(600)
                r.shot("settings_backend", ["settings_backend", "settings_ipf"])
                r.shot("settings_figure", ["settings_style"])
                page.keyboard.press("Escape")
            r.step("settings", settings)

            def help_menu():
                mark(page, "help_btn").click()
                mark(page, "help_menu").wait_for()
                page.wait_for_timeout(400)
                r.shot("help_menu")
                page.keyboard.press("Escape")
            r.step("help menu", help_menu)
            br.close()
    finally:
        srv.terminate()
        try:
            srv.wait(10)
        except subprocess.TimeoutExpired:
            srv.kill()
        log.close()
    print(f"{r.n} screenshots in {out}; {len(r.failed)} failed steps")
    for f in r.failed:
        print("  FAILED", f)
    return len(r.failed)


if __name__ == "__main__":
    sys.exit(main())
