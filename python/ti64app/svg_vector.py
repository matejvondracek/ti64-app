"""Vector SVG export of a map (fix 6.8.3 item 6, report 1411): real vector graphics, one setting that just works.

- Every measurement is its cell: a regular hexagon (hex grids) or a square (square grids), filled with the colour the
  BACKEND gave it (measurement_colors: IPF key, colour map, not-indexed colour), as in pixel exports (decisions D15:
  colours from the backend, geometry from Python, so both backends give the same file layout).
- Neighbouring cells of EXACTLY the same colour are merged: the edges between them are dropped and the remaining edges
  are chained into closed loops, one <path> per colour with fill-rule evenodd (holes come out right whatever order the
  loops are in). Grain-mean and phase maps become one polygon per grain / phase region; per-pixel maps (IPF, KAM)
  stay one hexagon per measurement.
- Cell corners lie on an integer lattice (hex: dx/2 x dy/3, square: dx/2 x dy/2), so the path data are small
  integers (relative moves); the lattice group is scaled to points. Each cell path is also stroked with its own colour
  (a hair of 0.12 lattice units) so no background seam shows between neighbours in viewers that anti-alias edges.
- Overlays (boundaries) are lines, annotations lines / polygons / text, legends (scale bar, colour bar, swatches) are
  shapes and text with the same layout and sizes in points as the picture legends (legends.py). The IPF key's colour
  field is a continuous colour triangle and stays an embedded image (its labels are part of the backend's key).
- estimate() gives the file size before anything is written (the Export dialog warns above ~100 MB and offers PDF or a
  high-resolution PNG instead).
Units: the SVG user unit is the point (viewBox in pt, width / height in mm).
"""
from __future__ import annotations

import base64
import math
from html import escape
from pathlib import Path

import numpy as np

from . import legends as lg

SVG_WARN_BYTES = 100e6            # Export dialog: above this, offer PDF / high-resolution PNG
STROKE = 0.12                     # seam stroke, lattice units
_HEX = {"vert": [(0, -2), (1, -1), (1, 1), (0, 2), (-1, 1), (-1, -1)],
        "nb": [(-1, 1), (0, 2), (1, 1), (1, -1), (0, -2), (-1, -1)]}       # (d row, d X) across edge k
_SQ = {"vert": [(-1, -1), (1, -1), (1, 1), (-1, 1)], "nb": [(-1, 0), (0, 2), (1, 0), (0, -2)]}


# ---- cells --------------------------------------------------------------------------------------------------------
class Cells:
    """Lattice coordinates of the measurements of a CellLayout (file order): X, Y integers, unit (ux, uy) um,
    origin (um) so that the centre is origin + (X * ux, Y * uy)."""

    def __init__(self, L) -> None:
        lut = L.lut
        rr, cc = np.nonzero(lut >= 0)
        idx = lut[rr, cc].astype(np.int64)
        n = int(idx.max()) + 1 if idx.size else 0
        cmin = np.full(n, np.iinfo(np.int64).max, np.int64)
        np.minimum.at(cmin, idx, cc)
        row = np.full(n, -1, np.int64)
        row[idx] = rr
        self.present = row >= 0
        self.hex = bool(L.hex)
        if self.hex:                                   # a measurement covers half-cell columns c, c + 1
            self.X = cmin + 1
            self.Y = 3 * row
            self.ux, self.uy = L.cw, L.dy / 3
            self.origin = (L.x0, L.y0 + L.dy / 2)
            self.geo = _HEX
        else:
            self.X = 2 * cmin + 1
            self.Y = 2 * row + 1
            self.ux, self.uy = L.dx / 2, L.dy / 2
            self.origin = (L.x0, L.y0)
            self.geo = _SQ
        self.row = row
        self.n = n
        R = lut.shape[0]
        self.Xmax = int(self.X[self.present].max()) + 3 if self.present.any() else 3
        self.A = np.full((R, self.Xmax + 3), -1, np.int64)
        ok = np.nonzero(self.present)[0]
        self.A[row[ok], self.X[ok]] = ok

    def centres_um(self) -> tuple[np.ndarray, np.ndarray]:
        return self.origin[0] + self.X * self.ux, self.origin[1] + self.Y * self.uy


def _codes(colors: np.ndarray) -> np.ndarray:
    c = np.asarray(colors, np.uint8)
    if c.shape[1] == 3:
        c = np.concatenate([c, np.full((len(c), 1), 255, np.uint8)], axis=1)
    return (c[:, 0].astype(np.uint32) << 24) | (c[:, 1].astype(np.uint32) << 16) | \
        (c[:, 2].astype(np.uint32) << 8) | c[:, 3].astype(np.uint32)


def _geometry(C: Cells, colors: np.ndarray, region_um: tuple[float, float, float, float]) -> dict:
    """Kept edges and lone cells of the drawn cells (centre inside the region, colour not transparent)."""
    code = _codes(colors)
    n = C.n
    if len(code) < n:
        code = np.concatenate([code, np.zeros(n - len(code), np.uint32)])
    cx, cy = C.centres_um()
    x0, y0, x1, y1 = region_um
    pad_x, pad_y = 2 * C.ux, 3 * C.uy                 # cells cut by the border are drawn, the clip cuts them
    drawn = C.present & ((code & 0xFF) > 0) & (cx >= x0 - pad_x) & (cx <= x1 + pad_x) & \
        (cy >= y0 - pad_y) & (cy <= y1 + pad_y)
    cells = np.nonzero(drawn)[0]
    k = len(C.geo["nb"])
    R, W = C.A.shape
    keep = np.ones((len(cells), k), bool)
    for e, (dr, dX) in enumerate(C.geo["nb"]):
        r2, X2 = C.row[cells] + dr, C.X[cells] + dX
        inb = (r2 >= 0) & (r2 < R) & (X2 >= 0) & (X2 < W)
        nb = np.full(len(cells), -1, np.int64)
        nb[inb] = C.A[r2[inb], X2[inb]]
        same = (nb >= 0)
        same[same] = drawn[nb[same]] & (code[nb[same]] == code[cells[same]])
        keep[:, e] = ~same
    lone = keep.all(axis=1)
    return {"code": code, "cells": cells, "keep": keep, "lone": lone}


def estimate(C: Cells, colors: np.ndarray, region_um, n_overlay_segments: int = 0) -> dict:
    """File size of the vector SVG (bytes, +-20 %) and its parts, without building it."""
    g = _geometry(C, colors, region_um)
    cells, keep, lone = g["cells"], g["keep"], g["lone"]
    n_colours = int(np.unique(g["code"][cells]).size) if len(cells) else 0
    n_lone = int(lone.sum())
    n_edges = int(keep[~lone].sum())
    digits = len(str(max(C.Xmax, int(C.Y.max()) if C.n else 1))) * 2 + 3
    per_lone = digits + (16 if C.hex else 12)
    b = n_lone * per_lone + n_edges * 4.2 + n_colours * 52 + n_overlay_segments * 26 + 20000
    return {"bytes": float(b), "cells": int(len(cells)), "colours": n_colours, "lone_cells": n_lone,
            "merged_edges": n_edges, "overlay_segments": int(n_overlay_segments)}


def _tok(dx: int, dy: int) -> str:
    if dy == 0:
        return f"h{dx}"
    if dx == 0:
        return f"v{dy}"
    return f"l{dx}{'' if dy < 0 else ' '}{dy}"


def _cell_paths(C: Cells, g: dict) -> dict[int, list[str]]:
    """{colour code: [path pieces]} of the drawn cells: lone cells as their polygon, merged regions as loops."""
    code, cells, keep, lone = g["code"], g["cells"], g["keep"], g["lone"]
    vert = C.geo["vert"]
    k = len(vert)
    out: dict[int, list[str]] = {}
    # lone cells: 'M x y' + the fixed polygon
    lc = cells[lone]
    if len(lc):
        dv = [(vert[(e + 1) % k][0] - vert[e][0], vert[(e + 1) % k][1] - vert[e][1]) for e in range(k - 1)]
        suffix = "".join(_tok(a, b) for a, b in dv) + "z"
        X0 = C.X[lc] + vert[0][0]
        Y0 = C.Y[lc] + vert[0][1]
        strs = np.char.add(np.char.add(np.char.add("M", X0.astype(str)), " "), Y0.astype(str))
        cl = code[lc]
        order = np.argsort(cl, kind="stable")
        cl, strs = cl[order], strs[order]
        cuts = np.flatnonzero(np.diff(cl)) + 1
        for a, b in zip(np.r_[0, cuts], np.r_[cuts, len(cl)]):
            out.setdefault(int(cl[a]), []).append(suffix.join(strs[a:b].tolist()) + suffix)
    # merged regions: directed boundary edges, chained per colour
    mc = cells[~lone]
    if not len(mc):
        return out
    mk = keep[~lone]
    ci, ei = np.nonzero(mk)
    cid = mc[ci]
    vx = np.array([v[0] for v in vert])
    vy = np.array([v[1] for v in vert])
    sx = C.X[cid] + vx[ei]
    sy = C.Y[cid] + vy[ei]
    e2 = (ei + 1) % k
    tx = C.X[cid] + vx[e2]
    ty = C.Y[cid] + vy[e2]
    off = 8
    span = C.Xmax + 2 * off
    sv = (sy + off) * span + (sx + off)
    tv = (ty + off) * span + (tx + off)
    col = np.unique(code[cid], return_inverse=True)[1].astype(np.int64)
    ko = np.lexsort((sv, col))
    ki = np.lexsort((tv, col))
    m = len(cid)
    nxt = np.empty(m, np.int64)
    nxt[ki] = ko                                       # the k-th incoming edge of a (colour, vertex) -> k-th outgoing
    # cycles: representative = smallest edge index of the cycle (pointer jumping)
    rep = np.arange(m)
    j = nxt.copy()
    for _ in range(64):
        new = np.minimum(rep, rep[j])
        j = j[j]
        if np.array_equal(new, rep):
            break
        rep = new
    # rank along each cycle, starting at the representative
    term = np.zeros(m, bool)
    term[np.flatnonzero(nxt[np.arange(m)] == rep)] = True   # the edge before the representative ends the list
    nx = np.where(term, np.arange(m), nxt)
    d = (~term).astype(np.int64)
    for _ in range(64):
        if np.array_equal(nx, nx[nx]):
            break
        d = d + d[nx]
        nx = nx[nx]
    ccode = code[cid]
    order = np.lexsort((-d, rep, ccode))
    ei_o, rep_o, cc_o = ei[order], rep[order], ccode[order]
    sx_o, sy_o = sx[order], sy[order]
    dvx = (vx[(ei_o + 1) % k] - vx[ei_o])
    dvy = (vy[(ei_o + 1) % k] - vy[ei_o])
    # run-length: consecutive collinear edges of a loop become one move
    new_cyc = np.r_[True, rep_o[1:] != rep_o[:-1]]
    brk = new_cyc | np.r_[True, (dvx[1:] != dvx[:-1]) | (dvy[1:] != dvy[:-1])]
    starts = np.flatnonzero(brk)
    cnt = np.diff(np.r_[starts, len(order)])
    toks = [_tok(a * c, b * c) for a, b, c in zip((dvx[starts]).tolist(), (dvy[starts]).tolist(), cnt.tolist())]
    cyc_first = new_cyc[starts]
    cs = np.flatnonzero(cyc_first)                    # run index where each loop starts
    ce = np.r_[cs[1:], len(toks)]
    s0 = starts[cs]
    heads = [f"M{a} {b}" for a, b in zip(sx_o[s0].tolist(), sy_o[s0].tolist())]
    pieces = [h + "".join(toks[a:b]) + "z" for h, a, b in zip(heads, cs.tolist(), ce.tolist())]
    cyc_code = cc_o[s0]

    for c, pce in zip(cyc_code.tolist(), pieces):
        out.setdefault(int(c), []).append(pce)
    return out


def _hexc(code: int) -> tuple[str, float]:
    return f"#{(code >> 24) & 255:02x}{(code >> 16) & 255:02x}{(code >> 8) & 255:02x}", (code & 255) / 255.0


# ---- text and blocks (legends) -------------------------------------------------------------------------------------
UNIT = 10.0                       # legend layout in 1/10 pt (fonts measured at 10 px per pt), drawn scaled by 0.1


class _Block:
    def __init__(self, w: float, h: float, draw) -> None:
        self.w, self.h, self.draw = float(w), float(h), draw      # draw(x, y) -> list of svg element strings


def _rgb_css(c) -> str:
    c = tuple(c)[:3]
    return f"#{int(c[0]):02x}{int(c[1]):02x}{int(c[2]):02x}"


def _family(L) -> str:
    serif = any(s in L.family.lower() for s in ("times", "serif", "cambria", "georgia")) and "sans" not in \
        L.family.lower()
    return f"{escape(L.family, True)}, {'serif' if serif else 'sans-serif'}"


def _text(L, s: str, x: float, y: float, anchor: str = "start", italic_parts=None, size: float | None = None,
          bold: bool | None = None) -> str:
    fs = size or L.f
    b = L.bold if bold is None else bold
    attrs = (f'x="{x:.1f}" y="{y:.1f}" font-family="{_family(L)}" font-size="{fs:.1f}" fill="{_rgb_css(L.fg)}"'
             + (' font-weight="bold"' if b else "") + (f' text-anchor="{anchor}"' if anchor != "start" else ""))
    if italic_parts:
        body = "".join(f'<tspan font-style="italic">{escape(t)}</tspan>' if it else escape(t)
                       for t, it in italic_parts)
    else:
        body = escape(s)
    return f"<text {attrs}>{body}</text>"


def _label_block(L, parts: list[tuple[str, bool]]) -> _Block:
    fonts = [L.font(1.0, it) for _, it in parts]
    w = sum(lg._text_w(f, t) for (t, _), f in zip(parts, fonts))
    asc = max(-f.getbbox(t, anchor="ls")[1] for (t, _), f in zip(parts, fonts))
    desc = max(max(0.0, f.getbbox(t, anchor="ls")[3]) for (t, _), f in zip(parts, fonts))
    return _Block(w, asc + desc, lambda x, y: [_text(L, "", x, y + asc, italic_parts=parts)])


def _stack(parts: list[_Block | None], gap: float, vertical: bool, align: str = "c") -> _Block:
    parts = [p for p in parts if p is not None and p.w > 0 and p.h > 0]
    if not parts:
        return _Block(0, 0, lambda x, y: [])
    if vertical:
        W = max(p.w for p in parts)
        H = sum(p.h for p in parts) + gap * (len(parts) - 1)

        def draw(x, y):
            out, yy = [], y
            for p in parts:
                out += p.draw(x + ((W - p.w) / 2 if align == "c" else 0), yy)
                yy += p.h + gap
            return out
        return _Block(W, H, draw)
    W = sum(p.w for p in parts) + gap * (len(parts) - 1)
    H = max(p.h for p in parts)

    def draw_h(x, y):
        out, xx = [], x
        for p in parts:
            out += p.draw(xx, y + (H - p.h) / 2)
            xx += p.w + gap
        return out
    return _Block(W, H, draw_h)


def _boxed(b: _Block, L, rounded: bool) -> _Block:
    p = L.pad
    W, H = b.w + 2 * p, b.h + 2 * p

    def draw(x, y):
        out = []
        if L.box:
            rr = f' rx="{L.f * 0.35:.1f}"' if rounded else ""
            out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{W:.1f}" height="{H:.1f}"{rr} '
                       f'fill="{_rgb_css(L.box_rgb)}" fill-opacity="{L.box_a / 255:.3f}"/>')
        return out + b.draw(x + p, y + p)
    return _Block(W, H, draw)


def _arrow_pts(x0, y0, x1, y1, shaft, head_l, head_w) -> str:
    n = math.hypot(x1 - x0, y1 - y0) or 1.0
    ux, uy = (x1 - x0) / n, (y1 - y0) / n
    bx, by = x1 - ux * head_l, y1 - uy * head_l
    px, py = -uy, ux
    s, h = shaft / 2, head_w / 2
    pts = [(x0 + px * s, y0 + py * s), (bx + px * s, by + py * s), (bx + px * h, by + py * h), (x1, y1),
           (bx - px * h, by - py * h), (bx - px * s, by - py * s), (x0 - px * s, y0 - py * s)]
    return " ".join(f"{a:.1f},{b:.1f}" for a, b in pts)


def _triad(L, labels, shown, z_into: bool) -> _Block | None:
    """The map axes of 'MTEX with axes' (as legends._triad), vector."""
    shown = [a for a in ("x", "y", "z") if a in shown]
    if not shown:
        return None
    f = L.f
    lx, ly, lz = (list(labels or []) + ["x", "y", "z"][len(labels or []):])[:3]
    font = lg._pil_font(L.family, False, False, int(round(L.f)))
    cap = lg._cap(font)
    r = 0.45 * f if "z" in shown else 0.0
    lw = max(1.0, 0.07 * f)
    A, sh, hl, hw = 1.45 * f, 0.22 * f, 0.42 * f, 0.6 * f
    s0 = r + 0.15 * f if r else 0.0
    fg = _rgb_css(L.fg)
    el = []                                         # (svg, bbox) around the origin
    if "z" in shown:
        el.append((f'<circle cx="0" cy="0" r="{r:.1f}" fill="none" stroke="{fg}" stroke-width="{lw:.1f}"/>',
                   (-r, -r, r, r)))
        if z_into:
            e = r * 0.70
            el.append((f'<path d="M{-e:.1f} {-e:.1f}L{e:.1f} {e:.1f}M{-e:.1f} {e:.1f}L{e:.1f} {-e:.1f}" '
                       f'stroke="{fg}" stroke-width="{lw:.1f}"/>', (-e, -e, e, e)))
        else:
            e = r * 0.22
            el.append((f'<circle cx="0" cy="0" r="{e:.1f}" fill="{fg}"/>', (-e, -e, e, e)))
        wz = lg._text_w(font, lz)
        xz, yz = -r - 0.12 * f, -r * 0.35
        el.append((_text(L, lz, xz, yz, "end", bold=False), (xz - wz, yz - cap, xz, yz)))
    if "x" in shown:
        el.append((f'<polygon points="{_arrow_pts(s0, 0, s0 + A, 0, sh, hl, hw)}" fill="{fg}"/>',
                   (s0, -hw / 2, s0 + A, hw / 2)))
        wx = lg._text_w(font, lx)
        xx = s0 + A + 0.2 * f
        el.append((_text(L, lx, xx, cap / 2, bold=False), (xx, -cap / 2, xx + wx, cap / 2)))
    if "y" in shown:
        el.append((f'<polygon points="{_arrow_pts(0, s0, 0, s0 + A, sh, hl, hw)}" fill="{fg}"/>',
                   (-hw / 2, s0, hw / 2, s0 + A)))
        wy = lg._text_w(font, ly)
        yy = s0 + A + 0.25 * f + cap
        el.append((_text(L, ly, 0, yy, "middle", bold=False), (-wy / 2, yy - cap, wy / 2, yy)))
    bx0 = min(b[1][0] for b in el)
    by0 = min(b[1][1] for b in el)
    bx1 = max(b[1][2] for b in el)
    by1 = max(b[1][3] for b in el)
    return _Block(bx1 - bx0, by1 - by0,
                  lambda x, y: [f'<g transform="translate({x - bx0:.1f},{y - by0:.1f})">'] + [e[0] for e in el]
                  + ["</g>"])


def scale_bar_block(it, unit_um: float, info: dict, width_units: float) -> _Block:
    """The scale bar of legends.scale_bar_image, vector; unit_um = um of the map per layout unit."""
    style = it.style if it.style in lg.BAR_FILL else "app"
    lk = lg.look_of(it)
    mtex = style != "app"
    L = lg._Look(lk, UNIT, serif=mtex, dark=mtex, opacity_default=lg.DEFAULT_OPACITY[style])
    Lum, bar, _ = lg.bar_length(it.w * width_units, unit_um, style, it.length_um)
    th = max(1.0, L.g)
    fg, ol = _rgb_css(L.fg), _rgb_css(L.outline)
    sw = max(1.0, 0.02 * L.f)
    bar_b = _Block(bar, th, lambda x, y: [f'<rect x="{x:.1f}" y="{y:.1f}" width="{bar:.1f}" height="{th:.1f}" '
                                          f'fill="{fg}"' + (f' stroke="{ol}" stroke-width="{sw:.1f}"' if mtex else "")
                                          + "/>"])
    lab = _label_block(L, lg._label_parts(Lum, mtex)) if lk.title else None
    core = _stack([lab, bar_b] if lk.title_pos == "top" else [bar_b, lab], L.g, True)
    if style == "mtex_axes":
        tri = _triad(L, list(info.get("axes") or []), lg.axes_shown_of(it), True)
        if tri is not None:
            vert = lk.orientation == "vertical"
            core = _stack([tri, core], L.g if vert else 2 * L.g, vert)
    return _boxed(core, L, rounded=not mtex)


def colorbar_block(it, info: dict, width_units: float) -> _Block | None:
    """Colour bar with a gradient (or colour swatches) of legends.colorbar_image, vector."""
    lk = lg.look_of(it)
    L = lg._Look(lk, UNIT, serif=False, dark=False, opacity_default=0.88)
    stops = info.get("colorbar")
    legend = info.get("legend") or []
    vertical = lk.orientation == "vertical"
    fg = _rgb_css(L.fg)
    lw = max(1.0, 0.06 * L.f)
    font = L.font()
    cap = lg._cap(font)

    def swatches(vert: bool) -> _Block:
        sw = 1.2 * L.f
        rows = []
        for lab, c in legend:
            tw = lg._text_w(font, str(lab))
            x0 = 0.0 if c is None else sw + 0.5 * L.f
            h = 1.0 * L.f

            def draw(x, y, lab=lab, c=c, x0=x0, h=h):
                out = []
                if c is not None:
                    y0 = y + (h - 0.85 * L.f) / 2
                    out.append(f'<rect x="{x:.1f}" y="{y0:.1f}" width="{sw:.1f}" height="{0.85 * L.f:.1f}" '
                               f'fill="{_rgb_css(lg._rgb8(c))}" stroke="#5a5a5a" stroke-width="{0.05 * L.f:.1f}"/>')
                out.append(_text(L, str(lab), x + x0, y + h / 2 + cap / 2, bold=L.bold))
                return out
            rows.append(_Block(x0 + tw, h, draw))
        if vert:
            return _stack(rows, 0.35 * L.f, True, align="l")
        return _stack([_stack(rows[i:i + 4], L.f, False) for i in range(0, len(rows), 4)], 0.35 * L.f, True,
                      align="l")

    def title_block(text: str) -> _Block | None:
        text = (text or "").strip()
        return _label_block(L, [(text, False)]) if text and lk.title else None

    if stops is not None and len(stops) and info.get("clim"):
        cols = np.array([lg._rgb8(c) for c in stops], np.uint8)
        lo, hi = (float(v) for v in info["clim"])
        n = max(2, int(lk.ticks))
        vals = np.linspace(lo, hi, n)
        texts = [L.fmt(v) for v in vals]
        tw = [lg._text_w(font, s) for s in texts]
        Lb = max(4 * L.f, float(it.w * width_units))
        t = 1.1 * L.f
        tick = 0.3 * L.f
        sel = np.linspace(0, len(cols) - 1, min(len(cols), 64)).round().astype(int)
        import hashlib  # noqa: PLC0415

        gid = "cb" + hashlib.md5(cols[sel].tobytes() + bytes([vertical])).hexdigest()[:8]   # reproducible id
        span = hi - lo if hi != lo else 1.0
        if not vertical:
            left = tw[0] / 2
            W = left + Lb + tw[-1] / 2
            H = t + tick + L.g + cap

            def draw(x, y):
                grad = "".join(f'<stop offset="{i / max(len(sel) - 1, 1):.4f}" stop-color="{_rgb_css(cols[s])}"/>'
                               for i, s in enumerate(sel))
                out = [f'<defs><linearGradient id="{gid}" x1="0" y1="0" x2="1" y2="0">{grad}</linearGradient></defs>',
                       f'<rect x="{x + left:.1f}" y="{y:.1f}" width="{Lb:.1f}" height="{t:.1f}" fill="url(#{gid})" '
                       f'stroke="{fg}" stroke-width="{lw:.1f}"/>']
                for v, s in zip(vals, texts):
                    xx = x + left + (v - lo) / span * Lb
                    out.append(f'<path d="M{xx:.1f} {y + t:.1f}v{tick:.1f}" stroke="{fg}" stroke-width="{lw:.1f}"/>')
                    out.append(_text(L, s, xx, y + t + tick + L.g + cap, "middle"))
                return out
            bar = _Block(W, H, draw)
        else:
            W = t + tick + L.g + max(tw)
            top = cap / 2
            H = Lb + cap

            def draw(x, y):
                grad = "".join(f'<stop offset="{i / max(len(sel) - 1, 1):.4f}" stop-color="{_rgb_css(cols[s])}"/>'
                               for i, s in enumerate(sel))
                out = [f'<defs><linearGradient id="{gid}" x1="0" y1="1" x2="0" y2="0">{grad}</linearGradient></defs>',
                       f'<rect x="{x:.1f}" y="{y + top:.1f}" width="{t:.1f}" height="{Lb:.1f}" fill="url(#{gid})" '
                       f'stroke="{fg}" stroke-width="{lw:.1f}"/>']
                for v, s in zip(vals, texts):
                    yy = y + top + (1 - (v - lo) / span) * Lb
                    out.append(f'<path d="M{x + t:.1f} {yy:.1f}h{tick:.1f}" stroke="{fg}" stroke-width="{lw:.1f}"/>')
                    out.append(_text(L, s, x + t + tick + L.g, yy + cap / 2))
                return out
            bar = _Block(W, H, draw)
        title = title_block(lk.title_text or info.get("colorbar_label") or "")
        parts = [title, bar] if lk.title_pos == "top" else [bar, title]
        if legend:
            parts.append(swatches(True))
        return _boxed(_stack(parts, L.g, True), L, rounded=True)
    if legend:
        body = swatches(vertical)
        title = title_block(lk.title_text or info.get("legend_title") or "")
        return _boxed(_stack([title, body] if lk.title_pos == "top" else [body, title], L.g, True), L, rounded=True)
    return None


def key_block(it, info: dict, width_units: float) -> _Block | None:
    """IPF key: the backend's key picture(s) (a continuous colour field) embedded, box and title vector."""
    from PIL import Image  # noqa: PLC0415

    pngs = [p for p in info.get("ipf_key_pngs") or [] if p and Path(p).is_file()]
    if not pngs:
        return None
    lk = lg.look_of(it)
    L = lg._Look(lk, UNIT, serif=False, dark=False, opacity_default=1.0)
    vertical = lk.orientation == "vertical"
    sizes = []
    for p in pngs:
        with Image.open(p) as im:
            sizes.append(im.size)
    gap = 0.5 * L.f
    W0 = max(s[0] for s in sizes) if vertical else sum(s[0] for s in sizes) + gap * (len(sizes) - 1)
    target = max(24.0, float(it.w * width_units))
    sc = target / max(W0, 1)
    ims = []
    for p, (w, h) in zip(pngs, sizes):
        data = base64.b64encode(Path(p).read_bytes()).decode()
        ww, hh = w * sc, h * sc
        ims.append(_Block(ww, hh, lambda x, y, ww=ww, hh=hh, data=data: [
            f'<image x="{x:.1f}" y="{y:.1f}" width="{ww:.1f}" height="{hh:.1f}" '
            f'href="data:image/png;base64,{data}"/>']))
    body = _stack(ims, gap, vertical)
    title = _label_block(L, [(lk.title_text, False)]) if lk.title_text and lk.title else None
    return _boxed(_stack([title, body] if lk.title_pos == "top" else [body, title], L.g, True), L, rounded=False)


def legend_elements(items, Wpt: float, Hpt: float, pt_um: float, info: dict) -> list[str]:
    """Vector legend items placed as legends.place() places the pictures (sizes in points)."""
    out = []
    Wu, Hu = Wpt * UNIT, Hpt * UNIT
    unit_um = pt_um / UNIT
    for it in items or []:
        if it.kind == "scale_bar":
            b = scale_bar_block(it, unit_um, info, Wu)
        elif it.kind == "colorbar":
            b = colorbar_block(it, info, Wu)
        else:
            b = key_block(it, info, Wu)
        if b is None or b.w <= 0:
            continue
        x, y = lg.place(it, int(round(Wu)), int(round(Hu)), int(math.ceil(b.w)), int(math.ceil(b.h)))
        out.append(f'<g transform="scale({1 / UNIT:g})">' + "".join(b.draw(float(x), float(y))) + "</g>")
    return out


# ---- the file -----------------------------------------------------------------------------------------------------
def write_svg(out: Path, L, colors: np.ndarray, region_um: tuple[float, float, float, float], width_mm: float, *,
              background: tuple | None = (255, 255, 255, 255), overlay_parts=None, prims=None, legend_items=None,
              legend_info: dict | None = None) -> dict:
    """Write the vector SVG of a map region (x0, y0, x1, y1 um) width_mm wide. overlay_parts = [(seg {x1 y1 x2 y2},
    rgb (m, 3) 0..1 or 0..255, width pt)], prims = annotation primitives (map um). Returns statistics."""
    x0, y0, x1, y1 = (float(v) for v in region_um)
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    rw, rh = x1 - x0, y1 - y0
    Wpt = width_mm / 25.4 * 72.0
    k = Wpt / rw                                       # pt per um
    Hpt = rh * k
    C = Cells(L)
    g = _geometry(C, colors, (x0, y0, x1, y1))
    paths = _cell_paths(C, g)
    sx, sy = C.ux * k, C.uy * k
    tx, ty = (C.origin[0] - x0) * k, (C.origin[1] - y0) * k
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" version="1.1" '
             f'width="{width_mm:.3f}mm" height="{rh * k * 25.4 / 72:.3f}mm" viewBox="0 0 {Wpt:.3f} {Hpt:.3f}">',
             f'<defs><clipPath id="region"><rect x="0" y="0" width="{Wpt:.3f}" height="{Hpt:.3f}"/></clipPath></defs>']
    if background is not None and background[3] > 0:
        parts.append(f'<rect width="{Wpt:.3f}" height="{Hpt:.3f}" fill="{_rgb_css(background)}"/>')
    parts.append('<g clip-path="url(#region)">')
    parts.append(f'<g id="map" transform="matrix({sx:.6g} 0 0 {sy:.6g} {tx:.6g} {ty:.6g})" fill-rule="evenodd" '
                 f'stroke-width="{STROKE}" stroke-linejoin="round">')
    n_paths = 0
    for code in sorted(paths):
        css, a = _hexc(code)
        op = f' fill-opacity="{a:.3f}" stroke-opacity="{a:.3f}"' if a < 1 else ""
        parts.append(f'<path fill="{css}" stroke="{css}"{op} d="{"".join(paths[code])}"/>')
        n_paths += 1
    parts.append("</g>")
    n_seg = 0
    if overlay_parts:
        parts.append('<g id="overlays" fill="none" stroke-linecap="round" stroke-linejoin="round">')
        for seg, rgb, w in overlay_parts:
            a = np.asarray(rgb, float)
            if a.size and a.max() <= 1.0:
                a = a * 255
            X1 = (np.asarray(seg["x1"]) - x0) * k
            Y1 = (np.asarray(seg["y1"]) - y0) * k
            X2 = (np.asarray(seg["x2"]) - x0) * k
            Y2 = (np.asarray(seg["y2"]) - y0) * k
            if not len(X1):
                continue
            a = np.broadcast_to(a.reshape(-1, 3) if a.ndim > 1 else a[None, :], (len(X1), 3)).round().astype(int)
            codes = (a[:, 0] << 16) | (a[:, 1] << 8) | a[:, 2]
            for c in np.unique(codes):
                m = codes == c
                d = "".join(f"M{p:.2f} {q:.2f}L{r:.2f} {s:.2f}" for p, q, r, s in
                            zip(X1[m].tolist(), Y1[m].tolist(), X2[m].tolist(), Y2[m].tolist()))
                parts.append(f'<path stroke="#{int(c):06x}" stroke-width="{float(w):.3g}" d="{d}"/>')
                n_seg += int(m.sum())
        parts.append("</g>")
    if prims:
        parts.append('<g id="annotations" stroke-linecap="round" stroke-linejoin="round">')
        for pr in prims:
            rgb = pr.get("rgb") or (1, 0, 0)
            css = _rgb_css([v * 255 if max(rgb) <= 1 else v for v in rgb])
            xy = np.asarray(pr.get("xy"), float).reshape(-1, 2)
            P = [((px - x0) * k, (py - y0) * k) for px, py in xy]
            if pr["type"] == "text":
                anchor = {"right": "end", "center": "middle"}.get(pr.get("ha", "left"), "start")
                parts.append(f'<text x="{P[0][0]:.2f}" y="{P[0][1]:.2f}" font-family="Arial, sans-serif" '
                             f'font-size="{float(pr.get("size") or 8):.3g}" fill="{css}"'
                             + (f' text-anchor="{anchor}"' if anchor != "start" else "")
                             + f">{escape(str(pr.get('text', '')))}</text>")
            elif pr["type"] == "poly":
                parts.append(f'<path fill="{css}" d="M' + "L".join(f"{a:.2f} {b:.2f}" for a, b in P) + 'z"/>')
            else:
                parts.append(f'<path fill="none" stroke="{css}" stroke-width="{float(pr.get("width") or 1):.3g}" '
                             f'd="M' + "L".join(f"{a:.2f} {b:.2f}" for a, b in P) + '"/>')
        parts.append("</g>")
    parts.append("</g>")
    if legend_items:
        parts += legend_elements(legend_items, Wpt, Hpt, 1.0 / k, legend_info or {})
    parts.append("</svg>")
    out = Path(out)
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        for s in parts:
            fh.write(s)
            fh.write("\n")
    return {"cells": int(len(g["cells"])), "lone_cells": int(g["lone"].sum()), "colour_paths": n_paths,
            "overlay_segments": n_seg, "bytes": out.stat().st_size, "width_pt": Wpt, "height_pt": Hpt}
