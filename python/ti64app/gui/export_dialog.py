"""Export dialog, shared by the EBSD tab (maps: export.map), the Stitch tab (mosaics: sem.export) and the View tab
(single images / mosaics: sem.export).

Format PNG / TIFF / SVG / PDF; resolution native (1 px per measurement / image pixel), 2x / 4x / 8x (maps), a size
typed in pixels (width OR height, the aspect ratio is locked) or a width in mm at a chosen DPI. The dialog shows the
final size in pixels, the physical size in um and an estimated file size. Legends (scale bar, colour bar, IPF key)
are NOT chosen here: the export shows exactly the ones placed on the map / image view (what you see is what you get).
Location by the Windows save dialog; the first default folder is the user's Pictures folder, then the last folder
used in the project. Exports are NOT recipe steps (fix 3.4): service.export runs the op unrecorded, keeps the file in
exports/<id>/, copies it to the chosen file and adds an entry to the export log ("Export again" repeats one with the
same settings). What is included (overlays, annotations, the microscope info bar) starts from what the view shows
(view_state, fix 3.5: what you see is what you get); format and resolution are remembered (gui_state.json).

Fix 6.8.2 item 8: the folder of the last 'Save as' is remembered PER MAP (per image / mosaic) in the project
(gui_state.json 'export_path'); fix 6.8.4 item 7: the file name is built from what the export contains (NameBox,
exportname.py), every export starts as PNG (item 4); Enter in 'Save as' starts the export; the JSON settings sidecar stays in the project (exports/<id>/,
with the export log entry), not next to the picture. Default names start with the file's display name (item 7)."""
from __future__ import annotations

import math
from pathlib import Path

from nicegui import run as ng_run
from nicegui import ui

from .. import exportlog, service
from ..project import Project
from ..sample import display_name, export_stem
from ..settings import pictures_dir
from . import dialogs
from .shell import error, notify_actions
from .tips import tip
from .state import GuiState

EXT = {"png": ".png", "tiff": ".tif", "svg": ".svg", "pdf": ".pdf", "bigtiff": ".tif"}
TYPES = {"png": ("PNG image", "*.png"), "tiff": ("TIFF image", "*.tif;*.tiff"), "svg": ("SVG vector", "*.svg"),
         "pdf": ("PDF document", "*.pdf"), "bigtiff": ("BigTIFF image (tiled)", "*.tif;*.tiff")}
FRACTIONS = {"1/2": 2, "1/4": 4, "1/8": 8}          # images / mosaics: export size as a fraction of the original
DEFAULTS = {"format": "png", "res": "native", "width_mm": 120.0, "dpi": 600, "px_w": None, "region": "map",
            "crop_hex": True}
CROP_HEX_LABEL = "crop jagged hex edges"
CROP_HEX_TIP = ("Hexagonal map: every other row is one measurement shorter and shifted by half a step, which leaves a "
                "saw-tooth (half cells) at the left and right border once the hexagons become pixels. On: the half "
                "cell is cut at both borders, so the image has straight edges; the scale bar and legends stay inside "
                "the cropped image. The two previews show the top corners magnified: the grey part is cut, the red "
                "line is the new edge.")
INFO_BAR_LABEL = ("Add the microscope info bar under the image (detector, kV, WD, magnification, scale bar, image "
                  "number, date)")
INFO_BAR_TIP = ("The JEOL-style data bar below the image: detector, accelerating voltage, working distance, "
                "magnification, a scale bar, the image number(s) and the date, as recorded in the .txt files. With "
                "it, the scale bar placed on the view is left out (only one scale bar).")
LEGEND_NAMES = {"scale_bar": "scale bar", "colorbar": "colour bar / colour legend", "ipf_key": "IPF colour key"}
HEX_NOTE = ("Hexagonal map: the rows are 0.866 × step apart. Native, 2×, 4× and 8× use square pixels of step / scale "
            "and give every pixel the colour of the nearest measurement, so the picture has the true aspect at every "
            "scale (4× and larger draw each measurement as its regular hexagon). 'raw grid' writes one pixel per "
            "measurement point as stored in the file: the rows come out 0.866× too close, so the picture is squashed "
            "(only for programs that need the grid itself).")
RAW_WARN = ("Raw grid: one pixel per measurement point; the hex rows are 0.866 × step apart but drawn one pixel apart, "
            "so the picture is about 13 % too short (distorted). Use 'native' for the true aspect.")
VECTOR_FORMATS = ("svg", "pdf")         # map exports: figures of a width in mm, no pixel modes (fix 6.8.3 item 5)
SVG_NOTE = ("SVG: real vector graphics. Every measurement is its hexagon (square on square grids) in its colour; "
            "neighbours of exactly the same colour are merged into one polygon (grain-mean and phase maps stay "
            "small); boundaries are lines, legends shapes and text. Only the width matters.")
PDF_NOTE = "PDF: figure of this width; the map is embedded at the DPI, overlays, annotations and legends are vector."


class NameBox:
    """'Save as' with the file name built from what the export contains (fix 6.8.4 item 7, report 1028): one checkbox
    per name part that applies (all ticked by default except the colour range; the choice is remembered in
    gui_state 'export_name_parts'), the name updates at once; once the name is edited by hand it stops updating until
    'Rebuild name'. The final (safe) name is shown live; an existing file asks: rename (next free number) or
    overwrite."""

    def __init__(self, gs: GuiState, folder: str, name: str, ext: str, parts_fn, types_fn, tooltip: str = "",
                 on_enter=None):
        self.gs, self.folder, self.name, self.ext = gs, folder, name, ext
        self.parts_fn, self.types_fn = parts_fn, types_fn
        self.ticked: dict[str, bool] = dict(gs.get("export_name_parts") or {})
        self.manual = False
        self._setting = False
        self.short = False
        self.on_target = None            # called with the target whenever it changes (folder check of the dialog)
        with ui.row().classes("w-full items-end gap-2 no-wrap"):
            self.dest = ui.input("Save as", value="").classes("grow").mark("exp_dest") \
                .tooltip((tooltip + " " if tooltip else "") + "Enter exports.")
            ui.button("Browse…", icon="folder", on_click=self._browse).props("outline").mark("exp_browse")
        with ui.row().classes("w-full items-center gap-x-1 gap-y-0 no-wrap"):
            ui.label("Name parts").classes("text-xs ti-muted shrink-0 w-24")
            self.box = ui.row().classes("grow items-center gap-x-2 gap-y-0").mark("exp_name_parts")
        with ui.row().classes("w-full items-center gap-2 no-wrap"):
            self.final = ui.label().classes("text-xs grow break-all").mark("exp_final_name")
            self.rebuild_btn = ui.button("Rebuild name", icon="autorenew", on_click=self.rebuild) \
                .props("flat dense no-caps size=sm").mark("exp_rebuild_name") \
                .tooltip("Build the name from the ticked parts again (your typed name is replaced)")
        self.dest.on_value_change(self._typed)
        if on_enter is not None:
            self.dest.on("keydown.enter", on_enter)
        self.refresh()

    # parts -------------------------------------------------------------------------------------------------------
    def refresh(self, _=None) -> None:
        """Parts may change (format, resolution, region, overlays ...): redraw the boxes, rebuild the name unless it
        was typed by hand (then only the extension follows the format)."""
        from ..exportname import PART_LABELS  # noqa: PLC0415

        parts = self.parts_fn()
        self.box.clear()
        with self.box:
            for pt in parts:
                cb = ui.checkbox(pt.text, value=self.ticked.get(pt.key, pt.default)).props("dense") \
                    .classes("text-xs").mark(f"exp_part_{pt.key}")
                cb.tooltip(f"{PART_LABELS.get(pt.key, pt.key)} in the file name"
                           + (" (off by default)" if not pt.default else ""))
                cb.on_value_change(lambda e, k=pt.key: self._tick(k, bool(e.value)))
            if not parts:
                ui.label("none apply").classes("text-xs ti-muted")
        if self.manual:
            self._set(str(Path(self.dest.value or "x").with_suffix(self.ext)))
            self._show()
        else:
            self.rebuild()

    def _tick(self, key: str, v: bool) -> None:
        self.ticked[key] = v
        self.gs.set("export_name_parts", dict(self.ticked))
        if not self.manual:
            self.rebuild()

    def rebuild(self, _=None) -> None:
        from ..exportname import compose  # noqa: PLC0415

        cur = Path(self.dest.value) if self.dest.value else None
        folder = cur.parent if cur is not None and str(cur.parent) not in ("", ".") else Path(self.folder)
        path, self.short = compose(folder, self.name, self.parts_fn(), self.ticked, self.ext)
        self.manual = False
        self._set(str(path))
        self._show()

    def set_ext(self, ext: str) -> None:
        self.ext = ext

    # typing ------------------------------------------------------------------------------------------------------
    def _set(self, v: str) -> None:
        self._setting = True
        try:
            self.dest.value = v
        finally:
            self._setting = False

    def _typed(self, _=None) -> None:
        if self._setting:
            return
        self.manual = True
        self._show()

    async def _browse(self) -> None:
        f = await dialogs.save_file("Export as", Path(self.dest.value).name, str(Path(self.dest.value).parent),
                                    [self.types_fn()])
        if f:
            self.manual = True
            self._set(f)
            self._show()

    def target(self) -> Path:
        """The file that will be written: safe name, the format's extension, at most 250 characters."""
        from ..exportname import fit_path, safe_name  # noqa: PLC0415

        d = Path(self.dest.value or "export")
        stem = safe_name(d.stem if d.suffix.lower() in (".png", ".tif", ".tiff", ".svg", ".pdf", ".jpg") else d.name)
        if self.manual:
            stem, self.short = fit_path(d.parent, stem, "", self.ext)
        return d.parent / (stem + self.ext)

    def _show(self) -> None:
        t = self.target()
        self.final.text = (f"File name: {t.name}"
                           + (" · typed by hand (name parts not applied)" if self.manual else "")
                           + (" · name shortened so the path stays within 250 characters" if self.short else ""))
        self.rebuild_btn.set_visibility(self.manual)
        if self.on_target is not None:
            self.on_target(t)

    async def confirm(self) -> Path | None:
        """The target; if the file exists ask: rename (next free number) or overwrite. None = back to the dialog."""
        from ..exportname import next_free  # noqa: PLC0415

        t = self.target()
        if not t.exists():
            return t
        nxt = next_free(t)
        with ui.dialog() as d2, ui.card().classes("w-[32rem] gap-3").mark("exp_exists"):
            ui.label(f"{t.name} already exists").classes("text-lg font-semibold")
            ui.label(f"in {t.parent}. Rename the new file to {nxt.name}, or overwrite the existing one?") \
                .classes("text-sm")
            with ui.row().classes("w-full justify-end gap-2"):
                ui.button("Back", on_click=lambda: d2.submit("")).props("flat").mark("exp_exists_back")
                ui.button("Overwrite", icon="warning", on_click=lambda: d2.submit("overwrite")) \
                    .props("outline color=negative").mark("exp_exists_overwrite")
                ui.button(f"Rename to {nxt.name}", icon="drive_file_rename_outline",
                          on_click=lambda: d2.submit("rename")).mark("exp_exists_rename")
        ans = await d2
        if ans == "overwrite":
            return t
        if ans == "rename":
            self.manual = True
            self._set(str(nxt))
            self._show()
            return nxt
        return None


def fmt_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def export_size(res: str, region_um: tuple[float, float], step: tuple[float, float], hexgrid: bool,
                width_mm: float, dpi: float, px_w: float | None, native_px: tuple[int, int] | None = None) -> dict:
    """Final pixel size, pixel size (um) and physical size of an export (what the ops will write, to +-1 px)."""
    w_um, h_um = region_um
    dx, dy = step
    if res in FRACTIONS and native_px is not None:          # 1/2, 1/4, 1/8 of an image / mosaic (box average)
        k = FRACTIONS[res]
        W, H = -(-native_px[0] // k), -(-native_px[1] // k)          # PIL reduce rounds up
        px = py = w_um / max(native_px[0], 1) * k
        return {"W": W, "H": H, "px_um": px, "py_um": py, "w_um": w_um, "h_um": h_um}
    if res in ("native", "raw") or res in ("2", "4", "8"):
        k = 1 if res in ("native", "raw") else int(res)
        if native_px is not None and k == 1:
            W, H = native_px
            px = py = w_um / max(W, 1)
        elif hexgrid and res != "raw":           # square pixels, true aspect at every scale (fix 6.8.3 item 4)
            from ..raster import centre_count  # noqa: PLC0415  (pixel centres inside the map, fix 6.8.5 item 8)

            px = py = dx / k
            W, H = centre_count(w_um, px), centre_count(h_um, py)
        else:
            px, py = dx / k, dy / k
            W, H = math.ceil(w_um / px - 1e-6), math.ceil(h_um / py - 1e-6)
    elif res == "px":
        W = max(1, int(round(px_w or 1)))
        H = max(1, int(round(W * h_um / max(w_um, 1e-9))))
        px = py = w_um / W
    else:
        W = max(1, int(round(width_mm / 25.4 * dpi)))
        H = max(1, int(round(W * h_um / max(w_um, 1e-9))))
        px = py = w_um / W
    return {"W": W, "H": H, "px_um": px, "py_um": py, "w_um": w_um, "h_um": h_um}


def estimate_bytes(fmt: str, W: int, H: int, kind: str) -> float:
    """Rough file size: maps compress to ~0.45 byte / px (PNG / zlib TIFF of RGB), greyscale SEM images ~0.8."""
    per = {"map": 0.45, "mosaic": 0.8, "image": 0.8}[kind]
    if fmt in ("svg", "pdf"):
        per *= 1.35 if fmt == "svg" else 1.05                      # embedded PNG (base64 in SVG) + vector lines
    return W * H * per + 4000


async def export_dialog(p: Project, gs: GuiState, kind: str, run_step, map_id: str | None = None,
                        layer: dict | None = None, overlays: list[str] | None = None, view: dict | None = None,
                        rois: dict | None = None, roi_names: dict | None = None, stitch_step=None,
                        detector: str = "BSE",
                        sample_id: str | None = None, image: str | None = None, geometry: dict | None = None,
                        legends: list[dict] | None = None, overlay_style: dict | None = None,
                        view_state: dict | None = None) -> None:
    """geometry: {extent: [x0, x1, y0, y1] um, step: [dx, dy], hex, roi_boxes: {id: (x0, y0, x1, y1)}} for maps;
    {size_px: [W, H], pixel_size_um} for images / mosaics. legends: the items placed on the view. view_state:
    {overlays, annotations, info_strip} = what the view shows; the Include boxes start from it (what you see is what
    you get). run_step is not used for the export itself (exports are not recipe steps)."""
    last = {**DEFAULTS, **(gs.get("export", kind) or {})}
    last["format"] = "png"        # fix 6.8.4 item 4 (report 1013): every export starts as PNG, not the last format
    vs_ = view_state or {}
    shown = {"overlays": bool(vs_.get("overlays", bool(overlays))), "annotations": bool(vs_.get("annotations", False)),
             "info_strip": bool(vs_.get("info_strip", True))}
    folder = gs.get("export_folder") or last.get("folder") or ""
    if not folder or not Path(folder).is_dir():
        folder = str(pictures_dir())
    geometry = geometry or {}
    legends = legends or []
    is_map = kind == "map"
    mkind = (layer or {}).get("kind", "map") if is_map else None
    # fix 6.8.4 item 7: <name> = the display name (else the file name); a mosaic combines images: the sample name
    repaired = False
    if is_map:
        sample_id = p.sample_of(map_id)
        mfile = p.file(map_id)
        base = export_stem(mfile, map_id)
        mem_key = map_id
        from ..ops_repair import is_repaired  # noqa: PLC0415

        repaired = is_repaired(p, map_id)
        shown_name = display_name(mfile, map_id)
    elif kind == "mosaic":
        mfile = None
        base = sample_id or "mosaic"
        mem_key = f"mosaic:{stitch_step}:{detector}"
        shown_name = f"{sample_id or ''} {detector} mosaic".strip()
    else:
        key = str(Path(image).absolute()).lower() if image else ""
        mfile = next((m for m in p.files() if m.file.lower() == key), None) if image else None
        base = export_stem(mfile, Path(image).stem) if image else "image"
        mem_key = mfile.id if mfile is not None else f"image:{image}"
        shown_name = display_name(mfile, Path(image or "image").name)
    from ..exportdefaults import default_folder  # noqa: PLC0415  (the same folder as the MCP tools, fix 6.8.5 item 10)

    folder = str(default_folder(p, mem_key))
    hexgrid = bool(geometry.get("hex"))
    with ui.dialog() as dlg, ui.card().classes("w-[40rem] max-w-full gap-3").mark("export_dialog"):
        ui.label("Export " + (display_name(mfile, map_id) if is_map else f"{detector} mosaic" if kind == "mosaic"
                              else display_name(mfile, Path(image or "").name))).classes("text-lg font-semibold")
        with ui.row().classes("w-full items-center gap-2"):
            ui.label("Format").classes("w-24 ti-muted")
            fmt_opts = {"png": "PNG", "tiff": "TIFF", "svg": "SVG", "pdf": "PDF",
                        **({} if is_map else {"bigtiff": "BigTIFF (tiled)"})}
            fmt = ui.toggle(fmt_opts, value=last["format"] if last["format"] in fmt_opts else "png") \
                .props("no-caps rounded unelevated toggle-color=primary").mark("exp_fmt")
        res_opts = ({"native": "native (1 px per step, true aspect)", "2": "2×", "4": "4×", "8": "8×",
                     **({"raw": "raw grid (1 px per point, distorted)"} if geometry and geometry.get("hex") else {}),
                     "px": "size in pixels", "width": "width in mm at DPI"} if is_map else
                    {"native": "1 (native, 1 px per image pixel)", "1/2": "1/2 of the original",
                     "1/4": "1/4 of the original", "1/8": "1/8 of the original", "px": "size in pixels",
                     "width": "width in mm at DPI"})
        with ui.row().classes("w-full items-end gap-2 no-wrap"):
            ui.label("Resolution").classes("w-24 ti-muted pb-2")
            res = ui.select(res_opts, value=last["res"] if last["res"] in res_opts else "native").classes("w-56") \
                .mark("exp_mode")
            res_fixed = ui.label("width in mm").classes("w-56 pb-2").mark("exp_mode_fixed")
            res_fixed.set_visibility(False)
            if hexgrid:
                ui.icon("info", size="20px").classes("text-primary pb-2 cursor-help").tooltip(HEX_NOTE) \
                    .mark("exp_hex_info")
        with ui.row().classes("w-full items-end gap-2 no-wrap pl-24") as px_row:
            pw = ui.number("width [px]", value=last.get("px_w"), min=1, step=100, format="%d").classes("w-32") \
                .mark("exp_px_w")
            ui.icon("link", size="20px").classes("pb-3 ti-muted").tooltip("Aspect ratio locked")
            ph = ui.number("height [px]", value=None, min=1, step=100, format="%d").classes("w-32").mark("exp_px_h")
        with ui.row().classes("w-full items-end gap-2 no-wrap pl-24") as mm_row:
            wmm = ui.number("width [mm]", value=last["width_mm"], step=10, min=10).classes("w-32").mark("exp_wmm")
            dpi = ui.number("DPI", value=last["dpi"], step=50, min=72).classes("w-28").mark("exp_dpi")
        raw_lab = ui.label(RAW_WARN).classes("text-xs text-amber-800 pl-24").mark("exp_raw_warn")
        raw_lab.set_visibility(False)
        fmt_note = ui.label().classes("text-xs ti-muted pl-24").mark("exp_fmt_note")
        fmt_note.set_visibility(False)
        region = None
        if is_map:
            reg_opts = {"map": "whole map", "view": "current view", **{k: v for k, v in (rois or {}).items()}}
            with ui.row().classes("w-full items-end gap-2"):
                ui.label("Region").classes("w-24 ti-muted pb-2").tooltip(tip("exp_region"))
                region = ui.select(reg_opts, value=last["region"] if last["region"] in reg_opts else "map") \
                    .classes("w-56").mark("exp_region").tooltip(tip("exp_region"))
        crop_cb = None
        prev_imgs: dict = {}
        if is_map and hexgrid and geometry.get("hex_crop_x"):
            with ui.row().classes("w-full items-center gap-2 no-wrap"):
                ui.label("Edges").classes("w-24 ti-muted")
                crop_cb = ui.checkbox(CROP_HEX_LABEL, value=bool(last.get("crop_hex", True))).mark("exp_crop_hex") \
                    .tooltip(CROP_HEX_TIP)
                ui.icon("info", size="20px").classes("text-primary cursor-help").tooltip(CROP_HEX_TIP)
            if geometry.get("edge_preview"):
                with ui.row().classes("w-full items-start gap-3 no-wrap pl-24").mark("exp_crop_preview"):
                    for side in ("left", "right"):
                        with ui.column().classes("gap-0 items-center"):
                            prev_imgs[side] = ui.image().classes("w-40 border rounded") \
                                .style("image-rendering: pixelated").mark(f"exp_crop_prev_{side}")
                            ui.label(f"top {side} corner (magnified)").classes("text-xs ti-muted")
        size_lab = ui.label().classes("text-sm font-semibold").mark("exp_size")
        crop_lab = ui.label().classes("text-xs ti-muted").mark("exp_crop_extent")
        warn_box = ui.column().classes("w-full gap-1").mark("exp_size_warn")
        hex_lab = ui.label().classes("text-xs ti-muted").mark("exp_hex_note")
        # fix 6.8.5 item 7 (reports 1246, 1249): only what is on the map is offered (and ticked): overlays when some
        # are shown, annotations when the map has some; the scale bar is always offered, ticked when it is shown
        with ui.row().classes("w-full items-center gap-3").mark("exp_include"):
            ui.label("Include").classes("w-24 ti-muted")
            ov = ann = strip = None
            if is_map:
                if overlays:
                    ov = ui.checkbox(f"overlays ({', '.join(overlays)})", value=shown["overlays"]) \
                        .mark("exp_overlays")
                if shown["annotations"]:
                    ann = ui.checkbox("annotations", value=True).mark("exp_annotations")
            else:
                strip = ui.checkbox(INFO_BAR_LABEL, value=shown["info_strip"]).mark("exp_strip") \
                    .tooltip(INFO_BAR_TIP)
            sb_shown = any(it.get("kind") == "scale_bar" for it in legends)
            sb_cb = ui.checkbox("scale bar", value=sb_shown).mark("exp_scale_bar").tooltip(
                "The scale bar as placed on the view" if sb_shown else
                "No scale bar is shown on the view: ticked, the default scale bar of Settings > Scale bar is added "
                "(bottom left)")
            # fix 6.8.8 item 10 (report 1820): every legend on the view can be left out of the export
            leg_cb = {}
            for k_, lab_ in (("colorbar", "colour bar / legend"), ("ipf_key", "IPF key")):
                if any(it.get("kind") == k_ for it in legends):
                    leg_cb[k_] = ui.checkbox(lab_, value=True).mark(f"exp_{k_}").tooltip(
                        f"The {lab_} as placed on the view; unticked it is left out of this export")
            if is_map and not overlays and not shown["annotations"]:
                ui.label("(no overlays or annotations on this map)").classes("text-xs ti-muted") \
                    .mark("exp_include_none")

        def eff_legends() -> list[dict]:
            """The legends of the export: those on the view, with the scale bar following 'scale bar'."""
            out = [it for it in legends if (it.get("kind") != "scale_bar" or sb_cb.value)
                   and (it.get("kind") not in leg_cb or leg_cb[it.get("kind")].value)]
            if sb_cb.value and not sb_shown:
                from ..legends import default_item  # noqa: PLC0415

                out.append(default_item("scale_bar").model_dump(mode="json"))
            return out
        leg_lab = ui.label().classes("text-xs ti-muted").mark("exp_legends")

        def legends_text(_=None):
            names = [LEGEND_NAMES[it["kind"]] for it in eff_legends()]
            strip_bar = (not is_map and strip is not None and strip.value
                         and any(it["kind"] == "scale_bar" for it in eff_legends()))
            if strip_bar:                 # the info bar has its own scale bar (user test, fix 16)
                names = [n for n in names if n != LEGEND_NAMES["scale_bar"]]
            leg_lab.text = ("Legends as placed on the view: " + (", ".join(names) if names else "none") +
                            ". Move, resize, show or hide them on the view; the export puts them exactly there." +
                            (" The scale bar comes from the microscope info bar (the one on the view is left "
                             "out, so there is only one)." if strip_bar else ""))
        legends_text()
        if strip is not None:
            strip.on_value_change(legends_text)
        sb_cb.on_value_change(legends_text)
        for cb_ in leg_cb.values():
            cb_.on_value_change(legends_text)
        def name_parts_now() -> list:
            from ..exportname import map_parts, name_parts  # noqa: PLC0415

            r_ = res.value if fmt.value not in VECTOR_FORMATS else "width"
            if is_map:
                reg = region.value if region else "map"
                return map_parts(layer or {}, overlays=overlays if (ov is not None and ov.value) else [],
                                 annotations=bool(ann is not None and ann.value), legends=eff_legends(), region=reg,
                                 # the ROI's own name, not its 'ROI <name>' label (fix 6.8.9 item 5)
                                 roi_name=(roi_names or rois or {}).get(reg), crop=False, fmt=fmt.value, res=r_,
                                 dpi=dpi.value, repaired=repaired, px_w=pw.value)
            sb = next((i for i in eff_legends() if i.get("kind") == "scale_bar"), None)
            with_strip = strip is not None and strip.value
            return name_parts(kind=f"{detector}_mosaic" if kind == "mosaic" else None,
                              scale_bar=("app" if with_strip else (sb.get("style") or "app") if sb else None),
                              legend=False, fmt=fmt.value, res=r_, dpi=dpi.value, px_w=pw.value)

        nb = NameBox(gs, folder, base, EXT.get(last["format"], ".png"), name_parts_now, lambda: TYPES[fmt.value],
                     tooltip=(f"Folder of the last export of this {'map' if is_map else kind}; the name is built "
                              "from what the export contains (ticked parts below)."))
        dest = nb.dest
        # fix 6.8.5+6 item 8: a folder that does not exist / cannot be written (e.g. Pictures not available) is named
        # here with a one-click alternative, before anything is exported
        with ui.row().classes("w-full items-center gap-2 no-wrap ti-warn-box").mark("exp_folder_problem") as fp_row:
            ui.icon("folder_off").classes("text-lg")
            fp_text = ui.label("").classes("text-sm grow break-all")
            from ..exportdefaults import folder_problem, project_exports_folder  # noqa: PLC0415

            def use_project_folder():
                pf = project_exports_folder(p)
                folder_problem(pf, create=True)          # the project's own folder may be made (a new project has none)
                nb.folder = str(pf)
                nb._set(str(pf / nb.target().name))
                nb._show()
                check_folder()
            ui.button("Use the project's exports folder", icon="folder_special", on_click=use_project_folder) \
                .props("outline dense no-caps no-wrap").classes("shrink-0").mark("exp_use_project_folder") \
                .tooltip(f"Save in {project_exports_folder(p)} instead")

        checked: dict = {}

        def check_folder(_=None, force: bool = True) -> bool:
            folder = nb.target().parent
            if not force and checked.get("folder") == folder:     # same folder: no new probe while typing a name
                return not checked.get("why")
            why = folder_problem(folder)
            checked.update(folder=folder, why=why)
            fp_text.text = (f"Cannot save here: {why}. Choose another folder with Browse…, or save in the "
                            "project's exports folder." if why else "")
            fp_row.set_visibility(bool(why))
            return not why
        check_folder()
        dest.on("blur", check_folder)
        nb.on_target = lambda _t: check_folder(force=False)      # Browse…, name parts, typing (fix 6.8.5+6)
        sb_cb.on_value_change(nb.refresh)
        for cb_ in leg_cb.values():
            cb_.on_value_change(nb.refresh)
        if ov is not None:
            ov.on_value_change(nb.refresh)
        if ann is not None:
            ann.on_value_change(nb.refresh)

        def region_um() -> tuple[float, float]:
            if not is_map:
                W, H = geometry.get("size_px") or (1, 1)
                ps = geometry.get("pixel_size_um") or 1.0
                return W * ps, H * ps
            bx0, bx1, by0, by1 = region_box()
            return bx1 - bx0, by1 - by0

        def region_box() -> tuple[float, float, float, float]:
            """(x0, x1, y0, y1) um of the map region exported, after 'crop jagged hex edges'."""
            x0, x1, y0, y1 = geometry.get("extent") or (0, 1, 0, 1)
            r = region.value if region else "map"
            if r == "view" and view:
                bx0, bx1 = sorted((view["x0"], view["x1"]))
                by0, by1 = sorted((view["y0"], view["y1"]))
                bx0, bx1, by0, by1 = max(bx0, x0), min(bx1, x1), max(by0, y0), min(by1, y1)
            elif r not in ("map", "view") and r in (geometry.get("roi_boxes") or {}):
                b = geometry["roi_boxes"][r]
                bx0, bx1 = sorted((b[0], b[2]))
                by0, by1 = sorted((b[1], b[3]))
            else:
                bx0, bx1, by0, by1 = x0, x1, y0, y1
            cx = geometry.get("hex_crop_x")
            if crop_cb is not None and crop_cb.value and cx:
                nx0, nx1 = max(bx0, cx[0]), min(bx1, cx[1])
                if nx1 > nx0:
                    bx0, bx1 = nx0, nx1
            return bx0, bx1, by0, by1

        state = {"lock": False, "res_px": res.value if res.value != "width" else "native", "svg_est": {},
                 "png_est": {}}

        def fmt_changed(_=None):
            """Map exports: SVG / PDF are figures of a width (fix 6.8.3 item 5): the resolution is 'width in mm' and
            the pixel modes are hidden; PNG / TIFF bring them back (the last pixel choice)."""
            if not is_map:
                return
            vec = fmt.value in VECTOR_FORMATS
            if vec:
                if res.value != "width":
                    state["res_px"] = res.value
                    res.value = "width"
            elif state.get("was_vec") and state.get("res_px"):
                res.value = state["res_px"]
            state["was_vec"] = vec
            res.set_visibility(not vec)
            res_fixed.set_visibility(vec)
            dpi.set_visibility(fmt.value != "svg")           # SVG: vector, only the width matters
            fmt_note.text = SVG_NOTE if fmt.value == "svg" else PDF_NOTE if fmt.value == "pdf" else ""
            fmt_note.set_visibility(vec)

        def size_text(s: dict) -> str:
            """File size from compressed samples of the actual image (fix 6.8.5 item 9, report 1252), as a range when
            the samples differ; the old per-pixel guess only when no sample can be drawn."""
            est_fn = geometry.get("size_estimate")
            if est_fn is None or fmt.value not in ("png", "tiff", "bigtiff"):
                return f"≈ {fmt_bytes(estimate_bytes(fmt.value, s['W'], s['H'], kind))} (rough estimate)"
            key = (fmt.value, s["W"], s["H"], round(s["px_um"], 9), region.value if region else None,
                   bool(crop_cb.value) if crop_cb is not None else None)
            est = state["png_est"].get(key)
            if est is None:
                try:
                    est = est_fn(s["px_um"], s["W"], s["H"], fmt.value, region_box())
                except Exception as e:  # noqa: BLE001
                    return f"≈ {fmt_bytes(estimate_bytes(fmt.value, s['W'], s['H'], kind))} (rough estimate: {e})"
                state["png_est"][key] = est
            lo, hi = est["low"], est["high"]
            if hi > 1.3 * lo:
                return f"≈ {fmt_bytes(lo)} – {fmt_bytes(hi)} (estimate from compressed samples of this image)"
            return f"≈ {fmt_bytes(est['bytes'])} (estimate from compressed samples of this image)"

        def size() -> dict:
            step = tuple(geometry.get("step") or (geometry.get("pixel_size_um") or 1.0,) * 2)
            return export_size(res.value, region_um(), step, hexgrid, float(wmm.value or 120), float(dpi.value or 600),
                               pw.value, None if is_map else tuple(geometry.get("size_px") or (1, 1)))

        def update(_=None):
            px_row.set_visibility(res.value == "px")
            mm_row.set_visibility(res.value == "width")
            raw_lab.set_visibility(res.value == "raw")
            if res.value == "px" and not pw.value:          # start from the native width
                nat = export_size("native", region_um(), tuple(geometry.get("step") or (1, 1)), hexgrid, 1, 1, None,
                                  None if is_map else tuple(geometry.get("size_px") or (1, 1)))
                pw.value = nat["W"]
            s = size()
            if res.value == "px":
                state["lock"] = True
                ph.value = s["H"]
                state["lock"] = False
            ps_txt = (f"{s['px_um'] * 1000:.3g} nm" if s["px_um"] < 0.1 else f"{s['px_um']:.4g} µm") + \
                ("" if abs(s["px_um"] - s["py_um"]) < 1e-9 else f" × {s['py_um']:.4g} µm (not square)")
            size_lab.text = (f"Final size: {s['W']:,} × {s['H']:,} px · {s['w_um']:.4g} × {s['h_um']:.4g} µm · pixel "
                             f"{ps_txt} · {size_text(s)}")
            if is_map and fmt.value == "svg":
                est = state["svg_est"].get(svg_key())
                size_lab.text = (f"Final size: {float(wmm.value or 120):.4g} mm wide (vector) · {s['w_um']:.4g} × "
                                 f"{s['h_um']:.4g} µm · " + (f"≈ {fmt_bytes(est['bytes'])} ({est['cells']:,} cells "
                                 f"in {est['colours']:,} colours)" if est else "file size: estimating …"))
                if not est:
                    ui.timer(0.05, svg_estimate_now, once=True)
            if hexgrid:
                k = (1 if res.value in ("native", "raw") else int(res.value) if res.value in ("2", "4", "8") else
                     (geometry.get("step") or (1,))[0] / max(s["px_um"], 1e-12))
                hex_lab.text = ("Cells drawn as true hexagons." if k >= 4 or fmt.value == "svg" else
                                "Raw grid: brick layout, squashed (see the warning)." if res.value == "raw" else
                                "Square pixels, nearest measurement (true aspect).") + \
                    " Hover the ⓘ next to Resolution for the difference."
            else:
                hex_lab.text = ""
            if crop_cb is not None:
                x0, x1 = (geometry.get("extent") or (0, 1))[:2]
                bx0, bx1, _, _ = region_box()
                cut_l, cut_r = max(0.0, bx0 - x0), max(0.0, x1 - bx1)
                crop_lab.text = (f"Exported extent x {bx0:.4g} – {bx1:.4g} µm"
                                 + (f" (cut: {cut_l:.3g} µm left, {cut_r:.3g} µm right)" if crop_cb.value
                                    and (cut_l > 0 or cut_r > 0) else "")
                                 + ("; jagged edges kept" if not crop_cb.value else ""))
                if prev_imgs:
                    k = (1 if res.value == "native" else int(res.value) if res.value in ("2", "4", "8") else
                         (geometry.get("step") or (1,))[0] / max(s["px_um"], 1e-12))
                    key = (bool(crop_cb.value), k >= 4)
                    if state.get("prev_key") != key:
                        state["prev_key"] = key
                        try:
                            for side, im in prev_imgs.items():
                                im.set_source(geometry["edge_preview"](side, key[0], key[1]))
                        except Exception as e:  # noqa: BLE001
                            crop_lab.text += f" (preview failed: {e})"
            if is_map:
                if s["W"] * s["H"] > 400e6:
                    size_lab.text += " – very large; consider a smaller size"
                return
            size_check(s)

        def size_check(s: dict):
            """Images / mosaics: pixels and memory BEFORE the export (fix 15); refused sizes offer 1/2, 1/4, 1/8 or
            the tiled BigTIFF instead of failing."""
            from ..ops_stitch import export_estimate  # noqa: PLC0415

            nat = tuple(geometry.get("size_px") or (1, 1))
            est = export_estimate(nat, (s["W"], s["H"]), fmt.value, int(geometry.get("bytes_per_px") or 1))
            state["est"] = est
            warn_box.clear()
            if est["level"] == "ok":
                if state.get("btn"):
                    state["btn"].set_enabled(True)
                return
            refuse = est["level"] == "refuse"
            with warn_box, ui.column().classes("w-full gap-1 p-2 rounded border " + (
                    "bg-red-50 border-red-300" if refuse else "bg-amber-50 border-amber-300")):
                ui.label(("Cannot export: " if refuse else "Large export: ") + est["message"] +
                         f" (≈ {fmt_bytes(est['memory_bytes'])} of memory)").classes("text-xs").mark("exp_warn_text")
                with ui.row().classes("gap-2"):
                    for a in est["alternatives"][:3]:
                        ui.button(f"Use {a['fraction']} ({a['W']:,} × {a['H']:,} px)",
                                  on_click=lambda a=a: setattr(res, "value", a["fraction"])) \
                            .props("outline dense no-caps").mark(f"exp_use_{a['fraction'].replace('/', '_')}")
                    if fmt.value != "bigtiff":
                        ui.button("Use BigTIFF (tiled)", on_click=lambda: setattr(fmt, "value", "bigtiff")) \
                            .props("outline dense no-caps").mark("exp_use_bigtiff")
            if state.get("btn"):
                state["btn"].set_enabled(not refuse)

        def h_typed(e):
            if state["lock"] or res.value != "px" or not e.value:
                return
            w_um, h_um = region_um()
            pw.value = max(1, int(round(float(e.value) * w_um / max(h_um, 1e-9))))
        fmt.on_value_change(fmt_changed)
        for w in (res, wmm, dpi, pw, fmt):
            w.on_value_change(update)
        if region is not None:
            region.on_value_change(update)
        if crop_cb is not None:
            crop_cb.on_value_change(update)
        ph.on_value_change(h_typed)

        def fix_ext():
            nb.set_ext(EXT[fmt.value])
            nb.refresh()
        fmt.on_value_change(fix_ext)
        for w in (res, dpi, pw, *(x for x in (region, ov, ann, strip) if x is not None)):
            w.on_value_change(nb.refresh)
        info = ui.label().classes("text-xs ti-muted")
        info.text = (("PNG / TIFF keep the pixel size in the file; SVG is vector graphics, PDF a figure drawn by the "
                      "backend renderer. " if is_map else "") + "The export settings (JSON, with the pixel size) are "
                     "kept in the project with the export log ('Earlier exports' below), not next to the picture.")

        def svg_key() -> tuple:
            return (region.value if region else "map", bool(crop_cb.value) if crop_cb is not None else False,
                    bool(ov.value) if ov is not None else False, bool(ann.value) if ann is not None else False)

        async def svg_estimate_now() -> dict | None:
            """Expected SVG size (ops_export.svg_estimate: the backend's colours, the merged cells), cached."""
            key = svg_key()
            if key in state["svg_est"] or state.get("estimating") == key:
                return state["svg_est"].get(key)
            state["estimating"] = key
            try:
                from ..ops_export import svg_estimate  # noqa: PLC0415

                prm = map_params(choices(), "estimate")
                est = await ng_run.io_bound(svg_estimate, p, prm)
            except Exception as e:  # noqa: BLE001
                est = None
                size_lab.text += f" (size estimate failed: {e})"
            finally:
                state["estimating"] = None
            if est:
                state["svg_est"][key] = est
                if fmt.value == "svg":
                    update()
            return est

        def map_params(c: dict, stem: str) -> dict:
            prm = {"map_id": map_id, "layer": layer, "overlays": overlays if c["overlays"] else [],
                   "annotations": c["annotations"], "format": c["format"], "name": stem,
                   "scale_bar": False, "colorbar": False, "legend": False, "title": False,
                   "legends": eff_legends(), "overlay_style": overlay_style or {},
                   "crop_hex_edges": bool(c.get("crop_hex", False)) and hexgrid}
            if c["format"] in VECTOR_FORMATS or c["res"] == "width":
                prm.update(mode="width", width_mm=c["width_mm"], dpi=c["dpi"])
            elif c["res"] in ("native", "raw"):
                prm["mode"] = c["res"]
            else:
                prm.update(mode="scale", scale=int(c["res"]))
            if c["region"] == "view" and view:
                prm["roi"] = (view["x0"], view["y0"], view["x1"], view["y1"])
            elif c["region"] not in ("map", "view"):
                prm["roi_id"] = c["region"]
            return prm

        async def too_big(est: dict) -> str:
            """Large SVG: 'pdf', 'png', 'svg' (anyway) or '' (back to the dialog)."""
            with ui.dialog() as d2, ui.card().classes("w-[34rem] gap-3").mark("svg_too_big"):
                ui.label(f"This SVG would be about {fmt_bytes(est['bytes'])}").classes("text-lg font-semibold")
                ui.label(f"{est['cells']:,} measurements in {est['colours']:,} different colours: most neighbours "
                         "differ in colour (a per-pixel map such as IPF or KAM), so almost every hexagon is its own "
                         "shape. Files above ~100 MB open slowly or not at all in Inkscape, Illustrator or a "
                         "browser.").classes("text-sm")
                ui.label("PDF keeps overlays, annotations and legends as vectors and embeds the map at its DPI; a "
                         "600-DPI PNG is the same picture as pixels.").classes("text-sm ti-muted")
                with ui.row().classes("w-full justify-end gap-2"):
                    ui.button("Back", on_click=lambda: d2.submit("")).props("flat").mark("svg_big_back")
                    ui.button("Export SVG anyway", on_click=lambda: d2.submit("svg")).props("outline") \
                        .mark("svg_big_anyway")
                    ui.button("PNG, 600 DPI", on_click=lambda: d2.submit("png")).props("outline").mark("svg_big_png")
                    ui.button("PDF instead", on_click=lambda: d2.submit("pdf")).mark("svg_big_pdf")
            return await d2 or ""

        fmt_changed()
        update()

        def choices() -> dict:
            c = {"format": fmt.value, "res": res.value, "width_mm": float(wmm.value or 120), "dpi": int(dpi.value or 600),
                 "px_w": pw.value}
            if is_map:
                c.update(overlays=bool(ov is not None and ov.value), annotations=bool(ann is not None and ann.value),
                         region=region.value)
                if crop_cb is not None:
                    c["crop_hex"] = bool(crop_cb.value)
            else:
                c.update(info_strip=strip.value)
            return c

        async def go():
            c = choices()
            target = nb.target()
            if not check_folder():                       # named in the dialog, with 'Use the project's exports folder'
                return
            if is_map and c["format"] == "svg":           # estimate first; offer PDF / PNG above ~100 MB (item 6)
                from ..svg_vector import SVG_WARN_BYTES  # noqa: PLC0415

                est = await svg_estimate_now()
                if est and est["bytes"] > SVG_WARN_BYTES:
                    ans = await too_big(est)
                    if not ans:
                        return
                    if ans in ("pdf", "png"):
                        fmt.value = ans                     # fix_ext / fmt_changed follow
                        if ans == "png":
                            res.value = "width"
                            dpi.value = max(600, int(dpi.value or 600))
                        c = choices()
                        target = nb.target()
            gs.set("export", kind, {k: v for k, v in c.items() if k in DEFAULTS})
            s = size()
            if not is_map and (state.get("est") or {}).get("level") == "refuse":
                ui.notify("This size cannot be exported: press 'Use 1/2', 'Use 1/4', 'Use 1/8' or 'Use BigTIFF "
                          "(tiled)' in this dialog.", type="warning")
                return
            ok = await nb.confirm()                         # exists: rename or overwrite (fix 6.8.4 item 7)
            if ok is None:
                return
            target = ok
            dlg.close()
            if c["res"] == "px":                            # an exact pixel width = a figure / resize of that width
                c["res"], c["dpi"], c["width_mm"] = "width", 300, s["W"] / 300 * 25.4
            if is_map:
                prm = map_params(c, target.stem)
                op = "export.map"

            else:
                prm = {"detector": detector, "format": c["format"],
                       "mode": ("native" if c["res"] == "native" else "scale" if c["res"] in FRACTIONS else "width"),
                       "scale": 1.0 / FRACTIONS.get(c["res"], 1), "width_mm": c["width_mm"], "dpi": c["dpi"],
                       "info_strip": c["info_strip"], "name": target.stem, "sample_id": sample_id,
                       "legends": eff_legends(), "scale_bar": False}
                prm.update({"stitch": stitch_step} if kind == "mosaic" else {"image": image})
                op = "sem.export"
            gs.set("export_folder", str(target.parent))           # remembered per project (fix 3.3)
            gs.set("export_path", mem_key, {"path": str(target), "kind": mkind})     # per map (fix 6.8.2 item 8)
            await run_export(p, op, prm, target, display_name=shown_name)
        dest.on("keydown.enter", go)                              # Enter in 'Save as' = Export

        earlier = [e for e in reversed(exportlog.load(p.root))
                   if e.op == ("export.map" if is_map else "sem.export")
                   and (not is_map or e.map_id == map_id)][:8]
        if earlier:
            with ui.expansion(f"Earlier exports ({len(earlier)})", icon="history").classes("w-full text-sm") \
                    .mark("exp_earlier"):
                for e in earlier:
                    with ui.row().classes("w-full items-center no-wrap gap-2"):
                        with ui.column().classes("grow min-w-0 gap-0"):
                            ui.label(e.label()).classes("text-sm truncate")
                            ui.label(f"{e.date.replace('T', ' ')} · {Path(e.file).name if e.file else 'kept in the project'}"
                                     ).classes("text-xs ti-muted truncate")
                        ui.button("Export again", icon="replay",
                                  on_click=lambda e=e: again(e)).props("flat dense no-caps") \
                            .mark(f"exp_again_{e.id}").tooltip("Export again with exactly these settings (to the same "
                                                               "file, or the 'Save as' file above if it had none)")

        async def again(e):
            dlg.close()
            t = Path(e.file) if e.file else Path(dest.value).with_suffix(EXT.get(e.params.get("format", "png"), ".png"))
            await run_export(p, e.op, e.params, t, e.backend, display_name=e.display_name or shown_name)
        with ui.row().classes("w-full justify-end"):
            ui.button("Cancel", on_click=dlg.close).props("flat").mark("exp_cancel")
            state["btn"] = ui.button("Export", icon="ios_share", on_click=go).mark("run_export")
        if not is_map:
            update()                                   # enable / disable Export from the size check
    dlg.open()


async def run_export(p: Project, op: str, params: dict, target: Path, backend: str | None = None,
                     display_name: str = "") -> None:
    """Run one export (not a recipe step) with a spinner, copy it to `target`, log it; say where it went."""
    n = ui.notification(f"Exporting {target.name} …", spinner=True, timeout=None)
    try:
        res = await ng_run.io_bound(service.export, p, op, params, backend, target, display_name)
    except Exception as e:  # noqa: BLE001
        error(e, "Export failed")
        return
    finally:
        n.dismiss()
    if res is None:                                   # app shutting down
        return
    try:
        real = f" ({fmt_bytes(target.stat().st_size)})"               # the real file size (fix 6.8.5 item 9)
    except OSError:
        real = ""
    notify_actions(f"Exported {target.name}{real} to {target.parent} (listed under 'Earlier exports' in the Export "
                   "dialog)",
                   [("Show", f"() => fetch('/api/ti64/reveal?path={_q(target)}', {{method: 'POST'}})")],
                   type="positive", multi_line=False)


def _q(path: Path) -> str:
    from urllib.parse import quote  # noqa: PLC0415

    return quote(str(path))
