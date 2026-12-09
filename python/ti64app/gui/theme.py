"""One colour scheme for the whole app: navy top bar, blue primary, white cards on a light grey page.
Contrast checked for text: #1f2937 on #f4f6f9 (14.6:1), white on #1e3a5f (11.6:1), white on #2563eb (5.2:1).

Dark theme (fix 6.8.4 item 5, report 0817): Settings > Theme System (default: follows Windows through the browser's
prefers-color-scheme, Quasar dark mode 'auto') / Light / Dark. Quasar puts .body--dark on <body>; DARK_CSS recolours
the app's own classes and the Tailwind colours used in the pages. Maps, figures and exports keep their colours: only
the space around them changes. Dark contrast: #e5e7eb on #111827 (15.8:1), #9ca3af muted on #1f2937 (6.0:1); every
pair in DARK_PAIRS is checked to be >= 4.5:1 (WCAG AA) by a test (fix 6.8.5 item 15)."""
from __future__ import annotations

from nicegui import ui

NAVY = "#1e3a5f"
PRIMARY = "#2563eb"
PAGE = "#f4f6f9"
TEXT = "#1f2937"
MUTED = "#5b6676"          # 5.6:1 on white
BORDER = "#d6dde6"
OK = "#15803d"
WARN = "#b45309"
ERR = "#b91c1c"

CSS = f"""
:root {{ --ti-navy: {NAVY}; --ti-primary: {PRIMARY}; --ti-border: {BORDER}; --ti-muted: {MUTED}; }}
body {{ background: {PAGE}; color: {TEXT}; font-family: "Segoe UI", system-ui, sans-serif; }}
.nicegui-content {{ padding: 0; }}
.ti-topbar {{ background: {NAVY}; color: #fff; min-height: 52px; }}
.ti-tab {{ border-radius: 9999px; padding: 4px 16px; font-weight: 600; letter-spacing: .01em; }}
.ti-tab:hover {{ background: rgba(255,255,255,.12); }}

/* panels: own class, not Quasar's .bg-white (that one is !important inside a CSS layer and wins over any
   unlayered override, so a dark theme could not recolour it; fix 6.8.4 item 5) */
.ti-surface {{ background: #fff; }}
.ti-card {{ background: #fff; border: 1px solid {BORDER}; border-radius: 12px; }}
.ti-muted {{ color: {MUTED}; }}
.ti-section .q-expansion-item__container > .q-item {{ font-weight: 600; min-height: 44px; }}
.ti-section {{ border-bottom: 1px solid {BORDER}; }}
/* fields of the edit sections never widen the 360 px menu (phase 6.7: long option labels, chips) */
.ti-section .q-field, .ti-subsection .q-field {{ min-width: 0; max-width: 100%; }}
.ti-section .q-field__native, .ti-section .q-field__control-container {{ min-width: 0; }}
.ti-draft {{ font-size: 11px; color: {WARN}; border: 1px solid {WARN}; border-radius: 9999px; padding: 0 8px;
             white-space: nowrap; }}
.ti-stale {{ font-size: 11px; color: #9a3412; background: #fff1e6; border: 1px solid #f0b48a; border-radius: 9999px;
             padding: 0 8px; white-space: nowrap; }}
.ti-applied {{ font-size: 11px; color: #1e6b3a; border: 1px solid #9fd3b0; border-radius: 9999px; padding: 0 8px;
               white-space: nowrap; }}
.ti-subsection {{ border: 1px solid {BORDER}; border-radius: 8px; margin: 4px 0; background: #fbfcfe; }}
.ti-subsection .q-expansion-item__container > .q-item {{ min-height: 36px; padding: 2px 10px; }}
.ti-inherited input, .ti-inherited .q-field__native {{ color: {MUTED} !important; font-style: italic; }}
.ti-row {{ border-radius: 8px; cursor: pointer; padding: 3px 8px; user-select: none; }}
.ti-row:hover {{ background: #eef3fb; }}
.ti-row.selected {{ background: #dbe7fb; outline: 2px solid {PRIMARY}; }}
.ti-row.missing {{ color: #8a94a3; }}
.ti-row.missing .ti-name {{ text-decoration: line-through; }}
.ti-row.drop-target {{ background: #e0ecff; outline: 2px dashed {PRIMARY}; }}
.ti-group {{ font-size: 10.5px; font-weight: 500; color: #9aa3ad; text-transform: uppercase; letter-spacing: .06em;
             padding: 5px 8px 1px 78px; }}
.ti-folder {{ font-size: 11px; color: #9aa3ad; padding-left: 78px; }}
.ti-tag {{ font-size: 10.5px; line-height: 16px; padding: 0 6px; border-radius: 8px; background: #e8eefb;
          color: #2c4a86; white-space: nowrap; }}
input[type=number]::-webkit-inner-spin-button, input[type=number]::-webkit-outer-spin-button {{ opacity: 1; }}
.q-tooltip {{ font-size: 13px; max-width: 360px; line-height: 1.35; }}
.ti64-showing-original::after {{ content: "Original (unedited)"; position: absolute; top: 36px; left: 50%;
  transform: translateX(-50%); background: {NAVY}; color: #fff; padding: 2px 12px; border-radius: 9999px;
  font: 600 12px "Segoe UI", sans-serif; z-index: 1000; }}
/* keyboard focus ring; not on the native element inside a Quasar field (input, textarea, select): the field shows
   its own focus colour, and since fix 6.8.8 (rule in the overrides layer) the ring beat Quasar's outline:0 there and
   drew an orange box inside every focused field (fix 6.8.9 item 1, reports 1719 / 1728) */
*:focus-visible:not(.q-field__native):not(.q-field__input):not(.q-field input):not(.q-field textarea),
.q-btn:focus-visible {{ outline: 3px solid #f59e0b !important; outline-offset: 2px; }}
.q-btn.q-focusable:focus-visible .q-focus-helper {{ opacity: .25 !important; }}
.ti-home h1 {{ font-size: 30px; font-weight: 700; color: {NAVY}; }}
.ti-stale-bar {{ background: #fff1e6; color: #9a3412; border-top: 1px solid #f0b48a; }}
.ti-warn-box {{ background: #fff1e6; color: #9a3412; border: 1px solid #f0b48a; border-radius: 6px; padding: 4px 8px; }}
.ti-solid-menu {{ background: #ffffff !important; opacity: 1 !important; box-shadow: 0 6px 24px rgba(0,0,0,.25); }}
"""

D_PAGE, D_CARD, D_RAISED, D_TEXT, D_MUTED, D_BORDER = "#111827", "#1f2937", "#273244", "#e5e7eb", "#9ca3af", "#374151"
D_ACCENT, D_LINK, D_NEG, D_MISSING, D_SCROLL = "#7cb3ff", "#93c5fd", "#fca5a5", "#8b95a3", "#4b5563"
DARK_CSS = f"""
body.body--dark {{ background: {D_PAGE}; color: {D_TEXT}; --ti-border: {D_BORDER}; --ti-muted: {D_MUTED};
  --ti-map-bg: #2f3540; --q-dark-page: {D_PAGE}; --q-dark: {D_CARD}; }}
.body--dark .ti-topbar {{ background: #0f1d33; }}
.body--dark .ti-card {{ background: {D_CARD}; border-color: {D_BORDER}; }}
.body--dark .ti-muted {{ color: {D_MUTED}; }}
.body--dark .ti-section {{ border-bottom-color: {D_BORDER}; }}
.body--dark .ti-subsection {{ background: {D_RAISED}; border-color: {D_BORDER}; }}
.body--dark .ti-inherited input, .body--dark .ti-inherited .q-field__native {{ color: {D_MUTED} !important; }}
.body--dark .ti-row:hover {{ background: #1e2a3d; }}
.body--dark .ti-row.selected {{ background: #1e3a5f; }}
.body--dark .ti-row.drop-target {{ background: #1e3a5f; }}
.body--dark .ti-tag {{ background: #1e3a5f; color: #bfdbfe; }}
.body--dark .ti-stale {{ color: #fdba74; background: #3b2414; border-color: #9a3412; }}
.body--dark .ti-applied {{ color: #86efac; border-color: #166534; }}
.body--dark .ti-draft {{ color: #fbbf24; border-color: #b45309; }}
.body--dark .ti-stale-bar {{ background: #3b2414; color: #fdba74; border-top-color: #9a3412; }}
.body--dark .ti-warn-box {{ background: #3b2414; color: #fdba74; border-color: #9a3412; }}
.body--dark .ti-home h1 {{ color: #bfdbfe; }}
.body--dark .bg-white, .body--dark .ti-surface {{ background: {D_CARD} !important; }}
.body--dark .q-tabs {{ color: {D_TEXT}; }}
.body--dark .bg-gray-50, .body--dark .bg-gray-200 {{ background: {D_RAISED} !important; }}
.body--dark .bg-amber-50 {{ background: #33260f !important; }}
.body--dark .bg-red-50 {{ background: #3a1414 !important; }}
.body--dark .bg-green-50 {{ background: #0f2e1c !important; }}
.body--dark .bg-orange-100 {{ background: #3b2414 !important; }}
.body--dark .border, .body--dark .border-t, .body--dark .border-b, .body--dark .border-r, .body--dark .border-l,
.body--dark .border-gray-200 {{ border-color: {D_BORDER} !important; }}
.body--dark .border-amber-300 {{ border-color: #92400e !important; }}
.body--dark .border-red-300 {{ border-color: #991b1b !important; }}
.body--dark .text-amber-800, .body--dark .text-amber-900, .body--dark .text-amber-700 {{ color: #fbbf24 !important; }}
.body--dark .text-red-800, .body--dark .text-red-700 {{ color: #fca5a5 !important; }}
.body--dark .text-green-800, .body--dark .text-green-700 {{ color: #86efac !important; }}
.body--dark .text-orange-900 {{ color: #fdba74 !important; }}
.body--dark .text-gray-500 {{ color: {D_MUTED} !important; }}
.body--dark .q-tooltip {{ background: #374151; color: {D_TEXT}; }}
.body--dark .q-field--outlined .q-field__control:before {{ border-color: #4b5563; }}
.body--dark .q-separator {{ background: {D_BORDER}; }}
.body--dark .q-table__card, .body--dark .q-table {{ background: {D_CARD}; color: {D_TEXT}; }}
.body--dark .cm-editor {{ background: {D_RAISED}; color: {D_TEXT}; }}
.body--dark a {{ color: {D_LINK}; }}
/* fix 6.8.5 item 15 (reports 1237, 1307, 1324): native controls (number spin arrows, scrollbars of dialogs, menus and
   the Claude panel) follow the dark theme; the accent used as TEXT (outline / flat buttons such as 'Compare to
   original', checkboxes, focused labels) is a lighter blue; filled buttons keep {PRIMARY} under white text (5.2:1) */
body.body--dark {{ color-scheme: dark; --ti-primary: {D_ACCENT}; }}
.body--dark, .body--dark * {{ scrollbar-color: {D_SCROLL} transparent; }}
.body--dark ::-webkit-scrollbar-thumb {{ background: {D_SCROLL}; border-radius: 6px; }}
.body--dark ::-webkit-scrollbar-track {{ background: transparent; }}
.body--dark .text-primary {{ color: {D_ACCENT} !important; }}
.body--dark .text-secondary {{ color: {D_LINK} !important; }}
.body--dark .text-accent {{ color: #5eead4 !important; }}
.body--dark .text-negative {{ color: {D_NEG} !important; }}
.body--dark .text-positive {{ color: #86efac !important; }}
.body--dark .text-warning {{ color: #fbbf24 !important; }}
.body--dark .text-info {{ color: {D_LINK} !important; }}
.body--dark .q-btn--outline.text-primary:before {{ border-color: {D_ACCENT}; }}
.body--dark .ti-row.selected {{ outline-color: {D_ACCENT}; }}
.body--dark .ti-row.missing {{ color: {D_MISSING}; }}
.body--dark .q-menu, .body--dark .q-dialog .q-card {{ background: {D_CARD}; color: {D_TEXT}; }}
.body--dark .ti-solid-menu {{ background: {D_CARD} !important; }}
.body--dark .q-field__label, .body--dark .q-field__native, .body--dark .q-field__input {{ color: {D_TEXT}; }}
.body--dark .q-field--focused .q-field__label {{ color: {D_ACCENT}; }}
.body--dark .q-field--disabled .q-field__native, .body--dark .q-field--disabled .q-field__label {{ color: {D_MUTED}; }}
.body--dark .q-checkbox__inner, .body--dark .q-radio__inner {{ color: {D_MUTED}; }}
.body--dark .q-checkbox__inner--truthy, .body--dark .q-radio__inner--truthy {{ color: {D_ACCENT}; }}
"""
# always dark: the Claude terminal (xterm.js, background #1e1e1e) in both themes
CSS += """
.xterm .xterm-viewport { color-scheme: dark; scrollbar-color: #5a5a5a #1e1e1e; }
"""

# text / background pairs of the dark theme (checked by tests/unit/test_fix685_theme.py, WCAG AA 4.5:1)
DARK_PAIRS = [(D_TEXT, D_PAGE), (D_TEXT, D_CARD), (D_TEXT, D_RAISED), (D_MUTED, D_CARD), (D_MUTED, D_RAISED),
              (D_ACCENT, D_PAGE), (D_ACCENT, D_CARD), (D_ACCENT, D_RAISED), (D_LINK, D_CARD), (D_NEG, D_CARD),
              (D_NEG, D_RAISED), (D_MISSING, D_PAGE), (D_MISSING, D_CARD), ("#86efac", D_CARD),
              ("#fbbf24", D_CARD), ("#fdba74", "#3b2414"), ("#fca5a5", "#3a1414"), ("#bfdbfe", "#1e3a5f"),
              ("#5eead4", D_CARD), ("#ffffff", PRIMARY), (D_TEXT, "#374151")]
THEMES = {"system": None, "light": False, "dark": True}         # ui.dark_mode values (None = auto)


def layer_importants(css: str) -> str:
    """Move the rules that use !important into NiceGUI's 'overrides' cascade layer (fix 6.8.8 item 9, report 1816).
    NiceGUI 3 loads Quasar's own !important rules (e.g. .text-primary { color: var(--q-primary) !important }) in the
    layer 'quasar_importants'; for !important declarations a LAYERED rule beats an unlayered one whatever its
    specificity, so the dark theme's lighter accent never applied to text and icons. In 'overrides' (declared before
    'quasar_importants') our important rules win. Rules without !important stay unlayered (unlayered normal rules beat
    every layer). Plain rules only (no nested @media), as in this module."""
    import re  # noqa: PLC0415

    plain = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    keep, imp = [], []
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", plain):
        (imp if "!important" in body else keep).append(f"{sel.strip()} {{{body}}}")
    return "\n".join(keep) + ("\n@layer overrides {\n" + "\n".join(imp) + "\n}" if imp else "")


def add_style(css: str) -> None:
    """ui.add_css without its file check. ui.add_css first tests Path(css).is_file(); inside a Sandboxie box the stat
    of a long CSS text as a file name crashes the whole process (access violation in Sandboxie's file hook, seen in
    the GUI tests and as a blank page in the browser). The CSS is added the way ui.add_css adds a string."""
    try:
        from nicegui import json as ng_json  # noqa: PLC0415
        from nicegui.functions.style import _add_javascript  # noqa: PLC0415  (private; checked against nicegui 3.18)
    except ImportError:                                       # another NiceGUI version: the public route
        ui.add_css(layer_importants(css))
        return
    css = layer_importants(css)
    _add_javascript(f"addStyle({ng_json.dumps(css).replace('<', chr(92) + 'u003c')});")


def apply_theme() -> None:
    """Call once at the top of every page: colours, CSS and the theme of Settings (light / dark / system)."""
    ui.colors(primary=PRIMARY, secondary=NAVY, accent="#0f766e", positive=OK, negative=ERR, warning=WARN,
              info="#1d4ed8", dark=TEXT)
    add_style(CSS)
    add_style(DARK_CSS)
    ui.query("body").classes("ti-body")
    try:
        from ..settings import load_settings  # noqa: PLC0415

        theme = load_settings().theme
    except Exception:  # noqa: BLE001
        theme = "system"
    ui.context.client.ti64_dark = ui.dark_mode(THEMES.get(theme))


def apply_dark(theme: str) -> None:
    """Switch the theme of the current page at once (Settings dialog); other pages follow when they are opened."""
    dm = getattr(ui.context.client, "ti64_dark", None)
    if dm is not None:
        dm.value = THEMES.get(theme)


def setup_defaults() -> None:
    """Rounded, flat buttons and outlined dense inputs everywhere (set once before the pages are built)."""
    ui.button.default_props("rounded unelevated no-caps")
    for cls in (ui.number, ui.input, ui.select):
        cls.default_props("outlined dense")
