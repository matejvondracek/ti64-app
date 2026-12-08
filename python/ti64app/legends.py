"""Legends drawn ON an exported map / image exactly where the viewer shows them (what you see is what you get):
scale bar, colour bar (value maps) or colour swatches (phase / ID / boundary legends), IPF colour key. Python-only,
shared by export.map (both backends), sem.export and the viewer (/api/ti64/legend.png draws the same picture).

A legend item is anchored to the MAP (frame "map", phase 6.6 fix 2): x, y = its top-left corner as fractions of the
whole map (or image / mosaic) width and height, so it moves with zoom and pan in the viewer and an export of any region
puts it exactly where it sits on the map (in_region() converts to fractions of the exported region). Items saved
before (frame "image") are fractions of the exported image. Raster exports (PNG / TIFF) get the items burnt in; SVG
gets them as embedded images (the map stays vector); PDF gets an overlay page merged on top (pypdf).

Sizes (fix 6.8.2 items 3-5, reports 2017 / 1835 / 1351): every text, arrow, bar thickness and padding is given in
POINTS of the printed figure (LegendStyle.font_pt, default 8 pt) and no longer follows the box width. The printed
figure is the whole map at Settings > figure width (viewer, native / 2x exports) or the exported region at the export
width in mm (width mode, so a point is a true point there). info["pt_um"] = micrometres of the map per point. The box
fits its content; `w` (fraction of the map width) is only the length of the colour bar, the width of the IPF key and
the longest automatic scale bar (at most BAR_FILL of it).
"""
from __future__ import annotations

import base64
import io
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import numpy as np
from pydantic import BaseModel, Field

from .settings import LegendStyle

if TYPE_CHECKING:
    from PIL import Image

LegendKind = Literal["scale_bar", "colorbar", "ipf_key"]
DEFAULTS = {"scale_bar": (0.03, 0.88, 0.22), "colorbar": (0.68, 0.86, 0.28), "ipf_key": (0.80, 0.08, 0.17)}
AxisName = Literal["x", "y", "z"]


class LegendItem(BaseModel):
    kind: LegendKind
    x: float = Field(0.03, description="left edge, fraction of the map (frame 'map') or image width")
    y: float = Field(0.88, description="top edge, fraction of the map or image height")
    w: float = Field(0.2, gt=0, le=50.0, description="colour-bar length / IPF-key width / longest automatic scale "
                                                      "bar box, fraction of the map or image width")
    frame: Literal["map", "image"] = "image"
    # snapping (fix 3.12): the viewer places an anchored item in that corner / edge centre of the map at `margin`
    # (fraction of the map width; None = the view's default) and stores the resulting x / y, so exports need nothing
    # else; auto = w follows the map (AUTO_W), a manual resize switches it off
    anchor: Literal["tl", "tc", "tr", "bl", "bc", "br"] | None = None
    margin: float | None = Field(None, ge=0, le=0.25)
    auto: bool = False
    # scale bar only (phase 6.7 fix 2): style app / mtex / mtex_axes, the bar length in um (None = automatic nice
    # length), box opacity (None = the look's / style's default; kept for views saved before fix 6.8.2)
    style: Literal["app", "mtex", "mtex_axes"] = "app"
    length_um: float | None = Field(None, gt=0)
    opacity: float | None = Field(None, ge=0, le=1)
    # fix 6.8.2: the look (font, size in pt, orientation, title, ticks, box ...; None = Settings default of the kind)
    # and, for 'MTEX with axes', which map axes get an arrow (None = Settings default, x y z)
    look: LegendStyle | None = None
    axes_shown: list[AxisName] | None = None


SCALE_BAR_STYLES = {"app": "App (white box, black bar, label on top)",
                    "mtex": "MTEX simple (dark box, white label and bar)",
                    "mtex_axes": "MTEX with axes (dark box, map axes as arrows, label, bar)"}
BAR_FILL = {"app": 0.8, "mtex": 0.8, "mtex_axes": 0.7}      # longest automatic bar, fraction of `w`
DEFAULT_OPACITY = {"app": 0.88, "mtex": 0.55, "mtex_axes": 0.55}
FONT_CHOICES = ["Times New Roman", "Arial", "Calibri", "Cambria", "Segoe UI", "Helvetica", "DejaVu Sans",
                "DejaVu Serif"]
NUMBER_FORMATS = {"": "automatic (3 significant digits)", ".0f": "0 decimals", ".1f": "1 decimal",
                  ".2f": "2 decimals", ".3f": "3 decimals", ".2e": "scientific"}

AUTO_W = {"scale_bar": 0.22, "colorbar": 0.3, "ipf_key": 0.18}
DEFAULT_ANCHOR = {"scale_bar": "bl", "colorbar": "br", "ipf_key": "tr"}
CORNER_ANCHOR = {"bottom-left": "bl", "bottom-right": "br", "top-left": "tl", "top-right": "tr"}
SS = 3                                                        # drawn SS x larger, then reduced (smooth edges)


def _settings_figure():
    try:
        from .settings import load_settings  # noqa: PLC0415

        return load_settings().figure
    except Exception:  # noqa: BLE001
        return None


def ref_width_in() -> float:
    """Printed width of the whole map in inches for the viewer and pixel exports (Settings > figure width)."""
    fs = _settings_figure()
    return float(getattr(fs, "width_cm", 12.0) or 12.0) / 2.54


def pt_um_for(map_w_um: float, width_in: float | None = None) -> float:
    """Micrometres of the map per point when the map (map_w_um wide) is printed width_in inches wide."""
    return float(map_w_um) / (72.0 * (width_in or ref_width_in()))


def default_look(kind: str) -> LegendStyle:
    """Settings default of a legend kind ('Save as default'), else LegendStyle()."""
    fs = _settings_figure()
    st = (getattr(fs, "legend_styles", None) or {}).get(kind) if fs is not None else None
    if st is not None:
        return st.model_copy()
    # scale bar: 'vertical' = the MTEX layout (axes above the label and the bar)
    return LegendStyle(orientation="vertical") if kind == "scale_bar" else LegendStyle()


def look_of(it: LegendItem) -> LegendStyle:
    lk = it.look.model_copy() if it.look is not None else default_look(it.kind)
    if lk.box_opacity is None and it.opacity is not None:         # views saved before fix 6.8.2
        lk.box_opacity = it.opacity
    return lk


def axes_shown_of(it: LegendItem) -> list[str]:
    if it.axes_shown is not None:
        return list(it.axes_shown)
    fs = _settings_figure()
    return list(getattr(fs, "scale_bar_axes", None) or ["x", "y", "z"])


def default_item(kind: str) -> LegendItem:
    """A new legend item: look from Settings (legend styles), a scale bar also its style / length / corner / opacity
    from Settings > Scale bar."""
    x, y, w = DEFAULTS[kind]
    it = LegendItem(kind=kind, x=x, y=y, w=AUTO_W[kind], frame="map", anchor=DEFAULT_ANCHOR[kind], auto=True,
                    look=default_look(kind))
    if kind == "scale_bar":
        fs = _settings_figure()
        if fs is None:
            return it
        sb = fs.scale_bar_style
        it = it.model_copy(update={"style": sb.style, "length_um": sb.length_um, "opacity": sb.opacity,
                                   "anchor": CORNER_ANCHOR.get(sb.corner, "bl"), "w": AUTO_W[kind] * sb.size,
                                   "auto": abs(sb.size - 1.0) < 1e-9, "axes_shown": list(fs.scale_bar_axes)})
    return it


def default_legends() -> list[dict]:
    """The legends of a NEW map / image view: the Settings scale bar, or none when Settings > Scale bar is 'None'
    (fix 6.8.4 item 6)."""
    fs = _settings_figure()
    if fs is not None and not getattr(fs, "scale_bar", True):
        return []
    return [default_item("scale_bar").model_dump()]


def in_region(items: list[LegendItem] | None, extent: tuple[float, float, float, float],
              region: tuple[float, float, float, float] | None) -> list[LegendItem]:
    """Items as fractions of an exported region. extent = (x0, x1, y0, y1) of the whole map (um or px), region =
    (x0, y0, x1, y1) of the export (None = whole map). Map-anchored items keep their place on the map, so an item
    outside the region is left out; image-frame items are returned unchanged. A region that is the whole map keeps
    the corner anchors (compose() places those boxes by their real size)."""
    out = []
    ex0, ex1, ey0, ey1 = extent
    mw, mh = ex1 - ex0, ey1 - ey0
    for it in items or []:
        whole = region is None or (mw > 0 and mh > 0 and
                                   abs(min(region[0], region[2]) - ex0) < 0.01 * mw and
                                   abs(max(region[0], region[2]) - ex1) < 0.01 * mw and
                                   abs(min(region[1], region[3]) - ey0) < 0.01 * mh and
                                   abs(max(region[1], region[3]) - ey1) < 0.01 * mh)
        if it.frame != "map" or whole:
            out.append(it.model_copy(update={"frame": "image"}))
            continue
        rx0, ry0 = min(region[0], region[2]), min(region[1], region[3])
        rx1, ry1 = max(region[0], region[2]), max(region[1], region[3])
        rw, rh = rx1 - rx0, ry1 - ry0
        if rw <= 0 or rh <= 0:
            continue
        x = (ex0 + it.x * mw - rx0) / rw
        y = (ey0 + it.y * mh - ry0) / rh
        w = it.w * mw / rw
        if x > 1 or y > 1 or y < -1 or x < -1:     # not inside the exported region
            continue
        out.append(it.model_copy(update={"x": x, "y": y, "w": w, "frame": "image", "anchor": None, "auto": False}))
    return out


def _font(px: float):
    from .modules.jeol_strip import _font as jfont  # noqa: PLC0415

    return jfont(max(5.0, px))


MIN_W = 0.03                                                  # smallest `w`, fraction of the map width


def min_scale_bar_w(style: str | None, length_um: float | None, map_width_um: float | None) -> float:
    """Smallest `w` of a scale bar with a typed length (the automatic length is chosen within BAR_FILL of w). Since
    fix 6.8.2 the drawn box fits its content (bar, label, axes at the font size), so this only keeps w consistent
    with a typed bar; the viewer (map_viewer.js) uses the same rule."""
    if not length_um or not map_width_um or map_width_um <= 0:
        return MIN_W
    return min(1.0, max(MIN_W, float(length_um) / BAR_FILL.get(style or "app", 0.8) / float(map_width_um)))


def max_bar_length_um(style: str | None, map_width_um: float | None) -> float | None:
    """Longest typed bar that fits the map: the bar may fill at most BAR_FILL of the map width."""
    if not map_width_um or map_width_um <= 0:
        return None
    return BAR_FILL.get(style or "app", 0.8) * float(map_width_um)


def bar_too_long(style: str | None, length_um: float | None, map_width_um: float | None) -> str | None:
    """None if a typed bar length fits the map, else the message saying the longest that fits (fix 6.8.1 item 6)."""
    mx = max_bar_length_um(style, map_width_um)
    if not length_um or mx is None or float(length_um) <= mx + 1e-9:
        return None
    return (f"a {float(length_um):g} µm scale bar does not fit this map ({float(map_width_um):.1f} µm wide): the "
            f"longest that fits with its label is {mx:.3g} µm ({100 * BAR_FILL.get(style or 'app', 0.8):.0f} % of "
            "the map width). Enter a shorter bar length, or leave it empty for automatic.")


def bar_length(width_px: float, pixel_size_um: float, style: str = "app", length_um: float | None = None
               ) -> tuple[float, float, float]:
    """(bar length um, bar length px, width px) of a scale bar: the typed length, or the largest 1 / 2 / 5 x 10^n um
    that fills at most BAR_FILL of width_px (= w of the item). A typed length longer than that widens it."""
    from .modules.jeol_strip import nice_bar  # noqa: PLC0415

    W = max(24.0, float(width_px))
    fill = BAR_FILL.get(style, 0.8)
    if length_um:
        L, bar = float(length_um), float(length_um) / pixel_size_um
    else:
        L, bar = nice_bar(pixel_size_um, fill * W)
    if bar > fill * W:
        W = bar / fill
    return L, float(bar), W


# ---- fonts and colours ---------------------------------------------------------------------------------------------
@lru_cache(maxsize=64)
def font_path(family: str, bold: bool = False, italic: bool = False) -> str:
    """TrueType file of a font family (matplotlib's font manager; DejaVu when the family is missing)."""
    from matplotlib import font_manager  # noqa: PLC0415

    fp = font_manager.FontProperties(family=[family or "DejaVu Sans", "DejaVu Sans"],
                                     weight="bold" if bold else "normal", style="italic" if italic else "normal")
    return font_manager.findfont(fp, fallback_to_default=True)


def available_fonts() -> list[str]:
    """Every font family installed on this machine (fix 6.8.8 item 10, report 1812): the usual ones of
    FONT_CHOICES first, then all others alphabetically."""
    from matplotlib import font_manager  # noqa: PLC0415

    names = {f.name for f in font_manager.fontManager.ttflist if f.name and not f.name.startswith(".")}
    first = [f for f in FONT_CHOICES if f in names]
    return (first + sorted(names - set(first), key=str.casefold)) or ["DejaVu Sans"]


# MTEX-like colour bar (fix 6.8.8 item 10, report 1812): semi-transparent black box, white text (the text turns white
# by itself on a dark box, _Look)
MTEX_COLORBAR = {"box": True, "box_color": "#000000", "box_opacity": 0.55, "bold": None}


@lru_cache(maxsize=256)
def _pil_font(family: str, bold: bool, italic: bool, px: int):
    from PIL import ImageFont  # noqa: PLC0415

    return ImageFont.truetype(font_path(family, bold, italic), max(1, int(px)))


def _rgb8(c) -> list[int]:
    if isinstance(c, str):
        c = c.lstrip("#")
        return [int(c[i:i + 2], 16) for i in (0, 2, 4)]
    c = list(c)[:3]
    return [int(round(255 * float(v))) if max(c) <= 1.0 else int(v) for v in c]


NAMED = {"white": "#ffffff", "black": "#000000", "grey": "#999999", "gray": "#999999", "dark": "#000000"}


def _box_rgb(lk: LegendStyle, dark: bool) -> tuple[int, int, int]:
    c = (lk.box_color or "").strip().lower()
    c = NAMED.get(c, c)
    if re.fullmatch(r"#[0-9a-f]{6}", c):
        return tuple(_rgb8(c))
    return (0, 0, 0) if dark else (255, 255, 255)


class _Look:
    """A LegendStyle resolved for one legend: fonts, colours, sizes in drawing pixels (k px per point)."""

    def __init__(self, lk: LegendStyle, k: float, serif: bool, dark: bool, opacity_default: float):
        self.lk = lk
        self.k = k
        self.family = lk.font or ("Times New Roman" if serif else "Arial")
        self.bold = serif if lk.bold is None else bool(lk.bold)
        self.f = lk.font_pt * k                                # em size, px
        self.g = self.f / 3                                     # MTEX scaleBar gap (text height / 3)
        self.pad = (lk.padding_pt * k) if lk.padding_pt is not None else self.g
        self.box = lk.box
        self.box_rgb = _box_rgb(lk, dark)
        op = opacity_default if lk.box_opacity is None else float(lk.box_opacity)
        self.box_a = int(round(255 * op))
        if lk.box and op >= 0.3:
            lum = 0.299 * self.box_rgb[0] + 0.587 * self.box_rgb[1] + 0.114 * self.box_rgb[2]
            light = lum < 128
        else:
            light = dark
        self.fg = (255, 255, 255, 255) if light else (0, 0, 0, 255)
        self.outline = (20, 20, 20, 255) if light else (255, 255, 255, 255)

    def font(self, scale: float = 1.0, italic: bool = False):
        return _pil_font(self.family, self.bold, italic, int(round(self.f * scale)))

    def fmt(self, v: float) -> str:
        f = self.lk.number_format
        if f:
            try:
                return format(float(v), f)
            except (ValueError, TypeError):
                pass
        return f"{float(v):.3g}"


def _text_w(font, s: str) -> float:
    from PIL import ImageDraw, Image  # noqa: PLC0415

    return ImageDraw.Draw(Image.new("L", (1, 1))).textlength(s, font=font)


def _cap(font) -> float:
    b = font.getbbox("H", anchor="ls")
    return float(-b[1])


def _boxed(content: "Image.Image", L: _Look, rounded: bool) -> "Image.Image":
    """content (RGBA) on its box: padding on every side, box colour / opacity, rounded corners for the app style."""
    from PIL import Image, ImageDraw  # noqa: PLC0415

    p = int(round(L.pad))
    W, H = content.width + 2 * p, content.height + 2 * p
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if L.box:
        d = ImageDraw.Draw(im)
        fill = tuple(L.box_rgb) + (L.box_a,)
        if rounded:
            d.rounded_rectangle([0, 0, W - 1, H - 1], radius=int(round(L.f * 0.35)), fill=fill)
        else:
            d.rectangle([0, 0, W - 1, H - 1], fill=fill)
    im.alpha_composite(content, (p, p))
    return im


def _reduce(im: "Image.Image") -> "Image.Image":
    from PIL import Image  # noqa: PLC0415

    return im.resize((max(1, int(round(im.width / SS))), max(1, int(round(im.height / SS)))),
                     Image.Resampling.LANCZOS)


def _stack(parts: list["Image.Image"], gap: float, vertical: bool, align: str = "c") -> "Image.Image":
    """Parts (RGBA) one below the other (vertical) or side by side, centred, gap px apart."""
    from PIL import Image  # noqa: PLC0415

    parts = [p for p in parts if p is not None and p.width > 0 and p.height > 0]
    if not parts:
        return Image.new("RGBA", (1, 1), (0, 0, 0, 0))
    g = int(round(gap))
    if vertical:
        W = max(p.width for p in parts)
        H = sum(p.height for p in parts) + g * (len(parts) - 1)
        im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        y = 0
        for p in parts:
            x = (W - p.width) // 2 if align == "c" else 0
            im.alpha_composite(p, (x, y))
            y += p.height + g
        return im
    W = sum(p.width for p in parts) + g * (len(parts) - 1)
    H = max(p.height for p in parts)
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    x = 0
    for p in parts:
        im.alpha_composite(p, (x, (H - p.height) // 2))
        x += p.width + g
    return im


def _crop_ink(im: "Image.Image") -> "Image.Image":
    b = im.getchannel("A").getbbox()
    return im.crop(b) if b else im


# ---- scale bar -----------------------------------------------------------------------------------------------------
def _arrow(d, x0: float, y0: float, x1: float, y1: float, shaft: float, head_l: float, head_w: float, fill) -> None:
    """Filled arrow from (x0, y0) to its tip (x1, y1)."""
    n = math.hypot(x1 - x0, y1 - y0) or 1.0
    ux, uy = (x1 - x0) / n, (y1 - y0) / n
    bx, by = x1 - ux * head_l, y1 - uy * head_l
    px, py = -uy, ux
    s = shaft / 2
    d.polygon([(x0 + px * s, y0 + py * s), (bx + px * s, by + py * s), (bx - px * s, by - py * s),
               (x0 - px * s, y0 - py * s)], fill=fill)
    h = head_w / 2
    d.polygon([(x1, y1), (bx + px * h, by + py * h), (bx - px * h, by - py * h)], fill=fill)


def _triad(L: _Look, labels: list[str], shown: list[str], z_into: bool) -> "Image.Image | None":
    """The map axes of 'MTEX with axes' at the font size: z as a circled cross (into the page) / dot, x as an arrow
    to the right, y as an arrow down, each labelled; only the axes in `shown` (fix 6.8.2 item 5)."""
    from PIL import Image, ImageDraw  # noqa: PLC0415

    shown = [a for a in ("x", "y", "z") if a in shown]
    if not shown:
        return None
    f = L.f
    lx, ly, lz = (list(labels or []) + ["x", "y", "z"][len(labels or []):])[:3]
    S = int(round(12 * f))
    im = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    ox = oy = S / 2
    fg = L.fg
    r = 0.45 * f if "z" in shown else 0.0
    lw = max(1, int(round(0.07 * f)))
    font = _pil_font(L.family, False, False, int(round(L.f)))      # axis letters regular, as MTEX
    cap = _cap(font)
    if "z" in shown:
        d.ellipse([ox - r, oy - r, ox + r, oy + r], outline=fg, width=lw)
        if z_into:                                   # circled cross: z into the page
            e = r * 0.70
            d.line([ox - e, oy - e, ox + e, oy + e], fill=fg, width=lw)
            d.line([ox - e, oy + e, ox + e, oy - e], fill=fg, width=lw)
        else:                                        # circled dot: out of the page
            e = r * 0.22
            d.ellipse([ox - e, oy - e, ox + e, oy + e], fill=fg)
        d.text((ox - r - 0.12 * f, oy - r * 0.35), lz, fill=fg, font=font, anchor="rs")
    A, sh, hl, hw = 1.45 * f, 0.22 * f, 0.42 * f, 0.6 * f
    s0 = r + 0.15 * f if r else 0.0
    if "x" in shown:
        _arrow(d, ox + s0, oy, ox + s0 + A, oy, sh, hl, hw, fg)
        d.text((ox + s0 + A + 0.2 * f, oy + cap / 2), lx, fill=fg, font=font, anchor="ls")
    if "y" in shown:
        _arrow(d, ox, oy + s0, ox, oy + s0 + A, sh, hl, hw, fg)
        d.text((ox, oy + s0 + A + 0.25 * f + cap), ly, fill=fg, font=font, anchor="ms")
    return _crop_ink(im)


def _label_parts(L_um: float, mtex: bool) -> list[tuple[str, bool]]:
    """'25 µm' as MTEX writes it ($\\mu$m): the number and unit bold, the µ italic."""
    from .modules.jeol_strip import bar_label  # noqa: PLC0415

    s = bar_label(L_um)
    if mtex and s.endswith("µm"):
        return [(s[:-2], False), ("µ", True), ("m", False)]
    return [(s, False)]


def _label_image(L: _Look, parts: list[tuple[str, bool]]) -> "Image.Image":
    from PIL import Image, ImageDraw  # noqa: PLC0415

    fonts = [L.font(1.0, it) for _, it in parts]
    widths = [_text_w(f, t) for (t, _), f in zip(parts, fonts)]
    asc = max(-f.getbbox(t, anchor="ls")[1] for (t, _), f in zip(parts, fonts))
    desc = max(max(0.0, f.getbbox(t, anchor="ls")[3]) for (t, _), f in zip(parts, fonts))
    W, H = int(math.ceil(sum(widths))) + 2, int(math.ceil(asc + desc)) + 2
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    x = 1.0
    for (t, _), f, w in zip(parts, fonts, widths):
        d.text((x, 1 + asc), t, fill=L.fg, font=f, anchor="ls")
        x += w
    return im


def scale_bar_image(width_px: float, pixel_size_um: float, style: str = "app", length_um: float | None = None,
                    opacity: float | None = None, axes: list[str] | tuple[str, ...] | None = None,
                    z_into: bool = True, *, look: LegendStyle | None = None, axes_shown: list[str] | None = None,
                    pt_um: float | None = None) -> "Image.Image":
    """Scale bar (phase 6.7 fix 2; sizes in points since fix 6.8.2), the same picture for both backends, the viewer
    and every export resolution:
      app        white rounded box, black bar, label on top (sans serif)
      mtex       as MTEX 7 scaleBar: semi-transparent dark box, white bold serif label '25 µm' above a white bar
      mtex_axes  as MTEX with the reference frame: the map axes first (z circled cross / dot, x arrow right, y arrow
                 down, labelled with the map sheet's axes; only `axes_shown`), then the label and the bar
    width_px = `w` of the item in pixels (the automatic bar fills at most BAR_FILL of it); pixel_size_um = um per output
    pixel; pt_um = um of the map per point (None: the map is width_px / AUTO_W wide at Settings > figure width).
    Layout as MTEX's scaleBar: gap = font size / 3, bar as thick as the gap, label one gap above it, box padding one
    gap (LegendStyle.padding_pt overrides)."""
    style = style if style in BAR_FILL else "app"
    lk = look.model_copy() if look is not None else default_look("scale_bar")
    if lk.box_opacity is None and opacity is not None:
        lk.box_opacity = float(opacity)
    if pt_um is None:
        pt_um = pt_um_for(float(width_px) * pixel_size_um / AUTO_W["scale_bar"])
    k = pt_um / pixel_size_um * SS                             # drawing px per point
    mtex = style != "app"
    L = _Look(lk, k, serif=mtex, dark=mtex, opacity_default=DEFAULT_OPACITY[style])
    Lum, bar, _ = bar_length(width_px, pixel_size_um, style, length_um)
    from PIL import Image, ImageDraw  # noqa: PLC0415

    bar_px = bar * SS
    th = max(1.0, L.g)
    bar_im = Image.new("RGBA", (int(math.ceil(bar_px)) + 2, int(math.ceil(th)) + 2), (0, 0, 0, 0))
    db = ImageDraw.Draw(bar_im)
    db.rectangle([1, 1, 1 + bar_px - 1, 1 + th - 1], fill=L.fg,
                 outline=L.outline if mtex else None, width=max(1, int(round(0.02 * L.f))) if mtex else 0)
    lab = _label_image(L, _label_parts(Lum, mtex)) if lk.title else None
    blocks = [lab, bar_im] if lk.title_pos == "top" else [bar_im, lab]
    core = _stack(blocks, L.g, True)
    if style == "mtex_axes":
        tri = _triad(L, list(axes or []), axes_shown if axes_shown is not None else ["x", "y", "z"], z_into)
        if tri is not None:                          # vertical (MTEX): axes above label and bar; horizontal: left
            vert = lk.orientation == "vertical"
            core = _stack([tri, core], L.g if vert else 2 * L.g, vert)
    return _reduce(_boxed(core, L, rounded=not mtex))


# ---- colour bar / swatches -----------------------------------------------------------------------------------------
def _title_image(L: _Look, text: str) -> "Image.Image | None":
    text = (text or "").strip()
    if not text or not L.lk.title:
        return None
    return _label_image(L, [(text, False)])


def colorbar_image(width_px: float, info: dict, *, look: LegendStyle | None = None, pixel_size_um: float | None = None
                   ) -> "Image.Image | None":
    """Colour bar (info: colorbar = (k, 3|4) uint8 or hex list, clim, colorbar_label) of length width_px, or colour
    swatches (info: legend = [(label, rgb 0..1 or hex)], legend_title) - with the look's font size, orientation,
    title, ticks, number format, box and padding (fix 6.8.2 item 4)."""
    from PIL import Image, ImageDraw  # noqa: PLC0415

    lk = look or default_look("colorbar")
    pt_um = info.get("pt_um")
    if pt_um and pixel_size_um:
        k = pt_um / pixel_size_um * SS
    else:                                               # no scale known: the font follows the old 'w / 22' rule
        k = max(6.0, float(width_px) / 22) / lk.font_pt * SS
    L = _Look(lk, k, serif=False, dark=False, opacity_default=0.88)
    stops = info.get("colorbar")
    legend = info.get("legend") or []
    vertical = lk.orientation == "vertical"

    def swatches(vert: bool) -> "Image.Image":
        font = L.font()
        cap = _cap(font)
        sw = 1.2 * L.f
        items = []
        for lab, c in legend:
            tw = _text_w(font, str(lab))
            x0 = 0.0 if c is None else sw + 0.5 * L.f                # rgb None: a text-only row
            it = Image.new("RGBA", (int(math.ceil(x0 + tw)) + 2, int(math.ceil(1.0 * L.f)) + 2), (0, 0, 0, 0))
            d = ImageDraw.Draw(it)
            if c is not None:
                y0 = (it.height - 0.85 * L.f) / 2
                d.rectangle([0, y0, sw, y0 + 0.85 * L.f], fill=tuple(_rgb8(c)) + (255,), outline=(90, 90, 90, 255),
                            width=max(1, int(round(0.05 * L.f))))
            d.text((x0, it.height / 2 + cap / 2), str(lab), fill=L.fg, font=font, anchor="ls")
            items.append(it)
        if vert:
            return _stack(items, 0.35 * L.f, True, align="l")
        rows = [_stack(items[i:i + 4], L.f, False) for i in range(0, len(items), 4)]   # horizontal: 4 per row
        return _stack(rows, 0.35 * L.f, True, align="l")

    if stops is not None and len(stops) and info.get("clim"):
        cols = np.array([_rgb8(c) for c in stops], np.uint8)
        lo, hi = (float(v) for v in info["clim"])
        n = max(2, int(lk.ticks))
        vals = np.linspace(lo, hi, n)
        font = L.font()
        cap = _cap(font)
        Lb = max(4 * L.f, float(width_px) * SS)              # bar length
        t = 1.1 * L.f                                         # bar thickness
        tick = 0.3 * L.f
        texts = [L.fmt(v) for v in vals]
        tw = [_text_w(font, s) for s in texts]
        if not vertical:
            left, right = tw[0] / 2, tw[-1] / 2
            W = int(math.ceil(left + Lb + right)) + 2
            H = int(math.ceil(t + tick + L.g + cap + 0.25 * L.f)) + 2
            im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            idx = np.linspace(0, len(cols) - 1, max(1, int(round(Lb)))).round().astype(int)
            strip = np.repeat(cols[idx][None, :, :3], max(1, int(round(t))), axis=0)
            im.paste(Image.fromarray(np.ascontiguousarray(strip), "RGB"), (int(round(left)), 0))
            d = ImageDraw.Draw(im)
            lw = max(1, int(round(0.06 * L.f)))
            d.rectangle([left, 0, left + Lb - 1, t - 1], outline=L.fg, width=lw)
            for v, s in zip(vals, texts):
                x = left + (v - lo) / (hi - lo if hi != lo else 1) * (Lb - 1)
                d.line([x, t, x, t + tick], fill=L.fg, width=lw)
                d.text((x, t + tick + L.g + cap), s, fill=L.fg, font=font, anchor="ms")
        else:
            W = int(math.ceil(t + tick + L.g + max(tw))) + 2
            top = cap / 2
            H = int(math.ceil(Lb + cap)) + 2
            im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            idx = np.linspace(len(cols) - 1, 0, max(1, int(round(Lb)))).round().astype(int)    # high values on top
            strip = np.repeat(cols[idx][:, None, :3], max(1, int(round(t))), axis=1)
            im.paste(Image.fromarray(np.ascontiguousarray(strip), "RGB"), (0, int(round(top))))
            d = ImageDraw.Draw(im)
            lw = max(1, int(round(0.06 * L.f)))
            d.rectangle([0, top, t - 1, top + Lb - 1], outline=L.fg, width=lw)
            for v, s in zip(vals, texts):
                y = top + (1 - (v - lo) / (hi - lo if hi != lo else 1)) * (Lb - 1)
                d.line([t, y, t + tick, y], fill=L.fg, width=lw)
                d.text((t + tick + L.g, y + cap / 2), s, fill=L.fg, font=font, anchor="ls")
        title = _title_image(L, lk.title_text or info.get("colorbar_label") or "")
        parts = [title, im] if lk.title_pos == "top" else [im, title]
        if legend:                                    # rows of a value map (e.g. untransformed alpha on the fit map)
            parts.append(swatches(True))
        return _reduce(_boxed(_stack(parts, L.g, True), L, rounded=True))
    if legend:
        body = swatches(vertical)
        title = _title_image(L, lk.title_text or info.get("legend_title") or "")
        parts = [title, body] if lk.title_pos == "top" else [body, title]
        return _reduce(_boxed(_stack(parts, L.g, True), L, rounded=True))
    return None


# ---- IPF key -------------------------------------------------------------------------------------------------------
def key_image(width_px: float, pngs: list[str | Path], *, look: LegendStyle | None = None,
              pt_um: float | None = None, pixel_size_um: float | None = None) -> "Image.Image | None":
    """IPF colour key(s) (backend-rendered PNGs) side by side (horizontal) or stacked (vertical), scaled to width_px,
    on a box with the look's colour, opacity and padding, with an optional title (look.title_text)."""
    from PIL import Image  # noqa: PLC0415

    ims = [Image.open(p).convert("RGBA") for p in pngs if p and Path(p).is_file()]
    if not ims:
        return None
    lk = look or default_look("ipf_key")
    k = (pt_um / pixel_size_um * SS) if (pt_um and pixel_size_um) else max(6.0, float(width_px) / 22) / lk.font_pt * SS
    L = _Look(lk, k, serif=False, dark=False, opacity_default=1.0)
    vertical = lk.orientation == "vertical"
    gap = 0.5 * L.f
    W0 = (max(i.width for i in ims) if vertical else sum(i.width for i in ims) + gap * (len(ims) - 1))
    target = max(24.0, float(width_px)) * SS
    s = target / max(W0, 1)
    scaled = [i.resize((max(1, int(round(i.width * s))), max(1, int(round(i.height * s)))), Image.Resampling.LANCZOS)
              for i in ims]
    body = _stack(scaled, gap, vertical)
    title = _title_image(L, lk.title_text) if lk.title_text else None
    parts = [title, body] if lk.title_pos == "top" else [body, title]
    return _reduce(_boxed(_stack(parts, L.g, True), L, rounded=False))


# ---- items ---------------------------------------------------------------------------------------------------------
def item_image(it: LegendItem, image_w: int, pixel_size_um: float | None, info: dict) -> "Image.Image | None":
    """The picture of one legend item for an output image_w pixels wide (it.w is a fraction of that width),
    pixel_size_um = um of the map per output pixel, info['pt_um'] = um of the map per point."""
    wpx = it.w * image_w
    lk = look_of(it)
    pt_um = info.get("pt_um")
    if pt_um is None and pixel_size_um:
        pt_um = pt_um_for(image_w * pixel_size_um)
    if it.kind == "scale_bar":
        return scale_bar_image(wpx, pixel_size_um, it.style, it.length_um, None, info.get("axes"),
                               look=lk, axes_shown=axes_shown_of(it), pt_um=pt_um) if pixel_size_um else None
    if it.kind == "colorbar":
        return colorbar_image(wpx, {**info, "pt_um": pt_um}, look=lk, pixel_size_um=pixel_size_um)
    return key_image(wpx, info.get("ipf_key_pngs") or [], look=lk, pt_um=pt_um, pixel_size_um=pixel_size_um)


def place(it: LegendItem, W: int, H: int, w: int, h: int, map_w: float | None = None) -> tuple[int, int]:
    """Top-left pixel of a w x h legend picture on a W x H image: an anchored item (whole-map exports) in its corner /
    edge centre at its margin (fraction of the map width, default 0.02), else at x / y; kept inside the image."""
    if it.anchor:
        m = (0.02 if it.margin is None else float(it.margin)) * (map_w or W)
        a = it.anchor
        x = m if a[1] == "l" else (W - m - w if a[1] == "r" else (W - w) / 2)
        y = m if a[0] == "t" else H - m - h
    else:
        x = min(max(it.x, 0.0), 1.0) * W
        y = min(max(it.y, 0.0), 1.0) * H
    x = min(max(0, int(round(x))), max(0, W - w))
    y = min(max(0, int(round(y))), max(0, H - h))
    return x, y


def compose(img, items: list[LegendItem], pixel_size_um: float | None, info: dict):
    """Burn the legend items into a PIL image (RGB / RGBA / L); returns the new image (same mode)."""
    from PIL import Image  # noqa: PLC0415

    if not items:
        return img
    mode = img.mode
    base = img.convert("RGBA")
    for it in items:
        li = item_image(it, base.width, pixel_size_um, info)
        if li is None:
            continue
        x, y = place(it, base.width, base.height, li.width, li.height)
        layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
        layer.paste(li, (x, y))
        base = Image.alpha_composite(base, layer)
    if mode in ("RGB", "L"):
        return base.convert(mode)
    return base


def compose_array(arr: np.ndarray, items: list[LegendItem], pixel_size_um: float | None, info: dict) -> np.ndarray:
    from PIL import Image  # noqa: PLC0415

    if not items:
        return arr
    im = Image.fromarray(np.ascontiguousarray(arr))
    return np.asarray(compose(im, items, pixel_size_um, info))


def compose_svg(path: Path, items: list[LegendItem], pixel_size_um: float | None, info: dict) -> None:
    """Insert the legend items into an SVG file as embedded PNG images (the drawing stays vector)."""
    s = Path(path).read_text(encoding="utf-8")
    m = re.search(r'viewBox="([-\d.eE ]+)"', s)
    if not m:
        return
    vx, vy, vw, vh = (float(v) for v in m.group(1).split())
    render_w = 2000                              # legend images rendered at 2000 px per image width
    k = vw / render_w                            # SVG units per legend pixel
    parts = []
    for it in items:
        # pixel_size_um = um per SVG unit of the map -> um per legend pixel
        li = item_image(it, render_w, pixel_size_um * k if pixel_size_um else None, info)
        if li is None:
            continue
        buf = io.BytesIO()
        li.save(buf, "PNG")
        px, py = place(it, render_w, int(round(render_w * vh / vw)), li.width, li.height)
        w, h = li.width * k, li.height * k
        x, y = vx + px * k, vy + py * k
        parts.append(f'<image x="{x:.3f}" y="{y:.3f}" width="{w:.3f}" height="{h:.3f}" '
                     f'xlink:href="data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}"/>')
    if not parts:
        return
    if "xmlns:xlink" not in s[:2000]:
        s = s.replace("<svg ", '<svg xmlns:xlink="http://www.w3.org/1999/xlink" ', 1)
    i = s.rfind("</svg>")
    Path(path).write_text(s[:i] + "\n".join(parts) + "\n" + s[i:], encoding="utf-8")


def compose_pdf(path: Path, items: list[LegendItem], pixel_size_um_per_pt: float | None, info: dict) -> None:
    """Merge an overlay page with the legend items onto page 1 of a PDF (pypdf). pixel_size_um_per_pt = um per
    PDF point of the map."""
    from pypdf import PdfReader, PdfWriter  # noqa: PLC0415

    reader = PdfReader(str(path))
    W, H = float(reader.pages[0].mediabox.width), float(reader.pages[0].mediabox.height)
    render_w = 2000
    k = W / render_w                                 # points per legend pixel
    import matplotlib  # noqa: PLC0415

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # noqa: PLC0415

    fig = plt.figure(figsize=(W / 72, H / 72))
    n = 0
    for it in items:
        li = item_image(it, render_w, pixel_size_um_per_pt * k if pixel_size_um_per_pt else None, info)
        if li is None:
            continue
        px, py = place(it, render_w, int(round(render_w * H / W)), li.width, li.height)
        w, h = li.width * k, li.height * k
        x, y = px * k, py * k
        ax = fig.add_axes([x / W, 1 - (y + h) / H, w / W, h / H])
        ax.imshow(np.asarray(li), interpolation="lanczos")
        ax.set_axis_off()
        n += 1
    if n == 0:
        plt.close(fig)
        return
    buf = io.BytesIO()
    fig.savefig(buf, format="pdf", transparent=True, metadata={"CreationDate": None, "ModDate": None})
    plt.close(fig)
    over = PdfReader(io.BytesIO(buf.getvalue())).pages[0]
    # pypdf 7: merge on a page that belongs to a writer (a reader page can no longer be changed)
    w = PdfWriter(clone_from=reader)
    w.pages[0].merge_page(over)
    data = io.BytesIO()
    w.write(data)
    Path(path).write_bytes(data.getvalue())


def describe(items: list[LegendItem]) -> list[dict]:
    return [it.model_dump() for it in items]
