"""EXPERIMENTAL scratch repair, geometry part (fix 6.8.3 item 13; method rewritten in fix 6.8.4 item 1, report 0813).
Python-only: works on the per-point arrays (FILE order) of a map step and of its prior-beta reconstruction; the
orientation part (Burgers variants, misorientations) is done by the backend (ops_repair.py).

The band = all points within width / 2 of the drawn polyline (map coordinates, um). Band coordinates: s = arc length
of the point's projection on the polyline, t = signed distance from it (left of the drawing direction > 0),
u = (t + w/2) / w in [0, 1] (0 = the 'minus' edge, 1 = the 'plus' edge).

1. Parents (prior-beta grains) are filled ALONG THE BAND NORMAL from the two band edges (edge_labels: the parent
   grain met first when walking outward from each edge, short runs = damaged fringe removed). Where both edges
   belong to the same parent grain at a station, the band gets it. Where they differ, the parent boundary is
   continued across the band as a straight line from its entry point on one edge to its exit point on the other
   (match_transitions pairs the boundaries of the two edges in order; fill_parents interpolates between the joined
   boundaries). A grain met on one edge only ends at the band middle. Never the band's middle line or
   nearest-grain Voronoi cells.
2. Alpha continues the laths across the band (ops_repair): each band point copies the orientation of the first
   unrepaired point met along the lath direction of a variant of its parent (lath_directions: the long axis of the
   alpha laths of that variant next to the band) if that point is that variant of the same parent; else along the band
   normal from its own side. Only variants of the filled parent are kept.
"""
from __future__ import annotations

import numpy as np


# ---- polyline geometry ------------------------------------------------------------------------------------------
def _poly(polyline) -> np.ndarray:
    P = np.asarray(polyline, float).reshape(-1, 2)
    if len(P) < 2:
        raise ValueError("the scratch line needs at least 2 points")
    return P


def seg_distance(x: np.ndarray, y: np.ndarray, polyline) -> np.ndarray:
    """Distance (um) of every point to a polyline [(x, y), ...] (>= 2 points)."""
    return band_coords(x, y, polyline)[0]


def band_coords(x: np.ndarray, y: np.ndarray, polyline) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """(distance, s, t, segment index) of every point: s = arc length (um) of its projection on the nearest segment
    (clipped to the segment), t = signed perpendicular distance to that segment's line (left normal > 0)."""
    P = _poly(polyline)
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    d = np.full(x.shape, np.inf)
    s = np.zeros(x.shape)
    t = np.zeros(x.shape)
    seg = np.zeros(x.shape, np.int64)
    cum = 0.0
    for k, ((x0, y0), (x1, y1)) in enumerate(zip(P[:-1], P[1:])):
        vx, vy = x1 - x0, y1 - y0
        L = float(np.hypot(vx, vy))
        if L == 0:
            continue
        tt = np.clip(((x - x0) * vx + (y - y0) * vy) / (L * L), 0, 1)
        dk = np.hypot(x - (x0 + tt * vx), y - (y0 + tt * vy))
        better = dk < d
        d = np.where(better, dk, d)
        s = np.where(better, cum + tt * L, s)
        t = np.where(better, ((x - x0) * (-vy) + (y - y0) * vx) / L, t)
        seg = np.where(better, k, seg)
        cum += L
    return d, s, t, seg


def frames(polyline) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Per segment: start point (k, 2), unit tangent (k, 2), left normal (k, 2), start arc length (k)."""
    P = _poly(polyline)
    v = np.diff(P, axis=0)
    L = np.hypot(v[:, 0], v[:, 1])
    tan = v / np.maximum(L, 1e-12)[:, None]
    nrm = np.c_[-tan[:, 1], tan[:, 0]]
    return P[:-1], tan, nrm, np.r_[0.0, np.cumsum(L)[:-1]]


def length(polyline) -> float:
    return float(np.hypot(*np.diff(_poly(polyline), axis=0).T).sum())


def at_s(polyline, s: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Point on the polyline and the left normal at arc length(s) s."""
    p0, tan, nrm, s0 = frames(polyline)
    k = np.clip(np.searchsorted(s0, s, side="right") - 1, 0, len(s0) - 1)
    pt = p0[k] + tan[k] * (s - s0[k])[:, None]
    return pt, nrm[k]


def band_mask(x: np.ndarray, y: np.ndarray, polyline, width_um: float) -> np.ndarray:
    if width_um <= 0:
        raise ValueError("the width must be > 0 um")
    return seg_distance(x, y, polyline) <= width_um / 2


def grid_step(x: np.ndarray, y: np.ndarray, sample: int = 4000) -> float:
    """Measurement step (um): median nearest-neighbour distance of a sample of points."""
    from scipy.spatial import cKDTree  # noqa: PLC0415

    n = x.size
    idx = np.linspace(0, n - 1, min(n, sample)).astype(np.int64)
    tree = cKDTree(np.c_[x, y])
    d, _ = tree.query(np.c_[x[idx], y[idx]], k=2)
    return float(np.median(d[:, 1])) or 1.0


# ---- 1. parents along the band normal ------------------------------------------------------------------------------
def edge_labels(x, y, valid: np.ndarray, labels: np.ndarray, polyline, width_um: float, search_um: float,
                step: float, min_run_um: float = 1.0) -> tuple[np.ndarray, np.ndarray]:
    """Parent labels along both band edges at stations every `step` um: (stations s (N), labels (2, N): row 0 = the
    minus edge, row 1 = the plus edge). At each station the first valid point met walking outward along the normal
    (up to search_um beyond the edge) gives the label; stations with none take the nearest labelled station of the
    same edge; runs shorter than min_run_um (damaged fringe) are merged into their neighbours."""
    from scipy.spatial import cKDTree  # noqa: PLC0415

    L = length(polyline)
    N = max(2, int(np.ceil(L / step)) + 1)
    s = np.linspace(0.0, L, N)
    pt, nrm = at_s(polyline, s)
    vi = np.flatnonzero(valid)
    out = np.zeros((2, N), np.int64)
    if vi.size == 0:
        return s, out
    tree = cKDTree(np.c_[x[vi], y[vi]])
    offs = width_um / 2 + step * (0.6 + np.arange(max(1, int(np.ceil(search_um / step)) + 1)))
    for row, sign in enumerate((-1.0, 1.0)):
        q = pt[:, None, :] + sign * nrm[:, None, :] * offs[None, :, None]          # (N, J, 2)
        d, j = tree.query(q.reshape(-1, 2), k=1, distance_upper_bound=0.75 * step)
        lab = np.where(np.isfinite(d), labels[vi[np.minimum(j, vi.size - 1)]], 0).reshape(N, -1)
        first = np.argmax(lab > 0, axis=1)
        got = lab[np.arange(N), first]
        out[row] = _fill_gaps(got)
        out[row] = _merge_short(out[row], max(1, int(round(min_run_um / step))))
    return s, out


def _fill_gaps(a: np.ndarray) -> np.ndarray:
    """Zeros take the nearest non-zero value of the array (ties: the earlier one)."""
    nz = np.flatnonzero(a > 0)
    if nz.size == 0:
        return a.copy()
    i = np.arange(a.size)
    k = np.clip(np.searchsorted(nz, i), 1, nz.size - 1) if nz.size > 1 else np.zeros(a.size, np.int64)
    if nz.size > 1:
        left, right = nz[k - 1], nz[k]
        pick = np.where(np.abs(i - left) <= np.abs(right - i), left, right)
    else:
        pick = np.full(a.size, nz[0])
    return np.where(a > 0, a, a[pick])


def runs(a: np.ndarray) -> list[tuple[int, int, int]]:
    """(label, first index, last index) of the runs of equal values."""
    if a.size == 0:
        return []
    cut = np.flatnonzero(np.diff(a)) + 1
    starts = np.r_[0, cut]
    ends = np.r_[cut - 1, a.size - 1]
    return [(int(a[s0]), int(s0), int(e0)) for s0, e0 in zip(starts, ends)]


def _merge_short(a: np.ndarray, min_len: int) -> np.ndarray:
    """Runs shorter than min_len take the label of the longer neighbouring run (repeated until none is left)."""
    a = a.copy()
    for _ in range(50):
        r = runs(a)
        short = [k for k, (_g, s0, e0) in enumerate(r) if e0 - s0 + 1 < min_len]
        if not short or len(r) == 1:
            break
        k = min(short, key=lambda k: r[k][2] - r[k][1])
        nb = [m for m in (k - 1, k + 1) if 0 <= m < len(r)]
        m = max(nb, key=lambda m: r[m][2] - r[m][1])
        a[r[k][1]:r[k][2] + 1] = r[m][0]
    return a


def transitions(a: np.ndarray) -> list[tuple[int, int, int]]:
    """Parent boundaries along one edge: (station index before the change, label before, label after)."""
    k = np.flatnonzero(np.diff(a))
    return [(int(i), int(a[i]), int(a[i + 1])) for i in k]


def match_transitions(lo: np.ndarray, hi: np.ndarray, max_shift: int) -> list[tuple[int, int]]:
    """Order-preserving matching of the parent boundaries of the two edges (indices into transitions(lo),
    transitions(hi)): the same pair of grains on both sides, at most max_shift stations apart; as many as possible,
    closer pairs preferred."""
    A, B = transitions(lo), transitions(hi)
    n, m = len(A), len(B)
    S = np.zeros((n + 1, m + 1))

    def gain(i, j):
        (ia, a0, a1), (ib, b0, b1) = A[i], B[j]
        if (a0, a1) != (b0, b1) or abs(ia - ib) > max_shift:
            return None
        return 1.0 - 0.5 * abs(ia - ib) / max(max_shift, 1)
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            g = gain(i - 1, j - 1)
            S[i, j] = max(S[i - 1, j], S[i, j - 1], S[i - 1, j - 1] + g if g is not None else -1.0)
    out = []
    i, j = n, m
    while i > 0 and j > 0:
        g = gain(i - 1, j - 1)
        if g is not None and np.isclose(S[i, j], S[i - 1, j - 1] + g):
            out.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif S[i - 1, j] >= S[i, j - 1]:
            i -= 1
        else:
            j -= 1
    return out[::-1]


def fill_parents(s_pt: np.ndarray, u_pt: np.ndarray, s: np.ndarray, lab: np.ndarray, max_shift_um: float
                 ) -> np.ndarray:
    """Parent label of band points at (s_pt, u_pt) from the edge labels (stations s, lab (2, N)). Each parent boundary
    met on both edges is continued as the straight line joining its entry and exit points; between two such lines a
    point takes the label of the nearer edge at its interpolated station (= the label of both edges where they
    agree; a grain met on one edge only ends at the band middle)."""
    step = float(s[1] - s[0]) if s.size > 1 else 1.0
    lo, hi = lab
    A, B = transitions(lo), transitions(hi)
    pairs = match_transitions(lo, hi, max(1, int(round(max_shift_um / step))))
    L = float(s[-1])
    C = np.asarray([(0.0, 0.0)] + [((A[i][0] + 0.5) * step, (B[j][0] + 0.5) * step) for i, j in pairs] + [(L, L)])
    out = np.zeros(s_pt.size, np.int64)
    u = np.clip(u_pt, 0, 1)
    for a in range(0, s_pt.size, 20000):
        b = min(s_pt.size, a + 20000)
        uu = u[a:b, None]
        f = (1 - uu) * C[None, :, 0] + uu * C[None, :, 1]                          # (n, nC), monotone in C
        c = np.clip((f <= s_pt[a:b, None]).sum(1) - 1, 0, len(C) - 2)
        r = np.arange(b - a)
        f0, f1 = f[r, c], f[r, c + 1]
        lam = np.where(f1 > f0, (s_pt[a:b] - f0) / np.where(f1 > f0, f1 - f0, 1), 0.5).clip(0, 1)
        sm = C[c, 0] + lam * (C[c + 1, 0] - C[c, 0])
        sp = C[c, 1] + lam * (C[c + 1, 1] - C[c, 1])
        im = np.clip(np.floor(sm / step + 0.5).astype(np.int64), 0, lo.size - 1)
        ip = np.clip(np.floor(sp / step + 0.5).astype(np.int64), 0, hi.size - 1)
        out[a:b] = np.where(u[a:b] < 0.5, lo[im], hi[ip])
    return out


# ---- 2. alpha laths --------------------------------------------------------------------------------------------
def lath_directions(x, y, groups: np.ndarray, step: float, min_px: int = 8, min_aniso: float = 0.35,
                    exclude: np.ndarray | None = None) -> dict[int, np.ndarray]:
    """Long-axis direction (unit 2-vector) per group (e.g. parent * 16 + variant) from the connected patches of its
    points: second moments of each patch of >= min_px points, combined as an orientation (nematic) tensor weighted
    by patch size x elongation. Patches with a point in `exclude` (cut by the edge of the region looked at) are left
    out. Groups whose patches are not elongated (anisotropy < min_aniso) get none."""
    from scipy.sparse import coo_matrix  # noqa: PLC0415
    from scipy.sparse.csgraph import connected_components  # noqa: PLC0415
    from scipy.spatial import cKDTree  # noqa: PLC0415

    out: dict[int, np.ndarray] = {}
    order = np.argsort(groups, kind="stable")
    gs, starts = np.unique(groups[order], return_index=True)
    ends = np.r_[starts[1:], order.size]
    for g, a, b in zip(gs, starts, ends):
        if g < 0 or b - a < min_px:
            continue
        idx = order[a:b]
        P = np.c_[x[idx], y[idx]]
        pairs = cKDTree(P).query_pairs(1.25 * step, output_type="ndarray")
        n = idx.size
        if pairs.size == 0:
            continue
        A = coo_matrix((np.ones(len(pairs)), (pairs[:, 0], pairs[:, 1])), shape=(n, n))
        nc, lab = connected_components(A, directed=False)
        Q = np.zeros((2, 2))
        wsum = 0.0
        cut = (np.bincount(lab, weights=exclude[idx].astype(float), minlength=nc) > 0) if exclude is not None \
            else np.zeros(nc, bool)
        for c in range(nc):
            m = lab == c
            k = int(m.sum())
            if k < min_px or cut[c]:
                continue
            cov = np.cov(P[m].T)
            ev, evec = np.linalg.eigh(cov)
            if ev[1] <= 0:
                continue
            el = 1 - ev[0] / ev[1]
            d = evec[:, 1]
            w = k * el
            Q += w * (np.outer(d, d) - 0.5 * np.eye(2))
            wsum += w
        if wsum <= 0:
            continue
        ev, evec = np.linalg.eigh(Q / wsum)
        if 2 * ev[1] >= min_aniso:                     # 2 * largest eigenvalue = order parameter in [0, 1]
            out[int(g)] = evec[:, 1]
    return out


def ray_exit(px, py, dx, dy, t_pt, seg, polyline, width_um: float) -> np.ndarray:
    """Distance along the unit direction (dx, dy) from band points (px, py; signed offset t_pt on segment seg) to the
    band edge it reaches first (inf when the direction runs parallel to the band)."""
    _p0, _tan, nrm, _s0 = frames(polyline)
    dt = dx * nrm[seg, 0] + dy * nrm[seg, 1]
    with np.errstate(divide="ignore", invalid="ignore"):
        lam = np.where(dt > 1e-9, (width_um / 2 - t_pt) / dt, np.where(dt < -1e-9, (-width_um / 2 - t_pt) / dt,
                                                                           np.inf))
    return np.maximum(lam, 0)


def first_outside(tree, cand_idx: np.ndarray, px, py, dx, dy, lam: np.ndarray, step: float, tries: int = 4
                  ) -> np.ndarray:
    """Index (into the map) of the first candidate point met along the ray beyond the band edge (lam = distance to
    the edge), tried at 0.6, 1.6, ... steps beyond it; -1 = none within reach."""
    out = np.full(px.size, -1, np.int64)
    todo = np.isfinite(lam)
    for k in range(tries):
        if not todo.any():
            break
        ii = np.flatnonzero(todo)
        lk = lam[ii] + step * (0.6 + k)
        q = np.c_[px[ii] + dx[ii] * lk, py[ii] + dy[ii] * lk]
        d, j = tree.query(q, k=1, distance_upper_bound=0.75 * step)
        ok = np.isfinite(d)
        out[ii[ok]] = cand_idx[np.minimum(j[ok], cand_idx.size - 1)]
        todo[ii[ok]] = False
    return out


# ---- band width from the IQ / CI / KAM profile ---------------------------------------------------------------------
def width_profile(x, y, polyline, props: dict[str, np.ndarray], half_um: float = 20.0, bin_um: float | None = None,
                  step: float | None = None) -> dict:
    """Median of each property (iq, ci, kam ...) in bins of the signed distance t across the line (only points whose
    projection lies inside the polyline, not beyond its ends), and the suggested band width: the scratch = the
    contiguous run of bins around the line where the damage score (low IQ / CI, high KAM, each scaled by its spread
    outside |t| > half / 2) exceeds half its peak; suggested width = that run's width + 2 steps."""
    d, s, t, _seg = band_coords(x, y, polyline)
    L = length(polyline)
    step = step or grid_step(x, y)
    bw = bin_um or max(step, 0.25)
    m = (np.abs(t) <= half_um) & (s > 1e-6) & (s < L - 1e-6)
    edges = np.arange(-half_um, half_um + bw, bw)
    centres = 0.5 * (edges[:-1] + edges[1:])
    b = np.clip(np.digitize(t[m], edges) - 1, 0, centres.size - 1)
    prof: dict[str, list] = {}
    score = np.zeros(centres.size)
    outer = np.abs(centres) > half_um / 2
    for k, v in props.items():
        if v is None:
            continue
        vv = np.asarray(v, float)[m]
        med = np.full(centres.size, np.nan)
        for i in range(centres.size):
            sel = vv[b == i]
            sel = sel[np.isfinite(sel)]
            if sel.size:
                med[i] = float(np.median(sel))
        prof[k] = med.tolist()
        base = np.nanmedian(med[outer]) if np.isfinite(med[outer]).any() else np.nan
        spread = np.nanstd(med[outer]) if np.isfinite(med[outer]).any() else np.nan
        if not np.isfinite(base):
            continue
        scale = max(spread, 0.05 * abs(base), 1e-9)
        dev = (med - base) / scale * (1.0 if k == "kam" else -1.0)                 # damage > 0
        score = np.fmax(score, np.nan_to_num(dev, nan=0.0))
    res = {"t_um": centres.tolist(), "profile": prof, "score": score.tolist(), "suggested_width_um": None,
           "scratch_from_um": None, "scratch_to_um": None, "bin_um": bw}
    inner = np.abs(centres) <= half_um / 2
    if score[inner].max(initial=0) < 3:                                   # nothing stands out of the noise
        return res
    i0 = int(np.flatnonzero(inner)[np.argmax(score[inner])])
    thr = 0.5 * score[i0]
    lo_, hi_ = i0, i0
    while lo_ > 0 and score[lo_ - 1] >= thr:
        lo_ -= 1
    while hi_ < centres.size - 1 and score[hi_ + 1] >= thr:
        hi_ += 1
    a, b2 = float(edges[lo_]), float(edges[hi_ + 1])
    res.update(scratch_from_um=a, scratch_to_um=b2,
               suggested_width_um=round(2 * max(abs(a), abs(b2)) + 2 * step, 2))
    return res
