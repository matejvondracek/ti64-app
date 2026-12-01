"""Fix 6.8.2 items 9 / 10: copy / paste in the Claude panel and its input line in small windows.

The browser side (keys, right-click menu, re-fit) is checked with Playwright by scripts/gui_screenshots_fix682_panel.py;
here: the paste clean-up, the Windows clipboard helper and the wiring of the page script."""
from __future__ import annotations

import inspect
import sys

import pytest

from ti64app.gui import claude_panel as cp


@pytest.mark.parametrize("raw, want", [
    ("C:\\Users\\me\\My Data\\JU02 map 1.ang", "C:\\Users\\me\\My Data\\JU02 map 1.ang"),   # path kept as is
    ("line 1\r\nline 2\r\n", "line 1\nline 2"),            # CRLF -> LF, trailing line end dropped (no submit)
    ("a\rb\n\n", "a\nb"),
    ("x\x00y", "xy"),
    ("evil\x1b[201~rm -rf\x1b[200~", "evilrm -rf"),          # paste marks inside the text cannot end the paste
    ("", ""),
    ("  indented\n\tcode  ", "  indented\n\tcode  "),         # spaces / tabs kept
])
def test_clean_paste(raw, want):
    assert cp.clean_paste(raw) == want


def test_page_script_wiring():
    js = cp.clip_js(123)
    assert "getElement(123)" in js and "%(id)" not in js
    # Ctrl+C copies only with a selection (or with Shift); otherwise xterm.js sends ^C to Claude Code
    assert "k === 'c' && (ev.shiftKey || t.hasSelection())" in js
    assert "emitEvent('claude_copy'" in js and "emitEvent('claude_paste'" in js
    # Ctrl+V / Shift+Insert: the browser's paste event first, Python's clipboard as fallback; text through term.paste
    assert "k === 'v'" in js and "'Insert'" in js and "t.paste(s)" in js and "pasteSoon" in js
    # right-click menu with Copy (greyed without a selection) and Paste, instead of the browser's menu
    for tid in ("claude_ctx_menu", "claude_ctx_copy", "claude_ctx_paste"):
        assert tid in js
    assert "'contextmenu'" in js and "aria-disabled" in js
    # re-fit on any size change of the terminal area
    assert "ResizeObserver" in js and "fit_addon.fit()" in js
    # the JS clean-up matches clean_paste (paste marks, NULs, line ends, trailing line ends)
    assert "\\x1b[200~" in js and "\\x00" in js and "/\\n+$/" in js


def test_terminal_height_follows_the_panel_not_the_viewport():
    src = inspect.getsource(cp.claude_drawer)
    assert "100vh" not in src                     # the old fixed height cut the input line off in small windows
    assert "min-height: 0" in src and "position: absolute; inset:" in src
    assert "clip_js(x.id)" in src
    assert 'ui.on("claude_copy"' in src and 'ui.on("claude_paste"' in src


@pytest.mark.skipif(sys.platform != "win32", reason="Windows clipboard")
def test_windows_clipboard_roundtrip():
    saved = cp.clipboard_get()
    try:
        text = "Zrno č. 1\nC:\\Users\\me\\My Data\\JU02 map.ang"
        assert cp.clipboard_set(text)
        got = cp.clipboard_get()
        assert got == text.replace("\n", "\r\n")           # Windows text uses CRLF
        assert cp.clean_paste(got) == text
        assert cp.clipboard_set("")
        assert cp.clipboard_get() == ""
    finally:
        if saved is not None:
            cp.clipboard_set(saved)
