"""The map view as the user sees it, for the Claude panel / MCP (fix 6.8.1 items 8 and 9, report 0957).

The EBSD tab keeps its view in gui_state.json (written as the user works): per map the map tab (alpha / prior beta),
per map tab the map kind, overlays and legends (scale bar / colour bar / IPF key with position, size, style, bar
length, opacity), the zoom window, the not-indexed colour; export choices of the Export dialog. This module reads that
state (get_view), changes it (set_view: read-modify-write, then the open EBSD tab redraws, see gui/ebsd_tab.py
watch_view) and builds the parameters of an export exactly as the Export button does (export_params).
Positions: legend x / y / w are fractions of the map extent (frame 'map'); the result also gives them in um.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from .legends import AUTO_W, BAR_FILL, DEFAULT_OPACITY, LegendItem, bar_too_long, default_item, min_scale_bar_w
from .project import Project

IPF_KINDS = ("ipf", "parent_ipf")
LEGEND_KINDS = ("scale_bar", "colorbar", "ipf_key")
ANCHOR_NAMES = {"tl": "top left", "tc": "top centre", "tr": "top right", "bl": "bottom left", "bc": "bottom centre",
                "br": "bottom right"}
EXPORT_DEFAULTS = {"format": "png", "res": "native", "width_mm": 120.0, "dpi": 600, "region": "map",
                   "crop_hex": True, "overlays": True, "annotations": True}


def _gs(project: Project) -> dict:
    return project.gui_state() or {}


def _map_and_tab(project: Project, gs: dict, map_id: str | None, tab: str | None) -> tuple[str, str]:
    mid = map_id or gs.get("selected_file")
    if not mid:
        maps = [m.id for m in project.files() if m.kind == "ang"]
        if not maps:
            raise ValueError("the project has no EBSD map")
        mid = maps[0]
    if project.file(mid) is None:
        raise KeyError(f"no map {mid!r} in the project")
    t = tab or (gs.get("mtab") or {}).get(mid) or "alpha"
    return mid, ("beta" if t == "beta" else "alpha")


def _get(d: dict, *keys, default=None):
    for k in keys:
        if not isinstance(d, dict) or k not in d:
            return default
        d = d[k]
    return d


def _extent(project: Project, map_id: str) -> tuple[float, float, float, float] | None:
    try:
        from . import layers as lay  # noqa: PLC0415
        from .recipe import current_map_step  # noqa: PLC0415

        cur = current_map_step(project.recipe().steps, map_id)
        if cur is None:
            return None
        return tuple(float(v) for v in lay.layout_for(project, map_id, cur.id).extent)
    except Exception:  # noqa: BLE001
        return None


def legends_of(gs: dict, map_id: str, tab: str) -> list[dict]:
    items = _get(gs, "legends", map_id, tab)
    if items is None:
        from .legends import default_legends  # noqa: PLC0415

        items = default_legends()
    return [dict(i) for i in items]


def shown_legends(items: list[dict], kind: str) -> list[dict]:
    """What is drawn on the map (as ebsd_tab.legend_items): IPF key only on IPF maps; an IPF key switched on is a
    colour bar on a scalar map."""
    ipf = kind in IPF_KINDS
    items = list(items)
    if not ipf and any(i["kind"] == "ipf_key" for i in items) and not any(i["kind"] == "colorbar" for i in items):
        k = next(i for i in items if i["kind"] == "ipf_key")
        items.append({**default_item("colorbar").model_dump(), "anchor": k.get("anchor"), "margin": k.get("margin"),
                      "x": k["x"], "y": k["y"]})
    # the prior-beta IPF map shows its IPF key and the legend of untransformed alpha / filled noise (fix 6.8.2)
    return [i for i in items if not (i["kind"] == "ipf_key" and not ipf) and not (i["kind"] == "colorbar" and kind == "ipf")]


def layer_params(project: Project, gs: dict, map_id: str, tab: str) -> dict:
    """LayerParams of the view (as ebsd_tab.layer_params): kind, IPF keys of the 'Map colours' section,
    colour limits, not-indexed colour, highlight."""
    from .settings import load_settings  # noqa: PLC0415

    kind = _get(gs, "layer", map_id, tab) or ("parent_ipf" if tab == "beta" else "ipf")
    d: dict[str, Any] = {"kind": kind}
    dr = map_colours(gs, map_id)                      # per map (fix 6.8.3 item 2)
    if kind in IPF_KINDS:
        s = load_settings().figure
        keys = {}
        for ph in ("Ti (alpha)", "Ti (beta)"):
            short = ph[4:-1]
            k = s.ipf.get(ph)
            keys[ph] = {"key": dr.get(f"key_{short}", k.key if k else "ipfHKLKey"),
                        "direction": dr.get(f"dir_{short}", k.direction if k else "Z"),
                        "custom_vector": ([float(dr.get(f"cv_{c}", 0) or 0) for c in "xyz"]
                                          if dr.get(f"dir_{short}") == "custom" else None)}
        d["ipf_keys"] = keys
    cl = clim_of(gs, map_id, kind)
    if cl:
        d["clim"] = cl
    if dr.get("cmap"):
        d["cmap"] = dr["cmap"]
    if gs.get("highlight_ni"):
        d["highlight_ni"] = True
    ni = _get(gs, "ni_color", map_id)
    if ni:
        d["ni_color"] = ni
    if kind in ("parent_ipf", "recon_fit", "variant", "packet"):     # fix 6.8.2 items 1, 11
        u = _get(gs, "untransformed", map_id)
        if u:
            d["untransformed"] = u
        fn = _get(gs, "filled_noise", map_id)
        if fn is not None:
            d["filled_noise"] = bool(fn)
    return d


# ---- map colours per map (fix 6.8.3 item 2, report 1422) ------------------------------------------------------------
# 'Map colours' values are view state of ONE map: gui_state.json map_colours[map_id] = {key_alpha, dir_alpha, key_beta,
# dir_beta, cv_x, cv_y, cv_z, opacity, lw, clim: {map kind: [min, max]}}; written on every change, never cleared by
# Apply, restored when the map is opened again and after a restart. Missing values: the old project-wide drafts of the
# section (projects from before fix 6.8.3), then Settings. Colour limits are kept per map kind (KAM and IQ differ).
MAP_COLOUR_FIELDS = ("key_alpha", "dir_alpha", "key_beta", "dir_beta", "cv_x", "cv_y", "cv_z", "opacity", "lw",
                     "cmap")                      # cmap: colour map of the value maps ('' = Settings; fix 6.8.8)


def pin_old_ipf_keys(project: Project) -> int:
    """Fix 6.8.4 item 3: the alpha IPF key default changed (ipfHKLKey -> ipfTSLKey). Maps of this project that were
    loaded before and never chose their own key keep the one they showed (Settings.legacy_alpha_key, stored in their
    'Map colours'), so existing maps and their exports do not change colour. Once per project. Returns maps pinned."""
    from .settings import load_settings  # noqa: PLC0415

    legacy = load_settings().legacy_alpha_key
    if not legacy:
        return 0
    try:
        gs = project.gui_state()
    except Exception:  # noqa: BLE001
        return 0
    if gs.get("ipf_keys_pinned_684"):
        return 0
    loaded = {s.params.get("map_id") for s in project.recipe().steps if s.op == "ebsd.load"}
    n = 0
    for mid in sorted(m for m in loaded if m):
        own = dict(_get(gs, "map_colours", mid, default={}) or {})
        legacy_draft = (_get(gs, "drafts", "ipf", default={}) or {}).get("key_alpha")
        if own.get("key_alpha") is None and legacy_draft is None:
            own["key_alpha"] = legacy
            gs.setdefault("map_colours", {})[mid] = own
            n += 1
    gs["ipf_keys_pinned_684"] = True
    project.save_gui_state(gs)
    return n


def map_colours(gs: dict, map_id: str | None) -> dict:
    """The stored 'Map colours' values of a map (only those set; see MAP_COLOUR_FIELDS)."""
    legacy = _get(gs, "drafts", "ipf", default={}) or {}
    own = (_get(gs, "map_colours", map_id, default={}) or {}) if map_id else {}
    out = {k: legacy[k] for k in MAP_COLOUR_FIELDS if legacy.get(k) is not None}
    out.update({k: v for k, v in own.items() if k in MAP_COLOUR_FIELDS and v is not None})
    return out


def clim_of(gs: dict, map_id: str | None, kind: str | None) -> tuple[float, float] | None:
    """Colour limits of a map kind of a map, None = automatic."""
    v = _get(gs, "map_colours", map_id, "clim", kind) if map_id and kind else None
    if isinstance(v, (list, tuple)) and len(v) == 2 and v[0] is not None and v[1] is not None:
        return float(v[0]), float(v[1])
    return None


def set_map_colours(gs: dict, map_id: str, kind: str | None = None, **values) -> dict:
    """Merge values into map_colours[map_id] (None = back to the default); cmin / cmax go to clim[kind]."""
    cur = dict(_get(gs, "map_colours", map_id, default={}) or {})
    for k, v in values.items():
        if k in ("cmin", "cmax"):
            if not kind:
                continue
            cl = dict(cur.get("clim") or {})
            pair = list(cl.get(kind) or [None, None])
            pair[0 if k == "cmin" else 1] = None if v is None else float(v)
            if pair == [None, None]:
                cl.pop(kind, None)
            else:
                cl[kind] = pair
            cur["clim"] = cl
        elif k in MAP_COLOUR_FIELDS:
            if v is None or v == "":
                cur.pop(k, None)
            else:
                cur[k] = v
        else:
            raise ValueError(f"unknown map colour {k!r}; known: {MAP_COLOUR_FIELDS + ('cmin', 'cmax')}")
    gs.setdefault("map_colours", {})[map_id] = cur
    return cur


def get_view(project: Project, map_id: str | None = None, tab: str | None = None) -> dict:
    """The map view of a map tab as the user sees it (the shown map / tab by default)."""
    from . import layers as lay  # noqa: PLC0415
    from .settings import load_settings  # noqa: PLC0415

    gs = _gs(project)
    mid, t = _map_and_tab(project, gs, map_id, tab)
    lp = layer_params(project, gs, mid, t)
    ext = _extent(project, mid)
    W = (ext[1] - ext[0]) if ext else None
    H = (ext[3] - ext[2]) if ext else None
    legends = []
    for it in shown_legends(legends_of(gs, mid, t), lp["kind"]):
        e: dict[str, Any] = {"kind": it["kind"], "x": it.get("x"), "y": it.get("y"), "w": it.get("w"),
                             "anchor": it.get("anchor"), "position": ANCHOR_NAMES.get(it.get("anchor") or "", "free"),
                             "auto_size": bool(it.get("auto")), "margin": it.get("margin")}
        if ext:
            e["box_um"] = {"left": round(ext[0] + it.get("x", 0) * W, 2), "top": round(ext[2] + it.get("y", 0) * H, 2),
                           "width": round(it.get("w", 0) * W, 2)}
        if it["kind"] == "scale_bar":
            style = it.get("style") or "app"
            e.update(style=style, bar_length_um=it.get("length_um") or "automatic",
                     box_opacity=it.get("opacity") if it.get("opacity") is not None else DEFAULT_OPACITY.get(style),
                     min_w=round(min_scale_bar_w(style, it.get("length_um"), W), 4))
        legends.append(e)
    hidden = [k for k in LEGEND_KINDS if k not in {i["kind"] for i in legends}]
    name, rgb = lay.ni_color_rgb(lp.get("ni_color"))
    on = _get(gs, "overlays", mid, t)
    overlays = list(on) if isinstance(on, list) else []                 # prior-beta GB off by default (fix 6.8.5 item 14)
    view = _get(gs, "view", mid)
    return {"map_id": mid, "map_tab": "prior beta" if t == "beta" else "alpha (Map)", "tab": t,
            "app_tab": {"/files": "Files", "/view": "View", "/ebsd": "EBSD", "/crack": "Crack",
                        "/stitch": "Stitch"}.get(gs.get("tab") or "", gs.get("tab")),
            "map_kind": lp["kind"], "map_kind_label": lay.LAYER_LABELS.get(lp["kind"], lp["kind"]),
            "overlays": overlays, "overlay_style": {k: v for k, v in (gs.get("overlay_style") or {}).items()
                                                    if k in overlays},
            "legends": legends, "legends_hidden": hidden,
            "not_indexed_color": {"choice": lp.get("ni_color") or "default", "colour": name,
                                  "rgb": list(rgb) if rgb else None,
                                  "settings_default": load_settings().figure.not_indexed_color},
            "highlight_not_indexed": bool(gs.get("highlight_ni")),
            "ipf_keys": lp.get("ipf_keys"), "clim": lp.get("clim"),
            "map_colours": {**map_colours(gs, mid), "clim_per_kind": _get(gs, "map_colours", mid, "clim") or {}},
            "map_extent_um": list(ext) if ext else None,
            "zoom_window_um": view, "export_choices": {**EXPORT_DEFAULTS, **(_get(gs, "export", "map") or {})},
            "export_default": _export_default(project, mid, t),
            "notes": "legend x / y / w = fractions of the map extent (left, top, width); box_um = the same in um. "
                     "Exports put the legends exactly there."}


def _export_default(project: Project, map_id: str, tab: str) -> dict:
    """Where the Export button (and export_map without file) would save this view and under which name (fix 6.8.5
    item 10, reports 1329 / 1333): the Export dialog's default folder and name, and the name parts."""
    from . import exportdefaults as ed  # noqa: PLC0415

    try:
        prm = export_params(project, map_id, tab)
        if prm.get("annotations") and not ed.has_annotations(project, map_id):
            prm["annotations"] = False
        stem = ed.map_stem(project, prm)
        folder = ed.default_folder(project, map_id)
        parts = ed.map_name_parts(project, prm)
        tk = ed.ticked(project)
        return {"folder": str(folder), "name": stem + ed.EXT[prm.get("format") or "png"],
                "name_parts": [{"part": pt.key, "text": pt.text, "ticked": tk.get(pt.key, pt.default)}
                               for pt in parts],
                "rule": "folder: last export of this map, else the project's last export folder, else Pictures; "
                        "name: <display name>_<ticked parts>; an existing file gets _2, _3 ... (never overwritten)"}
    except Exception as e:  # noqa: BLE001
        return {"error": f"{type(e).__name__}: {e}"}


# ---- changing the view --------------------------------------------------------------------------------------------
class MapColoursPatch(BaseModel):
    """'Map colours' of one map (fix 6.8.3 item 2); a field set to null goes back to the default, unset = keep."""
    key_alpha: Literal["ipfHKLKey", "ipfTSLKey", "ipfHSVKey", "ipfSpotKey"] | None = None
    key_beta: Literal["ipfHKLKey", "ipfTSLKey", "ipfHSVKey", "ipfSpotKey"] | None = None
    dir_alpha: str | None = Field(None, description="IPF reference direction: X Y Z BD custom")
    dir_beta: str | None = Field(None, description="IPF reference direction: X Y Z BD custom")
    cv_x: float | None = Field(None, description="custom reference vector, x")
    cv_y: float | None = Field(None, description="custom reference vector, y")
    cv_z: float | None = Field(None, description="custom reference vector, z")
    opacity: float | None = Field(None, ge=0, le=1, description="map opacity 0-1")
    lw: float | None = Field(None, gt=0, description="overlay line width [px]")
    cmin: float | None = Field(None, description="colour limit (min) of the shown map kind")
    cmax: float | None = Field(None, description="colour limit (max) of the shown map kind")


class LegendPatch(BaseModel):
    """Changes of one legend (scale_bar, colorbar, ipf_key); None = keep."""
    visible: bool | None = None
    anchor: Literal["tl", "tc", "tr", "bl", "bc", "br"] | None = Field(
        None, description="snap to a corner / edge centre: tl tc tr bl bc br")
    x: float | None = Field(None, description="left edge, fraction of the map width (free position)")
    y: float | None = Field(None, description="top edge, fraction of the map height (free position)")
    w: float | None = Field(None, gt=0, le=1, description="box width, fraction of the map width")
    style: Literal["app", "mtex", "mtex_axes"] | None = None
    length_um: float | None = Field(None, ge=0, description="scale bar length um; 0 = automatic")
    opacity: float | None = Field(None, ge=0, le=1)
    margin: float | None = Field(None, ge=0, le=0.25)
    look: dict | None = Field(None, description="legend style, keys of LegendStyle: font, font_pt (text size in points "
                              "of the printed figure), bold, orientation horizontal/vertical, title, title_text, "
                              "title_pos top/bottom, ticks, number_format ('.1f'), box, box_color, box_opacity, "
                              "padding_pt; merged into the current look")
    axes_shown: list[Literal["x", "y", "z"]] | None = Field(None, description="scale bar mtex_axes: arrows shown")


def _place(it: dict, anchor: str, ratio_hw: float) -> None:
    """x / y of an anchored box (the viewer refines them when it draws the box)."""
    m = it.get("margin") if it.get("margin") is not None else 0.02
    w = float(it.get("w") or 0.2)
    h = w * ratio_hw
    it["x"] = {"l": m, "c": (1 - w) / 2, "r": 1 - w - m}[anchor[1]]
    it["y"] = m if anchor[0] == "t" else max(0.0, 1 - h - m)


def set_view(project: Project, map_id: str | None = None, tab: str | None = None, kind: str | None = None,
             overlays: list[str] | None = None, legends: dict[str, LegendPatch | dict] | None = None,
             ni_color: str | None = None, zoom_window_um: tuple[float, float, float, float] | None = None,
             untransformed: str | None = None, filled_noise: bool | None = None,
             map_colours_: dict | None = None) -> dict:
    """Change the view of a map tab (what get_view shows). Read-modify-write of gui_state.json; the EBSD tab, if open,
    redraws. Returns {view: get_view(...), notes: [...]} (e.g. a scale bar box widened to fit its bar)."""
    from . import layers as lay  # noqa: PLC0415

    gs = _gs(project)
    mid, t = _map_and_tab(project, gs, map_id, tab)
    notes: list[str] = []
    gs.setdefault("mtab", {})[mid] = t
    gs["selected_file"] = mid
    if kind is not None:
        av = lay.available(project, mid)
        ok = set(av["layers"]) | ({"kam", "grod", "gos", "gnd"} if t == "alpha" else set())
        if kind not in ok:
            raise ValueError(f"map kind {kind!r} is not available on this map tab; available: {sorted(ok)}")
        gs.setdefault("layer", {}).setdefault(mid, {})
        if not isinstance(gs["layer"][mid], dict):
            gs["layer"][mid] = {}
        gs["layer"][mid][t] = kind
    if overlays is not None:
        av = lay.available(project, mid, t)["overlays"]
        bad = [o for o in overlays if o not in av]
        if bad:
            raise ValueError(f"overlays {bad} are not available here; available: {av}")
        gs.setdefault("overlays", {}).setdefault(mid, {})
        if not isinstance(gs["overlays"][mid], dict):
            gs["overlays"][mid] = {}
        gs["overlays"][mid][t] = list(overlays)
    if ni_color is not None:
        c = ni_color.strip().lower()
        if c in ("", "default"):
            gs.setdefault("ni_color", {}).pop(mid, None)
        else:
            if lay.ni_color_rgb(c)[0] != c:
                raise ValueError("ni_color: black, white, grey, transparent, '#rrggbb' or 'default'")
            gs.setdefault("ni_color", {})[mid] = c
    if untransformed is not None:                      # prior-beta maps (fix 6.8.2 item 1)
        c = untransformed.strip().lower()
        if c in ("", "default"):
            gs.setdefault("untransformed", {}).pop(mid, None)
        else:
            if c not in lay.UNTRANSFORMED_CHOICES and not (c.startswith("#") and len(c) == 7):
                raise ValueError(f"untransformed: one of {sorted(lay.UNTRANSFORMED_CHOICES)}, '#rrggbb' or 'default'")
            gs.setdefault("untransformed", {})[mid] = c
    if map_colours_:                                   # fix 6.8.3 item 2: per map; cmin / cmax for the shown kind
        if isinstance(map_colours_, BaseModel):
            map_colours_ = map_colours_.model_dump(exclude_unset=True)
        shown = _get(gs, "layer", mid, t) or ("parent_ipf" if t == "beta" else "ipf")
        set_map_colours(gs, mid, shown, **map_colours_)
    if filled_noise is not None:                       # fix 6.8.2 item 11
        gs.setdefault("filled_noise", {})[mid] = bool(filled_noise)
    if zoom_window_um is not None:
        x0, x1, y0, y1 = (float(v) for v in zoom_window_um)
        gs.setdefault("view", {})[mid] = {"x0": x0, "x1": x1, "y0": y0, "y1": y1}
    if legends:
        ext = _extent(project, mid)
        W = (ext[1] - ext[0]) if ext else None
        ratio = ((ext[1] - ext[0]) / max(ext[3] - ext[2], 1e-9)) if ext else 1.0
        items = legends_of(gs, mid, t)
        for k, patch in legends.items():
            if k not in LEGEND_KINDS:
                raise ValueError(f"legend {k!r}: use one of {LEGEND_KINDS}")
            pd = (patch if isinstance(patch, LegendPatch) else LegendPatch.model_validate(patch)) \
                .model_dump(exclude_none=True)
            cur = next((i for i in items if i["kind"] == k), None)
            if pd.pop("visible", True) is False:
                items = [i for i in items if i["kind"] != k]
                continue
            if cur is None:
                cur = default_item(k).model_dump()
                items.append(cur)
            if "length_um" in pd:
                cur["length_um"] = pd.pop("length_um") or None
            if "w" in pd:
                cur["auto"] = False
            if "x" in pd or "y" in pd:
                cur["anchor"] = None
            if "look" in pd:
                from .settings import LegendStyle  # noqa: PLC0415

                base = cur.get("look") or default_item(k).look.model_dump(mode="json")
                pd["look"] = LegendStyle.model_validate({**base, **pd["look"]}).model_dump(mode="json")
            cur.update(pd)
            if k == "scale_bar":
                msg = bar_too_long(cur.get("style"), cur.get("length_um"), W)
                if msg:
                    raise ValueError(f"{mid}: {msg}")
                lo = min_scale_bar_w(cur.get("style"), cur.get("length_um"), W)
                if float(cur.get("w") or AUTO_W[k]) < lo - 1e-6:
                    cur["w"], cur["auto"] = lo, False
                    notes.append(f"scale bar box widened to {100 * lo:.1f} % of the map width: the smallest box that "
                                 f"holds the {cur.get('length_um'):g} um bar (it fills at most "
                                 f"{100 * BAR_FILL.get(cur.get('style') or 'app', 0.8):.0f} % of the box) and its "
                                 "label")
            if cur.get("anchor"):
                hw = {"scale_bar": 0.3, "colorbar": 0.25, "ipf_key": 1.0}[k] * ratio
                _place(cur, cur["anchor"], hw)
            LegendItem.model_validate({**cur, "frame": "map"})
        gs.setdefault("legends", {}).setdefault(mid, {})[t] = items
    gs["view_rev"] = int(gs.get("view_rev") or 0) + 1        # the open EBSD tab reloads the view
    project.save_gui_state(gs)
    return {"view": get_view(project, mid, t), "notes": notes}


# ---- export like the Export button ----------------------------------------------------------------------------------
def export_params(project: Project, map_id: str | None = None, tab: str | None = None, **over) -> dict:
    """export.map parameters exactly as the Export button of the EBSD tab builds them from the current view and the
    Export dialog's last choices (format, resolution, region, crop hex edges, overlays, annotations). `over` changes
    single choices: format, res ('native' | 2 | 4 | 8 | 'width' | 'raw' = 1 px per hex point, distorted), width_mm, dpi, region ('map' | 'view' | ROI id),
    crop_hex, overlays (bool), annotations (bool), name."""
    gs = _gs(project)
    mid, t = _map_and_tab(project, gs, map_id, tab)
    c = {**EXPORT_DEFAULTS, **(_get(gs, "export", "map") or {}), **{k: v for k, v in over.items() if v is not None}}
    lp = layer_params(project, gs, mid, t)
    on = _get(gs, "overlays", mid, t)
    overlays = list(on) if isinstance(on, list) else []                 # prior-beta GB off by default (fix 6.8.5 item 14)
    sty = {k: v for k, v in (gs.get("overlay_style") or {}).items() if k in overlays}
    try:
        from . import layers as lay  # noqa: PLC0415
        from .recipe import current_map_step  # noqa: PLC0415

        hexgrid = bool(lay.layout_for(project, mid, current_map_step(project.recipe().steps, mid).id).hex)
    except Exception:  # noqa: BLE001
        hexgrid = False
    prm: dict[str, Any] = {
        "map_id": mid, "layer": lp, "overlays": overlays if c["overlays"] else [], "annotations": bool(c["annotations"]),
        "format": c["format"], "scale_bar": False, "colorbar": False, "legend": False, "title": False,
        "legends": shown_legends(legends_of(gs, mid, t), lp["kind"]), "overlay_style": sty,
        "crop_hex_edges": bool(c.get("crop_hex", False)) and hexgrid}
    if c.get("name"):
        prm["name"] = c["name"]
    res = str(c["res"])
    if c["format"] in ("svg", "pdf"):                 # figures of a width (fix 6.8.3 item 5)
        res = "width"
    if res in ("native", "raw"):
        prm["mode"] = res
    elif res in ("width", "px"):

        prm.update(mode="width", width_mm=float(c["width_mm"]), dpi=int(c["dpi"]))
    else:
        prm.update(mode="scale", scale=int(res))
    view = _get(gs, "view", mid)
    if c["region"] == "view" and view:
        prm["roi"] = (view["x0"], view["y0"], view["x1"], view["y1"])
    elif c["region"] not in ("map", "view"):
        prm["roi_id"] = c["region"]
    return prm


__all__ = ["get_view", "set_view", "export_params", "LegendPatch"]
