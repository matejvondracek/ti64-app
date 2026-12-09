"""Export file names built from what is in the export (fix 6.8.4 item 7-8, report 1028).

    <name>[_repaired]_<KIND>[_GB][_ROI-<roi>|_crop][_<range>][_scale|_scale_directions][_colourbar][_legend]
    [_annotations][_<resolution>].<ext>

_colourbar = the colour bar / colour legend of the map (fix 6.8.8 item 10), _legend = the IPF colour key.

name_parts() lists the parts that APPLY to an export (each with its text and whether it is ticked by default);
build_name() joins the ticked ones and makes the result a safe Windows file name (safe_name). The export dialogs show
one checkbox per applicable part; the export log keeps the original display name.
Examples: JU02_microstructure_IPF_8x_resolution.png, JU02_microstructure_IPF_scale_200_dpi.png,
JU02_microstructure_IPF_GB_scale_directions_legend_annotations_8x_resolution.png,
JU02_microstructure_KAM_scale_colourbar_200_dpi.png
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

# map kinds (layers.LayerKind) -> KIND part: upper-case abbreviations, words with underscores, no IPF direction
KIND_NAMES = {"ipf": "IPF", "phase": "phase_map", "ci": "CI", "iq": "IQ", "fit": "Fit", "prias": "PRIAS",
              "prias_top": "PRIAS_top", "prias_center": "PRIAS_centre", "prias_bottom": "PRIAS_bottom",
              "kam": "KAM", "grod": "GROD", "gos": "GOS", "gnd": "GND", "parent_ipf": "prior_beta_IPF",
              "recon_fit": "recon_fit", "variant": "variant", "packet": "packet",
              # figures (texture / elastic results)
              "pf": "PF", "ipf_figure": "IPF_figure", "E_projection": "E_projection", "E_3D": "E_3D",
              "mosaic": "mosaic", "image": ""}
# units of the colour range of scalar maps
RANGE_UNITS = {"kam": "deg", "grod": "deg", "gos": "deg", "recon_fit": "deg", "fit": "deg", "gnd": "m-2"}
GB_OVERLAYS = ("hagb", "lagb", "interface", "burgers", "beta_gb")
PART_ORDER = ("repaired", "kind", "gb", "region", "range", "scale", "colourbar", "legend", "annotations",
              "resolution")
PART_LABELS = {"repaired": "repaired", "kind": "map kind", "gb": "GB (boundaries)", "region": "ROI / crop",
               "range": "colour range", "scale": "scale bar", "colourbar": "colour bar", "legend": "legend", "annotations": "annotations",
               "resolution": "resolution"}
UNTICKED_BY_DEFAULT = ("range",)
WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
MAX_PATH = 250


@dataclass
class Part:
    key: str
    text: str             # as it appears in the name, without the leading '_'
    default: bool = True


def _num(v: float) -> str:
    return f"{v:.3g}".replace("+", "")


def name_parts(*, kind: str | None = None, repaired: bool = False, gb: bool = False, roi: str | None = None,
               crop: bool = False, clim: tuple[float, float] | None = None, scale_bar: str | None = None,
               colourbar: bool = False, legend: bool = False, annotations: bool = False, fmt: str = "png", res: str | None = None,
               dpi: float | None = None, px_w: float | None = None) -> list[Part]:
    """The parts that apply to this export, in name order. scale_bar: None (none shown) | 'app' | 'mtex' |
    'mtex_axes' (= scale bar with labelled direction arrows); colourbar: the colour bar / colour legend; legend: the
    IPF colour key; res: 'native' | '2' | '4' | '8' | 'raw' | 'width' |
    'px' | '1/2' ... (images); dpi with res 'width' / 'px'."""
    out: list[Part] = []
    if repaired:
        out.append(Part("repaired", "repaired"))
    k = KIND_NAMES.get(kind or "", kind or "")
    if k:
        out.append(Part("kind", k))
    if gb:
        out.append(Part("gb", "GB"))
    if roi:
        out.append(Part("region", roi_part(roi)))
    elif crop:
        out.append(Part("region", "crop"))
    if clim is not None and kind in RANGE_UNITS:
        out.append(Part("range", f"{_num(clim[0])}-{_num(clim[1])}{RANGE_UNITS[kind]}", default=False))
    if scale_bar:
        out.append(Part("scale", "scale_directions" if scale_bar == "mtex_axes" else "scale"))
    if colourbar:
        out.append(Part("colourbar", "colourbar"))
    if legend:
        out.append(Part("legend", "legend"))
    if annotations:
        out.append(Part("annotations", "annotations"))
    r = resolution_text(fmt, res, dpi, px_w)
    if r:
        out.append(Part("resolution", r))
    return out


_ROI_WORD = re.compile(r"^roi(?:[\s_\-]+|$)", re.IGNORECASE)


def roi_part(name: str) -> str:
    """The ROI part of an export name with 'ROI' once (fix 6.8.9 item 5, report 1830): 'ROI-<name>', or the name
    itself when it already starts with ROI ('ROI1' -> 'ROI1'); a leading 'ROI ' word in front of a name that starts
    with ROI again is dropped ('ROI ROI1' -> 'ROI1')."""
    n = str(name).strip()
    while _ROI_WORD.match(n) and n[3:].lstrip(" _-").lower().startswith("roi"):
        n = n[3:].lstrip(" _-")
    return n if n.lower().startswith("roi") else f"ROI-{n}"


def resolution_text(fmt: str, res: str | None, dpi: float | None = None, px_w: float | None = None) -> str:
    """8x_resolution, native_resolution, 200_dpi, 3000px (a typed pixel width), 0.5x_resolution (1/2 of an image);
    nothing for SVG / PDF."""
    if fmt in ("svg", "pdf") or not res:
        return ""
    if res in ("native", "raw"):
        return "native_resolution" if res == "native" else "raw_grid"
    if res in ("2", "4", "8"):
        return f"{res}x_resolution"
    if res.startswith("1/"):
        return f"{1 / float(res[2:]):g}x_resolution"
    if res == "px" and px_w:
        return f"{int(round(px_w))}px"
    if res == "width" and dpi:
        return f"{int(round(dpi))}_dpi"
    return ""


def build_name(name: str, parts: list[Part], ticked: dict[str, bool] | None = None) -> str:
    """Safe stem: <name> + the ticked parts (ticked[key], else the part's default)."""
    t = ticked or {}
    bits = [name] + [p.text for p in parts if t.get(p.key, p.default)]
    return safe_name("_".join(b for b in bits if b))


_GREEK = {"α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "θ": "theta", "λ": "lambda",
          "σ": "sigma", "τ": "tau", "φ": "phi", "ω": "omega", "Δ": "Delta", "Σ": "Sigma", "Ω": "Omega",
          "µ": "u", "μ": "u", "°": "deg", "±": "pm", "×": "x"}


def safe_name(text: str) -> str:
    """Windows-safe file name (no extension): Greek and symbols to words (α alpha, β beta, µ u as a prefix: 50µm ->
    50um, ° deg, ± pm, × x), accents removed (ě -> e), other non-ASCII dropped, every character other than
    A-Z a-z 0-9 . - _ -> _, repeated _ collapsed, _ . - and spaces trimmed at both ends, case kept; reserved names
    (CON, PRN, AUX, NUL, COM1-9, LPT1-9) get _file appended."""
    s = text
    for g, w in _GREEK.items():
        if g in s:
            if g in ("µ", "μ"):
                s = s.replace(g, w)
            else:                       # a word, not a prefix: separate it from letters around it
                s = re.sub(rf"(?<=[A-Za-z0-9]){re.escape(g)}", "_" + g, s)
                s = re.sub(rf"{re.escape(g)}(?=[A-Za-z0-9])", g + "_", s)
                s = s.replace(g, w)
    s = unicodedata.normalize("NFKD", s)
    s = "".join(c for c in s if not unicodedata.combining(c))
    s = s.encode("ascii", "ignore").decode("ascii")
    s = re.sub(r"[^A-Za-z0-9._-]", "_", s)
    s = re.sub(r"_+", "_", s)
    s = s.strip("_.- ")
    if s.split(".")[0].upper() in WIN_RESERVED:
        s += "_file"
    return s or "export"


def fit_path(folder: str | Path, name: str, parts_text: str, ext: str) -> tuple[str, bool]:
    """Stem of <folder>/<name><parts_text><ext> shortened in <name> (not the parts) so the full path is at most
    MAX_PATH characters. Returns (stem, shortened)."""
    room = MAX_PATH - len(str(Path(folder))) - 1 - len(parts_text) - len(ext)
    if len(name) <= room:
        return name + parts_text, False
    return name[:max(room, 1)].rstrip("_.- ") + parts_text, True


def compose(folder: str | Path, name: str, parts: list[Part], ticked: dict[str, bool] | None, ext: str
            ) -> tuple[Path, bool]:
    """The full export path (safe name, at most MAX_PATH characters) and whether <name> was shortened."""
    t = ticked or {}
    nm = safe_name(name)
    tail = build_name("x", parts, t)[1:]          # '_IPF_...' (safe) or '' without parts
    stem, short = fit_path(folder, nm, tail, ext)
    return Path(folder) / (stem + ext), short


def next_free(path: str | Path) -> Path:
    """name.png -> name_2.png; name_2.png -> name_3.png (a trailing _<n> is increased, never name_2_2), skipping
    numbers that are taken."""
    p = Path(path)
    m = re.match(r"^(.*)_(\d+)$", p.stem)
    base, n = (m.group(1), int(m.group(2)) + 1) if m else (p.stem, 2)
    while True:
        c = p.with_name(f"{base}_{n}{p.suffix}")
        if not c.exists():
            return c
        n += 1


def map_parts(layer: dict, *, overlays: list[str] | None, annotations: bool, legends: list[dict] | None,
              region: str | None, roi_name: str | None, crop: bool, fmt: str, res: str | None, dpi: float | None,
              repaired: bool, px_w: float | None = None) -> list[Part]:
    """Parts of a map export (export.map) from what the export will contain."""
    kind = layer.get("kind", "ipf")
    sb = next((i for i in legends or [] if i.get("kind") == "scale_bar"), None)
    cb = any(i.get("kind") == "colorbar" for i in legends or [])
    leg = any(i.get("kind") == "ipf_key" for i in legends or [])
    clim = layer.get("clim")
    return name_parts(kind=kind, repaired=repaired, gb=any(o in GB_OVERLAYS for o in overlays or []),
                      roi=roi_name if region not in (None, "map", "view") else None,
                      crop=region == "view", clim=tuple(clim) if clim else None,
                      scale_bar=(sb.get("style") or "app") if sb else None, colourbar=cb, legend=leg,
                      annotations=annotations,
                      fmt=fmt, res=res, dpi=dpi, px_w=px_w)
