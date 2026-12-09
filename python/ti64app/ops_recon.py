"""Prior-beta reconstruction operations of the service layer (phase 3).

recon.run     reconstruct one map (EBSD_part2.m port, both backends), parent map + parent grains +
              Ti variant / packet IDs + variant-selection and grain-shape statistics
recon.figure  the EBSD_part2.m figures, drawn by the backend that computed the reconstruction
recon.sweep   reconstruction-parameter sweep: numbers + thumbnails per setting

Input by default = the LOADED map (newest ebsd.load) with EBSD_part2's own noise cleanup (D12).
"""
from __future__ import annotations

import itertools
import time
from typing import Any, Literal

import numpy as np
from pydantic import BaseModel, Field

from .backends.base import (ChartSpec, OR_MISFIT_KEYS, RECON_FILLED, RECON_NOT_INDEXED, RECON_STATE_NAMES, RECON_TRANSFORMED,
                            ReconData, ReconParams, RenderSpec)
from .modules.recon_analysis import grain_mean_parent, grain_shape, ti_variants, variant_stats
from .ops_ebsd import _ipf_vector, direction_label, resolve_source, step_npz
from .service import OpContext, op
from .settings import IpfKeySetting

RECON_SOURCES = ("ebsd.clean", "ebsd.cleanup", "ebsd.load", "ebsd.scratch_repair")   # = MAP_SOURCES: the current map of the map id
BETA, ALPHA = "Ti (beta)", "Ti (alpha)"


def _json(v: Any) -> Any:
    """numpy -> plain Python for JSON outputs."""
    if isinstance(v, dict):
        return {k: _json(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json(x) for x in v]
    if isinstance(v, np.ndarray):
        return _json(v.tolist())
    if isinstance(v, np.generic):
        v = v.item()
    if isinstance(v, float) and not np.isfinite(v):
        return None
    return v


# ---- OR check (fix 6.8.8 items 1-4): the user decides between Burgers and the refined OR --------------------------
OR_WARN_DEG = 5.0          # a refined OR farther than this from Burgers: warning, Burgers recommended
# the parameters of the alpha grains the OR is refined on (noise cleanup + calcGrains of the reconstruction)
OR_GRAIN_KEYS = ("cleanAngle", "noiseMaxIndexed", "noiseMaxVoid", "segAngle", "smoothIter")


class OrCheckParams(BaseModel):
    map_id: str
    source: str | None = None                 # map step (default: the current map of the map id)
    params: ReconParams = Field(default_factory=ReconParams)    # only OR_GRAIN_KEYS + betaLattice are used


def _cubic_equivalents() -> np.ndarray:
    """The 48 symmetric equivalents of a cubic vector as (48, 3, 3) signed permutation matrices."""
    mats = []
    for perm in itertools.permutations(range(3)):
        for signs in itertools.product((1, -1), repeat=3):
            m = np.zeros((3, 3))
            for r, (c, s) in enumerate(zip(perm, signs)):
                m[r, c] = s
            mats.append(m)
    return np.asarray(mats)


def _nearest_cubic(v, target) -> tuple[list[float], float]:
    """The cubic equivalent of v closest to `target` (both cartesian = hkl / uvw in a cubic frame): indices scaled so
    that the largest is 1, and the angle (deg) between them."""
    v = np.asarray(v, float)
    v = v / np.linalg.norm(v)
    t = np.asarray(target, float)
    t = t / np.linalg.norm(t)
    eq = _cubic_equivalents() @ v
    k = int(np.argmax(eq @ t))
    e = eq[k]
    ang = float(np.degrees(np.arccos(np.clip(e @ t, -1, 1))))
    return (e / np.abs(e).max()).round(3).tolist(), ang


def or_description(chk: dict) -> dict:
    """The refined OR as parallel planes / directions: the beta plane parallel to (0001) alpha next to Burgers'
    (110), the beta direction parallel to [2-1-10] alpha next to Burgers' [-11-1], and how far each is from them."""
    hkl, a_pl = _nearest_cubic(chk["refined"]["plane_parent_xyz"], (1, 1, 0))
    uvw, a_di = _nearest_cubic(chk["refined"]["dir_parent_xyz"], (-1, 1, -1))

    def f(v):
        return " ".join(f"{x:.2f}" for x in v)
    return {"plane_hkl": hkl, "plane_dev_deg": round(a_pl, 3), "dir_uvw": uvw, "dir_dev_deg": round(a_di, 3),
            "text": f"(0001)α ∥ ({f(hkl)})β — {a_pl:.2f}° from Burgers (110)β; "
                    f"[2-1-10]α ∥ [{f(uvw)}]β — {a_di:.2f}° from Burgers [-1 1 -1]β"}


def or_check_failure(res: dict) -> str:
    """'' or why the OR refinement failed (fix 6.8.9 item 2): the refined OR must fit the alpha/alpha boundaries
    better than Burgers (lower median misfit to the nearest predicted alpha/alpha misorientation) and stay within
    OR_WARN_DEG of Burgers (a refined OR of alpha/beta Ti-6Al-4V is normally within 1-2 deg; JU02 ~1 deg). Checks
    recorded before the misfit numbers existed only have the angle."""
    dev = float(res.get("dev_deg", float("nan")))
    mb, mr = res.get("misfit_median_burgers_deg"), res.get("misfit_median_refined_deg")
    if mb is not None and mr is not None and not mr < mb:
        return (f"the refined OR does not fit the α/α boundaries better than Burgers (median misfit {mr:.2f}° vs "
                f"{mb:.2f}° for Burgers)")
    if mb is not None and dev > OR_WARN_DEG:
        return f"the refined OR is {dev:.2f}° from Burgers (more than {OR_WARN_DEG:g}°)"
    return ""


@op("recon.or_check", OrCheckParams, uses_backend=True)
def _or_check(ctx: OpContext) -> None:
    """Check OR refinement: refines the parent-to-child OR on the current map with the reconstruction's noise
    cleanup and alpha-grain settings (the refinement the reconstruction used before, now only on request) and
    reports its deviation from Burgers, the refined OR (parallel planes / directions + quaternion) and the number of
    grain pairs it was fitted on. The reconstruction keeps using Burgers until the user chooses the refined OR."""
    from . import progress  # noqa: PLC0415

    _beta_lattice(ctx)
    p = OrCheckParams.model_validate(ctx.params)
    src = resolve_source(ctx, p.map_id, p.source, RECON_SOURCES)
    progress.report("noise cleanup, α grains and OR refinement", 0.2)
    t0 = time.perf_counter()
    res = ctx.backend.check_or(ctx.use(src), p.params)
    dev = float(res["dev_deg"])
    fail = or_check_failure(res)
    rep = {"backend": ctx.backend.name, "map_id": p.map_id, "source": src, "dev_deg": dev,
           "refined_quat": res["refined_quat"], "burgers_quat": res["burgers_quat"],
           "n_pairs_c2c": int(res["n_pairs_c2c"]), "n_pairs_p2c": int(res["n_pairs_p2c"]),
           "refined_or": or_description(res), "grain_params": {k: getattr(p.params, k) for k in OR_GRAIN_KEYS},
           "betaLattice": p.params.betaLattice, "warn_deg": OR_WARN_DEG,
           **{k: res[k] for k in OR_MISFIT_KEYS if k in res},
           "failed": bool(fail), "fail_reason": fail,
           "recommended": "burgers" if fail or dev > OR_WARN_DEG else "refined",
           "warning": ("OR refinement failed – Burgers kept" if fail else
                       f"{dev:.2f}°: OR refinement not recommended" if dev > OR_WARN_DEG else "")}
    ctx.params.update(source=src)
    ctx.metrics.update(or_check_s=round(time.perf_counter() - t0, 2), dev_deg=round(dev, 3))
    ctx.output("or_check", "json", _json(rep))


def or_check_report(project, step) -> dict | None:
    try:
        import json  # noqa: PLC0415

        return json.loads((project.root / step.outputs["or_check"].path).read_text(encoding="utf-8"))
    except (KeyError, OSError, ValueError):
        return None


def or_check_status(project, map_id: str, params: ReconParams | dict | None = None, src: str | None = None,
                    step_id: str | None = None) -> dict:
    """State of the map's OR check (fix 6.8.8 item 3): {state: 'none' | 'current' | 'outdated', why, step, report}.
    Outdated when the check is stale, when the map changed after it (a cleanup, a scratch repair, a new load) or
    when the alpha-grain settings differ from `params` (the reconstruction section's values). An outdated check
    is not used: the reconstruction falls back to Burgers until the check is run again."""
    from .recipe import current_map_step  # noqa: PLC0415

    steps = project.recipe().steps
    cands = [s for s in steps if s.op == "recon.or_check" and s.params.get("map_id") == map_id
             and (step_id is None or s.id == step_id)]
    if not cands:
        return {"state": "none", "why": "no check yet", "step": None, "report": None}
    chk = cands[-1]
    rep = or_check_report(project, chk)
    out = {"state": "current", "why": "", "step": chk, "report": rep}
    cur = src or (getattr(current_map_step(steps, map_id), "id", None))
    gp = chk.params.get("params") or {}
    if rep is None:
        out.update(state="outdated", why="its result is missing")
    elif chk.stale:
        out.update(state="outdated", why="it is stale (an earlier step was replaced)")
    elif cur is not None and chk.params.get("source") != cur:
        out.update(state="outdated", why="the map changed after it (cleanup, repair or a new load)")
    elif params is not None:
        given = params.model_dump() if isinstance(params, BaseModel) else dict(params)
        dflt = ReconParams().model_dump()
        diff = [k for k in OR_GRAIN_KEYS
                if float(given.get(k, dflt[k])) != float(gp.get(k, dflt[k]))]
        if diff:
            out.update(state="outdated", why="the grain settings changed (" + ", ".join(diff) + ")")
    return out


def resolve_or(ctx: OpContext, map_id: str, src: str, base_key: str = "params") -> str:
    """Fill the OR of a reconstruction from the user's choice (fix 6.8.8 items 2-3) in ctx.params[base_key]:
    orChoice 'refined' takes the refined OR (orQuat) of the map's current OR check (or of the check it names in
    orCheck); an outdated or missing check falls back to Burgers with a notice. 'burgers' and 'legacy' are left as
    they are. Returns a plain-language note of the OR used (summary)."""
    from .service import NOTICES  # noqa: PLC0415

    rp = ctx.params.setdefault(base_key, {})
    rpm = ReconParams.model_validate(rp)
    if rpm.orChoice == "legacy":
        return (f"orMode {rpm.orMode}, refined OR used only if <= {rpm.orMaxDev:g}° from Burgers"
                if rpm.orMode == "limit" else f"orMode {rpm.orMode}") + " (recorded before the explicit OR choice)"
    if rpm.orChoice == "burgers":
        rp.update(orChoice="burgers", orQuat=None, orCheck=None, orCheckDev=None)
        return "ideal Burgers OR (the user's choice)"
    if rpm.orQuat and not rpm.orCheck:
        return f"refined OR given as a quaternion ({rpm.orCheckDev or float('nan'):.2f}° from Burgers)"
    st = or_check_status(ctx.project, map_id, rpm, src, rpm.orCheck)
    if st["state"] != "current" and rpm.orCheck:            # the named check is gone / old: the map's newest one
        st2 = or_check_status(ctx.project, map_id, rpm, src)
        st = st2 if st2["state"] == "current" else st
    if st["state"] == "current" and st["report"].get("failed"):
        NOTICES.append(f"OR refinement failed – Burgers kept: {st['report'].get('fail_reason')}.")
        rp.update(orChoice="burgers", orQuat=None, orCheck=None, orCheckDev=None)
        return f"ideal Burgers OR (the OR check {st['step'].id} failed: Burgers kept)"
    if st["state"] == "current":
        rep = st["report"]
        rp.update(orChoice="refined", orQuat=[float(v) for v in rep["refined_quat"]], orCheck=st["step"].id,
                  orCheckDev=float(rep["dev_deg"]))
        return (f"refined OR of the OR check {st['step'].id} ({rep['dev_deg']:.2f}° from Burgers, the user's "
                "choice" + (", NOT recommended (> 5°)" if rep["dev_deg"] > OR_WARN_DEG else "") + ")")
    why = st["why"] if st["state"] == "outdated" else "there is no OR check of this map"
    NOTICES.append(f"Refined OR not used: {why}. The reconstruction used ideal Burgers; run 'Check OR refinement' "
                   "again (section 'Prior-β reconstruction') and choose the refined OR to use it.")
    rp.update(orChoice="burgers", orQuat=None, orCheck=None, orCheckDev=None)
    return f"ideal Burgers OR (refined OR chosen, but {why})"


# ---- recon.run ----------------------------------------------------------------------------------
class ReconRunParams(BaseModel):
    map_id: str
    source: str | None = None                 # load (default: newest ebsd.load of the map) or cleanup step
    params: ReconParams = Field(default_factory=ReconParams)
    min_px: int = 1                           # grain statistics: minimum pixels per grain (ISO 13067)
    variant_min_share: float = 0.01           # a variant counts as present in a grain above this share
    write_log: bool = True                    # append the EBSD_part2 run-log line to <project>/reconstruction_log.txt


SUMMARY_KEYS = ("or_dev_deg", "or_used", "or_quat", "n_noise_px", "n_child_grains", "n_grains_min_ecd", "n_grains_all",
                "rec_frac", "mean_fit_deg", "bad_fit_frac", "ecd_aw_um", "bridged_pct", "split_pct",
                "fit_quantiles", "mis_share", "sweep", "beta_added", "reconsider", "reconsider_grains", "reconsider_px",
                "reconsider_lost_grains", "reconsider_child_grains_before", "reconsider_child_grains_after",
                "min_parent_ecd_um", "min_parent_host", "small_merged_grains", "small_merged_area_um2",
                "min_parent_px", "min_child_ecd_um", "min_child_px", "min_child_host", "child_merged_grains",
                "child_merged_area_um2", "child_left_small", "child_left_large")


def stats_grain_ids(pmap: dict) -> np.ndarray:
    """Parent grain id per pixel for grain statistics: filled noise pixels (RECON_FILLED) count for none, so
    calipers, intercepts and textures are those of the reconstruction itself (fix 6.8.2 item 11)."""
    pg = np.asarray(pmap["prop_parent_grain"]).astype(np.int64)
    st = pmap.get("prop_recon_state") if hasattr(pmap, "get") else None
    if st is None:
        try:
            st = pmap["prop_recon_state"]
        except KeyError:
            return pg
    return np.where(np.asarray(st).astype(int) == RECON_FILLED, 0, pg)


def state_summary(st: np.ndarray) -> dict:
    """Pixel counts per reconstruction state and the untransformed-alpha share of the indexed pixels."""
    st = np.asarray(st).astype(int)
    counts = {n: int((st == c).sum()) for c, n in enumerate(RECON_STATE_NAMES)}
    indexed = int((st != RECON_NOT_INDEXED).sum())
    return {"state_counts": counts, "indexed_px": indexed,
            "untransformed_pct": round(100.0 * counts["untransformed_alpha"] / max(indexed, 1), 3),
            "filled_noise_pct": round(100.0 * counts["filled_noise"] / max(indexed, 1), 3)}


def _beta_lattice(ctx: OpContext, base_key: str = "params") -> None:
    """Fill ReconParams.betaLattice from Settings (Settings > Phases) when the request does not give it, and record
    it in the step, so replay uses the same lattice (fix 6.7.1 item 1)."""
    from .settings import load_settings  # noqa: PLC0415

    rp = ctx.params.setdefault(base_key, {"sweep": []} if base_key == "base" else {})
    if isinstance(rp, dict) and "betaLattice" not in rp:
        rp["betaLattice"] = float(load_settings().phases.beta_lattice_a)


@op("recon.run", ReconRunParams, uses_backend=True)
def _recon_run(ctx: OpContext) -> None:
    """Prior-beta reconstruction (EBSD_part2.m: noise cleanup, alpha grains 1.5° + smoothing, Burgers OR
    with refinement and the visible 1° rule, variant graph, vote, merge, inclusions, merge sweep).
    Outputs: parent map, parent grains + boundaries, Ti variant / packet IDs (12 ideal Burgers variants),
    variant-selection statistics, prior-beta grain size and caliper along / across the build direction."""
    _beta_lattice(ctx)
    p = ReconRunParams.model_validate(ctx.params)
    sheet = ctx.project.sample(p.map_id)
    src = resolve_source(ctx, p.map_id, p.source, RECON_SOURCES)
    rebuilding = ctx.out_dir.parent != ctx.project.outputs_dir       # materialize(): no second log line
    or_note = resolve_or(ctx, p.map_id, src) if not rebuilding else ""
    p = ReconRunParams.model_validate(ctx.params)
    log = str(ctx.project.root / "reconstruction_log.txt") if p.write_log and not rebuilding else ""
    t0 = time.perf_counter()
    rh, res = ctx.backend.reconstruct(ctx.use(src), p.params, log)
    t1 = time.perf_counter()
    ctx.remember(rh)
    pmap = ctx.backend.get_ebsd(rh)
    rd = ctx.backend.get_recon(rh)
    child = step_npz(ctx, src, "ebsd")

    st = pmap.props["recon_state"].astype(np.int8)
    pg_all = pmap.props["parent_grain"].astype(np.int64)
    pg = np.where(st == RECON_FILLED, 0, pg_all)                 # statistics without the filled noise (fix 6.8.2)
    fit = pmap.props["recon_fit"].astype(float)
    # variant / packet maps: filled noise pixels get the variant of their own measured orientation in their grain
    cq = np.where(((st == RECON_TRANSFORMED) | (st == RECON_FILLED))[:, None], child["quat"], np.nan)
    var = ti_variants(cq, grain_mean_parent(pg_all, rd.grain))
    vs = {k: np.where(st == RECON_FILLED, 0, v) if k in ("variant", "packet") else v for k, v in var.items()}
    vstats = variant_stats(pg, vs["variant"], vs["packet"], fit, p.variant_min_share)
    bd = sheet.build_direction.unit_vector if sheet.build_direction else None     # None: shape vs BD skipped
    shape = grain_shape(pmap.x, pmap.y, pg, rd.grain, bd, pmap.step_um, p.min_px, p.params.histMinECD)
    ok_t = (st == RECON_TRANSFORMED)
    var = {k: (np.where(ok_t | (st == RECON_FILLED), v, np.nan) if k in ("c_dev_deg", "a_dev_deg") else v)
           for k, v in var.items()}
    ok = ~np.isnan(var["c_dev_deg"]) & ok_t
    summary = {k: res[k] for k in SUMMARY_KEYS if k in res}
    summary.update(
        backend=ctx.backend.name, map_id=p.map_id, input_state=sheet.input_state, source=src,
        or_rule=or_note or (f"orChoice {p.params.orChoice}"),
        or_choice=p.params.orChoice, or_check=p.params.orCheck, or_check_dev_deg=p.params.orCheckDev,
        sweep_configs=[list(c) for c in p.params.sweep],
        sweep_columns=["grains >= histMinECD", "ECD area-weighted (um)", "bridged steps (%)", "split noise (%)"],
        **state_summary(st),
        variants={"numbering": "12 ideal Burgers variants: packet = {110}beta || (0001)alpha (1..6), "
                               "variant = 2 (packet - 1) + j",
                  "c_dev_deg_p50_p90": np.percentile(var["c_dev_deg"][ok], [50, 90]).tolist() if ok.any() else None,
                  "a_dev_deg_p50_p90": np.percentile(var["a_dev_deg"][ok], [50, 90]).tolist() if ok.any() else None,
                  **{k: v for k, v in vstats.items() if k != "grains"}},
        grain_shape=shape["summary"],
        needs=[] if bd is not None else ["build direction"])
    ctx.params.update(source=src)
    ctx.metrics.update(recon_s=round(t1 - t0, 2), n_parent_grains=int(len(rd.grain["id"])),
                       rec_frac=round(float(res["rec_frac"]), 4))
    ctx.output("ebsd", "npz", pmap)
    ctx.output("recon", "npz", rd.to_arrays())
    ctx.output("variants", "npz", {k: v for k, v in var.items()})
    ctx.output("grain_table", "npz", shape["table"])
    ctx.output("variant_grains", "json", _json(vstats["grains"]))
    ctx.output("summary", "json", _json(summary))


# ---- recon.figure -------------------------------------------------------------------------------
RECON_FIGURES = ("parent_ipf", "alpha_parent_gb", "fit", "variant", "packet", "mis_map", "parent_key",
                 "mis_hist", "fit_hist", "ecd_hist", "n_variants_hist")


class ReconFigureParams(BaseModel):
    map_id: str
    kind: Literal["parent_ipf", "alpha_parent_gb", "fit", "variant", "packet", "mis_map", "parent_key",
                  "mis_hist", "fit_hist", "ecd_hist", "n_variants_hist"]
    recon: str | None = None                  # recon.run step (default: newest of the map)
    key: str | None = None                    # IPF key override (default: Settings per phase)
    direction: Literal["X", "Y", "Z", "build", "custom"] | None = None
    custom_vector: tuple[float, float, float] | None = None
    clim: tuple[float, float] | None = None
    width_cm: float | None = None             # default: Settings
    dpi: int | None = None
    untransformed: str | None = None          # grey | black | white | transparent | alpha_ipf (None = Settings)
    filled_noise: bool | None = None          # removed noise filled from its grain (None = Settings)


def _ipf_choice(p, sheet, style, phase):
    s = style.ipf.get(phase) or IpfKeySetting()
    key = p.key or s.key
    d = p.direction or s.direction
    return key, d, _ipf_vector(sheet, d, p.custom_vector or s.custom_vector)


def _segs(b: dict, m: np.ndarray) -> dict:
    return {k: b[k][m] for k in ("x1", "y1", "x2", "y2")}


def discrete_hsv(n: int) -> np.ndarray:
    """MATLAB hsv(n): hue k/n, full saturation and value (EBSD_part2 variant map), same in both backends."""
    import colorsys  # noqa: PLC0415

    return np.array([colorsys.hsv_to_rgb(k / n, 1.0, 1.0) for k in range(n)])


def _turbo(v: np.ndarray, lo: float, hi: float) -> np.ndarray:
    from matplotlib import colormaps  # noqa: PLC0415

    return colormaps["turbo"](np.clip((v - lo) / (hi - lo), 0, 1))[:, :3]


def recon_figure(ctx: OpContext, p: ReconFigureParams, rstep_id: str, out_png) -> dict:
    """Draw one reconstruction figure with ctx.backend; returns the figure meta."""
    from .settings import load_settings  # noqa: PLC0415

    sheet = ctx.project.sample(p.map_id)
    style = load_settings().figure
    rstep = ctx.project.recipe().step(rstep_id)
    if rstep.backend != ctx.backend.name:
        raise ValueError(f"reconstruction {rstep_id} was computed by {rstep.backend}; a figure always comes "
                         f"from the engine that computed it: use backend={rstep.backend!r} or reconstruct again")
    rp = ReconParams(**rstep.params["params"])
    pmap = step_npz(ctx, rstep_id, "ebsd")
    rd = ReconData.from_arrays(step_npz(ctx, rstep_id, "recon"))
    summary = ctx.project.root / rstep.outputs["summary"].path
    rh = ctx.use(rstep_id)
    width, dpi = p.width_cm or style.width_cm, p.dpi or style.dpi
    lw = style.boundary_line_width
    meta: dict[str, Any] = {"kind": p.kind, "map_id": p.map_id, "recon": rstep_id, "backend": ctx.backend.name}
    b = rd.boundary
    inner = (b["grain1"] > 0) & (b["grain2"] > 0)
    spec = RenderSpec(width_cm=width, dpi=dpi, scale_bar=style.scale_bar, seg_width=lw)
    pg = pmap["prop_parent_grain"].astype(np.int64)
    n = pg.size

    def chart(c: ChartSpec):
        c.width_cm, c.dpi = width, dpi
        ctx.backend.render_chart(c, out_png)
        return meta

    if p.kind == "parent_ipf":
        key, d, vec = _ipf_choice(p, sheet, style, BETA)
        gcol = ctx.backend.ipf_colors_quat(rh, BETA, rd.grain["mean_quat"], key, vec)
        lut = np.full(max(int(pg.max(initial=0)), int(rd.grain["id"].max(initial=0))) + 1, -1)
        lut[rd.grain["id"]] = np.arange(rd.grain["id"].size)
        rgb = np.full((n, 3), np.nan)
        ok = (pg > 0) & (lut[pg] >= 0)
        rgb[ok] = gcol[lut[pg[ok]]]
        hagb = inner & (np.nan_to_num(b["mis_deg"], nan=0) > rp.hagbAngle)
        spec.rgb, spec.seg, spec.seg_rgb = rgb, _segs(b, hagb), np.zeros((int(hagb.sum()), 3))
        spec.title = (f"prior β grains, mean orientation, {key} ∥ {direction_label(sheet, d)}; boundaries > "
                      f"{rp.hagbAngle:g}°")
        meta.update(key=key, direction=d, vector=list(vec))
    elif p.kind == "alpha_parent_gb":
        key, d, vec = _ipf_choice(p, sheet, style, ALPHA)
        src = rstep.params["source"]
        rgb = ctx.backend.ipf_colors(ctx.use(src), ALPHA, key, vec)
        ctx.backend.render(ctx.use(src), RenderSpec(
            rgb=rgb, seg=_segs(b, inner), seg_rgb=np.zeros((int(inner.sum()), 3)), seg_width=lw,
            title=f"α {key} ∥ {direction_label(sheet, d)} with prior β boundaries", width_cm=width, dpi=dpi, scale_bar=style.scale_bar),
            out_png)
        meta.update(key=key, direction=d, vector=list(vec))
        return meta
    elif p.kind in ("fit", "variant", "packet"):
        if p.kind == "fit":
            spec.values, spec.cmap, spec.clim = pmap["prop_recon_fit"], style.colormap_scalar, p.clim or (0.0, 5.0)
            spec.colorbar_label = "fit to Burgers OR (°)"
            spec.title = spec.colorbar_label
        else:
            v = step_npz(ctx, rstep_id, "variants")[p.kind].astype(np.int64)
            cols = discrete_hsv(12 if p.kind == "variant" else 6)
            rgb = np.full((n, 3), np.nan)
            rgb[v > 0] = cols[v[v > 0] - 1]
            spec.rgb = rgb
            spec.legend = [(str(k + 1), tuple(float(c) for c in cols[k])) for k in range(len(cols))]
            spec.title = f"{p.kind} ID (ideal Burgers, per prior β grain)"
        spec.seg, spec.seg_rgb = _segs(b, inner), np.ones((int(inner.sum()), 3))
    elif p.kind == "mis_map":
        pre = rd.pre_boundary
        sel = pre["mis_deg"] >= rp.misMapMin
        segs = {k: np.concatenate([b[k][inner], pre[k][sel]]) for k in ("x1", "y1", "x2", "y2")}
        cols = np.concatenate([np.full((int(inner.sum()), 3), 0.75), _turbo(pre["mis_deg"][sel], rp.misMapMin,
                                                                          rp.misMapMax)])
        spec.rgb, spec.seg, spec.seg_rgb = np.full((n, 3), np.nan), segs, cols
        spec.seg_widths = np.r_[np.full(int(inner.sum()), 3 * lw), np.full(int(sel.sum()), lw)]   # EBSD_part2
        ticks = np.linspace(rp.misMapMin, rp.misMapMax, 5)
        spec.legend = [("final prior β boundaries", (0.75, 0.75, 0.75))] + [
            (f"{t:.1f}°", tuple(float(c) for c in _turbo(np.array([t]), rp.misMapMin, rp.misMapMax)[0])) for t in ticks]
        spec.title = "β misorientation across α-grain boundaries before merging"
    elif p.kind == "parent_key":
        key, d, vec = _ipf_choice(p, sheet, style, BETA)
        ctx.backend.render_key(rh, BETA, key, vec, out_png, dpi)
        meta.update(key=key, direction=d, vector=list(vec))
        return meta
    elif p.kind == "mis_hist":
        pre = rd.pre_boundary
        edges = np.arange(0, 15.0001, 0.25)
        h, _ = np.histogram(pre["mis_deg"], edges, weights=pre["length_um"])
        h = 100 * h / pre["length_um"].sum()
        meta["share_pct"] = h.tolist()
        return chart(ChartSpec(edges[:-1] + 0.125, np.where(h > 0, h, np.nan), 0.25,
                               "misorientation between β of neighbouring α grains (°)",
                               "share of boundary length (%)", "", True, [(rp.mergeThreshold, "merge threshold")]))
    elif p.kind == "fit_hist":
        f = pmap["prop_recon_fit"]
        f = f[~np.isnan(f)]
        edges = np.arange(0, 10.0001, 0.25)
        h, _ = np.histogram(np.clip(f, 0, 10), edges)
        return chart(ChartSpec(edges[:-1] + 0.125, 100 * h / max(f.size, 1), 0.25, "fit to Burgers OR (°)",
                               "share of reconstructed α pixels (%)", "", False, [(rp.badFit, "bad fit")]))
    elif p.kind == "ecd_hist":
        e = rd.grain["ecd_um"]
        e = e[e >= rp.histMinECD]
        edges = np.histogram_bin_edges(e, "auto") if e.size > 1 else np.array([0, 1.0])
        h, _ = np.histogram(e, edges)
        meta.update(n=int(e.size), min_ecd_um=rp.histMinECD, edge_grains="included (as EBSD_part2.m)")
        return chart(ChartSpec((edges[:-1] + edges[1:]) / 2, h, float(np.diff(edges).min()),
                               "prior β grain diameter ECD (µm)", "count",
                               f"prior β grains, ECD ≥ {rp.histMinECD:g} µm (n = {e.size})"))
    elif p.kind == "n_variants_hist":
        import json  # noqa: PLC0415

        s = json.loads(summary.read_text(encoding="utf-8"))["variants"]
        h = np.asarray(s["n_variants_hist"], float)[1:]
        return chart(ChartSpec(np.arange(1, 13.0), h, 0.8, "number of α variants in a prior β grain", "grains",
                               f"variants above {100 * s['min_share']:g} % of the grain"))
    if p.kind in ("parent_ipf", "fit", "variant", "packet"):     # untransformed alpha / filled noise (fix 6.8.2)
        from .layers import recon_display, set_not_indexed  # noqa: PLC0415

        set_not_indexed(ctx.project, rstep_id, spec, None)
        src0 = rstep.params["source"]

        def alpha_rgb():
            k2, _d2, v2 = _ipf_choice(ReconFigureParams(map_id=p.map_id, kind="alpha_parent_gb"), sheet, style, ALPHA)
            return ctx.backend.ipf_colors(ctx.use(src0), ALPHA, k2, v2)
        meta["recon_display"] = recon_display(spec, pmap["prop_recon_state"],
                                              "recon_fit" if p.kind == "fit" else p.kind, p.untransformed,
                                              p.filled_noise, alpha_rgb)
    ctx.backend.render(rh, spec, out_png)
    return meta


@op("recon.figure", ReconFigureParams, uses_backend=True)
def _recon_figure(ctx: OpContext) -> None:
    """Figures of a reconstruction (EBSD_part2.m): parent grain IPF map (grain mean orientation, beta key,
    boundaries > hagbAngle), alpha IPF with prior-beta boundaries, fit map, variant / packet maps, boundary
    misorientation map, beta IPF key, histograms (neighbour misorientation, fit, ECD, variants per grain).
    Drawn by the backend that computed the reconstruction."""
    p = ReconFigureParams.model_validate(ctx.params)
    rid = resolve_source(ctx, p.map_id, p.recon, ("recon.run",))
    out_png = ctx.out_dir / f"figure{ctx.figure_ext}"          # .png; .svg / .pdf / .fig for "Save" (fix 3.14)
    meta = recon_figure(ctx, p, rid, out_png)
    ctx.params.update(recon=rid)
    ctx.output("figure", "png", out_png)
    ctx.output("meta", "json", _json(meta))


# ---- recon.sweep --------------------------------------------------------------------------------
class ReconSweepParams(BaseModel):
    map_id: str
    source: str | None = None
    base: ReconParams = Field(default_factory=lambda: ReconParams(sweep=[]))
    grid: dict[str, list[Any]] = Field(default_factory=lambda: {"vgThreshold": [5.0, 8.0],
                                                                "mergeThreshold": [0.5, 3.0, 6.0]})
    thumbnails: bool = True
    thumb_width_cm: float = 6.0
    thumb_dpi: int = 100
    max_runs: int = 24


@op("recon.sweep", ReconSweepParams, uses_backend=True)
def _recon_sweep(ctx: OpContext) -> None:
    """Reconstruction-parameter sweep: every combination of `grid` (ReconParams fields) on top of `base`;
    per run reconstructed fraction, parent-fit quantiles, beta grain count, area-weighted ECD, bridged
    steps, split noise, OR used, and a parent-grain IPF thumbnail (drawn by the active backend)."""
    from .settings import load_settings  # noqa: PLC0415

    _beta_lattice(ctx, "base")
    p = ReconSweepParams.model_validate(ctx.params)
    unknown = set(p.grid) - set(ReconParams.model_fields)
    if unknown:
        raise ValueError(f"unknown reconstruction parameters: {sorted(unknown)}")
    combos = list(itertools.product(*p.grid.values()))
    if len(combos) > p.max_runs:
        raise ValueError(f"{len(combos)} runs > max_runs = {p.max_runs}")
    sheet = ctx.project.sample(p.map_id)
    style = load_settings().figure
    src = resolve_source(ctx, p.map_id, p.source, RECON_SOURCES)
    resolve_or(ctx, p.map_id, src, "base")            # the run sweep uses the chosen OR too (fix 6.8.8 item 3)
    p = ReconSweepParams.model_validate(ctx.params)
    h = ctx.use(src)
    rows = []
    key, d, vec = _ipf_choice(ReconFigureParams(map_id=p.map_id, kind="parent_ipf"), sheet, style, BETA)
    for i, combo in enumerate(combos):
        rp = ReconParams(**{**p.base.model_dump(), **dict(zip(p.grid, combo))})
        t0 = time.perf_counter()
        rh, res = ctx.backend.reconstruct(h, rp, "")
        row = {"run": i, "params": dict(zip(p.grid, combo)), **{k: res[k] for k in (
            "or_dev_deg", "or_used", "n_grains_min_ecd", "n_grains_all", "rec_frac", "mean_fit_deg", "bad_fit_frac",
            "ecd_aw_um", "bridged_pct", "split_pct", "fit_quantiles")}}
        ctx.metrics[f"run{i:02d}_s"] = round(time.perf_counter() - t0, 1)
        if p.thumbnails:
            rd = ctx.backend.get_recon(rh)
            pm = ctx.backend.get_ebsd(rh)
            pg = pm.props["parent_grain"].astype(np.int64)
            gcol = ctx.backend.ipf_colors_quat(rh, BETA, rd.grain["mean_quat"], key, vec)
            lut = np.full(max(int(pg.max(initial=0)), int(rd.grain["id"].max(initial=0))) + 1, -1)
            lut[rd.grain["id"]] = np.arange(rd.grain["id"].size)
            rgb = np.full((pg.size, 3), np.nan)
            ok = (pg > 0) & (lut[pg] >= 0)
            rgb[ok] = gcol[lut[pg[ok]]]
            label = ", ".join(f"{k} {v}" for k, v in row["params"].items())
            png = ctx.out_dir / f"thumb_{i:02d}.png"
            ctx.backend.render(rh, RenderSpec(rgb=rgb, title=f"{label}: {res['n_grains_min_ecd']} grains",
                                              width_cm=p.thumb_width_cm, dpi=p.thumb_dpi, scale_bar=True), png)
            ctx.output(f"thumb_{i:02d}", "png", png)
        ctx.backend.release(rh)
        rows.append(_json(row))
    ctx.params.update(source=src)
    ctx.output("table", "json", {"base": p.base.model_dump(mode="json"), "grid": p.grid,
                                 "ipf": {"key": key, "direction": d}, "runs": rows})
