"""Claude panel (phase 6.8): your own Claude Code in a terminal on the right of the window.

- The "Claude" button next to Feedback opens / closes the panel; the page shifts left (a Quasar right drawer, like the
  History panel of the EBSD tab). Drag its left edge to resize it. It stays open across tabs: the Claude Code process
  belongs to the app (TERMS, one per project), not to the page, and each page re-attaches to it and replays its output.
- First use (or when Claude Code is missing / signed out) shows a short guide: is Claude Code installed and signed in,
  "Test connection", and that the panel shares usage limits with your other Claude Code sessions.
- The terminal runs `claude` with only the ti64 tools (ti64app.claude_chat.launch); Claude's analyses are recipe steps
  tagged "by Claude" in the History and can be undone there.
- The panel header shows the token use of the chat (from Claude Code's transcript) and "New chat".
- Copy / paste (fix 6.8.2): Ctrl+C with a selection, Ctrl+V, Ctrl+Shift+C / V, Shift+Insert and a right-click menu;
  the Windows clipboard is read and written on the Python side (see CLIP_JS). The terminal re-fits to the panel.
The rest of the app never needs Claude Code.
"""
from __future__ import annotations

import asyncio
import logging
import threading
import time
from pathlib import Path

from nicegui import run as ng_run
from nicegui import ui

from .theme import add_style

from .. import claude_chat as cc
from ..settings import load_settings, save_preferences
from .state import GuiState, autosave

log = logging.getLogger("ti64app.gui.claude")
MAX_CHARS = 2_000_000              # terminal output kept for re-attaching a page (about a long chat's screens)
_STATUS: dict = {"t": 0.0, "value": None}


PASTE_MARKS = ("\x1b[200~", "\x1b[201~")


def clean_paste(text: str) -> str:
    """Clipboard text for the terminal (fix 6.8.2 item 9). xterm.js' paste() then turns line ends into Enter (CR) and
    wraps the text in bracketed-paste marks when Claude Code asked for them, so a multi-line text arrives as ONE paste
    and is not submitted line by line. Here: no NULs and no paste marks inside the text (they would end the bracketed
    paste early and let the rest run as typed keys); every line end is LF; a trailing line end is dropped (it would
    submit the prompt)."""
    s = (text or "").replace("\x00", "")
    for m in PASTE_MARKS:
        s = s.replace(m, "")
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    return s.rstrip("\n")


def clipboard_get() -> str | None:
    """Text on the Windows clipboard ('' when it holds no text); None when there is no Windows clipboard (then the page
    uses the browser's clipboard). The app's server runs on the user's PC in both the desktop window and --browser
    mode, so this is the same clipboard the user sees; it needs no WebView2 clipboard permission."""
    try:
        import ctypes  # noqa: PLC0415
        from ctypes import wintypes  # noqa: PLC0415

        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    except (ImportError, AttributeError, OSError):
        return None
    u32.GetClipboardData.restype = wintypes.HANDLE
    k32.GlobalLock.argtypes, k32.GlobalLock.restype = [wintypes.HGLOBAL], ctypes.c_void_p
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    if not _open_clipboard(u32):
        return None
    try:
        h = u32.GetClipboardData(13)                     # CF_UNICODETEXT
        if not h:
            return ""
        ptr = k32.GlobalLock(h)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            k32.GlobalUnlock(h)
    finally:
        u32.CloseClipboard()


def clipboard_set(text: str) -> bool:
    """Put text on the Windows clipboard; False when that is not possible (no Windows, clipboard busy)."""
    try:
        import ctypes  # noqa: PLC0415
        from ctypes import wintypes  # noqa: PLC0415

        u32, k32 = ctypes.windll.user32, ctypes.windll.kernel32
    except (ImportError, AttributeError, OSError):
        return False
    k32.GlobalAlloc.argtypes, k32.GlobalAlloc.restype = [wintypes.UINT, ctypes.c_size_t], wintypes.HGLOBAL
    k32.GlobalLock.argtypes, k32.GlobalLock.restype = [wintypes.HGLOBAL], ctypes.c_void_p
    k32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    k32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    u32.SetClipboardData.argtypes, u32.SetClipboardData.restype = [wintypes.UINT, wintypes.HANDLE], wintypes.HANDLE
    s = (text or "").replace("\r\n", "\n").replace("\n", "\r\n")        # Windows text: CRLF line ends
    buf = ctypes.create_unicode_buffer(s)
    n = ctypes.sizeof(buf)
    h = k32.GlobalAlloc(0x0002, n)                                     # GMEM_MOVEABLE
    if not h:
        return False
    ptr = k32.GlobalLock(h)
    if not ptr:
        k32.GlobalFree(h)
        return False
    ctypes.memmove(ptr, buf, n)
    k32.GlobalUnlock(h)
    if not _open_clipboard(u32):
        k32.GlobalFree(h)
        return False
    try:
        u32.EmptyClipboard()
        if not u32.SetClipboardData(13, h):                            # the clipboard owns h only on success
            k32.GlobalFree(h)
            return False
        return True
    finally:
        u32.CloseClipboard()


def _open_clipboard(u32) -> bool:
    for _ in range(20):                                  # another program may hold it for a moment
        if u32.OpenClipboard(None):
            return True
        time.sleep(0.02)
    return False


# Copy / paste in the terminal (fix 6.8.2 item 9). xterm.js sends Ctrl+C / Ctrl+V to the process as ^C / ^V, so:
# - Ctrl+C or Ctrl+Shift+C with a selection copies it (and clears the selection, like Windows Terminal); Ctrl+C
#   without a selection still goes to Claude Code (interrupt). The text goes to the Windows clipboard from Python
#   ('claude_copy') and, where the page may, to navigator.clipboard too.
# - Ctrl+V / Ctrl+Shift+V / Shift+Insert: xterm.js leaves the key to the browser, whose own paste event reaches
#   xterm.js' paste handler (bracketed paste, line ends as one paste). If no paste event comes within 150 ms (the
#   WebView2 window or a headless browser gives none), the page asks Python ('claude_paste'), which reads the Windows
#   clipboard and calls term.paste() with it.
# - Right-click: a small menu Copy / Paste (Copy greyed without a selection) instead of the browser's menu.
CLIP_JS = r"""
(function attach(n) {
  const el = getElement(%(id)s);
  const t = el && el.terminal;
  if (!t || !t.textarea) { if (n < 100) setTimeout(() => attach(n + 1), 100); return; }
  if (el.ti64Clip) return;
  el.ti64Clip = true;
  const box = el.$el;
  const copySel = () => {
    const s = t.getSelection();
    if (!s) return false;
    emitEvent('claude_copy', s);
    try { if (navigator.clipboard) navigator.clipboard.writeText(s).catch(() => {}); } catch (e) {}
    return true;
  };
  const askPaste = () => { emitEvent('claude_paste', %(id)s); };
  // the browser's paste event (Ctrl+V, Ctrl+Shift+V, Shift+Insert): the same clean-up as clean_paste() in Python,
  // then xterm.js' paste() (bracketed paste, line ends as CR)
  const clean = (s) => (s || '').replace(/\x00/g, '').split('\x1b[200~').join('').split('\x1b[201~').join('')
    .replace(/\r\n?/g, '\n').replace(/\n+$/, '');
  let pasted = 0;
  t.textarea.addEventListener('paste', (ev) => {
    pasted = Date.now();
    const d = ev.clipboardData;
    if (!d) return;                                  // let xterm.js handle it
    ev.preventDefault();
    ev.stopImmediatePropagation();
    const s = clean(d.getData('text/plain'));
    if (s) t.paste(s); else askPaste();             // no text from the browser: ask Python's clipboard
  }, true);
  const pasteSoon = () => { const t0 = Date.now(); setTimeout(() => { if (pasted < t0) askPaste(); }, 150); };
  const keyOf = (ev) => {
    const k = (ev.key || '').length === 1 ? ev.key.toLowerCase() : '';
    return /^[a-z]$/.test(k) ? k : ({KeyC: 'c', KeyV: 'v'}[ev.code] || k);
  };
  t.attachCustomKeyEventHandler((ev) => {
    if (ev.type !== 'keydown') return true;
    if (ev.shiftKey && !ev.ctrlKey && !ev.altKey && ev.key === 'Insert') { pasteSoon(); return false; }
    if (!ev.ctrlKey || ev.altKey || ev.metaKey) return true;
    const k = keyOf(ev);
    if (k === 'c' && (ev.shiftKey || t.hasSelection())) {
      ev.preventDefault();
      if (copySel()) t.clearSelection();
      return false;
    }
    if (k === 'v') { pasteSoon(); return false; }    // no preventDefault: the browser's paste event goes to xterm.js
    return true;
  });
  // right-click menu
  let menu = null;
  const close = () => { if (menu) { menu.remove(); menu = null; } };
  const item = (label, keys, testid, enabled, fn) => {
    const d = document.createElement('div');
    d.dataset.testid = testid;
    d.className = 'ti64-ctx-item' + (enabled ? '' : ' ti64-ctx-off');
    d.innerHTML = '<span></span><span class="ti64-ctx-keys"></span>';
    d.children[0].textContent = label;
    d.children[1].textContent = keys;
    d.setAttribute('aria-disabled', enabled ? 'false' : 'true');
    d.addEventListener('mousedown', (e) => { e.preventDefault(); e.stopPropagation(); });
    d.addEventListener('click', (e) => { e.stopPropagation(); if (!enabled) return; close(); fn(); t.focus(); });
    return d;
  };
  box.addEventListener('contextmenu', (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    close();
    const has = t.hasSelection();
    menu = document.createElement('div');
    menu.className = 'ti64-ctx';
    menu.dataset.testid = 'claude_ctx_menu';
    menu.appendChild(item('Copy', 'Ctrl+C', 'claude_ctx_copy', has, () => { copySel(); }));
    menu.appendChild(item('Paste', 'Ctrl+V', 'claude_ctx_paste', true, askPaste));
    document.body.appendChild(menu);
    const r = menu.getBoundingClientRect();
    menu.style.left = Math.max(4, Math.min(ev.clientX, window.innerWidth - r.width - 4)) + 'px';
    menu.style.top = Math.max(4, Math.min(ev.clientY, window.innerHeight - r.height - 4)) + 'px';
  }, true);
  document.addEventListener('mousedown', (e) => { if (menu && !menu.contains(e.target)) close(); }, true);
  document.addEventListener('keydown', (e) => { if (menu && e.key === 'Escape') close(); }, true);
  window.addEventListener('blur', close);
  window.addEventListener('resize', close);
  // fix 6.8.2 item 10: re-fit rows / cols whenever the panel's terminal area changes size (window, drawer width,
  // header wrapping); xterm.js then reports the new size and Claude Code redraws with its input line at the bottom
  let tm = null;
  const fit = () => {
    if (box.clientWidth < 60 || box.clientHeight < 40) return;   // panel closed / not laid out yet
    try { el.fit_addon.fit(); } catch (e) {}
  };
  new ResizeObserver(() => { clearTimeout(tm); tm = setTimeout(fit, 60); }).observe(box);
})(0);
"""
CLIP_CSS = """
.ti64-ctx { position: fixed; z-index: 9000; min-width: 150px; padding: 4px 0; background: #2b2b2b; color: #eee;
  border: 1px solid #555; border-radius: 4px; box-shadow: 0 4px 14px rgba(0,0,0,.45); font: 13px system-ui, sans-serif;
  user-select: none; }
.ti64-ctx-item { display: flex; justify-content: space-between; gap: 24px; padding: 5px 12px; cursor: pointer; }
.ti64-ctx-item:hover { background: #3d3d3d; }
.ti64-ctx-item.ti64-ctx-off { color: #777; cursor: default; }
.ti64-ctx-item.ti64-ctx-off:hover { background: transparent; }
.ti64-ctx-keys { color: #999; }
.ti64-ctx-off .ti64-ctx-keys { color: #666; }
"""


def clip_js(element_id: int) -> str:
    return CLIP_JS % {"id": int(element_id)}


def claude_status(force: bool = False) -> dict:
    """claude_chat.status(), cached for 10 min (it runs two small subprocesses)."""
    if force or _STATUS["value"] is None or time.time() - _STATUS["t"] > 600:
        _STATUS.update(value=cc.status(), t=time.time())
    return _STATUS["value"]


class Term:
    """One Claude Code process in a pseudo-terminal (pywinpty), with its output log for the pages attached to it."""

    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.proc = None
        self.chunks: list[str] = []
        self.base = 0                  # characters dropped from the front of the log
        self.size = 0
        self.lock = threading.Lock()
        self.exited = False
        self.error = ""
        self.session_id = ""

    @property
    def end(self) -> int:
        return self.base + self.size

    def since(self, pos: int) -> tuple[str, int]:
        """Output after absolute position `pos` and the new position (from the oldest kept, if pos was dropped)."""
        with self.lock:
            if pos >= self.end:
                return "", pos
            text = "".join(self.chunks)
            start = max(0, pos - self.base)
            return text[start:], self.end

    def _append(self, s: str) -> None:
        with self.lock:
            self.chunks.append(s)
            self.size += len(s)
            if self.size > MAX_CHARS:
                text = "".join(self.chunks)
                cut = len(text) - MAX_CHARS // 2
                self.chunks = [text[cut:]]
                self.base += cut
                self.size = len(text) - cut

    def start(self, cols: int, rows: int) -> None:
        from winpty import PtyProcess  # noqa: PLC0415  (pywinpty, Windows)

        spec = cc.launch(self.root, cols, rows)
        self.session_id = spec["session_id"]
        self.exited, self.error = False, ""
        self.proc = PtyProcess.spawn(spec["argv"], cwd=spec["cwd"], env=spec["env"], dimensions=(rows, cols))
        log.info("Claude panel started for %s (session %s, %s)", self.root.name, self.session_id,
                 "resumed" if spec["resume"] else "new")
        threading.Thread(target=self._reader, name=f"claude-pty-{self.root.name}", daemon=True).start()

    def _reader(self) -> None:
        p = self.proc
        while True:
            try:
                s = p.read(65536)
            except EOFError:
                break
            except Exception as e:  # noqa: BLE001
                self.error = f"{type(e).__name__}: {e}"
                break
            if s:
                self._append(s)
        self.exited = True
        self._append("\r\n\x1b[90m[Claude Code ended. Press 'Restart' in the panel header to start it again.]"
                     "\x1b[0m\r\n")

    def alive(self) -> bool:
        return self.proc is not None and not self.exited and self.proc.isalive()

    def write(self, data: str) -> None:
        if self.alive():
            try:
                self.proc.write(data)
            except Exception:  # noqa: BLE001
                pass

    def resize(self, cols: int, rows: int) -> None:
        if self.alive() and cols > 10 and rows > 3:
            try:
                self.proc.setwinsize(rows, cols)
            except Exception:  # noqa: BLE001
                pass

    def stop(self) -> None:
        if self.proc is not None and self.proc.isalive():
            try:
                self.proc.terminate(force=True)
            except Exception:  # noqa: BLE001
                pass
        self.exited = True


TERMS: dict[str, Term] = {}


def term_for(root: Path) -> Term:
    k = str(Path(root).resolve())
    if k not in TERMS:
        TERMS[k] = Term(Path(root))
    return TERMS[k]


def stop_all() -> None:
    """App shutdown: end every Claude Code process the panel started."""
    for t in TERMS.values():
        t.stop()


GUIDE = ("The Claude panel runs your own Claude Code in a terminal next to the app, signed in with your Claude account. "
         "It shares the usage limits of your Claude plan with your other Claude Code sessions (terminal, desktop app, "
         "IDE). Claude can only use the app's analysis tools here (list files, load, cleanup, grains, prior-β "
         "reconstruction, grain size, texture, elastic, export, read results): no shell, no file editing, no web. "
         "Everything it runs appears in the History as a step 'by Claude' and can be undone. It asks you in the "
         "terminal before undoing steps, overwriting a file or starting a run of about a minute or more.")
TRUST_NOTE = ("The first time, Claude Code asks whether you trust the project's chat folder: choose 'Yes, I trust this "
              "folder' with the arrow keys and press Enter.")


def panel_open(p) -> bool:
    return bool(GuiState(p).get("claude_open"))


def toggle(p) -> None:
    gs = GuiState(p)
    gs.set("claude_open", not bool(gs.get("claude_open")))
    if PANELS.get("drawer") is not None and not PANELS["drawer"].is_deleted:
        PANELS["drawer"].value = bool(gs.get("claude_open"))
        if gs.get("claude_open") and PANELS.get("refresh"):
            ui.timer(0.05, PANELS["refresh"], once=True)


PANELS: dict = {}
# fix 6.8.1 item 15 (report 2207): Anthropic's trademark guidelines (anthropic.com/legal/trademark-guidelines) allow
# their logos "only in materials we approve beforehand", so the button keeps a neutral chat icon (Material Icons)
CHAT_ICON = "forum"
# fix 6.8.1: requests of the ti64 MCP server to this window (ti64app.bridge). Pages register what only they can do:
# BRIDGE_HOOKS["map_rect"] = (element, async fn() -> {left, top, width, height, dpr} of the map view) by the EBSD tab
BRIDGE_HOOKS: dict = {}


async def handle_bridge(p) -> None:
    """Answer the MCP server's pending requests for this project (called by a timer on every project page)."""
    from .. import bridge  # noqa: PLC0415

    bridge.heartbeat(p.root)
    for rid, req in bridge.pending(p.root):
        try:
            out = await _bridge_one(p, rid, req.get("kind"), req.get("args") or {})
        except Exception as e:  # noqa: BLE001
            log.exception("bridge request %s failed", req.get("kind"))
            out = {"error": f"{type(e).__name__}: {e}"}
        bridge.answer(p.root, rid, out)


async def _bridge_one(p, rid: str, kind: str, args: dict) -> dict:
    from .. import feedback  # noqa: PLC0415

    if kind == "map_screenshot":
        h = BRIDGE_HOOKS.get("map_rect")
        if not h or h[0].is_deleted:
            return {"error": "the EBSD tab is not open in the app window"}
        r = await h[1]()
        if not r:
            return {"error": "the map view is not shown (Map / prior β tab of the EBSD tab)"}
        png = await ng_run.io_bound(feedback.region_screenshot, r, r.get("dpr", 1.0))
        if not png:
            return {"error": "the app runs in a browser (no desktop window to capture)"}
        out = Path(p.root) / "chat" / "bridge" / f"{rid}.png"
        out.write_bytes(png)
        return {"png": str(out), "map_id": r.get("map_id"), "rect": r}
    if kind == "save_report":
        from .. import report  # noqa: PLC0415
        from .shell import gui_context  # noqa: PLC0415

        shot = await ng_run.io_bound(feedback.window_screenshot) if args.get("screenshot") else None
        desc = (str(args.get("description") or "").strip()
                + "\n\n(written by the Claude panel with the save_report tool, after asking the user)")
        md, _js = await ng_run.io_bound(report.save_report, desc, args.get("category") or "bug",
                                        {**gui_context(), "written by": "the Claude panel"}, p, None, shot)
        ui.notify(f"Claude saved a report: reports\\{md.name}" + (" (with a screenshot)" if shot else ""),
                  type="info")
        return {"report": str(md), "screenshot": bool(shot)}
    return {"error": f"unknown request {kind!r}"}


def claude_drawer(p) -> None:
    """The right drawer of a project page (call at page level, after the header)."""
    gs = GuiState(p)
    st = load_settings()
    width = max(320, min(1400, int(st.claude.panel_width or 560)))
    drawer = ui.right_drawer(value=bool(gs.get("claude_open")), fixed=True, bordered=True) \
        .props(f"width={width} breakpoint=0 behavior=desktop").classes("p-0").mark("claude_panel") \
        .style("background: #1e1e1e")
    PANELS["drawer"] = drawer
    term = term_for(p.root)
    view: dict = {"pos": 0, "x": None, "started_here": False}

    with drawer:
        # resize handle on the left edge (drag): the width is saved in Settings
        handle = ui.element("div").classes("absolute top-0 left-0 h-full z-10").mark("claude_resize") \
            .style("width: 6px; cursor: ew-resize; background: transparent")
        # the width goes to Python with NiceGUI's emitEvent (a DOM CustomEvent's detail does not reach .on())
        ui.on("claude_resize", lambda e: resize_to(int(e.args)), throttle=0.08)
        ui.on("claude_resize_end", lambda e: save_width(int(e.args)))
        ui.run_javascript(f"""
            (function attach(n) {{ const h = getHtmlElement({handle.id});
              if (!h) {{ if (n < 50) setTimeout(() => attach(n + 1), 100); return; }}
              if (h.dataset.ti64Resize) return;
              h.dataset.ti64Resize = '1';
              const w = (ev) => Math.round(window.innerWidth - ev.clientX);
              h.addEventListener('pointerdown', (ev) => {{ ev.preventDefault(); h.setPointerCapture(ev.pointerId);
                const mv = (m) => emitEvent('claude_resize', w(m));
                const up = (u) => {{ h.removeEventListener('pointermove', mv); h.removeEventListener('pointerup', up);
                  emitEvent('claude_resize_end', w(u)); }};
                h.addEventListener('pointermove', mv); h.addEventListener('pointerup', up); }}); }})(0);""")
        # fix 6.8.2 item 10: the panel is a flex column of the drawer's height (never the viewport's): the header keeps
        # one line, the terminal area takes the rest (flex 1, min-height 0) and xterm.js re-fits its rows to it, so
        # Claude Code's input line at the bottom stays visible in any window size; older output scrolls in the terminal
        add_style(CLIP_CSS)
        with ui.column().classes("w-full h-full no-wrap gap-0").style("color: #ddd; overflow: hidden") \
                .mark("claude_panel_col"):
            with ui.row().classes("w-full items-center no-wrap gap-1 px-2 py-1") \
                    .style("background: #2b2b2b; flex: 0 0 auto"):
                ui.icon(CHAT_ICON, size="20px").classes("text-orange-300")
                ui.label("Claude").classes("font-semibold")
                tokens = ui.label("").classes("text-xs grow truncate").style("color: #aaa; cursor: help; min-width: 0") \
                    .mark("claude_tokens")
                with tokens:
                    ui.tooltip(cc.TOKENS_TIP).classes("text-sm").style("max-width: 34rem").mark("claude_tokens_tip")
                ui.button("New chat", icon="add_comment", on_click=lambda: new_chat()) \
                    .props("flat dense no-caps no-wrap size=sm color=white").classes("shrink-0").mark("claude_new") \
                    .tooltip("Start a new conversation (the current one stays in the chat folder as a readable copy)")
                restart_btn = ui.button(icon="restart_alt", on_click=lambda: restart()) \
                    .props("flat round dense size=sm color=white").mark("claude_restart") \
                    .tooltip("Restart Claude Code (resumes this chat)")
                ui.button(icon="close", on_click=lambda: toggle(p)).props("flat round dense size=sm color=white") \
                    .mark("claude_close").tooltip("Close the panel (Claude Code keeps running)")
            # the guide may scroll in a low window; the terminal box fills this exactly and never makes it scroll
            body = ui.column().classes("w-full no-wrap gap-0") \
                .style("flex: 1 1 0; min-height: 0; overflow-x: hidden; overflow-y: auto").mark("claude_body")

    def resize_to(w: int) -> None:
        w = max(320, min(1400, w))
        drawer.props(f"width={w}")
        if view["x"] is not None and not view["x"].is_deleted:
            view["x"].fit()

    def save_width(w: int) -> None:
        s = load_settings()
        s.claude.panel_width = max(320, min(1400, w))
        try:
            autosave(save_preferences, s)
        except Exception:  # noqa: BLE001
            pass

    async def show() -> None:
        body.clear()
        stt = await ng_run.io_bound(claude_status)
        if not stt["installed"] or not stt["logged_in"] or not load_settings().claude.guide_done:
            guide(stt)
            return
        try:
            import winpty  # noqa: F401, PLC0415
        except ImportError:
            with body:
                ui.label("The terminal needs the package pywinpty: in the ti64 environment run "
                         "'pip install pywinpty', then restart the app.").classes("text-sm p-3")
            return
        terminal()

    def guide(stt: dict) -> None:
        with body, ui.column().classes("w-full gap-2 p-3 text-sm").style("color: #eee").mark("claude_guide"):
            ui.label("Claude in this app").classes("text-lg font-semibold")
            ui.label(GUIDE).classes("text-sm")
            with ui.column().classes("w-full gap-1 p-2 rounded").style("background: #2b2b2b"):
                ok = lambda b: ("check_circle", "text-green-400") if b else ("cancel", "text-red-400")  # noqa: E731
                for label, good in ((f"Claude Code installed{' (' + stt['version'] + ')' if stt['version'] else ''}",
                                     stt["installed"]),
                                    ("Signed in" + (f" with your Claude account ({stt['auth_method']}"
                                                    f"{', plan ' + str(stt['plan']) if stt['plan'] else ''})"
                                                    if stt["logged_in"] else ""), stt["logged_in"])):
                    ic, cl = ok(good)
                    with ui.row().classes("items-center gap-2 no-wrap"):
                        ui.icon(ic).classes(cl)
                        ui.label(label).mark("claude_check")
                if stt["message"]:
                    ui.label(stt["message"]).classes("text-xs text-amber-300").mark("claude_fix")
                if stt["installed"] and stt["logged_in"] and stt.get("auth_method") not in (None, "claude.ai"):
                    ui.label(f"Claude Code is signed in with '{stt['auth_method']}', not your Claude plan: usage is "
                             "billed that way. Sign in with your Claude account (/login) to use your plan.") \
                        .classes("text-xs text-amber-300")
            ui.label(TRUST_NOTE).classes("text-xs").style("color: #bbb")
            test_lab = ui.label("").classes("text-xs").mark("claude_test_result")
            with ui.row().classes("gap-2"):
                ui.button("Check again", icon="refresh", on_click=lambda: recheck()).props("outline dense no-caps") \
                    .mark("claude_recheck")
                tb = ui.button("Test connection", icon="network_check", on_click=lambda: test()) \
                    .props("outline dense no-caps").mark("claude_test") \
                    .tooltip("Sends one tiny message ('Reply with OK') through Claude Code: proves the sign-in "
                             "works; uses a very small part of your plan's usage")
                tb.set_enabled(stt["installed"] and stt["logged_in"])
                go = ui.button("Start Claude", icon="play_arrow", on_click=lambda: start_after_guide()) \
                    .props("dense no-caps").mark("claude_start")
                go.set_enabled(stt["installed"] and stt["logged_in"])

            async def test():
                test_lab.text = "Testing… (a few seconds)"
                r = await ng_run.io_bound(cc.test_connection)
                test_lab.text = (f"Connection works: Claude answered '{r['reply']}' in {r['seconds']} s."
                                 if r["ok"] else f"Test failed after {r['seconds']} s: {r['message']}")
                test_lab.classes(replace="text-xs " + ("text-green-400" if r["ok"] else "text-red-400"))

            async def recheck():
                await ng_run.io_bound(claude_status, True)
                await show()

            async def start_after_guide():
                s = load_settings()
                s.claude.guide_done = True
                autosave(save_preferences, s)
                await show()

    def terminal() -> None:
        with body, ui.element("div").classes("w-full").style("position: relative; flex: 1 1 0; min-height: 0") \
                .mark("claude_term_box"):
            # absolutely placed in a flex child: its size is the panel's free space, and xterm.js' fit addon (which
            # measures this element) never pushes the panel taller than the window
            x = ui.xterm({"cursorBlink": True, "fontSize": 13, "scrollback": 5000,
                          "fontFamily": "'Cascadia Mono', Consolas, 'Courier New', monospace",
                          "theme": {"background": "#1e1e1e"}}).mark("claude_term") \
                .style("position: absolute; inset: 0 0 0 4px; overflow: hidden")
        view["x"] = x
        view["pos"] = 0
        x.on_data(lambda e: term.write(e.data))
        x.on_resize(lambda e: term.resize(e.cols, e.rows))
        ui.run_javascript(clip_js(x.id))

        async def first_fit():
            """Fit to the panel, then start Claude Code at that size (or re-attach: the size of the running one).
            xterm.js emits no resize event when the fitted size equals its default, so this does not wait for one."""
            await x.fit()
            cols, rows = int(await x.get_columns() or 100), int(await x.get_rows() or 30)
            if term.proc is None:
                try:
                    term.start(cols, rows)
                except Exception as ex:  # noqa: BLE001
                    term.exited, term.error = True, str(ex)
                    x.writeln(f"Could not start Claude Code: {ex}")
            else:                           # re-attached (other tab): make Claude Code redraw its screen at this size
                term.resize(max(20, cols - 1), rows)
                await asyncio.sleep(0.2)
                term.resize(cols, rows)
        with body:                           # not in the slot of the guide's button: body.clear() deleted that one
            ui.timer(0.3, first_fit, once=True)

    def pump() -> None:
        x = view["x"]
        if x is None or x.is_deleted or not drawer.value:
            return
        s, view["pos"] = term.since(view["pos"])
        if s:
            x.write(s)
        restart_btn.props(f"color={'orange' if term.exited else 'white'}")

    async def update_tokens() -> None:
        if not drawer.value:
            return
        t = await ng_run.io_bound(cc.sync_readable, p.root)
        tokens.text = cc.fmt_tokens(t) if t and t.get("answers") else ""

    def restart() -> None:
        term.stop()
        term.proc = None
        term.exited = False
        if view["x"] is not None and not view["x"].is_deleted:
            view["x"].write("\x1b[2J\x1b[H")
        view["pos"] = term.end
        _start_now()

    def new_chat() -> None:
        term.stop()
        term.proc = None
        term.exited = False
        cc.new_session(p.root)
        if view["x"] is not None and not view["x"].is_deleted:
            view["x"].write("\x1b[2J\x1b[3J\x1b[H")
        view["pos"] = term.end
        tokens.text = ""
        _start_now()

    def _start_now() -> None:
        async def go():
            x = view["x"]
            if x is None or x.is_deleted:
                await show()
                return
            cols, rows = await x.get_columns(), await x.get_rows()
            try:
                term.start(int(cols or 100), int(rows or 30))
            except Exception as ex:  # noqa: BLE001
                x.writeln(f"Could not start Claude Code: {ex}")
        ui.timer(0.05, go, once=True)

    async def copy_text(text: str) -> None:
        if text and not await ng_run.io_bound(clipboard_set, text):
            log.debug("Claude panel: Windows clipboard not available, the page's clipboard was used")

    async def paste_clipboard() -> None:
        x = view["x"]
        if x is None or x.is_deleted:
            return
        text = await ng_run.io_bound(clipboard_get)
        if text is None:                     # no Windows clipboard: the browser's (asks for permission once)
            ui.run_javascript(f"navigator.clipboard.readText().then((s) => getElement({x.id}).terminal.paste(s))"
                              ".catch(() => {});")
            return
        text = clean_paste(text)
        if text:
            x.run_terminal_method("paste", text)
        else:
            ui.notify("The clipboard holds no text to paste into the Claude panel.", type="info")

    ui.on("claude_copy", lambda e: copy_text(str(e.args or "")))
    ui.on("claude_paste", lambda _e: paste_clipboard())

    async def refresh() -> None:
        await show()
    PANELS["refresh"] = refresh
    ui.timer(0.05, pump)
    ui.timer(5.0, update_tokens)
    ui.timer(0.4, lambda: handle_bridge(p))                # MCP server -> app window requests (fix 6.8.1)
    if drawer.value:
        ui.timer(0.1, show, once=True)


def claude_button(p) -> None:
    """Top-bar button next to Feedback."""
    ui.button("Claude", icon=CHAT_ICON, on_click=lambda: toggle(p)).props("flat dense no-caps color=white") \
        .mark("claude_btn").tooltip("Open / close the Claude panel on the right: your Claude Code, with the app's "
                                    "analysis tools")
