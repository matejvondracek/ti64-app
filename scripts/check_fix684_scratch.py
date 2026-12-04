"""Fix 6.8.4 item 1 (report 0813): synthetic validation of the scratch repair on JU02.

A band is cut out of a good region of the JU02 1000 x 1000 crop (its points get random alpha orientations, like a
scratch), the damaged map is reconstructed, the band is repaired from that reconstruction (ops_repair.repair_band, the
method of the op) and the repaired points are compared with the original ones:
  - alpha: misorientation repaired vs original (median, % < 5 deg) where both are alpha,
  - parents: misorientation between the filled parent's mean orientation and the original (undamaged) reconstruction's
    parent at the same point (median, % < 5 deg).
Writes projects/_fix684/scratch/synthetic.json and PNGs (alpha IPF and parent IPF: original | damaged | repaired).
pymtex only; one backend, run alone (peak about 4 GB).
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))

from ti64app import service  # noqa: E402  (first: registers the ops)
from ti64app import ops_repair, scratch  # noqa: E402
from ti64app.backends import get_backend  # noqa: E402
from ti64app.backends.base import ReconParams  # noqa: E402
from ti64app.phases import ALPHA, BETA  # noqa: E402
from ti64app.project import Project  # noqa: E402

CROP = next((ROOT / "data" / "test" / "crops").glob("*JU02*_crop1000.ang"))
OUT = ROOT / "projects" / "_fix684" / "scratch"
LINE = [(80.0, 110.0), (150.0, 150.0), (225.0, 205.0)]           # um, map frame (x right, y down)
WIDTH = 6.0


def recon_arrays(be, h, rp):
    hr, _res = be.reconstruct(h, rp)
    R = be.get_ebsd(hr).to_arrays()
    RD = be.get_recon(hr).to_arrays()
    be.release(hr)
    return R, RD


def parent_quat_per_point(R, RD):
    pg = R["prop_parent_grain"].astype(np.int64)
    gid = RD["grain_id"].astype(np.int64)
    lut = np.full(max(pg.max(initial=0), gid.max(initial=0)) + 1, -1, np.int64)
    lut[gid] = np.arange(gid.size)
    q = np.full((pg.size, 4), np.nan)
    ok = (pg > 0) & (lut[pg] >= 0)
    q[ok] = RD["grain_mean_quat"].reshape(-1, 4)[lut[pg[ok]]]
    return pg, q


def stats(a: np.ndarray) -> dict:
    a = a[np.isfinite(a)]
    return {"n": int(a.size), "median_deg": round(float(np.median(a)), 2) if a.size else None,
            "pct_below_5deg": round(100.0 * float((a < 5).mean()), 1) if a.size else None,
            "pct_below_2deg": round(100.0 * float((a < 2).mean()), 1) if a.size else None}


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    proj = ROOT / "projects" / "_fix684" / "synth"
    p = Project.open(proj) if (proj / "project.json").is_file() else Project.create("synth", base=proj.parent)
    if not any(s.op == "ebsd.load" for s in p.recipe().steps):
        service.run(p, "sample.set", {"map_id": "JU02_c1000", "specimen_id": "JU02", "map_file": str(CROP),
                                      "input_state": "oim_cleaned", "build_direction": {"angle_deg": 270.0}})
        service.run(p, "ebsd.load", {"map_id": "JU02_c1000"})
    load = next(s for s in p.recipe().steps if s.op == "ebsd.load")
    be = get_backend("pymtex")
    h = service.materialize(p, load.id, "pymtex")
    D = be.get_ebsd(h)
    M0 = D.to_arrays()
    from ti64app.ops_ebsd import map_phase_names  # noqa: PLC0415  (by crystal symmetry -> ALPHA / BETA)

    pn = map_phase_names(p, "JU02_c1000")
    x, y = M0["x"], M0["y"]
    band = scratch.band_mask(x, y, LINE, WIDTH)
    bi = np.flatnonzero(band)
    print(f"band: {bi.size:,} points, mean CI {np.nanmean(M0['prop_ci'][bi]):.2f} ({time.time() - t0:.0f} s)")
    rp = ReconParams()
    R0, RD0 = recon_arrays(be, h, rp)                                   # the undamaged reconstruction (reference)
    print(f"reference reconstruction ({time.time() - t0:.0f} s)")
    rng = np.random.default_rng(0)
    rq = rng.normal(size=(bi.size, 4))
    rq /= np.linalg.norm(rq, axis=1, keepdims=True)
    rq[rq[:, 0] < 0] *= -1
    hd = be.replace_points(h, bi, rq, np.array([ALPHA] * bi.size), ops_repair.FLAG_REPAIRED)
    Md = be.get_ebsd(hd).to_arrays()
    Rd, RDd = recon_arrays(be, hd, rp)                                  # reconstruction of the damaged map
    print(f"damaged reconstruction ({time.time() - t0:.0f} s)")
    pg = Rd["prop_parent_grain"].astype(np.int64)
    gid = RDd["grain_id"].astype(np.int64)
    prm = ops_repair.ScratchRepairParams(map_id="JU02_c1000", polyline=LINE, width_um=WIDTH)
    big = np.zeros(int(max(gid.max(initial=0), pg.max(initial=0))) + 1, bool)
    big[gid] = RDd["grain_area_um2"] >= prm.min_parent_um2
    pg = np.where(big[pg], pg, 0)
    t1 = time.time()
    r = ops_repair.repair_band(be, hd, Md, pg, gid, RDd["grain_mean_quat"], pn, prm)
    t_rep = time.time() - t1
    done = r["done"]
    orig_q, orig_ph = M0["quat"][bi], M0["phase"][bi]
    alpha_ids = [k for k, v in pn.items() if v == ALPHA]
    a_orig = np.isin(orig_ph, alpha_ids)
    a_rep = done & (r["phase_name"] == ALPHA)
    both = a_orig & a_rep
    mis_a = be.misorientation_deg(hd, ALPHA, orig_q[both], r["quat"][both])
    # parents: filled parent's mean orientation vs the undamaged reconstruction's parent at the point
    _pg0, pq0 = parent_quat_per_point(R0, RD0)
    gq = RDd["grain_mean_quat"].reshape(-1, 4)
    lut = np.full(int(max(gid.max(initial=0), r["pid"].max(initial=0))) + 1, -1, np.int64)
    lut[gid] = np.arange(gid.size)
    have = (r["pid"] > 0) & np.isfinite(pq0[bi]).all(1)
    mis_p = be.misorientation_deg(hd, BETA, pq0[bi][have], gq[lut[r["pid"][have]]])
    # reference: the damaged map as it was (random orientations) and the plain 'nearest outside point' fill
    from scipy.spatial import cKDTree  # noqa: PLC0415

    out_i = np.flatnonzero(~band & (M0["phase"] > 0))
    _d, j = cKDTree(np.c_[x[out_i], y[out_i]]).query(np.c_[x[bi], y[bi]])
    nn = out_i[j]
    both_nn = a_orig & np.isin(M0["phase"][nn], alpha_ids)
    mis_nn = be.misorientation_deg(hd, ALPHA, orig_q[both_nn], M0["quat"][nn][both_nn])
    _d, _s, tt, _ = scratch.band_coords(x[bi], y[bi], LINE)
    edge = WIDTH / 2 - np.abs(tt)
    full = np.full(bi.size, np.nan)
    full[both] = mis_a
    fnn = np.full(bi.size, np.nan)
    fnn[both_nn] = mis_nn
    by_edge = {}
    for a_, b_ in ((0, 0.5), (0.5, 1), (1, 2), (2, 3.1)):
        m_ = (edge >= a_) & (edge < b_)
        by_edge[f"{a_}-{b_} um from the edge"] = {"repair_pct_below_5": stats(full[m_])["pct_below_5deg"],
                                                   "nearest_pct_below_5": stats(fnn[m_])["pct_below_5deg"],
                                                   "lath_share_pct": round(100 * float((r["how"][m_] == 1).mean()), 1)}
    by_how = {}
    for nm_, k_ in (("lath", 1), ("normal", 2), ("closest_variant", 3)):
        m_ = r["how"] == k_
        by_how[nm_] = {"repair_pct_below_5": stats(full[m_])["pct_below_5deg"],
                       "nearest_pct_below_5": stats(fnn[m_])["pct_below_5deg"],
                       "parent_ok_pct": round(100 * float(np.nanmean(np.where(have[m_], 1.0, np.nan)
                                                                     if False else 0)), 1)}
    pm = np.full(bi.size, np.nan)
    pm[have] = mis_p
    for nm_, k_ in (("lath", 1), ("normal", 2), ("closest_variant", 3)):
        m_ = r["how"] == k_
        by_how[nm_]["parent_within_5deg_pct"] = round(100 * float(np.nanmean(pm[m_] < 5)), 1) if m_.any() else None
    right = pm < 5
    split = {"parent_right": {"n": int(right.sum()), "repair_pct_below_5": stats(full[right])["pct_below_5deg"],
                              "nearest_pct_below_5": stats(fnn[right])["pct_below_5deg"]},
             "parent_wrong": {"n": int((~right).sum()), "repair_pct_below_5": stats(full[~right])["pct_below_5deg"],
                              "nearest_pct_below_5": stats(fnn[~right])["pct_below_5deg"]}}
    # reference for the parents: the original reconstruction's parent at the nearest point outside the band
    # ... of the DAMAGED map (what the repair has): parent grain >= min size at the nearest such point outside
    pv = np.flatnonzero(~band & (pg > 0))
    _d2, j2 = cKDTree(np.c_[x[pv], y[pv]]).query(np.c_[x[bi], y[bi]])
    nnp = pv[j2]
    pqd = gq[lut[np.minimum(pg[nnp], lut.size - 1)]]
    hn = np.isfinite(pq0[bi]).all(1) & (lut[np.minimum(pg[nnp], lut.size - 1)] >= 0)
    mis_pn = be.misorientation_deg(hd, BETA, pq0[bi][hn], pqd[hn])
    # boundaries along the band edges: band points next to an edge vs their nearest neighbour outside the band
    st_ = scratch.grid_step(x, y)
    at_edge = (edge < st_) & both_nn & a_rep
    e_rep = be.misorientation_deg(hd, ALPHA, r["quat"][at_edge], M0["quat"][nn][at_edge])
    e_org = be.misorientation_deg(hd, ALPHA, orig_q[at_edge], M0["quat"][nn][at_edge])
    e_nn = be.misorientation_deg(hd, ALPHA, M0["quat"][nn][at_edge], M0["quat"][nn][at_edge])
    edge_b = {"n_pairs": int(at_edge.sum()),
              "boundary_gt5deg_pct_original": round(100 * float((e_org > 5).mean()), 1),
              "boundary_gt5deg_pct_repaired": round(100 * float((e_rep > 5).mean()), 1)}
    res = {"crop": CROP.name, "boundaries_along_band_edges": edge_b, "alpha_by_parent": split,
           "reference_parent_of_nearest_outside_point": stats(mis_pn), "by_how": by_how, "by_distance_from_edge": by_edge, "line_um": LINE, "width_um": WIDTH, "n_band": int(bi.size),
           "n_repaired": int(done.sum()), "repair_seconds": round(t_rep, 1),
           "how": {k: int((done & (r["how"] == v)).sum()) for k, v in
                   (("lath", 1), ("normal", 2), ("closest_variant", 3), ("beta", 4))},
           "n_lath_directions": r["n_lath_dirs"],
           "lath_angle_to_band_deg_quartiles": lath_angles(r["lath_dirs"]), "n_parent_boundaries_joined": r["n_matched"],
           "alpha_repaired_vs_original": stats(mis_a),
           "parent_filled_vs_original_reconstruction": stats(mis_p),
           "reference_nearest_outside_point_alpha": stats(mis_nn)}
    (OUT / "synthetic.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    print(json.dumps(res, indent=1))
    pngs(be, h, x, y, bi, M0, Md, r, pn, R0, RD0, RDd, gid)
    print(f"done ({time.time() - t0:.0f} s)")


def lath_angles(dirs: dict) -> list:
    """Angles (0-90 deg) between the estimated lath directions and the band's mean direction: quartiles."""
    P = np.asarray(LINE)
    t = P[-1] - P[0]
    t /= np.linalg.norm(t)
    a = [np.degrees(np.arccos(min(1.0, abs(float(np.dot(d, t)))))) for d in dirs.values()]
    return [round(float(v), 1) for v in np.percentile(a, [25, 50, 75])] if a else []


def pngs(be, h, x, y, bi, M0, Md, r, pn, R0, RD0, RDd, gid) -> None:
    """Alpha IPF (TSL key, z) and parent IPF (HKL key, z) of original | damaged | repaired around the band."""
    import matplotlib  # noqa: PLC0415

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # noqa: PLC0415

    P = np.asarray(LINE)
    box = (x > 120) & (x < 190) & (y > 115) & (y < 185)

    def colours(q, ph):
        c = np.ones((q.shape[0], 3))
        for k, v in pn.items():
            m = (ph == k) & np.isfinite(q).all(1)
            if m.any():
                key = "ipfTSLKey" if v == ALPHA else "ipfHKLKey"
                c[m] = np.asarray(be.ipf_colors_quat(h, v, q[m], key, (0.0, 0.0, 1.0)), float)[:, :3]
        return np.clip(c / (255.0 if c.max() > 1.5 else 1.0), 0, 1)

    ph_rep = Md["phase"].copy()
    q_rep = Md["quat"].copy()
    beta_id = next(k for k, v in pn.items() if v == BETA)
    alpha_id = next(k for k, v in pn.items() if v == ALPHA)
    d = r["done"]
    q_rep[bi[d]] = r["quat"][d]
    ph_rep[bi[d]] = np.where(r["phase_name"][d] == BETA, beta_id, alpha_id)
    _pg0, pq0 = parent_quat_per_point(R0, RD0)
    pq_d = pq0.copy()
    gq = RDd["grain_mean_quat"].reshape(-1, 4)
    lut = np.full(int(max(gid.max(initial=0), r["pid"].max(initial=0))) + 1, -1, np.int64)
    lut[gid] = np.arange(gid.size)
    pq_rep = pq0.copy()
    pq_rep[bi] = np.nan
    ok = r["pid"] > 0
    pq_rep[bi[ok]] = gq[lut[r["pid"][ok]]]
    pq_d[bi] = np.nan
    bb = np.full(x.size, beta_id)
    rows = [("alpha IPF (TSL, z)", [(M0["quat"], M0["phase"]), (Md["quat"], Md["phase"]), (q_rep, ph_rep)]),
            ("prior beta IPF (HKL, z)", [(pq0, bb), (pq_d, bb), (pq_rep, bb)])]
    fig, axs = plt.subplots(2, 3, figsize=(13, 9))
    for i, (ttl, cols) in enumerate(rows):
        for j_, (name, (q, ph)) in enumerate(zip(("original", "band cut out", "repaired"), cols)):
            ax = axs[i, j_]
            ax.scatter(x[box], y[box], c=colours(q[box], ph[box]), s=0.5, marker="s", linewidths=0)
            ax.plot(P[:, 0], P[:, 1], "w--", lw=0.5)
            ax.set_xlim(120, 190)
            ax.set_ylim(185, 115)
            ax.set_aspect("equal")
            ax.set_title(f"{ttl}: {name}", fontsize=9)
            ax.tick_params(labelsize=6)
    fig.tight_layout()
    fig.savefig(OUT / "synthetic_JU02.png", dpi=150)
    plt.close(fig)


if __name__ == "__main__":
    main()
