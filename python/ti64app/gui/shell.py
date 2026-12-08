"""Top bar (home: New / Open Project; project: tabs Files | View | EBSD | Crack | Stitch, project name + menu centred,
save indicator, memory, Help menu, Feedback and the Settings gear on the right), the Settings dialog, project dialogs
(new, open, save copy), plain-language error notifications with "Open log", "Save report for Claude" (Help menu,
Feedback dialog, Ctrl+Shift+R) and the breadcrumb log of clicks / tabs / dialogs it contains."""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

from nicegui import ui

from .. import service
from ..backends import backend_status, get_backend
from ..project import Project, list_projects, projects_dir, recent_projects
from ..settings import (FigureStyle, IpfKeySetting, Paths, find_settings_file, load_settings, logs_dir,
                        preferences_path, save_preferences)
from . import dialogs
from .state import SAVE, STATE, autosave, current_project, log, open_project, plain_error
from .theme import apply_dark, apply_theme
from .tips import tip

TABS = [("Files", "/files", "folder"), ("View", "/view", "image_search"), ("EBSD", "/ebsd", "grain"),
        ("Crack", "/crack", "timeline"), ("Stitch", "/stitch", "view_module")]
DESKTOP: dict = {"request_open": None, "spawn": None, "set_title": None}    # filled by desktop.py


def error(e: BaseException, what: str = "") -> None:
    """Plain-language notification + full traceback in the log file."""
    from ..sample import SheetIncomplete  # noqa: PLC0415

    if isinstance(e, SheetIncomplete):                  # not an error: a value the user still has to enter
        sheet_missing(e.map_id, plain_error(e))
        return
    if type(e).__name__ == "MapFileMissing":            # moved data: offer Find missing (fix 6.8.8 item 12)
        file_missing(getattr(e, "map_id", None), str(e))
        return
    log.error("%s%s", f"{what}: " if what else "", e, exc_info=e)
    msg = (f"{what}: " if what else "") + plain_error(e)
    notify_actions(msg, [("Open log", "() => fetch('/api/ti64/open_log', {method: 'POST'})")], type="negative",
                   timeout=12, close_button="OK")


def notify_actions(msg: str, actions: list[tuple[str, str]], **kw) -> None:
    """Notification with action buttons (label, JS handler). ui.notification, not ui.notify: only the element turns
    ':handler' strings into functions, with ui.notify the buttons did nothing."""
    kw.setdefault("multi_line", True)
    ui.notification(msg, actions=[{"label": lab, "color": "white", ":handler": js} for lab, js in actions], **kw)


_LAST_SHEET_NOTE: dict[str, float] = {}


def sheet_missing(map_id: str, msg: str) -> None:
    """Something on the map sheet is missing for a step: say what and link straight to the sheet (Files tab with
    the file selected). The same message is not repeated within 30 s (redraws of a map would repeat it)."""
    import json  # noqa: PLC0415
    import time  # noqa: PLC0415

    now = time.monotonic()
    if now - _LAST_SHEET_NOTE.get(msg, -1e9) < 30:
        return
    _LAST_SHEET_NOTE[msg] = now
    notify_actions(msg, [("Open map sheet",
                          f"() => window.location.href = '/files?sel=' + encodeURIComponent({json.dumps(map_id)})")],
                   type="warning", timeout=10, close_button="Later", position="bottom-right")


def file_missing(map_id: str | None, msg: str) -> None:
    """A linked map file is missing: say so and offer 'Find missing' on the Files tab (data folder searched first)."""
    import json  # noqa: PLC0415

    log.warning("%s", msg)
    q = f"'/files?find=1' + '&sel=' + encodeURIComponent({json.dumps(map_id)})" if map_id else "'/files?find=1'"
    notify_actions(msg[:1].upper() + msg[1:], [("Find missing", f"() => window.location.href = {q}")],
                   type="warning", timeout=15, close_button="Later")


def bytes_h(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


# ---- breadcrumbs + shortcut (fix 4) ------------------------------------------------------------------------
# Every click on a button / tab / menu item / checkbox / select is sent to the server for the breadcrumb log of the
# report for Claude (label text, test id, page); Ctrl+Shift+R opens "Save report for Claude" (captured before the
# browser / WebView2 can reload the page).
_HOOK_JS = """<script>
if (!window.__ti64hooks) {
  window.__ti64hooks = true;
  document.addEventListener('click', (e) => {
    const el = e.target.closest('button, a, .q-tab, .q-item, .q-checkbox, .q-toggle, .q-radio, .q-field, ' +
                                '.q-expansion-item__container > .q-item, [role=button]');
    if (!el) return;
    const holder = el.closest('[data-testid]');
    const c = el.cloneNode(true);                       // label text without icon ligatures ('arrow_drop_down')
    c.querySelectorAll('.q-icon, .material-icons, i').forEach((n) => n.remove());
    c.querySelectorAll('*').forEach((n) => n.append(' '));          // 'Map' + 'pattern quality' apart
    const txt = (el.getAttribute('aria-label') || c.textContent || '').trim().replace(/\\s+/g, ' ').slice(0, 80);
    emitEvent('ti64_click', {text: txt, id: holder ? holder.getAttribute('data-testid') : '', page: location.pathname});
  }, true);
  document.addEventListener('keydown', (e) => {
    if (e.ctrlKey && e.shiftKey && (e.key === 'R' || e.key === 'r')) {
      e.preventDefault(); e.stopPropagation(); emitEvent('ti64_report', {});
    }
  }, true);
}
</script>"""


def _global_hooks(active: str | None) -> None:
    from .. import breadcrumbs as bc  # noqa: PLC0415

    bc.add("tab", f"opened the {active or 'home'} page")
    ui.add_head_html(_HOOK_JS)

    def clicked(e) -> None:
        a = e.args or {}
        bc.add("click", f"{a.get('page', '')}: '{a.get('text') or '?'}'" + (f" [{a['id']}]" if a.get("id") else ""))
    ui.on("ti64_click", clicked)
    ui.on("ti64_report", lambda _e: claude_report_dialog())


def gui_context() -> dict:
    """Where the user is, for the report: project tab, selected file, map tab of the EBSD tab."""
    p = current_project()
    if p is None:
        return {"tab": "home"}
    g = p.gui_state()
    fid = g.get("selected_file") if g.get("tab") != "/view" else (g.get("view_file") or g.get("view_source"))
    m = p.file(fid) if isinstance(fid, str) and p.file(fid) else None
    mt = g.get("mtab", {}).get(fid) if isinstance(g.get("mtab"), dict) and isinstance(fid, str) else None
    from ..sample import indexing_label  # noqa: PLC0415

    lab = indexing_label(m)
    return {"tab": g.get("tab"), "file": (f"{m.id}" + (f" '{m.display_name}'" if m.display_name else "")
                                          + f" ({Path(m.file).name}, {m.kind}"
                                          + (f", indexing {lab}" if lab else "") + ")" if m else fid),
            "map tab": {"alpha": "Map", "beta": "prior β"}.get(mt, mt) if g.get("tab") == "/ebsd" else None,
            "map kind shown": (g.get("layer", {}).get(fid) if isinstance(g.get("layer"), dict) and
                               isinstance(fid, str) else None)}


# ---- top bar ---------------------------------------------------------------------------------------------
def header(active: str | None = None) -> Project | None:
    """Draw the theme + top bar; returns the open project (None on the home page)."""
    apply_theme()
    _global_hooks(active)
    p = current_project()
    with ui.header().classes("ti-topbar items-center px-3 py-1 gap-2 no-wrap").mark("topbar"):
        if p is None:
            ui.button("New Project", icon="create_new_folder", on_click=new_project_dialog) \
                .props("color=white text-color=primary").mark("home_new")
            with ui.button("Open Project", icon="folder_open").props("color=white text-color=primary") \
                    .mark("home_open"):
                with ui.menu().props("auto-close"):
                    ui.menu_item("Browse for a project folder…", on_click=browse_open).mark("open_browse")
                    rec = recent_projects()
                    if rec:
                        ui.separator()
                        ui.label("Recent projects").classes("px-4 pt-2 text-xs ti-muted")
                    for r in rec:
                        ui.menu_item(f"{Path(r).name}   —   {r}", on_click=lambda r=r: request_open(r)) \
                            .mark(f"recent_{Path(r).name}")
                    others = [n for n in list_projects(projects_dir())
                              if str(projects_dir() / n) not in rec]
                    if others:
                        ui.separator()
                        ui.label(f"In {projects_dir()}").classes("px-4 pt-2 text-xs ti-muted")
                    for n in others[:15]:
                        ui.menu_item(n, on_click=lambda n=n: request_open(str(projects_dir() / n))) \
                            .mark(f"recent_{n}")
            ui.space()
            ui.label("Ti64 EBSD/BSE").classes("text-white text-lg font-semibold mr-2")
            right_tools()
            return None
        with ui.row().classes("gap-1 no-wrap items-center").style("flex: 1 1 0; min-width: 0"):
            for label, path, icon in TABS:
                b = ui.button(label, icon=icon, on_click=lambda path=path: ui.navigate.to(path)) \
                    .props("unelevated dense color=white text-color=secondary" if active == label
                           else "flat dense color=white") \
                    .classes("ti-tab" + (" active" if active == label else "")) \
                    .mark(f"tab_{label.lower()}")
                b.props(f'aria-current={"page" if active == label else "false"}')
        name = p.info().name
        with ui.button(name).props("flat no-caps color=white icon-right=expand_more") \
                .classes("text-lg font-semibold italic").style("flex: 0 1 auto; max-width: 34vw") \
                .tooltip(str(p.root)).mark("project_menu"):
            with ui.menu().props("auto-close"):
                ui.menu_item("New project…", on_click=new_project_dialog)
                ui.menu_item("Open project…", on_click=browse_open)
                for r in [r for r in recent_projects() if Path(r) != p.root][:6]:
                    ui.menu_item(f"Open {Path(r).name}", on_click=lambda r=r: request_open(r))
                ui.separator()
                ui.menu_item("Rename…", on_click=lambda: rename_dialog(p)).mark("rename_project")
                ui.menu_item("Save copy as…", on_click=lambda: save_copy_dialog(p)).mark("save_copy")
                ui.menu_item("Show project folder", on_click=lambda: _startfile(p.root))
                ui.separator()
                ui.menu_item("Close project", on_click=close_project).mark("close_project")
        with ui.row().classes("gap-2 no-wrap items-center justify-end").style("flex: 1 1 0; min-width: 0"):
            st = ui.label(SAVE.text).classes("text-sm text-white/90 truncate").mark("save_status")

            def upd_status():
                if st.text != SAVE.text:
                    st.text = SAVE.text
                    st.classes(replace="text-sm truncate " + ("text-amber-300" if SAVE.error else "text-white/90"))
            ui.timer(0.3, upd_status)
            right_tools(p)
    from .claude_panel import claude_drawer  # noqa: PLC0415

    claude_drawer(p)                        # the Claude panel (phase 6.8): a right drawer, the page shifts left
    return p


# ---- tooltips (fix 5): only on hover, after a short delay; hidden on mouse leave, click or key press -----------
TOOLTIP_DELAY_MS = 400
ui.tooltip.default_props(f"delay={TOOLTIP_DELAY_MS} hide-delay=0 transition-duration=100")
# a click / key press hides every tooltip and keeps them hidden (also one whose delay runs out after the click, e.g.
# under a context menu) until the mouse moves onto another element
TOOLTIP_JS = """
if (!window.ti64TipGuard) {
  window.ti64TipGuard = true;
  const st = document.createElement('style');
  st.textContent = 'body.ti-tips-off .q-tooltip { display: none !important; }';
  document.head.appendChild(st);
  let pressed = null;
  const off = (e) => { pressed = (e && e.target) || document.body; document.body.classList.add('ti-tips-off'); };
  window.ti64HideTooltips = () => off(null);
  document.addEventListener('pointerdown', off, true);
  document.addEventListener('keydown', off, true);
  window.addEventListener('blur', () => off(null));
  document.addEventListener('mouseover', (e) => {
    if (!pressed || pressed === document.body) { if (pressed) { pressed = e.target; } return; }
    if (!pressed.contains(e.target) && !e.target.contains(pressed)) {
      document.body.classList.remove('ti-tips-off'); pressed = null;
    }
  }, true);
}
"""


async def hide_tooltips() -> None:
    """Hide every tooltip shown now (before a window screenshot) and give the browser a frame to repaint."""
    import asyncio  # noqa: PLC0415

    try:                                            # not awaited: no answer needed (and none in the test client)
        ui.run_javascript("window.ti64HideTooltips && window.ti64HideTooltips()")
    except Exception:  # noqa: BLE001
        pass
    await asyncio.sleep(0.15)


def right_tools(p: Project | None = None) -> None:
    """Memory use (fix 3.1), Claude (phase 6.8, with a project open), Feedback (fix 3.2) and the Settings gear, right
    end of the top bar."""
    ui.add_body_html(f"<script>{TOOLTIP_JS}</script>")
    mem_lab = ui.label("").classes("text-xs text-white/90 whitespace-nowrap px-2 py-1 rounded cursor-help") \
        .mark("mem_use")
    with mem_lab:
        mem_tip = ui.tooltip("").classes("text-sm").style("white-space: pre-line")

    def upd_mem():
        from ..sysinfo import memory_status, memory_text  # noqa: PLC0415

        try:
            m = memory_status()
        except Exception:  # noqa: BLE001
            return
        short, tip_ = memory_text(m)
        mem_lab.text = short
        mem_tip.text = tip_
        mem_lab.classes(replace="text-xs whitespace-nowrap px-2 py-1 rounded cursor-help " +
                        ("bg-orange-500 text-white font-semibold" if m["warn"] else "text-white/90"))
    upd_mem()
    ui.timer(3.0, upd_mem)
    with ui.button(icon="help_outline").props("flat round color=white").mark("help_btn") \
            .props('aria-label="Help"'):           # no tooltip: it would cover the first menu item
        with ui.menu().props("auto-close").mark("help_menu"):
            with ui.menu_item(on_click=lambda: claude_report_dialog()).mark("help_report"):
                with ui.row().classes("items-center no-wrap gap-6 w-full"):
                    ui.label("Save report for Claude…")
                    ui.label("Ctrl+Shift+R").classes("text-xs ti-muted ml-auto")
            ui.menu_item("Feedback / GitHub issue…", on_click=feedback_dialog).mark("help_feedback")
            ui.separator()
            ui.menu_item("Open the reports folder", on_click=_open_reports).mark("help_reports_folder")
            ui.menu_item("Open the log folder", on_click=lambda: _startfile(logs_dir())).mark("help_logs")
    if p is not None:
        from .claude_panel import claude_button  # noqa: PLC0415

        claude_button(p)
    ui.button("Feedback", icon="feedback", on_click=feedback_dialog).props("flat dense no-caps color=white") \
        .mark("feedback_btn").tooltip("Report a bug, an idea or a question: GitHub issue, or a detailed report for "
                                      "Claude saved on this PC")
    ui.button(icon="settings", on_click=lambda: settings_dialog(current_project())) \
        .props("flat round color=white").tooltip("Settings").mark("settings_gear") \
        .props('aria-label="Settings"')


# ---- feedback (fix 3.2, fix 4) ------------------------------------------------------------------------------
def _open_reports() -> None:
    from ..report import REPORTS_DIR  # noqa: PLC0415

    REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    _startfile(REPORTS_DIR)


async def save_claude_report(description: str, category: str, shot: bytes | None) -> None:
    """Write reports/<date>_<category>.md + .json (+ .png) and say where (report.py)."""
    from nicegui import run  # noqa: PLC0415

    from .. import report  # noqa: PLC0415

    try:
        md, _js = await run.io_bound(report.save_report, description, category, gui_context(), current_project(),
                                     None, shot)
    except Exception as e:  # noqa: BLE001
        error(e, "Could not save the report")
        return
    import json as _json  # noqa: PLC0415

    notify_actions(f"Report saved: reports\\{md.name} (+ .json{' + .png' if shot else ''}) in the app folder. "
                   "Tell Claude: 'read the newest report'.",
                   [("Show in Explorer", f"() => fetch('/api/ti64/reveal?path=' + encodeURIComponent({_json.dumps(str(md))}),"
                                         " {method: 'POST'})")],
                   type="positive", timeout=15, close_button="OK")


# the unsent feedback text and type stay while the app runs (Feedback and 'Save report for Claude' share them):
# closing and reopening the dialog keeps the draft; it is cleared only after sending (fix 6.8.8 item 11, report 1815)
FEEDBACK_DRAFT: dict = {"text": "", "category": "bug"}
FEEDBACK_PLACEHOLDER = {
    "bug": "What happened, and what did you expect instead? Steps to reproduce help.",
    "idea": "What would you like the app to do, and why would it help you?",
    "question": "What would you like to know?",
}


def draft_bind(cat, desc) -> None:
    """Keep the dialog's type + text in FEEDBACK_DRAFT and the placeholder in step with the type."""
    def on_cat(e) -> None:
        FEEDBACK_DRAFT["category"] = e.value or "bug"
        desc._props["placeholder"] = FEEDBACK_PLACEHOLDER.get(e.value, FEEDBACK_PLACEHOLDER["bug"])
        desc.update()
    cat.on_value_change(on_cat)
    desc.on_value_change(lambda e: FEEDBACK_DRAFT.update(text=e.value or ""))


async def claude_report_dialog(description: str = "", category: str = "") -> None:
    """'Save report for Claude' (Help menu, Ctrl+Shift+R): one Markdown file + JSON twin in <app>/reports/ with the
    description, versions, system, where the user is, the last 30 UI actions, the recipe, every error since start,
    the last 200 log lines and the settings (report.py). Local only; paths shortened to file names."""
    from nicegui import run  # noqa: PLC0415

    from .. import breadcrumbs as bc  # noqa: PLC0415
    from .. import feedback as fb  # noqa: PLC0415

    bc.add("dialog", "Save report for Claude")
    await hide_tooltips()
    shot = await run.io_bound(fb.window_screenshot)
    with ui.dialog() as dlg, ui.card().classes("w-[40rem] max-w-full gap-2").mark("report_dialog"):
        with ui.row().classes("w-full items-center"):
            ui.label("Save report for Claude").classes("text-lg font-semibold")
            ui.space()
            ui.button(icon="close", on_click=dlg.close).props("flat round dense").props('aria-label="Close"')
        category = category or FEEDBACK_DRAFT["category"]
        cat = ui.toggle({"bug": "Bug", "idea": "Idea", "question": "Question"}, value=category) \
            .props("no-caps rounded unelevated toggle-color=primary").mark("rep_category")
        desc = ui.textarea("Description", value=description or FEEDBACK_DRAFT["text"],
                           placeholder=FEEDBACK_PLACEHOLDER.get(category, FEEDBACK_PLACEHOLDER["bug"])) \
            .classes("w-full").props("autogrow outlined autofocus").mark("rep_text")
        draft_bind(cat, desc)
        ui.label("Saved as ONE Markdown file (+ a JSON twin) in the 'reports' folder of the app, named "
                 "YYYY-MM-DD_HHMM_<category>.md; nothing is uploaded. It holds your text, app version and git commit, "
                 "backend and versions, OS / RAM / memory use, the open project, tab, file and map tab, your last 30 "
                 "actions, the recipe steps with timings, every error since the app started with its traceback, the "
                 "last 200 log lines and the settings. Paths are shortened to file names; no measurement data.") \
            .classes("text-xs ti-muted").mark("rep_info")
        with ui.row().classes("items-center gap-1"):
            shot_cb = ui.checkbox("Save a screenshot of this window next to the report", value=shot is not None) \
                .mark("rep_screenshot").tooltip("The window as it was when you opened this dialog (the dialog is not "
                                                "in it). Saved only on this PC.")
            if shot is None:
                shot_cb.disable()
                ui.label("(only in the desktop app window)").classes("text-xs ti-muted")

        async def save():
            dlg.close()
            await save_claude_report(desc.value or "", cat.value, shot if shot_cb.value else None)
            FEEDBACK_DRAFT.update(text="", category="bug")             # sent: the draft is done
        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancel", on_click=dlg.close).props("flat")
            ui.button("Save report", icon="save", on_click=save).mark("rep_save")
    dlg.open()


async def feedback_dialog() -> None:
    """Description + category; app version, backend, OS and the last 100 log lines are added (paths shortened to
    file names, issues are public). The window screenshot is taken now (before the dialog covers it) but only
    included when ticked. 'Save report for Claude' writes the detailed local report instead (report.py)."""
    import webbrowser  # noqa: PLC0415

    from nicegui import run  # noqa: PLC0415

    from .. import __version__  # noqa: PLC0415
    from .. import feedback as fb  # noqa: PLC0415
    from ..sysinfo import system_summary  # noqa: PLC0415

    from .. import breadcrumbs as bc  # noqa: PLC0415

    bc.add("dialog", "Feedback")
    await hide_tooltips()                              # fix 5: the hover tooltip of 'Feedback' was in every screenshot
    shot = await run.io_bound(fb.window_screenshot)
    s = load_settings()
    p = current_project()
    backend = p.info().backend if p else s.backend
    lines = fb.log_tail()
    sysi = system_summary()
    with ui.dialog() as dlg, ui.card().classes("w-[40rem] max-w-full gap-2").mark("feedback_dialog"):
        with ui.row().classes("w-full items-center"):
            ui.label("Feedback").classes("text-lg font-semibold")
            ui.space()
            ui.button(icon="close", on_click=dlg.close).props("flat round dense").props('aria-label="Close"')
        cat = ui.toggle({"bug": "Bug", "idea": "Idea", "question": "Question"},
                        value=FEEDBACK_DRAFT["category"]) \
            .props("no-caps rounded unelevated toggle-color=primary").mark("fb_category")
        desc = ui.textarea("Description", value=FEEDBACK_DRAFT["text"],
                           placeholder=FEEDBACK_PLACEHOLDER[FEEDBACK_DRAFT["category"]]) \
            .classes("w-full").props("autogrow outlined").mark("fb_text")

        draft_bind(cat, desc)
        ui.label(f"Added automatically: app {__version__}, backend {backend}, {sysi['os']}, Python {sysi['python']}, "
                 f"{sysi['ram']} RAM and the last {len(lines)} log lines with every path shortened to its file "
                 "name.").classes("text-xs ti-muted").mark("fb_info")
        with ui.expansion("Show the log lines that are added").classes("w-full text-sm").mark("fb_log"):
            ui.code("\n".join(lines) or "(no log yet)").classes("w-full text-xs") \
                .style("max-height: 14rem; overflow: auto")
        with ui.row().classes("items-center gap-1"):
            shot_cb = ui.checkbox("Add a screenshot of this window", value=False).mark("fb_screenshot") \
                .tooltip("Off by default: GitHub issues are public. Shows the window as it was when you pressed "
                         "Feedback (this dialog is not in it).")
            if shot is None:
                shot_cb.disable()
                ui.label("(only in the desktop app window)").classes("text-xs ti-muted")
        ui.label(f"GitHub: {s.feedback.repo_url} (editable in Settings, section 'Feedback'). 'Save report for Claude' "
                 "writes a detailed report to the app's 'reports' folder on this PC instead (not public).") \
            .classes("text-xs ti-muted break-all")

        def report() -> dict:
            return fb.build_report(desc.value or "", cat.value, backend, lines, sysi)

        def described() -> bool:
            if (desc.value or "").strip():
                return True
            ui.notify("Describe the problem or idea first (the text box in this dialog).", type="warning")
            return False

        def github():
            if not described():
                return
            r = report()
            webbrowser.open(fb.github_issue_url(s.feedback.repo_url, r))
            FEEDBACK_DRAFT.update(text="", category="bug")             # sent: the draft is done
            if shot_cb.value and shot:
                z = fb.write_zip(logs_dir().parent / "feedback", r, shot)
                _reveal(z)
                ui.notify(f"GitHub opens in your browser. Drag {z.name} (selected in the Explorer window) into the "
                          "issue to add the screenshot.", type="info", multi_line=True, timeout=12000)
            else:
                ui.notify("GitHub opens in your browser with the title and text filled in; check it and press "
                          "'Submit new issue' there.", type="info", multi_line=True)
            dlg.close()

        async def for_claude():
            dlg.close()
            await save_claude_report(desc.value or "", cat.value, shot if shot_cb.value else None)
            FEEDBACK_DRAFT.update(text="", category="bug")             # sent: the draft is done
        with ui.row().classes("w-full justify-end gap-2"):
            ui.button("Cancel", on_click=dlg.close).props("flat")
            ui.button("Save report for Claude", icon="save", on_click=for_claude).props("outline") \
                .mark("fb_claude").tooltip("Ctrl+Shift+R anywhere in the app. Written to the app's 'reports' folder "
                                           "on this PC, with the last actions, errors and log (not uploaded)")
            ui.button("Open GitHub issue", icon="open_in_new", on_click=github).mark("fb_github")
    dlg.open()


def _reveal(path: Path) -> None:
    """Explorer window with the file selected."""
    import subprocess  # noqa: PLC0415

    try:
        subprocess.Popen(["explorer", "/select,", str(path)])  # noqa: S603, S607
    except Exception as e:  # noqa: BLE001
        log.warning("cannot open Explorer: %s", e)


def _startfile(path: Path) -> None:
    try:
        os.startfile(str(path))          # noqa: S606  (Windows Explorer)
    except Exception as e:  # noqa: BLE001
        error(e)


# ---- open / new / copy / close ---------------------------------------------------------------------------
def request_open(root: str | Path) -> None:
    """Open a project: brings its window to the front if it is open in another window, opens a new window if this
    one already shows another project (desktop app), else opens it here."""
    root = Path(root)
    if not (root / "project.json").is_file():
        ui.notify(f"{root} is not a Ti64 project folder (no project.json).", type="warning")
        return
    try:
        handled = DESKTOP["request_open"](root) if DESKTOP["request_open"] else "here"
        if handled == "focused":
            ui.notify(f"{root.name} is already open in another window; brought it to the front.")
            return
        if handled == "spawned":
            ui.notify(f"Opening {root.name} in a new window…")
            return
        p = open_project(root)
        if DESKTOP["set_title"]:
            DESKTOP["set_title"](p)
        tab = p.gui_state().get("tab") or "/files"
        ui.navigate.to(tab)
    except Exception as e:  # noqa: BLE001
        error(e, "Could not open the project")


async def browse_open() -> None:
    d = await dialogs.pick_folder("Open a Ti64 project folder", str(projects_dir()))
    if d:
        request_open(d)


def close_project() -> None:
    if DESKTOP.get("release"):
        DESKTOP["release"]()
    STATE["project"] = None
    ui.navigate.to("/")


def new_project_dialog() -> None:
    with ui.dialog() as dlg, ui.card().classes("w-[34rem] max-w-full gap-3"):
        ui.label("New project").classes("text-lg font-semibold")
        ui.label("A project folder holds the recipe, sample sheets and results. Your data files stay where they "
                 "are: they are linked, never copied.").classes("text-sm ti-muted")
        name = ui.input("Project name").classes("w-full").props("autofocus").mark("np_name")
        with ui.row().classes("w-full items-end no-wrap gap-2"):
            where = ui.input("Location", value=str(projects_dir())).classes("grow").mark("np_where")

            async def browse():
                d = await dialogs.pick_folder("Where to create the project", where.value)
                if d:
                    where.value = d
            ui.button("Browse…", icon="folder", on_click=browse).props("outline").mark("np_browse")
        hint = ui.label().classes("text-xs ti-muted")
        for w in (name, where):
            w.on_value_change(lambda: hint.set_text(f"Creates {Path(where.value) / (name.value or '…')}"))

        def create():
            n = (name.value or "").strip()
            if not n or any(c in n for c in '<>:"/\\|?*'):
                ui.notify("Enter a project name (no < > : \" / \\ | ? *).", type="warning")
                return
            try:
                p = autosave(Project.create, n, base=Path(where.value), backend=load_settings().backend)
            except Exception as e:  # noqa: BLE001
                error(e, "Could not create the project")
                return
            dlg.close()
            request_open(p.root)
        name.on("keydown.enter", create)
        with ui.row().classes("w-full justify-end"):
            ui.button("Cancel", on_click=dlg.close).props("flat")
            ui.button("Create project", icon="check", on_click=create).mark("np_create")
    dlg.open()


def rename_dialog(p: Project) -> None:
    """Rename the project (report 1905): its display name, and its folder only if the user says so. File links,
    recipe, caches, undo history and the recent-projects list keep working (Project.rename)."""
    old_name = p.info().name
    with ui.dialog() as dlg, ui.card().classes("w-[36rem] max-w-full gap-3").mark("rename_dialog"):
        ui.label("Rename project").classes("text-lg font-semibold")
        name = ui.input("New name", value=old_name).classes("w-full").props("autofocus").mark("rename_name")
        ui.label("The folder of the project:").classes("text-sm")
        folder = ui.radio({"keep": f"keep the folder name ({p.root.name})",
                           "rename": "rename the folder too"}, value="keep").props("dense").classes("text-sm") \
            .mark("rename_folder")
        preview = ui.label().classes("text-xs ti-muted break-all").mark("rename_preview")

        def upd(_=None):
            try:
                new_dir = p.root.parent / p.folder_name_for(name.value or "")
            except ValueError:
                new_dir = None
            if folder.value == "rename" and new_dir is not None:
                preview.text = (f"Folder: {p.root} → {new_dir}" + ("  (exists already: choose another name)"
                                if new_dir.exists() and new_dir != p.root else ""))
            else:
                preview.text = f"Folder stays {p.root}"
        name.on_value_change(upd)
        folder.on_value_change(upd)
        upd()

        def go():
            new = (name.value or "").strip()
            if not new:
                ui.notify("Enter a name.", type="warning")
                return
            try:
                q = autosave(service.rename_project, p, new, folder.value == "rename")
            except Exception as e:  # noqa: BLE001
                error(e, "Could not rename the project")
                return
            dlg.close()
            moved = q.root != p.root
            if moved:
                STATE["project"] = str(q.root)
                try:
                    from . import desktop  # noqa: PLC0415

                    if desktop.WIN.get("locked") is not None:
                        desktop.WIN["locked"] = q.root
                except Exception:  # noqa: BLE001
                    pass
            if DESKTOP["set_title"]:
                DESKTOP["set_title"](q)
            ui.notify(f"Project renamed to {new}" + (f"; folder {q.root}" if moved else ""), type="positive")
            ui.navigate.reload()
        name.on("keydown.enter", go)
        with ui.row().classes("w-full justify-end"):
            ui.button("Cancel", on_click=dlg.close).props("flat")
            ui.button("Rename", icon="drive_file_rename_outline", on_click=go).mark("rename_go")
    dlg.open()


def save_copy_dialog(p: Project) -> None:
    with ui.dialog() as dlg, ui.card().classes("w-[34rem] max-w-full gap-3"):
        ui.label("Save copy as…").classes("text-lg font-semibold")
        ui.label("Duplicates the project (linked files, recipe, sample sheets, results) to try other settings. "
                 "The cache and the undo history are not copied.").classes("text-sm ti-muted")
        name = ui.input("Name of the copy", value=f"{p.info().name}_copy").classes("w-full").mark("copy_name")
        where = ui.input("Location", value=str(p.root.parent)).classes("w-full")

        async def browse():
            d = await dialogs.pick_folder("Where to put the copy", where.value)
            if d:
                where.value = d

        def go():
            try:
                q = autosave(p.save_copy, Path(where.value) / name.value.strip(), name.value.strip())
                dlg.close()
                ui.notify(f"Copy saved: {q.root}", type="positive")
                request_open(q.root)
            except Exception as e:  # noqa: BLE001
                error(e, "Could not save the copy")
        with ui.row().classes("w-full justify-end"):
            ui.button("Browse…", icon="folder", on_click=browse).props("outline")
            ui.space()
            ui.button("Cancel", on_click=dlg.close).props("flat")
            ui.button("Save copy", icon="content_copy", on_click=go).mark("copy_go")
    dlg.open()


def check_interrupted(p: Project) -> None:
    """If the app closed while a step was running, say so and offer to rerun it."""
    it = p.interrupted()
    if not it:
        return
    with ui.dialog().props("persistent") as dlg, ui.card().classes("w-[30rem] max-w-full"):
        ui.label("A step was interrupted").classes("text-lg font-semibold")
        ui.label(f"The app closed while '{it['op']}' {it.get('params', {}).get('map_id', '')} was running "
                 f"(started {it.get('started', '?')}). Its results were not saved.").classes("text-sm")

        async def rerun():
            dlg.close()
            from nicegui import run  # noqa: PLC0415

            n = ui.notification(f"Re-running {it['op']}…", spinner=True, timeout=None)
            try:
                p.clear_interrupted()
                await run.io_bound(service.run, p, it["op"], it["params"], it.get("backend"))
                ui.notify(f"{it['op']} finished", type="positive")
                ui.navigate.reload()
            except Exception as e:  # noqa: BLE001
                error(e, f"{it['op']} failed")
            finally:
                n.dismiss()

        def dismiss():
            p.clear_interrupted()
            dlg.close()
        with ui.row().classes("w-full justify-end"):
            ui.button("Dismiss", on_click=dismiss).props("flat").mark("interrupted_dismiss")
            ui.button("Rerun step", icon="replay", on_click=rerun).mark("interrupted_rerun")
    dlg.open()


# ---- Settings dialog --------------------------------------------------------------------------------------
CMAPS = ["viridis", "turbo", "jet", "plasma", "inferno", "cividis", "gray", "parula"]     # parula: MATLAB only
IPF_KEYS = ["ipfHKLKey", "ipfTSLKey", "ipfHSVKey", "ipfSpotKey"]
DIRECTIONS = ["X", "Y", "Z", "build", "custom"]


def _phase_settings(s, save) -> None:
    """Lattice of the parent β phase that the prior-β reconstruction adds to maps without a β phase (fix 6.7.1)."""
    with ui.column().classes("ti-card w-full p-3 gap-1").mark("settings_phases"):
        ui.label("Parent β phase (prior-β reconstruction)").classes("font-semibold")
        ui.label("Raw APEX exports of α-only scans have no β phase. The reconstruction then adds Ti (beta) (cubic "
                 "m-3m) with this lattice parameter; maps with a β phase use the file's own. Each reconstruction "
                 "records the value it used.").classes("text-xs ti-muted")
        n = ui.number("β lattice parameter a [Å]", value=s.phases.beta_lattice_a, step=0.01, min=2.5, max=4.0,
                      format="%.3f").classes("w-56").props("dense").mark("settings_beta_lattice")

        def upd(e):
            if e.value is None:
                return
            s.phases.beta_lattice_a = float(e.value)
            save()
        n.on_value_change(upd)


def _elastic_settings(s, save) -> None:
    """Single-crystal elastic constants (phase 6.7): default preset per phase, every preset's constants editable (GPa),
    source and DOI shown; 'Reset' brings back the literature values."""
    from ..elastic import DEFAULT_PRESETS, ElasticSettings  # noqa: PLC0415

    with ui.column().classes("ti-card w-full p-3 gap-1").mark("settings_elastic"):
        ui.label("Elastic constants (single crystal, GPa)").classes("font-semibold")
        ui.label("Used by 'Elastic properties' (EBSD tab): Young's modulus from texture. The defaults are used unless "
                 "a step chooses another preset; every result records the constants it used.") \
            .classes("text-xs ti-muted")
        es = s.elastic
        for ph in ("alpha", "beta"):
            names = [k for k, v in es.presets.items() if v.phase == ph]
            sel = ui.select(names, value=getattr(es, f"default_{ph}"), label=f"default for {'α' if ph == 'alpha' else 'β'}") \
                .classes("w-full").props("dense options-dense").mark(f"elastic_default_{ph}")

            def set_default(e, ph=ph):
                setattr(s.elastic, f"default_{ph}", e.value)
                save()
            sel.on_value_change(set_default)
        for name, pr in es.presets.items():
            with ui.expansion(name).classes("w-full").props("dense").mark("elastic_preset"):
                fields = ["C11", "C12", "C44"] + (["C33", "C13", "C66"] if pr.symmetry == "hexagonal" else [])
                with ui.row().classes("w-full gap-2"):
                    for fld in fields:
                        n = ui.number(fld, value=getattr(pr, fld), step=0.1, format="%.1f").props("dense") \
                            .classes("w-24").mark(f"elastic_{fld}")

                        def upd(e, name=name, fld=fld):
                            if e.value is None:
                                return
                            setattr(s.elastic.presets[name], fld, float(e.value))
                            save()
                        n.on_value_change(upd)
                ui.label(f"{pr.source}" + (f" — doi:{pr.doi}" if pr.doi else "")).classes("text-xs break-all")
                if pr.note:
                    ui.label(pr.note).classes("text-xs ti-muted")

        def reset():
            s.elastic = ElasticSettings()
            save("Elastic constants reset to the literature values (reopen Settings to see them).")
        ui.button("Reset to the literature values", icon="restart_alt", on_click=reset).props("flat dense no-caps") \
            .mark("elastic_reset").tooltip(f"{len(DEFAULT_PRESETS)} presets: Fisher & Renken 1964 (default α), "
                                           "Rossin 2023, Wielewski 2017; Ti15Mo (default β) and LCB (Olejňák 2023)")


CLAUDE_MODELS = {"": "Claude Code's default", "opus": "Opus (newest)", "sonnet": "Sonnet (newest)",
                 "haiku": "Haiku (newest, fastest)", "fable": "Fable (newest, most capable)"}


def _claude_settings(s, save) -> None:
    """Settings > Claude panel (phase 6.8): the model Claude Code uses in the panel, where claude.exe is."""
    with ui.column().classes("ti-card w-full p-3 gap-1").mark("settings_claude"):
        ui.label("Claude panel").classes("font-semibold")
        ui.label("The 'Claude' button in the top bar runs your own Claude Code next to the app, signed in with your "
                 "Claude account; it shares your plan's usage limits with your other Claude Code sessions.") \
            .classes("text-xs ti-muted")
        opts = dict(CLAUDE_MODELS)
        if s.claude.model and s.claude.model not in opts:
            opts[s.claude.model] = s.claude.model
        with ui.row().classes("w-full items-end gap-2 no-wrap"):
            model = ui.select(opts, value=s.claude.model, label="model", new_value_mode="add-unique") \
                .classes("w-64").props("dense").mark("claude_model") \
                .tooltip("An alias picks the newest model of that family; you can also type a full model name. "
                         "Takes effect when Claude starts again ('Restart' in the panel header).")
            path = ui.input("claude.exe (empty = found on PATH)", value=s.claude.claude_path).classes("grow") \
                .props("dense").mark("claude_path")

        def upd(_=None):
            s.claude.model = (model.value or "").strip()
            s.claude.claude_path = (path.value or "").strip()
            save("Claude panel: the change applies when Claude starts again ('Restart' in the panel header).")
        model.on_value_change(upd)
        path.on("blur", upd)

        def guide_again():
            s.claude.guide_done = False
            save("The first-use guide shows the next time the Claude panel opens.")
        ui.button("Show the first-use guide again", icon="help_outline", on_click=guide_again) \
            .props("flat dense no-caps").mark("claude_guide_again")


def _scale_bar_settings(s, save) -> None:
    """Settings > Scale bar (phase 6.7 fix 2, report 1925_idea): the default of every NEW scale bar on a map or image
    (style, bar length, corner, size, opacity), with a preview drawn by the same code as the map and the exports.
    Scale bars already placed keep theirs (Legend layout menu in the map toolbar of the EBSD tab)."""
    import base64  # noqa: PLC0415
    import io  # noqa: PLC0415

    from ..legends import DEFAULT_OPACITY, SCALE_BAR_STYLES  # noqa: PLC0415
    from ..settings import ScaleBarSettings  # noqa: PLC0415

    sbs = s.figure.scale_bar_style
    corners = {"bottom-left": "bottom left", "bottom-right": "bottom right", "top-left": "top left",
               "top-right": "top right"}
    with ui.column().classes("ti-card w-full p-3 gap-1").mark("settings_scale_bar"):
        ui.label("Scale bar (default for every new map, image and export)").classes("font-semibold")
        with ui.row().classes("w-full no-wrap gap-3 items-start"):
            with ui.column().classes("gap-1 grow"):
                # fix 6.8.4 item 6: 'none' = new maps and images start without a scale bar (Settings.figure.scale_bar)
                style = ui.radio({"none": "None (no scale bar)", **SCALE_BAR_STYLES},
                                 value=sbs.style if s.figure.scale_bar else "none").props("dense").classes("text-sm") \
                    .mark("set_sb_style")
                with ui.row().classes("items-end gap-2"):
                    length = ui.number("bar length [µm]", value=sbs.length_um, min=0, step=1, format="%.4g") \
                        .props("dense clearable debounce=600").classes("w-36").mark("set_sb_length") \
                        .tooltip("Empty = automatic nice length (1 / 2 / 5 × 10ⁿ µm); the label follows it")
                    corner = ui.select(corners, value=sbs.corner, label="corner").props("dense").classes("w-36") \
                        .mark("set_sb_corner")
                    size = ui.number("auto length (1 = up to 18 % of the map)", value=sbs.size, min=0.2, max=4,
                                     step=0.1) \
                        .props("dense debounce=600").classes("w-52").mark("set_sb_size")
                with ui.row().classes("w-full items-center no-wrap gap-2"):
                    ui.label("box opacity").classes("text-xs w-20")
                    op = ui.slider(min=0, max=1, step=0.05, value=sbs.opacity if sbs.opacity is not None
                                   else DEFAULT_OPACITY[sbs.style]).props("dense label").classes("grow") \
                        .mark("set_sb_opacity")
            prev = ui.image().classes("w-64 shrink-0 rounded").style("background: #6f9a8a") \
                .mark("set_sb_preview").tooltip("Preview: drawn by the same code as the map view and the exports")
        ui.label("Drag a scale bar on the map to move it; its blue corner sets the longest automatic bar. Text "
                 "size in points, font, box and which arrows: the 'Style…' button of the legend layout menu of the "
                 "map toolbar ('Save as default' there). 'MTEX with axes' labels the arrows with the map axes of the "
                 "map sheet (Files tab, 'Map axes'; default x, y, z): z into the page is a circled cross. Preview: "
                 "enlarged (2.5 px per point); on the map the size follows the text size in points.").classes("text-xs ti-muted")

        def draw():
            # fix 6.8.2: the bar on a mock 200 um map at its real proportion (sizes in points of the printed figure)
            from PIL import Image  # noqa: PLC0415

            from ..legends import compose, default_item  # noqa: PLC0415

            W, H, map_um = 440, 260, 100.0
            sb = s.figure.scale_bar_style
            it = default_item("scale_bar").model_copy(update={
                "style": sb.style, "length_um": sb.length_um, "opacity": sb.opacity, "frame": "image",
                "w": 0.22 * (sb.size or 1), "anchor": {"bottom-left": "bl", "bottom-right": "br", "top-left": "tl",
                                                       "top-right": "tr"}.get(sb.corner, "bl")})
            im = compose(Image.new("RGB", (W, H), (111, 154, 138)), [it], map_um / W,
                         {"pt_um": 2.5 * map_um / W})       # enlarged: 2.5 px per point
            buf = io.BytesIO()
            im.save(buf, "PNG")
            prev.set_source("data:image/png;base64," + base64.b64encode(buf.getvalue()).decode())

        def upd(_=None, style_changed: bool = False):
            s.figure.scale_bar = style.value != "none"
            new_style = style.value if style.value != "none" else s.figure.scale_bar_style.style
            opacity = None if style_changed else float(op.value)     # a new style starts at its own opacity
            if opacity is not None and abs(opacity - DEFAULT_OPACITY[new_style]) < 1e-9:
                opacity = None
            try:
                s.figure.scale_bar_style = ScaleBarSettings(
                    style=new_style, length_um=float(length.value) if length.value else None, corner=corner.value,
                    size=float(size.value or 1), opacity=opacity)
            except Exception as ex:  # noqa: BLE001
                error(ex)
                return
            if opacity is None:
                op.value = DEFAULT_OPACITY[new_style]
            save()
            draw()
            prev.set_visibility(s.figure.scale_bar)
        style.on_value_change(lambda e: upd(style_changed=True))
        for w in (length, corner, size):
            w.on_value_change(upd)
        op.on("change", lambda e: upd())
        draw()
        prev.set_visibility(s.figure.scale_bar)


def settings_dialog(p: Project | None) -> None:
    """Every change is saved immediately (preferences file; backend switch per project, undoable)."""
    s = load_settings()
    status = backend_status()
    with ui.dialog() as dlg, ui.card().classes("w-[46rem] max-w-full max-h-[90vh] gap-2").mark("settings_dialog"):
        with ui.row().classes("w-full items-center"):
            ui.label("Settings").classes("text-xl font-semibold")
            ui.space()
            ui.label("Changes are saved immediately.").classes("text-xs ti-muted")
            ui.button(icon="close", on_click=dlg.close).props("flat round dense").props('aria-label="Close"')
        with ui.scroll_area().classes("w-full").style("height: min(70vh, 640px)"):
            with ui.column().classes("w-full gap-3 pr-3"):
                _settings_body(s, status, p)
    dlg.open()


def _settings_body(s, status, p: Project | None) -> None:
    def save(msg: str = "") -> None:
        try:
            autosave(save_preferences, s)
            if msg:
                ui.notify(msg, type="positive")
        except Exception as e:  # noqa: BLE001
            error(e, "Settings not saved")

    with ui.column().classes("ti-card w-full p-3 gap-1").mark("settings_backend"):
        ui.label("Analysis backend").classes("font-semibold")
        avail = {n: n for n, r in status.items() if not r}
        cur = (p.info().backend if p else s.backend)
        radio = ui.radio(avail, value=cur if cur in avail else next(iter(avail), None)).props("inline") \
            .mark("backend")
        for n, r in status.items():
            if r:
                ui.label(f"{n}: unavailable — {r}").classes("text-sm text-amber-800")
            else:
                running = n == "matlab" and getattr(get_backend(n), "running", False)
                ui.label(f"{n}: available" + (" (engine running)" if running else "")).classes("text-sm text-green-800")
        if p:
            ui.label(f"Project {p.info().name} uses {p.info().backend}. New steps use the backend chosen here; "
                     "existing results keep their backend label and stay current (undoable).").classes("text-xs ti-muted")
        if "matlab" in status:
            def on_gl(e):
                s.matlab.software_opengl = bool(e.value)
                save("MATLAB will start with " + ("software" if e.value else "hardware")
                     + " OpenGL the next time its engine starts (restart the app to apply it now).")
            ui.checkbox("MATLAB: software OpenGL (-softwareopengl)", value=s.matlab.software_opengl,
                        on_change=on_gl).mark("matlab_softgl").tooltip(
                "Starts the MATLAB engine without the graphics card driver. The engine only draws invisible figures "
                "to files, so this costs no speed; use it if MATLAB crashes while drawing (crash copies in "
                "logs/matlab/ of the app folder).")

        def on_backend(e):
            s.backend = e.value
            save()
            if p:
                try:
                    n = autosave(service.switch_backend, p, e.value)
                    ui.notify(f"Backend {e.value} for new steps; existing results keep their backend and stay "
                              "current.", type="positive")
                except Exception as ex:  # noqa: BLE001
                    error(ex)
        radio.on_value_change(on_backend)

    with ui.column().classes("ti-card w-full p-3 gap-1").mark("settings_ipf"):
        ui.label("IPF colour key per phase (shared by both renderers)").classes("font-semibold")
        for phase in list(s.figure.ipf):
            k = s.figure.ipf[phase]
            with ui.row().classes("items-center gap-2 w-full"):
                ui.label(phase).classes("w-24")
                kk = ui.select(IPF_KEYS, value=k.key, label="key").classes("w-36").tooltip(tip("ipf_key"))
                dd = ui.select(DIRECTIONS, value=k.direction, label="reference direction").classes("w-40") \
                    .tooltip(tip("ipf_dir"))
                cv = [ui.number(c, value=v, step=0.1).classes("w-20")
                      for c, v in zip("xyz", k.custom_vector or (0.0, 0.0, 1.0))]
                kif = ui.checkbox("key in figure", value=k.key_in_figure)

                def upd(_=None, phase=phase, kk=kk, dd=dd, cv=cv, kif=kif):
                    s.figure.ipf[phase] = IpfKeySetting(key=kk.value, direction=dd.value, key_in_figure=kif.value,
                                                        custom_vector=tuple(float(c.value or 0) for c in cv)
                                                        if dd.value == "custom" else None)
                    save()
                for w in (kk, dd, kif, *cv):
                    w.on_value_change(upd)
        ui.label("build = the build direction of the map sheet; custom = vector in the map frame (x right, y down).") \
            .classes("text-xs ti-muted")

    with ui.column().classes("ti-card w-full p-3 gap-1").mark("settings_style"):
        ui.label("Figure style").classes("font-semibold")
        f = s.figure
        with ui.row().classes("items-end gap-2"):
            cms = ui.select(CMAPS, value=f.colormap_scalar, label="colour map CI / IQ / fit").classes("w-48")
            cmk = ui.select(CMAPS, value=f.colormap_kam, label="colour map KAM").classes("w-40")
            lw = ui.number("boundary line width [pt]", value=f.boundary_line_width, step=0.25, min=0.1).classes("w-44")
            bc = ui.input("boundary colour", value=f.boundary_color).classes("w-32")
        with ui.row().classes("items-end gap-2"):
            width = ui.number("figure width [cm]", value=f.width_cm, step=0.5, min=1).classes("w-40")
            dpi = ui.number("resolution [DPI]", value=f.dpi, step=50, min=72).classes("w-36")
        # fix 6.8.1 item 5: default colour of not-indexed points (each map can choose its own in 'Map colours')
        ni_now = f.not_indexed_color or "white"
        with ui.row().classes("items-end gap-2"):
            ni = ui.select({"black": "black", "white": "white", "grey": "grey", "transparent": "transparent",
                            "custom": "custom colour"}, value="custom" if ni_now.startswith("#") else ni_now,
                           label="not-indexed points (default)").classes("w-56").mark("settings_ni_color") \
                .tooltip("Colour of not-indexed measurements on screen and in every export, by both backends, for "
                         "maps that do not choose their own (EBSD tab, section 'Map colours')")
            ni_c = ui.color_input("custom", value=ni_now if ni_now.startswith("#") else "#ff00ff", preview=True) \
                .classes("w-36").mark("settings_ni_custom")
            ni_c.set_visibility(ni.value == "custom")
        # fix 6.8.2 items 1, 11: prior-beta maps, defaults (each map can choose its own in 'Map colours')
        with ui.row().classes("items-end gap-2"):
            un = ui.select({"grey": "grey", "black": "black", "white": "white", "transparent": "hidden (transparent)",
                            "alpha_ipf": "α IPF colours"}, value=f.untransformed_color if f.untransformed_color in (
                                "grey", "black", "white", "transparent", "alpha_ipf") else "grey",
                           label="prior β maps: untransformed α (default)").classes("w-64") \
                               .mark("settings_untransformed").tooltip(
                    "How the prior-β maps (parent IPF, fit, variant, packet) draw alpha grains the reconstruction gave "
                    "no parent, on screen and in exports, by both backends")
            fn = ui.checkbox("fill removed noise from its grain", value=f.filled_noise).mark("settings_filled_noise")

        def ni_choice() -> str:
            ni_c.set_visibility(ni.value == "custom")
            if ni.value == "custom":
                c = (ni_c.value or "").strip()
                return c if c.startswith("#") and len(c) == 7 else s.figure.not_indexed_color
            return ni.value or "white"

        def upd_style(_=None):
            try:
                s.figure = FigureStyle.model_validate({**s.figure.model_dump(), **dict(
                    colormap_scalar=cms.value, colormap_kam=cmk.value, boundary_line_width=float(lw.value or 1),
                    boundary_color=bc.value or "k", scale_bar=s.figure.scale_bar, width_cm=float(width.value or 12),
                    dpi=int(dpi.value or 600), not_indexed_color=ni_choice(), untransformed_color=un.value or "grey",
                    filled_noise=bool(fn.value))})
            except Exception as e:  # noqa: BLE001
                error(e)
                return
            save()
        for w in (cms, cmk, lw, bc, width, dpi, ni, ni_c, un, fn):
            w.on_value_change(upd_style)
        ui.label("parula is a MATLAB colour map: not available in pymtex, which draws viridis instead.") \
            .classes("text-xs ti-muted")

    _scale_bar_settings(s, save)

    # fix 6.8.4 items 2, 5: theme of the app window; dependent results follow a changed map
    with ui.column().classes("ti-card w-full p-3 gap-1").mark("settings_app"):
        ui.label("App").classes("font-semibold")
        with ui.row().classes("items-center gap-3"):
            ui.label("Theme").classes("text-sm w-16")
            th = ui.toggle({"system": "System (Windows)", "light": "Light", "dark": "Dark"}, value=s.theme) \
                .props("no-caps rounded unelevated toggle-color=primary dense").mark("settings_theme")
        ui.label("The colours of the app window, its dialogs and the Claude panel. Maps, figures and exports keep "
                 "their own colours (white figure backgrounds stay white). System follows the Windows setting "
                 "(Settings > Personalisation > Colours).").classes("text-xs ti-muted")

        def on_theme(e):
            s.theme = e.value or "system"
            save()
            apply_dark(s.theme)
        th.on_value_change(on_theme)
        au = ui.checkbox("Update dependent results automatically", value=s.auto_update).mark("settings_auto_update")
        ui.label("When a step changes a map (cleanup, scratch repair, load again), the results that depend on it — "
                 "reconstruction, grains, KAM / GROD / GOS / GND, grain size, texture, elastic properties — run again "
                 "with their own settings, with progress. Off: they are marked stale and the EBSD tab shows an "
                 "'Update' button above Export.").classes("text-xs ti-muted")

        def on_au(e):
            s.auto_update = bool(e.value)
            save()
        au.on_value_change(on_au)
    _claude_settings(s, save)

    with ui.column().classes("ti-card w-full p-3 gap-1").mark("settings_paths"):
        ui.label("Paths (this machine)").classes("font-semibold")
        tf = find_settings_file()
        ui.label(f"TOML: {tf or 'none found'}; preferences: {preferences_path()}; logs: {logs_dir()}") \
            .classes("text-xs ti-muted break-all")
        toml_paths = Paths(**(tomllib.loads(tf.read_text(encoding="utf-8")).get("paths", {}) if tf else {}))
        pw = {}
        for k in Paths.model_fields:
            with ui.row().classes("w-full no-wrap items-end gap-1"):
                pw[k] = ui.input(k, value=getattr(s.paths, k)).classes("grow").mark(k)

                async def browse(k=k):
                    d = await dialogs.pick_folder(f"Choose {k}", pw[k].value)
                    if d:
                        pw[k].value = d
                ui.button(icon="folder", on_click=browse).props("flat round dense").tooltip("Browse…")

        def upd_paths(_=None):
            changed = {k: w.value for k, w in pw.items() if (w.value or "") != getattr(toml_paths, k)}
            try:
                autosave(save_preferences, s, paths=changed)
            except Exception as e:  # noqa: BLE001
                error(e)
        for w in pw.values():
            w.on("blur", upd_paths)
            w.on("keydown.enter", upd_paths)

    _phase_settings(s, save)
    _elastic_settings(s, save)

    with ui.column().classes("ti-card w-full p-3 gap-1").mark("settings_feedback"):
        ui.label("Feedback").classes("font-semibold")
        repo = ui.input("GitHub repository (issues)", value=s.feedback.repo_url).classes("w-full").mark("fb_repo")

        def upd_fb(_=None):
            s.feedback.repo_url = (repo.value or "").strip() or "https://github.com/matejvondracek/ti64-app"
            save()
        repo.on("blur", upd_fb)
        repo.on("keydown.enter", upd_fb)
        ui.label("Used by 'Open GitHub issue' in the Feedback dialog (top bar). Reports for Claude go to the app's "
                 "'reports' folder (Help menu, '?' in the top bar).").classes("text-xs ti-muted")

    if p:
        with ui.column().classes("ti-card w-full p-3 gap-1").mark("settings_disk"):
            ui.label(f"Project disk use — {p.root}").classes("font-semibold")
            lab = ui.label().classes("text-sm").mark("disk_use")

            def show_use():
                u = p.disk_usage()
                lab.text = (f"total {bytes_h(u['total'])}: results {bytes_h(u['outputs'])}, cache {bytes_h(u['cache'])}, "
                            f"undo history {bytes_h(u['history'])}, maps / figures {bytes_h(u['maps'])}")
            show_use()

            def clear():
                n = p.clear_cache()
                show_use()
                ui.notify(f"Cache cleared ({bytes_h(n)} freed). Cached results are rebuilt from the recipe when "
                          "needed.", type="positive")
            ui.button("Clear cache", icon="delete_sweep", on_click=clear).props("outline").mark("clear_cache")
            ui.label("The cache holds coloured map tiles, viewer layers and scratch copies; results and the recipe "
                     "are kept.").classes("text-xs ti-muted")
