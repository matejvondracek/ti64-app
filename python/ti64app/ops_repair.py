"""EXPERIMENTAL scratch repair (fix 6.8.3 item 13, report 1417): op ebsd.scratch_repair.

A map step like a cleanup operation: it works on the CURRENT map of the map id and its newest prior-beta
reconstruction, and produces a new current map in which only the points of the band along the drawn scratch are
replaced (scratch.py: parent grain extended across the band from both sides, nearest wins; then the retained beta
of the parent or the Burgers variant of the parent that best matches the alpha neighbours outside the band). The input
map is never changed: the band's original points are kept in the step's 'original' output, Undo removes the step,
and later steps (grains, a new reconstruction) use the repaired map. Repaired points carry cleanup flag
FLAG_REPAIRED and prop 'repaired' = 1 (legend entry and count on the map; 'exclude_from_statistics' leaves them out
of texture / elastic results). pymtex only until the user approves the method (then MATLAB, CLAUDE.md).
"""
from __future__ import annotations

import numpy as np
from pydantic import BaseModel, Field, field_validator

from . import progress
from . import scratch as sc
from .ops_ebsd import resolve_source, step_npz
from .service import OpContext, latest_step, op

FLAG_REPAIRED = 7          # cleanup flag (after the FLAG_* codes of pymtex_backend.py)


class ScratchRepairParams(BaseModel):
    map_id: str
    polyline: list[tuple[float, float]]             # the scratch, map coordinates (um), >= 2 points
    width_um: float = Field(..., gt=0, le=100)
    search_um: float = Field(5.0, gt=0, le=100)      # how far beyond the band edge parents / neighbours are taken
    k_neighbours: int = Field(6, ge=1, le=30)
    # only parent grains at least this large fill the band: the reconstruction breaks the damaged fringe next to a
    # scratch into many small wrong parent grains, which would otherwise be extended across it
    min_parent_um2: float = Field(50.0, ge=0)
    exclude_from_statistics: bool = False           # leave repaired points out of texture / elastic results
    source: str | None = None                       # filled in: the map step repaired
    recon: str | None = None                        # filled in: the reconstruction used
    experimental: bool = True                       # label (recipe, History)

    @field_validator("polyline")
    @classmethod
    def _two(cls, v):
        if len(v) < 2:
            raise ValueError("the scratch line needs at least 2 points")
        return v


def preview(project, map_id: str, polyline, width_um: float) -> dict:
    """Points of the band on the current map (no backend, nothing recorded): count and how many are not indexed."""
    from .recipe import current_map_step  # noqa: PLC0415

    s = current_map_step(project.recipe().steps, map_id)
    if s is None:
        raise KeyError(f"map {map_id!r} is not loaded yet")
    with np.load(project.root / s.outputs["ebsd"].path, allow_pickle=False) as z:
        m = sc.band_mask(z["x"], z["y"], polyline, width_um)
        ni = int((m & (z["phase"] == 0)).sum())
    return {"n_band": int(m.sum()), "n_not_indexed": ni, "source": s.id}


@op("ebsd.scratch_repair", ScratchRepairParams, uses_backend=True)
def _scratch_repair(ctx: OpContext) -> None:
    """EXPERIMENTAL. Repairs the points along a drawn scratch (polyline + width, um) from both sides: each band point
    gets the prior-beta grain of the nearest point outside the band (newest reconstruction of this map), then the
    retained beta of that grain or the Burgers variant of its parent orientation that best matches the alpha
    neighbours outside the band in the same parent grain. Produces a new current map; the input map stays as it is.
    Reconstruct again afterwards to see the effect on the prior-beta map. pymtex only for now."""
    from .phases import ALPHA, BETA  # noqa: PLC0415

    p = ScratchRepairParams.model_validate(ctx.params)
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
    progress.report("band and parent grains", 0.15)
    M = step_npz(ctx, src, "ebsd")
    R = step_npz(ctx, rs.id, "ebsd")
    RD = step_npz(ctx, rs.id, "recon")
    x, y, phase, quat = M["x"], M["y"], M["phase"], M["quat"]
    if R["x"].size != x.size:
        raise ValueError(f"the reconstruction {rs.id} was made on a map with a different number of points; "
                         "reconstruct this map again first")
    pg = R["prop_parent_grain"].astype(np.int64)
    gid = RD["grain_id"].astype(np.int64)
    big = np.zeros(int(max(gid.max(initial=0), pg.max(initial=0))) + 1, bool)
    big[gid] = RD["grain_area_um2"] >= p.min_parent_um2
    pg = np.where(big[pg], pg, 0)
    dist = sc.seg_distance(x, y, p.polyline)
    band = dist <= p.width_um / 2
    bi = np.flatnonzero(band)
    if bi.size == 0:
        raise ValueError("the band contains no points of the map: draw the line over the scratch")
    pid, _d = sc.assign_parents(x, y, band, pg, dist, p.width_um, p.search_um)
    progress.report("neighbours outside the band", 0.35)
    from .ops_ebsd import map_phase_names  # noqa: PLC0415

    pnames = map_phase_names(ctx.project, p.map_id)
    is_beta = np.isin(phase, [k for k, v in pnames.items() if v == BETA])
    indexed = phase > 0
    nb, w = sc.neighbours(x, y, band, pid, pg, indexed, dist, p.width_um, p.search_um, p.k_neighbours)
    has = (nb >= 0)
    wb = np.where(has, w, 0) * np.where(has, is_beta[np.maximum(nb, 0)], 0)
    beta_side = (wb.sum(1) > 0.5 * w.sum(1)) & (w.sum(1) > 0)
    # parent orientation = the parent grain's mean (reconstruction grain table)
    gq = RD["grain_mean_quat"].reshape(-1, 4)

    lut = np.full(int(max(gid.max(initial=0), pid.max(initial=0))) + 1, -1, np.int64)
    lut[gid] = np.arange(gid.size)
    row = np.where(pid > 0, lut[np.minimum(pid, lut.size - 1)], -1)
    ok = (row >= 0) & (w.sum(1) > 0)
    parent_q = np.full((bi.size, 4), np.nan)
    parent_q[ok] = gq[row[ok]]
    progress.report("Burgers variants", 0.55)
    h = ctx.use(src)
    alpha_rows = np.flatnonzero(ok & ~beta_side)
    new_q = np.full((bi.size, 4), np.nan)
    fit = np.full(bi.size, np.nan)
    if alpha_rows.size:
        nq = np.where(has[alpha_rows, :, None], quat[np.maximum(nb[alpha_rows], 0)], np.nan)
        nq[is_beta[np.maximum(nb[alpha_rows], 0)]] = np.nan                    # alpha neighbours only
        q_, f_ = ctx.backend.burgers_pick(h, parent_q[alpha_rows], nq, w[alpha_rows])
        new_q[alpha_rows], fit[alpha_rows] = q_, f_
    beta_rows = np.flatnonzero(ok & beta_side)
    new_q[beta_rows] = parent_q[beta_rows]
    done = ~np.isnan(new_q).any(1)
    ph_names = np.where(beta_side, BETA, ALPHA)
    progress.report("new map", 0.8)
    new = ctx.backend.replace_points(h, bi[done], new_q[done], ph_names[done], FLAG_REPAIRED)
    ctx.remember(new)
    data = ctx.backend.get_ebsd(new)
    ctx.params.update(source=src, recon=rs.id)
    rep = {"operation": "scratch_repair", "experimental": True, "n_band": int(bi.size),
           "n_repaired": int(done.sum()), "n_repaired_alpha": int((done & ~beta_side).sum()),
           "n_repaired_beta": int((done & beta_side).sum()), "n_unrepaired": int((~done).sum()),
           "n_band_not_indexed_before": int((~indexed[bi]).sum()),
           "n_parent_grains": int(np.unique(pid[done]).size),
           "variant_misfit_deg_median": float(np.nanmedian(fit)) if np.isfinite(fit).any() else None,
           "variant_misfit_deg_p90": float(np.nanpercentile(fit, 90)) if np.isfinite(fit).any() else None,
           "width_um": p.width_um, "length_um": float(np.hypot(*np.diff(np.asarray(p.polyline, float), axis=0).T).sum()),
           "recon": rs.id, "exclude_from_statistics": p.exclude_from_statistics}
    rep["summary"] = (f"EXPERIMENTAL: {rep['n_repaired']:,} of {rep['n_band']:,} band points repaired "
                      f"({rep['n_repaired_alpha']:,} α as Burgers variants of {rep['n_parent_grains']} parent grains, "
                      f"{rep['n_repaired_beta']:,} retained β)"
                      + (f"; {rep['n_unrepaired']:,} left as they were (no parent grain within "
                         f"{p.search_um:g} µm)" if rep["n_unrepaired"] else "")
                      + (f"; variant misfit median {rep['variant_misfit_deg_median']:.1f}°"
                         if rep["variant_misfit_deg_median"] is not None else "")
                      + ". Reconstruct again to update the prior-β map.")
    ctx.metrics.update(n_repaired=float(rep["n_repaired"]), n_band=float(rep["n_band"]))
    ctx.output("ebsd", "npz", data)
    ctx.output("report", "json", rep)
    ctx.output("original", "npz", {"idx": bi, "quat": quat[bi], "phase": phase[bi], "repaired": done})
    ctx.output("repaired", "npz", {"idx": bi[done], "quat": new_q[done], "phase_name": ph_names[done].astype("U16")})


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
