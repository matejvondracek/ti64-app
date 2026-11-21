"""Legends drawn ON an exported map / image exactly where the viewer shows them (what you see is what you get):
scale bar, colour bar (value maps) or colour swatches (phase / ID maps), IPF colour key. Python-only, shared by
export.map (both backends) and sem.export.

A legend item is anchored to the MAP (frame "map", phase 6.6 fix 2): x, y = its top-left corner and w = its width as
fractions of the whole map (or image / mosaic) width and height, so it moves and scales with zoom and pan in the
viewer and an export of any region puts it exactly where it sits on the map (in_region() converts to fractions of
the exported region). Items saved before (frame "image") are fractions of the exported image. Raster exports
(PNG / TIFF) get the items burnt in; SVG gets them as embedded images (the map stays vector); PDF gets an overlay
page merged on top (pypdf).
"""
from __future__ import annotations

import base64
import io
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Literal

import numpy as np
from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from PIL import Image

LegendKind = Literal["scale_bar", "colorbar", "ipf_key"]
DEFAULTS = {"scale_bar": (0.03, 0.88, 0.22), "colorbar": (0.68, 0.86, 0.28), "ipf_key": (0.80, 0.08, 0.17)}


class LegendItem(BaseModel):
    kind: LegendKind
    x: float = Field(0.03, description="left edge, fraction of the map (frame 'map') or image width")
    y: float = Field(0.88, description="top edge, fraction of the map or image height")
    w: float = Field(0.2, gt=0, le=50.0, description="width, fraction of the map or image width")
    frame: Literal["map", "image"] = "image"
    # snapping (fix 3.12): the viewer places an anchored item in that corner / edge centre of the map at `margin`
    # (fraction of the map width; None = the view's default) and stores the resulting x / y / w, so exports need
    # nothing else; auto = width follows the map (AUTO_W), a manual resize switches it off
    anchor: Literal["tl", "tc", "tr", "bl", "bc", "br"] | None = None
    margin: float | None = Field(None, ge=0, le=0.25)
    auto: bool = False
    # scale bar only (phase 6.7 fix 2, report 1925_idea): style app / mtex / mtex_axes (SCALE_BAR_STYLES), the bar
    # length in um (None = automatic nice length) and the box opacity (None = the style's default)
    style: Literal["app", "mtex", "mtex_axes"] = "app"
    length_um: float | None = Field(None, gt=0)
    opacity: float | None = Field(None, ge=0, le=1)


SCALE_BAR_STYLES = {"app": "App (white box, black bar, label on top)",
                    "mtex": "MTEX simple (dark box, white label and bar)",
                    "mtex_axes": "MTEX with axes (dark box, map axes as arrows, label, bar)"}
BAR_FILL = {"app": 0.8, "mtex": 0.8, "mtex_axes": 0.7}      # longest automatic bar, fraction of the box width
DEFAULT_OPACITY = {"app": 0.88, "mtex": 0.55, "mtex_axes": 0.55}


AUTO_W = {"scale_bar": 0.22, "colorbar": 0.3, "ipf_key": 0.18}
DEFAULT_ANCHOR = {"scale_bar": "bl", "colorbar": "br", "ipf_key": "tr"}


CORNER_ANCHOR = {"bottom-left": "bl", "bottom-right": "br", "top-left": "tl", "top-right": "tr"}


def default_item(kind: str) -> LegendItem:
    """A new legend item; a scale bar starts from Settings > Scale bar (style, length, corner, size, opacity)."""
    x, y, w = DEFAULTS[kind]
    it = LegendItem(kind=kind, x=x, y=y, w=AUTO_W[kind], frame="map", anchor=DEFAULT_ANCHOR[kind], auto=True)
    if kind == "scale_bar":
        try:
            from .settings import load_settings  # noqa: PLC0415

            sb = load_settings().figure.scale_bar_style
        except Exception:  # noqa: BLE001
            return it
        it = it.model_copy(update={"style": sb.style, "length_um": sb.length_um, "opacity": sb.opacity,
                                   "anchor": CORNER_ANCHOR.get(sb.corner, "bl"), "w": AUTO_W[kind] * sb.size,
                                   "auto": abs(sb.size - 1.0) < 1e-9})
    return it


def in_region(items: list[LegendItem] | None, extent: tuple[float, float, float, float],
              region: tuple[float, float, float, float] | None) -> list[LegendItem]:
    """Items as fractions of an exported region. extent = (x0, x1, y0, y1) of the whole map (um or px), region =
    (x0, y0, x1, y1) of the export (None = whole map). Map-anchored items keep their place on the map, so an item
    outside the region is left out; image-frame items are returned unchanged."""
    out = []
    ex0, ex1, ey0, ey1 = extent
    for it in items or []:
        if it.frame != "map" or region is None:
            out.append(it.model_copy(update={"frame": "image"}))
            continue
        rx0, ry0, rx1, ry1 = min(region[0], region[2]), min(region[1], region[3]), max(region[0], region[2]),             max(region[1], region[3])
        mw, mh, rw, rh = ex1 - ex0, ey1 - ey0, rx1 - rx0, ry1 - ry0
        if rw <= 0 or rh <= 0:
            continue
        x = (ex0 + it.x * mw - rx0) / rw
        y = (ey0 + it.y * mh - ry0) / rh
        w = it.w * mw / rw
        if x + w < 0 or x > 1 or y > 1 or y < -1 or w > 1:   # not inside the exported region / larger than it
            continue
        out.append(it.model_copy(update={"x": x, "y": y, "w": w, "frame": "image", "anchor": None, "auto": False}))
    return out


def _font(px: float):
    from .modules.jeol_strip import _font as jfont  # noqa: PLC0415

    return jfont(max(5.0, px))


MIN_W = 0.03                                                  # smallest legend box, fraction of the map width


def min_scale_bar_w(style: str | None, length_um: float | None, map_width_um: float | None) -> float:
    """Smallest scale-bar box (fraction of the map width) that still holds a typed bar length and its label: the bar
    may fill at most BAR_FILL of the box (fix 6.8.1 item 6, report 0949). The viewer (map_viewer.js) uses the same
    rule while the box is resized."""
    if not length_um or not map_width_um or map_width_um <= 0:
        return MIN_W
    return min(1.0, max(MIN_W, float(length_um) / BAR_FILL.get(style or "app", 0.8) / float(map_width_um)))


def max_bar_length_um(style: str | None, map_width_um: float | None) -> float | None:
    """Longest typed bar that fits the map: the bar may fill at most BAR_FILL of a box as wide as the map."""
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
    """(bar length um, bar length px, box width px) of a scale bar: the typed length, or the largest 1 / 2 / 5 x 10^n
    um that fills at most BAR_FILL of the box. A typed length longer than that widens the box (never clipped). The
    viewer (map_viewer.js) uses the same rule."""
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


def _serif(px: float, italic: bool = False):
    """Bold serif (Times New Roman, as MTEX's TeX labels; DejaVu Serif where Times is missing) whose capital H is px
    high."""
    from PIL import ImageFont  # noqa: PLC0415

    cands = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts" / ("timesbi.ttf" if italic else "timesbd.ttf")]
    try:
        import matplotlib  # noqa: PLC0415

        cands.append(Path(matplotlib.get_data_path()) / "fonts" / "ttf"
                     / ("DejaVuSerif-BoldItalic.ttf" if italic else "DejaVuSerif-Bold.ttf"))
    except Exception:  # noqa: BLE001
        pass
    path = next((str(c) for c in cands if c.is_file()), None)
    if path is None:
        return _font(px)
    size = max(6, int(round(px / 0.66)))
    for _ in range(6):
        f = ImageFont.truetype(path, size)
        b = f.getbbox("H")
        h = b[3] - b[1]
        if abs(h - px) < 0.6:
            break
        size = max(6, int(round(size * px / max(h, 1))))
    return ImageFont.truetype(path, size)


def _label_parts(L_um: float) -> list[tuple[str, bool]]:
    """'25 µm' as MTEX writes it ($\\mu$m): the number and unit bold, the µ bold italic."""
    from .modules.jeol_strip import bar_label  # noqa: PLC0415

    s = bar_label(L_um)
    if s.endswith("µm"):
        return [(s[:-2], False), ("µ", True), ("m", False)]
    return [(s, False)]


def _draw_label(d, cx: float, baseline: float, parts: list[tuple[str, bool]], cap: float, fill) -> None:
    fonts = [_serif(cap, it) for _, it in parts]
    widths = [d.textlength(t, font=f) for (t, _), f in zip(parts, fonts)]
    x = cx - sum(widths) / 2
    for (t, _), f, w in zip(parts, fonts, widths):
        d.text((x, baseline), t, fill=fill, font=f, anchor="ls")
        x += w


def _arrow(d, x0: float, y0: float, x1: float, y1: float, shaft: float, head_l: float, head_w: float, fill) -> None:
    """Filled arrow from (x0, y0) to its tip (x1, y1) (horizontal or vertical)."""
    import math  # noqa: PLC0415

    n = math.hypot(x1 - x0, y1 - y0) or 1.0
    ux, uy = (x1 - x0) / n, (y1 - y0) / n
    bx, by = x1 - ux * head_l, y1 - uy * head_l
    px, py = -uy, ux
    s = shaft / 2
    d.polygon([(x0 + px * s, y0 + py * s), (bx + px * s, by + py * s), (bx - px * s, by - py * s),
               (x0 - px * s, y0 - py * s)], fill=fill)
    h = head_w / 2
    d.polygon([(x1, y1), (bx + px * h, by + py * h), (bx - px * h, by - py * h)], fill=fill)


def scale_bar_image(width_px: int, pixel_size_um: float, style: str = "app", length_um: float | None = None,
                    opacity: float | None = None, axes: list[str] | tuple[str, ...] | None = None,
                    z_into: bool = True) -> "Image.Image":
    """Scale bar of one of three styles (phase 6.7 fix 2, report 1925_idea), the same picture for both backends, the
    viewer and every export resolution (all sizes follow the box width):
      app        white rounded box, black bar of a nice length (<= 80 % of the box), label on top (sans serif)
      mtex       as MTEX 7 (data/reference/JU/JU_IPF_map.png): semi-transparent dark box, white bold serif label
                 '25 µm' above a white bar with a thin dark outline
      mtex_axes  as data/reference/JU04/scalebar_with_axes_MTEX_example.png: the map axes first - z as a circled
                 cross (into the page) or dot (out of it) with its label, x as a white arrow to the right, y as a
                 white arrow down, each labelled (axes = [x, y, z] labels of the map sheet, default x y z) - then
                 the label and the bar.
    length_um = typed bar length (None = automatic); opacity = box opacity (None = the style's default)."""
    from PIL import Image, ImageDraw  # noqa: PLC0415

    from .modules.jeol_strip import bar_label  # noqa: PLC0415

    style = style if style in BAR_FILL else "app"
    op = DEFAULT_OPACITY[style] if opacity is None else float(opacity)
    L, bar, Wf = bar_length(width_px, pixel_size_um, style, length_um)
    W = int(round(Wf))
    if style == "app":
        cap = max(6.0, W / 14)
        H = int(round(cap * 3.4))
        im = Image.new("RGBA", (W, H), (255, 255, 255, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle([0, 0, W - 1, H - 1], radius=int(cap * 0.5), fill=(255, 255, 255, int(round(255 * op))))
        x0 = (W - bar) / 2
        d.rectangle([x0, H - cap * 1.25, x0 + bar, H - cap * 0.6], fill=(0, 0, 0, 255))
        d.text((W / 2, H - cap * 1.55), bar_label(L), fill=(0, 0, 0, 255), font=_font(cap), anchor="ms")
        return im
    S = 4                                            # drawn 4x larger, then reduced: smooth circles / arrow heads
    w = W * S
    k = float(w)                                     # unit = the box width (measured from the MTEX examples)
    white, dark = (255, 255, 255, 255), (20, 20, 20, 255)
    if style == "mtex":
        top, cap, gap, bar_h, bottom = 0.06, 0.14, 0.05, 0.085, 0.06
        H = (top + cap + gap + bar_h + bottom) * k
        y_lab = (top + cap) * k
    else:                                            # mtex_axes: axes block (0 .. 0.86 W), then label and bar
        cap, bar_h, bottom = 0.115, 0.07, 0.06
        y_lab = 1.12 * k
        H = y_lab + 0.045 * k + bar_h * k + bottom * k
    im = Image.new("RGBA", (w, int(round(H))), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rectangle([0, 0, w - 1, im.height - 1], fill=(0, 0, 0, int(round(255 * op))))     # square, as MTEX
    if style == "mtex_axes":
        lx, ly, lz = (list(axes or []) + ["x", "y", "z"][len(axes or []):])[:3]
        cx, cy, r, lw = 0.305 * k, 0.245 * k, 0.085 * k, max(2, int(round(0.014 * k)))
        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=white, width=lw)
        if z_into:                                   # circled cross: z into the page
            e = r * 0.70
            d.line([cx - e, cy - e, cx + e, cy + e], fill=white, width=lw)
            d.line([cx - e, cy + e, cx + e, cy - e], fill=white, width=lw)
        else:                                        # circled dot: out of the page
            e = r * 0.22
            d.ellipse([cx - e, cy - e, cx + e, cy + e], fill=white)
        acap = 0.11 * k
        fz = _serif(acap)
        d.text((cx - r - 0.01 * k, cy - r * 0.55), lz, fill=white, font=fz, anchor="rs")
        _arrow(d, cx + r + 0.03 * k, cy, cx + r + 0.30 * k, cy, 0.045 * k, 0.10 * k, 0.13 * k, white)
        d.text((cx + r + 0.37 * k, cy), lx, fill=white, font=_serif(acap), anchor="lm")
        _arrow(d, cx, cy + r + 0.03 * k, cx, cy + r + 0.30 * k, 0.045 * k, 0.10 * k, 0.13 * k, white)
        d.text((cx, cy + r + 0.34 * k + acap), ly, fill=white, font=_serif(acap), anchor="ms")
    _draw_label(d, w / 2, y_lab, _label_parts(L), cap * k, white)
    bx0 = (w - bar * S) / 2
    by0 = y_lab + (0.05 if style == "mtex" else 0.045) * k
    d.rectangle([bx0, by0, bx0 + bar * S, by0 + bar_h * k], fill=white, outline=dark,
                width=max(1, int(round(0.006 * k))))
    return im.resize((W, max(1, int(round(im.height / S)))), Image.Resampling.LANCZOS)


def colorbar_image(width_px: int, info: dict) -> "Image.Image | None":
    """Horizontal colour bar (info: colorbar = (k, 3|4) uint8 or hex list, clim, label) or colour swatches
    (info: legend = [(label, rgb 0..1 or hex)])."""
    from PIL import Image, ImageDraw  # noqa: PLC0415

    W = max(40, int(round(width_px)))
    cap = max(6.0, W / 22)
    stops = info.get("colorbar")
    legend = info.get("legend") or []
    if stops is not None and len(stops) and info.get("clim"):
        cols = np.array([_rgb8(c) for c in stops], np.uint8)
        H = int(round(cap * 5.2))
        im = Image.new("RGBA", (W, H), (255, 255, 255, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle([0, 0, W - 1, H - 1], radius=int(cap * 0.5), fill=(255, 255, 255, 225))
        bx0, bx1 = int(cap), int(W - cap)
        by0, by1 = int(cap * 0.8), int(cap * 2.2)
        t = np.linspace(0, len(cols) - 1, max(1, bx1 - bx0)).round().astype(int)
        strip = np.repeat(cols[t][None, :, :3], by1 - by0, axis=0)
        im.paste(Image.fromarray(np.ascontiguousarray(strip), "RGB"), (bx0, by0))
        d.rectangle([bx0, by0, bx1 - 1, by1 - 1], outline=(0, 0, 0, 255), width=1)
        lo, hi = info["clim"]
        f = _font(cap)
        d.text((bx0, by1 + cap * 1.5), f"{lo:.3g}", fill=(0, 0, 0, 255), font=f, anchor="ls")
        d.text((bx1, by1 + cap * 1.5), f"{hi:.3g}", fill=(0, 0, 0, 255), font=f, anchor="rs")
        lab = (info.get("colorbar_label") or "").strip()
        if lab:
            d.text((W / 2, H - cap * 0.5), lab, fill=(0, 0, 0, 255), font=_font(cap * 0.9), anchor="ms")
        return im
    if legend:
        n = len(legend)
        row = cap * 1.9
        H = int(round(cap + n * row))
        im = Image.new("RGBA", (W, H), (255, 255, 255, 0))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle([0, 0, W - 1, H - 1], radius=int(cap * 0.5), fill=(255, 255, 255, 225))
        f = _font(cap)
        for k, (lab, c) in enumerate(legend):
            y = cap * 0.6 + k * row
            d.rectangle([cap, y, cap * 2.4, y + cap * 1.2], fill=tuple(_rgb8(c)) + (255,), outline=(90, 90, 90, 255))
            d.text((cap * 3.0, y + cap * 1.1), str(lab), fill=(0, 0, 0, 255), font=f, anchor="ls")
        return im
    return None


def key_image(width_px: int, pngs: list[str | Path]) -> "Image.Image | None":
    """IPF colour key(s) (backend-rendered PNGs, side by side) scaled to width_px on a white box."""
    from PIL import Image  # noqa: PLC0415

    ims = [Image.open(p).convert("RGBA") for p in pngs if p and Path(p).is_file()]
    if not ims:
        return None
    gap = 8
    W0 = sum(i.width for i in ims) + gap * (len(ims) - 1)
    H0 = max(i.height for i in ims)
    both = Image.new("RGBA", (W0, H0), (255, 255, 255, 255))
    x = 0
    for i in ims:
        both.paste(i, (x, (H0 - i.height) // 2))
        x += i.width + gap
    W = max(24, int(round(width_px)))
    return both.resize((W, max(1, int(round(H0 * W / W0)))), Image.Resampling.LANCZOS)


def _rgb8(c) -> list[int]:
    if isinstance(c, str):
        c = c.lstrip("#")
        return [int(c[i:i + 2], 16) for i in (0, 2, 4)]
    c = list(c)[:3]
    return [int(round(255 * float(v))) if max(c) <= 1.0 else int(v) for v in c]


def item_image(it: LegendItem, image_w: int, pixel_size_um: float | None, info: dict) -> "Image.Image | None":
    wpx = it.w * image_w
    if it.kind == "scale_bar":
        return scale_bar_image(wpx, pixel_size_um, it.style, it.length_um, it.opacity, info.get("axes")) \
            if pixel_size_um else None
    if it.kind == "colorbar":
        return colorbar_image(wpx, info)
    return key_image(wpx, info.get("ipf_key_pngs") or [])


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
        x = int(round(min(max(it.x, 0.0), 1.0) * base.width))
        y = int(round(min(max(it.y, 0.0), 1.0) * base.height))
        x = min(x, max(0, base.width - li.width))
        y = min(y, max(0, base.height - li.height))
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
        w, h = li.width * k, li.height * k
        x = vx + min(max(it.x, 0), 1) * vw
        y = vy + min(max(it.y, 0), 1) * vh
        x, y = min(x, vx + vw - w), min(y, vy + vh - h)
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
        w, h = li.width * k, li.height * k
        x = min(max(it.x, 0), 1) * W
        y = min(max(it.y, 0), 1) * H
        x, y = min(x, W - w), min(y, H - h)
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
