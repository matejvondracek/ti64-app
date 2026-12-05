"""Phase 5 operations: annotations / ROIs, map crop, map export (pixel-exact or figure) with a JSON sidecar.

export.map modes (decisions D15, D20):
  native / scale   pixel-exact PNG or TIFF: one measurement = scale x scale pixels (1 = native), nearest
                   neighbour. Colours from the backend (measurement_colors: IPF key, colour map), pixel layout and
                   overlay lines from raster.py (same geometry for both backends). Hex maps: native and 2x keep the
                   brick layout (1 px per measurement cannot show a hexagon); 4x and 8x draw REGULAR HEXAGONS with
                   square pixels of dx / scale, rasterised by the backend (cell_image: pymtex = Python hexagon
                   rasteriser, MATLAB = +ti64/hexRasterize.m). Pixel size in the resolution tags and the sidecar.
  width            a figure exactly width_mm wide at dpi (PNG / TIFF / SVG / PDF), drawn entirely by the
                   backend renderer (pymtex: matplotlib; MATLAB: print), overlays and annotations as vectors,
                   optional scale bar, title, colour bar, legend.
  legends          (GUI, what you see is what you get) scale bar / colour bar / IPF key placed where the viewer
                   shows them (fractions of the image, legends.py); with legends the backend draws the bare map
                   and the items are added on top (raster: burnt in, SVG: embedded images, PDF: overlay page).
  overlay_style    colour / width factor per overlay class (viewer settings).
"""
from __future__ import annotations

import json
import math
import re
from pathlib import Path
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field

from . import __version__
from .annotations import (Annotation, find, load_annotations, rasterize_primitives, roi_box,
                          save_map_annotations, to_primitives, validate)
from .backends.base import apply_not_indexed
from .hashing import bytes_hash, file_fingerprint
from .layers import RECON_KINDS, LayerParams, layer_spec, layout_for
from .legends import LegendItem
from .ops_ebsd import OverlayStyle, overlay_segments
from .raster import HEXAGON_MIN_SCALE, colour_image, exact_grid, hexagon_grid, rasterize_segments, write_raster
from .service import OpContext, op
from .settings import load_settings

OverlayName = Literal["hagb", "lagb", "interface", "burgers", "beta_gb", "crack"]


# ---- annotations -------------------------------------------------------------------------------------
class AnnotationsSetParams(BaseModel):
    map_id: str
    items: list[Annotation] = Field(default_factory=list)


def _indexing(project, map_id: str) -> str | None:
    """Indexing method label of the map (Hough / Spherical, fix 5) for the sidecar; None = no label."""
    from .sample import indexing_label  # noqa: PLC0415

    return indexing_label(project.file(map_id))


@op("annotations.set", AnnotationsSetParams, uses_backend=False)
def _annotations_set(ctx: OpContext) -> None:
    """Replace the annotations and ROIs of one map (text, arrow, line, polyline, point, crack, roi_rect,
    roi_poly; coordinates in um). Undo restores the previous set."""
    p = AnnotationsSetParams.model_validate(ctx.params)
    ctx.project.sample(p.map_id)                          # map must exist
    ids = [a.id for a in p.items]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate annotation ids")
    for a in p.items:
        a.map_id = p.map_id
        validate(a)
    save_map_annotations(ctx.project, p.map_id, p.items)
    ctx.params.update(items=[a.model_dump(mode="json") for a in p.items])
    ctx.metrics.update(n_items=len(p.items))
    ctx.output("annotations", "json", {"map_id": p.map_id, "items": [a.model_dump(mode="json") for a in p.items]})


# ---- crop ---------------------------------------------------------------------------------------------
class CropParams(BaseModel):
    map_id: str
    new_map_id: str
    roi: tuple[float, float, float, float] | None = None     # x0, y0, x1, y1 (um)
    roi_id: str | None = None                                # or an ROI annotation (id or name)


def crop_ang(src: Path, dst: Path, roi: tuple[float, float, float, float]) -> dict:
    """Cut the measurements inside `roi` from a TSL .ang (text rows copied unchanged, coordinates kept).
    Hex grids start on an OIM 'odd' row (even 0-based row) so the row shift is unchanged; both row kinds get
    the same column range, so NCOLS_ODD = NCOLS_EVEN. Streams the file (no full load)."""
    from .io.ang import read_header  # noqa: PLC0415

    h = read_header(src)
    n_odd, n_even, n_rows = (int(h.fields[k]) for k in ("NCOLS_ODD", "NCOLS_EVEN", "NROWS"))
    dx = float(h.fields["XSTEP"])
    dy = float(h.fields["YSTEP"])
    hexg = h.is_hex
    x0r, y0r, x1r, y1r = roi
    x0r, x1r = sorted((x0r, x1r))
    y0r, y1r = sorted((y0r, y1r))
    with open(src, "r", encoding="latin-1") as fh:
        header = []
        line = fh.readline()
        while line.startswith("#"):
            header.append(line)
            line = fh.readline()
        first = line.split()
        xs, ys = float(first[3]), float(first[4])
        r0 = max(0, math.ceil((y0r - ys) / dy - 1e-6))
        if hexg:
            r0 -= r0 % 2
        r1 = min(n_rows - 1, math.floor((y1r - ys) / dy + 1e-6))
        c0 = max(0, math.ceil((x0r - xs) / dx - 1e-6))
        c1 = min((min(n_odd, n_even) if hexg else n_odd) - 1, math.floor((x1r - xs) / dx + 1e-6))
        if r1 < r0 or c1 < c0:
            raise ValueError(f"ROI {roi} contains no measurement rows / columns")
        out_rows: list[str] = []
        r = 0
        pending = [line]
        while r <= r1:
            n = (n_odd if r % 2 == 0 else n_even) if hexg else n_odd
            row = pending + [fh.readline() for _ in range(n - len(pending))]
            pending = []
            if r >= r0:
                out_rows.extend(row[c0:c1 + 1])
            r += 1
    nc, nr = c1 - c0 + 1, r1 - r0 + 1
    hdr = "".join(header)
    for k, v in (("NCOLS_ODD", nc), ("NCOLS_EVEN", nc if hexg else nc), ("NROWS", nr)):
        hdr = re.sub(rf"(#\s*{k}:\s*)\d+", rf"\g<1>{v}", hdr)
    dst.parent.mkdir(parents=True, exist_ok=True)
    with open(dst, "w", encoding="latin-1", newline="") as fh:
        fh.write(hdr)
        fh.writelines(out_rows)
    return {"rows": [r0, r1 + 1], "cols": [c0, c1 + 1], "n_points": len(out_rows), "n_rows": nr, "n_cols": nc,
            "x_um": [xs + c0 * dx, xs + c1 * dx], "y_um": [ys + r0 * dy, ys + r1 * dy], "grid": "hex" if hexg else "square"}


def sample_prefixed(sample_id: str | None, name: str) -> str:
    """Export names start with the sample ID (phase 6.6), without repeating it (JU02_C_Area3 stays)."""
    if not sample_id or name.startswith(sample_id):
        return name
    return f"{sample_id}_{name}"


@op("ebsd.crop", CropParams, uses_backend=False)
def _ebsd_crop(ctx: OpContext) -> None:
    """Crop a map to an ROI: writes maps/<new_map_id>.ang in the project (the .ang rows inside the ROI, original
    coordinates, hex row parity kept) and a sample sheet for the new map copied from the parent (same build
    direction, input state, 4PB geometry). Load the new map like any other map; both backends read the same file."""
    p = CropParams.model_validate(ctx.params)
    if not re.fullmatch(r"[A-Za-z0-9_.-]+", p.new_map_id):
        raise ValueError("new_map_id: letters, digits, _ . - only")
    if p.roi is None and p.roi_id is None:
        raise ValueError("give roi (x0, y0, x1, y1 in um) or roi_id")
    roi = p.roi or roi_box(find(ctx.project, p.roi_id))
    parent = ctx.project.sample(p.map_id)
    if ctx.project.file(p.new_map_id) is not None:
        raise FileExistsError(f"map {p.new_map_id} already exists")
    src = Path(parent.map_file)
    ctx.add_input(src)
    dst = ctx.project.root / "maps" / f"{p.new_map_id}.ang"
    info = crop_ang(src, dst, roi)
    sheet = parent.model_copy(update={"map_id": p.new_map_id, "map_file": str(dst),
                                      "notes": (parent.notes + "\n" if parent.notes else "")
                                      + f"crop of {p.map_id}: x {info['x_um']}, y {info['y_um']} um"})
    ctx.project.set_sheet(sheet)             # linked file of the same sample, map sheet copied from the parent
    ctx.params.update(roi=list(roi))
    ctx.metrics.update(n_points=info["n_points"])
    ctx.output("crop", "json", {**info, "parent": p.map_id, "map_file": dst.relative_to(ctx.project.root).as_posix(),
                                "ang_hash": bytes_hash(dst),
                                "sample": {**sheet.model_dump(mode="json"), "map_file": f"maps/{p.new_map_id}.ang"}})


# ---- export --------------------------------------------------------------------------------------------
class ExportParams(BaseModel):
    map_id: str
    layer: LayerParams = Field(default_factory=LayerParams)
    overlays: list[OverlayName] = Field(default_factory=list)
    annotations: bool = True                  # draw the map's annotations (texts only in width mode)
    roi_outlines: bool = False                # draw ROI outlines too
    roi: tuple[float, float, float, float] | None = None     # x0, y0, x1, y1 (um)
    roi_id: str | None = None                 # or an ROI annotation (id or name)
    # native / scale: square pixels, true aspect (hex maps: nearest cell, fix 6.8.3 item 4); raw: 1 px per point of
    # the file grid, distorted on hex maps (rows 0.866 x step apart drawn 1 px apart)
    mode: Literal["native", "scale", "width", "raw"] = "native"
    scale: Literal[2, 4, 8] = 2               # mode 'scale': pixels per measurement (nearest neighbour)
    width_mm: float = 120.0                   # mode 'width'
    dpi: int = 600                            # mode 'width'
    format: Literal["png", "tiff", "svg", "pdf"] = "png"
    scale_bar: bool = True                    # width mode
    title: bool = False                       # width mode
    colorbar: bool = True                     # width mode (value maps)
    legend: bool = True                       # width mode (phases, overlays, IDs)
    line_px: float | None = None              # pixel-exact: overlay line width in pixels (default max(1, scale/2))
    background: Literal["white", "black", "transparent"] = "white"
    name: str = ""                            # file name stem (default <map>_<kind>)
    legends: list[LegendItem] | None = None   # GUI: legends where the viewer shows them (replaces scale_bar /
                                              # colorbar / legend / title of the backend figure)
    overlay_style: dict[str, OverlayStyle] = Field(default_factory=dict)   # per overlay class (viewer settings)
    # phase 6.7 fix 2 (report 1915): cut the half cell at the left / right border of a hex map (the short rows leave a
    # saw-tooth); no effect on square maps. False here keeps earlier exports reproducible ('Export again'); the GUI
    # and MCP export_map turn it on by default for hex maps.
    crop_hex_edges: bool = False
    # fix 6.8.3 item 6: SVG (mode 'width') is real vector graphics (svg_vector.py); estimate_only = only the expected
    # file size (output 'estimate', nothing exported; the Export dialog asks it before an SVG export)
    estimate_only: bool = False


BACKGROUNDS = {"white": (255, 255, 255, 255), "black": (0, 0, 0, 255), "transparent": (0, 0, 0, 0)}


@op("export.map", ExportParams, uses_backend=True)
def _export_map(ctx: OpContext) -> None:
    """Export a map layer with overlays and annotations: pixel-exact (native = one pixel per measurement, or 2x /
    4x / 8x nearest neighbour; PNG / TIFF) or as a figure of a given width in mm at a DPI (PNG / TIFF / SVG / PDF,
    drawn by the active backend). Optional ROI. Writes the file and a JSON sidecar with every parameter."""
    p = ExportParams.model_validate(ctx.params)
    style = load_settings().figure
    sheet = ctx.project.sample(p.map_id)
    from .sample import export_stem  # noqa: PLC0415

    # default name: <sample>_<display name or map ID>_<kind> (display name: fix 6.8.2 item 7)
    stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", p.name or sample_prefixed(
        ctx.step.sample_id, f"{export_stem(ctx.project.file(p.map_id), p.map_id)}_{p.layer.kind}"))
    roi = tuple(p.roi) if p.roi else (roi_box(find(ctx.project, p.roi_id)) if p.roi_id else None)
    if p.mode != "width" and p.format in ("svg", "pdf"):
        raise ValueError("SVG / PDF are figures: use mode 'width' (pixel-exact exports are PNG or TIFF)")
    spec, handle, meta, src = layer_spec(ctx, p.map_id, p.layer)
    L = layout_for(ctx.project, p.map_id, src)
    from .raster import crop_region, hex_crop_x, trim_jagged  # noqa: PLC0415

    crop = bool(p.crop_hex_edges and L.hex)
    user_roi = roi
    roi = crop_region(L, roi, crop)          # the region drawn (legends / scale bar are placed inside it)
    ov = overlay_segments(ctx, p.map_id, list(p.overlays), p.layer.grains, p.layer.recon, style.boundary_line_width,
                          {k: v.model_dump() for k, v in p.overlay_style.items()}) if p.overlays else None
    # a figure without GUI legends (MCP / CLI, scale_bar=True) gets the SAME scale bar as the GUI: drawn by
    # legends.scale_bar_image in the style of Settings > Scale bar, for both backends (fix 6.7.2, report 1925_idea)
    gui_legends = p.legends is not None
    if not gui_legends and p.mode == "width" and p.scale_bar:
        from .legends import default_item  # noqa: PLC0415

        p.legends = [default_item("scale_bar")]          # not written back to the params: the sidecar says it
    legend_info = _legend_info(ctx, p, spec, meta, handle) if p.legends else {}
    items = [a for a in load_annotations(ctx.project, p.map_id) if a.type != "crack"] if p.annotations else []
    x0, x1, y0, y1 = L.extent
    view_w = (abs(roi[2] - roi[0]) if roi else x1 - x0)
    from .legends import in_region  # noqa: PLC0415

    legend_items = in_region(p.legends, (x0, x1, y0, y1), roi) if p.legends else None   # map-anchored -> region
    if p.legends:
        # legend sizes in points (fix 6.8.2): pixel exports = the whole map printed at Settings > figure width (as the
        # viewer); width mode = true points of the exported figure (region printed width_mm wide)
        from .legends import pt_um_for  # noqa: PLC0415

        legend_info["pt_um"] = (view_w / (72.0 * p.width_mm / 25.4) if p.mode == "width" else pt_um_for(x1 - x0))
    prims = to_primitives(items, view_w, include_roi=p.roi_outlines)
    # the resolved steps (recorded in the params, so replay draws exactly the same data)
    lay = p.layer.model_dump(mode="json")
    lay["recon" if p.layer.kind in RECON_KINDS else "source"] = src
    if ov:
        lay.update({k: v for k, v in ov["used"].items() if k in ("grains", "recon")})
    if p.layer.kind in ("kam", "grod", "gos", "gnd") and ctx.params.get("values"):
        lay["values"] = ctx.params.pop("values")
    side: dict[str, Any] = {
        "map_id": p.map_id, "map_file": sheet.map_file, "map_fingerprint": file_fingerprint(sheet.map_file),
        "indexing": _indexing(ctx.project, p.map_id),
        "input_state": sheet.input_state, "build_direction": sheet.build_direction.model_dump(mode="json") if sheet.build_direction else None,
        "layer": {**lay, "title": spec.title, "colorbar_label": spec.colorbar_label,
                  "ipf_keys": meta.get("keys")},
        "source_steps": {"map": src, **({k: v for k, v in ov["used"].items()} if ov else {})},
        "overlays": list(p.overlays), "boundary_length_um": ov["lengths"] if ov else {},
        "annotations": [a.model_dump(mode="json") for a in items],
        "roi_um": list(user_roi) if user_roi else None, "grid": "hex" if L.hex else "square",
        "crop_hex_edges": crop, "cropped_extent_um": list(roi) if crop and roi else None,
        "hex_crop_x_um": list(hex_crop_x(L)) if crop else None,
        "step_um": [L.dx, L.dy], "mode": p.mode, "format": p.format,
        "backend": ctx.backend.name, "versions": ctx.step.versions, "app_version": __version__,
        "recipe_step": ctx.step.id, "figure_style": style.model_dump(mode="json"),
        "scale_bars": [it.model_dump(mode="json") for it in p.legends or [] if it.kind == "scale_bar"],
        "legend_pt_um": legend_info.get("pt_um"), "legend_axes": legend_info.get("axes"), "warnings": list(meta.get("warnings", []))}
    ext = {"png": ".png", "tiff": ".tif", "svg": ".svg", "pdf": ".pdf"}[p.format]
    out = ctx.out_dir / f"{stem}{ext}"
    out.parent.mkdir(parents=True, exist_ok=True)
    if p.mode in ("native", "scale", "raw"):
        k = 1 if p.mode in ("native", "raw") else int(p.scale)
        # hex maps (fix 6.8.3 item 4, report 1407): square pixels of dx / k at every scale, each pixel the nearest
        # measurement (regular hexagonal cells), so native and 2x keep the true aspect like 4x / 8x; rows are
        # resampled to the column scale. 'raw' keeps the file grid (1 px per point, rows dy = 0.866 dx apart: squashed)
        hexagons = L.hex and p.mode != "raw"
        g = hexagon_grid(L, k, user_roi) if hexagons else exact_grid(L, k, user_roi)
        if L.hex and p.mode == "raw":
            side["warnings"].append(f"raw grid: 1 pixel per measurement point; the rows of the hex grid are "
                                    f"{L.dy:.4g} um apart but drawn as tall as the {L.dx:.4g} um columns, so the "
                                    f"picture is {L.dx / L.dy:.3f}x too short (distorted). Use 'native' for the true "
                                    "aspect.")
        if crop:                             # whole measurements / hexagons: cut the columns not filled in every row
            g, cut_l, cut_r = trim_jagged(L, g, hexagons)
            side["hex_edge_cut_px"] = [cut_l, cut_r]
            side["cropped_extent_um"] = [g.x0, g.y0, g.x0 + g.W * g.px, g.y0 + g.H * g.py]
        colors, cinfo = ctx.backend.measurement_colors(spec)
        colors = apply_not_indexed(colors, spec)            # not-indexed colour of the map (fix 6.8.1 item 5)
        if hexagons and k >= HEXAGON_MIN_SCALE:   # regular hexagonal cells, rasterised by the backend that coloured them
            img = ctx.backend.cell_image(L.xs, L.ys, colors, g, BACKGROUNDS[p.background])
        elif hexagons:                       # 1x / 2x: a cell is 1-2 px, nearest measurement (raster.py, D15)
            img = colour_image(L, g, colors, BACKGROUNDS[p.background], hexagons=True)
        else:
            img = colour_image(L, g, colors, BACKGROUNDS[p.background])
        line_px = p.line_px if p.line_px is not None else max(1.0, k / 2)
        if ov:
            for seg, rgb, w in ov["parts"]:
                a, b = g.to_px(seg["x1"], seg["y1"])
                c, d = g.to_px(seg["x2"], seg["y2"])
                rasterize_segments(img, a, b, c, d, rgb, line_px * w / style.boundary_line_width)
        skipped = rasterize_primitives(img, g, prims, line_px)
        if skipped:
            side["warnings"].append(f"texts not drawn in pixel-exact exports (use mode 'width'): {skipped}")
        if p.legends:
            from .legends import compose_array  # noqa: PLC0415

            legend_info.setdefault("colorbar", cinfo.get("colorbar"))
            legend_info.setdefault("clim", cinfo.get("clim"))
            img = compose_array(img, in_region(p.legends, (x0, x1, y0, y1), (g.x0, g.y0, g.x0 + g.W * g.px,
                                                                              g.y0 + g.H * g.py)), g.px, legend_info)
        side.update(scale=k, image_px=[g.W, g.H], pixel_size_um=[g.px, g.py], origin_um=[g.x0, g.y0],
                    physical_size_um=[g.W * g.px, g.H * g.py], line_px=line_px, background=p.background,
                    cells=("regular hexagons (backend cell_image)" if hexagons and k >= HEXAGON_MIN_SCALE else
                           "nearest measurement on square pixels (true aspect)" if hexagons else
                           "raw grid: brick, 1 measurement = 1 x 1 pixel, odd rows shifted (distorted)" if L.hex
                           else "square"),
                    colour={"cmap": cinfo.get("cmap"), "clim": cinfo.get("clim")},
                    legends=[it.model_dump() for it in p.legends or []],
                    notes=g.notes + ["colours per measurement from the backend; pixel layout and lines from "
                                     "ti64app.raster"] +
                          (["hexagonal cells rasterised by the backend"] if hexagons and
                           k >= HEXAGON_MIN_SCALE else []) +

                          ([] if p.legends else ["no scale bar or texts: see pixel_size_um"]))
        write_raster(out, img, (g.px, g.py), json.dumps({"ti64app": side["recipe_step"], "map_id": p.map_id,
                                                         "layer": p.layer.kind, "pixel_size_um": [g.px, g.py]}),
                     transparent=p.background == "transparent")
        ctx.output("export", p.format, out, stem)
    elif p.format == "svg":                  # vector: cells, boundaries, annotations, legends (fix 6.8.3 item 6)
        from . import svg_vector  # noqa: PLC0415

        colors, cinfo = ctx.backend.measurement_colors(spec)
        colors = apply_not_indexed(colors, spec)
        reg = roi or (x0, y0, x1, y1)
        n_seg = int(sum(len(sg["x1"]) for sg, _c, _w in ov["parts"])) if ov else 0
        if p.estimate_only:
            est = svg_vector.estimate(svg_vector.Cells(L), colors, reg, n_seg)
            est["warn"] = est["bytes"] > svg_vector.SVG_WARN_BYTES
            ctx.output("estimate", "json", est, stem)
            return
        if p.legends:
            legend_info.setdefault("colorbar", cinfo.get("colorbar"))
            legend_info.setdefault("clim", cinfo.get("clim"))
        bg = BACKGROUNDS[p.background]
        stats = svg_vector.write_svg(out, L, colors, reg, p.width_mm, background=bg if bg[3] else None,
                                     overlay_parts=ov["parts"] if ov else None, prims=prims,
                                     legend_items=legend_items, legend_info=legend_info)
        side.update(width_mm=p.width_mm, vector=stats, colour={"cmap": cinfo.get("cmap"), "clim": cinfo.get("clim")},
                    legends=[it.model_dump() for it in p.legends or []],
                    notes=["vector SVG: every measurement its hexagon / square in the backend's colour, neighbours "
                           "of exactly the same colour merged into polygons, boundaries as lines, legends as "
                           "shapes and text (the IPF key's colour field is embedded as an image); geometry from "
                           "ti64app.svg_vector"])
        ctx.output("export", p.format, out, stem)
    else:
        spec.exact = True
        spec.width_cm = p.width_mm / 10.0

        spec.dpi = int(p.dpi)
        spec.scale_bar = False                # drawn by legends.scale_bar_image (both backends the same)
        if not p.title or gui_legends:
            spec.title = ""
        if not p.colorbar or gui_legends:
            spec.colorbar_label = ""
        elif spec.values is not None and not spec.colorbar_label:
            spec.colorbar_label = " "
        if ov:
            spec.seg, spec.seg_rgb = ov["seg"], ov["rgb"]
            spec.seg_widths = ov["widths"] if np.unique(ov["widths"]).size > 1 else None
            spec.legend = spec.legend + ov["legend"]
        if not p.legend or gui_legends:
            spec.legend = []
        spec.prims = prims
        if roi:
            spec.xlim, spec.ylim = (roi[0], roi[2]), (roi[1], roi[3])
        ctx.backend.render(handle(), spec, out)
        if p.legends:
            _legends_on_figure(out, legend_items, p, roi or (x0, y0, x1, y1), legend_info, ctx, spec)
        side.update(width_mm=p.width_mm, dpi=p.dpi, expected_width_px=round(p.width_mm / 25.4 * p.dpi)
                    if p.format in ("png", "tiff") else None, scale_bar=p.scale_bar, title=p.title,
                    colorbar=p.colorbar, legend=p.legend, notes=[f"figure drawn by the {ctx.backend.name} renderer"])
        if p.format in ("png", "tiff"):
            from PIL import Image  # noqa: PLC0415

            with Image.open(out) as im:
                side["image_px"] = list(im.size)
        ctx.output("export", p.format, out, stem)
    side["file"] = out.name
    ctx.params.update(roi=list(user_roi) if user_roi else None, roi_id=None if user_roi else p.roi_id, layer=lay)
    for k in ("source", "grains", "recon"):              # set on ctx.params by figure_spec / overlay_segments
        ctx.params.pop(k, None)
    ctx.metrics.update(n_overlay_segments=int(len(ov["rgb"])) if ov else 0)
    ctx.output("sidecar", "json", side, stem)


def axis_labels(project, map_id: str) -> list[str]:
    """Labels of the map's x / y / z axes (map sheet, fix 6.7.1 item 9; default x y z) for the scale bar with axes."""
    from .sample import MapAxes  # noqa: PLC0415

    m = project.file(map_id)
    ax = (m.axes if m is not None and m.axes is not None else MapAxes())
    return [ax.x_label, ax.y_label, ax.z_label]


def _legend_info(ctx: OpContext, p: ExportParams, spec, meta: dict, handle) -> dict:
    """What the legend items show: colour bar (value maps) or swatches (phase / ID maps), IPF key PNGs drawn by
    the backend into the step folder."""
    info: dict = {"colorbar_label": spec.colorbar_label, "legend": list(spec.legend),
                  "axes": axis_labels(ctx.project, p.map_id)}       # scale bar 'MTEX with axes' (fix 6.7.2)
    if spec.values is not None:
        _, cinfo = ctx.backend.measurement_colors(spec)
        info.update(colorbar=cinfo.get("colorbar"), clim=cinfo.get("clim"))
    if any(it.kind == "ipf_key" for it in p.legends or []) and meta.get("keys"):
        from .ops_ebsd import _ipf_vector  # noqa: PLC0415

        sheet = ctx.project.sample(p.map_id)
        pngs = []
        for ph, k in meta["keys"].items():
            vec = tuple(k.get("vector") or _ipf_vector(sheet, k["direction"], None))
            f = ctx.out_dir / f"ipf_key_{'beta' if 'beta' in ph else 'alpha'}.png"
            f.parent.mkdir(parents=True, exist_ok=True)
            h = handle() if p.layer.kind not in RECON_KINDS else ctx.use(meta.get("source") or
                                                                         ctx.project.recipe().step(meta["recon"]).params["source"])
            ctx.backend.render_key(h, ph, k["key"], vec, f, 300)
            pngs.append(f)
        info["ipf_key_pngs"] = pngs
    return info


def _legends_on_figure(out: Path, items, p: ExportParams, view: tuple, info: dict, ctx: OpContext, spec) -> None:
    """Put the legend items on a backend figure (bare map exactly width_mm wide)."""
    from . import legends as lg  # noqa: PLC0415

    x0, y0, x1, y1 = view
    view_w = abs(x1 - x0)
    ext = out.suffix.lower()
    if ext in (".png", ".tif", ".tiff"):
        from PIL import Image  # noqa: PLC0415

        with Image.open(out) as im:
            dpi = im.info.get("dpi")
            new = lg.compose(im.copy(), items, view_w / im.width, info)
        kw = {"dpi": dpi} if dpi else {}
        if ext == ".png":
            new.save(out, "PNG", **kw)
        else:
            new.save(out, "TIFF", compression="tiff_deflate", **kw)
    elif ext == ".svg":
        import re as _re  # noqa: PLC0415

        m = _re.search(r'viewBox="[-\d.eE]+ [-\d.eE]+ ([-\d.eE]+) ', out.read_text(encoding="utf-8")[:4000])
        units = float(m.group(1)) if m else 1.0
        lg.compose_svg(out, items, view_w / units, info)
    elif ext == ".pdf":
        width_pt = p.width_mm / 25.4 * 72
        lg.compose_pdf(out, items, view_w / width_pt, info)


def export_files(project, step) -> tuple[Path, Path]:
    """(exported file, sidecar) of an export.map step."""
    return project.root / step.outputs["export"].path, project.root / step.outputs["sidecar"].path


def svg_estimate(project, params: dict, backend: str | None = None) -> dict:
    """Expected size of a vector SVG export with these export.map parameters (fix 6.8.3 item 6): {bytes, cells,
    colours, lone_cells, merged_edges, overlay_segments, warn (above svg_vector.SVG_WARN_BYTES)}. Nothing is exported
    or logged."""
    import shutil  # noqa: PLC0415
    import uuid  # noqa: PLC0415

    from . import service  # noqa: PLC0415

    sid = "e" + uuid.uuid4().hex[:7]
    out = project.cache_dir / "svg_estimate" / sid
    prm = {**params, "format": "svg", "mode": "width", "estimate_only": True}
    try:
        step = service.run(project, "export.map", prm, backend, record=False, step_id=sid, out_dir=out)
        return json.loads((project.root / step.outputs["estimate"].path).read_text(encoding="utf-8"))
    finally:
        shutil.rmtree(out, ignore_errors=True)
