"""EXPERIMENTAL scratch repair, geometry part (fix 6.8.3 item 13, report 1417). Python-only: works on the per-point
arrays (FILE order) of a map step and of its prior-beta reconstruction; the orientation part (Burgers variants) is
done by the backend (AnalysisBackend.burgers_pick), the new map by AnalysisBackend.replace_points (ops_repair.py).

The band = all points within width / 2 of the drawn polyline (map coordinates, um). Each band point gets
  1. a parent (prior-beta) grain: the parent grains next to the band are extended across it, nearest wins (nearest
     point outside the band that has a parent grain, within `search_um` of the band edge), so the scratch is filled
     from both sides;
  2. a phase and orientation: from the k nearest indexed points outside the band that belong to the SAME parent
     grain (weights 1 / distance): retained beta if they are mostly beta (orientation = the parent grain's mean),
     else the Burgers variant of the parent that best matches those alpha neighbours.
Points with no parent grain within reach stay as they are and are reported.
"""
from __future__ import annotations

import numpy as np


def seg_distance(x: np.ndarray, y: np.ndarray, polyline) -> np.ndarray:
    """Distance (um) of every point to a polyline [(x, y), ...] (>= 2 points)."""
    P = np.asarray(polyline, float).reshape(-1, 2)
    if len(P) < 2:
        raise ValueError("the scratch line needs at least 2 points")
    d = np.full(x.shape, np.inf)
    for (x0, y0), (x1, y1) in zip(P[:-1], P[1:]):
        vx, vy = x1 - x0, y1 - y0
        L2 = vx * vx + vy * vy
        t = np.zeros_like(x) if L2 == 0 else np.clip(((x - x0) * vx + (y - y0) * vy) / L2, 0, 1)
        d = np.minimum(d, np.hypot(x - (x0 + t * vx), y - (y0 + t * vy)))
    return d


def band_mask(x: np.ndarray, y: np.ndarray, polyline, width_um: float) -> np.ndarray:
    if width_um <= 0:
        raise ValueError("the width must be > 0 um")
    return seg_distance(x, y, polyline) <= width_um / 2


def assign_parents(x, y, band: np.ndarray, parent_grain: np.ndarray, dist: np.ndarray, width_um: float,
                   search_um: float) -> tuple[np.ndarray, np.ndarray]:
    """Parent grain id of every band point (0 = none within reach) and the distance to the point it came from."""
    from scipy.spatial import cKDTree  # noqa: PLC0415

    near = ~band & (parent_grain > 0) & (dist <= width_um / 2 + search_um)
    bi = np.flatnonzero(band)
    pid, dd = np.zeros(bi.size, np.int64), np.full(bi.size, np.inf)
    si = np.flatnonzero(near)
    if si.size and bi.size:
        tree = cKDTree(np.c_[x[si], y[si]])
        dd, j = tree.query(np.c_[x[bi], y[bi]], k=1, distance_upper_bound=width_um + search_um)
        ok = np.isfinite(dd)
        pid[ok] = parent_grain[si[j[ok]]]
    return pid, dd


def neighbours(x, y, band: np.ndarray, pid_band: np.ndarray, parent_grain: np.ndarray, indexed: np.ndarray,
               dist: np.ndarray, width_um: float, search_um: float, k: int = 6) -> tuple[np.ndarray, np.ndarray]:
    """For every band point: the k nearest indexed points OUTSIDE the band in the same parent grain (indices into the
    map, -1 = none) and weights 1 / distance (0 for none)."""
    from scipy.spatial import cKDTree  # noqa: PLC0415

    bi = np.flatnonzero(band)
    idx = np.full((bi.size, k), -1, np.int64)
    w = np.zeros((bi.size, k))
    cand = ~band & indexed & (parent_grain > 0) & (dist <= width_um / 2 + search_um)
    ci = np.flatnonzero(cand)
    order = np.argsort(parent_grain[ci], kind="stable")
    ci = ci[order]
    gids, starts = np.unique(parent_grain[ci], return_index=True)
    ends = np.r_[starts[1:], ci.size]
    for g, a, b in zip(gids, starts, ends):
        rows = np.flatnonzero(pid_band == g)
        if rows.size == 0:
            continue
        src = ci[a:b]
        kk = min(k, src.size)
        tree = cKDTree(np.c_[x[src], y[src]])
        d, j = tree.query(np.c_[x[bi[rows]], y[bi[rows]]], k=kk)
        d, j = d.reshape(rows.size, kk), j.reshape(rows.size, kk)
        idx[rows, :kk] = src[j]
        w[rows, :kk] = 1.0 / np.maximum(d, 1e-3)
    return idx, w
