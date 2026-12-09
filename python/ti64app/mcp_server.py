"""MCP server: tools are thin wrappers over the service layer (the same functions the GUI calls).

Run:  ti64 mcp   (or python -m ti64app.mcp_server; stdio transport)
Projects live in projects/<name>/; every tool that changes something is a recipe step in recipe.json.
Every service operation (service.OPS) has a dedicated tool (TOOL_FOR_OP, checked by the tests); run_operation runs
any operation by name with its pydantic params. Resources (ti64://...) expose settings, backends, the operation
catalog, and per project its summary, recipe, steps and sample sheets.
Units: um, deg, MPa; 4PB geometry in mm, load in N. Map frame x right, y down (EDAX setting 2).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver import Image, MCPServer
from mcp.types import TextContent
from pydantic import BaseModel, create_model

from . import __version__, service
from .annotations import Annotation
from .backends import backend_status, get_backend
from .backends.base import CleanupParams, ReconParams
from .layers import LayerParams
from .modules.stitching import StitchParams
from .ops_export import ExportParams
from .ops_grainsize import GrainSizeParams
from .project import Project, list_projects, projects_dir
from .sample import (BuildDirection, FourPointBending, MapPosition, SampleSheet, map_id_from_file,
                     suggest_input_state)
from .settings import FigureStyle, load_settings, save_preferences
from .viewstate import LegendPatch, MapColoursPatch

Backend = Literal["pymtex", "matlab"]

server = MCPServer(
    name="ti64app",
    version=__version__,
    instructions=(
        "EBSD/BSE analysis of EBM Ti-6Al-4V (alpha + retained beta) with two interchangeable backends "
        "(pymtex = MTEX for Python, default; matlab = MATLAB + MTEX 7.2). Work inside a project (create_project / "
        "projects). Link a map with link_map (map file + input state raw / OIM-cleaned are enough to load "
        "it); change single sheet fields with set_map_sheet / set_sample_sheet. The build direction, the specimen and any 4PB geometry must come from the user, never guessed; they are "
        "only needed by the steps that use them (IPF along the build direction, prior-beta length / width along BD, "
        "4PB), which say so when they are missing. Typical chain: link_map -> load_map -> cleanup_map -> calc_grains -> reconstruct_beta -> "
        "grain_size -> export_map. Every analysis action is a recipe step (resource ti64://projects/{project}/recipe), "
        "undoable and replayable; exports are not recipe steps but go to an export log (export_log, export_again). compare_backends runs one step on both backends and shows numbers + both figures. "
        "Map frame: x right, y down (EDAX setting 2); build-direction angle from +x toward +y. Units: um, deg, MPa; "
        "4PB geometry in mm, load in N. Long steps on full maps take 10 s - 3 min."),
)


# ---- helpers ------------------------------------------------------------------------------------
def _project(name: str, create: bool = False) -> Project:
    if create:
        return Project.open_or_create(name)
    root = projects_dir() / name
    if not (root / "project.json").is_file():
        raise ValueError(f"no project {name!r}; existing: {list_projects()} (create_project makes one)")
    return Project.open(root)


def _step_summary(step) -> dict[str, Any]:
    out = {"step_id": step.id, "op": step.op, "backend": step.backend, "versions": step.versions,
           "metrics": step.metrics, "outputs": {k: v.path for k, v in step.outputs.items()}}
    if step.metrics.get("superseded"):          # single result applied again (fix 6.8.3 item 1)
        out["note"] = (f"replaced {int(step.metrics['superseded'])} earlier result(s) of the same kind on this map "
                       f"(restorable from History > Deleted steps / undo); {int(step.metrics.get('made_stale', 0))} "
                       "later step(s) that used it are now stale")
    return out


def _view_summary(p: Project, step) -> dict[str, Any]:
    """A drawn figure: display, not a recipe step (fix 6.8.1 item 3). Shown on the app's Results tab ('by Claude')."""
    return {"recorded": False, "view_id": step.id, "op": step.op, "backend": step.backend,
            "png": _path(p, step, "figure"),
            "note": "figure (view), not a recipe step: shown on the Results tab of the EBSD tab; not in History"}


def _json_out(p: Project, step, name: str) -> Any:
    return json.loads((p.root / step.outputs[name].path).read_text(encoding="utf-8"))


def _path(p: Project, step, name: str) -> str:
    return str(p.root / step.outputs[name].path)


def _clean(d: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in d.items() if v is not None}


def _set(model: type[BaseModel], v: Any) -> dict[str, Any]:
    """Fields the caller set, from a typed input (MCP) or a plain dict (Python callers), validated by `model`."""
    if v is None:
        return {}
    m = v if isinstance(v, BaseModel) else model.model_validate(v)
    return m.model_dump(mode="json", exclude_unset=True)


def _options(model: type[BaseModel], name: str, exclude: set[str], doc: str) -> type[BaseModel]:
    """Same fields, types and defaults as `model` minus `exclude` (typed tool inputs without duplicating models).
    Only the fields the caller sets are passed on (model_dump(exclude_unset=True))."""
    fields = {k: (f.annotation, f) for k, f in model.model_fields.items() if k not in exclude}
    return create_model(name, __doc__=doc, **fields)


def _partial(model: type[BaseModel], name: str, doc: str) -> type[BaseModel]:
    """All fields of `model` optional (None = keep the preset / current value)."""
    fields = {k: (f.annotation | None, None) for k, f in model.model_fields.items()}
    return create_model(name, __doc__=doc, **fields)


def _clean_options() -> type[BaseModel]:
    """Parameters of the single cleanup operations (base.CLEAN_OPS; field names are unique across operations), all
    optional: only those of the chosen operation are used, missing ones take their defaults."""
    from .backends.base import CLEAN_OPS  # noqa: PLC0415

    fields = {k: (f.annotation | None, None) for m in CLEAN_OPS.values() for k, f in m.model_fields.items()}
    return create_model("CleanStepOptions", __doc__="Parameters of the cleanup operation (deg, px, CI 0-1); only the "
                        "chosen operation's fields are used, the rest are ignored.", **fields)


CleanStepOptions = _clean_options()
CleanupOverrides = _partial(CleanupParams, "CleanupOverrides",
                            "Cleanup fields to change from the input-state preset (deg, px, CI 0-1).")
GrainSizeOptions = _options(GrainSizeParams, "GrainSizeOptions", {"map_id"},
                            "Grain-size parameters (um, deg, px); defaults as listed.")
# legends / overlay styles are not export options: export_map takes them from the view (set_view changes them)
ExportOptions = _options(ExportParams, "ExportOptions",
                         {"map_id", "layer", "overlays", "mode", "scale", "width_mm", "dpi", "format", "roi", "roi_id",
                          "legends", "overlay_style"},
                         "Further export options: annotations, roi_outlines, scale_bar / title / colorbar / legend "
                         "(only without a view layout), line_px, background, name, crop_hex_edges (cut the half cell "
                         "at the left / right border of hex maps).")
FigurePatch = _partial(FigureStyle, "FigurePatch", "Figure settings to change (None = keep).")
StitchOptions = _options(StitchParams, "StitchOptions",
                         {"folder", "files", "detector", "se_layout", "info_strip", "blend", "exclude", "nudge",
                          "use_stage"},
                         "Further stitching options: strip_px, manual_layout, locked, refine_radius, seam, blend_band_px, "
                         "stage_map, search_um, min_overlap_px, "
                         "min_score, se_min_score, se_search_px, max_residual_px, rotation_check, normalize, "
                         "single_column_tol_px, tiff_tile, pyramid_min_px, preview_max_px, band_px.")

# every service operation and the tool that runs it (tests check that this covers service.OPS)
TOOL_FOR_OP = {
    "sample.set": "link_map", "ebsd.load": "load_map", "up2.header": "read_up2_header",
    "bse.load": "load_bse", "ebsd.cleanup": "cleanup_map", "ebsd.clean": "clean_map_step", "grains.calc": "calc_grains",
    "map.compute": "compute_map", "figure": "make_figure", "compare.oim": "compare_with_oim",
    "recon.run": "reconstruct_beta", "recon.figure": "recon_figure", "recon.sweep": "recon_sweep",
    "recon.or_check": "check_or_refinement",
    "grainsize.run": "grain_size", "grainsize.figure": "grain_size_figure",
    "grainsize.compare_oim": "compare_oim_grain_size", "annotations.set": "set_annotations",
    "ebsd.crop": "crop_map", "export.map": "export_map", "compare.backends": "compare_backends",
    "sem.stitch": "stitch", "sem.export": "export_stitch", "texture.run": "texture",
    "texture.export_odf": "export_odf", "elastic.run": "elastic_properties",
    "ebsd.scratch_repair": "scratch_repair",
}


# ---- backends / settings ---------------------------------------------------------------------
@server.tool()
def list_backends() -> dict[str, str]:
    """Analysis backends and whether they can run here ('available' or the reason they cannot)."""
    return {k: (v or "available") for k, v in backend_status().items()}


@server.tool()
def get_settings() -> dict[str, Any]:
    """Current user settings: default backend and shared figure style (machine paths not shown)."""
    return load_settings().model_dump(mode="json", include={"backend", "figure"})


@server.tool()
def set_figure_settings(figure: FigurePatch) -> dict[str, Any]:  # type: ignore[valid-type]
    """Change the Settings figure defaults used by both renderers (Settings dialog > figures; the user's preferences,
    all projects): ipf {phase: {key ipfHKLKey|ipfTSLKey|ipfHSVKey|ipfSpotKey, direction X|Y|Z|build|custom,
    custom_vector, key_in_figure}} = default IPF keys of new views, not_indexed_color (white | black | grey |
    transparent | #rrggbb), scale_bar (true / false = default scale bar on new views or none), scale_bar_style
    {style app|mtex|mtex_axes, length_um, corner, size, opacity}, scale_bar_axes, untransformed_color,
    filled_noise, colormap_scalar (parula), colormap_kam (turbo), boundary_line_width (1.0 pt), boundary_color (k),
    width_cm (12), dpi (600). Changes no analysis; maps already open keep their own view settings (set_view)."""
    s = load_settings()
    s.figure = FigureStyle.model_validate({**s.figure.model_dump(), **_set(FigurePatch, figure)})
    save_preferences(s)
    return s.model_dump(mode="json", include={"figure"})


@server.tool()
def set_backend(backend: Backend, project: str | None = None) -> dict[str, Any]:
    """Set the default backend; with `project`, also switch that project for new steps (existing steps keep their
    backend and stay current)."""
    reason = get_backend(backend).unavailable_reason()
    if reason:
        return {"ok": False, "error": f"{backend} unavailable: {reason}"}
    s = load_settings()
    s.backend = backend
    save_preferences(s)
    out: dict[str, Any] = {"ok": True, "default_backend": backend}
    if project:
        out["stale_steps"] = service.switch_backend(_project(project), backend)
    return out


@server.tool()
def list_operations() -> dict[str, dict]:
    """Every service operation: description, whether it uses a backend, JSON schema of its params, MCP tool."""
    return {n: {**c, "tool": TOOL_FOR_OP.get(n)} for n, c in service.ops_catalog().items()}


@server.tool()
def run_operation(project: str, op: str, params: dict[str, Any], backend: Backend | None = None) -> dict[str, Any]:
    """Run any service operation by name (see list_operations for names and param schemas); recorded like the
    dedicated tools. Prefer the dedicated tool when there is one."""
    p = _project(project, create=op == "sample.set")
    step = service.run(p, op, params, backend=backend)
    return {**_step_summary(step), "files": {k: str(p.root / r.path) for k, r in step.outputs.items()}}


# ---- projects / sample sheets ---------------------------------------------------------------
@server.tool()
def projects() -> list[str]:
    """Names of existing projects."""
    return list_projects()


@server.tool()
def create_project(name: str, backend: Backend | None = None) -> dict[str, Any]:
    """Create projects/<name>/ (backend defaults to the Settings backend)."""
    p = Project.create(name, backend=backend or load_settings().backend)
    return p.summary()


@server.tool()
def project_summary(project: str) -> dict[str, Any]:
    """Backend, maps with sample sheets and recipe steps of a project."""
    return _project(project).summary()


@server.tool()
def get_step(project: str, step_id: str) -> dict[str, Any]:
    """One recipe step: params, inputs, outputs (absolute paths), versions, metrics; small JSON outputs inline. A
    figure id (view_id, 'v...') returns the figure with a note that it is a view, not a step."""
    from . import views  # noqa: PLC0415

    p = _project(project)
    try:
        s = p.recipe().step(step_id)
    except KeyError:
        v = views.step(p.root, step_id)
        if v is None:
            raise ValueError(f"{step_id!r} is neither a recipe step nor a figure of project {project!r} (recipe_history "
                             "lists the steps)") from None
        return {"view_id": v.id, "recorded": False, "message": "this is a figure (view), not a recipe step",
                "op": v.op, "params": v.params, "backend": v.backend,
                "files": {k: str(p.root / r.path) for k, r in v.outputs.items()}}
    out = s.model_dump(mode="json")
    out["files"] = {k: str(p.root / r.path) for k, r in s.outputs.items()}
    out["json"] = {k: json.loads((p.root / r.path).read_text(encoding="utf-8")) for k, r in s.outputs.items()
                   if r.kind == "json" and (p.root / r.path).is_file() and (p.root / r.path).stat().st_size < 50_000}
    return out


@server.tool()
def suggest_sample_defaults(map_file: str) -> dict[str, str]:
    """Suggested map_id and input state for a map file (the user must confirm the input state)."""
    return {"map_id": map_id_from_file(map_file), "input_state": suggest_input_state(map_file)}


def _axes(mode, labels, build_axis):
    from .sample import MapAxes  # noqa: PLC0415

    if mode is None and labels is None and build_axis is None:
        return None
    lab = list(labels or ["x", "y", "z"])
    if len(lab) != 3:
        raise ValueError("axis_labels: give three names (horizontal x, vertical y, normal z)")
    return MapAxes(mode=mode or "approximate", x_label=lab[0], y_label=lab[1], z_label=lab[2], build_axis=build_axis)


@server.tool()
def map_directions(project: str, map_id: str) -> dict[str, Any]:
    """Directions that texture (ipf_dirs) and elastic_properties (directions) accept for a map, named by the map
    sheet's axis labels / specimen axes: available ones with their vector in the result frame, unavailable ones with
    what the user has to enter, the defaults, and the frame (axis labels, exact / approximate)."""
    from . import texture as tx  # noqa: PLC0415

    p = _project(project)
    fr = tx.frame_for(p, map_id)
    return {"map_id": map_id, "frame": fr.as_dict(), "defaults": fr.defaults,
            "choices": tx.direction_choices(p, map_id)}


@server.tool()
def link_map(
    project: str,
    map_file: str,
    input_state: Literal["raw", "oim_cleaned"],
    specimen_id: str | None = None,
    build_direction_angle_deg: float | None = None,
    build_direction_vector: list[float] | None = None,
    map_id: str | None = None,
    outer_span_mm: float | None = None,
    inner_span_mm: float | None = None,
    width_mm: float | None = None,
    thickness_mm: float | None = None,
    load_N: float | None = None,
    origin_X_mm: float | None = None,
    origin_Y_mm: float | None = None,
    origin_Z_mm: float | None = None,
    map_x_axis: Literal["+X", "-X", "+Y", "-Y", "+Z", "-Z"] | None = None,
    map_y_axis: Literal["+X", "-X", "+Y", "-Y", "+Z", "-Z"] | None = None,
    notes: str = "",
    phase_map: dict[str, Literal["alpha", "beta", "other"]] | None = None,
    axes_mode: Literal["exact", "approximate"] | None = None,
    axis_labels: list[str] | None = None,
    build_axis: Literal["x", "y", "z"] | None = None,
) -> dict[str, Any]:
    """Link a map file with its full map sheet (creates the project if needed; replaces the sheet). Only map_file and
    input_state are needed to load the map; to change single fields of a linked map use set_map_sheet. The build direction (angle in deg from map +x toward +y, or a 3-vector in map coordinates) and
    the specimen must be given by the user, never guessed; leave them out until known (steps that need them say so). 4PB: give all
    four geometry values (mm) or none; load in N. Position: map origin in the sample frame (mm) and the sample
    axes along map +x / +y. A relative map_file is resolved against the server's working directory.
    Phases are found by crystal symmetry (6/mmm -> 'Ti (alpha)', m-3m -> 'Ti (beta)'), never by name; phase_map
    ({file phase id: 'alpha' | 'beta' | 'other'}) is only needed when the symmetry does not decide (loading then says
    so) and must come from the user.
    Map axes: axes_mode 'exact' (default: BD + position define the specimen frame) or 'approximate':
    axis_labels = names of the map's horizontal (x), vertical (y) and normal (z, beam) axes, e.g. ['L', 'S', 'T'], and
    build_axis = which of them is the build direction. The labels name the directions in texture / elastic results."""
    bend = None
    geo = (outer_span_mm, inner_span_mm, width_mm, thickness_mm)
    if any(v is not None for v in geo):
        if any(v is None for v in geo):
            raise ValueError("4PB geometry: give outer_span_mm, inner_span_mm, width_mm and thickness_mm")
        bend = FourPointBending(outer_span_mm=outer_span_mm, inner_span_mm=inner_span_mm,
                                width_mm=width_mm, thickness_mm=thickness_mm, load_N=load_N)
    pos = None
    if any(v is not None for v in (origin_X_mm, origin_Y_mm, origin_Z_mm, map_x_axis, map_y_axis)):
        pos = MapPosition(**_clean(dict(origin_X_mm=origin_X_mm, origin_Y_mm=origin_Y_mm, origin_Z_mm=origin_Z_mm,
                                        map_x_axis=map_x_axis, map_y_axis=map_y_axis)))
    bd = (BuildDirection(angle_deg=build_direction_angle_deg,
                         vector=tuple(build_direction_vector) if build_direction_vector else None)
          if build_direction_angle_deg is not None or build_direction_vector else None)
    sheet = SampleSheet(map_id=map_id or map_id_from_file(map_file), specimen_id=specimen_id,
                        map_file=map_file, input_state=input_state, build_direction=bd,
                        bending=bend, position=pos, notes=notes, phase_map=phase_map, axes=_axes(
                            axes_mode, axis_labels, build_axis))
    step = service.run(_project(project, create=True), "sample.set", sheet)
    return {**_step_summary(step), "map_id": sheet.map_id, "build_direction_unit": bd.unit_vector if bd else None}


@server.tool()
def get_sample_sheet(project: str, map_id: str) -> dict[str, Any]:
    """The stored sample sheet of a map, plus map info: indexing method label ('Hough' = microscope default,
    'Spherical' = re-indexed in OIM Analysis, null = no label) and the reference frame of its newest load (the
    .ang's CartesianAlignment, the crystal frame the backend used, which OIM axis each app axis is)."""
    import json as _json  # noqa: PLC0415

    from .sample import indexing_label  # noqa: PLC0415

    p = _project(project)
    out = p.sample(map_id).model_dump(mode="json")
    m = p.file(map_id)
    out["indexing"] = indexing_label(m)
    if m.display_name:                                    # fix 6.8.2: the name shown in the app (file unchanged)
        out["display_name"] = m.display_name
    load = service.latest_step(p, ("ebsd.load",), map_id=map_id)
    if load is not None and "frame" in load.outputs:
        out["frame"] = _json.loads((p.root / load.outputs["frame"].path).read_text(encoding="utf-8"))
    return out


@server.tool()
def set_indexing_label(project: str, map_id: str, indexing: Literal["hough", "spherical"] | None) -> dict[str, Any]:
    """Label an EBSD map with how it was indexed: 'hough' (the microscope's default), 'spherical' (re-indexed with
    spherical indexing in OIM Analysis) or null (no label). Metadata only: no result becomes stale."""
    from .sample import indexing_label  # noqa: PLC0415

    m = _project(project).update_file(map_id, indexing=indexing, indexing_asked=True)
    return {"map_id": map_id, "indexing": indexing_label(m)}


# ---- loaders --------------------------------------------------------------------------------
@server.tool()
def load_map(project: str, map_id: str, backend: Backend | None = None) -> dict[str, Any]:
    """Load a map's .ang (EDAX setting 2) with the project backend or `backend`. The map must be linked in the
    project (link_map with map_file + input_state); sample and build direction are not needed to load."""
    p = _project(project)
    step = service.apply(p, "ebsd.load", {"map_id": map_id}, backend=backend)
    return {**_step_summary(step), "meta": _json_out(p, step, "meta"), "frame": _json_out(p, step, "frame"),
            **_follow(p, map_id)}


@server.tool()
def read_up2_header(project: str, file: str) -> dict[str, Any]:
    """Header of an EDAX .up2 pattern file (patterns are not loaded): grid, step, scan points vs patterns in the file
    (hex files with the 'extra patterns' flag hold one padding pattern per short row, skipped by the app), the scan ID
    and the paired .ang with the same '# SCANID' (project files first, then the .up2's folder)."""
    from .modules.up2_pair import paired  # noqa: PLC0415

    p = _project(project)
    step = service.run(p, "up2.header", {"file": file})
    pr = paired(p, file)
    return {**_step_summary(step), "header": _json_out(p, step, "header"),
            "paired_ang": ({"file": str(pr.ang), "map_id": pr.map_id} if pr else None)}


@server.tool()
def up2_overview(project: str, file: str, step: int = 2, channel: Literal["iq", "vbse"] = "iq",
                 flatten: bool = True) -> dict[str, Any]:
    """Overview map of a .up2 pattern file (pattern quality IQ or virtual BSE), computed by streaming the file in
    chunks (every `step`-th scan row / column; 2 = half the file read, ~1 min for 43 GB; 1 = all patterns) and cached
    in the project's cache folder (same cache as the View tab). Returns the PNG path, the grid and value ranges.
    A viewer cache, not a recipe step (like the viewer tiles)."""
    from PIL import Image  # noqa: PLC0415

    from .modules import up2_overview as uo  # noqa: PLC0415

    p = _project(project)
    ov = uo.compute(file, p.cache_dir, step)
    png = uo.cache_path(p.cache_dir, file, step).with_name(
        uo.cache_path(p.cache_dir, file, step).stem + f"_{channel}{'_flat' if flatten else ''}.png")
    Image.fromarray(ov.image(channel, flatten=flatten)).save(png)
    import numpy as np  # noqa: PLC0415

    a = ov.channel(channel)
    return {"png": str(png), "shape_rows_cols": list(a.shape), "pixel_um": list(ov.pixel_um), "step": ov.step,
            "seconds": round(ov.seconds, 1), "channel": uo.CHANNELS[channel],
            "percentiles_1_50_99": [float(v) for v in np.nanpercentile(a, (1, 50, 99))]}


@server.tool()
def load_bse(project: str, image: str, txt: str | None = None) -> dict[str, Any]:
    """Load a JEOL BSE image and its .txt metadata (stage X/Y/Z/tilt/rotation, WD, kV, mag, pixel size)."""
    p = _project(project)
    step = service.run(p, "bse.load", {"image": image, "txt": txt})
    return {**_step_summary(step), "metadata": _json_out(p, step, "meta")}


# ---- EBSD -----------------------------------------------------------------------------------
@server.tool()
def cleanup_map(project: str, map_id: str, overrides: CleanupOverrides | None = None,  # type: ignore[valid-type]
                source: str | None = None, backend: Backend | None = None) -> dict[str, Any]:
    """Cleanup with the preset of the map's input state (raw: CI < 0.1 removed; OIM-cleaned: no CI filter; both:
    EBSD_part2 noise removal at noise_angle_deg 3, indexed grains <= 2 px removed, voids <= 4 px refilled).
    overrides change single preset fields. source = load step (default newest). The loaded map is not changed."""
    p = _project(project)
    ov = _set(CleanupOverrides, overrides)
    step = service.apply(p, "ebsd.cleanup", _clean({"map_id": map_id, "overrides": ov, "source": source}),
                       backend=backend)
    return {**_step_summary(step), "report": _json_out(p, step, "report"), **_follow(p, map_id)}


def _follow(p, map_id: str) -> dict[str, Any]:
    """Fix 6.8.4 item 2: after a step that changed the map, re-run the results that depend on it (reconstruction,
    grains, KAM, grain size, texture, elastic) when Settings 'Update dependent results automatically' is on (default),
    else list them as out of date."""
    from .settings import load_settings  # noqa: PLC0415

    if load_settings().auto_update:
        res = service.update_dependents(p, map_id)
        return {"dependent_results": {"updated": res["updated"], "failed": res["failed"]}} \
            if res["updated"] or res["failed"] else {}
    left = [s.id for s in service.out_of_date(p, map_id)]
    return {"dependent_results": {"out_of_date": left,
                                  "note": "automatic update is off in Settings; apply these steps again"}} \
        if left else {}


@server.tool()
def clean_map_step(project: str, map_id: str,
                   operation: Literal["ci_threshold", "spike_removal", "noise_removal", "void_fill", "grain_dilation",
                                      "grain_ci", "smoothing"],
                   params: CleanStepOptions | None = None, source: str | None = None,  # type: ignore[valid-type]
                   backend: Backend | None = None) -> dict[str, Any]:
    """ONE cleanup operation as its own recipe step, on the current map (the output of the previous load / cleanup
    step of the map, or `source`), so the order is free. Parameters (defaults):
    ci_threshold {ci_threshold 0.1}; spike_removal {spike_angle_deg 5}; noise_removal {noise_angle_deg 3,
    noise_max_indexed_px 2, fill true}; void_fill {max_void_px 4, angle_deg 3}; grain_dilation (OIM style)
    {tolerance_deg 5, min_grain_px 2, multi_row false, single_iteration true}; grain_ci (OIM 'Grain CI
    Standardization': every point of a grain gets the grain's mean or max CI, orientations unchanged; usually after
    grain dilation) {tolerance_deg 5, min_grain_px 2, mode 'mean' | 'max'}; smoothing {hq_alpha 0.5,
    hq_threshold_deg 15}. Applying the same operation again right after itself replaces that step (tuning).
    Report: removed / filled / unfilled points and why; grain dilation: points changed per iteration."""
    from .backends.base import CLEAN_OPS  # noqa: PLC0415

    p = _project(project)
    given = _set(CleanStepOptions, params)
    prm = {k: v for k, v in given.items() if k in CLEAN_OPS[operation].model_fields}
    step = service.apply(p, "ebsd.clean", _clean({"map_id": map_id, "operation": operation, "params": prm,
                                                   "source": source}), backend=backend)
    return {**_step_summary(step), "report": _json_out(p, step, "report"), **_follow(p, map_id)}


@server.tool()
def add_default_cleanup(project: str, map_id: str, backend: Backend | None = None) -> dict[str, Any]:
    """The cleanup preset of the map's input state as separate steps in the default order (raw: CI threshold 0.1,
    noise-grain removal, void fill; OIM-cleaned: noise-grain removal, void fill). One undo entry."""
    p = _project(project)
    steps = service.add_default_cleanup(p, map_id, backend)
    return {"steps": [{**_step_summary(s), "report": _json_out(p, s, "report")} for s in steps]}


@server.tool()
def texture(project: str, map_id: str, phase: Literal["alpha", "beta"] = "alpha",
            region: Literal["map", "roi", "sample"] = "map", roi_id: str | None = None,
            weighting: Literal["pixel", "grain"] = "pixel", halfwidth_deg: float = 5.0,
            poles: list[str] | None = None, ipf_dirs: list[str] | None = None,
            custom_vector: tuple[float, float, float] | None = None,
            plot: Literal["density", "scatter", "both"] = "density", backend: Backend | None = None) -> dict[str, Any]:
    """Texture of alpha or reconstructed prior-beta ('beta') orientations of a map, an ROI or all maps of
    its sample, in the specimen frame (X beam axis, Y thickness, Z width, from the map sheet position; BD from the
    sample sheet): kernel-density ODF (halfwidth deg), max MRD, texture index, grains used (warns when few), pole
    figures (alpha {0001} {10-10} {11-20} {10-11}; beta {100} {110} {111}) and inverse pole figures drawn by the
    backend. weighting: per pixel (area) or one point per grain. ipf_dirs: names from map_directions (the map axes by
    the map sheet's labels, BD, beam axis / thickness / width when the position is entered, 'custom'); default = the
    map's default directions. Unavailable directions are skipped with a note, never an error."""
    p = _project(project)
    step = service.apply(p, "texture.run", _clean({
        "map_id": map_id, "phase": phase, "region": region, "roi_id": roi_id, "weighting": weighting,
        "halfwidth_deg": halfwidth_deg, "poles": poles, "ipf_dirs": ipf_dirs, "custom_vector": custom_vector,
        "plot": plot}), backend=backend)
    return {**_step_summary(step), "summary": _json_out(p, step, "summary"), "pole_figures": _path(p, step, "pf"),
            "inverse_pole_figures": _path(p, step, "ipf")}


@server.tool()
def export_odf(project: str, texture_step: str, file: str | None = None) -> dict[str, Any]:
    """Export the ODF of a texture step in MTEX's text format (loadODF), with a JSON sidecar; logged in the export
    log. file = target path (default: only inside the project's exports folder)."""
    p = _project(project)
    step, e = service.export(p, "texture.export_odf", {"texture": texture_step}, target=file)
    return {"export_id": e.id, "file": e.file or str(p.root / step.outputs["export"].path)}


@server.tool()
def elastic_properties(project: str, map_id: str, region: Literal["map", "roi", "sample"] = "map",
                       roi_id: str | None = None, weighting: Literal["pixel", "grain"] = "pixel",
                       preset_alpha: str | None = None, preset_beta: str | None = None, include_beta: bool = True,
                       directions: list[str] | None = None, custom_vector: tuple[float, float, float] | None = None,
                       bootstrap_runs: int = 200, porosity_pct: float = 0.0,
                       backend: Backend | None = None) -> dict[str, Any]:
    """Young's modulus from texture: single-crystal constants (Settings presets, GPa; list them with
    elastic_presets) rotated into the specimen frame and averaged: Voigt / Reuss / Hill 6x6 matrices, E along the
    directions (names from map_directions, e.g. the user's axis labels L / S / T; default = the map's defaults) with
    +- SD from a bootstrap over grains, Emax / Emin; two figures: the stereographic projection and the 3D sphere
    (style and orientation: set_figure_style). Alpha + retained beta mixed by area fraction (a map without beta:
    alpha only). porosity_pct (0 = dense): homogeneous, random, near-spherical pores reduce the texture-averaged
    stiffness by the Mori-Tanaka estimate = Hashin-Shtrikman upper bound (doi:10.1016/0001-6160(73)90064-3,
    doi:10.1016/0022-5096(63)90060-7); the summary reports the factors and the density used. Only from the user:
    never guess a porosity."""
    p = _project(project)
    step = service.apply(p, "elastic.run", _clean({
        "map_id": map_id, "region": region, "roi_id": roi_id, "weighting": weighting, "preset_alpha": preset_alpha,
        "preset_beta": preset_beta, "include_beta": include_beta, "directions": directions,
        "custom_vector": custom_vector, "bootstrap_runs": bootstrap_runs, "porosity_pct": porosity_pct}),
        backend=backend)
    return {**_step_summary(step), "summary": _json_out(p, step, "summary"),
            "figures": {k: _path(p, step, k) for k in ("projection", "sphere")}}


@server.tool()
def scratch_repair(project: str, map_id: str, polyline: list[tuple[float, float]], width_um: float = 5.0,
                   search_um: float = 5.0, min_parent_um2: float = 50.0, exclude_from_statistics: bool = False,
                   preview: bool = False, profile: bool = False) -> dict[str, Any]:
    """EXPERIMENTAL (pymtex only): repair a scratch on the current map. polyline = the scratch in map coordinates (um,
    x right, y down; e.g. from a drawn line annotation, get_annotations), width_um = full band width. Needs a prior-beta
    reconstruction of the map. Prior-beta grains (>= min_parent_um2) are filled along the band normal from the two
    band edges; where a parent boundary crosses the band it is continued straight from its entry to its exit point.
    Alpha continues the laths: each band point copies the nearest unrepaired alpha along the lath direction of a
    variant of its filled parent (else along the band normal from its own side); only variants of the filled parent
    are kept. A recipe step 'Scratch repair (experimental)' (undo takes it back; the loaded map is never changed);
    the reconstruction and the other results of the map are then re-run (Settings 'Update dependent results
    automatically'). preview=True only counts the band points; profile=True returns the median IQ / CI / KAM profile
    across the line with a suggested width (no repair). Only when the user asks for it."""
    from . import ops_repair  # noqa: PLC0415

    p = _project(project)
    if profile:
        pr = ops_repair.profile(p, map_id, polyline)
        return {"profile": json.loads(json.dumps(pr, default=lambda o: o.tolist() if hasattr(o, "tolist")
                                                 else str(o)))}
    if preview:
        return {"preview": ops_repair.preview(p, map_id, polyline, width_um)}
    step = service.apply(p, "ebsd.scratch_repair", {
        "map_id": map_id, "polyline": [list(v) for v in polyline], "width_um": width_um, "search_um": search_um,
        "min_parent_um2": min_parent_um2, "exclude_from_statistics": exclude_from_statistics}, backend="pymtex")
    return {**_step_summary(step), "report": _json_out(p, step, "report"), **_follow(p, map_id)}


@server.tool()
def set_figure_style(
project: str, figure: Literal["pf", "ipf", "elastic"], colormap: str | None = None,
                     cbar_height: float | None = None, show_values: bool | None = None,
                     view_right: str | None = None, view_up: str | None = None,
                     save_as_default: bool = False) -> dict[str, Any]:
    """Style of the pole figures (pf), inverse pole figures (ipf) or E(direction) figures (elastic) of a project, as
    the figure options on the GUI's Pole figures / Inverse pole figures / Elastic tabs: colormap (turbo, viridis,
    parula, jet, plasma, inferno, magma, cividis, hot, gray, coolwarm), cbar_height (0.2-1, colour bar / plot
    height), elastic only: show_values (E at the axis ends), view_right / view_up (+x -x +y -y +z -z of the map
    frame; out of the page = right x up). Changes no analysis: the figures are drawn again in the new style (GUI,
    exports). save_as_default: also the default of new projects (Settings)."""
    from . import figstyle  # noqa: PLC0415

    p = _project(project)
    kw = _clean({"colormap": colormap, "cbar_height": cbar_height, "show_values": show_values,
                 "view_right": view_right, "view_up": view_up})
    try:
        st = figstyle.set_project_style(p, figure, **kw)
    except ValueError as e:
        return {"ok": False, "error": str(e)}
    if save_as_default:
        figstyle.save_as_default(figure, st)
    return {"ok": True, "figure": figure, "style": st.model_dump(), "saved_as_default": save_as_default}


@server.tool()
def sample_youngs_modulus(project: str, sample_id: str, direction: str = "beam axis") -> dict[str, Any]:
    """E along one direction (default the beam axis) for every EBSD map of a sample, from each map's newest elastic
    result (input for the 4PB stress maps, not available yet). Maps without a result have E null."""
    from .ops_texture import sample_E_table  # noqa: PLC0415

    return {"sample": sample_id, "direction": direction, "maps": sample_E_table(_project(project), sample_id, direction)}


@server.tool()
def elastic_presets() -> dict[str, Any]:
    """Single-crystal elastic-constant presets (GPa) stored in Settings, with source and DOI, and the defaults."""
    from .settings import load_settings  # noqa: PLC0415

    es = load_settings().elastic
    return {"default_alpha": es.default_alpha, "default_beta": es.default_beta,
            "presets": {k: v.model_dump(mode="json") for k, v in es.presets.items()}}


@server.tool()
def calc_grains(project: str, map_id: str, hagb_deg: float = 15.0, lagb_deg: float = 2.0, min_px: int = 1,
                alpha: float = 3.1, burgers_tol_deg: float = 3.0, source: str | None = None,
                backend: Backend | None = None) -> dict[str, Any]:
    """Alpha grains bounded by HAGB >= hagb_deg (LAGB lagb_deg..hagb_deg inside grains) on the newest cleaned map
    (or `source`); boundary lengths (um) per class: LAGB, HAGB, alpha/beta interface, Burgers types 10.53 / 60 /
    60.83 / 63.26 / 90 deg within burgers_tol_deg. alpha = calcGrains smoothing (3.1), min_px per grain (1)."""
    p = _project(project)
    step = service.apply(p, "grains.calc", _clean({
        "map_id": map_id, "source": source,
        "grains": {"hagb_deg": hagb_deg, "lagb_deg": lagb_deg, "min_px": min_px, "alpha": alpha},
        "boundaries": {"burgers_tol_deg": burgers_tol_deg}}), backend=backend)
    return {**_step_summary(step), "summary": _json_out(p, step, "summary")}


@server.tool()
def compute_map(project: str, map_id: str, kind: Literal["kam", "grod", "gos", "gnd"], kam_order: int = 1,
                kam_threshold_deg: float = 5.0, gnd_stencil: Literal["1hop", "oneSided", "full"] = "1hop",
                grains: str | None = None, backend: Backend | None = None) -> dict[str, Any]:
    """Per-pixel KAM (kernel order 1-3, cutoff kam_threshold_deg 5), GROD, GOS (deg) or GND (1/m^2, alpha:
    basal/prismatic/pyramidal <a> + pyramidal <c+a>) inside the newest grains of the map (or `grains` step)."""
    p = _project(project)
    step = service.apply(p, "map.compute", _clean({"map_id": map_id, "kind": kind, "kam_order": kam_order,
                                                 "kam_threshold_deg": kam_threshold_deg, "gnd_stencil": gnd_stencil,
                                                 "grains": grains}), backend=backend)
    return {**_step_summary(step), "stats": _json_out(p, step, "stats")}


@server.tool()
def make_figure(project: str, map_id: str,
                kind: Literal["ipf", "phase", "ci", "iq", "fit", "prias", "prias_top", "prias_center", "prias_bottom", "kam", "grod", "gos", "gnd",
                              "boundaries", "burgers", "ipf_key"],
                overlays: list[Literal["hagb", "lagb", "interface", "burgers", "beta_gb", "crack"]] | None = None,
                phases: list[str] | None = None,
                direction: Literal["X", "Y", "Z", "build", "custom"] | None = None,
                custom_vector: tuple[float, float, float] | None = None, key: str | None = None,
                clim: tuple[float, float] | None = None, source: str | None = None, grains: str | None = None,
                values: str | None = None, recon: str | None = None) -> dict[str, Any]:
    """Draw a map with the project backend; returns the PNG path. IPF key and direction default to Settings per
    phase ('build' = build direction from the sample sheet). clim in the map's unit (deg, 1/m^2). Step references
    (source, grains, values, recon) default to the newest. Fit/PRIAS report clearly when the file lacks them; PRIAS
    comes from the <map>_prias.txt exports next to the .ang (prias = first channel, prias_top / _center / _bottom)."""
    p = _project(project)
    step = service.apply(p, "figure", _clean({
        "map_id": map_id, "kind": kind, "overlays": overlays or [], "phases": phases, "direction": direction,
        "custom_vector": custom_vector, "key": key, "clim": clim, "source": source, "grains": grains,
        "values": values, "recon": recon}))
    return {**_view_summary(p, step), "meta": _json_out(p, step, "meta")}


@server.tool()
def compare_with_oim(project: str, map_id: str, image: str, kind: Literal["ipf", "ci"] = "ipf",
                     key: str = "ipfTSLKey", direction: Literal["X", "Y", "Z", "build"] = "Z") -> dict[str, Any]:
    """Compare our IPF/CI map (from the LOADED, not cleaned, data) with an OIM image; all 8
    flips/rotations are scored so a reference-frame mismatch is reported."""
    p = _project(project)
    step = service.run(p, "compare.oim", {"map_id": map_id, "image": image, "kind": kind, "key": key,
                                          "direction": direction})
    return {**_step_summary(step), "result": _json_out(p, step, "result")}


# ---- prior-beta reconstruction ----------------------------------------------------------------
@server.tool()
def check_or_refinement(project: str, map_id: str, source: str | None = None, seg_angle: float | None = None,
                        backend: Backend | None = None) -> dict[str, Any]:
    """'Check OR refinement' (section Prior-beta reconstruction): refines the parent-to-child orientation relationship
    on the current map with the reconstruction's noise cleanup and alpha grains (seg_angle = segAngle, default 1.5
    deg) and reports dev_deg (deviation of the refined OR from Burgers, of THIS backend), the refined OR as parallel
    planes / directions (refined_or.text) and quaternion, and n_pairs_c2c / n_pairs_p2c (grain pairs it was fitted
    on), misfit_median_burgers_deg / misfit_median_refined_deg (how well each OR fits the alpha/alpha boundaries) and
    failed / fail_reason: a refinement that does not fit better than Burgers, or lands > 5 deg away, failed and
    Burgers is kept (say "refinement failed - Burgers kept", not the angle as a result).
    Recorded as a recipe step. ALWAYS report dev_deg to the user. The reconstruction keeps using Burgers until
    the user chooses the refined OR (reconstruct_beta or_choice='refined'); above 5 deg the refined OR is not
    recommended: ask the user before using it."""
    p = _project(project)
    step = service.apply(p, "recon.or_check", _clean({"map_id": map_id, "source": source,
                                                     "params": _clean({"segAngle": seg_angle})}), backend=backend)
    return {**_step_summary(step), "report": _json_out(p, step, "or_check")}


@server.tool()
def reconstruct_beta(project: str, map_id: str, params: ReconParams | None = None, source: str | None = None,
                     min_px: int = 1, backend: Backend | None = None,
                     or_choice: Literal["burgers", "refined"] = "burgers",
                     refined_above_5deg_confirmed: bool = False) -> dict[str, Any]:
    """Prior-beta reconstruction (EBSD_part2.m method; Niessen 2022 doi:10.1107/S1600576721011560, Hielscher 2022
    doi:10.1016/j.mtla.2022.101399) of the LOADED map (or `source` = a cleanup step). params (deg): method
    variantGraph, vgThreshold 5, vgTolerance 1.5, vgNumIter 3, vgInflation 1.05, segAngle 1.5, cleanAngle 3,
    mergeMode 'single' | 'progressive', mergeThreshold 3, inclusionMaxSize 5, histMinECD 5 um, reconsider false
    (second voting round for untransformed alpha, reconsiderThreshold 2.5), minParentECD 0 um (off; beta grains with a
    smaller ECD are merged into a parent neighbour, minParentHost 'boundary' = longest shared boundary | 'orientation'
    = closest beta orientation; result small_merged_grains; minParentPx 0 = the same limit in pixels, either limit
    makes a grain small), minChildECD 0 um / minChildPx 0 px / minChildHost (the same merge for the untransformed
    alpha grains into a beta neighbour; 'orientation' = closest Burgers variant; result child_merged_grains). or_choice: the orientation relationship,
    'burgers' (default, ideal Burgers) or 'refined' = the refined OR of the map's CURRENT check_or_refinement (run it
    first; an outdated check falls back to Burgers). A refined OR more than 5 deg from Burgers is refused unless
    refined_above_5deg_confirmed=true: report the angle and ask the user first. Returns OR used / deviation, grains,
    reconstructed fraction, untransformed_pct (untransformed alpha, % of indexed px), state_counts (incl.
    filled_noise = removed noise filled from its grain), reconsider_grains / _px, fit, ECD, merge sweep, variant /
    packet statistics, size vs BD."""
    from .ops_recon import OR_WARN_DEG, or_check_status  # noqa: PLC0415

    p = _project(project)
    prm = {k: v for k, v in _set(ReconParams, params).items()
           if k not in ("orMode", "orMaxDev", "orRefine", "orQuat", "orCheck", "orCheckDev")}
    prm["orChoice"] = or_choice                     # new steps: the explicit choice only (fix 6.8.8 item 5)
    if or_choice == "refined":
        st = or_check_status(p, map_id, prm)
        if st["state"] != "current":
            return {"error": "no current OR check of this map (" + (st.get("why") or "none") + "): run "
                             "check_or_refinement first and report its dev_deg to the user"}
        dev = float(st["report"]["dev_deg"])
        if st["report"].get("failed"):
            return {"error": "the OR refinement of this map failed (" + str(st["report"].get("fail_reason")) +
                             "): Burgers is kept. Tell the user and reconstruct with or_choice='burgers'."}
        if dev > OR_WARN_DEG and not refined_above_5deg_confirmed:
            return {"error": f"the refined OR is {dev:.2f} deg from Burgers (> {OR_WARN_DEG:g} deg, not "
                             "recommended). Tell the user this angle and ask whether to use it anyway; only then "
                             "call again with refined_above_5deg_confirmed=true.", "dev_deg": dev}
    step = service.apply(p, "recon.run", _clean({"map_id": map_id, "source": source, "min_px": min_px,
                                               "params": prm}), backend=backend)
    out = {**_step_summary(step), "summary": _json_out(p, step, "summary")}
    notes = service.pop_notices()
    return {**out, "notices": notes} if notes else out


def _backend_of(p: Project, op: str, map_id: str, step_id: str | None) -> str | None:
    s = p.recipe().step(step_id) if step_id else service.latest_step(p, (op,), map_id=map_id)
    return s.backend if s else None


@server.tool()
def recon_figure(project: str, map_id: str,
                 kind: Literal["parent_ipf", "alpha_parent_gb", "fit", "variant", "packet", "mis_map", "parent_key",
                               "mis_hist", "fit_hist", "ecd_hist", "n_variants_hist"],
                 recon: str | None = None, direction: Literal["X", "Y", "Z", "build", "custom"] | None = None,
                 key: str | None = None, clim: tuple[float, float] | None = None,
                 untransformed: str | None = None, filled_noise: bool | None = None) -> dict[str, Any]:
    """Figure of the newest (or given) reconstruction, drawn by the backend that computed it: parent grain IPF map,
    alpha IPF with prior-beta boundaries, fit / variant / packet maps, boundary misorientation map, beta IPF key,
    histograms (neighbour misorientation, fit, ECD, variants per grain). untransformed: how alpha without a parent is
    drawn (grey / black / white / transparent / alpha_ipf; default Settings), filled_noise: removed noise filled from
    its grain (default true). Returns the PNG path."""
    p = _project(project)
    step = service.apply(p, "recon.figure", _clean({"map_id": map_id, "kind": kind, "recon": recon,
                                                  "direction": direction, "key": key, "clim": clim,
                                                  "untransformed": untransformed, "filled_noise": filled_noise}),
                       backend=_backend_of(p, "recon.run", map_id, recon))
    return {**_view_summary(p, step), "meta": _json_out(p, step, "meta")}


@server.tool()
def recon_sweep(project: str, map_id: str, grid: dict[str, list[float | int | str | bool]],
                base: ReconParams | None = None, thumbnails: bool = True, max_runs: int = 24,
                backend: Backend | None = None) -> dict[str, Any]:
    """Reconstruction-parameter sweep: every combination of `grid` (ReconParams names -> value lists, e.g.
    {"vgThreshold": [5, 8], "mergeThreshold": [0.5, 3, 6]}) on top of `base`. Per run: reconstructed fraction,
    parent-fit quantiles, beta grain count, area-weighted ECD, bridged steps, split noise, thumbnail PNG."""
    p = _project(project)
    params = {"map_id": map_id, "grid": grid, "thumbnails": thumbnails, "max_runs": max_runs,
              "base": {"sweep": [], **_set(ReconParams, base)}}
    step = service.run(p, "recon.sweep", params, backend=backend)
    return {**_step_summary(step), "table": _json_out(p, step, "table"),
            "thumbnails": [str(p.root / r.path) for k, r in sorted(step.outputs.items()) if k.startswith("thumb_")]}


# ---- grain size -----------------------------------------------------------------------------------
@server.tool()
def grain_size(project: str, map_id: str, params: GrainSizeOptions | None = None,  # type: ignore[valid-type]
               backend: Backend | None = None) -> dict[str, Any]:
    """Grain size per ISO 13067 / ASTM E2627 rules on the newest grains.calc partition (lath threshold = its
    hagb_deg, default 15 deg) and, if present, the newest reconstruction. params: min_px 5, exclude_edge true,
    lath_min_aspect 2, lath_angle_bin_deg 5, colony {burgers_tol_deg 3}, beta_line_spacing_um 1, beta_min_ecd_um
    (default recon histMinECD), use_recon true. Returns alpha ECD (number / area-weighted, um), lath thickness,
    colony ECD, prior-beta ECD, width / length vs build direction, retained-beta fraction, log-normal fits,
    warnings and the CSV/XLSX table paths."""
    p = _project(project)
    step = service.apply(p, "grainsize.run", {"map_id": map_id, **_set(GrainSizeOptions, params)},
                       backend=backend)
    return {**_step_summary(step), "summary": _json_out(p, step, "summary"),
            "tables": {k: str(p.root / r.path) for k, r in step.outputs.items() if r.kind in ("csv", "xlsx")}}


@server.tool()
def grain_size_figure(project: str, map_id: str,
                      kind: Literal["alpha_ecd", "alpha_ecd_area", "lath_thickness", "lath_minor_axis", "colony_ecd",
                                    "colony_ecd_area", "beta_ecd", "beta_width", "beta_length", "colony_map"],
                      grainsize: str | None = None, bin_width_um: float | None = None,
                      min_um: float | None = None, max_um: float | None = None) -> dict[str, Any]:
    """Histogram with log-normal fit (or the colony map) of the newest (or given) grain-size step, drawn by the
    backend that computed it. bin_width_um = bin width (empty: automatic); min_um / max_um = range shown (the fit and
    the statistics stay those of all grains). Returns the PNG path."""
    p = _project(project)
    step = service.apply(p, "grainsize.figure", _clean({"map_id": map_id, "kind": kind, "grainsize": grainsize,
                                                      "bin_width_um": bin_width_um, "min_um": min_um,
                                                      "max_um": max_um}),
                       backend=_backend_of(p, "grainsize.run", map_id, grainsize))
    return _view_summary(p, step)


@server.tool()
def compare_oim_grain_size(project: str, map_id: str, file: str, phase: int | None = None) -> dict[str, Any]:
    """Validate the alpha grain ECD of the newest grain-size step against an OIM Analysis grain file export
    (same min-pixel / edge rules applied to the OIM grains; means, log-normal fits, two-sample KS, histogram)."""
    p = _project(project)
    step = service.run(p, "grainsize.compare_oim", _clean({"map_id": map_id, "file": file, "phase": phase}),
                       backend=_backend_of(p, "grainsize.run", map_id, None))
    return {**_step_summary(step), "png": _path(p, step, "comparison"), "result": _json_out(p, step, "result")}


# ---- backends: compare -------------------------------------------------------------------------
@server.tool()
def compare_backends(project: str, op: str, params: dict[str, Any], figure: bool = True,
                     figure_kind: str | None = None, keep_scratch: bool = False) -> dict[str, Any]:
    """Run ONE backend operation (e.g. recon.run, ebsd.cleanup, grains.calc, map.compute, grainsize.run; params as
    for run_operation, incl. map_id) on pymtex AND matlab in a scratch copy of the project, and compare: every
    number of its JSON outputs side by side (abs / rel difference, values > 1 % flagged), run times, and both
    figures (each drawn by its own engine; quick-look kind via figure_kind, e.g. 'parent_ipf' / 'variant' for
    recon.run). Bit-identical results are not expected. The project's own recipe gets one compare step."""
    p = _project(project)
    step = service.run(p, "compare.backends", {"op": op, "params": params, "figure": figure,
                                               "figure_kind": figure_kind, "keep_scratch": keep_scratch})
    t = _json_out(p, step, "table")
    flagged = [r for r in t["rows"] if (r["rel_diff"] or 0) > 0.01 or (r["rel_diff"] is None and not r["same"])]
    return {**_step_summary(step), "table": str(p.root / step.outputs["table"].path),
            "versions": t["versions"], "n_values": t["n_values"], "n_identical": t["n_identical"],
            "max_rel_diff": t["max_rel_diff"], "differing_over_1pct_or_text": flagged[:60],
            "rows": t["rows"][:120], "performance": step.metrics,
            "figures": {k: str(p.root / r.path) for k, r in step.outputs.items() if r.kind == "png"}}


# ---- recipes ---------------------------------------------------------------------------------------
@server.tool()
def replay_project(project: str, backend: Backend | None = None, include_stale: bool = False,
                   map_id: str | None = None, skip_maps: list[str] | None = None) -> dict[str, Any]:
    """Re-run the project's recipe in a scratch copy and compare all outputs with the recorded ones. map_id = only that
    map's chain (its steps and what they use), None = the whole project. Maps whose file is missing (see
    find_missing_files) or listed in skip_maps are skipped and reported (missing_maps, skipped_missing); they never
    abort the replay."""
    rep = service.replay(_project(project), backend=backend, include_stale=include_stale, map_id=map_id,
                         skip_maps=skip_maps)
    return {"ok": rep.ok, "replay_root": rep.replay_root, **rep.model_dump(mode="json")}


@server.tool()
def find_missing_files(project: str, folder: str | None = None, relink: bool = False) -> dict[str, Any]:
    """Linked files that are missing and where they are now: the project's data folders (folders of the linked files
    and one level above) or `folder` are searched recursively by file name + size (+ first MB when a name repeats).
    relink=true relinks each found file to its first candidate (one undo entry; the same file keeps its results)."""
    p = _project(project)
    found = p.find_missing(folder)
    out: dict[str, Any] = {"searched": [str(f) for f in p.data_folders()] if folder is None else [folder],
                           "missing": {k: {"was": p.file(k).file, "candidates": v} for k, v in found.items()}}
    if relink:
        out["relinked"] = service.relink_files(p, {k: v[0] for k, v in found.items() if v})
    return out


@server.tool()
def rename_project(project: str, name: str, rename_folder: bool = False) -> dict[str, Any]:
    """Rename a project: its display name, and its folder too only if rename_folder (ask the user first). File links,
    recipe, caches, undo history and the recent-projects list keep working. Returns the new name and folder."""
    q = service.rename_project(_project(project), name, rename_folder)
    return {"name": q.info().name, "folder": q.root.name, "root": str(q.root)}


@server.tool()
def rename_file(project: str, map_id: str, new_name: str, apply: bool = False) -> dict[str, Any]:
    """Rename a linked file ON DISK (+ its JEOL .txt / PRIAS sidecars) and update its link and every stored path.
    apply=false (first): the plan (new names, problem, other projects that would lose the link) to show the user;
    apply=true only after the user confirmed. Not undoable (rename back). For a name only in the app use
    set_map_sheet(display_name)."""
    from . import renaming  # noqa: PLC0415

    p = _project(project)
    if not apply:
        return {**renaming.plan_rename(p, map_id, new_name), "next": "show this to the user; rename_file(apply=true) "
                                                                    "after they confirmed"}
    return renaming.rename_file(p, map_id, new_name)


@server.tool()
def remove_file(project: str, map_id: str, steps: Literal["stale", "delete"] = "stale") -> dict[str, Any]:
    """Remove a linked file from the project (never from disk), also a missing one. The recipe steps that use it are
    kept and marked stale (steps='stale') or deleted (steps='delete'). One undo entry (undo brings it back)."""
    return service.remove_file(_project(project), map_id, steps)


@server.tool()
def run_recipe(recipe_file: str, project: str, backend: Backend | None = None, include_stale: bool = False,
               compare: bool = True) -> dict[str, Any]:
    """Run a recipe file (a project's recipe.json or a list of {op, params[, backend]} steps) into `project` (created
    if missing; must not already contain the same step ids). Same as the CLI `ti64 run`. Recorded outputs are
    compared with the new ones when compare is true."""
    f = Path(recipe_file)
    steps = service.load_recipe_file(f)
    p = _project(project, create=True)
    rep = service.run_recipe(p, steps, backend=backend, include_stale=include_stale, compare=compare,
                             recorded_root=f.parent if (f.parent / "project.json").is_file() else None)
    return {"ok": rep.ok, **rep.model_dump(mode="json")}


@server.tool()
def verify_outputs(project: str) -> dict[str, Any]:
    """Check that every stored output file still has its recorded content hash."""
    bad = service.verify_outputs(_project(project))
    return {"ok": not bad, "problems": bad}


# ---- annotations, crop, export, undo / redo ---------------------------------------------------------
@server.tool()
def get_annotations(project: str, map_id: str) -> list[dict[str, Any]]:
    """Annotations and ROIs of a map (coordinates in um, map frame x right / y down)."""
    from .annotations import load_annotations  # noqa: PLC0415

    return [a.model_dump(mode="json") for a in load_annotations(_project(project), map_id)]


class AnnotationIn(BaseModel):
    """One annotation / ROI (um, map frame). type: text, arrow, line, polyline, point, crack, roi_rect, roi_poly."""
    id: str | None = None
    type: Annotation.model_fields["type"].annotation  # type: ignore[valid-type]
    xy: list[tuple[float, float]]
    text: str = ""
    color: str = ""
    width_pt: float = 1.5
    size_pt: float = 9.0
    export: bool = True


@server.tool()
def set_annotations(project: str, map_id: str, items: list[AnnotationIn]) -> dict[str, Any]:
    """Replace the annotations / ROIs of a map (recorded, undoable). Each item: type (text, arrow, line, polyline,
    point, crack, roi_rect, roi_poly), xy [[x, y], ...] in um, optional text (label / ROI name), color '#rrggbb',
    width_pt, size_pt, export. Crack paths are shown by the 'crack' overlay."""
    rows = [{**_clean(_set(AnnotationIn, it)), "map_id": map_id} for it in items]
    step = service.run(_project(project), "annotations.set", {"map_id": map_id, "items": rows})
    return _step_summary(step)


@server.tool()
def crop_map(project: str, map_id: str, new_map_id: str, roi: tuple[float, float, float, float] | None = None,
             roi_id: str | None = None) -> dict[str, Any]:
    """Crop a map to an ROI (x0, y0, x1, y1 in um, or the id / name of an ROI annotation): writes the .ang rows
    inside it to maps/<new_map_id>.ang in the project and a sample sheet copied from the parent. Then load_map it."""
    step = service.run(_project(project), "ebsd.crop",
                       _clean({"map_id": map_id, "new_map_id": new_map_id, "roi": roi, "roi_id": roi_id}))
    return _step_summary(step)


@server.tool()
def export_map(project: str, map_id: str | None = None, tab: Literal["alpha", "beta"] | None = None,
               use_view: bool = True, kind: str | None = None,
               overlays: list[Literal["hagb", "lagb", "interface", "burgers", "beta_gb", "crack"]] | None = None,
               mode: Literal["native", "scale", "width", "raw"] | None = None, scale: Literal[2, 4, 8] | None = None,
               width_mm: float | None = None, dpi: int | None = None,
               format: Literal["png", "tiff", "svg", "pdf"] | None = None,
               region: str | None = None, roi: tuple[float, float, float, float] | None = None,
               layer: LayerParams | None = None, options: ExportOptions | None = None,  # type: ignore[valid-type]
               file: str | None = None, backend: Backend | None = None) -> dict[str, Any]:
    """Export a map. use_view (default): exactly what the EBSD tab's Export button gives for the map tab on screen:
    the map kind, overlays, legends (scale bar position / size / style / length), not-indexed colour and the Export
    dialog's last choices; any argument given replaces that one choice. use_view=False: kind (default ipf) and the
    arguments only. mode native = 1 px per step (hex maps: square pixels, nearest measurement, true aspect), scale =
    2/4/8x; raw = 1 px per measurement point of the file grid (hex maps: distorted, rows 0.866 x step apart drawn 1 px
    apart); width = width_mm at dpi drawn by the backend (pdf, png, tiff). svg is always vector (mode width): every
    measurement a hexagon / square, same-colour neighbours merged, boundaries as lines; very large for per-pixel maps
    of full scans (check the sidecar's vector.bytes). region 'map' | 'view' (zoom window) | ROI id; roi = x0, y0, x1,
    y1 um. file = where to save it: a full path, or a folder (the name is then the Export dialog's default); without
    file it goes to the Export dialog's default folder (the last folder used for this map, else the project's last
    export folder, else Pictures) with the dialog's default name (<display name>_<kind>_<parts>, the name parts ticked
    in the dialog; an existing file is never overwritten: _2, _3 ... is added). get_view reports the default name and
    folder. Logged in the export log; returns the file, its JSON sidecar, the default name and folder."""
    from . import viewstate  # noqa: PLC0415

    p = _project(project)
    if use_view:
        res = ("width" if mode == "width" else (str(scale or 2) if mode == "scale" else mode))
        params = viewstate.export_params(p, map_id, tab, format=format, res=res, width_mm=width_mm, dpi=dpi,
                                         region=region)
        if kind is not None:
            params["layer"] = {**params["layer"], "kind": kind}
            params["legends"] = viewstate.shown_legends(params["legends"], kind)
        if layer is not None:
            params["layer"] = {**params["layer"], **_set(LayerParams, layer)}
        if overlays is not None:
            params["overlays"] = list(overlays)
        if roi is not None:
            params.pop("roi_id", None)
            params["roi"] = roi
        params.update(_set(ExportOptions, options))
    else:
        if not map_id:
            raise ValueError("map_id is needed with use_view=False")
        lay = {**_set(LayerParams, layer), "kind": kind or "ipf"}
        params = {"map_id": map_id, "layer": lay, "overlays": overlays or [],
                  "mode": "width" if format in ("svg", "pdf") else (mode or "native"),

                  "scale": scale or 2, "width_mm": width_mm or 120.0, "dpi": dpi or 600, "format": format or "png",
                  "roi": roi, "roi_id": region if region not in (None, "map", "view") else None,
                  "crop_hex_edges": True,             # as the GUI: straight left / right edges on hex maps
                  **_set(ExportOptions, options)}
    from . import exportdefaults as ed  # noqa: PLC0415
    from .sample import display_name  # noqa: PLC0415

    params = _clean(params)
    if params.get("annotations") and not ed.has_annotations(p, params["map_id"]):
        params["annotations"] = False                 # nothing to draw: not in the name either (fix 6.8.5 item 7)
    stem = ed.map_stem(p, params)
    fmt_ = params.get("format") or "png"
    target, where = ed.resolve_target(file, ed.default_folder(p, params["map_id"]), stem, ed.EXT[fmt_],
                                      ed.project_exports_folder(p))
    params["name"] = target.stem
    step, e = service.export(p, "export.map", params, backend=backend, target=target,
                             display_name=display_name(p.file(params["map_id"]), params["map_id"]))
    return {"export_id": e.id, "backend": step.backend, "seconds": step.metrics.get("seconds"),
            "file": e.file or _path(p, step, "export"), "sidecar": _path(p, step, "sidecar"), **where,
            "layout": "the on-screen view (Export button)" if use_view else "the arguments only",
            "meta": _json_out(p, step, "sidecar"),
            "note": "exports are not recipe steps; listed by export_log, repeatable with export_again"}


# ---- SEM image stitching (phase 6.5) ---------------------------------------------------------
@server.tool()
def scan_sem_images(folder: str | None = None, files: list[str] | None = None,
                    strip_px: int | None = None) -> dict[str, Any]:
    """Read-only look at a folder (or files) of SEM images before stitching: counts per detector class (BSE / SE /
    other) and per detector name ($SM_DETECTOR, else the file name), data-bar height and its source, pixel size,
    magnification, stage X/Y per image, and the stitch sets (same magnification + pixel size + overlapping stage
    footprints; only one set is stitched at a time). Nothing is recorded."""
    from .modules import stitching  # noqa: PLC0415

    tiles = stitching.scan(folder, files, strip_px=strip_px)
    return {"counts": stitching.detector_counts(tiles), "detectors": stitching.detector_detail(tiles),
            "images": [{"name": t.name, "detector": t.detector, "class": t.detector_class,
                        "source": t.detector_source, "image_number": t.image_number,
                        "size_px": [t.file_width, t.file_height], "strip_px": t.strip_px,
                        "strip_source": t.strip_source, "pixel_size_um": t.pixel_size_um,
                        "magnification": t.magnification, "stage_xy_mm": [t.stage_x_mm, t.stage_y_mm],
                        "warnings": t.warnings} for t in tiles],
            "stitch_sets": [{"id": st.id, "label": st.label, "files": st.paths, "note": st.note,
                             "stage_check": stitching.stage_analysis([t for t in tiles if t.path in set(st.paths)])}
                            for st in stitching.stitch_sets(tiles)]}


@server.tool()
def stitch(project: str, sample: str | None = None, folder: str | None = None, files: list[str] | None = None,
                  detector: Literal["BSE", "SE", "both"] = "BSE", se_layout: Literal["own", "bse"] = "own",
                  info_strip: Literal["none", "keep", "generate"] = "none",
                  blend: Literal["seam", "feather", "none"] = "seam", exclude: list[str] | None = None,
                  nudge: dict[str, tuple[float, float]] | None = None, use_stage: bool = True,
                  options: StitchOptions | None = None) -> dict[str, Any]:  # type: ignore[valid-type]
    """Stitch overlapping JEOL SEM images into one mosaic per detector (BSE = BED-*, SE = SED/...; never mixed;
    check counts with scan_sem_images first). se_layout 'bse' stitches BSE and places each SE tile with the BSE
    layout (small SE->BSE shift per image number) so both mosaics align. info_strip: none (default, for analysis),
    keep (original data bar of the bottom tile; single-column mosaics only), generate (new JEOL-style strip with
    ranges, image numbers and a redrawn scale bar). blend 'seam' (default) places tiles at subpixel positions and
    blends only in a narrow band around each seam (no ghosting); 'feather' blends whole overlaps; 'none' keeps raw
    pixel values. Different magnifications are never stitched together (scan_sem_images lists the stitch sets).
    use_stage=False ('Do not use stage positions', e.g. a faulty stage): placement only from image matching of all
    pairs (or manual_layout in options). exclude / nudge (dx, dy px)
    by file stem or image number. Returns per detector the TIFF, preview PNG, sidecar path, mosaic size, residuals,
    weak pairs and tiles placed by the stage only. sample = stitch the SEM images linked to that sample (Files tab)
    instead of a folder / file list; same options as the Stitch tab."""
    p = _project(project)
    if sample is not None and not files and not folder:
        files = [m.file for m in p.files() if m.sample_id == sample and m.kind == "image"]
        if not files:
            raise ValueError(f"sample {sample!r} has no SEM images linked (Files tab); give folder or files")
    params = {"folder": folder, "files": files, "detector": detector, "se_layout": se_layout,
              "info_strip": info_strip, "blend": blend, "exclude": exclude or [], "nudge": nudge or {},
              "use_stage": use_stage, **_set(StitchOptions, options)}
    step = service.run(p, "sem.stitch", _clean(params))
    out = _step_summary(step)
    for det in ("BSE", "SE"):
        if f"sidecar_{det}" in step.outputs:
            side = _json_out(p, step, f"sidecar_{det}")
            out[det] = {"tiff": _path(p, step, f"mosaic_{det}"), "preview": _path(p, step, f"preview_{det}"),
                        "sidecar": _path(p, step, f"sidecar_{det}"), "mosaic_px": side["mosaic_px"],
                        "pixel_size_um": side["pixel_size_um"], "residual_px": side["residual_px"],
                        "stage_only_tiles": side["stage_only_tiles"], "strip": side["strip"],
                        "stage_map": side["stage_map"].get("chosen"),
                        "notes": side.get("notes", []),            # stage not used, possible / confirmed repeats
                        "weak_pairs": [q for q in side["pairs"] if not q["ok"]],
                        "tiles": [{k: t[k] for k in ("name", "x_px", "y_px", "best_score", "placed_by")}
                                  for t in side["tiles"]]}
    return out


@server.tool()
def export_stitch(project: str, stitch: str, detector: Literal["BSE", "SE"] = "BSE",
                  format: Literal["png", "tiff", "svg", "pdf", "bigtiff"] = "png",
                  mode: Literal["native", "width", "scale"] = "native", scale: float = 1.0,
                  width_mm: float = 120.0, dpi: int = 600, scale_bar: bool = True, info_strip: bool = True,
                  name: str = "", file: str | None = None) -> dict[str, Any]:
    """Export a stitched mosaic (step id of stitch) as PNG / TIFF / SVG / PDF or a tiled BigTIFF with pyramid
    (any size): native pixels, a fraction of the original (mode 'scale', scale 0.5 / 0.25 / 0.125) or a width in mm
    at a DPI, with an optional scale bar (from the mosaic pixel size; left out when the info strip, which has its own,
    is included) and the mosaic's info strip. Sizes that do not fit in memory are refused with the alternatives. The
    file stays in the project with a JSON sidecar giving the pixel size of the exported image, and is saved to `file`
    (a full path or a folder), else to the Stitch tab Export dialog's default folder with its default name (<sample>_
    <detector>_mosaic_<parts>; never overwriting: _2 ...). name = your own file name stem instead of the default.
    Logged in the export log."""
    from . import exportdefaults as ed  # noqa: PLC0415

    p = _project(project)
    prm = {"stitch": stitch, "detector": detector, "format": format, "mode": mode, "scale": scale,
           "width_mm": width_mm, "dpi": dpi, "scale_bar": scale_bar, "info_strip": info_strip}
    stem = ed.safe_name(name) if name else ed.stitch_stem(p, prm)
    target, where = ed.resolve_target(file, ed.default_folder(p, f"mosaic:{stitch}:{detector}"), stem,
                                      ed.EXT[format], ed.project_exports_folder(p))
    step, e = service.export(p, "sem.export", {**prm, "name": target.stem}, target=target)
    return {"export_id": e.id, "seconds": step.metrics.get("seconds"), "file": e.file or _path(p, step, "export"),
            "sidecar": _json_out(p, step, "sidecar"), **where}


@server.tool()
def export_log(project: str) -> dict[str, Any]:
    """Exports of a project (not recipe steps): id, what (map / layer / mosaic), format, resolution, date, the file it
    was saved to and the copy kept in the project. Use export_again to repeat one with the same settings."""
    from . import exportlog  # noqa: PLC0415

    p = _project(project)
    return {"exports": [{"id": e.id, "what": e.label(), "op": e.op, "date": e.date, "file": e.file,
                         "project_file": str(p.root / e.project_file) if e.project_file else "",
                         "backend": e.backend, "params": e.params, "migrated_from_recipe": e.migrated}
                        for e in exportlog.load(p.root)]}


@server.tool()
def export_again(project: str, export_id: str, file: str | None = None,
                 backend: Backend | None = None) -> dict[str, Any]:
    """Repeat a logged export with the same settings (id from export_log); `file` = where to save it: a full path, a
    folder (keeps the export's name), or nothing = the same file as before (overwritten), and for an export that had
    no file the Export dialog's default folder with the export's name (never overwriting). Uses the recorded backend
    unless `backend` is given."""
    from . import exportdefaults as ed  # noqa: PLC0415
    from . import exportlog  # noqa: PLC0415

    p = _project(project)
    old = exportlog.get(p.root, export_id)
    where: dict[str, Any] = {}
    if file is None and old.file:
        target: Any = None                                  # the same file as before
    else:
        stem = Path(old.file).stem if old.file else (old.params.get("name") or Path(old.project_file).stem)
        ext = Path(old.file or old.project_file).suffix or ed.EXT.get(old.params.get("format", "png"), ".png")
        mem = old.map_id if old.op == "export.map" else (f"mosaic:{old.params.get('stitch')}:"
                                                         f"{old.params.get('detector')}" if old.op == "sem.export" else None)
        target, where = ed.resolve_target(file, ed.default_folder(p, mem), stem, ext,
                                          ed.project_exports_folder(p))
    step, e = service.export_again(p, export_id, target, backend)
    return {"export_id": e.id, "file": e.file or (_path(p, step, "export") if step is not None else ""),
            "sidecar": _path(p, step, "sidecar") if step is not None else "", **where}


@server.tool()
def undo(project: str) -> dict[str, Any]:
    """Undo the last recorded action of a project (recipe step, annotation change, backend switch)."""
    from . import history  # noqa: PLC0415

    p = _project(project)
    return {"undone": service.undo(p), **history.status(p)}


@server.tool()
def redo(project: str) -> dict[str, Any]:
    """Redo the last undone action."""
    from . import history  # noqa: PLC0415

    p = _project(project)
    return {"redone": service.redo(p), **history.status(p)}


@server.tool()
def recipe_history(project: str) -> dict[str, Any]:
    """Recipe steps (id, op, map, backend, stale, time) and the undo / redo stacks."""
    from . import history  # noqa: PLC0415

    p = _project(project)
    return {"steps": [{"id": s.id, "op": s.op, "map_id": s.params.get("map_id"), "backend": s.backend,
                       "stale": s.stale, "time": s.timestamp} for s in p.recipe().steps], **history.status(p)}


@server.tool()
def viewer_layers(project: str, map_id: str) -> dict[str, Any]:
    """Map types and overlays the viewer / export_map can show for a map (depends on the steps run so far)."""
    from . import layers  # noqa: PLC0415

    return layers.available(_project(project), map_id)


# ---- the map view, sheets, files, reports (fix 6.8.1 items 8-13) -----------------------------------------------
def _png_image(data: bytes, max_px: int = 1568) -> Image:
    """PNG bytes downscaled to at most max_px on the long side (keeps the panel's requests small)."""
    import io  # noqa: PLC0415

    from PIL import Image as PILImage  # noqa: PLC0415

    im = PILImage.open(io.BytesIO(data))
    if max(im.size) > max_px:
        im.thumbnail((max_px, max_px))
        buf = io.BytesIO()
        im.save(buf, "PNG", optimize=True)
        data = buf.getvalue()
    return Image(data=data, format="png")


@server.tool()
def get_view(project: str, map_id: str | None = None, tab: Literal["alpha", "beta"] | None = None) -> dict[str, Any]:
    """The EBSD map view as the user sees it (default: the shown map and map tab): map kind, overlays with style,
    legends (scale bar: position, size, style, bar length, opacity; colour bar; IPF key), not-indexed colour, IPF
    keys, colour limits, zoom window, map extent and the Export dialog's choices. Legend x / y / w are fractions of
    the map extent, box_um the same in um."""
    from . import viewstate  # noqa: PLC0415

    return viewstate.get_view(_project(project), map_id, tab)


@server.tool()
def set_view(project: str, map_id: str | None = None, tab: Literal["alpha", "beta"] | None = None,
             kind: str | None = None, overlays: list[str] | None = None,
             legends: dict[Literal["scale_bar", "colorbar", "ipf_key"], LegendPatch] | None = None,
             ni_color: str | None = None,
             zoom_window_um: tuple[float, float, float, float] | None = None,
             untransformed: str | None = None, filled_noise: bool | None = None,
             map_colours: MapColoursPatch | None = None) -> dict[str, Any]:
    """Change the EBSD map view (the open EBSD tab redraws): kind (viewer_layers lists them), overlays, legends
    {scale_bar | colorbar | ipf_key: {visible, anchor tl/tc/tr/bl/bc/br, x, y, w (fractions of the map: colour-bar
    length / key width / longest automatic bar), style app/mtex/mtex_axes, length_um (0 = automatic), opacity, margin,
    look {font, font_pt, orientation, title, ticks, number_format, box, box_color, padding_pt ...}, axes_shown
    [x, y, z]}}, ni_color (black / white / grey / transparent / #rrggbb / default), prior-beta maps: untransformed
    (grey / black / white / transparent / alpha_ipf / default) and filled_noise, zoom_window_um (x0, x1, y0, y1),
    map_colours {key_alpha / key_beta (ipfHKLKey ...), dir_alpha / dir_beta (X Y Z BD custom), cv_x/y/z, opacity, lw
    (overlay line width px), cmin / cmax (colour limits of the shown map kind); null = default}: kept per map.
    Display only, not a recipe step. Returns the new view."""
    from . import viewstate  # noqa: PLC0415

    return viewstate.set_view(_project(project), map_id, tab, kind, overlays, legends, ni_color, zoom_window_um,
                              untransformed, filled_noise, map_colours)


@server.tool()
def view_screenshot(project: str, map_id: str | None = None, max_px: int = 1568) -> list[TextContent | Image]:
    """PNG of the EBSD map view exactly as the user sees it (captured from the app window, legends included). When
    the window does not show the map (other tab, browser mode), the view is drawn from its current layout as the
    Export button would (the text says which)."""
    from . import bridge, viewstate  # noqa: PLC0415

    p = _project(project)
    r = bridge.request(p.root, "map_screenshot", {"map_id": map_id}, timeout=15.0)
    if r and r.get("png") and (map_id is None or r.get("map_id") == map_id):
        data = Path(r["png"]).read_bytes()
        Path(r["png"]).unlink(missing_ok=True)
        return [TextContent(type="text", text=f"Screenshot of the app window's map view ({r.get('map_id')}), as the "
                                              "user sees it."), _png_image(data, max_px)]
    why = (r or {}).get("error") or "the app window did not answer"
    import uuid  # noqa: PLC0415

    params = viewstate.export_params(p, map_id, None, region="view", res="native", format="png")
    vid = uuid.uuid4().hex[:8]
    out_dir = p.root / "chat" / "view_render" / vid
    step = service.run(p, "export.map", params, record=False, step_id=vid, out_dir=out_dir)
    data = (p.root / step.outputs["export"].path).read_bytes()
    import shutil  # noqa: PLC0415

    shutil.rmtree(out_dir, ignore_errors=True)
    return [TextContent(type="text", text=f"Not captured from the window ({why}): drawn from the current layout of "
                                          f"{params['map_id']} (zoom window, legends, not-indexed colour) as the "
                                          "Export button would draw it."), _png_image(data, max_px)]


@server.tool()
def export_result(project: str, result: str, format: Literal["png", "jpg", "tif", "svg", "pdf", "csv", "xlsx"] = "png",
                  file: str | None = None, variant: Literal["pf", "ipf", "projection", "sphere"] | None = None,
                  table: str | None = None) -> dict[str, Any]:
    """Export a result as the Results / Pole figures / Elastic tabs do: a figure (step or figure id: map figures,
    reconstruction figures, histograms, pole figures (texture: variant pf / ipf), elastic E(direction) (variant
    projection / sphere), in the project's figure style (set_figure_style)) as png / jpg /

    tif / svg / pdf drawn again by its backend, or a table as csv / xlsx (grain-size tables: table = summary_table /
    alpha_grains / colonies / prior_beta, xlsx = the workbook; elastic E table; texture / reconstruction / grains
    summaries). file = a full path or a folder; default: the GUI's Export folder (the project's last export folder,
    else Pictures) and the name the GUI's figure Export dialog gives (<display name>_<PF|IPF_figure|E_projection|...>
    _<parts>; never overwriting: _2 ...). Logged in the export log (export_again repeats it)."""
    from . import exportdefaults as ed  # noqa: PLC0415
    from . import panel_ops  # noqa: PLC0415

    p = _project(project)
    s = service.find_step(p, result)
    stem = ed.result_stem(p, s, format, variant, table)
    target, where = ed.resolve_target(file, ed.default_folder(p), stem, ed.EXT[format],
                                      ed.project_exports_folder(p))
    if format in ("csv", "xlsx"):
        e = panel_ops.export_table(p, result, format, str(target), table)
    else:
        e = service.export_result(p, result, format, str(target), variant, None, ed.figure_name(p, s)[1])
    return {"export_id": e.id, "file": e.file, "what": e.label(), "note": "logged in the export log", **where}


@server.tool()
def set_map_sheet(project: str, map_id: str, input_state: Literal["raw", "oim_cleaned"] | None = None,
                  build_direction_angle_deg: float | None = None, build_direction_vector: list[float] | None = None,
                  axes_mode: Literal["exact", "approximate"] | None = None, axis_labels: list[str] | None = None,
                  build_axis: Literal["x", "y", "z"] | None = None,
                  origin_X_mm: float | None = None, origin_Y_mm: float | None = None, origin_Z_mm: float | None = None,
                  map_x_axis: Literal["+X", "-X", "+Y", "-Y", "+Z", "-Z"] | None = None,
                  map_y_axis: Literal["+X", "-X", "+Y", "-Y", "+Z", "-Z"] | None = None,
                  indexing: Literal["hough", "spherical", "none"] | None = None,
                  role: Literal["tension", "middle", "compression"] | None = None,
                  material: str | None = None, process: str | None = None, heat_treatment: str | None = None,
                  notes: str | None = None,
                  phase_map: dict[str, Literal["alpha", "beta", "other"]] | None = None,
                  display_name: str | None = None) -> dict[str, Any]:
    """Change single fields of a linked map's sheet (Files tab, Map sheet); only the fields given change, ONLY with
    values the user stated (never guessed). Build direction: angle (deg from map +x toward +y) or 3-vector. Axes:
    axis_labels = names of map x, y, z (e.g. ['L', 'S', 'T']), build_axis = which is the BD. Position: map origin in
    the sample frame (mm), sample axes along map +x / +y. display_name: name shown in the app and used for export
    names, file unchanged ("" = file name). Changing what results depend on marks them stale. Undoable."""
    from . import panel_ops  # noqa: PLC0415

    ch: dict[str, Any] = _clean({"input_state": input_state, "indexing": indexing, "role": role, "material": material,
                                 "process": process, "heat_treatment": heat_treatment, "notes": notes,
                                 "phase_map": phase_map})
    if display_name is not None:
        ch["display_name"] = display_name
    if build_direction_angle_deg is not None or build_direction_vector:
        ch["build_direction"] = _clean({"angle_deg": build_direction_angle_deg,
                                        "vector": tuple(build_direction_vector) if build_direction_vector else None})
    pos = _clean({"origin_X_mm": origin_X_mm, "origin_Y_mm": origin_Y_mm, "origin_Z_mm": origin_Z_mm,
                  "map_x_axis": map_x_axis, "map_y_axis": map_y_axis})
    if pos:
        ch["position"] = pos
    ax = _clean({"mode": axes_mode, "build_axis": build_axis})
    if axis_labels is not None:
        if len(axis_labels) != 3:
            raise ValueError("axis_labels: three names (map x, y, z)")
        ax.update(x_label=axis_labels[0], y_label=axis_labels[1], z_label=axis_labels[2])
    if ax:
        ch["axes"] = ax
    return panel_ops.edit_map_sheet(_project(project), map_id, ch)


@server.tool()
def set_sample_sheet(project: str, sample_id: str, material: str | None = None, process: str | None = None,
                     heat_treatment: str | None = None, notes: str | None = None,
                     build_direction_specimen: Literal["+X", "-X", "+Y", "-Y", "+Z", "-Z"] | None = None,
                     tension_side: Literal["+Y", "-Y"] | None = None, outer_span_mm: float | None = None,
                     inner_span_mm: float | None = None, width_mm: float | None = None,
                     thickness_mm: float | None = None, load_N: float | None = None,
                     new_id: str | None = None) -> dict[str, Any]:
    """Change single fields of a sample (specimen) sheet, created if needed; ONLY values the user stated. Specimen
    frame: X beam axis, Y thickness, Z width. 4PB geometry in mm, load in N (maps inherit it). new_id renames the
    sample. Changing what results depend on marks them stale. Undoable."""
    from . import panel_ops  # noqa: PLC0415

    ch = _clean({"material": material, "process": process, "heat_treatment": heat_treatment, "notes": notes,
                 "build_direction_specimen": build_direction_specimen, "tension_side": tension_side,
                 "new_id": new_id})
    bend = _clean({"outer_span_mm": outer_span_mm, "inner_span_mm": inner_span_mm, "width_mm": width_mm,
                   "thickness_mm": thickness_mm, "load_N": load_N})
    if bend:
        ch["bending"] = bend
    return panel_ops.edit_sample_sheet(_project(project), sample_id, ch)


@server.tool()
def open_file(project: str, name: str, max_px: int = 1568, max_chars: int = 20000,
              sheet: str | None = None) -> list[TextContent | Image]:
    """Read a file of the project: a linked file (map / file id, file name) or a file inside the project folder
    (step outputs, exports, figures: paths from get_step / export_log). Images come back as images (downscaled to
    max_px); CSV / XLSX (sheet) / TXT / JSON as text, truncated to max_chars with a note. Other files are refused."""
    from . import panel_ops  # noqa: PLC0415

    r = panel_ops.open_file(_project(project), name, max_px, max_chars, sheet)
    if r["kind"] == "image":
        return [TextContent(type="text", text=r["note"]), Image(data=r["png"], format="png")]
    return [TextContent(type="text", text=f"{r['note']}\n\n{r['text']}")]


@server.tool()
def auto_assign_files(project: str, apply: bool = False, only_unassigned: bool = True,
                      assignments: dict[str, str | None] | None = None) -> dict[str, Any]:
    """The Files tab's Auto-assign: apply=False (first) returns the proposal (sample ID suggested from each file /
    folder name) to show the user; apply=True assigns the proposal, or `assignments` {map_id: sample_id} as the user
    corrected it. Missing samples are created. Undoable."""
    from . import panel_ops  # noqa: PLC0415

    p = _project(project)
    prop = panel_ops.auto_assign_proposal(p, only_unassigned)
    if not apply:
        return {"proposal": prop, "next": "show this to the user; then auto_assign_files(apply=True) or with "
                                          "assignments {map_id: sample_id}"}
    a = assignments or {r["map_id"]: r["suggested_sample"] for r in prop if r["suggested_sample"]}
    return panel_ops.assign_files(p, a)


@server.tool()
def assign_file(project: str, file: str, sample: str | None) -> dict[str, Any]:
    """Assign one linked file (map / file id) to a sample (created if needed); None = Unassigned. Undoable."""
    from . import panel_ops  # noqa: PLC0415

    return panel_ops.assign_files(_project(project), {file: sample})


@server.tool()
def save_report(project: str, category: Literal["bug", "idea", "question"], description: str,
                screenshot: bool = False) -> dict[str, Any]:
    """Write a report to the app's reports/ folder, the same as the user's 'Save report for Claude' (app state, last UI
    actions, recipe, errors, log; screenshot = the app window), marked 'written by the Claude panel'. Ask the user
    before calling it and show them the description."""
    from . import bridge, report  # noqa: PLC0415

    p = _project(project)
    r = bridge.request(p.root, "save_report", {"category": category, "description": description,
                                               "screenshot": screenshot}, timeout=30.0)
    if r and r.get("report"):
        return {"report": r["report"], "screenshot": r.get("screenshot", False)}
    desc = (description.strip() + "\n\n(written by the Claude panel with the save_report tool, after asking the user; "
            "the app window did not answer, so UI actions and the screenshot are missing)")
    md, _js = report.save_report(desc, category, {"written by": "the Claude panel"}, p)
    return {"report": str(md), "screenshot": False,
            "note": f"the app window did not answer ({(r or {}).get('error', 'not open')}): no UI actions / screenshot"}


# ---- resources ------------------------------------------------------------------------------------
def _dump(obj: Any) -> str:
    return json.dumps(obj, indent=1, ensure_ascii=False, default=str)


@server.resource("ti64://settings", name="settings", mime_type="application/json",
                 description="Default backend and shared figure style.")
def res_settings() -> str:
    return _dump(get_settings())


@server.resource("ti64://backends", name="backends", mime_type="application/json",
                 description="Backends and whether they can run here.")
def res_backends() -> str:
    return _dump(list_backends())


@server.resource("ti64://operations", name="operations", mime_type="application/json",
                 description="Service operations: description, backend use, params JSON schema, MCP tool.")
def res_operations() -> str:
    return _dump(list_operations())


@server.resource("ti64://projects", name="projects", mime_type="application/json",
                 description="Existing projects with backend and number of steps.")
def res_projects() -> str:
    out = []
    for n in list_projects():
        p = Project.open(projects_dir() / n)
        r = p.recipe()
        out.append({"name": n, "backend": p.info().backend, "maps": [s.map_id for s in p.samples()],
                    "steps": len(r.steps), "stale": sum(s.stale for s in r.steps)})
    return _dump(out)


@server.resource("ti64://projects/{project}", name="project_state", mime_type="application/json",
                 description="Project state: backend, maps, steps (id, op, map, backend, stale), undo / redo stacks.")
def res_project(project: str) -> str:
    return _dump({**_project(project).summary(), **recipe_history(project)})


@server.resource("ti64://projects/{project}/recipe", name="project_recipe", mime_type="application/json",
                 description="The project's recipe.json (every recorded step with params, inputs, outputs, versions).")
def res_recipe(project: str) -> str:
    return _project(project).recipe_path.read_text(encoding="utf-8")


@server.resource("ti64://projects/{project}/steps/{step_id}", name="project_step", mime_type="application/json",
                 description="One recipe step with absolute output paths and its small JSON outputs inline.")
def res_step(project: str, step_id: str) -> str:
    return _dump(get_step(project, step_id))


@server.resource("ti64://projects/{project}/samples/{map_id}", name="sample_sheet", mime_type="application/json",
                 description="Sample sheet of one map (build direction, input state, 4PB geometry, position).")
def res_sample(project: str, map_id: str) -> str:
    return _dump(get_sample_sheet(project, map_id))


def _compact(schema: Any, default_none: bool = False) -> Any:
    """A smaller JSON schema for the tool list (fix 6.8.1 item 14: every request of the Claude panel re-sends it):
    no 'title' keys, 'X | None = None' advertised as X (leaving it out is the same as None). Arguments are still
    validated against the full pydantic models."""
    if isinstance(schema, list):
        return [_compact(x) for x in schema]
    if not isinstance(schema, dict):
        return schema
    out = {k: v for k, v in schema.items() if k != "title"}
    if default_none and "default" in out and out["default"] is None and isinstance(out.get("anyOf"), list):
        alts = [a for a in out["anyOf"] if a != {"type": "null"}]
        if len(alts) == 1 and len(alts) < len(out["anyOf"]):
            out.pop("anyOf")
            out.pop("default")
            out = {**alts[0], **out}
    if isinstance(out.get("properties"), dict):
        req = set(out.get("required") or [])
        out["properties"] = {k: _compact(v, k not in req) for k, v in out["properties"].items()}
    for k in ("$defs", "definitions"):
        if isinstance(out.get(k), dict):
            out[k] = {n: _compact(v) for n, v in out[k].items()}
    for k in ("items", "anyOf", "allOf", "oneOf", "additionalProperties", "prefixItems"):
        if k in out:
            out[k] = _compact(out[k])
    return out


def compact_tool_list() -> None:
    for t in server._tool_manager._tools.values():
        t.parameters = _compact(t.parameters)
        t.description = " ".join((t.description or "").split())


compact_tool_list()


# ---- fix 6.8.5 item 11-12 (reports 1331_bug, 1331_idea): the tools the Claude panel was missing ------------------
class AnnotationEdit(BaseModel):
    """Changes of ONE existing annotation / ROI (by id, from get_annotations); unset fields are kept."""
    id: str
    xy: list[tuple[float, float]] | None = None
    text: str | None = None
    color: str | None = None
    width_pt: float | None = None
    size_pt: float | None = None
    export: bool | None = None


@server.tool()
def scratch_band_preview(project: str, map_id: str, polyline: list[tuple[float, float]],
                         width_um: float = 5.0) -> list[TextContent | Image]:
    """Picture of the scratch band BEFORE scratch_repair (nothing recorded): the map around the line in grey (IQ),
    the points that would be repaired tinted red, not-indexed points dark, plus the point counts. Show it to the user
    and agree on the line and width before repairing."""
    from . import ops_repair  # noqa: PLC0415

    p = _project(project)
    cnt = ops_repair.preview(p, map_id, polyline, width_um)
    png = ops_repair.preview_png(p, map_id, polyline, width_um)
    return [TextContent(type="text", text=json.dumps({"map_id": map_id, "width_um": width_um, **cnt})),
            _png_image(png)]


@server.tool()
def edit_annotations(project: str, map_id: str, add: list[AnnotationIn] | None = None,
                     change: list[AnnotationEdit] | None = None, delete: list[str] | None = None) -> dict[str, Any]:
    """Draw, edit or delete single annotations / ROIs of a map (the others stay): add = new items (type text, arrow,
    line, polyline, point, crack, roi_rect, roi_poly; xy in um, map frame x right / y down), change = fields of
    existing items by id, delete = ids. One recorded step (annotations.set), undoable like the GUI's drawing. A 'crack'
    item is a crack path, shown by the 'crack' overlay (crack_overlay / set_view). ROIs (roi_rect two corners,
    roi_poly >= 3 points) can be used by texture / elastic / export (roi_id = the id or its text)."""
    from .annotations import Annotation as Ann, load_annotations, validate  # noqa: PLC0415

    p = _project(project)
    items = {a.id: a for a in load_annotations(p, map_id)}
    gone = [i for i in (delete or []) if i in items]
    unknown = [i for i in (delete or []) if i not in items] + [c.id for c in change or [] if c.id not in items]
    if unknown:
        raise ValueError(f"no annotation {unknown} on {map_id}; ids: {list(items)}")
    for i in gone:
        items.pop(i)
    for c in change or []:
        upd = {k: v for k, v in c.model_dump(exclude={"id"}).items() if v is not None}
        items[c.id] = items[c.id].model_copy(update=upd)
    added = []
    for it in add or []:
        a = Ann(**{**_clean(_set(AnnotationIn, it)), "map_id": map_id})
        items[a.id] = a
        added.append(a.id)
    for a in items.values():
        validate(a)
    step = service.run(p, "annotations.set", {"map_id": map_id,
                                               "items": [a.model_dump(mode="json") for a in items.values()]})
    return {**_step_summary(step), "added": added, "changed": [c.id for c in change or []], "deleted": gone,
            "annotations": [a.model_dump(mode="json") for a in items.values()]}


@server.tool()
def crack_overlay(project: str, map_id: str | None = None, show: bool = True,
                  tab: Literal["alpha", "beta"] | None = None) -> dict[str, Any]:
    """Show or hide the 'crack' overlay (the crack paths = 'crack' annotations of the map, drawn with
    edit_annotations or on the Crack tab) on the EBSD map view; display only, the open EBSD tab redraws. Returns the
    view."""
    from . import viewstate  # noqa: PLC0415
    from .annotations import load_annotations  # noqa: PLC0415

    p = _project(project)
    v = viewstate.get_view(p, map_id, tab)
    if show and not any(a.type == "crack" for a in load_annotations(p, v["map_id"])):
        raise ValueError(f"No crack path is drawn on map {v['map_id']} yet, so there is nothing to show. Draw one "
                         "first: edit_annotations with an item of type 'crack' (xy in um), or on the Crack tab.")
    ov = [o for o in v["overlays"] if o != "crack"] + (["crack"] if show else [])
    return viewstate.set_view(p, v["map_id"], v["tab"], None, ov, None, None, None, None, None, None)


@server.tool()
def link_files(project: str, files: list[str], sample: str | None = None) -> dict[str, Any]:
    """Link SEM images (.bmp / .tif with their JEOL .txt), .up2 pattern files or other non-.ang files to a project, by
    absolute path (never copied), optionally to a sample. A .ang map needs its input state from the user: use
    link_map for it. Already linked files are returned unchanged. Not a recipe step (Files tab state; remove_file
    unlinks, never deletes)."""
    p = _project(project)
    bad = [f for f in files if Path(f).suffix.lower() == ".ang"]
    if bad:
        raise ValueError(f"use link_map for .ang maps (input state raw / OIM-cleaned needed): {bad}")
    missing = [f for f in files if not Path(f).is_file()]
    if missing:
        raise FileNotFoundError(f"not found: {missing}")
    added = p.add_files([Path(f).absolute() for f in files], sample_id=sample)
    return {"linked": [{"map_id": m.id, "file": m.file, "kind": m.kind, "sample": m.sample_id} for m in added]}


@server.tool()
def refresh_stale(project: str, map_id: str | None = None, step_ids: list[str] | None = None,
                  backend: Backend | None = None) -> dict[str, Any]:
    """Bring stale steps (recipe_history: stale) up to date IN the project: each is applied again with its own
    parameters (references to earlier steps -> the newest current ones) on its recorded backend unless `backend` is
    given, and the results depending on it follow. map_id / step_ids limit it (default: every stale step). Undo
    brings the old steps back. replay_project instead only re-runs everything in a scratch copy and compares."""
    return service.refresh_stale(_project(project), map_id, step_ids, backend)


@server.tool()
def manage_export(project: str, export_id: str, action: Literal["rename", "move", "delete"],
                  new_name: str | None = None, folder: str | None = None) -> dict[str, Any]:
    """Rename (new_name, same folder, extension kept), move (to an existing folder) or delete the file an export
    saved; ONLY files the app exported (export_log ids), never anything else, never overwriting. The export log
    follows; the copy kept in the project stays, so export_again can write it again. Delete only after the user
    confirmed it."""
    from . import exportdefaults as ed  # noqa: PLC0415

    return ed.manage_export(_project(project), export_id, action, new_name, folder)


@server.tool()
def read_docs(query: str | None = None, page: str | None = None, section: str | None = None,
              start_line: int = 1) -> dict[str, Any]:
    """The app's user documentation (read-only): documentation.md and docs/*.md (decisions.md = method decisions
    with DOIs, beta_reconstruction_method.md = the prior-beta method and the JU02 reference numbers, performance.md,
    data_audit.md ...). No arguments: the list of pages with their sections. query: search all pages (every word must
    occur), hits with page / section / line. page (+ section, a heading): read it; long pages come in parts
    (next_line -> start_line). Use it for "how do I ..." questions and to compare the app's features with your
    tools."""
    from . import docs_index  # noqa: PLC0415

    if page:
        return docs_index.read(page, section, start_line)
    if query:
        return {"query": query, "hits": docs_index.search(query)}
    return {"pages": docs_index.list_pages()}


def _private_wire() -> tuple[Any, Any]:
    """Protocol streams on private duplicates of fd 0 / 1; afterwards fd 1 and sys.stdout point to stderr, so stray
    output (pymtex prints the OR scan in cp1252, C libraries, child processes) can never reach the wire. mcp's own
    fd diversion is best effort and falls back to sharing sys.stdout, which corrupted the stream (2026-11-01)."""
    import io  # noqa: PLC0415
    import os  # noqa: PLC0415
    import sys  # noqa: PLC0415

    import anyio  # noqa: PLC0415

    sys.stdout.flush()
    wire_in = os.fdopen(os.dup(0), "rb")
    wire_out = os.fdopen(os.dup(1), "wb")
    os.dup2(2, 1)                 # Windows CRT also rebinds STD_OUTPUT_HANDLE (inherited by child processes)
    nul = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nul, 0)               # children get NUL as stdin: on Windows a child touching the wire pipe while our
    os.close(nul)                 # reader thread blocks in ReadFile hangs (GetFileType); MATLAB starts as a child
    sys.stdout = sys.stderr
    sys.stdin = open(os.devnull, encoding="utf-8")  # noqa: SIM115
    return (anyio.wrap_file(io.TextIOWrapper(wire_in, encoding="utf-8", errors="replace")),
            anyio.wrap_file(io.TextIOWrapper(wire_out, encoding="utf-8")))


def main() -> None:
    import anyio  # noqa: PLC0415
    from mcp.server.stdio import stdio_server  # noqa: PLC0415

    from .logs import setup_logging  # noqa: PLC0415

    setup_logging("mcp")                      # stdout is the MCP wire: log to %APPDATA%/ti64app/logs
    stdin, stdout = _private_wire()

    async def serve() -> None:
        low = server._lowlevel_server   # MCPServer.run_stdio_async, but with explicit streams
        async with stdio_server(stdin, stdout) as (read, write):
            await low.run(read, write, low.create_initialization_options())

    anyio.run(serve)


if __name__ == "__main__":
    main()
