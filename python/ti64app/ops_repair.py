"""EXPERIMENTAL scratch repair (fix 6.8.3 item 13, report 1417; method rewritten in fix 6.8.4 item 1, report 0813):
op ebsd.scratch_repair.

A map step like a cleanup operation: it works on the CURRENT map of the map id and its newest prior-beta
reconstruction, and produces a new current map in which only the points of the band along the drawn scratch are
replaced (repair_band):
  1. parents (prior-beta grains) are filled along the band normal from the two band edges; where the edges differ,
     the parent boundary is continued straight across the band from its entry to its exit point (scratch.py);
  2. alpha continues the laths across the band: each band point copies the orientation of the first unrepaired
     point along the lath direction of a variant of its parent (that point must be that variant of the same parent),
     else along the band normal from its own side (another parent's alpha there is replaced by the closest variant of
     the filled parent, retained beta of the same parent is copied). Only variants of the filled parent are kept.
The input map is never changed: the band's original points are kept in the step's 'original' output, Undo removes the
step, and the steps that depend on the map (reconstruction, grains, KAM, ...) are updated automatically afterwards
(service.update_dependents, fix 6.8.4 item 2). Repaired points carry cleanup flag FLAG_REPAIRED and prop 'repaired' =
1. pymtex only until the user approves the method (then MATLAB, CLAUDE.md).
"""
from __future__ import annotations

import numpy as np
from pydantic import BaseModel, Field, field_validator, model_validator

from . import progress
from . import scratch as sc
from .ops_ebsd import resolve_source, step_npz
from .service import OpContext, latest_step, op

FLAG_REPAIRED = 7          # cleanup flag (after the FLAG_* codes of pymtex_backend.py)
METHOD = "normal_parents+lath_alpha+damaged_only"   # recorded (fix 6.8.8); older: "normal_parents+lath_alpha"


class ScratchRepairParams(BaseModel):
    map_id: str
    polyline: list[tuple[float, float]]             # the scratch, map coordinates (um), >= 2 points
    width_um: float = Field(..., gt=0, le=100)
    search_um: float = Field(5.0, gt=0, le=100)      # how far beyond the band edge parents / sources are looked for
    # only parent grains at least this large fill the band: the reconstruction breaks the damaged fringe next to a
    # scratch into many small wrong parent grains, which would otherwise be extended across it
    min_parent_um2: float = Field(50.0, ge=0)
    variant_tol_deg: float = Field(5.0, gt=0, le=15)  # an alpha point is 'variant v of its parent' within this angle
    exclude_from_statistics: bool = False           # leave repaired points out of texture / elastic results
    # fix 6.8.8 item 7 (report 1743): only the damaged band points are replaced (not indexed, CI < ci_min, no parent
    # grain, or a reconstruction fit worse than variant_tol_deg); measured points that fit their parent are kept. In
    # JU04_A the scratch lowered IQ by 30 % but left CI and the fit to the parent as good as beside it, so replacing
    # every band point threw measured laths away. Steps recorded before (another method) replace all band points.
    only_damaged: bool = True
    ci_min: float = Field(0.1, ge=0, le=1)
    source: str | None = None                       # filled in: the map step repaired
    recon: str | None = None                        # filled in: the reconstruction used
    method: str = METHOD                            # filled in: the method version (recorded)
    experimental: bool = True                       # label (recipe, History)

    @model_validator(mode="before")
    @classmethod
    def _old_method(cls, d):
        if isinstance(d, dict) and d.get("method") and d["method"] != METHOD and "only_damaged" not in d:
            d = {**d, "only_damaged": False}             # replay of a step recorded with the earlier method
        return d

    @field_validator("polyline")
    @classmethod
    def _two(cls, v):
        if len(v) < 2:
            raise ValueError("the scratch line needs at least 2 points")
        return v


def _current(project, map_id: str):
    from .recipe import current_map_step  # noqa: PLC0415

    s = current_map_step(project.recipe().steps, map_id)
    if s is None:
        raise KeyError(f"map {map_id!r} is not loaded yet")
    return s


def preview(project, map_id: str, polyline, width_um: float) -> dict:
    """Points of the band on the current map (no backend, nothing recorded): count and how many are not indexed."""
    s = _current(project, map_id)
    with np.load(project.root / s.outputs["ebsd"].path, allow_pickle=False) as z:
        m = sc.band_mask(z["x"], z["y"], polyline, width_um)
        ni = int((m & (z["phase"] == 0)).sum())
    return {"n_band": int(m.sum()), "n_not_indexed": ni, "source": s.id}


def preview_png(project, map_id: str, polyline, width_um: float, margin_um: float = 15.0, max_px: int = 900) -> bytes:
    """Picture of the band before a repair (fix 6.8.5 item 11, Claude panel): the map around the line in grey (IQ,
    else CI), the band points tinted red, not-indexed points dark; nothing recorded."""
    from . import layers as lay  # noqa: PLC0415
    from .raster import PixelGrid, colour_image, png_bytes  # noqa: PLC0415

    s = _current(project, map_id)
    with np.load(project.root / s.outputs["ebsd"].path, allow_pickle=False) as z:
        x, y = z["x"], z["y"]
        q = next((z[f"prop_{k}"].astype(float) for k in ("iq", "ci") if f"prop_{k}" in z.files), None)
        phase = z["phase"]
    L = lay.layout_for(project, map_id, s.id)
    if q is None:
        q = np.ones(x.size)
    lo, hi = np.nanpercentile(q, [1, 99]) if q.size else (0.0, 1.0)
    g8 = (np.clip((q - lo) / max(hi - lo, 1e-12), 0, 1) * 200 + 40).astype(np.uint8)
    col = np.stack([g8, g8, g8, np.full_like(g8, 255)], 1)
    col[phase == 0, :3] = 25
    band = sc.band_mask(x, y, polyline, width_um)
    col[band, 0] = np.clip(col[band, 0].astype(int) * 0.4 + 255 * 0.6, 0, 255).astype(np.uint8)
    col[band, 1] = (col[band, 1] * 0.4).astype(np.uint8)
    col[band, 2] = (col[band, 2] * 0.4).astype(np.uint8)
    pl = np.asarray(polyline, float)
    x0e, x1e, y0e, y1e = L.extent
    bx0, by0 = max(x0e, pl[:, 0].min() - width_um / 2 - margin_um), max(y0e, pl[:, 1].min() - width_um / 2 - margin_um)
    bx1, by1 = min(x1e, pl[:, 0].max() + width_um / 2 + margin_um), min(y1e, pl[:, 1].max() + width_um / 2 + margin_um)
    if bx1 <= bx0 or by1 <= by0:
        raise ValueError("the line is outside the map")
    px = max((bx1 - bx0), (by1 - by0)) / max_px
    px = max(px, L.dx / 4)
    g = PixelGrid(bx0, by0, px, px, max(1, int((bx1 - bx0) / px)), max(1, int((by1 - by0) / px)))
    return png_bytes(colour_image(L, g, col, hexagons=L.hex))


def profile(project, map_id: str, polyline, half_um: float = 20.0) -> dict:
    """IQ / CI (and KAM when a current KAM map exists) across the drawn line and the suggested band width
    (scratch.width_profile; fix 6.8.4 item 1)."""
    s = _current(project, map_id)
    with np.load(project.root / s.outputs["ebsd"].path, allow_pickle=False) as z:
        x, y = z["x"], z["y"]
        props = {k: z[f"prop_{k}"].astype(float) for k in ("iq", "ci") if f"prop_{k}" in z.files}
    kam_steps = [t for t in project.recipe().steps if t.op == "map.compute" and not t.stale
                 and t.params.get("map_id") == map_id and t.params.get("kind") == "kam"
                 and t.params.get("source") == s.id]
    kam = kam_steps[-1] if kam_steps else None
    if kam is not None:
        try:
            with np.load(project.root / kam.outputs["values"].path, allow_pickle=False) as z:
                v = z["values"].astype(float)
            if v.size == x.size:
                props["kam"] = v
        except (KeyError, OSError, ValueError):
            pass
    out = sc.width_profile(x, y, polyline, props, half_um=half_um)
    out["has_kam"] = "kam" in props
    return out


def profile_png(prof: dict, width_um: float | None = None) -> bytes:
    """Small figure of the profile (each property scaled to its own range) with the suggested scratch and the band."""
    import io  # noqa: PLC0415

    import matplotlib  # noqa: PLC0415

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # noqa: PLC0415

    t = np.asarray(prof["t_um"])
    fig, ax = plt.subplots(figsize=(4.6, 2.0), dpi=110)
    cols = {"iq": "#2563eb", "ci": "#15803d", "kam": "#b45309"}
    for k, v in prof["profile"].items():
        v = np.asarray(v, float)
        if not np.isfinite(v).any():
            continue
        lo, hi = np.nanmin(v), np.nanmax(v)
        ax.plot(t, (v - lo) / (hi - lo if hi > lo else 1), color=cols.get(k, "k"), lw=1.2, label=k.upper())
    if prof.get("suggested_width_um"):
        ax.axvspan(prof["scratch_from_um"], prof["scratch_to_um"], color="#f59e0b", alpha=0.25, lw=0,
                   label="scratch")
    if width_um:
        for v in (-width_um / 2, width_um / 2):
            ax.axvline(v, color="#7c3aed", lw=1, ls="--")
    ax.set_xlabel("distance across the line [µm]", fontsize=8)
    ax.set_yticks([])
    ax.tick_params(labelsize=7)
    ax.legend(fontsize=6, ncol=4, loc="lower right", frameon=False)
    fig.tight_layout(pad=0.3)
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def damaged_points(M: dict, R: dict, pg: np.ndarray, p: ScratchRepairParams) -> np.ndarray:
    """Points that need a repair (fix 6.8.8 item 7): not indexed, CI below ci_min, no parent grain (after the small
    ones were removed) or a reconstruction fit worse than variant_tol_deg."""
    bad = (M["phase"] == 0) | (pg <= 0)
    if "prop_ci" in M:
        bad |= np.asarray(M["prop_ci"], float) < p.ci_min
    fit = R.get("prop_recon_fit") if hasattr(R, "get") else None
    if fit is not None:
        fit = np.asarray(fit, float)
        bad |= np.where(np.isnan(fit), False, fit > p.variant_tol_deg)
    return bad


def repair_band(backend, h, M: dict, pg: np.ndarray, grain_id: np.ndarray, grain_mean_quat: np.ndarray,
                pnames: dict, p: ScratchRepairParams, damaged: np.ndarray | None = None,
                p2c_quat=None) -> dict:
    """The repair of one band (no recording): arrays M of the map (x, y, phase, quat), parent grain per point pg (0 =
    none; small grains already removed), the reconstruction's grain table. Returns {idx, quat, phase_name, done,
    counts...} for the band points."""
    from scipy.spatial import cKDTree  # noqa: PLC0415

    from .phases import ALPHA, BETA  # noqa: PLC0415

    x, y, phase, quat = M["x"], M["y"], M["phase"], M["quat"]
    w = p.width_um
    dist, s, t, seg = sc.band_coords(x, y, p.polyline)
    band = dist <= w / 2
    bi = np.flatnonzero(band)
    if bi.size == 0:
        raise ValueError("the band contains no points of the map: draw the line over the scratch")
    step = sc.grid_step(x, y)
    is_beta = np.isin(phase, [k for k, v in pnames.items() if v == BETA])
    is_alpha = np.isin(phase, [k for k, v in pnames.items() if v == ALPHA])

    # 1. parents along the normal, boundaries joined across the band
    progress.report("parent grains along the band normal", 0.15)
    s_st, lab = sc.edge_labels(x, y, ~band & (pg > 0), pg, p.polyline, w, p.search_um, step)
    u = (t[bi] + w / 2) / w
    pid = sc.fill_parents(s[bi], u, s_st, lab, max_shift_um=3 * w + p.search_um)
    lut = np.full(int(max(grain_id.max(initial=0), pg.max(initial=0), pid.max(initial=0))) + 1, -1, np.int64)
    lut[grain_id] = np.arange(grain_id.size)
    gq = np.asarray(grain_mean_quat, float).reshape(-1, 4)

    # variants of the alpha next to the band (relative to their own parent's mean orientation)
    progress.report("α variants next to the band", 0.3)
    # a wide region: lath shapes estimated in a narrow strip along the band would come out parallel to it
    reach = max(p.search_um, 30.0, 3 * w)
    near = ~band & (dist <= w / 2 + reach) & is_alpha & (pg > 0) & (lut[np.minimum(pg, lut.size - 1)] >= 0)
    ni = np.flatnonzero(near)
    vid = np.full(x.size, -1, np.int64)
    vang = np.full(x.size, np.inf)
    if ni.size:
        ids, ang = backend.burgers_variant_ids(h, gq[lut[pg[ni]]], quat[ni], p2c_quat=p2c_quat)
        vid[ni], vang[ni] = ids, ang
    good = near & (vang <= p.variant_tol_deg)
    gi = np.flatnonzero(good)
    cut = dist[gi] >= w / 2 + reach - 1.5 * step               # patches cut by the region's outer edge: left out
    dirs = sc.lath_directions(x[gi], y[gi], pg[gi] * 16 + vid[gi], step, exclude=cut)

    # 2. alpha along the lath direction of a variant of the filled parent
    progress.report("α laths across the band", 0.5)
    # A lath that crosses the band meets its own variant on BOTH sides along its direction; a chance hit of a
    # variant's pixel on both sides is rare (on one side it is not: about one variant in six there). Ranking:
    # both-sided (shortest chord) > one-sided if not much farther than the point straight across the edge > normal.
    src = np.full(bi.size, -1, np.int64)
    how = np.zeros(bi.size, np.int8)    # 1 lath, 2 normal (copied), 3 normal (closest variant), 4 beta, 5 lath (any)
    best2 = np.full(bi.size, np.inf)                 # chord of the best both-sided candidate
    best1 = np.full(bi.size, np.inf)                 # distance of the best one-sided candidate
    src1 = np.full(bi.size, -1, np.int64)
    bestL = np.full(bi.size, np.inf)                 # distance of the best 'any variant' lath-direction candidate
    srcL = np.full(bi.size, -1, np.int64)
    max_reach = 2 * w + p.search_um
    outside = np.flatnonzero(~band & (dist <= w / 2 + 3 * step))     # the first points beyond the band edge
    otree = cKDTree(np.c_[x[outside], y[outside]])
    # their variant relative to the parent the band is filled with at that place (the edge label of their station),
    # not to their own reconstruction parent: the fringe next to a scratch often has none or a wrong one
    st_i = np.clip(np.floor(s[outside] / max(s_st[1] - s_st[0], 1e-9) + 0.5).astype(np.int64), 0, s_st.size - 1)
    eg = np.full(x.size, 0, np.int64)
    eg[outside] = np.where(t[outside] >= 0, lab[1][st_i], lab[0][st_i])
    evid = np.full(x.size, -1, np.int64)
    eang = np.full(x.size, np.inf)
    oa = outside[is_alpha[outside] & (eg[outside] > 0) & (lut[np.minimum(eg[outside], lut.size - 1)] >= 0)]
    if oa.size:
        evid[oa], eang[oa] = backend.burgers_variant_ids(h, gq[lut[eg[oa]]], quat[oa], p2c_quat=p2c_quat)
    egood = eang <= p.variant_tol_deg
    for g in np.unique(pid[pid > 0]):
        rows = np.flatnonzero(pid == g)
        bx, by = x[bi[rows]], y[bi[rows]]
        for key, dvec in dirs.items():
            if key // 16 != g:
                continue
            v = key % 16
            hit = []
            for sign in (1.0, -1.0):
                dx = np.full(rows.size, sign * dvec[0])
                dy = np.full(rows.size, sign * dvec[1])
                lam = sc.ray_exit(bx, by, dx, dy, t[bi[rows]], seg[bi[rows]], p.polyline, w)
                lam[lam > max_reach] = np.inf
                j = sc.first_outside(otree, outside, bx, by, dx, dy, lam, step, tries=2)
                jj = np.maximum(j, 0)
                # loose (fix 6.8.8 item 7): along a lath direction of this parent, any good variant of it is met
                jl = np.where((j >= 0) & egood[jj] & (eg[jj] == g), j, -1)
                bl = (jl >= 0) & (lam < bestL[rows])
                srcL[rows[bl]] = jl[bl]
                bestL[rows[bl]] = lam[bl]
                # strict: the first point met must itself be variant v of this parent, with a good fit
                j = np.where((j >= 0) & egood[jj] & (eg[jj] == g) & (evid[jj] == v), j, -1)
                hit.append((j, lam))
            (jp, lp), (jm, lm) = hit
            both = (jp >= 0) & (jm >= 0)
            chord = np.where(both, lp + lm, np.inf)
            near_j = np.where(lp <= lm, jp, jm)
            better = both & (chord < best2[rows])
            src[rows[better]] = near_j[better]
            best2[rows[better]] = chord[better]
            how[rows[better]] = 1
            one = np.where(jp >= 0, lp, np.inf)
            one_j = np.where(jp >= 0, jp, -1)
            sw = (jm >= 0) & (lm < one)
            one, one_j = np.where(sw, lm, one), np.where(sw, jm, one_j)
            b1 = (one_j >= 0) & (one < best1[rows])
            src1[rows[b1]] = one_j[b1]
            best1[rows[b1]] = one[b1]
    # the band normal, both sides: a source is usable only when it is a variant of the FILLED parent (alpha) or
    # close to it (retained beta)
    progress.report("band normal", 0.65)
    edge_d = w / 2 - np.abs(t[bi])
    _p0, _tan, nrm, _s0 = sc.frames(p.polyline)
    pool = np.flatnonzero(~band & (dist <= w / 2 + p.search_um) & (phase > 0))
    nsrc = np.full((2, bi.size), -1, np.int64)       # row 0: own side, row 1: the other side
    nok = np.zeros((2, bi.size), bool)
    rows_p = np.flatnonzero(pid > 0)
    if pool.size and rows_p.size:
        tree = cKDTree(np.c_[x[pool], y[pool]])
        for k_side, side in enumerate((1.0, -1.0)):
            rr = rows_p
            sg = np.where(t[bi[rr]] >= 0, 1.0, -1.0) * side
            k_ = seg[bi[rr]]
            dx, dy = sg * nrm[k_, 0], sg * nrm[k_, 1]
            lam = sc.ray_exit(x[bi[rr]], y[bi[rr]], dx, dy, t[bi[rr]], k_, p.polyline, w)
            j = sc.first_outside(tree, pool, x[bi[rr]], y[bi[rr]], dx, dy, lam, step,
                                 tries=int(np.ceil(p.search_um / step)))
            hit = j >= 0
            rr, jj = rr[hit], j[hit]
            nsrc[k_side, rr] = jj
            fit = np.full(rr.size, np.inf)
            a_, b_ = is_alpha[jj], is_beta[jj]
            if a_.any():
                fit[a_] = backend.burgers_variant_ids(h, gq[lut[pid[rr[a_]]]], quat[jj[a_]], p2c_quat=p2c_quat)[1]
            if b_.any():
                fit[b_] = backend.misorientation_deg(h, BETA, gq[lut[pid[rr[b_]]]], quat[jj[b_]])
            nok[k_side, rr] = fit <= p.variant_tol_deg

    def take(mask, j, kind):
        m = mask & (src < 0) & (j >= 0)
        src[m] = j[m]
        how[m] = np.where(is_beta[np.maximum(j[m], 0)], 4, kind)

    lath2 = src.copy()                               # both-sided lath candidates found above
    src[:] = -1
    how[:] = 0
    # priority: (1) at the edge: the neighbour straight across it (no new boundary along the edge); (2) a lath met
    # on both sides; (3) a lath met on one side, not much farther than straight across the edge; (4) the normal, own
    # side, then (5) the other side; (6) the nearest variant of the filled parent; (7) the closest variant of the
    # filled parent to the own-side source (validation: mostly wrong, last resort)
    take((edge_d < 1.5 * step) & nok[0], nsrc[0], 2)
    take(np.ones(bi.size, bool), lath2, 1)
    # a lath met on one side continues across the band along its own direction, however obliquely it meets the band
    # (fix 6.8.8 item 7: limited to 'not farther than straight across', laths crossing a 45° band were almost all
    # rejected and 84 % of JU04_A's band was copied along the normal, as stripes across the band)
    take(best1 <= max_reach, src1, 1)
    # then along the lath direction that meets a variant of the filled parent first (laths of the parent continue
    # across the band instead of stripes along the band normal)
    take(bestL <= max_reach, srcL, 5)
    take(nok[0], nsrc[0], 2)
    take(nok[1], nsrc[1], 2)
    progress.report("nearest variants of the filled parent", 0.72)
    for g in np.unique(pid[(src < 0) & (pid > 0)]):
        rows = np.flatnonzero((src < 0) & (pid == g))
        cand = np.r_[gi[pg[gi] == g], np.flatnonzero(egood & (eg == g))]
        if cand.size == 0:
            continue
        d_, j_ = cKDTree(np.c_[x[cand], y[cand]]).query(np.c_[x[bi[rows]], y[bi[rows]]], k=1,
                                                         distance_upper_bound=w + p.search_um)
        okr = np.isfinite(d_)
        src[rows[okr]] = cand[np.minimum(j_[okr], cand.size - 1)]
        how[rows[okr]] = 2
    first_src = nsrc[0]
    sn = (src < 0) & (pid > 0) & (first_src >= 0) & is_alpha[np.maximum(first_src, 0)]
    src[sn], how[sn] = first_src[sn], 3
    snap_rows = np.flatnonzero(sn).tolist()
    snap_src = first_src[sn].tolist()

    new_q = np.full((bi.size, 4), np.nan)
    ok = src >= 0
    new_q[ok] = quat[src[ok]]
    ph_names = np.where(is_beta[np.maximum(src, 0)] & ok, BETA, ALPHA).astype("U16")
    if snap_rows:                                     # another parent's alpha: the closest variant of the filled parent
        progress.report("closest variants", 0.75)
        sr = np.asarray(snap_rows)
        pq = gq[lut[pid[sr]]]
        q_, _f = backend.burgers_pick(h, pq, quat[np.asarray(snap_src)][:, None, :], np.ones((sr.size, 1)),
                                      p2c_quat=p2c_quat)
        new_q[sr] = q_
        ph_names[sr] = ALPHA
    done = ~np.isnan(new_q).any(1) & (pid > 0)
    if damaged is not None:          # only the damaged points (fix 6.8.8): the measured ones stay and are sources
        bad = damaged[bi]
        done &= bad
        kept = np.flatnonzero(~bad & (phase[bi] > 0) & (pid > 0))
        # damaged points next to kept ones continue them (same filled parent, up to 3 rings, like a grain dilation);
        # the rest keeps the band fill above
        if kept.size:
            have = kept
            for _ring in range(3):
                todo = np.flatnonzero(bad & (how != 6))
                if todo.size == 0 or have.size == 0:
                    break
                d_, j_ = cKDTree(np.c_[x[bi[have]], y[bi[have]]]).query(np.c_[x[bi[todo]], y[bi[todo]]], k=1,
                                                                        distance_upper_bound=1.6 * step)
                okn = np.isfinite(d_)
                nb = have[np.minimum(j_, have.size - 1)]
                okn &= pid[nb] == pid[todo]
                rows, nb = todo[okn], nb[okn]
                if rows.size == 0:
                    break
                from_kept = ~bad[nb]
                new_q[rows] = np.where(from_kept[:, None], quat[bi[nb]], new_q[nb])
                ph_names[rows] = np.where(from_kept, np.where(is_beta[bi[nb]], BETA, ALPHA), ph_names[nb])
                how[rows] = 6
                done[rows] = ~np.isnan(new_q[rows]).any(1)
                have = np.r_[have, rows]
    pairs = sc.match_transitions(lab[0], lab[1], max(1, int(round((3 * w + p.search_um) / step))))
    return {"idx": bi, "quat": new_q, "phase_name": ph_names, "done": done, "pid": pid, "how": how,
            "n_lath_dirs": len(dirs), "lath_dirs": dirs, "n_edge_runs": [len(sc.runs(lab[0])), len(sc.runs(lab[1]))],
            "n_matched": len(pairs), "step_um": step}


SCRATCH_BACKENDS = ("pymtex",)                  # backends that can repair scratches


@op("ebsd.scratch_repair", ScratchRepairParams, uses_backend=True)
def _scratch_repair(ctx: OpContext) -> None:
    """EXPERIMENTAL. Repairs the points along a drawn scratch (polyline + width, um): parents filled along the band
    normal from both edges (parent boundaries joined straight across the band), alpha continued along the lath
    direction of a variant of the filled parent (else along the band normal), only variants of that parent kept.
    Uses the newest reconstruction of this map to find the parents; produces a new current map (the input map stays
    as it is); the reconstruction and other dependent steps are updated afterwards. pymtex only for now."""
    p = ScratchRepairParams.model_validate(ctx.params)
    if ctx.backend.name not in SCRATCH_BACKENDS:          # before any other precondition (reconstruction, ...)
        from .backends.base import BackendFeatureUnavailable  # noqa: PLC0415

        raise BackendFeatureUnavailable("scratch repair (experimental, pymtex only for now)", ctx.backend.name)
    src = resolve_source(ctx, p.map_id, p.source)
    rec = _recorded(ctx)
    if rec is not None and (ctx.need_object or not _exists(ctx, p.recon)):
        # rebuild (viewer, later step after a restart) or replay after the reconstruction it used was replaced: the
        # repaired points are recorded, so the reconstruction is not needed again
        h = ctx.use(src)
        new = ctx.backend.replace_points(h, rec["idx"], rec["quat"], rec["phase_name"], FLAG_REPAIRED)
        ctx.remember(new)
        if not ctx.need_object:
            ctx.params.update(source=src)
            ctx.output("ebsd", "npz", ctx.backend.get_ebsd(new))
            ctx.output("repaired", "npz", rec)
        return
    rs = ctx.project.recipe().step(p.recon) if p.recon else latest_step(ctx.project, ("recon.run",), map_id=p.map_id)
    if rs is None:
        raise ValueError("scratch repair needs a prior-β reconstruction of this map first (section 'Prior-β "
                         "reconstruction', Apply): the band is filled from the parent grains around it")
    # only a CURRENT reconstruction of the map as it is now (fix 6.8.8 item 7): a stale one or one made before a
    # cleanup would fill the band from parent grains of another map state
    if rs.stale or rs.params.get("source") != src:
        why = ("it is stale" if rs.stale else
               f"it was made on {rs.params.get('source')}, the map is now {src} (a cleanup or another repair came "
               "after it)")
        raise ValueError(f"scratch repair needs a current prior-β reconstruction of this map; the newest one "
                         f"({rs.id}) is out of date: {why}. Apply 'Prior-β reconstruction' again first.")
    progress.report("band and parent grains", 0.1)
    M = step_npz(ctx, src, "ebsd")
    R = step_npz(ctx, rs.id, "ebsd")
    RD = step_npz(ctx, rs.id, "recon")
    if R["x"].size != M["x"].size:
        raise ValueError(f"the reconstruction {rs.id} was made on a map with a different number of points; "
                         "reconstruct this map again first")
    pg = R["prop_parent_grain"].astype(np.int64)
    gid = RD["grain_id"].astype(np.int64)
    big = np.zeros(int(max(gid.max(initial=0), pg.max(initial=0))) + 1, bool)
    big[gid] = RD["grain_area_um2"] >= p.min_parent_um2
    pg = np.where(big[pg], pg, 0)
    from .ops_ebsd import map_phase_names  # noqa: PLC0415

    h = ctx.use(src)
    dmg = damaged_points(M, R, pg, p) if p.only_damaged else None
    r = repair_band(ctx.backend, h, M, pg, gid, RD["grain_mean_quat"], map_phase_names(ctx.project, p.map_id), p,
                    damaged=dmg, p2c_quat=_recon_or(ctx, rs))
    bi, done, how = r["idx"], r["done"], r["how"]
    progress.report("new map", 0.85)
    new = ctx.backend.replace_points(h, bi[done], r["quat"][done], r["phase_name"][done], FLAG_REPAIRED)
    ctx.remember(new)
    data = ctx.backend.get_ebsd(new)
    ctx.params.update(source=src, recon=rs.id, method=METHOD)
    n = lambda k: int((done & (how == k)).sum())    # noqa: E731
    rep = {"operation": "scratch_repair", "experimental": True, "method": METHOD, "n_band": int(bi.size),
           "n_repaired": int(done.sum()), "n_lath": n(1), "n_lath_any": n(5), "n_kept_neighbour": n(6), "n_normal": n(2),
           "only_damaged": p.only_damaged, "n_damaged": int(dmg[bi].sum()) if dmg is not None else int(bi.size),
           "n_kept_measured": int((~dmg[bi]).sum()) if dmg is not None else 0, "n_closest_variant": n(3),
           "n_beta": n(4), "n_unrepaired": int((~done & (dmg[bi] if dmg is not None else True)).sum()),
           "n_band_not_indexed_before": int((M["phase"][bi] == 0).sum()),
           "n_parent_grains": int(np.unique(r["pid"][done]).size), "n_lath_directions": r["n_lath_dirs"],
           "n_parent_boundaries_joined": r["n_matched"], "edge_runs": r["n_edge_runs"],
           "width_um": p.width_um, "length_um": sc.length(p.polyline), "recon": rs.id,
           "exclude_from_statistics": p.exclude_from_statistics}
    rep["summary"] = ((f"EXPERIMENTAL: {rep['n_kept_measured']:,} of {rep['n_band']:,} band points kept as measured "
                       f"(they fit their parent grain); " if p.only_damaged else "EXPERIMENTAL: ")
                      + f"{rep['n_repaired']:,} of {rep['n_band']:,} band points repaired from "
                      f"{rep['n_parent_grains']} parent grains: {rep['n_lath']:,} α along the laths of their own "
                      f"variant, {rep['n_lath_any']:,} along a lath direction of the filled parent, "
                      + (f"{rep['n_kept_neighbour']:,} continuing a kept neighbour, " if rep["n_kept_neighbour"]
                         else "")
                      + f"{rep['n_normal'] + rep['n_closest_variant']:,} α along the band normal"
                      + (f" ({rep['n_closest_variant']:,} as the closest variant of the filled parent)"
                         if rep["n_closest_variant"] else "")
                      + (f", {rep['n_beta']:,} retained β" if rep["n_beta"] else "")
                      + (f"; {rep['n_unrepaired']:,} left as they were (no parent grain or source within "
                         f"{p.search_um:g} µm)" if rep["n_unrepaired"] else "") + ".")
    ctx.metrics.update(n_repaired=float(rep["n_repaired"]), n_band=float(rep["n_band"]))
    ctx.output("ebsd", "npz", data)
    ctx.output("report", "json", rep)
    ctx.output("original", "npz", {"idx": bi, "quat": M["quat"][bi], "phase": M["phase"][bi], "repaired": done})
    ctx.output("repaired", "npz", {"idx": bi[done], "quat": r["quat"][done],
                                   "phase_name": r["phase_name"][done].astype("U16")})


def _recon_or(ctx: OpContext, rs) -> list[float] | None:
    """The OR the reconstruction used (fix 6.8.8 item 3): its refined OR quaternion, or None = ideal Burgers."""
    import json  # noqa: PLC0415

    try:
        sm = json.loads((ctx.project.root / rs.outputs["summary"].path).read_text(encoding="utf-8"))
    except (KeyError, OSError, ValueError):
        return None
    q = sm.get("or_quat")
    # flattened: reconstructions recorded by MATLAB before fix 6.8.8 stored it as [[a, b, c, d]]
    return [float(v) for v in np.asarray(q, float).ravel()] if sm.get("or_used") == "refined" and q else None


def _exists(ctx: OpContext, step_id: str | None) -> bool:
    return bool(step_id) and any(s.id == step_id for s in ctx.project.recipe().steps)


def _recorded(ctx: OpContext) -> dict | None:
    """The repaired points recorded by this step (its 'repaired' output), if it ran before."""
    try:
        s = ctx.project.recipe().step(ctx.step.id)
        with np.load(ctx.project.root / s.outputs["repaired"].path, allow_pickle=False) as z:
            return {k: z[k] for k in z.files}
    except (KeyError, OSError, ValueError):
        return None


def is_repaired(project, map_id: str) -> bool:
    """The current map of map_id went through a scratch repair (export names, fix 6.8.4 item 7)."""
    from .recipe import MAP_CHAIN_OPS  # noqa: PLC0415

    steps = project.recipe().steps
    chain = [s for s in steps if not s.stale and s.op in MAP_CHAIN_OPS and s.params.get("map_id") == map_id]
    # the chain since the newest load: a 'Load again' starts again from the file
    loads = [k for k, s in enumerate(chain) if s.op == "ebsd.load"]
    return any(s.op == "ebsd.scratch_repair" for s in chain[(loads[-1] if loads else 0):])


def repaired_excluded(project, map_id: str) -> np.ndarray | None:
    """Mask (file order) of repaired points to leave out of statistics: from the current map, when one of its scratch
    repairs asked for it (exclude_from_statistics); else None."""
    from .recipe import current_map_step  # noqa: PLC0415

    s = current_map_step(project.recipe().steps, map_id)
    if s is None:
        return None
    reps = [t for t in project.recipe().steps if t.op == "ebsd.scratch_repair" and not t.stale
            and t.params.get("map_id") == map_id and t.params.get("exclude_from_statistics")]
    if not reps:
        return None
    with np.load(project.root / s.outputs["ebsd"].path, allow_pickle=False) as z:
        return z["prop_repaired"].astype(bool) if "prop_repaired" in z.files else None
