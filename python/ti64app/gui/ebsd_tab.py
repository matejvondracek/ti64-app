"""EBSD tab (docs/gui_mockups/02_ebsd.jpg). Left: scrollable accordion of edit sections (Load + cleanup, Maps and IPF
key, Grains and boundaries, KAM / GND, Prior-beta reconstruction + sweep, Grain size, Annotations, OIM comparison,
any operation), then History and Compare backends; Export and Compare to original at the bottom. Right: "Sample /
file" with a dropdown, the tiled map viewer (zoom / pan, overlays, annotations) and a Results tab for figures and
tables.

Numbers are input boxes with increment arrows (no sliders), units in the labels, every option has a hover
explanation (tips.py). Apply runs the step with a progress bar and adds one undoable recipe step. Values typed but
not applied are kept as drafts in gui_state.json and restored on reopen ("not applied")."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from nicegui import run as ng_run
from nicegui import ui

from .theme import add_style

from .. import layers as lay
from .. import miller as _miller
from .. import progress, service, views
from .. import viewstate as vst
from ..annotations import ROI_TYPES, Annotation, clip_roi, load_annotations, roi_box
from ..backends import backend_status
from ..backends.base import CLEAN_LABELS
from ..texture import PF_ALPHA, PF_BETA
from ..project import Project
from ..settings import IpfKeySetting, load_settings, save_preferences
from . import dialogs, tiles
from .export_dialog import export_dialog
from ..legends import default_item, default_legends
from .history_panel import HISTORY_TIP, compare_block, compare_section, history_section, ops_section
from .shell import check_interrupted, error, header, sheet_missing
from .state import GuiState, stable
from .tips import tip
from .viewer import TOOLS, MapViewer, shapes_of

IPF_KEYS = ["ipfHKLKey", "ipfTSLKey", "ipfHSVKey", "ipfSpotKey"]
DIRECTIONS = ["X", "Y", "Z", "build", "custom"]
RECON_FIG_KINDS = ["parent_ipf", "alpha_parent_gb", "fit", "variant", "packet", "mis_map", "parent_key",
                   "mis_hist", "fit_hist", "ecd_hist", "n_variants_hist"]
DEFAULT_OV_COLOR = {"hagb": "#000000", "lagb": "#a6a6a6", "interface": "#d91a1a", "beta_gb": "#000000",
                    "crack": "#e00000"}
ON_DEMAND = ("kam", "grod", "gos", "gnd")             # listed in the map selector, computed on first use (fix 3.9)
IPF_KINDS = ("ipf", "parent_ipf")
PANEL_TABS = ("results", "pf", "ipf", "elastic")
REGION_LABELS = {"map": "whole map", "roi": "ROI", "sample": "all maps of the sample"}
FIG_TYPE_NAMES = {"pf": "pole figure", "ipf": "inverse pole figure", "elastic": "E(direction) figure"}
# cleanup sub-panels (fix 5): operation, icon, fields (name, num | check, label, default, number options)
CLEAN_UI = [
    ("ci_threshold", "filter_alt", [("ci_threshold", "num", "CI threshold (points below → not indexed)", 0.1,
                                     {"step": 0.05, "min": 0, "max": 1})]),
    ("spike_removal", "flash_off", [("spike_angle_deg", "num", "spike angle [°]", 5.0, {"step": 0.5, "min": 0})]),
    ("noise_removal", "grain", [("noise_angle_deg", "num", "grain angle [°]", 3.0, {"step": 0.5, "min": 0}),
                                ("noise_max_indexed_px", "num", "max noise grain [px]", 2, {"step": 1, "min": 0}),
                                ("fill", "check", "fill removed points from neighbours", True, {})]),
    ("void_fill", "format_color_fill", [("max_void_px", "num", "max void size [px]", 4, {"step": 1, "min": 0}),
                                        ("angle_deg", "num", "grain angle of the neighbour vote [°]", 3.0,
                                         {"step": 0.5, "min": 0})]),
    ("grain_dilation", "open_in_full", [("tolerance_deg", "num", "grain tolerance angle [°]", 5.0,
                                         {"step": 0.5, "min": 0}),
                                        ("min_grain_px", "num", "minimum grain size [px]", 2, {"step": 1, "min": 1}),
                                        ("multi_row", "check", "grain must span multiple rows", False, {}),
                                        ("single_iteration", "check", "single iteration", True, {})]),
    ("grain_ci", "verified", [("tolerance_deg", "num", "grain tolerance angle [°]", 5.0, {"step": 0.5, "min": 0}),
                              ("min_grain_px", "num", "minimum grain size [px]", 2, {"step": 1, "min": 1}),
                              ("mode", "select", "CI of the grain",
                               "mean", {"options": {"mean": "average CI of the grain",
                                                    "max": "maximum CI of the grain (as OIM)"}})]),
    ("smoothing", "blur_linear", [("hq_alpha", "num", "filter strength", 0.5, {"step": 0.1, "min": 0}),
                                  ("hq_threshold_deg", "num", "filter limit [°]", 15.0, {"step": 1, "min": 0})]),
]
INT_FIELDS = {"noise_max_indexed_px", "max_void_px", "min_grain_px"}
# rough share of the whole load (click -> first image) per stage, for the progress bar when a stage gives no fraction
STAGE_FRAC = {"starting": 0.02, "reading file": 0.1, "transferring data": 0.4, "cleanup from cache": 0.45,
              "building grid": 0.6, "colouring map": 0.75, "drawing": 0.92}
ANCHOR_LABELS = {"": "free (where dragged)", "tl": "top left", "tc": "top centre", "tr": "top right",
                 "bl": "bottom left", "bc": "bottom centre", "br": "bottom right"}


def key_url(pngs) -> str:
    """The IPF key PNG(s) of a layer as one data URL (side by side), for the legend on the map."""
    import base64  # noqa: PLC0415
    import io  # noqa: PLC0415

    from ..legends import key_image  # noqa: PLC0415

    im = key_image(420, pngs)
    if im is None:
        return ""
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def edge_preview_url(layer, side: str, crop: bool, hexagons: bool) -> str:
    """Magnified top-left / top-right corner of the map as the export draws it (brick or hexagons), with the part cut
    by 'crop jagged hex edges' greyed and the crop line in red, as a data URL (export dialog preview, fix 6.7.2)."""
    import base64  # noqa: PLC0415

    from ..raster import edge_preview, png_bytes  # noqa: PLC0415

    img = edge_preview(layer.layout, layer.colors, side, crop, hexagons)
    return "data:image/png;base64," + base64.b64encode(png_bytes(img)).decode()


GS_FIG_KINDS = ["alpha_ecd", "alpha_ecd_area", "lath_thickness", "lath_minor_axis", "colony_ecd", "colony_ecd_area",
                "beta_ecd", "beta_width", "beta_length", "colony_map"]
GS_FIG_LABELS = {"alpha_ecd": "α grain ECD", "alpha_ecd_area": "α grain ECD, area-weighted",
                 "lath_thickness": "lath thickness (intercept)", "lath_minor_axis": "lath minor axis",
                 "colony_ecd": "colony ECD", "colony_ecd_area": "colony ECD, area-weighted",
                 "colony_map": "colony map", "beta_ecd": "prior-β ECD", "beta_width": "prior-β width (across BD)",
                 "beta_length": "prior-β length (along BD)"}
GS_BETA_KINDS = ("beta_ecd", "beta_width", "beta_length")


def map_options(p: Project, kinds=("ang",)) -> dict[str, str]:
    """Files for the 'Sample / file' dropdown, grouped (sorted) by sample."""
    from ..sample import display_name, file_label  # noqa: PLC0415  (display name, fix 6.8.2 item 7)

    files = [m for m in p.files() if m.kind in kinds]
    files.sort(key=lambda m: (m.sample_id is None, m.sample_id or "", display_name(m).lower()))
    return {m.id: file_label(m) for m in files}


BADGE_TEXT = {"changed": "● changed, not applied", "stale": "● stale", "applied": "✓ applied"}
BADGE_CLASS = {"changed": "ti-draft", "stale": "ti-stale", "applied": "ti-applied"}


class Section:
    """One accordion section: registers its inputs, keeps unapplied values as drafts (gui_state.json) and shows a
    status badge (fix 5, ti64app.badges): none while the section was never used for this map; 'changed, not applied'
    when the fields differ from the last applied step of the section; 'applied <time>' when that step is current;
    'stale' when an upstream step changed after it. track() tells the section which step is its last applied one."""

    def __init__(self, gs: GuiState, key: str, title: str, icon: str, opened: bool = False,
                 group: str | None = "ebsd", sub: bool = False, tooltip: str = "") -> None:
        self.gs, self.key, self.title = gs, key, title
        self.fields: dict[str, ui.element] = {}
        self.defaults: dict = {}
        self.project = None
        self.step_fn = None                          # () -> last applied step of this section (or None)
        self.recorded_fn = None                      # step -> {field name: recorded value} to compare with
        self.children: list[Section] = []
        self.exp = ui.expansion(group=group, value=opened).classes("w-full " + ("ti-subsection" if sub else
                                                                                "ti-section")).mark(f"sec_{key}")
        with self.exp.add_slot("header"):
            with ui.row().classes("w-full items-center no-wrap gap-3"):
                ui.icon(icon, size="18px" if sub else "22px").classes("text-primary")
                with ui.column().classes("grow gap-0 min-w-0"):
                    self.title_label = ui.label(title).classes(("text-sm " if sub else "") + "font-semibold")
                    # a short state line under the title, visible when the section is collapsed (fix 6.8.8: the OR)
                    self.note = ui.label("").classes("text-xs ti-muted leading-tight").mark(f"note_{key}")
                    self.note.set_visibility(False)
                if tooltip:
                    self.title_label.tooltip(tooltip)
                self.chip = ui.label("").classes("ti-draft").mark(f"badge_{key}")
                with self.chip:
                    self.chip_tip = ui.tooltip("")
        self.chip.set_visibility(False)
        self.drafts = dict(gs.get("drafts", key, default={}) or {})

    def __enter__(self):
        self.exp.__enter__()
        return self

    def __exit__(self, *a):
        self.exp.__exit__(*a)
        self._caption()

    def track(self, project, step_fn, recorded_fn=None) -> "Section":
        self.project, self.step_fn, self.recorded_fn = project, step_fn, recorded_fn or (lambda s: {})
        self._caption()
        return self

    def status(self) -> tuple[str, str, object]:
        """(kind, tooltip, step) of this section; a container section takes the most urgent of its children."""
        from .. import badges  # noqa: PLC0415

        if self.children:
            sts = [c.status() for c in self.children]
            for kind in ("changed", "stale"):
                hits = [s for s in sts if s[0] == kind]
                if hits:
                    return kind, " ".join(h[1] for h in hits[:3]), hits[0][2]
            done = [s for s in sts if s[0] == "applied"]
            if done:
                newest = max(done, key=lambda s: s[2].timestamp)
                return "applied", (f"All {len(done)} applied operation(s) of this section are current (newest "
                                   f"applied {badges.when(newest[2])})."), newest[2]
            return "", "", None
        if self.step_fn is None:
            return "", "", None
        try:
            step = self.step_fn()
            if step is None:
                return "", "", None
            rec = self.recorded_fn(step) or {}
            kind, tip_ = badges.state(self.project, step, {k: self.fields[k].value for k in rec if k in self.fields},
                                      rec)
        except Exception:  # noqa: BLE001  (a badge never breaks the page)
            return "", "", None
        return kind, tip_, step

    def _caption(self) -> None:
        from .. import badges  # noqa: PLC0415

        kind, tip_, step = self.status()
        self.chip.set_visibility(bool(kind))
        if kind:
            self.chip.text = BADGE_TEXT[kind] + (f" {badges.when(step)}" if kind == "applied" and step else "")
            self.chip.classes(replace=BADGE_CLASS[kind])
            self.chip_tip.text = tip_
        parent = getattr(self, "parent", None)
        if parent is not None:
            parent._caption()

    def _reg(self, name: str, w, default):
        self.fields[name] = w
        self.defaults[name] = default
        if name in self.drafts:
            try:
                w.value = self.drafts[name]
            except Exception:  # noqa: BLE001
                self.drafts.pop(name, None)

        def changed(e, name=name):
            v = e.value if hasattr(e, "value") else w.value
            if v == self.defaults[name]:
                self.drafts.pop(name, None)
            else:
                self.drafts[name] = v
            self.gs.set("drafts", self.key, dict(self.drafts))
            self._caption()
        w.on_value_change(changed)
        return w

    def num(self, name: str, label: str, value, tipkey: str | None = None, step: float = 1.0, **kw):
        w = ui.number(label, value=value, step=step, **kw).classes("w-full").tooltip(tip(tipkey or name)) \
            .mark(f"{self.key}_{name}")
        return self._reg(name, w, value)

    def check(self, name: str, label: str, value: bool, tipkey: str | None = None):
        w = ui.checkbox(label, value=value).tooltip(tip(tipkey or name)).mark(f"{self.key}_{name}")
        return self._reg(name, w, value)

    def select(self, name: str, options, value, label: str, tipkey: str | None = None, **kw):
        w = ui.select(options, value=value, label=label, **kw).classes("w-full").tooltip(tip(tipkey or name)) \
            .mark(f"{self.key}_{name}")
        return self._reg(name, w, value)

    def toggle(self, name: str, options, value, tipkey: str | None = None):
        w = ui.toggle(options, value=value).props("dense no-caps").tooltip(tip(tipkey or name)) \
            .mark(f"{self.key}_{name}")
        return self._reg(name, w, value)

    def text(self, name: str, label: str, value: str, tipkey: str | None = None):
        w = ui.input(label, value=value).classes("w-full").tooltip(tip(tipkey or name)).mark(f"{self.key}_{name}")
        return self._reg(name, w, value)

    def v(self, name: str):
        return self.fields[name].value

    def applied(self) -> None:
        # the applied values are the new baseline: with the old one (the values when the page was built) the next
        # value event of a field (e.g. the map redrawn after Apply) stored the just-applied value as a draft again
        self.defaults.update({k: w.value for k, w in self.fields.items()})
        self.drafts.clear()
        self.gs.pop("drafts", self.key)
        self._caption()


class PerMapSection(Section):
    """A section whose fields are view state of the selected map, not drafts (fix 6.8.3 item 2, report 1422: the
    'Map colours' values were project-wide drafts that Apply cleared, so they reset when the map was opened again).
    Every change goes to `store(name, value)` at once (gui_state.json map_colours[map]); no badge."""

    def __init__(self, *a, store=None, **kw) -> None:
        super().__init__(*a, **kw)
        self.store = store
        self.drafts = {}

    def _reg(self, name: str, w, default):
        self.fields[name] = w
        self.defaults[name] = default
        w.on_value_change(lambda e, name=name: self.store(name, w.value))
        return w

    def applied(self) -> None:
        self.gs.pop("drafts", self.key)          # the old project-wide drafts (read once as a fallback)


def ebsd_page() -> None:
    p = header("EBSD")
    if p is None:
        ui.navigate.to("/")
        return
    gs = GuiState(p)
    gs.set("tab", "/ebsd")
    check_interrupted(p)
    opts = map_options(p)
    sel = gs.get("selected_file")
    import uuid  # noqa: PLC0415

    st: dict = {"map": sel if sel in opts else next(iter(opts), None), "layer": None, "view": None, "busy": False,
                "mtab": "alpha", "ovsel": [], "legends": [], "pch": f"ebsd-{uuid.uuid4().hex[:8]}",
                "loading_ui": False, "selecting": False}
    viewer: dict = {"v": None}
    tab_vis: list = []                          # (element, tab) shown only on that map tab
    from ..reorder import NAMES as _STEP_NAMES  # noqa: PLC0415
    OP_NAMES = {**_STEP_NAMES, "recon.run": "reconstruction", "grainsize.run": "grain size"}
    add_style("""
      .ti64-pixelated img { image-rendering: pixelated; }
      .ti64-label span { font: 600 13px sans-serif; white-space: nowrap; text-shadow: 0 0 3px #fff; }
      .ti64-tip { font-size: 11px; padding: 0 4px; }
      .ti64-scalebar { background: rgba(255,255,255,.85); padding: 3px 6px 2px; border-radius: 4px; }
      .ti64-scalebar .bar { height: 5px; background: #000; }
      .ti64-scalebar .lab { font: 11px sans-serif; text-align: center; }
      /* the edit menu never grows wider than its 360 px column (a row of two selects with long labels did) */
      [data-testid="edit_menu"] .q-scrollarea__content { width: 100%; max-width: 100%; }
      .ti-ovgrid { display: grid; grid-auto-flow: column; grid-template-rows: repeat(4, auto); gap: 4px 18px;
                   padding: 10px 12px; }
    """)

    # ---- page layout ------------------------------------------------------------------------------------------
    with ui.row().classes("w-full no-wrap gap-0 items-stretch").style("height: calc(100vh - 56px)"):
        left = ui.column().classes("h-full gap-0 shrink-0 ti-surface border-r").style("width: 360px") \
            .mark("ebsd_left")
        right = ui.column().classes("h-full grow gap-0 min-w-0")
    with left:
        menu = ui.scroll_area().classes("w-full grow").mark("edit_menu")
        busy_row = ui.row().classes("w-full items-center px-3 gap-2 no-wrap")
        with busy_row:
            prog = ui.linear_progress(show_value=False).props("indeterminate rounded color=primary") \
                .classes("grow").mark("apply_progress")
            busy_lab = ui.label().classes("text-xs ti-muted whitespace-nowrap")
        busy_row.set_visibility(False)
        # fix 6.8.4 item 2: results out of date after a map change (when Settings > 'Update dependent results
        # automatically' is off), with the button that updates them
        dep_row = ui.row().classes("w-full items-center px-3 py-1 gap-2 no-wrap ti-stale-bar").mark("deps_bar")
        with dep_row:
            ui.icon("update", size="18px")
            dep_lab = ui.label().classes("text-xs grow min-w-0").mark("deps_text")
            ui.button("Update", icon="sync", on_click=lambda: update_deps()).props("dense no-caps size=sm") \
                .classes("shrink-0 px-2") \
                .mark("deps_update").tooltip("Run the out-of-date results of this map again with their own "
                                            "settings, in order (reconstruction, grains, KAM ..., grain size, "
                                            "texture, elastic properties)")
        dep_row.set_visibility(False)
        with ui.row().classes("w-full p-3 gap-2 no-wrap border-t"):
            ui.button("Export", icon="ios_share", on_click=lambda: do_export()).classes("grow").mark("export_btn")
            cmp_btn = ui.button("Compare to original", icon="compare").props("outline").classes("grow") \
                .mark("compare_original").tooltip("Hold the button (mouse or Space / Enter) to see the unedited loaded "
                                                   "map in the same view; release to return.")
    # hold-to-compare, client-side only (no server round trip). The release listeners go on the document in the capture
    # phase: Quasar's button swallows keyup of Space / Enter, and the pointer may be released outside the button.
    release = "() => window.ti64Viewer && getElement(window.ti64Viewer)?.showAlt(false)"
    cmp_btn.on("pointerdown", js_handler="""(e) => {
        const v = window.ti64Viewer && getElement(window.ti64Viewer); if (!v) return;
        v.showAlt(true);
        const up = () => { v.showAlt(false); document.removeEventListener('pointerup', up, true);
                           document.removeEventListener('pointercancel', up, true); };
        document.addEventListener('pointerup', up, true); document.addEventListener('pointercancel', up, true); }""")
    cmp_btn.on("keydown", js_handler="""(e) => {
        if ((e.key !== ' ' && e.key !== 'Enter') || e.repeat) return;
        e.preventDefault();
        const v = window.ti64Viewer && getElement(window.ti64Viewer); if (!v) return;
        v.showAlt(true);
        const up = (u) => { if (u.key === ' ' || u.key === 'Enter') { v.showAlt(false);
                            document.removeEventListener('keyup', up, true); } };
        document.addEventListener('keyup', up, true); }""")
    cmp_btn.on("blur", js_handler=release)
    cmp_btn.on("pointerleave", js_handler="(e) => { if (e.buttons === 0) (" + release + ")(); }")

    with right:
        with ui.row().classes("w-full items-center gap-2 px-3 py-1 ti-surface border-b").style("flex-wrap: wrap"):
            msel = ui.select(opts, value=st["map"], label="Sample / file").classes("w-64") \
                .props("dense options-dense").mark("ebsd_file").tooltip("Switch to another map of the project "
                                                                        "(grouped by sample)")
            kind = ui.select({}, label="map").classes("w-40").props("dense").mark("viewer_kind").tooltip(tip("layer"))
            ov_btn = ui.button("Overlays", icon="layers").props("outline dense no-caps no-wrap") \
                .mark("viewer_overlays")
            with ov_btn:
                ov_tip = ui.tooltip("Boundaries and crack paths on the map, with their colour and line width.")
                ov_menu = ui.menu().props("anchor='bottom left' self='top left'").mark("overlay_menu")
            with ui.row().classes("gap-0 no-wrap items-center").mark("legend_toggles"):
                lg_btns = {}
                for k, ic, lab in (("scale_bar", "straighten", "scale bar"), ("colorbar", "gradient",
                                                                                "colour bar / legend"),
                                   ("ipf_key", "donut_large", "IPF colour key")):
                    lg_btns[k] = ui.button(icon=ic, on_click=lambda k=k: toggle_legend(k)) \
                        .props("dense flat round").mark(f"legend_btn_{k}") \
                        .tooltip(f"Show / hide the {lab} on the map (drag it, resize it at its corner); exports show "
                                 "it exactly there")
            # fix 6.8.8 item 10 (report 1812): a labelled button like 'Overlays'; its menu is opaque
            lay_btn = ui.button("Style", icon="style").props("outline dense no-caps no-wrap").mark("legend_layout") \
                .tooltip("Legends on the map: position, size and style (font, title, box) of the scale bar, colour "
                         "bar and IPF key")
            with lay_btn:
                lay_menu = ui.menu().props("anchor='bottom left' self='top left' transition-show=none "
                                           "transition-hide=none").classes("ti-solid-menu").mark("legend_layout_menu")
            tool = ui.select(TOOLS, value="pan", label="tool").classes("w-32").props("dense").mark("viewer_tool") \
                .tooltip(tip("viewer_tool"))
            ui.space()
            hist_toggle = ui.button(icon="history", on_click=lambda: toggle_history()).props("flat round dense") \
                .mark("history_toggle").tooltip("Show / hide the History panel (right of the map)")
        mtabs = ui.tabs().classes("w-full ti-surface border-b").props("dense align=left no-caps")
        with mtabs:
            t_alpha = ui.tab("alpha", label="Map", icon="map").mark("mtab_alpha")
            t_beta = ui.tab("beta", label="prior β", icon="hub").mark("mtab_beta")
            t_beta.set_visibility(False)                # shown once the map has a reconstruction
            ui.tab("results", label="Results", icon="insights").mark("rtab_results")
            ui.tab("pf", label="Pole figures", icon="radio_button_checked").mark("rtab_pf")
            ui.tab("ipf", label="Inverse pole figures", icon="change_history").mark("rtab_ipf")
            ui.tab("elastic", label="Elastic", icon="compress").mark("rtab_elastic")
        with ui.row().classes("w-full grow no-wrap gap-0 items-stretch min-h-0"):
            with ui.column().classes("grow gap-0 min-w-0 h-full") as map_col:
                holder = ui.column().classes("w-full grow gap-0 min-h-0").mark("map_holder")
                with ui.row().classes("w-full items-center no-wrap gap-3 px-3 ti-surface border-t").style("height: 30px"):
                    status = ui.label("").classes("text-xs ti-muted truncate grow min-w-0").mark("viewer_status")
                    legend = ui.row().classes("items-center gap-2 no-wrap min-w-0 overflow-hidden shrink") \
                        .style("max-width: 55%").mark("viewer_legend")
            with ui.scroll_area().classes("grow h-full") as res_col:
                results = ui.column().classes("w-full gap-3 p-3").mark("results_panel")
                with results:
                    ui.label("Figures and tables of Apply / Draw appear here.").classes("text-sm ti-muted")
            res_col.set_visibility(False)
            with ui.scroll_area().classes("grow h-full") as tex_col:        # phase 6.7: PF / IPF / Elastic tabs
                tex_box = ui.column().classes("w-full gap-3 p-3").mark("texture_panel")
            tex_col.set_visibility(False)
            hist_col = ui.column().classes("h-full shrink-0 ti-surface border-l gap-0").style("width: 290px") \
                .mark("history_panel")
            with hist_col:
                with ui.row().classes("w-full items-center px-3 py-2 border-b no-wrap"):
                    ui.icon("history", size="20px").classes("text-primary")
                    hist_title = ui.label("History").classes("font-semibold grow")
                    ui.icon("help_outline", size="18px").classes("ti-muted cursor-help").mark("history_help")                         .tooltip(HISTORY_TIP)
                hist_box = ui.column().classes("w-full grow gap-2 p-2 no-wrap min-w-0") \
                    .style("overflow-y: auto; overflow-x: hidden")
    hist_col.set_visibility(gs.get("history_open", default=True))

    def toggle_history():
        on = not hist_col.visible
        hist_col.set_visibility(on)
        gs.set("history_open", on)
        if viewer["v"]:
            viewer["v"].run_method("invalidate")

    if st["map"] is None:
        with holder:
            with ui.column().classes("p-8 gap-3"):
                ui.label("No EBSD map in this project yet.").classes("text-lg")
                ui.label("Add an .ang file on the Files tab; it loads here right away (sample and build direction can "
                         "be entered later, when a step needs them).")
                ui.button("Go to the Files tab", icon="folder", on_click=lambda: ui.navigate.to("/files"))
        return

    # ---- running steps -----------------------------------------------------------------------------------------
    async def run_step(op: str, params: dict, label: str, backend: str | None = None, with_map: bool = True,
                       channel: str | None = None):
        if st["busy"]:
            ui.notify("Another step is still running.", type="warning")
            return None
        st["busy"] = True
        busy_lab.text = f"{label} ({backend or p.info().backend})…"
        busy_row.set_visibility(channel is None)       # with a channel the map area shows the progress
        try:
            prm = {"map_id": st["map"], **params} if with_map else params
            # service.apply: re-applying the newest step of the map with new parameters replaces it (fix 5)
            replaced = service.tuning_target(p, op, prm) is not None
            if channel:                     # stage names of the work go to the map area's progress bar (fix 3.7)
                step = await ng_run.io_bound(progress.run_in, channel, service.apply, p, op, prm, backend)
            else:
                step = await ng_run.io_bound(service.apply, p, op, prm, backend)
            n_sup, n_stale = int(step.metrics.get("superseded", 0)), int(step.metrics.get("made_stale", 0))
            if n_sup:                       # single result applied again (fix 6.8.3 item 1)
                what = (f" — replaced the earlier result{'s' if n_sup > 1 else ''} of this map (History > "
                        "'Deleted steps'; Undo brings it back)")
                if n_stale:
                    what += (f"; {n_stale} later step{'s' if n_stale > 1 else ''} that used it "
                             f"{'are' if n_stale > 1 else 'is'} now stale (crossed out in History): Apply "
                             f"{'them' if n_stale > 1 else 'it'} again")
            else:
                what = " — replaced the previous step of the same operation" if replaced else ""
            ui.notify(f"{label} done ({step.id}, {step.metrics.get('seconds')} s){what}",
                      type="positive", multi_line=bool(n_stale), timeout=12000 if n_stale else 5000)
            for n in service.pop_notices():
                ui.notify(n, type="warning", multi_line=True, timeout=20000, close_button="OK")
            needs_hint(step)
            if hooks.get("history"):
                hooks["history"]()
            refresh_badges()
        except Exception as e:  # noqa: BLE001
            if type(e).__name__ == "BackendFeatureUnavailable" and (backend or p.info().backend) != "pymtex":
                offer_pymtex(e, op, params, label, with_map, channel)
            else:
                error(e, f"{label} failed")
            return None
        finally:
            st["busy"] = False
            busy_row.set_visibility(False)
        if op in service.MAP_CHANGING_OPS and with_map:          # fix 6.8.4 item 2
            if load_settings().auto_update:
                await update_deps(auto=True)
            else:
                deps_bar()
        return step
    run_step = stable(run_step)

    def offer_pymtex(e, op, params, label, with_map, channel) -> None:
        """A step only pymtex can do, asked with MATLAB: say so and offer to run this one step with pymtex (the
        project's backend stays as it is)."""
        ok = not backend_status().get("pymtex")
        with ui.dialog() as dlg, ui.card().classes("max-w-lg").mark("feature_unavailable"):
            ui.label(f"{label}: not available with MATLAB").classes("text-base font-semibold")
            ui.label(str(e)).classes("text-sm")
            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("Cancel", on_click=dlg.close).props("flat").mark("feature_unavailable_cancel")
                if ok:
                    async def go():
                        dlg.close()
                        await run_step(op, params, f"{label}", "pymtex", with_map, channel)
                    ui.button("Run with pymtex", on_click=go).mark("feature_unavailable_pymtex")
        dlg.open()

    def deps_bar() -> None:
        """'N results of this map are out of date' + Update (shown when the automatic update is off or failed)."""
        try:
            n_ = [s for s in service.out_of_date(p, st["map"]) if not s.stale] if st["map"] else []
        except Exception:  # noqa: BLE001
            n_ = []
        dep_row.set_visibility(bool(n_))
        if n_:
            names = sorted({OP_NAMES.get(s.op, s.op) for s in n_})
            dep_lab.text = (f"{len(n_)} result{'s' if len(n_) > 1 else ''} of this map {'are' if len(n_) > 1 else 'is'}"
                            f" out of date (the map changed): {', '.join(names)}")

    async def update_deps(auto: bool = False) -> None:
        """Re-run the results the map change made out of date, in order, with progress (service.update_dependents)."""
        mid = st["map"]
        if not mid or st["busy"]:
            return
        first = service.out_of_date(p, mid)
        if not [s for s in first if not s.stale]:
            dep_row.set_visibility(False)
            return
        st["busy"] = True
        prog_st = {"text": "Updating the results that depend on the map …"}
        busy_lab.text = prog_st["text"]
        busy_row.set_visibility(True)
        dep_row.set_visibility(False)
        note = ui.notification(prog_st["text"], spinner=True, timeout=None)

        def on_step(k, n, s, _op):
            prog_st["text"] = f"Updating {k + 1} / {n}: {OP_NAMES.get(s.op, s.op)} ({s.id})"
        tmr = ui.timer(0.4, lambda: (setattr(note, "message", prog_st["text"]),
                                     setattr(busy_lab, "text", prog_st["text"])))
        try:
            res = await ng_run.io_bound(service.update_dependents, p, mid, None, on_step)
        except Exception as e:  # noqa: BLE001
            error(e, "Updating the dependent results failed")
            res = None
        finally:
            tmr.cancel()
            note.dismiss()
            st["busy"] = False
            busy_row.set_visibility(False)
        if res is not None:
            names = []
            for old, new in res["updated"]:
                try:
                    names.append(OP_NAMES.get(p.recipe().step(new).op, new))
                except KeyError:
                    names.append(new)
            msg = (("Updated automatically: " if auto else "Updated: ") + ", ".join(names) if names
                   else "Nothing to update")
            if res["failed"]:
                msg += f". Not updated ({len(res['failed'])}): " + "; ".join(f"{i}: {e_}" for i, e_ in res["failed"])
            ui.notify(msg + (" (Settings: 'Update dependent results automatically' turns this off)" if auto else ""),
                      type="warning" if res["failed"] else "positive", multi_line=True,
                      timeout=15000 if res["failed"] else 8000)
        if hooks.get("history"):
            hooks["history"]()
        refresh_badges()
        deps_bar()
        await show()

    def needs_hint(step) -> None:
        """A step that ran without a sheet value (e.g. the build direction) says what it left out, with a link."""
        f = step.outputs.get("summary")
        if f is None or f.kind != "json":
            return
        try:
            needs = json.loads((p.root / f.path).read_text(encoding="utf-8")).get("needs") or []
        except (OSError, ValueError):
            return
        if "build direction" in needs and step.op == "grainsize.run":
            sheet_missing(st["map"], f"The {OP_NAMES.get(step.op, step.op)} ran without the build direction of "
                                     f"{st['map']}: length / width along and across the build direction were not "
                                     "computed. Enter the build direction on the Files tab (section 'Map sheet') "
                                     "and run the step again.")

    def set_tab(t: str) -> None:
        map_col.set_visibility(t not in PANEL_TABS)
        res_col.set_visibility(t == "results")
        tex_col.set_visibility(t in ("pf", "ipf", "elastic"))
        if t in ("pf", "ipf", "elastic"):
            texture_panel(t)
        st["switching"] = True
        mtabs.value = t
        st["switching"] = False

    # ---- Results tab (fix 6.8.1 items 2 / 3): rebuilt from the current steps and the saved figures of the map ----
    BLOCKS = {"recon": recon_summary, "sweep": sweep_table, "grainsize": grainsize_summary,
              "grains": grains_summary, "compare": compare_block}

    def _title_row(title: str, by_claude: bool, item_id: str) -> None:
        with ui.row().classes("w-full items-center no-wrap gap-2"):
            ui.label(title).classes("font-semibold grow min-w-0")
            if by_claude:
                ui.label("by Claude").classes("text-xs px-1 rounded bg-orange-100 text-orange-900 whitespace-nowrap") \
                    .mark(f"result_by_claude_{item_id}").tooltip("Drawn / run by Claude from the Claude panel")
            ui.label(item_id).classes("text-xs ti-muted")

    def _card_image(it: dict) -> None:
        with results:
            with ui.column().classes("ti-card p-3 w-full gap-1").mark("result_card") as card:
                _title_row(it["title"], it["by_claude"], it["id"])
                ui.image(str(it["path"])).classes("w-full max-w-4xl").props("fit=contain")
                result_menu(card, it["title"], it["step"], it)

    def _card_block(it: dict) -> None:
        with results:
            with ui.column().classes("ti-card p-3 w-full gap-1").mark("result_card") as card:
                _title_row(it["title"], it["by_claude"], it["id"])
                try:
                    BLOCKS[it["block"]](p, it["step"])
                except Exception as e:  # noqa: BLE001  (an old / partial output: say so, keep the panel)
                    ui.label(f"Cannot show this result: {e}").classes("text-sm text-amber-800")
                result_menu(card, it["title"], it["step"], it)

    def rebuild_results(scroll: bool = False) -> None:
        """Results of the shown map from the project files: current steps + saved figures (also after a restart)."""
        from .. import results as res_mod  # noqa: PLC0415

        results.clear()
        its = res_mod.items(p, st["map"], GS_FIG_LABELS) if st["map"] else []
        st["results_sig"] = _results_sig()
        st["shown"] = {it["id"] for it in its} | {str(it["path"]) for it in its if it.get("path")}
        extra = [x for x in st.setdefault("extra", []) if x["map"] == st["map"]]
        if not its and not extra:
            with results:
                ui.label("Figures and tables of Apply / Draw appear here.").classes("text-sm ti-muted") \
                    .mark("results_empty")
            return
        for it in its:
            (_card_image if it["kind"] == "image" else _card_block)(it)
        for x in extra:                 # shown this session but not a saved result (e.g. the Operations panel)
            _card_extra(x)
        if scroll:
            res_col.scroll_to(percent=1.0, duration=0.3)          # the newest figure / table is at the bottom

    def _card_extra(x: dict) -> None:
        def drop(card) -> None:
            if x in st["extra"]:
                st["extra"].remove(x)
            card.delete()
        with results:
            with ui.column().classes("ti-card p-3 w-full gap-1").mark("result_card") as card:
                ui.label(x["title"]).classes("font-semibold")
                if x.get("path"):
                    ui.image(str(x["path"])).classes("w-full max-w-4xl").props("fit=contain")
                else:
                    x["fn"]()
                with ui.context_menu().mark("result_menu"):
                    ui.menu_item("Delete from Results", on_click=lambda: drop(card)).mark("result_delete")

    def _results_sig() -> tuple:
        from .. import views as _v  # noqa: PLC0415

        mt = lambda f: f.stat().st_mtime if f.is_file() else 0.0  # noqa: E731
        return (st["map"], mt(p.recipe_path), mt(_v._path(p.root)))

    def watch_results() -> None:
        """Steps / figures added by the Claude panel (another process) or by undo: rebuild when the files change."""
        if st["map"] and _results_sig() != st.get("results_sig"):
            rebuild_results()

    def show_image(path: Path, title: str, focus: bool = True, step=None) -> None:
        """A new figure: the Results tab is rebuilt (it holds every current result and saved figure of the map); a
        figure that is not a saved result (Operations panel) stays on it for this session."""
        rebuild_results()
        if str(path) not in st["shown"] and (step is None or step.id not in st["shown"]):
            st["extra"].append({"map": st["map"], "path": path, "title": title})
            rebuild_results()
        res_col.scroll_to(percent=1.0, duration=0.3)
        if focus:
            set_tab("results")

    def show_block(fn, title: str, focus: bool = True, step=None) -> None:
        rebuild_results()
        if step is None or step.id not in st["shown"]:
            st["extra"].append({"map": st["map"], "fn": fn, "title": title})
            rebuild_results()
        res_col.scroll_to(percent=1.0, duration=0.3)
        if focus:
            set_tab("results")

    def result_menu(card, title: str, step, it: dict | None = None) -> None:
        figure = step is not None and step.op in service.FIGURE_OPS
        with ui.context_menu().mark("result_menu"):
            if figure:
                ui.menu_item("Delete", on_click=lambda: delete_result(card, step)).mark("result_delete")
                be = step.backend or p.info().backend
                fmts = service.EDITABLE_FORMATS.get(be, ("svg", "pdf"))
                ui.menu_item("Save (" + ", ".join(f".{f_}" for f_ in fmts) + ")…",
                             on_click=lambda: save_result(step, title)).mark("result_save")
                ui.menu_item("Export (png, jpg, tif, svg, pdf)…",
                             on_click=lambda: export_result(step, title)).mark("result_export")
            else:
                ui.menu_item("Delete from Results", on_click=lambda: hide_result(card, it)).mark("result_delete")
                if step is not None:
                    d = p.find_step_dir(step.id)
                    if d is not None:
                        ui.menu_item("Save: show the table files (CSV / XLSX / JSON) in Explorer",
                                     on_click=lambda d=d: _reveal_dir(d)).mark("result_save")

    def hide_result(card, it: dict | None) -> None:
        """A summary card is display of a step: hidden from Results (also after a rebuild); the step stays."""
        if it is not None and st["map"]:
            h = list(gs.get("results_hidden", st["map"], default=[]) or [])
            gs.set("results_hidden", st["map"], h + [it["id"]])
        card.delete()

    @stable          # the card (and the menu item that called this) is deleted below: notify via the page root
    async def delete_result(card, step) -> None:
        # a figure is display, not a recipe step (fix 6.8.1 item 3): its saved files are deleted; 'Draw' draws it
        # again. A figure step of an old recipe (if any is left) is deleted from the recipe (undoable).
        from .. import views as _v  # noqa: PLC0415

        recorded = any(s_.id == step.id for s_ in p.recipe().steps)
        try:
            if recorded:
                service.delete_step(p, step.id)
            else:
                _v.forget(p.root, step.id)
        except Exception as e:  # noqa: BLE001
            error(e, "Could not delete the figure")
            return
        card.delete()
        ui.notify(f"Figure {step.id} deleted (also from History). Undo (Ctrl+Z) brings the step back." if recorded
                  else f"Figure {step.id} deleted (a figure is display, not a History step; 'Draw' draws it again).",
                  type="positive")
        st["results_sig"] = _results_sig()
        if hooks.get("history"):
            hooks["history"]()

    async def save_result(step, title: str) -> None:
        be = step.backend or p.info().backend
        fmts = service.EDITABLE_FORMATS.get(be, ("svg", "pdf"))
        types = {"fig": ("MATLAB figure", "*.fig"), "svg": ("SVG vector (editable)", "*.svg"),
                 "pdf": ("PDF vector", "*.pdf")}
        folder = gs.get("export_folder") or str(_pictures())
        f_ = await dialogs.save_file("Save figure (editable)", f"{st['map']}_{step.op.split('.')[0]}_{step.id}.{fmts[0]}",
                                     folder, [types[x] for x in fmts])
        if not f_:
            return
        fmt = Path(f_).suffix.lower().lstrip(".")
        if fmt not in fmts:
            f_, fmt = str(Path(f_).with_suffix("." + fmts[0])), fmts[0]
        gs.set("export_folder", str(Path(f_).parent))
        n = ui.notification(f"Saving {Path(f_).name} ({be}) …", spinner=True, timeout=None)
        try:
            await ng_run.io_bound(service.save_figure, p, step.id, fmt, f_)
            ui.notify(f"Saved {Path(f_).name} in {Path(f_).parent}", type="positive")
        except Exception as e:  # noqa: BLE001
            error(e, "Could not save the figure")
        finally:
            n.dismiss()

    def export_result(step, title: str, variant: str | None = None) -> None:
        """Figure export (pole figures, IPF figures, elastic, ...): PNG by default, the name built from the figure
        (fix 6.8.4 items 4, 7: <name>_PF_..., <name>_IPF_figure_..., <name>_E_projection_... / <name>_E_3D_...)."""
        from ..exportname import name_parts  # noqa: PLC0415
        from .export_dialog import NameBox  # noqa: PLC0415

        folder = gs.get("export_folder") or str(_pictures())
        nm, shown = figure_name(step)
        fkind = figure_kind(step, variant)
        with ui.dialog() as dlg, ui.card().classes("w-[36rem] max-w-full gap-3").mark("result_export_dialog"):
            ui.label(f"Export {title}").classes("text-lg font-semibold")
            fmt = ui.toggle({k: k.upper() for k in service.EXPORT_FORMATS}, value="png") \
                .props("no-caps rounded unelevated toggle-color=primary").mark("rexp_fmt")
            dpi_ = load_settings().figure.dpi

            def parts_now():
                from ..ops_repair import is_repaired  # noqa: PLC0415

                mid = step.params.get("map_id")
                rep = bool(mid) and step.params.get("region") != "sample" and is_repaired(p, mid)
                return name_parts(kind=fkind, repaired=rep, fmt=fmt.value, res="width", dpi=dpi_)

            async def go():
                t = nbx.target()
                if not t.parent.is_dir():
                    ui.notify(f"Folder {t.parent} does not exist.", type="warning")
                    return
                t = await nbx.confirm()                     # exists: rename or overwrite (fix 6.8.4 item 7)
                if t is None:
                    return
                dlg.close()
                gs.set("export_folder", str(t.parent))
                n = ui.notification(f"Exporting {t.name} …", spinner=True, timeout=None)
                try:
                    await ng_run.io_bound(service.export_result, p, step.id, fmt.value, t, variant, None, shown)
                    ui.notify(f"Exported {t.name} to {t.parent}", type="positive")
                except Exception as e:  # noqa: BLE001
                    error(e, "Export failed")
                finally:
                    n.dismiss()
            nbx = NameBox(gs, folder, nm, "." + fmt.value, parts_now,
                          lambda: (fmt.value.upper(), f"*.{fmt.value}"), on_enter=go)

            def fmt_changed(e):
                nbx.set_ext("." + e.value)
                nbx.refresh()
            fmt.on_value_change(fmt_changed)
            ui.label(f"Drawn again by {step.backend} with the figure's settings (Settings: width, DPI). Exports are "
                     "listed under 'Earlier exports' of the Export dialog.").classes("text-xs ti-muted")
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=dlg.close).props("flat")
                ui.button("Export", icon="ios_share", on_click=go).mark("rexp_go")
        dlg.open()

    def figure_name(step) -> tuple[str, str]:
        from ..exportdefaults import figure_name as _fn  # noqa: PLC0415  (shared with the MCP tools, fix 6.8.5)

        return _fn(p, step, st["map"])

    def figure_kind(step, variant: str | None) -> str:
        from ..exportdefaults import figure_kind as _fk  # noqa: PLC0415

        return _fk(step, variant)

    # ---- viewer helpers ----------------------------------------------------------------------------------------
    ipf_w: dict = {}
    vs: dict = {}
    si_defaults: dict = {}                       # Settings defaults of the 'Map colours' fields

    def layer_params(source: str | None = None, k: str | None = None) -> lay.LayerParams:
        d: dict = {"kind": k or kind.value}
        if d["kind"] in ("ipf", "parent_ipf") and ipf_w:
            d["ipf_keys"] = {ph: IpfKeySetting(key=kk.value, direction=dd.value,
                                               custom_vector=tuple(float(c.value or 0) for c in vs["cv"])
                                               if dd.value == "custom" else None).model_dump(mode="json")
                             for ph, (kk, dd) in ipf_w.items()}
        if vs.get("cmin") is not None and vs["cmin"].value is not None and vs["cmax"].value is not None:
            d["clim"] = (float(vs["cmin"].value), float(vs["cmax"].value))
        if vs.get("cmap") is not None and vs["cmap"].value:
            d["cmap"] = vs["cmap"].value
        if source:
            d["source"] = source
        if gs.get("highlight_ni") and not source:
            d["highlight_ni"] = True                  # cleanup section toggle (fix 5)
        if st["map"] and st.get("band") and not source:
            d["band"] = st["band"]                    # scratch repair preview (experimental, fix 6.8.3)
        if st["map"] and gs.get("mark_repaired", st["map"]):
            d["mark_repaired"] = True
        ni = gs.get("ni_color", st["map"]) if st["map"] else None
        if ni:
            d["ni_color"] = ni                        # not-indexed colour of this map (fix 6.8.1 item 5)
        if st["map"] and d["kind"] in lay.RECON_KINDS:   # prior-beta maps: untransformed alpha, filled noise (6.8.2)
            u = gs.get("untransformed", st["map"])
            if u:
                d["untransformed"] = u
            fn = gs.get("filled_noise", st["map"])
            if fn is not None:
                d["filled_noise"] = bool(fn)
        return lay.LayerParams(**d)

    def map_cmaps() -> dict:
        from .shell import CMAPS  # noqa: PLC0415

        f = load_settings().figure
        return {"": f"default (Settings: KAM {f.colormap_kam}, others {f.colormap_scalar})",
                **{c: ("parula (MATLAB only)" if c == "parula" else c) for c in CMAPS}}

    def cmap_note(v) -> None:
        if v == "parula" and load_settings().backend != "matlab":
            ui.notify("parula is not available in pymtex: it draws viridis instead. Choose the matlab backend "
                      "(Settings > Analysis backend) for parula.", type="warning", multi_line=True)

    def untr_options() -> dict:
        dflt = lay.untransformed_choice(None)
        return {"": f"default (Settings: {lay.UNTRANSFORMED_CHOICES.get(dflt, dflt)})", **lay.UNTRANSFORMED_CHOICES}

    async def set_recon_display() -> None:
        if not st["map"] or st.get("ni_sync"):
            return
        u = vs["untr"].value or None
        fn = bool(vs["filled"].value)
        if gs.get("untransformed", st["map"]) == u and gs.get("filled_noise", st["map"]) == fn:
            return
        gs.set("untransformed", st["map"], u)
        gs.set("filled_noise", st["map"], fn)
        if kind.value in lay.RECON_KINDS:
            await show()

    def ni_options() -> dict:
        dflt = load_settings().figure.not_indexed_color
        return {"": f"default (Settings: {dflt})", "black": "black", "white": "white", "grey": "grey",
                "transparent": "transparent", "custom": "custom colour"}

    def ni_value() -> str:
        v = (gs.get("ni_color", st["map"]) if st["map"] else None) or ""
        return "custom" if v.startswith("#") else v

    def ni_custom_value() -> str:
        v = (gs.get("ni_color", st["map"]) if st["map"] else None) or ""
        return v if v.startswith("#") else "#ff00ff"

    async def set_ni() -> None:
        if not st["map"] or st.get("ni_sync"):
            return
        v = vs["ni"].value or ""
        vs["ni_custom"].set_visibility(v == "custom")
        if v == "custom":
            c = (vs["ni_custom"].value or "").strip()
            v = c if c.startswith("#") and len(c) == 7 else ""
            if not v:
                return
        if (gs.get("ni_color", st["map"]) or "") == v:
            return
        gs.set("ni_color", st["map"], v or None)
        await show()

    def sync_ni() -> None:
        """The not-indexed choice of the map just selected."""
        if "ni" not in vs:
            return
        st["ni_sync"] = True
        try:
            vs["ni"].options = ni_options()
            vs["ni"].value = ni_value()
            vs["ni"].update()
            vs["ni_custom"].value = ni_custom_value()
            vs["ni_custom"].set_visibility(vs["ni"].value == "custom")
            if "untr" in vs:
                vs["untr"].options = untr_options()
                vs["untr"].value = (gs.get("untransformed", st["map"]) if st["map"] else None) or ""
                vs["untr"].update()
                fn = gs.get("filled_noise", st["map"]) if st["map"] else None
                vs["filled"].value = lay.filled_choice(fn)
        finally:
            st["ni_sync"] = False

    def mc_changed(name: str, value) -> None:
        """A 'Map colours' field changed: kept for the selected map (fix 6.8.3 item 2)."""
        if st.get("mc_sync") or not st["map"]:
            return
        d = {"map_colours": {st["map"]: gs.get("map_colours", st["map"]) or {}}}
        cur = vst.set_map_colours(d, st["map"], kind.value, **{name: value})
        gs.set("map_colours", st["map"], cur)

    def sync_colours(clim_only: bool = False) -> None:
        """Show the stored 'Map colours' of the selected map (Settings defaults where nothing is stored)."""
        if "cmin" not in vs or not st["map"]:
            return
        st["mc_sync"] = True
        try:
            d = {"map_colours": gs.get("map_colours") or {}, "drafts": {"ipf": gs.get("drafts", "ipf") or {}}}
            if not clim_only:
                vals = vst.map_colours(d, st["map"])
                for ph, (kk, dd) in ipf_w.items():
                    short = ph[4:-1]
                    for w, name in ((kk, f"key_{short}"), (dd, f"dir_{short}")):
                        v = vals.get(name, si_defaults[name])
                        if v in (w.options or {}):
                            w.value = v
                for c, w in zip("xyz", vs["cv"]):
                    w.value = vals.get(f"cv_{c}", si_defaults[f"cv_{c}"])
                vs["opacity"].value = vals.get("opacity", 1.0)
                vs["lw"].value = vals.get("lw", 1.0)
                if "cmap" in vs:
                    cm_ = vals.get("cmap") or ""
                    vs["cmap"].value = cm_ if cm_ in (vs["cmap"].options or {}) else ""
            cl = vst.clim_of(d, st["map"], kind.value)
            vs["cmin"].value, vs["cmax"].value = (cl if cl else (None, None))
        finally:
            st["mc_sync"] = False
        if viewer["v"] and not clim_only:
            viewer["v"].set(layer_opacity=float(vs["opacity"].value or 1))

    def tabkey() -> str:
        return st["mtab"] if st["mtab"] in ("alpha", "beta") else "alpha"

    # overlay styles (colour / width factor per class), per project
    def ov_style() -> dict:
        return dict(gs.get("overlay_style") or {})

    def refresh_overlay_menu(available: list[str]):
        ov_menu.clear()
        sty = ov_style()
        ov_btn.set_enabled(bool(available))
        st["ov_avail"] = bool(available)
        with ov_menu:
            ui.label("Overlays (tick to show; colour and line width per type)").classes("text-xs ti-muted px-3 pt-2")
            with ui.element("div").classes("ti-ovgrid").mark("overlay_grid"):
                for o in available:
                    s_ = sty.get(o, {})
                    with ui.row().classes("items-center no-wrap gap-1"):
                        cb = ui.checkbox(lay.OVERLAY_LABELS[o], value=o in st["ovsel"]).props("dense") \
                            .classes("min-w-[8.5rem]").mark(f"ov_{o}")
                        cb.on_value_change(lambda e, o=o: toggle_overlay(o, e.value))
                        if o != "burgers":
                            ci = ui.color_input(value=s_.get("color") or DEFAULT_OV_COLOR.get(o, "#000000"),
                                                preview=True).props("dense hide-bottom-space").classes("w-28") \
                                .mark(f"ov_color_{o}").tooltip("Line colour")
                            ci.on_value_change(lambda e, o=o: set_ov_style(o, color=e.value or None))
                        wn = ui.number(value=s_.get("width", 1.0), min=0.25, max=10, step=0.25, format="%g") \
                            .props("dense hide-bottom-space").classes("w-20").mark(f"ov_width_{o}") \
                            .tooltip("Line width factor (1 = default). On the map the line keeps this width in screen "
                                     "pixels at every zoom ('overlay line width [px]' in 'Map colours' x factor); "
                                     "exports use the figure line width x factor.")
                        wn.on_value_change(lambda e, o=o: set_ov_style(o, width=float(e.value or 1)))
            if not available:
                ui.label("No overlays yet: boundaries appear after 'Grains and boundaries' (Map tab) or the "
                         "reconstruction (prior β tab); crack paths after drawing one.").classes("text-xs px-3 pb-2")
        ov_label()

    def ov_label():
        """'Overlays (2)' on the button (one line); the names in its tooltip."""
        names = ", ".join(lay.OVERLAY_LABELS[o] for o in st["ovsel"])
        ov_btn.text = f"Overlays ({len(st['ovsel'])})" if st["ovsel"] else "Overlays"
        if not st.get("ov_avail", True):
            ov_tip.text = ("No overlays yet: grain boundaries appear after 'Grains and boundaries' (Map tab), prior-β "
                           "boundaries after the reconstruction (prior β tab), crack paths after drawing one.")
            return
        ov_tip.text = (f"Shown: {names}. " if names else "No overlay shown. ") +             "Boundaries and crack paths on the map, with their colour and line width."

    async def toggle_overlay(o: str, on: bool):
        cur = [x for x in st["ovsel"] if x != o] + ([o] if on else [])
        st["ovsel"] = [x for x in lay.OVERLAYS if x in cur]
        ov_label()
        await show_overlays()

    async def set_ov_style(o: str, **kw):
        sty = ov_style()
        cur = dict(sty.get(o, {}))
        cur.update(kw)
        sty[o] = cur
        gs.set("overlay_style", sty)
        if o in st["ovsel"]:
            await show_overlays()

    # legends on the map (WYSIWYG for exports)
    def legend_items() -> list[dict]:
        """What is drawn on the map: the IPF key only on IPF maps, a colour bar / legend only on maps that have one
        (an IPF key switched on is shown as the colour bar of a scalar map in the same place)."""
        ipf = kind.value in IPF_KINDS
        items = list(st["legends"])
        if not ipf and any(i["kind"] == "ipf_key" for i in items) and not any(i["kind"] == "colorbar" for i in items):
            k = next(i for i in items if i["kind"] == "ipf_key")
            items.append({**default_item("colorbar").model_dump(), "anchor": k.get("anchor"),
                          "margin": k.get("margin"), "x": k["x"], "y": k["y"]})
        # the prior-beta IPF map has both: its IPF key and the legend of untransformed alpha / filled noise (6.8.2)
        return [i for i in items if not (i["kind"] == "ipf_key" and not ipf)
                and not (i["kind"] == "colorbar" and kind.value == "ipf")]

    def save_legends():
        gs.set("legends", st["map"], tabkey(), st["legends"])
        upd_legend_buttons()
        refresh_layout_menu()

    def upd_legend_buttons():
        ipf = kind.value in IPF_KINDS
        for k, b in lg_btns.items():
            on = any(i["kind"] == k for i in st["legends"])
            usable = not ((k == "ipf_key" and not ipf) or (k == "colorbar" and kind.value == "ipf"))
            b.props(f"color={'primary' if on and usable else 'grey-7'}")
            b.set_enabled(usable)
        lg_btns["ipf_key"].set_visibility(ipf)
        lg_btns["colorbar"].set_visibility(kind.value != "ipf")

    def refresh_layout_menu():
        lay_menu.clear()
        shown = legend_items()
        with lay_menu, ui.column().classes("p-3 gap-2 w-80").mark("legend_layout_body"):
            ui.label("Legend style and layout").classes("font-semibold")
            if not shown:
                ui.label("No legend on this map: switch one on with the buttons left of this one.") \
                    .classes("text-xs ti-muted")
            names = {"scale_bar": "scale bar", "colorbar": "colour bar / legend", "ipf_key": "IPF key"}
            for it in shown:
                with ui.row().classes("w-full items-end no-wrap gap-2"):
                    ui.label(names[it["kind"]]).classes("w-24 text-sm pb-2")
                    ui.select(ANCHOR_LABELS, value=it.get("anchor") or "", label="position").props("dense") \
                        .classes("grow").mark(f"legend_anchor_{it['kind']}") \
                        .on_value_change(lambda e, k=it["kind"]: set_legend(k, anchor=e.value or None))
                    ui.checkbox("auto size", value=bool(it.get("auto"))).props("dense") \
                        .mark(f"legend_auto_{it['kind']}") \
                        .tooltip("Length of the colour bar / width of the IPF key / longest automatic scale bar "
                                 "follow the map (colour bar 30 %, IPF key 18 %, scale bar 22 % of the map width). "
                                 "Resizing it at its blue corner switches this off. Text size: 'Style…'.") \
                        .on_value_change(lambda e, k=it["kind"]: set_legend(k, auto=bool(e.value)))
                    ui.button("Style…", on_click=lambda k=it["kind"]: open_style(k)).props("dense flat no-caps") \
                        .mark(f"legend_style_{it['kind']}") \
                        .tooltip("Size, font, font size in points, orientation, title, ticks, number format, box and "
                                 "padding of this legend" + (" (scale bar: also its style and length)"
                                                             if it["kind"] == "scale_bar" else "")
                                 + "; 'Save as default' for new legends")
            m0 = next((i.get("margin") for i in st["legends"] if i.get("margin") is not None), None)
            ui.number("margin to the map edge [% of the map width]", value=round(100 * (m0 if m0 is not None else 0.02),
                                                                                    2),
                      min=0, max=25, step=0.5).props("dense").classes("w-full").mark("legend_margin") \
                .on_value_change(lambda e: set_legend(None, margin=max(0.0, float(e.value or 0)) / 100))
            ui.label("Dragging a legend near a corner or an edge centre of the map snaps it there.") \
                .classes("text-xs ti-muted")

    def scale_bar_fields(it: dict) -> None:
        """Scale-bar settings of this map in its Style dialog (fix 6.8.8 item 10): style and bar length; the corner is
        the 'position' of the Style menu. New scale bars start from Settings > Scale bar."""
        from ..legends import SCALE_BAR_STYLES  # noqa: PLC0415

        with ui.column().classes("w-full gap-1 pl-2 border-l-2 border-gray-200").mark("legend_scale_bar_style"):
            ui.select(SCALE_BAR_STYLES, value=it.get("style") or "app", label="scale bar style").props("dense") \
                .classes("w-full").mark("sb_style") \
                .on_value_change(lambda e: (set_legend("scale_bar", style=e.value, opacity=None),
                                            refresh_layout_menu()))
            # the text size is the dialog's font size and the arrows its 'arrows shown' (fix 6.8.8 item 10)
            ui.number("bar length [µm]", value=it.get("length_um"), min=0, step=1, format="%.4g") \
                .props("dense clearable debounce=600").classes("w-full").mark("sb_length") \
                .tooltip("Empty = automatic (the longest 1 / 2 / 5 × 10ⁿ µm that fits); the label follows it") \
                .on_value_change(lambda e: set_bar_length(float(e.value) if e.value else None, e.sender))

    def lay_axis_labels() -> list[str]:
        from ..ops_export import axis_labels  # noqa: PLC0415

        try:
            return axis_labels(p, st["map"])
        except Exception:  # noqa: BLE001
            return ["x", "y", "z"]

    def set_look(k: str, **upd) -> None:
        it = next((i for i in st["legends"] if i["kind"] == k), None) or default_item(k).model_dump(mode="json")
        base = it.get("look") or default_item(k).look.model_dump(mode="json")
        set_legend(k, look={**base, **upd})

    def set_axes(a: str, on: bool) -> None:
        it = next((i for i in st["legends"] if i["kind"] == "scale_bar"), {})
        cur = list(it.get("axes_shown") or load_settings().figure.scale_bar_axes)
        cur = [x for x in ("x", "y", "z") if (x in cur and x != a) or (x == a and on)]
        set_legend("scale_bar", axes_shown=cur)

    def open_style(k: str) -> None:
        from .legend_style import legend_style_dialog  # noqa: PLC0415

        lay_menu.close()                              # the dialog replaces the Style menu (not both at once)
        it = next((i for i in legend_items() if i["kind"] == k), None) or default_item(k).model_dump(mode="json")

        def on_size(w_: float | None, auto_: bool) -> None:
            if auto_:
                set_legend(k, auto=True)
            else:
                set_legend(k, auto=False, w=w_)
            refresh_layout_menu()
        legend_style_dialog(k, it.get("look"), lambda look, axes: set_legend(k, look=look, **(
            {"axes_shown": axes} if axes is not None else {})), it.get("axes_shown"), lay_axis_labels(),
            it.get("style"), auto_title=(st.get("cb_label") or "") if k == "colorbar" else "",
            size={"w": it.get("w"), "auto": it.get("auto")}, on_size=on_size,
            extra=(lambda: scale_bar_fields(it)) if k == "scale_bar" else None)

    def map_width_um() -> float | None:
        return st.get("map_w_um")

    def sb_min_w(it: dict) -> float:
        from ..legends import min_scale_bar_w  # noqa: PLC0415

        return min_scale_bar_w(it.get("style"), it.get("length_um"), map_width_um())

    def sb_limit_note(lo: float) -> None:
        import time as _t  # noqa: PLC0415

        if _t.monotonic() - st.get("sb_note_t", -9.0) < 2.0:      # one message per change (field + redraw both say it)
            return
        st["sb_note_t"] = _t.monotonic()
        it = next((i for i in st["legends"] if i["kind"] == "scale_bar"), {})
        ui.notify(f"Scale bar: {100 * lo:.1f} % of the map width is the smallest box that holds the "
                  f"{it.get('length_um'):g} µm bar and its label. Shorten the bar length (legend layout menu, "
                  "'bar length [µm]') for a smaller box.", type="warning", position="bottom", multi_line=True)

    def set_sb_size(field, pct: float) -> None:
        """Size of the scale-bar box, never below the smallest box for a typed bar length (fix 6.8.1 item 6)."""
        it = next((i for i in st["legends"] if i["kind"] == "scale_bar"), {})
        lo = sb_min_w(it)
        w = pct / 100
        if w < lo - 1e-6:
            w = lo
            field.value = round(100 * lo, 1)
            sb_limit_note(lo)
        set_legend("scale_bar", w=w, auto=False)

    def set_bar_length(length: float | None, field=None) -> None:
        """A longer typed bar widens a box that is too small for it (and says so); a bar longer than the map can hold
        is refused (the field goes back to the previous length)."""
        from ..legends import bar_too_long  # noqa: PLC0415

        it = next((i for i in st["legends"] if i["kind"] == "scale_bar"), {})
        msg = bar_too_long(it.get("style"), length, map_width_um())
        if msg:
            ui.notify("Scale bar (legend layout menu, 'bar length [µm]'): " + msg, type="warning", position="bottom",
                      multi_line=True)
            if field is not None:                # back to the length in use (the menu is rebuilt from the state)
                ui.timer(0.1, refresh_layout_menu, once=True)
            return
        set_legend("scale_bar", length_um=length)
        it = next((i for i in st["legends"] if i["kind"] == "scale_bar"), {})
        lo = sb_min_w(it)
        if length and not it.get("auto") and float(it.get("w") or 0) < lo - 1e-6:
            set_legend("scale_bar", w=lo)
            sb_limit_note(lo)

    def set_legend(k: str | None, **upd):
        """Change anchor / auto / margin of one legend (k) or the margin of all (k None) and redraw."""
        if "auto" in upd and upd["auto"]:
            from ..legends import AUTO_W  # noqa: PLC0415

            upd["w"] = AUTO_W.get(k, 0.2)
        st["legends"] = [{**i, **upd} if (k is None or i["kind"] == k) else i for i in st["legends"]]
        if k is not None and not any(i["kind"] == k for i in st["legends"]):      # the colour bar shown in place of
            st["legends"] = st["legends"] + [{**default_item(k).model_dump(), **upd}]   # the IPF key
        gs.set("legends", st["map"], tabkey(), st["legends"])
        upd_legend_buttons()
        if viewer["v"]:
            viewer["v"].set(legends=legend_items())

    async def toggle_legend(k: str):
        on = not any(i["kind"] == k for i in st["legends"])
        if not on:
            st["legends"] = [i for i in st["legends"] if i["kind"] != k]
        else:
            st["legends"] = st["legends"] + [default_item(k).model_dump()]
        save_legends()
        if viewer["v"]:
            viewer["v"].set(legends=legend_items())
            if on and k == "ipf_key" and st["layer"] is not None:     # the key is drawn by the backend on demand
                viewer["v"].set(legend_data=await legend_data(st["layer"]))

    def on_legends(e):
        if e.args.get("limited"):                # the corner drag stopped at the smallest box (fix 6.8.1 item 6)
            sb_limit_note(float(e.args["limited"]))
        got = [{**dict(i), "frame": "map"} for i in e.args.get("items", [])]
        kinds = {i["kind"] for i in got}
        # items hidden on this map (IPF key on a scalar map ...) are kept as they were
        st["legends"] = got + [i for i in st["legends"] if i["kind"] not in kinds]
        gs.set("legends", st["map"], tabkey(), st["legends"])
        upd_legend_buttons()
        if viewer["v"]:
            viewer["v"]._props["legends"] = legend_items()

    async def legend_data(L: lay.Layer, with_key: bool = True) -> dict:
        info = L.info
        from ..ops_export import axis_labels  # noqa: PLC0415

        from ..legends import pt_um_for  # noqa: PLC0415
        from .tiles import register_key_pngs  # noqa: PLC0415

        x0_, x1_, _y0, _y1 = L.layout.extent
        # pt_um: um of the map per point when the whole map is printed at Settings > figure width (fix 6.8.2)
        d: dict = {"colorbar": None, "swatches": [], "key": "", "axes": axis_labels(p, st["map"]),
                   "pt_um": pt_um_for(x1_ - x0_)}
        st["cb_label"] = info.get("colorbar_label") or ""      # default colour-bar title (Style dialog)
        if info.get("colorbar"):
            d["colorbar"] = {"stops": info["colorbar"][:: max(1, len(info["colorbar"]) // 32)],
                             "lo": (info.get("clim") or [None, None])[0], "hi": (info.get("clim") or [None, None])[1],
                             "label": info.get("colorbar_label") or ""}
        if info.get("legend"):                    # swatches; on a value map rows under the colour bar
            d["swatches"] = [list(x) for x in info["legend"][:16]]
        if with_key and kind.value in IPF_KINDS and any(i["kind"] == "ipf_key" for i in st["legends"]):
            try:
                pngs = await ng_run.io_bound(lay.key_pngs, p, st["map"], layer_params())
                if pngs:
                    d["key"] = register_key_pngs(pngs)
            except Exception as e:  # noqa: BLE001
                error(e, "Could not draw the IPF key")
        return d

    def refresh_annotations():
        items = load_annotations(p, st["map"])
        if viewer["v"]:
            viewer["v"].set(shapes=shapes_of(items))
        if "ann_list" in vs:
            ann_list = vs["ann_list"]
            ann_list.clear()
            with ann_list:
                if not items:
                    ui.label("No annotations yet. Pick a drawing tool in the 'tool' list of the map toolbar.").classes("text-xs ti-muted")
                for a in items:
                    with ui.row().classes("items-center gap-1 no-wrap w-full"):
                        ui.label(f"{a.type} {a.text}".strip()).classes("text-sm grow truncate")
                        if a.type in ROI_TYPES:
                            b = roi_box(a)
                            ui.button(icon="zoom_in", on_click=lambda b=b: viewer["v"] and viewer["v"].run_method(
                                "zoomTo", *b)).props("dense flat round size=sm").tooltip("Zoom to this ROI. " + tip("roi"))
                            ui.button(icon="content_cut", on_click=lambda a=a: crop_dialog(a)) \
                                .props("dense flat round size=sm").tooltip("Crop the map to this ROI (new map). " + tip("roi"))
                        ui.button(icon="delete", on_click=lambda a=a: delete_annotation(a.id)) \
                            .props("dense flat round size=sm").tooltip("Delete").mark(f"del_{a.id}")
                    if a.type == "roi_rect":          # fix 6.8.9 item 4: position and size in um, editable
                        x0_, y0_, x1_, y1_ = roi_box(a)
                        with ui.grid(columns="1fr 1fr auto").classes("items-end gap-x-2 gap-y-0 w-full pl-2") \
                                .mark(f"roi_geom_{a.id}"):
                            fx = ui.number("x [µm]", value=round(x0_, 2), step=1, format="%.2f").props("dense") \
                                .classes("w-full").mark(f"roi_x_{a.id}")
                            fy = ui.number("y [µm]", value=round(y0_, 2), step=1, format="%.2f").props("dense") \
                                .classes("w-full").mark(f"roi_y_{a.id}")
                            ui.label("")
                            fw = ui.number("width [µm]", value=round(x1_ - x0_, 2), step=1, min=0, format="%.2f") \
                                .props("dense").classes("w-full").mark(f"roi_w_{a.id}")
                            fh = ui.number("height [µm]", value=round(y1_ - y0_, 2), step=1, min=0, format="%.2f") \
                                .props("dense").classes("w-full").mark(f"roi_h_{a.id}")

                            async def apply_geom(a=a, fx=fx, fy=fy, fw=fw, fh=fh):
                                x, y, w, h = (float(f.value or 0) for f in (fx, fy, fw, fh))
                                await edit_roi(a.id, [(x, y), (x + w, y + h)])
                            ui.button(icon="check", on_click=apply_geom).props("dense flat round size=sm") \
                                .tooltip("Apply x, y, width and height (µm; top-left corner). Undo in the History "
                                         "panel.").mark(f"roi_apply_{a.id}")

    async def save_items(items: list[Annotation], label: str):
        step = await run_step("annotations.set", {"items": [a.model_dump(mode="json") for a in items]}, label)
        if step:
            refresh_annotations()
            refresh_overlay_menu(lay.available(p, st["map"], tabkey())["overlays"])
            if "crack" in st["ovsel"]:
                await show_overlays()

    @stable          # the list row with the delete button is rebuilt by save_items
    async def delete_annotation(aid: str):
        await save_items([a for a in load_annotations(p, st["map"]) if a.id != aid], "annotation deleted")

    async def on_shape(e):
        d = e.args
        t, xy = d["type"], [tuple(q) for q in d["xy"]]
        text = vs["ann_text"].value or "" if "ann_text" in vs else ""
        if t == "text" and not text:
            ui.notify("Enter the text first (Annotations section, field 'text / name').", type="warning")
            return
        if t in ROI_TYPES and not text:
            text = f"ROI{1 + sum(a.type in ROI_TYPES for a in load_annotations(p, st['map']))}"
        if t in ROI_TYPES and st.get("layer") is not None:     # fix 6.8.9 item 4: an ROI ends at the map edges
            xy = clip_roi(xy, st["layer"].layout.extent)
            if xy is None:
                ui.notify("The ROI lies outside the map: draw it on the map.", type="warning")
                return
        a = Annotation(map_id=st["map"], type=t, xy=xy, text=text,
                       color=(vs["ann_color"].value or "") if "ann_color" in vs else "",
                       width_pt=float((vs["ann_w"].value if "ann_w" in vs else 1.5) or 1.5))
        await save_items(load_annotations(p, st["map"]) + [a], f"{t} added")

    async def edit_roi(aid: str, xy) -> None:
        """Move / resize an ROI (fix 6.8.9 item 4): handles on the map or x, y, width, height in 'Annotations and
        ROIs'. Saved as an annotations.set step, so it can be undone."""
        items = load_annotations(p, st["map"])
        a = next((i for i in items if i.id == aid), None)
        if a is None:
            return
        if st.get("layer") is not None:
            xy = clip_roi(xy, st["layer"].layout.extent)
        if not xy:
            ui.notify("The ROI would have no area on the map: nothing changed.", type="warning")
            refresh_annotations()
            return
        a.xy = [tuple(q) for q in xy]
        await save_items(items, f"ROI {a.text or a.id} edited")

    async def on_shape_edit(e):
        await edit_roi(e.args["id"], [tuple(q) for q in e.args["xy"]])

    def crop_dialog(a: Annotation):
        with ui.dialog() as dlg, ui.card().classes("w-[30rem] max-w-full"):
            ui.label(f"Crop {st['map']} to ROI {a.text or a.id}").classes("text-lg font-semibold")
            ui.label("Writes maps/<new id>.ang in the project (rows inside the ROI's bounding box) and links it to the "
                     "same sample with this map's sheet.").classes("text-sm ti-muted")
            nid = ui.input("New map ID", value=f"{st['map']}_{a.text or a.id}").classes("w-full")

            async def go():
                dlg.close()
                step = await run_step("ebsd.crop", {"new_map_id": nid.value, "roi_id": a.id}, "crop")
                if step:
                    ui.notify(f"Map {nid.value}: {step.metrics.get('n_points')} points; pick it in the Sample / file "
                              "list.", type="positive")
                    msel.options = map_options(p)
                    msel.update()
            with ui.row().classes("w-full justify-end"):
                ui.button("Cancel", on_click=dlg.close).props("flat")
                ui.button("Crop", icon="content_cut", on_click=go).mark("crop_go")
        dlg.open()

    def on_probe(e):
        x, y = e.args["xy"][0]
        L = st["layer"].layout
        i = int(L.sample(np.array([x]), np.array([y]))[0])
        if i < 0:
            status.text = f"x {x:.2f} µm, y {y:.2f} µm: no measurement"
            return
        # fix 5: like the OIM status bar: scan row / column, x / y, Euler, IQ, CI. Fix 6.8.2 item 12: the line shows the
        # app-frame Euler angles only; frame, load setting and the file (OIM) Euler angles are in its hover text
        from ..probe import probe, probe_text, probe_tooltip  # noqa: PLC0415

        try:
            d_ = probe(p, st["map"], st["layer"].info["source"], i)
        except Exception as ex:  # noqa: BLE001
            status.text = f"x {x:.2f} µm, y {y:.2f} µm | point {i} (probe failed: {ex})"
            return
        c = st["layer"].colors[i]
        txt = probe_text(d_) + f" | colour #{c[0]:02x}{c[1]:02x}{c[2]:02x}"
        st["status_tip"] = (txt, probe_tooltip(d_))
        status.text = txt
        status_tip_sync(txt)

    def status_tip_sync(text: str) -> str:
        """Hover text of the status line: the probe's explanation while its line is shown, none after another text
        replaced it (bound to the status text below)."""
        t = st.get("status_tip")
        tip_ = t[1] if t and t[0] == text else ""
        tt = st.get("status_tt")
        if tt is not None and (not tip_ or tt.is_deleted):
            if not tt.is_deleted:
                tt.delete()
            st["status_tt"] = tt = None
        if tip_:
            if tt is None:
                with status:
                    st["status_tt"] = ui.tooltip(tip_).classes("text-xs").props('max-width="44rem"') \
                        .style("white-space: pre-line; overflow-wrap: anywhere").mark("viewer_status_tip")
            else:
                tt.text = tip_
        return text
    status.bind_text_to(st, "status_text", forward=status_tip_sync)

    def on_measure(e):
        (x0, y0), (x1, y1) = e.args["xy"]
        d = float(np.hypot(x1 - x0, y1 - y0))
        ang = float(np.degrees(np.arctan2(y1 - y0, x1 - x0)))
        status.text = f"distance {d:.2f} µm, angle from +x toward +y {ang:.1f}°  ({x0:.1f}, {y0:.1f}) → ({x1:.1f}, {y1:.1f})"
        ui.notify(f"{d:.2f} µm", type="info")

    def on_view(e):
        st["view"] = e.args
        gs.set("view", st["map"], {k: e.args[k] for k in ("x0", "x1", "y0", "y1")})

    def show_legend(L: lay.Layer):
        legend.clear()
        info = L.info
        with legend:
            if info.get("colorbar"):
                stops = ", ".join(info["colorbar"][:: max(1, len(info["colorbar"]) // 32)])
                lo, hi = info["clim"]
                ui.label(f"{lo:.3g}").classes("text-xs")
                ui.html(f'<div style="height:12px;width:160px;border-radius:3px;background:linear-gradient(to right,{stops})"></div>') \
                    .mark("viewer_colorbar")
                ui.label(f"{hi:.3g} {info.get('colorbar_label') or ''}").classes("text-xs")
            for lab, col in (info.get("legend") or [])[:6]:
                if col:                                # rows without a colour are text only (fix 6.8.2)
                    ui.html(f'<div style="width:12px;height:10px;background:{col};border:1px solid #999"></div>')
                ui.label(lab).classes("text-xs")
            if info.get("keys"):
                ui.label(" · ".join(f"{ph.replace('Ti ', '')}: {k['key']} ∥ {k.get('direction_label', k['direction'])}"
                                    for ph, k in info["keys"].items())).classes("text-xs ti-muted")
            ui.label(f"coloured by {info.get('backend')}").classes("text-xs ti-muted")

    async def show_overlays():
        if st["layer"] is None or viewer["v"] is None:
            return
        ovs = []
        lp = layer_params()
        if tabkey() == "beta":                  # HAGB / LAGB of the prior-beta grains (fix 3.10)
            lp.grains = lay.newest_grains(p.recipe().steps, st["map"], "beta")
        lw = float((vs["lw"].value if "lw" in vs else 1.0) or 1.0)
        sty = ov_style()
        for name in st["ovsel"]:
            try:
                O = await ng_run.io_bound(lay.get_overlay, p, st["map"], name, lp, None, sty.get(name))
                ovs.append({"url": tiles.overlay_url(tiles.register_overlay(O, st["layer"].layout), lw), "opacity": 1})
            except Exception as e:  # noqa: BLE001
                error(e, f"overlay {name}")
        viewer["v"].set(overlays=ovs)
        gs.set("overlays", st["map"], tabkey(), list(st["ovsel"]))

    async def prepare_original(L: lay.Layer):
        """Layer of the unedited loaded map (same kind if possible) for Compare to original."""
        load = service.latest_step(p, ("ebsd.load",), map_id=st["map"])
        if load is None or viewer["v"] is None:
            return
        if L.info.get("source") == load.id:
            viewer["v"].set(alt_layer_url=tiles.layer_url(tiles.register_layer(L)))
            return
        k = kind.value if kind.value in ("ipf", "phase", "ci", "iq", "fit", *lay.PRIAS_KINDS) else "ipf"
        try:
            O = await ng_run.io_bound(lay.get_layer, p, st["map"], layer_params(source=load.id, k=k))
            if viewer["v"] is not None:
                viewer["v"].set(alt_layer_url=tiles.layer_url(tiles.register_layer(O)))
        except Exception:  # noqa: BLE001
            pass

    async def show():
        if not kind.value:
            return
        ch = st["pch"]
        if viewer["v"] is None and not st["loading_ui"]:       # first image of this map: progress in the map area
            loading(st["map"], "Drawing")
        progress.set(ch, "colouring map")
        try:
            L = await ng_run.io_bound(progress.run_in, ch, lay.get_layer, p, st["map"], layer_params())
            st["map_w_um"] = abs(L.layout.extent[1] - L.layout.extent[0])
        except Exception as e:  # noqa: BLE001
            progress.clear(ch)
            st["loading_ui"] = False
            from ..sample import SheetIncomplete  # noqa: PLC0415

            # never leave the previous map (e.g. of the other map tab) on screen under this tab's labels
            if isinstance(e, SheetIncomplete):
                not_ready(f"{kind.options.get(kind.value, kind.value)}: {e}", "Open map sheet",
                          lambda: ui.navigate.to(f"/files?sel={st['map']}"))
            elif isinstance(e, lay.EngineUnavailable):     # fix 6.8.5 item 13: a message here, not a log error
                be_now = p.info().backend
                if be_now == e.backend or backend_status().get(be_now):    # the project's own engine cannot run here
                    be_now = "pymtex"
                not_ready(f"{e} A figure always comes from the engine that computed it. Reconstruct with "
                          f"{be_now} to draw this map here (the {e.backend} reconstruction stays in the History).",
                          f"Reconstruct with {be_now}", lambda e=e: reconstruct_with(e.step_id, be_now))
                return
            else:
                not_ready(f"The {kind.options.get(kind.value, kind.value)} map could not be drawn (the message says "
                          "why).")
            error(e, f"Could not colour the {kind.value} map")
            return
        if L is None:                                 # app shutting down (io_bound returns None)
            return
        st["layer"] = L
        gs.set("layer", st["map"], tabkey(), kind.value)
        ext = list(L.layout.extent)
        progress.set(ch, "drawing")
        if viewer["v"] is None or viewer["v"]._props["base"] != L.layout.cw:
            holder.clear()
            st["loading_ui"] = False
            with holder:
                v = MapViewer(L.layout.cw, ext).classes("w-full h-full").mark("map_viewer")
                v._props["initial_view"] = gs.get("view", st["map"])
                v.on("shape", on_shape)
                v.on("shape_edit", on_shape_edit)
                v.on("probe", on_probe)
                v.on("measure", on_measure)
                v.on("view", on_view)
                v.on("legends", on_legends)
                v.on("compare", lambda e: status.set_text("showing the ORIGINAL loaded map (release to return)"
                                                          if e.args.get("on") else ""))
                v.on("shape_click", lambda e: status.set_text(f"annotation {e.args['id']}"))
                viewer["v"] = v
            ui.run_javascript(f"window.ti64Viewer = {v.id}")
        viewer["v"].set(layer_url=tiles.layer_url(tiles.register_layer(L)), extent=ext,
                        layer_opacity=float((vs["opacity"].value if "opacity" in vs else 1.0) or 1.0),
                        tool=tool.value, legends=legend_items(), legend_data=await legend_data(L, with_key=False),
                        hex_grid=bool(L.layout.hex), cell_um=float(L.layout.dx))
        progress.clear(ch)
        upd_legend_buttons()
        refresh_layout_menu()
        show_legend(L)
        refresh_annotations()
        await show_overlays()
        if kind.value in IPF_KINDS and any(i["kind"] == "ipf_key" for i in st["legends"]) and viewer["v"]:
            # the IPF key after the map is on screen (first MATLAB figure render of an engine takes ~45 s, fix 3.8)
            viewer["v"].set(legend_data=await legend_data(L))
        mi_ = p.file(st["map"])                        # its display name if it has one (fix 6.8.2 item 7)
        status.text = (f"{(mi_.display_name if mi_ else None) or st['map']}: {L.layout.lut.shape[0]} rows, "
                       f"{'hex' if L.layout.hex else 'square'} grid, "
                       f"step {L.layout.dx:.3g} µm; axes {axes_text()}; {L.info.get('title', '')}"
                       + recon_info_text(L))
        sk._caption()                                  # the KAM section compares with the kind shown (fix 5)
        await prepare_original(L)

    async def reconstruct_with(rid: str, backend: str):
        """Run the reconstruction again with the same parameters on `backend` (EngineUnavailable in the map area)."""
        try:
            old = p.recipe().step(rid)
        except KeyError:
            ui.notify(f"Reconstruction {rid} is no longer in the recipe.", type="warning")
            return
        n = ui.notification(f"Prior-β reconstruction with {backend} …", spinner=True, timeout=None)
        try:
            await ng_run.io_bound(service.apply, p, "recon.run", service.rebased_params(p, old), backend)
        except Exception as e:  # noqa: BLE001
            error(e, "Reconstruction failed")
            return
        finally:
            n.dismiss()
        ui.navigate.reload()

    def not_ready(text: str, button: str | None = None, action=None):
        holder.clear()
        viewer["v"] = None
        with holder:
            with ui.column().classes("p-8 gap-3"):
                ui.label(text).classes("text-base").mark("viewer_placeholder")
                if button:
                    ui.button(button, on_click=action).mark("placeholder_btn")

    async def select_map(m: str, draw: bool = True, tab: str | None = None, autoload: bool = True):
        st["map"] = m
        st["band"] = None                      # scratch-repair preview belongs to one map (fix 6.8.3)
        gs.set("selected_file", m)
        sheet_info()
        rebuild_results()                      # fix 6.8.1 item 2: Results come from the project files, every time
        sync_ni()
        try:
            p.sample(m)
        except (KeyError, ValueError) as e:
            not_ready(str(e).strip("'\""), "Go to the Files tab", lambda: ui.navigate.to("/files"))
            kind.options = {}
            kind.update()
            refresh_overlay_menu([])
            return
        mi = p.file(m)
        if mi is not None and Project.file_status(mi) == "missing":    # moved data: never an error (fix 6.8.8)
            not_ready(f"The map file of {m} is missing: {mi.file}. It was moved, renamed or is on a drive that is "
                      "not connected. 'Find missing' searches the data folder of the Settings first, then the "
                      "project's folders, and relinks it (its results are kept when it is the same file).",
                      "Find missing", lambda: ui.navigate.to(f"/files?find=1&sel={m}"))
            kind.options = {}
            kind.update()
            refresh_overlay_menu([])
            return
        av = lay.available(p, m)
        if not av["loaded"] and autoload:
            # fix 2: the selected map loads by itself (progress bar under the edit menu); sample and build direction
            # are not needed for loading
            try:                                   # fix 4: phases the crystal symmetry cannot tell apart
                from ..phases import for_file  # noqa: PLC0415

                sh = p.sample(m)
                if sh.map_file.lower().endswith(".ang"):
                    for_file(sh.map_file, sh.phase_map, m)
            except Exception as e:  # noqa: BLE001
                from ..sample import SheetIncomplete  # noqa: PLC0415

                if isinstance(e, SheetIncomplete):
                    not_ready(str(e), "Open map sheet", lambda: ui.navigate.to(f"/files?sel={m}"))
                    return
            from . import indexing  # noqa: PLC0415

            indexing.ask_pending(p, on_done=sheet_info, only=[m])      # fix 5: re-indexed with spherical indexing?
            loading(m)
            step = await run_step("ebsd.load", {}, f"loading {m}", channel=st["pch"])
            if step is not None:
                frame_notice(step)
            if st["map"] != m:                     # the user picked another map meanwhile
                return
            if step is None:
                st["loading_ui"] = False
                progress.clear(st["pch"])
                not_ready(f"{m} could not be loaded (the message says why).", "Try again",
                          lambda: select_map(m, draw, tab))
                return
            av = lay.available(p, m)
        has_beta = av["recon"]
        t_beta.set_visibility(has_beta)
        t = tab or (mtabs.value if mtabs.value in ("alpha", "beta") else None) or gs.get("mtab", m) or "alpha"
        if t == "beta" and not has_beta:
            t = "alpha"
        st["mtab"] = t
        gs.set("mtab", m, t)
        set_tab(t)
        kinds = [k for k in av["layers"] if (k in lay.RECON_KINDS) == (t == "beta")]
        if t == "alpha" and av["loaded"]:           # KAM / GROD / GOS / GND listed, computed on first use (fix 3.9)
            kinds += [k for k in ON_DEMAND if k not in kinds]
        update_tab_parts(t, av)
        kind.options = kind_labels(kinds, av["layers"])
        saved = gs.get("layer", m)
        saved = saved.get(t) if isinstance(saved, dict) else (saved if t == "alpha" else None)
        if saved in ON_DEMAND and saved not in av["layers"]:
            saved = None                             # never computed on its own (e.g. stale): start with IPF
        st["selecting"] = True
        try:
            kind.set_value(saved if saved in kinds else ("parent_ipf" if t == "beta" and "parent_ipf" in kinds
                                                          else (kinds[0] if kinds else None)))
        finally:
            st["selecting"] = False
        kind.update()
        sync_colours()                               # the colours of THIS map (fix 6.8.3 item 2)
        ov_av = lay.available(p, m, t)["overlays"]
        saved_ov = gs.get("overlays", m)
        # no overlay until the user ticks one; the prior-beta GB overlay too (fix 6.8.5 item 14, report 1319)
        saved_ov = saved_ov.get(t) if isinstance(saved_ov, dict) and t in saved_ov else \
            (saved_ov if t == "alpha" and isinstance(saved_ov, list) else [])
        st["ovsel"] = [o for o in (saved_ov or []) if o in ov_av]
        refresh_overlay_menu(ov_av)
        saved_lg = gs.get("legends", m, t)
        st["legends"] = [dict(i) for i in (saved_lg if saved_lg is not None else default_legends())]
        gs.set("legends", m, t, st["legends"])
        hist_title.text = f"History · {'prior β map' if t == 'beta' else 'Map'}"
        if hooks.get("history"):
            hooks["history"]()
        refresh_badges()
        if not av["loaded"]:
            not_ready(f"{m} is not loaded yet.", "Load map", lambda: load_section_apply())
            return
        if draw:
            await show()

    def loading(m: str, what: str = "Loading") -> None:
        """Progress in the map area (fix 3.7): bar + the stage running now (reading file / building grid / cleanup
        from cache / colouring map / drawing) and the time of the stages done."""
        import time  # noqa: PLC0415

        holder.clear()
        viewer["v"] = None
        ch = st["pch"]
        progress.clear(ch)
        progress.set(ch, "starting")
        st["loading_ui"] = True
        t0 = time.perf_counter()
        with holder:
            with ui.column().classes("w-full h-full items-center justify-center gap-2").mark("viewer_loading"):
                ui.label(f"{what} {m}").classes("text-lg font-semibold")
                bar = ui.linear_progress(value=0.02, show_value=False, size="10px") \
                    .props("rounded color=primary animation-speed=250").classes("w-[28rem] max-w-full").mark("load_progress")
                stage = ui.label("starting …").classes("text-sm").mark("load_stage")
                done = ui.label("").classes("text-xs ti-muted text-center").mark("load_stages_done")

            def tick():
                d = progress.get(ch)
                if not d:
                    return
                f_ = d.get("frac")
                bar.value = max(bar.value or 0, f_ if f_ is not None else STAGE_FRAC.get(d["stage"], bar.value or 0))
                stage.text = f"{d['stage']} …  ({time.perf_counter() - t0:.0f} s)"
                done.text = "  ·  ".join(f"{s_} {t_:.1f} s" for s_, t_ in progress.timings(ch)[:-1]
                                         if s_ != "starting")
            ui.timer(0.25, tick)

    def kind_labels(kinds: list[str], done: list[str]) -> dict[str, str]:
        return {k: lay.LAYER_LABELS[k] + ("" if k in done or k not in ON_DEMAND else " · computed on first use")
                for k in kinds}

    def update_tab_parts(t: str, av: dict) -> None:
        """Edit-menu parts that belong to one map tab, and figure lists that only offer what exists (fix 8 / 9)."""
        for el, tb in tab_vis:
            el.set_visibility(tb == t)
        sg.title_label.text = "Grains and boundaries · " + ("prior β" if t == "beta" else "Map")
        gs_title.text = "Grain size · " + ("prior β" if t == "beta" else "Map")
        kinds = [k for k in GS_FIG_KINDS if (k in GS_BETA_KINDS) == (t == "beta")]
        gfk.options = {k: GS_FIG_LABELS[k] for k in kinds}
        if gfk.value not in kinds:
            gfk.value = kinds[0]
        gfk.update()
        gs_fig_row.set_visibility(bool(av.get("grainsize")))
        refresh_dirs()
        refresh_ipf_dir_labels()
        recon_figs.set_visibility(bool(av.get("recon")))

    # ---- edit menu ---------------------------------------------------------------------------------------------
    dir_widgets: list = []           # (multi-select, row of greyed directions, recorded choice) of texture / elastic

    def dir_choices() -> dict:
        """Directions of the current map (texture.direction_choices, fix 6.7.1 items 2 and 9): options = the ones
        that can be resolved (+ custom), unavailable = {name: what to enter}, pick(recorded) = the recorded choice
        limited to the options, else the map's defaults (the map axes by their labels)."""
        from .. import texture as tx_  # noqa: PLC0415

        ch = tx_.direction_choices(p, st["map"]) if st["map"] else []
        opts = [c["name"] for c in ch if c["available"]]
        defaults = [c["name"] for c in ch if c.get("default")]

        def pick(rec):
            keep = [d for d in (rec or []) if d in opts]
            return keep or defaults or opts[:1]
        return {"options": opts, "unavailable": {c["name"]: c["why"] for c in ch if not c["available"]},
                "pick": pick}

    def refresh_dirs() -> None:
        """Offer the directions of the current map; grey out (with what to enter) those that cannot be resolved."""
        ch = dir_choices()
        for sel_w, na_row, rec in dir_widgets:
            cur = [d for d in (sel_w.value or []) if d in ch["options"]]
            sel_w.options = ch["options"]
            sel_w.value = cur or ch["pick"](rec())
            sel_w.update()
            na_row.clear()
            with na_row:
                if ch["unavailable"]:
                    ui.label("not available yet:").classes("text-xs ti-muted")
                for n_, why_ in ch["unavailable"].items():
                    ui.label(n_).classes("text-xs px-2 rounded-full bg-gray-200 text-gray-500 cursor-help") \
                        .tooltip(f"'{n_}' cannot be resolved yet: {why_}").mark(f"dir_na_{n_.replace(' ', '_')}")
            na_row.set_visibility(bool(ch["unavailable"]))

    def ipf_dir_labels() -> dict[str, str]:
        """Reference directions of the IPF map named by the map's axis labels (x = L ...) and BD."""
        from ..sample import MapAxes  # noqa: PLC0415

        try:
            sh = p.sample(st["map"]) if st["map"] else None
        except (KeyError, ValueError):
            sh = None
        ax = (sh.axes if sh is not None else None) or MapAxes()
        out = {}
        for d_, k_ in zip(("X", "Y", "Z"), "xyz"):
            lab_ = ax.label(k_)
            out[d_] = f"map {k_}" + ("" if lab_ == k_ else f" = {lab_}") + (
                " (BD)" if ax.mode == "approximate" and ax.build_axis == k_ else "")
        out["build"] = "build direction (BD)" + ("" if sh is not None and sh.build_direction else " – not entered")
        out["custom"] = "custom vector"
        return out

    def refresh_ipf_dir_labels() -> None:
        labs = ipf_dir_labels()
        for _k, dd in ipf_w.values():
            dd.options = labs
            dd.update()

    def lastp(op: str) -> dict:
        s = service.latest_step(p, (op,), map_id=st["map"])
        return s.params if s else {}

    def g(d, *keys, default=None):
        for k in keys:
            if not isinstance(d, dict) or d.get(k) is None:
                return default
            d = d[k]
        return d
    # the edit menu starts from the values of the last applied step of this map (else the defaults)
    lg = lastp("grains.calc")

    def last_kind(*kinds):
        for s_ in reversed(p.recipe().steps):
            if s_.op == "map.compute" and not s_.stale and s_.params.get("map_id") == st["map"] \
                    and s_.params.get("kind") in kinds:
                return s_.params
        return {}
    lk, lgnd = last_kind("kam"), last_kind("gnd")
    lr, ls = lastp("recon.run").get("params") or {}, lastp("grainsize.run")
    hooks: dict = {"history": None}

    def roi_options() -> dict:
        """ROIs drawn on this map (annotations), for the texture / elastic region."""
        try:
            return {a.id: f"ROI {a.text or a.id}" for a in load_annotations(p, st["map"]) if a.type in ROI_TYPES}
        except Exception:  # noqa: BLE001
            return {}

    with menu:
        with ui.column().classes("w-full gap-0"):
            with ui.row().classes("w-full items-center no-wrap gap-1 px-4 pt-2 min-w-0"):
                sheet_lab = ui.label().classes("text-xs ti-muted grow min-w-0").style("overflow-wrap: anywhere") \
                    .mark("sheet_info")
                sheet_link = ui.button("Map sheet", icon="edit_note",
                                       on_click=lambda: ui.navigate.to(f"/files?sel={st['map']}")) \
                    .props("flat dense no-caps size=sm color=warning").classes("shrink-0").mark("open_sheet") \
                    .tooltip("Open this map's sheet on the Files tab: sample or build direction not entered yet (the "
                             "map loads without them; steps that need a value ask for it)")

            # 1 load (fix 5: Load only loads; cleanup is its own section below)
            with Section(gs, "load", "Load", "download", opened=True) as sl:
                load_info = ui.label("").classes("text-xs ti-muted").style("overflow-wrap: anywhere") \
                    .mark("load_info")

                async def load_section_apply():
                    step = await run_step("ebsd.load", {}, "load map")
                    if step:
                        frame_notice(step)
                        await select_map(st["map"])
                ui.button("Load again", icon="download", on_click=load_section_apply).props("outline") \
                    .mark("run_load").tooltip("The selected map loads by itself when it is opened; this loads it again "
                                              "(e.g. after the input state was changed). Pressed right after a load, "
                                              "it replaces that load step instead of adding one.")
            sl.track(p, lambda: service.latest_step(p, ("ebsd.load",), map_id=st["map"]))

            # 2 cleanup: one sub-panel per operation, each its own recipe step on the previous cleanup step's output
            with Section(gs, "cleanup", "Cleanup", "cleaning_services") as sc:
                ui.label("Each operation is its own step on the output of the previous cleanup step of this map, so "
                         "you decide the order (History shows it; drag a step there to change the order, the chain "
                         "is replayed). Applying the same operation again right after itself replaces that step.") \
                    .classes("text-xs ti-muted")
                with ui.row().classes("w-full items-center no-wrap gap-2"):
                    ui.button("Add default cleanup", icon="playlist_add", on_click=lambda: add_default_cleanup()) \
                        .props("outline no-caps").mark("add_default_cleanup") \
                        .tooltip("Adds the preset of the input state as separate steps in the default order: raw = "
                                 "CI threshold 0.1, noise-grain removal (3°, ≤ 2 px, filled), void fill (≤ 4 px); "
                                 "OIM-cleaned = noise-grain removal, void fill. Ctrl+Z takes all of them back at once.")
                hl = ui.checkbox("highlight not-indexed points", value=bool(gs.get("highlight_ni"))) \
                    .props("dense").mark("highlight_ni") \
                    .tooltip("Draw the not-indexed points magenta on the map (IPF, phase, CI, IQ …), e.g. to see "
                             "which voids a fill left (voids larger than the maximum void size stay not indexed)")

                async def on_hl(e):
                    gs.set("highlight_ni", bool(e.value))
                    await show()
                hl.on_value_change(on_hl)
                clean_secs: dict[str, Section] = {}
                clean_sum: dict[str, ui.label] = {}
                for op_, icon_, flds in CLEAN_UI:
                    last_ = service.latest_step(p, ("ebsd.clean",), map_id=st["map"], operation=op_)
                    lp_ = (last_.params.get("params") if last_ else None) or {}
                    with Section(gs, f"clean_{op_}", CLEAN_LABELS[op_], icon_, group=None, sub=True) as ss:
                        for name_, kind_, label_, default_, kw_ in flds:
                            v_ = lp_.get(name_, default_)
                            if kind_ == "num":
                                ss.num(name_, label_, v_, f"clean_{name_}", **kw_)
                            elif kind_ == "select":
                                ss.select(name_, kw_["options"], v_, label_, f"clean_{name_}")
                            else:
                                ss.check(name_, label_, bool(v_), f"clean_{name_}")
                        clean_sum[op_] = ui.label("").classes("text-xs").style("overflow-wrap: anywhere") \
                            .mark(f"clean_summary_{op_}")
                        ui.button("Apply", icon="check", on_click=lambda op_=op_: apply_clean(op_)) \
                            .props("dense").mark(f"run_clean_{op_}")
                    ss.track(p, lambda op_=op_: service.latest_step(p, ("ebsd.clean",), map_id=st["map"],
                                                                    operation=op_),
                             lambda s_: dict(s_.params.get("params") or {}))
                    ss.parent = sc
                    sc.children.append(ss)
                    clean_secs[op_] = ss

                async def apply_clean(op_: str):
                    ss = clean_secs[op_]
                    if not lay.available(p, st["map"])["loaded"]:
                        await load_section_apply()
                    prm = {k: ss.v(k) for k in ss.fields}
                    for k in INT_FIELDS & set(prm):
                        prm[k] = int(prm[k] or 0)
                    step = await run_step("ebsd.clean", {"operation": op_, "params": prm}, CLEAN_LABELS[op_])
                    if step:
                        ss.applied()
                        summ = clean_summaries()
                        if summ.get(op_):
                            ui.notify(f"{CLEAN_LABELS[op_]}: {summ[op_]}", type="info", multi_line=True,
                                      timeout=12000)
                        await select_map(st["map"])

                async def add_default_cleanup():
                    if st["busy"]:
                        ui.notify("Another step is still running.", type="warning")
                        return
                    if not lay.available(p, st["map"])["loaded"]:
                        await load_section_apply()
                    st["busy"] = True
                    busy_lab.text = "default cleanup …"
                    busy_row.set_visibility(True)
                    try:
                        steps_ = await ng_run.io_bound(service.add_default_cleanup, p, st["map"])
                        ui.notify(f"Default cleanup added: {len(steps_)} steps "
                                  f"({', '.join(CLEAN_LABELS[s_.params['operation']] for s_ in steps_)})",
                                  type="positive")
                    except Exception as e:  # noqa: BLE001
                        error(e, "Default cleanup failed")
                    finally:
                        st["busy"] = False
                        busy_row.set_visibility(False)
                    if hooks.get("history"):
                        hooks["history"]()
                    await select_map(st["map"])
            sc.project = p

            def clean_summaries() -> dict[str, str]:
                """The report line of the newest step of each cleanup operation of this map (removed / filled /
                unfilled and why), shown under its Apply button."""
                from .history_panel import step_summary  # noqa: PLC0415

                out = {}
                for op_ in clean_secs:
                    s_ = service.latest_step(p, ("ebsd.clean",), map_id=st["map"], operation=op_)
                    out[op_] = step_summary(p, s_) if s_ else ""
                    clean_sum[op_].text = (f"Last applied: {out[op_]}" if out[op_] else "")
                return out

            # 2 maps and IPF key
            with PerMapSection(gs, "ipf", "Map colours", "palette", store=mc_changed,
                               tooltip="Colours of THIS map, kept with the project: IPF key and reference direction "
                                       "per phase, colour limits (per map kind), opacity, overlay line width, "
                                       "not-indexed colour. Restored when the map is opened again and after a "
                                       "restart. 'Save as default' makes the IPF keys the default for new maps.")                     as si:
                s = load_settings().figure
                for ph in ("Ti (alpha)", "Ti (beta)"):
                    k = s.ipf.get(ph) or IpfKeySetting()
                    short = ph[4:-1]
                    with ui.row().classes("w-full no-wrap gap-2 items-end"):
                        ui.label({"alpha": "α", "beta": "β"}[short]).classes("w-4 pb-2")
                        ipf_w[ph] = (si.select(f"key_{short}", IPF_KEYS, k.key, "IPF key", "ipf_key"),
                                     si.select(f"dir_{short}", ipf_dir_labels(), k.direction, "reference direction",
                                               "ipf_dir"))
                cv_row = ui.row().classes("w-full no-wrap gap-2")
                with cv_row:
                    vs["cv"] = [si.num(f"cv_{c}", f"custom {c}", v, "ipf_dir", step=0.1)
                                for c, v in zip("xyz", (s.ipf["Ti (alpha)"].custom_vector or (0.0, 0.0, 1.0)))]

                def cv_vis(_=None):
                    cv_row.set_visibility(any(dd.value == "custom" for _k, dd in ipf_w.values()))
                for _k, dd in ipf_w.values():
                    dd.on_value_change(cv_vis)
                cv_vis()
                with ui.row().classes("w-full no-wrap gap-2"):
                    vs["cmin"] = si.num("cmin", "colour min", None, "clim", step=0.1)
                    vs["cmax"] = si.num("cmax", "colour max", None, "clim", step=0.1)
                # fix 6.8.8 item 10 (report 1812): colour map of the value maps (KAM, GROD, GOS, GND, CI, fit)
                vs["cmap"] = si.select("cmap", map_cmaps(), "", "colour map", "map_cmap")
                vs["cmap"].on_value_change(lambda e: cmap_note(e.value))
                with ui.row().classes("w-full no-wrap gap-2"):
                    vs["opacity"] = si.num("opacity", "opacity (0-1)", 1.0, step=0.1, min=0, max=1)
                    vs["lw"] = si.num("lw", "overlay line width [px]", 1.0, "line_width", step=0.5, min=0.5, max=6)
                # fix 6.8.1 item 5 (report 0947): colour of not-indexed points, per map (view state: applied at once,
                # used on screen and in every export, by both backends); default in Settings
                with ui.row().classes("w-full no-wrap gap-2 items-end"):
                    vs["ni"] = ui.select(ni_options(), value=ni_value(), label="not-indexed points") \
                        .classes("grow").props("dense").mark("ni_color").tooltip(
                            "Colour of the not-indexed measurements of this map, on screen and in every export "
                            "(both backends). 'transparent' shows the background (pixel exports: alpha 0). The "
                            "default comes from Settings > Figure style.")
                    vs["ni_custom"] = ui.color_input("custom", value=ni_custom_value(), preview=True) \
                        .classes("w-36").props("dense").mark("ni_color_custom")
                    vs["ni_custom"].set_visibility(vs["ni"].value == "custom")
                vs["ni"].on_value_change(lambda e: set_ni())
                vs["ni_custom"].on_value_change(lambda e: set_ni())
                # fix 6.8.2 items 1, 11: prior-beta maps (parent IPF, fit, variant, packet), per map, in exports too
                with ui.row().classes("w-full no-wrap gap-2 items-end"):
                    vs["untr"] = ui.select(untr_options(), value=(gs.get("untransformed", st["map"]) if st["map"]
                                                                  else None) or "",
                                           label="prior β maps: untransformed α") \
                                               .classes("grow").props("dense").mark("untransformed_color").tooltip(
                            "Alpha grains the reconstruction gave no parent (no Burgers-consistent neighbour, isolated, "
                            "at the map edge ...) keep their alpha orientation. Draw them grey, black, white, hidden or "
                            "in their alpha IPF colours on every prior-β map ('prior β' tab: parent IPF, fit, variant, "
                            "packet) and in exports. Retained β stays β. Default: Settings > Figure style.")
                vs["filled"] = ui.checkbox("fill removed noise from its grain",
                                           value=lay.filled_choice(gs.get("filled_noise", st["map"])
                                                                   if st["map"] else None)) \
                                                                       .props("dense").mark("filled_noise").tooltip(
                        "The reconstruction removes indexed grains of <= 2 pixels as noise (its own cleanup). Ticked: "
                        "those pixels take the parent orientation and grain of the grain they lie in (majority of the "
                        "neighbours). Unticked: shown as not indexed, as before. Grain statistics are the same either "
                        "way (they come from the grains).")
                vs["untr"].on_value_change(lambda e: set_recon_display())
                vs["filled"].on_value_change(lambda e: set_recon_display())
                ui.label("OIM axes: X = −A2, Y = −A1, Z = −A3 (EDAX setting 2): IPF-X = OIM IPF along A2, IPF-Y = "
                         "along A1, IPF-Z = OIM [001].").classes("text-xs ti-muted").mark("ipf_oim_axes")                     .tooltip("Checked against OIM Analysis on JU04_area4 (docs/orientation_check.md): app x (right) = "
                             "−A2, app y (down) = −A1, app z (into the screen) = −A3. A direction and its opposite have "
                             "the same IPF colour, so the maps match OIM's IPF maps along A2, A1 and A3 ([001]).")
                si_defaults.update(si.defaults)
                ui.label("Scale bar, colour bar and IPF key: the legend buttons in the map toolbar (next to 'Overlays') show them on the map; "
                         "drag them into place, the export puts them exactly there.").classes("text-xs ti-muted")

                async def apply_ipf():
                    await show()
                    fk = kind.value if kind.value in ("ipf", "phase", "ci", "iq", "fit", "kam", "grod", "gos", "gnd",
                                                      "boundaries", "burgers", *lay.PRIAS_KINDS) else None
                    if fk:
                        lp = layer_params()
                        step = await run_step("figure", {"kind": fk, "overlays": list(st["ovsel"]),
                                                         **({"ipf_keys": lp.ipf_keys} if lp.ipf_keys else {}),
                                                         **({"clim": lp.clim} if lp.clim else {})}, f"figure {fk}")
                        if step:
                            show_image(p.root / step.outputs["figure"].path, f"{fk} figure ({step.backend})",
                                       focus=False, step=step)
                    si.applied()

                def save_default():
                    stt = load_settings()
                    for ph, (kk, dd) in ipf_w.items():
                        stt.figure.ipf[ph] = IpfKeySetting(
                            key=kk.value, direction=dd.value,
                            custom_vector=tuple(float(c.value or 0) for c in vs["cv"]) if dd.value == "custom" else None,
                            key_in_figure=stt.figure.ipf.get(ph, IpfKeySetting()).key_in_figure)
                    ui.notify(f"IPF keys saved as default ({save_preferences(stt)})", type="positive")

                async def draw_key():
                    ph = "Ti (beta)" if kind.value == "parent_ipf" else "Ti (alpha)"
                    kk, dd = ipf_w[ph]
                    prm = {"kind": "ipf_key", "phases": [ph], "key": kk.value, "direction": dd.value}
                    if dd.value == "custom":
                        prm["custom_vector"] = [float(c.value or 0) for c in vs["cv"]]
                    step = await run_step("figure", prm, "IPF key")
                    if step:
                        show_image(p.root / step.outputs["figure"].path, f"IPF key {ph} ({step.backend})", step=step)
                with ui.row().classes("w-full gap-2"):
                    ui.button("Apply", icon="check", on_click=apply_ipf).mark("viewer_apply")
                    ui.button("IPF key", icon="donut_large", on_click=draw_key).props("outline").mark("viewer_ipfkey")
                    ui.button("Save as default", on_click=save_default).props("flat")

            # 3 grains and boundaries
            with Section(gs, "grains", "Grains and boundaries", "border_style") as sg:
                with ui.row().classes("w-full no-wrap gap-2"):
                    sg.num("hagb_deg", "HAGB [°]", g(lg, "grains", "hagb_deg", default=15.0), step=1, min=0)
                    sg.num("lagb_deg", "LAGB [°]", g(lg, "grains", "lagb_deg", default=2.0), step=0.5, min=0)
                with ui.row().classes("w-full no-wrap gap-2"):
                    sg.num("alpha", "gap bridging α", g(lg, "grains", "alpha", default=3.1), step=0.1, min=0)
                    sg.num("min_px", "min. grain [px]", g(lg, "grains", "min_px", default=1), "grain_min_px", step=1,
                           min=1)
                sg.num("burgers_tol_deg", "Burgers tolerance [°]", g(lg, "boundaries", "burgers_tol_deg", default=3.0),
                       step=0.5, min=0)

                async def apply_grains():
                    """On the α map: α grains of the loaded / cleaned map. On the prior β tab: prior-β grains of the
                    newest reconstruction (grains.calc on the parent map, fix 3.10). Stays on that tab and switches
                    the new HAGB overlay on there."""
                    t = tabkey()
                    prm = grains_params()
                    if t == "beta":
                        r_ = service.latest_step(p, ("recon.run",), map_id=st["map"])
                        if r_ is None:
                            ui.notify("Reconstruct the prior-β map first (section 'Prior-β reconstruction').",
                                      type="warning")
                            return
                        prm["source"] = r_.id
                    step = await run_step("grains.calc", prm, "prior-β grains" if t == "beta" else "grains")
                    if step:
                        sg.applied()
                        n = step.metrics.get("n_grains")
                        ovs = gs.get("overlays", st["map"])
                        ovs = dict(ovs) if isinstance(ovs, dict) else {"alpha": ovs or []}
                        ovs[t] = sorted(set(ovs.get(t) or []) | {"hagb"},
                                        key=lay.OVERLAYS.index)
                        gs.set("overlays", st["map"], ovs)
                        await select_map(st["map"], tab=t)
                        if n:
                            status.text = f"{int(n)} {'prior-β ' if t == 'beta' else ''}grains"
                ui.button("Apply", icon="check", on_click=apply_grains).mark("run_grains")

            def grains_params() -> dict:
                return {"grains": {"hagb_deg": sg.v("hagb_deg"), "lagb_deg": sg.v("lagb_deg"), "alpha": sg.v("alpha"),
                                   "min_px": int(sg.v("min_px") or 1)},
                        "boundaries": {"burgers_tol_deg": sg.v("burgers_tol_deg")}}

            # 4 KAM / GROD / GOS / GND
            with Section(gs, "kam", "KAM / GROD / GOS / GND", "blur_on") as sk:
                ui.label("Pick KAM, GROD, GOS or GND in the 'map' list of the map toolbar: each is computed the first "
                         "time it is shown (inside the α grains of 'Grains and boundaries'). These are their "
                         "parameters; Apply recomputes the map shown.").classes("text-xs ti-muted")
                ui.label("KAM").classes("text-sm font-semibold")
                with ui.row().classes("w-full no-wrap gap-2"):
                    sk.num("kam_order", "KAM order", g(lk, "kam_order", default=1), step=1, min=1, max=5)
                    sk.num("kam_threshold_deg", "KAM cutoff [°]", g(lk, "kam_threshold_deg", default=5.0), step=0.5,
                           min=0)
                ui.label("GND").classes("text-sm font-semibold")
                with ui.row().classes("w-full no-wrap gap-2"):
                    sk.select("gnd_stencil", ["1hop", "oneSided", "full"], g(lgnd, "gnd_stencil", default="1hop"),
                              "GND stencil")
                    sk.num("poisson", "Poisson's ratio", g(lgnd, "poisson", default=0.34), step=0.01, min=0, max=0.5)
                ui.label("GROD and GOS have no parameters (grain mean orientation of the α grains).") \
                    .classes("text-xs ti-muted")

                async def apply_kam():
                    k = kind.value if kind.value in ON_DEMAND else None
                    if k is None:
                        ui.notify("Show KAM, GROD, GOS or GND first (the 'map' list of the map toolbar); Apply "
                                  "recomputes the map shown with these parameters.", type="warning", multi_line=True)
                        return
                    if await compute_kind(k):
                        sk.applied()
                        await show()
                ui.button("Apply", icon="check", on_click=apply_kam).mark("run_map")

            # 5 reconstruction
            with Section(gs, "recon", "Prior-β reconstruction", "hub") as sr:
                meth = g(lr, "method", default="variantGraph")
                vg = meth == "variantGraph"
                sr.select("method", ["variantGraph", "graph"], meth, "method")
                with ui.row().classes("w-full no-wrap gap-2"):
                    sr.num("threshold", "threshold [°]", g(lr, "vgThreshold" if vg else "graphThreshold",
                                                            default=5.0 if vg else 2.0), "vgThreshold", step=0.5, min=0)
                    sr.num("tolerance", "tolerance [°]", g(lr, "vgTolerance" if vg else "graphTolerance", default=1.5),
                           "vgTolerance", step=0.1, min=0)
                sr.num("segAngle", "α grain angle [°]", g(lr, "segAngle", default=1.5), step=0.1, min=0)
                # orientation relationship (fix 6.8.8 items 1-3): the user checks the refinement and decides
                with ui.column().classes("w-full gap-1 ti-card p-2").mark("or_box"):
                    ui.label("Orientation relationship").classes("text-sm font-semibold")
                    or_info = ui.label("Burgers OR is used. 'Check OR refinement' fits the OR to this map (same "
                                       "cleanup and α grains as the reconstruction) and shows how far it is from "
                                       "Burgers; then you choose.").classes("text-xs ti-muted").mark("or_info")
                    or_warn = ui.label("").classes("text-xs ti-warn-box").mark("or_warn")
                    or_warn.set_visibility(False)
                    # fix 6.8.9 item 2a: the check's details (refined OR, plane / direction deviations, pairs, fit)
                    with ui.expansion("Details").props("dense").classes("w-full text-xs").mark("or_details") \
                            as or_details:
                        or_detail = ui.label("").classes("text-xs ti-muted").mark("or_detail")
                    or_details.set_visibility(False)
                    with ui.column().classes("w-full gap-1"):
                        or_check_btn = ui.button("Check OR refinement", icon="biotech") \
                            .props("outline no-caps").classes("w-full") \
                            .mark("run_or_check").tooltip("Refines the OR on this map with the reconstruction's "
                                                          "cleanup and α grains and reports it; nothing changes "
                                                          "until you choose the refined OR")
                        or_toggle = ui.button("Burgers OR", icon="swap_horiz").props("no-caps unelevated") \
                            .classes("w-full") \
                            .mark("or_toggle").tooltip("The OR the reconstruction, the parameter sweep and the "
                                                       "scratch repair use. Click to switch between Burgers and "
                                                       "the refined OR of the check")
                with ui.row().classes("w-full no-wrap gap-2"):
                    sr.select("mergeMode", ["single", "progressive"], g(lr, "mergeMode", default="single"), "merge")
                    sr.num("mergeThreshold", "merge threshold [°]", g(lr, "mergeThreshold", default=3.0), step=0.5,
                           min=0)
                # minimum grain size (2026-12-08/09): smaller beta grains / untransformed alpha grains merged into a
                # beta neighbour; one size field with a px | µm toggle (px -> min*Px, µm -> min*ECD)
                incl_max = int(g(lr, "inclusionMaxSize", default=5) or 0)    # no field: kept as recorded (MCP sets it)
                for who_, lab_ in (("Parent", "merge β <"), ("Child", "merge α (no β) <")):
                    px_ = int(g(lr, f"min{who_}Px", default=0) or 0)
                    with ui.row().classes("w-full no-wrap gap-2 items-end"):
                        sr.num(f"min{who_}ECD", lab_, px_ or g(lr, f"min{who_}ECD", default=0.0), step=1, min=0)
                        sr.toggle(f"min{who_}Unit", ["px", "µm"], "px" if px_ else "µm").classes("shrink-0")
                        sr.select(f"min{who_}Host", ["boundary", "orientation"],
                                  g(lr, f"min{who_}Host", default="boundary"), "into neighbour by") \
                            .bind_visibility_from(sr.fields[f"min{who_}ECD"], "value",
                                                  backward=lambda v: bool(v and v > 0))
                # fix 6.8.2 item 2: optional second voting round for the grains left untransformed
                with ui.row().classes("w-full no-wrap gap-2 items-end"):
                    sr.check("reconsider", "reconsider left-over grains", bool(g(lr, "reconsider", default=False))).classes("grow")
                    sr.num("reconsiderThreshold", "threshold [°]", g(lr, "reconsiderThreshold", default=2.5), step=0.5,
                           min=0.5).classes(remove="w-full", add="w-28 shrink-0").bind_visibility_from(sr.fields["reconsider"], "value")

                def or_grain() -> dict:
                    return {"segAngle": sr.v("segAngle")}

                def or_state() -> dict:
                    from ..ops_recon import or_check_status  # noqa: PLC0415

                    try:
                        return or_check_status(p, st["map"], or_grain()) if st["map"] else {"state": "none"}
                    except Exception:  # noqa: BLE001  (never breaks the section)
                        return {"state": "none"}

                def or_choice() -> str:
                    """The OR in use: refined only when chosen AND the check is current (else Burgers)."""
                    want = gs.get("or_choice", st["map"], default="burgers") if st["map"] else "burgers"
                    s_ = or_state()
                    ok = s_["state"] == "current" and not (s_.get("report") or {}).get("failed")
                    return "refined" if want == "refined" and ok else "burgers"

                def or_refresh() -> None:
                    s_ = or_state()
                    rep = s_.get("report") or {}
                    dev = rep.get("dev_deg")
                    failed = bool(rep.get("failed"))
                    bad = failed or (dev is not None and dev > rep.get("warn_deg", 5.0))
                    ch = or_choice()
                    if s_["state"] == "none":
                        or_info.text = ("Burgers OR is used. 'Check OR refinement' fits the OR to this map (same "
                                        "cleanup and α grains as the reconstruction) and shows how far it is from "
                                        "Burgers; then you choose.")
                        or_details.set_visibility(False)
                    else:
                        ro = rep.get("refined_or") or {}
                        or_info.text = (f"Check {s_['step'].id} ({rep.get('backend')}): "
                                        + ("refinement failed" if failed else f"refined OR {dev:.2f}° from Burgers")
                                        + (f" — OUTDATED: {s_['why']}; Burgers is used until you check again."
                                           if s_["state"] == "outdated" else "."))
                        fit_ = (f" Median misfit of the α/α pairs: {rep['misfit_median_refined_deg']:.2f}° refined, "
                                f"{rep['misfit_median_burgers_deg']:.2f}° Burgers."
                                if rep.get("misfit_median_refined_deg") is not None else "")
                        or_detail.text = (f"Refined OR {dev:.2f}° from Burgers, fitted on "
                                          f"{rep.get('n_pairs_c2c', 0):,} α/α grain pairs"
                                          + (f" and {rep['n_pairs_p2c']:,} β/α pairs" if rep.get("n_pairs_p2c")
                                             else "")
                                          + f". {ro.get('text', '')}.{fit_}"
                                          + (f" Failed: {rep.get('fail_reason')}." if failed else ""))
                        or_details.set_visibility(True)
                    or_warn.text = (("⚠ OR refinement failed – Burgers kept" if failed else
                                     f"⚠ {dev:.2f}°: OR refinement not recommended") if bad else "")
                    or_warn.set_visibility(bool(bad) and s_["state"] == "current")
                    usable = s_["state"] == "current" and not failed
                    or_toggle.set_enabled(usable)
                    or_toggle.text = ("Refined OR" + (f" ({dev:.2f}°, not recommended)" if bad else
                                                      f" ({dev:.2f}°)") if ch == "refined" else "Burgers OR")
                    or_toggle.props(f"color={'warning' if ch == 'refined' and bad else 'primary'}")
                    sr.note.text = ("OR: " + ("refined" if ch == "refined" else "Burgers")
                                    + (" · refinement failed" if failed else
                                       f" · check {dev:.2f}°" if dev is not None else " · not checked")
                                    + (" (outdated)" if s_["state"] == "outdated" else "")
                                    + (" ⚠" if bad and s_["state"] == "current" else ""))
                    sr.note.set_visibility(True)

                def or_flip() -> None:
                    if not st["map"]:
                        return
                    new = "burgers" if or_choice() == "refined" else "refined"
                    gs.set("or_choice", st["map"], new)
                    or_refresh()
                    rep_ = or_state().get("report") or {}
                    if new == "refined" and rep_.get("dev_deg", 0) > rep_.get("warn_deg", 5.0):
                        ui.notify(f"Refined OR chosen although it is {rep_['dev_deg']:.2f}° from Burgers (not "
                                  "recommended). Apply the reconstruction to use it.", type="warning",
                                  multi_line=True)
                    else:
                        ui.notify(f"{'Refined' if new == 'refined' else 'Burgers'} OR chosen: Apply the "
                                  "reconstruction (or run the sweep / scratch repair) to use it.", type="info")
                or_toggle.on_click(or_flip)

                async def run_or_check():
                    step = await run_step("recon.or_check", {"params": or_grain()}, "OR refinement check",
                                          channel=st["pch"])
                    if step:
                        or_refresh()
                        rep_ = or_state().get("report") or {}
                        if rep_.get("warning"):
                            ui.notify("⚠ " + rep_["warning"], type="warning", timeout=8000)
                or_check_btn.on_click(run_or_check)
                sr.fields["segAngle"].on_value_change(lambda _e: or_refresh())
                hooks["or_refresh"] = or_refresh
                or_refresh()

                def rparams() -> dict:
                    d = {"method": sr.v("method"), "segAngle": sr.v("segAngle"), "orChoice": or_choice(),
                         "mergeMode": sr.v("mergeMode"),
                         "mergeThreshold": sr.v("mergeThreshold"), "inclusionMaxSize": incl_max,
                         "reconsider": bool(sr.v("reconsider")), "reconsiderThreshold": sr.v("reconsiderThreshold") or 2.5}
                    for who_ in ("Parent", "Child"):                 # one size field + px | µm toggle per row
                        v_ = float(sr.v(f"min{who_}ECD") or 0)
                        px_ = sr.v(f"min{who_}Unit") == "px"
                        d.update({f"min{who_}ECD": 0.0 if px_ else v_, f"min{who_}Px": int(round(v_)) if px_ else 0,
                                  f"min{who_}Host": sr.v(f"min{who_}Host")})
                    if sr.v("method") == "variantGraph":
                        d.update(vgThreshold=sr.v("threshold"), vgTolerance=sr.v("tolerance"))
                    else:
                        d.update(graphThreshold=sr.v("threshold"), graphTolerance=sr.v("tolerance"))
                    return d

                async def apply_recon():
                    step = await run_step("recon.run", {"params": rparams()}, "reconstruction")
                    if step:
                        sr.applied()
                        # the summary goes to Results, but the prior-beta MAP gets the focus (its own map tab)
                        show_block(lambda: recon_summary(p, step), f"Reconstruction {step.id} ({step.backend})",
                                   focus=False, step=step)
                        gs.set("layer", st["map"], "beta", "parent_ipf")
                        ovs = gs.get("overlays", st["map"])
                        if isinstance(ovs, dict):                  # a new reconstruction shows its boundaries
                            ovs.pop("beta", None)
                            gs.set("overlays", st["map"], ovs)
                        await select_map(st["map"], draw=True, tab="beta")
                        ui.notify("Prior-β map shown on the 'prior β' tab; the numbers are on the Results tab.",
                                  type="info")
                ui.button("Apply", icon="check", on_click=apply_recon).mark("run_recon")
                recon_figs = ui.column().classes("w-full gap-1")
                with recon_figs:
                    ui.separator().classes("my-2")
                    ui.label("Figures").classes("text-sm font-semibold")
                with ui.row().classes("w-full no-wrap gap-2 items-end").bind_visibility_from(recon_figs, "visible"):
                    rfk = sr.select("fig", RECON_FIG_KINDS, "parent_ipf", "figure", "recon_fig")

                    async def recon_fig():
                        step = await run_step("recon.figure", {"kind": rfk.value}, f"figure {rfk.value}")
                        if step:
                            show_image(p.root / step.outputs["figure"].path, f"{rfk.value} ({step.backend})",
                                       step=step)
                    ui.button("Draw", icon="brush", on_click=recon_fig).props("outline").mark("run_recon_fig")
                ui.label("Parameter sweep").classes("text-sm font-semibold mt-2")
                sr.text("sweep_thr", "thresholds [°]", "5, 8", "sweep_thr")
                sr.text("sweep_merge", "merge thresholds [°]", "0.5, 3, 6", "sweep_merge")

                async def sweep():
                    name = "vgThreshold" if sr.v("method") == "variantGraph" else "graphThreshold"
                    step = await run_step("recon.sweep", {"base": {**rparams(), "sweep": []},
                                                          "grid": {name: _floats(sr.v("sweep_thr")),
                                                                   "mergeThreshold": _floats(sr.v("sweep_merge"))}},
                                          "sweep")
                    if step:
                        show_block(lambda: sweep_table(p, step), f"Parameter sweep {step.id}", step=step)
                ui.button("Run sweep", icon="tune", on_click=sweep).props("outline").mark("run_sweep")

            # 6 grain size: works on the map tab it is started from (α map: α grains / laths / colonies; prior β tab:
            # prior-β grains of the newest reconstruction)
            with Section(gs, "grainsize", "Grain size", "straighten") as sz:
                gs_title = sz.title_label
                ga = ui.label("α grains = grains at the lath boundary angle below (an existing segmentation with "
                              "that angle is reused).").classes("text-xs ti-muted")
                gb_ = ui.label("Prior-β grains of the newest reconstruction (ECD; width / length across / along the "
                               "build direction when it is entered).").classes("text-xs ti-muted")
                tab_vis.extend([(ga, "alpha"), (gb_, "beta")])
                with ui.row().classes("w-full no-wrap gap-2"):
                    _gs_g = next((s_ for s_ in p.recipe().steps if s_.id == ls.get("grains")), None)
                    gh = sz.num("hagb", "lath boundary [°]",
                                g(_gs_g.params if _gs_g else {}, "grains", "hagb_deg", default=15.0), "gs_hagb",
                                step=1, min=0)
                    sz.num("min_px", "min. grain [px]", g(ls, "min_px", default=5), "gs_min_px", step=1, min=1)
                tab_vis.append((gh, "alpha"))
                sz.check("exclude_edge", "exclude edge grains", g(ls, "exclude_edge", default=True))
                arow = ui.row().classes("w-full no-wrap gap-2")
                with arow:
                    sz.num("lath_min_aspect", "lath aspect ≥", g(ls, "lath_min_aspect", default=2.0), step=0.5, min=1)
                    sz.num("colony_tol", "colony tol. [°]", g(ls, "colony", "burgers_tol_deg", default=3.0), step=0.5,
                           min=0)
                tab_vis.append((arow, "alpha"))
                bsp = sz.num("beta_line_spacing_um", "β line spacing [µm]", g(ls, "beta_line_spacing_um", default=1.0),
                             step=0.5, min=0.1)
                tab_vis.append((bsp, "beta"))

                async def apply_gs():
                    common = {"min_px": int(sz.v("min_px") or 1), "exclude_edge": sz.v("exclude_edge")}
                    if tabkey() == "beta":
                        step = await run_step("grainsize.run", {
                            **common, "target": "prior_beta", "beta_line_spacing_um": sz.v("beta_line_spacing_um")},
                            "prior-β grain size")
                    else:
                        hagb = float(sz.v("hagb") or 15.0)
                        from ..ops_ebsd import grains_target  # noqa: PLC0415

                        g_ = next((s_ for s_ in reversed(p.recipe().steps)
                                   if s_.op == "grains.calc" and not s_.stale and s_.params.get("map_id") == st["map"]
                                   and grains_target(p, s_) == "alpha"
                                   and abs(float(s_.params["grains"]["hagb_deg"]) - hagb) < 1e-9), None)
                        if g_ is None:
                            g_ = await run_step("grains.calc", {"grains": {"hagb_deg": hagb}}, "grains")
                            if not g_:
                                return
                        step = await run_step("grainsize.run", {
                            **common, "target": "alpha", "grains": g_.id, "lath_min_aspect": sz.v("lath_min_aspect"),
                            "colony": {"burgers_tol_deg": sz.v("colony_tol")}}, "α grain size")
                    if step:
                        sz.applied()
                        show_block(lambda: grainsize_summary(p, step), f"Grain size {step.id} ({step.backend})",
                                   step=step)
                        update_tab_parts(tabkey(), lay.available(p, st["map"]))
                ui.button("Apply", icon="check", on_click=apply_gs).mark("run_gs")
                gs_fig_row = ui.column().classes("w-full gap-1 mt-2")
                vset = views.settings(p.root, st["map"]) if st["map"] else {}     # view settings of this map
                with gs_fig_row:
                    ui.label("Histograms and the colony map").classes("text-sm font-semibold") \
                        .tooltip("Drawing a figure is display, not analysis: it is not a recipe step and does not "
                                 "appear in History. Its settings are kept per map (like export settings).")
                    figw: dict = {}               # view settings, not section drafts (no 'changed' badge)
                    figw["kind"] = ui.select(GS_FIG_LABELS, value=vset.get("kind", "alpha_ecd"), label="figure") \
                        .classes("w-full").tooltip(tip("gs_fig")).mark("grainsize_fig")
                    gfk = figw["kind"]
                    not_map = {"backward": lambda v: v != "colony_map"}
                    figw["bin_width_um"] = ui.number("bin width [µm] (empty = automatic)",
                                                     value=vset.get("bin_width_um"), step=0.5, min=0) \
                        .props("clearable").classes("w-full").tooltip(tip("gs_bin")).mark("grainsize_bin_um")
                    figw["bin_width_um"].bind_visibility_from(gfk, "value", **not_map)
                    with ui.row().classes("w-full no-wrap gap-2").bind_visibility_from(gfk, "value", **not_map):
                        figw["min_um"] = ui.number("shown from [µm]", value=vset.get("min_um"), step=0.5, min=0) \
                            .props("clearable").classes("w-full").tooltip(tip("gs_range")).mark("grainsize_min_um")
                        figw["max_um"] = ui.number("up to [µm]", value=vset.get("max_um"), step=1, min=0) \
                            .props("clearable").classes("w-full").tooltip(tip("gs_range")).mark("grainsize_max_um")
                    figw["lognormal_fit"] = ui.checkbox("log-normal fit", value=bool(vset.get("lognormal_fit"))) \
                        .props("dense").tooltip(tip("gs_lognormal")).mark("grainsize_lognormal_fit")
                    figw["lognormal_fit"].bind_visibility_from(gfk, "value", **not_map)

                    def fig_params() -> dict:
                        prm = {"kind": gfk.value}
                        if gfk.value != "colony_map":
                            for k_ in ("bin_width_um", "min_um", "max_um"):
                                if figw[k_].value not in (None, ""):
                                    prm[k_] = float(figw[k_].value)
                            prm["lognormal_fit"] = bool(figw["lognormal_fit"].value)
                        return prm

                    def keep_fig_settings(_=None):            # view state: saved as the user changes it
                        if st["map"]:
                            views.set_settings(p.root, st["map"], "grainsize.figure", fig_params())
                    for w_ in figw.values():
                        w_.on_value_change(keep_fig_settings)
                    with ui.row().classes("w-full no-wrap gap-2 items-end"):
                        ui.space()

                        async def gs_fig():
                            prm = {"map_id": st["map"], **fig_params()}
                            from ..ops_grainsize import grainsize_step_for  # noqa: PLC0415

                            sid = grainsize_step_for(p, st["map"], "prior_beta" if gfk.value in GS_BETA_KINDS
                                                     else "alpha")
                            s_ = p.recipe().step(sid) if sid else None
                            if st["busy"]:
                                ui.notify("Another step is still running.", type="warning")
                                return
                            st["busy"] = True
                            try:
                                step = await ng_run.io_bound(service.draw_view, p, "grainsize.figure", prm,
                                                             s_.backend if s_ else None)
                            except Exception as e:  # noqa: BLE001
                                error(e, "The grain-size figure could not be drawn")
                                return
                            finally:
                                st["busy"] = False
                            show_image(p.root / step.outputs["figure"].path,
                                       f"{GS_FIG_LABELS[gfk.value]} ({step.backend})", step=step)
                        ui.button("Draw", icon="brush", on_click=stable(gs_fig)).props("outline") \
                            .mark("run_gs_fig").tooltip("Draw the figure with the backend that computed the grain "
                                                        "size (display only: no recipe step)")

                async def gs_oim():
                    f = await dialogs.open_files("OIM grain file", gs.get("last_folder") or "",
                                                 [("Text", "*.txt;*.csv")], multiple=False)
                    if not f:
                        return
                    s_ = service.latest_step(p, ("grainsize.run",), map_id=st["map"])
                    step = await run_step("grainsize.compare_oim", {"file": f[0]}, "OIM grain-size comparison",
                                          s_.backend if s_ else None)
                    if step:
                        show_image(p.root / step.outputs["comparison"].path, "Grain size vs OIM")
                oim_btn = ui.button("Compare with an OIM grain file…", icon="fact_check", on_click=gs_oim) \
                    .props("flat").tooltip(tip("gs_oim"))
                tab_vis.append((oim_btn, "alpha"))                   # compares α grains only

            # 6a' EXPERIMENTAL scratch repair (fix 6.8.3 item 13, report 1417)
            lr_ = lastp("ebsd.scratch_repair")
            with Section(gs, "scratch", "Scratch repair (experimental)", "healing",
                         tooltip="EXPERIMENTAL. Fills a scratch from both sides: prior-β grains along the band "
                                 "normal from the two band edges (a parent boundary is continued straight across the "
                                 "band from where it enters to where it leaves), then α continues the laths across "
                                 "the band (copied along the lath direction of a variant of the filled parent, else "
                                 "along the band normal; only variants of that parent are kept). A recipe step like "
                                 "a cleanup operation: Undo / Ctrl+Z takes it back, the loaded map is never "
                                 "changed. pymtex only for now.") as ssr:
                ui.label("EXPERIMENTAL. 1) Draw the scratch with the 'line' or 'polyline' tool of the 'tool' list in "
                         "the map toolbar. 2) Pick it below; Preview shows the band (orange on the map) and the IQ / "
                         "CI / KAM profile across the line with a suggested width. 3) Apply: needs a prior-β "
                         "reconstruction of this map; the reconstruction and the other results of the map are then "
                         "updated automatically (Settings).").classes("text-xs ti-muted")

                def line_options() -> dict:
                    try:
                        out = {}
                        for a in load_annotations(p, st["map"]):
                            if a.type in ("line", "polyline") and len(a.xy) >= 2:
                                L_ = float(np.hypot(*np.diff(np.asarray(a.xy, float), axis=0).T).sum())
                                out[a.id] = f"{a.type} {a.text or a.id} ({L_:.0f} µm)"
                        return out
                    except Exception:  # noqa: BLE001
                        return {}
                lo_ = line_options()
                sline = ui.select(lo_, value=next(iter(lo_), None), label="scratch line (drawn annotation)") \
                    .classes("w-full").mark("scratch_line") \
                    .tooltip("Lines and polylines drawn on this map ('tool' list in the map toolbar)")
                sline.on("focus", lambda: sline.set_options(line_options(), value=sline.value
                                                             if sline.value in line_options() else
                                                             next(iter(line_options()), None)))
                with ui.row().classes("w-full no-wrap gap-2"):
                    ssr.num("width_um", "width [µm]", g(lr_, "width_um", default=5.0), "scratch_width", step=0.5,
                            min=0.2, max=100).classes("min-w-0 flex-1")
                    ssr.num("search_um", "reach [µm]", g(lr_, "search_um", default=5.0), "scratch_reach", step=1,
                            min=0.5, max=100).classes("min-w-0 flex-1")
                ssr.num("min_parent_um2", "min. parent grain [µm²]", g(lr_, "min_parent_um2", default=50.0),
                        "scratch_min_parent", step=10, min=0)
                # fix 6.8.8 item 7: measured points that fit their parent grain are kept (default)
                with ui.row().classes("w-full no-wrap gap-2 items-end"):
                    ssr.check("only_damaged", "repair only damaged points",
                              bool(g(lr_, "only_damaged", default=True)), "scratch_only_damaged") \
                        .classes("grow")
                    ssr.num("ci_min", "CI below", g(lr_, "ci_min", default=0.1), "scratch_ci_min", step=0.05, min=0,
                            max=1).classes(remove="w-full", add="w-24 shrink-0") \
                        .bind_visibility_from(ssr.fields["only_damaged"], "value")
                ssr.check("exclude_from_statistics", "leave repaired points out of texture / elastic results",
                          bool(g(lr_, "exclude_from_statistics", default=False)), "scratch_exclude")
                mk = ui.checkbox("show repaired points (cyan)", value=bool(gs.get("mark_repaired", st["map"] or "_"))) \
                    .props("dense").mark("scratch_mark") \
                    .tooltip("Draw repaired points cyan on the map; otherwise the legend only lists their number")

                async def on_mk(e):
                    gs.set("mark_repaired", st["map"], bool(e.value))
                    await show()
                mk.on_value_change(on_mk)
                sinfo = ui.label("").classes("text-sm").mark("scratch_info")
                prof_box = ui.column().classes("w-full gap-1").mark("scratch_profile")      # fix 6.8.4 item 1

                def width_warning() -> None:
                    pr = st.get("scratch_prof")
                    wl = st.get("scratch_warn")
                    if not pr or not pr.get("suggested_width_um") or wl is None:
                        return
                    sw = pr["scratch_to_um"] - pr["scratch_from_um"]
                    w_ = float(ssr.v("width_um") or 0)
                    wide = w_ > 2 * sw and w_ - sw > 2.0
                    wl.set_text(f"⚠ The band ({w_:g} µm) is much wider than the scratch ({sw:.1f} µm in the "
                                "profile): good points next to it would be replaced too." if wide else "")
                    wl.set_visibility(wide)

                async def profile_scratch(a_) -> None:
                    import base64  # noqa: PLC0415

                    from ..ops_repair import profile, profile_png  # noqa: PLC0415

                    try:
                        pr = await ng_run.io_bound(profile, p, st["map"], a_.xy)
                        png = await ng_run.io_bound(profile_png, pr, float(ssr.v("width_um") or 0))
                    except Exception as e:  # noqa: BLE001
                        prof_box.clear()
                        with prof_box:
                            ui.label(f"Profile not available: {e}").classes("text-xs ti-muted")
                        return
                    st["scratch_prof"] = pr
                    prof_box.clear()
                    with prof_box:
                        ui.image("data:image/png;base64," + base64.b64encode(png).decode()).classes("w-full") \
                            .mark("scratch_profile_img").tooltip(
                                "Median IQ, CI" + (" and KAM" if pr.get("has_kam") else "") + " across the drawn "
                                "line (each scaled to its own range); orange = the scratch found in the profile, "
                                "dashed = the band edges of the width set above" + (
                                    "" if pr.get("has_kam") else ". KAM: compute it first (section 'KAM / GROD / "
                                                                 "GOS / GND') to include it"))
                        sug = pr.get("suggested_width_um")
                        with ui.row().classes("w-full items-center gap-2 no-wrap"):
                            ui.label(f"Suggested width: {sug:g} µm (scratch {pr['scratch_from_um']:.1f} to "
                                     f"{pr['scratch_to_um']:.1f} µm from the line)" if sug else
                                     "No scratch stands out in the IQ / CI profile across this line.") \
                                .classes("text-xs grow").mark("scratch_suggest")
                            if sug:
                                ui.button("Use", on_click=lambda v=sug: setattr(ssr.fields["width_um"], "value", v)) \
                                    .props("dense flat no-caps size=sm").mark("scratch_use_width") \
                                    .tooltip("Set the width to the suggested one")
                        st["scratch_warn"] = ui.label("").classes("text-xs text-amber-800").mark("scratch_warn")
                        st["scratch_warn"].set_visibility(False)
                    width_warning()

                ssr.fields["width_um"].on_value_change(lambda _e: width_warning())

                def scratch_line():
                    a_ = next((a for a in load_annotations(p, st["map"]) if a.id == sline.value), None)
                    if a_ is None:
                        ui.notify("Draw the scratch first: 'line' or 'polyline' tool of the 'tool' list in the map "
                                  "toolbar, then pick it in 'scratch line'.", type="warning")
                    return a_

                async def preview_scratch():
                    a_ = scratch_line()
                    if a_ is None:
                        return
                    from ..ops_repair import preview  # noqa: PLC0415

                    w_ = float(ssr.v("width_um") or 0)
                    try:
                        pv = await ng_run.io_bound(preview, p, st["map"], a_.xy, w_)
                    except Exception as e:  # noqa: BLE001
                        error(e, "Preview failed")
                        return
                    st["band"] = {"polyline": [list(v) for v in a_.xy], "width_um": w_}
                    sinfo.set_text(f"Preview: {pv['n_band']:,} points in the band (orange on the map)"
                                   + (f", {pv['n_not_indexed']:,} of them not indexed" if pv["n_not_indexed"] else ""))
                    await show()
                    await profile_scratch(a_)

                async def clear_preview():
                    st["band"] = None
                    st["scratch_prof"] = None
                    sinfo.set_text("")
                    prof_box.clear()
                    await show()

                async def apply_scratch():
                    a_ = scratch_line()
                    if a_ is None:
                        return
                    prm = {"polyline": [list(v) for v in a_.xy], "width_um": float(ssr.v("width_um") or 0),
                           "search_um": float(ssr.v("search_um") or 5), "min_parent_um2":
                           float(ssr.v("min_parent_um2") or 0),
                           "exclude_from_statistics": bool(ssr.v("exclude_from_statistics")),
                           "only_damaged": bool(ssr.v("only_damaged")), "ci_min": float(ssr.v("ci_min") or 0.1)}
                    st["band"] = None
                    step = await run_step("ebsd.scratch_repair", prm, "scratch repair (experimental)",
                                          backend="pymtex")
                    if step:
                        ssr.applied()
                        await show()                  # the preview band goes, the repaired map shows
                        try:
                            sinfo.set_text(json.loads((p.root / step.outputs["report"].path)
                                                      .read_text(encoding="utf-8"))["summary"])
                        except (OSError, ValueError, KeyError):
                            pass
                with ui.row().classes("w-full gap-2"):
                    ui.button("Preview", icon="visibility", on_click=preview_scratch).props("outline") \
                        .mark("scratch_preview")
                    ui.button("Clear preview", icon="visibility_off", on_click=clear_preview).props("flat") \
                        .mark("scratch_clear")
                    ui.button("Apply", icon="check", on_click=apply_scratch).mark("run_scratch") \
                        .tooltip("Adds the step 'Scratch repair (experimental)'; Undo / Ctrl+Z takes it back")

            # 6b texture (phase 6.7): ODF, pole figures, inverse pole figures in the specimen frame
            lt = lastp("texture.run")

            with Section(gs, "texture", "Texture", "radio_button_checked") as stx:
                ui.label("ODF of α or reconstructed prior-β orientations. Directions are named as set in the map "
                         "sheet's 'Map axes' (Files tab): beam axis / thickness / width when the position on the "
                         "specimen is entered, else the map axes by their labels (x / y / z or your own, e.g. L / S / "
                         "T). Results: the 'Pole figures' and 'Inverse pole figures' tabs above the map.")                     .classes("text-xs ti-muted")
                with ui.row().classes("w-full no-wrap gap-2"):
                    tph = stx.select("phase", {"alpha": "α", "beta": "prior β (reconstruction)"},
                                     g(lt, "phase", default="alpha"), "phase", "tex_phase")
                    tph.classes("min-w-0 flex-1")
                    stx.select("weighting", {"pixel": "per pixel (area)", "grain": "one point per grain"},
                               g(lt, "weighting", default="pixel"), "weighting", "tex_weighting") \
                        .classes("min-w-0 flex-1")
                with ui.row().classes("w-full no-wrap gap-2"):
                    treg = stx.select("region", REGION_LABELS, g(lt, "region", default="map"), "region", "tex_region")
                    troi = stx.select("roi_id", roi_options(), _in(g(lt, "roi_id"), roi_options()), "ROI", "tex_roi")
                troi.bind_visibility_from(treg, "value", backward=lambda v: v == "roi")
                with ui.row().classes("w-full no-wrap gap-2"):
                    stx.num("halfwidth_deg", "kernel halfwidth [°]", g(lt, "halfwidth_deg", default=5.0),
                            "tex_halfwidth", step=0.5, min=1, max=30)
                    stx.select("plot", {"density": "density (MRD)", "scatter": "scatter", "both": "both"},
                               g(lt, "plot", default="density"), "plot", "tex_plot")
                tpoles = stx.select("poles", list(PF_ALPHA), g(lt, "poles") or list(PF_ALPHA), "pole figures",
                                    "tex_poles", multiple=True).props("use-chips")
                _ch = dir_choices()
                tdirs = stx.select("ipf_dirs", _ch["options"], _ch["pick"](g(lt, "ipf_dirs")),
                                   "inverse pole figures along", "tex_ipf_dirs", multiple=True).props("use-chips")
                tex_na = ui.row().classes("w-full gap-1 items-center").mark("tex_dirs_unavailable")
                dir_widgets.append((tdirs, tex_na, lambda: g(lastp("texture.run"), "ipf_dirs")))
                tcv = ui.row().classes("w-full no-wrap gap-2")
                with tcv:
                    tex_cv = [stx.num(f"cv_{c}", f"custom {c}", v, "tex_custom", step=0.1)
                              for c, v in zip("xyz", g(lt, "custom_vector") or (0.0, 0.0, 1.0))]
                tcv.bind_visibility_from(tdirs, "value", backward=lambda v: "custom" in (v or []))

                def tex_phase_changed(e):
                    opts = list(PF_ALPHA) if e.value == "alpha" else list(PF_BETA)
                    tpoles.options = opts
                    tpoles.value = [o for o in (tpoles.value or []) if o in opts] or opts
                    tpoles.update()
                tph.on_value_change(tex_phase_changed)
                if tph.value == "beta":
                    tpoles.options = list(PF_BETA)
                    tpoles.update()

                def tex_params() -> dict:
                    d = {"phase": stx.v("phase"), "weighting": stx.v("weighting"), "region": stx.v("region"),
                         "halfwidth_deg": float(stx.v("halfwidth_deg") or 5), "plot": stx.v("plot"),
                         "poles": list(stx.v("poles") or []) or None, "ipf_dirs": list(stx.v("ipf_dirs") or [])}
                    if d["region"] == "roi":
                        d["roi_id"] = stx.v("roi_id")
                    if "custom" in d["ipf_dirs"]:
                        d["custom_vector"] = [float(c.value or 0) for c in tex_cv]
                    return d

                async def apply_texture():
                    if stx.v("region") == "roi" and not stx.v("roi_id"):
                        ui.notify("Choose the ROI (draw one with an ROI tool of the 'tool' list first).",
                                  type="warning")
                        return
                    step = await run_step("texture.run", tex_params(), "texture")
                    if step:
                        stx.applied()
                        set_tab("pf")
                with ui.row().classes("w-full gap-2"):
                    ui.button("Apply", icon="check", on_click=apply_texture).mark("run_texture")
                    ui.button("Export ODF…", icon="ios_share", on_click=lambda: export_odf()).props("outline") \
                        .mark("export_odf").tooltip("The ODF of the newest texture result in MTEX's text format "
                                                    "(loadODF), with a JSON sidecar; listed under 'Earlier exports'")

            # 6c elastic properties (phase 6.7): Young's modulus from texture
            le = lastp("elastic.run")
            es_ = load_settings().elastic
            with Section(gs, "elastic", "Elastic properties", "compress") as sel_:
                ui.label("Young's modulus from the α (+ retained β) texture: single-crystal constants rotated into the "
                         "specimen frame and averaged (Voigt, Reuss, Hill), ± SD from a bootstrap over grains. "
                         "Constants: Settings, section 'Elastic constants'. Porosity: homogeneous spherical pores "
                         "(field 'porosity [%]'). Result: the 'Elastic' tab.").classes("text-xs ti-muted")
                _pa = [k for k, v in es_.presets.items() if v.phase == "alpha"]
                _pb = [k for k, v in es_.presets.items() if v.phase == "beta"]
                sel_.select("preset_alpha", _pa, _in(g(le, "preset_alpha"), _pa) or _in(es_.default_alpha, _pa),
                            "α constants", "el_preset")
                sel_.select("preset_beta", _pb, _in(g(le, "preset_beta"), _pb) or _in(es_.default_beta, _pb),
                            "retained β constants", "el_preset")
                sel_.check("include_beta", "include retained β (by its area fraction)",
                           g(le, "include_beta", default=True), "el_include_beta")
                with ui.row().classes("w-full no-wrap gap-2"):
                    ereg = sel_.select("region", REGION_LABELS, g(le, "region", default="map"), "region", "tex_region")
                    eroi = sel_.select("roi_id", roi_options(), _in(g(le, "roi_id"), roi_options()), "ROI", "tex_roi")
                eroi.bind_visibility_from(ereg, "value", backward=lambda v: v == "roi")
                with ui.row().classes("w-full no-wrap gap-2"):
                    sel_.select("weighting", {"pixel": "per pixel (area)", "grain": "one point per grain"},
                                g(le, "weighting", default="pixel"), "weighting", "tex_weighting") \
                        .classes("min-w-0 flex-1")
                    sel_.num("bootstrap_runs", "bootstrap runs", g(le, "bootstrap_runs", default=200), "el_bootstrap",
                             step=50, min=0, max=5000).classes("min-w-0 flex-1")
                sel_.num("porosity_pct", "porosity [%]", g(le, "porosity_pct", default=0.0), "el_porosity",
                         step=0.5, min=0, max=40)
                edirs = sel_.select("directions", _ch["options"], _ch["pick"](g(le, "directions")),
                                    "E along", "el_directions", multiple=True).props("use-chips")
                el_na = ui.row().classes("w-full gap-1 items-center").mark("el_dirs_unavailable")
                dir_widgets.append((edirs, el_na, lambda: g(lastp("elastic.run"), "directions")))
                refresh_dirs()
                ecv = ui.row().classes("w-full no-wrap gap-2")
                with ecv:
                    el_cv = [sel_.num(f"cv_{c}", f"custom {c}", v, "tex_custom", step=0.1)
                             for c, v in zip("xyz", g(le, "custom_vector") or (1.0, 0.0, 0.0))]
                ecv.bind_visibility_from(edirs, "value", backward=lambda v: "custom" in (v or []))

                def el_params() -> dict:
                    d = {"preset_alpha": sel_.v("preset_alpha"), "preset_beta": sel_.v("preset_beta"),
                         "include_beta": bool(sel_.v("include_beta")), "region": sel_.v("region"),
                         "weighting": sel_.v("weighting"), "bootstrap_runs": int(sel_.v("bootstrap_runs") or 0),
                         "directions": list(sel_.v("directions") or []),
                         "porosity_pct": float(sel_.v("porosity_pct") or 0.0)}
                    if d["region"] == "roi":
                        d["roi_id"] = sel_.v("roi_id")
                    if "custom" in d["directions"]:
                        d["custom_vector"] = [float(c.value or 0) for c in el_cv]
                    return d

                async def apply_elastic():
                    step = await run_step("elastic.run", el_params(), "elastic properties")
                    if step:
                        sel_.applied()
                        set_tab("elastic")
                ui.button("Apply", icon="check", on_click=apply_elastic).mark("run_elastic")

            # 7 annotations
            with Section(gs, "annotations", "Annotations and ROIs", "edit", tooltip=tip("annotations")):
                ui.label("Pick a drawing tool in the 'tool' list of the map toolbar. 2-point tools: click start and end; polylines / crack / "
                         "ROI polygon: click points, double-click or Enter to finish; Esc cancels.") \
                    .classes("text-xs ti-muted")
                vs["ann_text"] = ui.input("text / name").classes("w-full").mark("ann_text") \
                    .tooltip("Text of a text annotation, or the name of the next ROI / crack path. " + tip("roi"))
                with ui.row().classes("w-full no-wrap gap-2"):
                    vs["ann_color"] = ui.color_input("colour", value="").classes("grow")
                    vs["ann_w"] = ui.number("width [pt]", value=1.5, step=0.5, min=0.25).classes("w-28")
                vs["ann_list"] = ui.column().classes("w-full gap-0").mark("ann_list")

            # 8 OIM image comparison
            with Section(gs, "oim", "Compare with an OIM image", "image_search"):
                ck = ui.select({"ipf": "IPF map", "ci": "CI map"}, value="ipf", label="kind").classes("w-full")

                async def oim():
                    f = await dialogs.open_files("OIM screenshot / export", gs.get("last_folder") or "",
                                                 [("Images", "*.png;*.jpg;*.tif;*.bmp")], multiple=False)
                    if f:
                        step = await run_step("compare.oim", {"image": f[0], "kind": ck.value}, "OIM comparison")
                        if step:
                            show_image(p.root / step.outputs["comparison"].path, "Comparison with OIM")
                ui.button("Choose image and compare…", icon="compare", on_click=oim).props("outline")

            # 9 any operation (advanced)
            with ui.expansion("Any operation (advanced)", icon="build", group="ebsd").classes("w-full ti-section") \
                    .mark("sec_ops"):
                ops_section(p, lambda: st["map"], run_step, show_image)

            # compare backends (History is the panel right of the map)
            with ui.expansion("Compare backends", icon="compare_arrows", group="ebsd").classes("w-full ti-section") \
                    .mark("sec_compare"):
                compare_section(p, lambda: st["map"], show_block, run_step, backend_status())

    # ---- phase 6.7: texture / elastic result tabs ---------------------------------------------------------------------
    def newest(op_: str):
        steps_ = [s_ for s_ in p.recipe().steps if s_.op == op_ and not s_.stale and s_.params.get("map_id") == st["map"]]
        return steps_[-1] if steps_ else None

    def _json_of(step, name="summary") -> dict:
        try:
            return json.loads((p.root / step.outputs[name].path).read_text(encoding="utf-8"))
        except (OSError, ValueError, KeyError):
            return {}

    def styled_image(step, variant: str, cls: str) -> None:
        """A texture / elastic figure in the project's current figure style; drawn again in the background when the
        style differs from the one the step was drawn with (service.styled_figure, cached)."""
        img = ui.image("").classes(cls).props("fit=contain").mark(f"{variant}_image")
        spin = ui.spinner(size="lg").mark(f"{variant}_drawing")

        async def load() -> None:
            try:
                f_ = await ng_run.io_bound(service.styled_figure, p, step, variant)
                img.set_source(str(f_))
            except Exception as e:  # noqa: BLE001
                error(e, "Drawing the figure failed")
            finally:
                try:
                    spin.delete()
                except Exception:  # noqa: BLE001
                    pass
        ui.timer(0.01, load, once=True)

    def fig_options(ftype: str, t: str, labels: dict) -> None:
        """Figure style of one figure type (fix 6.8.3 items 10, 11): colour scale, colour-bar height; elastic also
        values at the axis ends and which axis points right / up. Saved in the project at once; 'Save as default'
        stores it in Settings for new projects."""
        from .. import figstyle as fsy  # noqa: PLC0415

        cur = fsy.project_style(p, ftype)

        def upd(**kw) -> None:
            try:
                fsy.set_project_style(p, ftype, **kw)
            except ValueError as e:
                ui.notify(str(e), type="warning")
                texture_panel(t)
                return
            texture_panel(t)

        def save_default() -> None:
            fsy.save_as_default(ftype, fsy.project_style(p, ftype))
            ui.notify(f"Saved as the default {FIG_TYPE_NAMES[ftype]} style of new projects (Settings).",
                      type="positive")
        with ui.row().classes("w-full items-center gap-2").mark(f"figopt_{ftype}"):
            ui.select(fsy.COLORMAPS, value=cur.colormap, label="colour scale",
                      on_change=lambda e: upd(colormap=e.value)).classes("w-44").tooltip(tip("fig_cmap")) \
                .mark(f"fig_cmap_{ftype}")
            ui.select({h: f"{h} %" for h in range(20, 101, 10)}, value=int(round(cur.cbar_height * 10)) * 10,
                      label="colour bar height", on_change=lambda e: upd(cbar_height=e.value / 100)) \
                .classes("w-36").tooltip(tip("fig_cbar")).mark(f"fig_cbar_{ftype}")
            if ftype == "elastic":
                ui.checkbox("values at the axis ends", value=cur.show_values,
                            on_change=lambda e: upd(show_values=bool(e.value))).tooltip(tip("fig_values")) \
                    .mark("fig_values")
                opts = {a: fsy.axis_label(labels, a) for a in fsy.AXES}
                ui.select(opts, value=cur.view_right, label="right",
                          on_change=lambda e: upd(view_right=e.value)).classes("w-28").tooltip(tip("fig_view")) \
                    .mark("fig_right")
                ui.select(opts, value=cur.view_up, label="up",
                          on_change=lambda e: upd(view_up=e.value)).classes("w-28").tooltip(tip("fig_view")) \
                    .mark("fig_up")
                try:
                    B = fsy.view_basis(cur.view_right, cur.view_up)
                    ui.label(f"out of the page: {opts[fsy.row_axis(B[2])]}").classes("text-sm ti-muted") \
                        .mark("fig_out")
                except ValueError:
                    pass
            ui.button("Save as default", icon="bookmark", on_click=save_default).props("flat dense no-caps") \
                .tooltip("Use this style for new projects (Settings)").mark(f"fig_default_{ftype}")

    def texture_panel(t: str) -> None:
        """'Pole figures' / 'Inverse pole figures': the newest texture result of the map; 'Elastic': the newest
        elastic result and the per-sample table of E along the beam axis."""
        tex_box.clear()
        with tex_box:
            if t in ("pf", "ipf"):
                s_ = newest("texture.run")
                if s_ is None:
                    ui.label("No texture yet: section 'Texture' (left), Apply.").classes("text-sm ti-muted") \
                        .mark("texture_placeholder")
                    return
                d = _json_of(s_)
                with ui.row().classes("w-full items-center gap-2"):
                    ui.label(f"{'Pole figures' if t == 'pf' else 'Inverse pole figures'} · "
                             f"{'α' if d.get('phase') == 'alpha' else 'prior β'} · {s_.id} ({s_.backend})") \
                        .classes("font-semibold grow")
                    ui.button("Export figure…", icon="ios_share",
                              on_click=lambda: export_result(s_, "pole figures" if t == "pf" else "inverse pole figures",
                                                             variant=t)).props("outline dense no-caps") \
                        .mark(f"export_{t}")
                    if t == "pf":
                        ui.button("Export ODF…", icon="data_object", on_click=lambda: export_odf()) \
                            .props("outline dense no-caps").mark("export_odf_tab")
                fig_options(t, t, {})

                styled_image(s_, t, "w-full max-w-5xl")
                for w_ in d.get("warnings", []):
                    ui.label("⚠ " + w_).classes("text-sm text-amber-800")
                fr = d.get("frame", {})
                rows = [("ODF", f"kernel density, halfwidth {d.get('halfwidth_deg')}°, {d.get('weighting')} weighting, "
                                f"{REGION_LABELS.get(d.get('region'), d.get('region'))}"),
                        ("max MRD", _fmt(d.get("max_mrd"))), ("texture index", _fmt(d.get("texture_index"))),
                        ("grains used", f"{d.get('n_grains')} ({d.get('n_grains_ecd_ge_5um')} with ECD ≥ 5 µm)"),
                        ("orientations", f"{d.get('n_orientations'):,}" + (f" (subsampled from {d.get('n_points'):,})"
                                                                         if d.get("subsampled_to") else "")),
                        ("maps", ", ".join(d.get("maps", []))), ("frame", fr.get("text", "")),
                        ("axes", " · ".join(f"{k}: {v}" for k, v in fr.get("labels", {}).items()))]
                if t == "pf":
                    rows += [(f"max MRD {_miller.unicode(k) if _miller.is_index(k) else k}", _fmt(v))   # 1 0 1̅ 0 (fix 6.8.3)
                             for k, v in d.get("pf_max_mrd", {}).items()]
                _table(rows, "texture_stats")
                return
            s_ = newest("elastic.run")
            if s_ is None:
                ui.label("No elastic result yet: section 'Elastic properties' (left), Apply.") \
                    .classes("text-sm ti-muted").mark("elastic_placeholder")
            else:
                d = _json_of(s_)
                ui.label(f"Young's modulus from texture · {s_.id} ({s_.backend})").classes("font-semibold")
                fig_options("elastic", "elastic", (d.get("frame") or {}).get("labels") or {})
                # two figures, each exported on its own (fix 6.8.3 item 8, report 1428)
                with ui.row().classes("w-full gap-4 no-wrap items-start"):
                    for v_, ttl in (("projection", "E(direction), projection"), ("sphere", "E(direction), 3D sphere")):
                        with ui.column().classes("grow basis-0 min-w-0 gap-1"):
                            with ui.row().classes("w-full items-center gap-2"):
                                ui.label(ttl).classes("text-sm font-semibold grow")
                                ui.button("Export figure…", icon="ios_share",
                                          on_click=lambda v_=v_, ttl=ttl: export_result(s_, ttl, variant=v_)) \
                                    .props("outline dense no-caps").mark(f"export_elastic_{v_}")
                            styled_image(s_, v_, "w-full max-w-xl")
                dense = any("E_hill_dense" in r for r in d.get("E_table", []))
                cols = ["direction", "E Hill [GPa]", "± SD", "E Voigt", "E Reuss"] + (["E Hill dense"] if dense else [])
                ui.table(columns=[{"name": c, "label": c, "field": c, "align": "left"} for c in cols],
                         rows=[{"direction": r["direction"], "E Hill [GPa]": f"{r['E_hill']:.1f}",
                                "± SD": f"{r['sd_hill']:.1f}" if "sd_hill" in r else "–",
                                "E Voigt": f"{r['E_voigt']:.1f}", "E Reuss": f"{r['E_reuss']:.1f}",
                                "E Hill dense": f"{r['E_hill_dense']:.1f}" if "E_hill_dense" in r else "–"}
                               for r in d.get("E_table", [])]).props("dense flat").mark("elastic_table")
                an = d.get("anisotropy", {}).get("hill", {})
                rows = [("porosity", f"{d.get('porosity_pct', 0) or 0:g} % · density used "
                                     f"{_fmt(d.get('density_g_cm3', 4.43), 3)} g/cm³"),
                        ("anisotropy (Hill)", f"Emax / Emin = {_fmt(an.get('ratio'), 3)} ({_fmt(an.get('E_max'), 1)} / "
                                              f"{_fmt(an.get('E_min'), 1)} GPa)"),
                        ("grains", f"{d.get('n_grains')} ({d.get('n_grains_ecd_ge_5um')} with ECD ≥ 5 µm); "
                                   f"bootstrap {d.get('bootstrap_runs')} runs over grains")]
                rows += [(f"{k} ({100 * v['area_fraction']:.2f} % of the area)", f"{v['preset']} doi:{v['doi']}")
                         for k, v in d.get("phases", {}).items()]
                rows += [("note", n_) for n_ in d.get("notes", [])]
                _table(rows, "elastic_stats")
                with ui.expansion("Stiffness matrices (Voigt notation, specimen frame, GPa)").classes("w-full") \
                        .mark("elastic_matrices"):
                    for m_ in ("hill", "voigt", "reuss"):
                        M = d.get("matrices_GPa", {}).get(m_)
                        if M:
                            ui.label(m_.capitalize()).classes("text-sm font-semibold")
                            ui.html("<pre style='font-size:11px;margin:0'>" + "\n".join(
                                " ".join(f"{v:8.2f}" for v in row) for row in M) + "</pre>")
            sid = p.sample_of(st["map"])
            if sid:
                from ..ops_texture import sample_E_table  # noqa: PLC0415

                ui.label(f"Sample {sid}: E along the beam axis of every map (Hill, from each map's newest result)") \
                    .classes("font-semibold mt-2")
                rows_ = sample_E_table(p, sid)
                ui.table(columns=[{"name": c, "label": c, "field": c, "align": "left"}
                                  for c in ("map", "role", "E Hill [GPa]", "± SD", "grains")],
                         rows=[{"map": r["map"], "role": r["role"] or "–",
                                "E Hill [GPa]": _fmt(r["E_hill"], 1), "± SD": _fmt(r["sd"], 1),
                                "grains": r["n_grains"] if r["n_grains"] is not None else "–"} for r in rows_]) \
                    .props("dense flat").mark("sample_E_table")
                missing = [r["map"] for r in rows_ if r["E_hill"] is None]
                if missing:
                    ui.button(f"Compute for the {len(missing)} map(s) without a result", icon="playlist_play",
                              on_click=lambda: run_all_maps(missing)).props("outline dense no-caps") \
                        .mark("elastic_all_maps").tooltip("Runs 'Elastic properties' with the section's values on "
                                                          "each of these maps (each loads first if needed)")

    async def run_all_maps(maps: list[str]) -> None:
        prm = el_params()
        for m_ in maps:
            if not lay.available(p, m_)["loaded"]:
                if not await run_step("ebsd.load", {"map_id": m_}, f"loading {m_}", with_map=False):
                    return
            if not await run_step("elastic.run", {**prm, "map_id": m_}, f"elastic properties {m_}", with_map=False):
                return
        texture_panel("elastic")

    async def export_odf() -> None:
        s_ = newest("texture.run")
        if s_ is None:
            ui.notify("No texture result yet (section 'Texture', Apply).", type="warning")
            return
        folder = gs.get("export_folder") or str(_pictures())
        f_ = await dialogs.save_file("Export ODF (MTEX text)", f"{st['map']}_odf_{s_.id}.txt", folder,
                                     [("MTEX ODF text", "*.txt")])
        if not f_:
            return
        gs.set("export_folder", str(Path(f_).parent))
        try:
            await ng_run.io_bound(service.export, p, "texture.export_odf", {"texture": s_.id}, s_.backend, f_)
            ui.notify(f"ODF exported to {f_} (+ .json sidecar)", type="positive")
        except Exception as e:  # noqa: BLE001
            error(e, "ODF export failed")

    # ---- status badges (fix 5): which step each section compares its fields with ------------------------------
    def _step(sid):
        try:
            return p.recipe().step(sid) if sid else None
        except KeyError:
            return None

    sg.track(p, lambda: _step(lay.newest_grains(p.recipe().steps, st["map"], tabkey())),
             lambda s_: {**{k: s_.params.get("grains", {}).get(k) for k in ("hagb_deg", "lagb_deg", "alpha", "min_px")},
                         "burgers_tol_deg": s_.params.get("boundaries", {}).get("burgers_tol_deg")})

    def kam_step():
        k_ = kind.value if kind.value in ON_DEMAND else None
        steps_ = [s_ for s_ in p.recipe().steps if s_.op == "map.compute" and not s_.stale
                  and s_.params.get("map_id") == st["map"] and (k_ is None or s_.params.get("kind") == k_)]
        return steps_[-1] if steps_ else None

    def kam_rec(s_):
        k_ = s_.params.get("kind")
        keys = {"kam": ("kam_order", "kam_threshold_deg"), "gnd": ("gnd_stencil", "poisson")}.get(k_, ())
        return {k: s_.params.get(k) for k in keys}
    sk.track(p, kam_step, kam_rec)

    def recon_rec(s_):
        from ..backends.base import ReconParams  # noqa: PLC0415

        r_ = ReconParams(**(s_.params.get("params") or {}))
        vg_ = r_.method == "variantGraph"
        return {"method": r_.method, "threshold": r_.vgThreshold if vg_ else r_.graphThreshold,
                "tolerance": r_.vgTolerance if vg_ else r_.graphTolerance, "segAngle": r_.segAngle,
                "mergeMode": r_.mergeMode,
                "mergeThreshold": r_.mergeThreshold,
                "reconsider": r_.reconsider, "reconsiderThreshold": r_.reconsiderThreshold,
                "minParentECD": r_.minParentPx or r_.minParentECD, "minParentUnit": "px" if r_.minParentPx else "µm",
                "minParentHost": r_.minParentHost,
                "minChildECD": r_.minChildPx or r_.minChildECD, "minChildUnit": "px" if r_.minChildPx else "µm",
                "minChildHost": r_.minChildHost}
    sr.track(p, lambda: service.latest_step(p, ("recon.run",), map_id=st["map"]), recon_rec)

    def gs_step():
        tgt = "prior_beta" if tabkey() == "beta" else "alpha"
        steps_ = [s_ for s_ in p.recipe().steps if s_.op == "grainsize.run" and not s_.stale
                  and s_.params.get("map_id") == st["map"] and (s_.params.get("target") or "alpha") == tgt]
        return steps_[-1] if steps_ else None

    def gs_rec(s_):
        d_ = {"min_px": s_.params.get("min_px"), "exclude_edge": s_.params.get("exclude_edge")}
        if (s_.params.get("target") or "alpha") == "alpha":
            g_ = _step(s_.params.get("grains"))
            d_.update(lath_min_aspect=s_.params.get("lath_min_aspect"),
                      colony_tol=(s_.params.get("colony") or {}).get("burgers_tol_deg"),
                      hagb=(g_.params.get("grains") or {}).get("hagb_deg") if g_ else None)
        else:
            d_["beta_line_spacing_um"] = s_.params.get("beta_line_spacing_um")
        return {k: v for k, v in d_.items() if v is not None}
    sz.track(p, gs_step, gs_rec)
    stx.track(p, lambda: newest("texture.run"),
              lambda s_: {k: s_.params.get(k) for k in ("phase", "weighting", "region", "halfwidth_deg", "plot")})
    sel_.track(p, lambda: newest("elastic.run"), lambda s_: {
        "preset_alpha": s_.params.get("preset_alpha") or load_settings().elastic.default_alpha,
        "preset_beta": s_.params.get("preset_beta") or load_settings().elastic.default_beta,
        **{k: s_.params.get(k) for k in ("include_beta", "region", "weighting", "bootstrap_runs")},
        "porosity_pct": s_.params.get("porosity_pct") or 0.0})
    ssr.track(p, lambda: newest("ebsd.scratch_repair"),
              lambda s_: {k: s_.params.get(k) for k in ("width_um", "search_um", "min_parent_um2",
                                                         "exclude_from_statistics", "only_damaged", "ci_min")})
    all_secs = [sl, sc, *clean_secs.values(), sg, sk, sr, ssr, sz, stx, sel_]


    def sheet_info():
        from ..sample import missing_fields  # noqa: PLC0415

        try:
            sh = p.sample(st["map"])
            m = p.file(st["map"])
            bd = (f"BD {tuple(round(c, 3) for c in sh.build_direction.unit_vector)}" if sh.build_direction
                  else "build direction not entered")
            state = "OIM-cleaned" if sh.input_state == "oim_cleaned" else "raw"
            if m is not None and m.input_state is None:
                state += " (suggested from the file name)"
            from ..sample import indexing_label  # noqa: PLC0415

            lab = indexing_label(m)
            sheet_lab.text = (f"{sh.specimen_id or 'no sample'}: {state}, {bd}"
                              + (f", indexing: {lab}" if lab else "") + f"; axes: {axes_text()}")
            miss = missing_fields(m) if m is not None else []
            sheet_link.set_visibility(bool(miss))
        except (KeyError, ValueError):
            sheet_lab.text = "map sheet incomplete (Files tab)"
        load_info.text = frame_text()

    def axes_text() -> str:
        """Active axis labels of the map (map sheet 'Map axes', fix 6.7.1 item 9), for the map info."""
        from ..sample import MapAxes  # noqa: PLC0415

        try:
            ax = p.sample(st["map"]).axes or MapAxes()
        except (KeyError, ValueError):
            ax = MapAxes()
        return ax.text() + (" (approximate)" if ax.mode == "approximate" else "")

    def frame_text() -> str:
        """Load section: EDAX setting, the crystal frame (file vs backend) and the OIM axes of the newest load."""
        s_ = service.latest_step(p, ("ebsd.load",), map_id=st["map"])
        if s_ is None or "frame" not in s_.outputs:
            return ("Loads the .ang with EDAX setting 2 (x right, y down; app x = −A2, y = −A1, z = −A3 of OIM)."
                    if s_ is None else "")
        try:
            fr = json.loads((p.root / s_.outputs["frame"].path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return ""
        cf = fr.get("crystal_frame")
        cf = ", ".join(sorted(set(cf.values()))) if isinstance(cf, dict) else str(cf)
        t_ = (f"Loaded {badges_when(s_)} ({s_.backend}), EDAX setting {fr.get('setting')}: app x = −A2, y = −A1, "
              f"z = −A3 of OIM. Crystal frame {cf}; the file says '{fr.get('cartesian_alignment') or '?'}'.")
        if fr.get("warning"):
            t_ += " ⚠ " + fr["warning"]
        return t_

    def badges_when(s_) -> str:
        from ..badges import when  # noqa: PLC0415

        return when(s_)

    def frame_notice(step) -> None:
        """Warn when a loaded .ang's crystal frame is not the X||a both backends assume (fix 5)."""
        ref = step.outputs.get("frame")
        if ref is None:
            return
        try:
            w_ = json.loads((p.root / ref.path).read_text(encoding="utf-8")).get("warning")
        except (OSError, ValueError):
            return
        if w_:
            ui.notify(f"{st['map']}: {w_}", type="warning", multi_line=True, timeout=0, close_button="OK")

    def refresh_badges() -> None:
        for sec_ in all_secs:
            sec_._caption()
        if hooks.get("or_refresh"):                  # OR choice + check state follow the map (fix 6.8.8)
            try:
                hooks["or_refresh"]()
            except Exception:  # noqa: BLE001
                pass
        clean_summaries()
        sheet_info()
        deps_bar()

    async def on_map_change(e):
        await select_map(e.value)
    msel.on_value_change(on_map_change)
    async def compute_kind(k: str) -> bool:
        """KAM / GROD / GOS / GND of the shown map with the section's parameters (fix 3.9); α grains first if the
        map has none yet."""
        if lay.available(p, st["map"])["grains_alpha"] is None:
            ui.notify(f"{k.upper()} is computed inside α grains: running 'Grains and boundaries' with its values "
                      "first.", type="info")
            if not await run_step("grains.calc", grains_params(), "grains", channel=st["pch"]):
                return False
        prm = {"kind": k, "kam_order": int(sk.v("kam_order") or 1), "kam_threshold_deg": sk.v("kam_threshold_deg"),
               "gnd_stencil": sk.v("gnd_stencil"), "poisson": sk.v("poisson")}
        step = await run_step("map.compute", prm, k.upper(), channel=st["pch"] if st["loading_ui"] else None)
        if not step:
            return False
        av = lay.available(p, st["map"])
        kind.options = kind_labels(list(kind.options), av["layers"])
        kind.update()
        return True

    async def on_kind(e):
        if not e.value or st["selecting"]:
            return
        sync_colours(clim_only=True)                 # colour limits are kept per map kind
        if e.value in ON_DEMAND and e.value not in lay.available(p, st["map"])["layers"]:
            loading(st["map"], f"Computing {e.value.upper()} for")
            progress.set(st["pch"], f"computing {e.value.upper()}")
            if not await compute_kind(e.value):
                st["loading_ui"] = False
                await show_or_back()
                return
        await show()

    async def show_or_back():
        kind.set_value("ipf" if "ipf" in kind.options else next(iter(kind.options), None))
    kind.on_value_change(on_kind)
    tool.on_value_change(lambda e: viewer["v"] and viewer["v"].set(tool=e.value))
    vs["opacity"].on_value_change(lambda e: None if st.get("mc_sync") else
                                  (viewer["v"] and viewer["v"].set(layer_opacity=float(e.value or 1))))
    vs["lw"].on_value_change(lambda e: None if st.get("mc_sync") else show_overlays())

    async def on_mtab(e):
        if st.get("switching"):
            return
        if e.value in PANEL_TABS:
            set_tab(e.value)
        elif e.value != st["mtab"] or not map_col.visible:
            await select_map(st["map"], tab=e.value)
    mtabs.on_value_change(on_mtab)
    with hist_box:
        hooks["history"] = history_section(p, run_step, current_map=lambda: st["map"], current_tab=tabkey,
                                           on_changed=lambda: select_map(st["map"]))
    ui.timer(2.0, watch_results)               # steps / figures from the Claude panel, undo / redo

    # fix 6.8.1 item 8: the Claude panel's set_view changes gui_state.json (view_rev); redraw what it changed
    st["view_rev"] = p.gui_state().get("view_rev")

    async def watch_view() -> None:
        rev = p.gui_state().get("view_rev")
        if rev == st.get("view_rev") or st["busy"]:
            return
        st["view_rev"] = rev
        gs.d = p.gui_state()
        m = gs.get("selected_file") or st["map"]
        if m and p.file(m) is not None:
            sync_ni()
            await select_map(m, tab=gs.get("mtab", m) or "alpha")
    ui.timer(1.0, watch_view)

    async def map_rect() -> dict | None:
        """Where the map view is in the page (CSS px) for the view_screenshot tool."""
        if not map_col.visible or not st["map"]:
            return None
        r = await ui.run_javascript(
            f"(() => {{ const e = getHtmlElement({holder.id}); if (!e) return null; const b = e.getBoundingClientRect();"
            " return {left: b.left, top: b.top, width: b.width, height: b.height, dpr: window.devicePixelRatio}; })()",
            timeout=3.0)
        return {**r, "map_id": st["map"]} if r else None
    from .claude_panel import BRIDGE_HOOKS  # noqa: PLC0415

    BRIDGE_HOOKS["map_rect"] = (holder, map_rect)

    async def undo_key(e):
        if e.action.keydown and e.modifiers.ctrl and e.key.name in ("z", "y"):
            lab = service.undo(p) if e.key.name == "z" else service.redo(p)
            ui.notify((("undone: " if e.key.name == "z" else "redone: ") + lab) if lab else "nothing to undo / redo",
                      type="positive" if lab else "warning")
            if lab:
                ui.navigate.reload()
    ui.keyboard(on_key=undo_key, ignore=["input", "select", "button", "textarea"])

    async def do_export():
        if st["layer"] is None:
            ui.notify("Load the map first.", type="warning")
            return
        items = [a for a in load_annotations(p, st["map"]) if a.type in ROI_TYPES]
        rois = {a.id: f"ROI {a.text or a.id}" for a in items}
        L = st["layer"].layout
        from ..exportdefaults import has_annotations  # noqa: PLC0415
        from ..raster import hex_crop_x, size_estimate  # noqa: PLC0415

        lay_ = st["layer"]
        geometry = {"extent": list(L.extent), "step": [L.dx, L.dy], "hex": bool(L.hex),
                    "roi_boxes": {a.id: roi_box(a) for a in items},
                    # crop jagged hex edges (fix 6.7.2): the clean x range + magnified edge previews from this layer
                    "hex_crop_x": list(hex_crop_x(L)) if L.hex else None,
                    "edge_preview": (lambda side, crop, hexagons: edge_preview_url(lay_, side, crop, hexagons))
                    if L.hex else None,
                    # file size from compressed samples of this map (fix 6.8.5 item 9)
                    "size_estimate": (lambda px_um, W, H, fmt, box: size_estimate(
                        L, lay_.colors, px_um, W, H, fmt, hexagons=L.hex, box=box))}
        sty = {k: v for k, v in ov_style().items() if k in st["ovsel"]}
        await export_dialog(p, gs, kind="map", map_id=st["map"], layer=layer_params().model_dump(mode="json"),
                            overlays=list(st["ovsel"]), view=st["view"], rois=rois,
                            roi_names={a.id: a.text or a.id for a in items}, run_step=run_step,
                            geometry=geometry, legends=legend_items(), overlay_style=sty,
                            view_state={"overlays": bool(st["ovsel"]),
                                        # only offered when the map has annotations (fix 6.8.5 item 7, report 1246)
                                        "annotations": has_annotations(p, st["map"])})
    do_export = stable(do_export)

    sheet_info()
    ui.timer(0.05, lambda: select_map(st["map"]), once=True)


def _pictures() -> Path:
    from ..settings import pictures_dir  # noqa: PLC0415

    return pictures_dir()


def _reveal_dir(d: Path) -> None:
    import os  # noqa: PLC0415

    try:
        os.startfile(str(d))              # noqa: S606
    except Exception as e:  # noqa: BLE001
        error(e)


def _floats(text: str) -> list[float]:
    return [float(t) for t in str(text).replace(";", ",").split(",") if t.strip()]


def _table(rows: list[tuple[str, str]], marker: str):
    ui.table(columns=[{"name": "k", "label": "", "field": "k", "align": "left"},
                      {"name": "v", "label": "", "field": "v", "align": "left"}],
             rows=[{"k": k, "v": str(v)} for k, v in rows]).props("dense flat wrap-cells").classes("w-full").mark(marker)


def grains_summary(p: Project, step) -> None:
    """Grains and boundaries: counts, ECD and boundary lengths (summary.json of grains.calc)."""
    s = json.loads((p.root / step.outputs["summary"].path).read_text(encoding="utf-8"))
    g = (s.get("params") or {}).get("grains") or {}
    rows = [("grains (indexed)", f"{s.get('n_grains')} ({s.get('n_indexed_grains')})"),
            ("edge grains", s.get("n_edge_grains")),
            ("ECD mean, inner grains", f"{_fmt(s.get('ecd_um_mean_inner'))} µm"),
            ("ECD area-weighted, inner grains", f"{_fmt(s.get('ecd_um_area_weighted_inner'))} µm"),
            ("HAGB / LAGB", f"{_fmt(g.get('hagb_deg'), 1)}° / {_fmt(g.get('lagb_deg'), 1)}°")]
    bl = s.get("boundary_length_um") or {}
    if bl:
        rows.append(("boundary length", ", ".join(f"{k} {v:.0f} µm" for k, v in bl.items()
                                                  if isinstance(v, (int, float)))))
    _table(rows, "grains_summary")


def recon_info_text(L) -> str:
    """'; untransformed α 0.92 % of indexed px (grey)' for the map info line of a prior-beta layer (fix 6.8.2)."""
    rd = (L.meta or {}).get("recon_display") or (L.info.get("meta") or {}).get("recon_display")
    if not rd:
        return ""
    txt = (f"; untransformed α {rd.get('untransformed_pct', 0):.2f} % of indexed px "
           f"({lay.UNTRANSFORMED_CHOICES.get(rd.get('untransformed'), rd.get('untransformed'))})")
    if rd.get("filled_px"):
        txt += f"; removed noise {'filled' if rd.get('filled_noise') else 'not filled'} ({rd['filled_px']:,} px)"
    return txt


def recon_state_rows(s: dict) -> list[tuple[str, str]]:
    """Untransformed alpha, filled noise and the second voting round of a reconstruction summary (fix 6.8.2)."""
    c = s.get("state_counts") or {}
    rows = []
    if "untransformed_pct" in s:
        rows.append(("untransformed α (no parent)", f"{s['untransformed_pct']:.2f} % of the indexed pixels "
                                                     f"({c.get('untransformed_alpha', 0):,} px)"))
    if "filled_noise" in c:
        rows.append(("removed noise filled from its grain", f"{c['filled_noise']:,} px ({s.get('filled_noise_pct', 0):.2f} %)"
                     + (f"; {c.get('removed_noise', 0):,} px could not be reached" if c.get("removed_noise") else "")))
    if s.get("reconsider"):
        rows.append(("second voting round", f"{s.get('reconsider_grains', 0)} grains / {s.get('reconsider_px', 0):,} px "
                                            f"got a parent; child grains {s.get('reconsider_child_grains_before')} -> "
                                            f"{s.get('reconsider_child_grains_after')}"))
    for who_, pre_, lab_ in (("child", "child", "unreconstructed α grains"), ("parent", "small", "β grains")):
        lim_ = " or ".join(x for x in (f"{s[f'min_{who_}_px']:g} px" if s.get(f"min_{who_}_px") else "",
                                       f"{s[f'min_{who_}_ecd_um']:g} µm" if s.get(f"min_{who_}_ecd_um") else "") if x)
        if lim_:
            rows.append((f"{lab_} < {lim_} merged",
                         f"{s.get(f'{pre_}_merged_grains', 0)} grains ({s.get(f'{pre_}_merged_area_um2', 0):,.0f} "
                         f"µm²) into the β neighbour by {s.get(f'min_{who_}_host', 'boundary')}"))
            if who_ == "child" and "child_left_small" in s:     # fix 6.8.9 item 3: what is left and why
                rows.append(("unreconstructed α grains left",
                             f"{s['child_left_small']} below the limit (no β neighbour to join), "
                             f"{s.get('child_left_large', 0)} above the limit"))
    return rows


def recon_summary(p: Project, step) -> None:
    s = json.loads((p.root / step.outputs["summary"].path).read_text(encoding="utf-8"))
    dev = s.get("or_dev_deg")
    or_txt = (f"{s['or_used']} (refined OR deviates {dev:.2f}° from Burgers; {s['or_rule']})"
              if dev is not None else f"{s['or_used']} ({s['or_rule']})")
    rows = [("backend", s["backend"]), ("OR", or_txt),
            ("prior β grains ≥ ECD min (all fragments)", f"{s['n_grains_min_ecd']} ({s['n_grains_all']})"),
            ("reconstructed α area", f"{100 * s['rec_frac']:.1f} %"),
            *recon_state_rows(s),
            ("mean fit / fit > bad", f"{s['mean_fit_deg']:.2f}° / {100 * s['bad_fit_frac']:.1f} %"),
            ("fit quantiles 10/25/50/75/90 %", ", ".join(f"{v:.2f}" for v in s["fit_quantiles"])),
            ("area-weighted ECD", f"{s['ecd_aw_um']:.1f} µm"),
            ("bridged steps / split noise", f"{s['bridged_pct']:.1f} % / {s['split_pct']:.1f} %")]
    if s.get("beta_added"):
        a_ = (step.params.get("params") or {}).get("betaLattice")
        rows.insert(1, ("parent phase", "β not in file: Ti (beta) (m-3m" + (f", a = {a_:g} Å" if a_ else "")
                        + ", Settings > Parent β phase) added for the reconstruction; retained β = 0"))
    gs_ = s["grain_shape"]
    if gs_.get("aspect_along_across"):
        rows.append(("caliper along / across BD (area-w., edge grains excluded)",
                     f"{gs_['along_bd_um']['area_weighted_mean']:.1f} / {gs_['across_bd_um']['area_weighted_mean']:.1f} µm, "
                     f"aspect {gs_['aspect_along_across']['area_weighted_mean']:.2f} (n = {gs_['n_used']})"))
    rows += [("warning", w) for w in gs_.get("warnings", [])]
    _table(rows, "recon_summary")
    cols = ["config"] + s["sweep_columns"]
    ui.label("merge sweep").classes("font-semibold mt-2")
    ui.table(columns=[{"name": c, "label": c, "field": c} for c in cols],
             rows=[{"config": f"{m} {t:g}°", **{c: (f"{v:.1f}" if isinstance(v, float) else v)
                                                for c, v in zip(cols[1:], r)}}
                   for (m, t), r in zip(s["sweep_configs"], s["sweep"])]).props("dense flat")


def sweep_table(p: Project, step) -> None:
    t = json.loads((p.root / step.outputs["table"].path).read_text(encoding="utf-8"))
    cols = ["run", "params", "grains", "all", "recFrac %", "fit p50", "fit p90", "ECDaw", "bridged %", "split %"]
    ui.table(columns=[{"name": c, "label": c, "field": c} for c in cols], rows=[{
        "run": r["run"], "params": ", ".join(f"{k} {v}" for k, v in r["params"].items()),
        "grains": r["n_grains_min_ecd"], "all": r["n_grains_all"], "recFrac %": f"{100 * r['rec_frac']:.1f}",
        "fit p50": f"{r['fit_quantiles'][2]:.2f}", "fit p90": f"{r['fit_quantiles'][4]:.2f}",
        "ECDaw": f"{r['ecd_aw_um']:.1f}", "bridged %": f"{r['bridged_pct']:.1f}", "split %": f"{r['split_pct']:.1f}"}
        for r in t["runs"]]).props("dense flat").mark("sweep_table")
    with ui.grid(columns=3).classes("w-full"):
        for k in sorted(o for o in step.outputs if o.startswith("thumb_")):
            ui.image(str(p.root / step.outputs[k].path))


def _in(v, options):
    """v if it is one of the options (a select's value must be), else None."""
    return v if v is not None and v in options else None


def _fmt(v, nd=2) -> str:
    return "–" if v is None else (f"{v:.{nd}f}" if isinstance(v, float) else str(v))


def grainsize_summary(p: Project, step) -> None:
    s = json.loads((p.root / step.outputs["summary"].path).read_text(encoding="utf-8"))
    # log-normal fit numbers only when 'log-normal fit' is ticked for this map (fix 6.7.1 item 7; the CSV / XLSX
    # tables always have them)
    show_fit = bool(views.settings(p.root, s.get("map_id") or step.params.get("map_id", "")).get("lognormal_fit"))

    def stat(d, aw=True):
        if not d:
            return "–"
        t = f"mean {_fmt(d['mean'])}, median {_fmt(d['median'])} µm (n = {d['n']})"
        if aw and d.get("area_weighted"):
            t += f"; area-weighted {_fmt(d['area_weighted']['mean'])} µm"
        ln = d.get("lognormal") or {}
        if show_fit and ln.get("sigma"):
            t += f"; log-normal median {_fmt(ln['median'])}, σ {_fmt(ln['sigma'])}"
        return t
    a, c, b, rb = s.get("alpha"), s.get("colony"), s.get("prior_beta"), s["retained_beta"]
    rows = [("backend / rules", f"{s['backend']}; {s['rules']}")]
    if a:
        rows += [("lath partition", f"grains.calc {s['grains']}: HAGB {s['lath_partition']['hagb_deg']:g}°"),
                 ("alpha grain ECD", stat(a["ecd"])),
                 ("lath thickness, intercept ⊥ long axis", stat(a["thickness_intercept"], False)),
                 ("lath thickness, minor axis 2b", stat(a["thickness_minor_axis"], False)),
                 ("colony ECD", stat(c["ecd"]) + f" ({c['n_alpha_grains_merged']} alpha grains merged)")]
    if b:
        rows.append(("reconstruction", f"{b['recon']} ({b['recon_backend']})"))
        rows.append(("prior-β ECD", stat(b["ecd"])))
        for k, lab in (("across_bd", "prior-β width (across BD)"), ("along_bd", "prior-β length (along BD)")):
            if k in b:
                rows.append((lab, f"E112 mean intercept {_fmt(b[k]['mean_e112_um'], 1)} µm "
                                  f"({b[k]['n_complete']} complete + {b[k]['n_truncated']} edge chords)"))
    if "loaded" in rb:
        rows.append(("retained β (indexed fraction)", "0 % (not in file: the map has no β phase)"
                     if rb.get("in_file") is False else f"loaded {100 * rb['loaded']['fraction']:.3f} %, "
                                                         f"analysed map {100 * rb['source_map']['fraction']:.3f} %"))
    elif "reconstruction" in rb:
        rows.append(("retained β after reconstruction", f"{100 * rb['reconstruction']['fraction_of_kept']:.3f} % "
                                                        "of the kept pixels"))
    rows += [("warning", w) for w in s["warnings"]]
    _table(rows, "gs_summary")
    for k, r in step.outputs.items():
        if r.kind in ("csv", "xlsx"):
            ui.label(f"{k}: {p.root / r.path}").classes("text-xs ti-muted break-all")
