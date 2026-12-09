"""pymtex port of the prior-beta reconstruction (EBSD_part2.m / docs/pymtex_recon_test.py).
Same steps, parameters and metrics as matlab/+ti64/reconstruct.m (ReconParams in base.py).
Methods: Niessen et al. 2022 doi:10.1107/S1600576721011560; variant graph Hielscher et al. 2022
doi:10.1016/j.mtla.2022.101399; thresholds Yang et al. 2025 doi:10.1016/j.ijlmm.2025.07.009.
"""
from __future__ import annotations

import time

import numpy as np


def _a(v):
    return np.asarray(v() if callable(v) else v)


def _merge(job, par, mode: str, thr_deg: float):
    from mtex import degree  # noqa: PLC0415

    if thr_deg <= 0:
        return
    if mode == "progressive":
        steps = np.unique(np.append(np.arange(par.mergeStart, thr_deg + 1e-9, par.mergeStep), thr_deg))
        steps = steps[steps <= thr_deg + 1e-9]
    else:
        steps = [thr_deg]
    for st in steps:
        job.mergeSimilar(threshold=float(st) * degree)


def _metrics(job, par, mergeIdPre, gidPairs, misPre, segLen):
    """[grains >= histMinECD, area-weighted ECD, bridged steps %, split noise %] (EBSD_part2 mergeMetrics):
    pre2final maps each pre-merge grain id to its final grain via the prior (child) grains."""
    pg = job.parentGrains
    A = _a(pg.area).ravel().astype(float)
    E = 2 * np.sqrt(A / np.pi)
    mid = _a(job.mergeId).ravel().astype(np.int64)
    pre = np.asarray(mergeIdPre).ravel().astype(np.int64)
    pre2final = np.zeros(max(pre.max(), gidPairs.max()) + 1, np.int64)
    pre2final[pre] = mid
    inside = pre2final[gidPairs[:, 0]] == pre2final[gidPairs[:, 1]]
    step = misPre > par.stepAngle
    noise = misPre < par.noiseAngle
    return [int((E >= par.histMinECD).sum()), float((E * A).sum() / A.sum()),
            100 * float(segLen[step & inside].sum() / max(segLen[step].sum(), 1e-12)),
            100 * float(segLen[noise & ~inside].sum() / max(segLen[noise].sum(), 1e-12))]


def with_parent_phase(ebsd, a_angstrom: float = 3.32):
    """The map with the parent phase in its phase list. Raw APEX exports of alpha-only scans have no cubic phase
    (JU04_area3/4, all JU06_*.ang); the reconstruction adds 'Ti (beta)' (m-3m, a from Settings, EBSD_part2.m
    uses 3.32 A) BEFORE the reconstructor is built, so the parent map, its legend and later steps find it. Phases
    are named by symmetry at load time (phases.py), so 'Ti (beta)' present <=> a cubic phase is present.
    Returns the same object when nothing is missing, else a copy."""
    from mtex import crystalFrame  # noqa: PLC0415
    from mtex.maps.reconstruction import _withFrames  # noqa: PLC0415

    if any(m.lower() == "ti (beta)" for m in ebsd.CSList.mineralList):
        return ebsd
    out = ebsd.copy()
    out.CSList = _withFrames(ebsd.CSList, [crystalFrame("m-3m", [a_angstrom] * 3, mineral="Ti (beta)")])
    return out


def phase_cs(ebsd, mineral: str):
    """Crystal symmetry of a phase by name from the phase LIST, not from its pixels (there may be none: a crop
    without beta, an alpha-only export). Beta missing from the list: m-3m, a = 3.32 A (only the symmetry matters
    for colours, ODFs and tensors). Same as matlab/+ti64/phaseCS.m."""
    from mtex import crystalFrame  # noqa: PLC0415

    try:
        return ebsd.CSList[ebsd.CSList.phaseId(mineral)]
    except ValueError:
        if "beta" in mineral.lower():
            return crystalFrame("m-3m", [3.32] * 3, mineral=mineral)
        raise ValueError(f"phase {mineral!r} is not in the map") from None


def _phase_cs(ebsd, mineral: str):
    """Crystal symmetry of a phase from the map's phase list (declared in the .ang header even if no pixel
    is indexed, or all were removed as noise, or added by with_parent_phase)."""
    try:
        return ebsd.CSList[ebsd.CSList.phaseId(mineral)]
    except Exception:  # noqa: BLE001
        raise ValueError(f"phase {mineral!r} is not in the map") from None


def _child_job(ebsdRaw, par, res: dict):
    """Noise cleanup, alpha grains and the reconstructor with the ideal Burgers OR (shared by reconstruct and
    check_or, so the OR check refines on exactly the grains the reconstruction uses). Returns (ebsdRaw with the
    parent phase, ebsd, grains, job, p2cBurgers)."""
    from mtex import calcGrains, degree, orientation, parentGrainReconstructor  # noqa: PLC0415

    added = not any(m.lower() == "ti (beta)" for m in ebsdRaw.CSList.mineralList)
    ebsdRaw = with_parent_phase(ebsdRaw, getattr(par, "betaLattice", 3.32))
    res["beta_added"] = bool(added)          # the file had no beta phase; the parent phase was added (Settings)
    # noise cleanup on ALL pixels, alpha = 0 (as the MATLAB port)
    e1 = ebsdRaw.copy()
    g1 = calcGrains(e1, angle=par.cleanAngle * degree, alpha=0)
    gid1 = _a(e1.prop["grainId"]).ravel().astype(np.int64)
    ids = _a(g1.id).ravel().astype(np.int64)
    npx = _a(g1.numPixel).ravel()
    idx = _a(g1.isIndexed).ravel().astype(bool)
    noise_ids = ids[(idx & (npx <= par.noiseMaxIndexed)) | (~idx & (npx <= par.noiseMaxVoid))]
    pad = _a(ebsdRaw.isPadding).ravel()
    keep = ~np.isin(gid1, noise_ids) & ~pad
    res["n_noise_px"] = int((~keep & ~pad).sum())
    ebsd = ebsdRaw.flatten()[keep]
    grains = calcGrains(ebsd, angle=par.segAngle * degree)
    if par.smoothIter > 0:
        grains = grains.smoothBoundary(par.smoothIter) if hasattr(grains, "smoothBoundary") else grains
    res["n_child_grains"] = int(len(_a(grains.id)))

    job = parentGrainReconstructor(ebsd, grains)
    job.csParent = _phase_cs(ebsd, "Ti (beta)")
    job.csChild = _phase_cs(ebsd, "Ti (alpha)")
    p2cB = orientation.Burgers(job.csParent, job.csChild)
    job.p2c = p2cB
    return ebsdRaw, ebsd, grains, job, p2cB, keep


def p2c_from_quat(q, p2cB):
    """The parent-to-child OR with quaternion q (a b c d) between the frames of the Burgers OR p2cB."""
    from mtex import orientation  # noqa: PLC0415

    return orientation._fromRotation(np.asarray(q, float).reshape(1, 4), (p2cB.frameA, p2cB.frameB)).reshape(())


def _or_vectors(p2c, csParent, csChild) -> dict:
    """Parent-frame UNIT vectors (cartesian, cubic: = hkl / uvw) that the OR maps onto (0001)alpha and [2-1-10]alpha
    (Miller.xyz is in lattice units, e.g. 1/c for the plane: normalised, as in the MATLAB backend)."""
    from mtex import Miller  # noqa: PLC0415

    def unit(m):
        v = _a(m.xyz).reshape(-1)[:3].astype(float)
        return (v / np.linalg.norm(v)).tolist()
    return {"plane_parent_xyz": unit(p2c.inv() * Miller(0, 0, 0, 1, csChild)),
            "dir_parent_xyz": unit(p2c.inv() * Miller(2, -1, -1, 0, csChild, "uvw"))}


def check_or(ebsdRaw, par) -> dict:
    """OR check (fix 6.8.8 item 1): the parent-to-child OR refined on the current map with the reconstruction's
    noise cleanup and alpha grains (job.calcParent2Child, the same refinement the reconstruction used before), its
    deviation from Burgers, the refined OR (quaternion + the parent plane / direction parallel to (0001) / [2-1-10]
    alpha) and the grain pairs it was fitted on: neighbouring alpha/alpha grains with a misorientation >= 5 deg
    (and beta/alpha pairs when beta covers > 1 % of the map), as pymtex's calcParent2Child selects them."""
    from mtex import degree  # noqa: PLC0415

    t0 = time.time()
    res: dict = {}
    ebsdRaw, ebsd, grains, job, p2cB, keep = _child_job(ebsdRaw, par, res)
    from mtex.geometry.parent2child import misfit  # noqa: PLC0415

    n_c2c = n_p2c = 0
    mori = None
    try:
        pr, o1, o2 = job._pairs("c2c")
        if len(pr):
            mori = (o1.inv() * o2).flatten()
            mori = mori[np.asarray(mori.angle()).reshape(-1) >= 5 * degree]
            n_c2c = int(mori.size)
        ph = _a(job.ebsdPrior.phaseId).reshape(-1)
        if np.count_nonzero(ph == job.parentPhaseId) > 0.01 * ph.size:
            n_p2c = int(len(job._pairs("p2c", boundaryOrientations=False)[0]))
    except Exception:  # noqa: BLE001  (counts only; the refinement below is what matters)
        pass
    # fix 6.8.9 item 2: refined LOCALLY from Burgers, as MATLAB MTEX's calcParent2Child does. pymtex's default adds a
    # global scan of the misorientation space that can end in another OR fitting the trimmed 90 % of the alpha/alpha
    # boundaries a little better (JU04 Area 4: 35.66 deg from Burgers; the local fit 2.9 deg, JU02 0.96 deg either way)
    job.calcParent2Child(local=True)
    p2c = job.p2c
    q = _a(p2c.data).reshape(-1, 4)[0]
    if mori is not None and mori.size:       # misfit of every alpha/alpha pair to the nearest predicted one (deg)
        for k, o in (("burgers", p2cB), ("refined", p2c)):
            w = np.degrees(np.asarray(misfit(mori, o), float).reshape(-1))
            res[f"misfit_median_{k}_deg"] = float(np.median(w))
            res[f"misfit_share2_{k}"] = float(np.mean(w < 2.0))
    res.update(dev_deg=float(np.degrees(_a(p2c.angle(p2cB))).ravel()[0]), refined_quat=q.tolist(),
               burgers_quat=_a(p2cB.data).reshape(-1, 4)[0].tolist(), n_pairs_c2c=n_c2c, n_pairs_p2c=n_p2c,
               refined=_or_vectors(p2c, job.csParent, job.csChild),
               burgers=_or_vectors(p2cB, job.csParent, job.csChild), seconds=round(time.time() - t0, 2))
    return res


def _choose_or(job, p2cB, par, res: dict) -> None:
    """The OR the reconstruction uses (fix 6.8.8 item 2): orChoice 'burgers' (default) = ideal Burgers, 'refined' =
    the OR of the user's 'Check OR refinement' (orQuat, recorded in the step so replay uses the same one), 'legacy' =
    steps recorded before: refined in the run, used by orMode / orMaxDev."""
    choice = getattr(par, "orChoice", "legacy")
    res["or_dev_deg"], res["or_used"] = float("nan"), "burgers"
    if choice == "refined":
        if not getattr(par, "orQuat", None):
            raise ValueError("orChoice 'refined' needs orQuat (the refined OR of 'Check OR refinement')")
        job.p2c = p2c_from_quat(par.orQuat, p2cB)
        res["or_dev_deg"] = float(np.degrees(_a(job.p2c.angle(p2cB))).ravel()[0])
        res["or_used"] = "refined"
    elif choice == "legacy" and par.orRefine:
        job.calcParent2Child()
        dev = float(np.degrees(_a(job.p2c.angle(p2cB))).ravel()[0])
        res["or_dev_deg"] = dev
        use = par.orMode == "refined" or (par.orMode == "limit" and dev <= par.orMaxDev)
        if use:
            res["or_used"] = "refined"
        else:
            job.p2c = p2cB
    else:
        job.p2c = p2cB
    res["or_quat"] = _a(job.p2c.data).reshape(-1, 4)[0].tolist()


def reconstruct(ebsdRaw, par) -> tuple[dict, dict]:
    """par: ReconParams (attributes as in reconstruct.m). Returns (objects, results)."""
    from mtex import calcGrains, degree  # noqa: PLC0415

    t_all = time.time()
    res: dict = {}
    ebsdRaw, ebsd, grains, job, p2cB, keep = _child_job(ebsdRaw, par, res)
    _choose_or(job, p2cB, par, res)

    if par.method == "variantGraph":
        job.calcVariantGraph(threshold=par.vgThreshold * degree, tol=par.vgTolerance * degree)
        job.clusterVariantGraph(numIter=par.vgNumIter, inflationPower=par.vgInflation)
        job.calcParentFromVote(minProb=par.minProb)
    else:
        job.calcGraph(threshold=par.graphThreshold * degree, tol=par.graphTolerance * degree)
        job.clusterGraph(inflationPower=par.graphInflation)
        job.calcParentFromGraph()
        job.calcGBVotes(p2c=True, threshold=par.graphThreshold * degree, tol=par.graphTolerance * degree)
        job.calcParentFromVote(minProb=par.minProb)
    grainsPre, mergeIdPre = job.grains, np.array(_a(job.mergeId)).copy()

    # neighbour misorientation before merging (between parent orientations of neighbouring grains)
    pid = job.parentPhaseId
    gPre = grainsPre[_a(grainsPre.phaseId).ravel() == pid]
    name = job.csParent.mineral
    gB = gPre.boundary[name, name]
    gidPairs = _a(gB.grainId).astype(np.int64).reshape(-1, 2)
    pairInd = np.stack([_a(gPre.id2ind(gidPairs[:, 0])).ravel(), _a(gPre.id2ind(gidPairs[:, 1])).ravel()], 1)
    mo = gPre.meanOrientation
    misPre = np.degrees(_a(mo[pairInd[:, 0]].angle(mo[pairInd[:, 1]]))).ravel()
    segLen = _a(gB.segLength).ravel().astype(float)

    sweep = []
    for mode, thr in par.sweep:
        job.grains, job.mergeId = grainsPre, mergeIdPre.copy()
        _merge(job, par, mode, thr)
        job.mergeInclusions(maxSize=par.inclusionMaxSize)
        sweep.append(_metrics(job, par, mergeIdPre, gidPairs, misPre, segLen))
    res["sweep"] = sweep
    job.grains, job.mergeId = grainsPre, mergeIdPre.copy()
    _merge(job, par, par.mergeMode, par.mergeThreshold)
    job.mergeInclusions(maxSize=par.inclusionMaxSize)
    res.update(_reconsider(job, par) if getattr(par, "reconsider", False) else {"reconsider": False})
    res.update(merge_small_parents(job, float(getattr(par, "minChildECD", 0.0) or 0.0),
                                   getattr(par, "minChildHost", "boundary"), min_px=int(par.minChildPx or 0),
                                   child=True))
    res.update(merge_small_parents(job, float(getattr(par, "minParentECD", 0.0) or 0.0),
                                   getattr(par, "minParentHost", "boundary"), min_px=int(par.minParentPx or 0)))
    fin = _metrics(job, par, mergeIdPre, gidPairs, misPre, segLen)

    pg = job.parentGrains
    pe = job.calcParentEBSD()
    fit = np.degrees(_a(pe.prop["fit"]).ravel()) if "fit" in pe.prop else np.degrees(_a(pe.fit).ravel())
    fit = fit[~np.isnan(fit)]
    A = _a(pg.area).ravel().astype(float)
    E = 2 * np.sqrt(A / np.pi)
    ca = _a(job.grainsPrior.area).ravel()
    isC = _a(job.grainsPrior.phaseId).ravel() == job.childPhaseId
    res.update(n_grains_min_ecd=int((E >= par.histMinECD).sum()), n_grains_all=int(E.size),
               rec_frac=float(ca[_a(job.isTransformed).ravel()].sum() / ca[isC].sum()),
               mean_fit_deg=float(fit.mean()), bad_fit_frac=float((fit > par.badFit).mean()),
               ecd_aw_um=float((E * A).sum() / A.sum()), bridged_pct=fin[2], split_pct=fin[3],
               fit_quantiles=np.quantile(fit, [0.1, 0.25, 0.5, 0.75, 0.9]).tolist(),
               mis_share=(np.histogram(misPre, [0, .5, 1, 1.5, 2, 2.5, 3, 4, 5, 7.5, 10, 15, np.inf],
                                       weights=segLen)[0] / segLen.sum()).tolist(),
               minutes=(time.time() - t_all) / 60)
    pmap = parent_map(ebsdRaw, keep, pe)
    rdata = recon_data(pg, gB, misPre)
    objs = {"job": job, "parentGrains": pg, "parentEBSD": pe, "ebsdKept": ebsd, "childGrains": grains,
            "ebsd": pmap, "reconData": rdata}
    return objs, res


def small_parent_pairs(ids, phase, ecd, gb_ids, gb_len, parent_phase, min_ecd, mis_of=None, npx=None, min_px=0,
                       small_phase=None) -> np.ndarray:
    """(small id, host id) per grain of small_phase (default: the parent phase) with ECD < min_ecd (um, 0 = off) or
    npx < min_px (pixels, 0 = off). The host is a parent-phase neighbour: the one with the
    longest shared boundary (the sum of its segments), or with mis_of (a function of two id arrays -> misorientation
    of the small grain to the host, deg) the one with the closest orientation (ties: the longer boundary); a
    neighbour that is not small itself is preferred, and chains of small grains end at one host. Small grains without
    a parent neighbour stay. The MATLAB backend does the same in reconstruct.m mergeSmall."""
    ids = np.asarray(ids, np.int64)
    pos = {int(i): k for k, i in enumerate(ids)}
    phase = np.asarray(phase)
    isP = phase == parent_phase
    lim = np.zeros(len(ids), bool)
    if min_ecd and min_ecd > 0:
        lim |= np.asarray(ecd, float) < min_ecd
    if min_px and min_px > 0 and npx is not None:
        lim |= np.asarray(npx, float) < min_px
    small = (phase == (parent_phase if small_phase is None else small_phase)) & lim
    if not small.any():
        return np.zeros((0, 2), np.int64)
    tot: dict[tuple[int, int], float] = {}
    for (a, b), L in zip(np.asarray(gb_ids, np.int64).reshape(-1, 2), np.asarray(gb_len, float).ravel()):
        if a <= 0 or b <= 0 or a == b or a not in pos or b not in pos:
            continue
        tot[(min(a, b), max(a, b))] = tot.get((min(a, b), max(a, b)), 0.0) + float(L)
    cand = [(s, h, L) for (a, b), L in tot.items() for s, h in ((a, b), (b, a)) if small[pos[s]] and isP[pos[h]]]
    if not cand:
        return np.zeros((0, 2), np.int64)
    s_, h_, L_ = (np.array(c) for c in zip(*cand))
    m_ = (np.asarray(mis_of(s_.astype(np.int64), h_.astype(np.int64)), float) if mis_of is not None
          else np.zeros(len(s_)))
    best: dict[int, tuple[bool, float, float, int]] = {}
    for s, h, L, m in zip(s_.tolist(), h_.tolist(), L_.tolist(), m_.tolist()):
        # a host that is not small itself first, then the closest orientation (0 for 'boundary'), then the longest L
        key = (bool(small[pos[h]]), m, -L)
        if s not in best or key < best[s][:3]:
            best[s] = (*key, h)
    host = {s: v[3] for s, v in best.items()}
    area = {int(i): float(e) for i, e in zip(ids.tolist(), np.asarray(ecd, float).tolist())}
    out = []
    for s in sorted(host):                     # follow small -> small -> ... to the final host (a cycle: its largest)
        seen, r = [s], host[s]
        while r in host and r not in seen:
            seen.append(r)
            r = host[r]
        if r in seen:                                        # a cycle of small grains
            r = max(seen[seen.index(r):], key=lambda i: area[i])
        if r != s:
            out.append((s, r))
    return np.array(out, np.int64).reshape(-1, 2)


def merge_small_parents(job, min_ecd: float, host: str = "boundary", max_rounds: int = 5, min_px: int = 0,
                        child: bool = False) -> dict:
    """Option minParentECD (um) / minParentPx (px), 0 = off (2026-12-08/09): reconstructed beta grains below either
    limit are merged into a parent neighbour (minParentHost: 'boundary' = the longest shared boundary, 'orientation' =
    the closest mean parent orientation) and take its parent orientation (so the merged grain keeps
    the host's orientation exactly; calcParentEBSD then picks each alpha point's closest variant of it, and the fit map
    shows how well they fit). Repeated (at most max_rounds) while a merge leaves a grain below the size. Grains
    without a parent neighbour stay. child=True (minChildECD / minChildPx / minChildHost, 2026-12-09): the same for the
    untransformed alpha grains (up to 20 rounds: a chain of small alpha grains reaches a beta neighbour);
    'orientation' = the parent neighbour with a Burgers variant closest to the
    alpha mean orientation; the merged alpha grain becomes part of that parent grain (it counts as reconstructed)."""
    who, pre = ("child", "child") if child else ("parent", "small")
    out = {f"min_{who}_ecd_um": float(min_ecd or 0.0), f"min_{who}_px": int(min_px or 0),
           f"{pre}_merged_grains": 0, f"{pre}_merged_area_um2": 0.0}
    if not ((min_ecd and min_ecd > 0) or (min_px and min_px > 0)):
        return out
    from mtex.geometry.standardorientations import variants  # noqa: PLC0415

    mis_of = None
    n_m, a_m = 0, 0.0
    for _ in range(20 if child else max_rounds):
        g = job.grains
        A = _a(g.area).ravel().astype(float)
        E = 2 * np.sqrt(A / np.pi)
        gb = g.boundary
        if host == "orientation":
            gp = g[job.csParent.mineral]                     # parent grains only: one symmetry for the mean
            mo = gp.meanOrientation
            if not child:
                def mis_of(a, b, gp=gp, mo=mo):
                    ia, ib = _a(gp.id2ind(a)).ravel().astype(np.int64), _a(gp.id2ind(b)).ravel().astype(np.int64)
                    return np.degrees(_a(mo[ia].angle(mo[ib])).ravel())
            else:
                def mis_of(a, b, g=g, gp=gp, mo=mo):
                    gc = g[job.csChild.mineral]                    # only called with small alpha grains present
                    mc = gc.meanOrientation
                    ia, ib = _a(gc.id2ind(a)).ravel().astype(np.int64), _a(gp.id2ind(b)).ravel().astype(np.int64)
                    V = variants(job.p2c, mo[ib])                  # the alpha variants of every host: n x nV
                    nV = V.size // len(ib)
                    return np.degrees(_a(mc[np.repeat(ia, nV)].angle(V)).reshape(len(ib), nV).min(axis=1))
        pairs = small_parent_pairs(_a(g.id).ravel(), _a(g.phaseId).ravel(), E, _a(gb.grainId), _a(gb.segLength),
                                   job.parentPhaseId, min_ecd, mis_of, npx=_a(g.numPixel).ravel(), min_px=min_px,
                                   small_phase=job.childPhaseId if child else None)
        if not len(pairs):
            break
        ip = _a(g.id2ind(pairs[:, 0])).ravel().astype(np.int64)
        ih = _a(g.id2ind(pairs[:, 1])).ravel().astype(np.int64)
        q = _a(g.meanRotation.data).reshape(-1, 4).copy()
        q[ip] = q[ih]
        g.meanRotation = g.meanRotation._new(q)            # the host's orientation: the merge keeps it exactly
        if child:
            ph = g.phaseId.copy()
            ph[ip] = job.parentPhaseId                      # merge joins one phase only: the alpha grain becomes parent
            g.phaseId = ph
        n_m += len(pairs)
        a_m += float(A[ip].sum())
        job._followMerge(g.merge(pairs=pairs))
    out.update({f"min_{who}_host": host, f"{pre}_merged_grains": int(n_m), f"{pre}_merged_area_um2": a_m})
    if child:                 # fix 6.8.9 item 3: what is left and why (below the limit = no beta neighbour to join)
        g = job.grains
        ph = _a(g.phaseId).ravel()
        c = ph == job.childPhaseId
        A = _a(g.area).ravel().astype(float)
        lim = np.zeros(len(ph), bool)
        if min_ecd and min_ecd > 0:
            lim |= 2 * np.sqrt(A / np.pi) < min_ecd
        if min_px and min_px > 0:
            lim |= _a(g.numPixel).ravel() < min_px
        out.update(child_left_small=int((c & lim).sum()), child_left_large=int((c & ~lim).sum()))
    return out


def _reconsider(job, par) -> dict:
    """Second voting round (fix 6.8.2 item 2): the child grains left untransformed vote with their boundaries to the
    parent grains already reconstructed (calcGBVotes p2c, MTEX 7.2 doc GrainGraphBasedReconstruction /
    TriplePointBasedReconstruction), take the parent where the fit is within the threshold, then merge similar parents
    and inclusions again (same mergeMode / mergeThreshold / inclusionMaxSize). Same steps as reconstruct.m."""
    from mtex import degree  # noqa: PLC0415

    npx = _a(job.grainsPrior.numPixel).ravel().astype(np.int64)
    before = _a(job.isTransformed).ravel().astype(bool)
    n_child0 = int(len(_a(job.childGrains.id)))
    job.calcGBVotes(p2c=True, threshold=par.reconsiderThreshold * degree, tol=par.reconsiderTolerance * degree)
    job.calcParentFromVote()
    _merge(job, par, par.mergeMode, par.mergeThreshold)
    job.mergeInclusions(maxSize=par.inclusionMaxSize)
    after = _a(job.isTransformed).ravel().astype(bool)
    new = after & ~before
    return {"reconsider": True, "reconsider_grains": int(new.sum()), "reconsider_px": int(npx[new].sum()),
            "reconsider_lost_grains": int((before & ~after).sum()), "reconsider_child_grains_before": n_child0,
            "reconsider_child_grains_after": int(len(_a(job.childGrains.id)))}


def fill_removed(state, pg_id, nbr, pid_beta, q, ph):
    """Removed-noise pixels (RECON_REMOVED) take the parent orientation, phase and parent grain of the grain they lie
    in: the majority of their reconstructed neighbours, iterating inward for clusters (hexgrid.dilation_fill, the same
    algorithm as ti64.dilationFill in reconstruct.m). In place; returns the source index per pixel (-1 = none)."""
    from .base import RECON_FILLED, RECON_REMOVED, RECON_TRANSFORMED  # noqa: PLC0415
    from .hexgrid import dilation_fill  # noqa: PLC0415

    to_fill = state == RECON_REMOVED
    if not to_fill.any():
        return np.full(state.size, -1, np.int64)
    gid = pg_id.astype(np.int64).copy()
    ok = (state == RECON_TRANSFORMED) & (pg_id > 0)
    src, _ = dilation_fill(to_fill, gid, ok, nbr)
    done = to_fill & (src >= 0)
    s = src[done]
    q[done] = q[s]
    ph[done] = pid_beta
    pg_id[done] = pg_id[s]
    state[done] = RECON_FILLED
    out = np.full(state.size, -1, np.int64)
    out[done] = s
    return out


def parent_map(ebsdRaw, keep, pe):
    """The loaded map (same grid) with the parent EBSD put back on the kept pixels; removed noise filled from the
    grain it lies in (fix 6.8.2 item 11; state RECON_FILLED, those it cannot reach stay removed = not indexed).
    Props ti64_parent_grain, ti64_recon_fit (deg), ti64_recon_state (base.py codes)."""
    from .base import (RECON_NOT_INDEXED, RECON_REMOVED, RECON_RETAINED_BETA, RECON_TRANSFORMED,  # noqa: PLC0415
                       RECON_UNTRANSFORMED)
    from .hexgrid import neighbour_table  # noqa: PLC0415

    P = ebsdRaw.copy()
    pad = _a(P.isPadding).ravel()
    q = P.rotations.data.reshape(-1, 4)
    ph = P.phaseId.reshape(-1)
    ph0 = ph.copy()
    kidx = np.flatnonzero(keep)
    pid_beta = P.CSList.phaseId("Ti (beta)")
    removed = ~keep & ~pad & (ph0 != 0)
    q[removed] = np.nan
    ph[removed] = 0
    q[kidx] = np.asarray(pe.rotations.data, float).reshape(-1, 4)
    ph[kidx] = _a(pe.phaseId).ravel()
    n = ph.size
    pg_id = np.zeros(n, np.int64)
    pg_id[kidx] = _a(pe.prop["grainId"]).ravel().astype(np.int64)
    fit = np.full(n, np.nan)
    fit[kidx] = np.degrees(_a(pe.prop["fit"]).ravel())
    state = np.full(n, RECON_NOT_INDEXED, np.int8)
    state[removed] = RECON_REMOVED
    child = (ph0 != 0) & (ph0 != pid_beta) & ~removed & ~pad
    state[child & (ph == pid_beta)] = RECON_TRANSFORMED
    state[child & (ph != pid_beta) & (ph != 0)] = RECON_UNTRANSFORMED
    state[(ph0 == pid_beta) & ~removed & ~pad] = RECON_RETAINED_BETA
    void = (state == RECON_NOT_INDEXED) & ~pad          # calcGrains may index voids inside grains (D7)
    ph[void] = 0
    q[void] = np.nan
    fit[state != RECON_TRANSFORMED] = np.nan
    pg_id[(ph != pid_beta)] = 0
    if (state == RECON_REMOVED).any():
        nbr = neighbour_table(_a(P.x).ravel(), _a(P.y).ravel(), ~pad, hex_grid="hex" in str(P).lower())
        fill_removed(state, pg_id, nbr, pid_beta, q, ph)
    for name, v in (("ti64_parent_grain", pg_id), ("ti64_recon_fit", fit), ("ti64_recon_state", state)):
        P.prop[name] = v.reshape(P.shape)
    return P


def _segments(gb) -> dict:
    V = _a(gb.V)
    F = _a(gb.F).astype(np.int64)
    return {"x1": V[F[:, 0], 0], "y1": V[F[:, 0], 1], "x2": V[F[:, 1], 0], "y2": V[F[:, 1], 1],
            "length_um": _a(gb.segLength).astype(float).ravel()}


def recon_data(pg, gBpre, misPre):
    """ReconData (base.py) of the parent grains + pre-merge beta/beta boundaries."""
    from .base import ReconData  # noqa: PLC0415

    ids = _a(pg.id).ravel().astype(np.int64)
    area = _a(pg.area).ravel().astype(float)
    mq = np.array(pg.meanOrientation.data, float).reshape(-1, 4)
    grain = {"id": ids, "n_px": _a(pg.numPixel).ravel().astype(np.int64), "area_um2": area,
             "ecd_um": 2 * np.sqrt(area / np.pi), "is_edge": _a(pg.isBoundary).ravel().astype(bool),
             "mean_quat": mq}
    gb = pg.boundary
    seg = _segments(gb)
    gid = _a(gb.grainId).astype(np.int64).reshape(-1, 2)
    lut = np.full(max(int(gid.max(initial=0)), int(ids.max(initial=0))) + 1, -1, np.int64)
    lut[ids] = np.arange(ids.size)
    ind = np.where(gid > 0, lut[np.maximum(gid, 0)], -1)
    both = (ind >= 0).all(axis=1)
    mis = np.full(len(gid), np.nan)
    if both.any():
        mo = pg.meanOrientation
        a, b = ind[both, 0], ind[both, 1]
        mis[both] = np.degrees(_a(mo[a].angle(mo[b]))).ravel()
    boundary = {**seg, "grain1": np.where(ind[:, 0] >= 0, gid[:, 0], 0),
                "grain2": np.where(ind[:, 1] >= 0, gid[:, 1], 0), "mis_deg": mis}
    pre = {**_segments(gBpre), "mis_deg": np.asarray(misPre, float).ravel()}
    return ReconData(grain, boundary, pre)


def write_log(path, par, res) -> None:
    """One line per run, same format as EBSD_part2.m reconstruction_log.txt."""
    from datetime import datetime  # noqa: PLC0415

    line = (f"{datetime.now():%Y-%m-%d %H:%M} | {par.method} seg {par.segAngle:.1f} vgThr {par.vgThreshold:.1f} "
            f"vgTol {par.vgTolerance:.1f} iter {par.vgNumIter:d} infl {par.vgInflation:.2f} | gThr "
            f"{par.graphThreshold:.1f} gTol {par.graphTolerance:.1f} gInfl {par.graphInflation:.2f} | minP "
            f"{par.minProb:.2f} merge {par.mergeMode} {par.mergeThreshold:.1f} incl {par.inclusionMaxSize:d} | "
            f"grains>={par.histMinECD:g}um {res['n_grains_min_ecd']} recFrac {100 * res['rec_frac']:.1f}% "
            f"meanFit {res['mean_fit_deg']:.2f} badFit {100 * res['bad_fit_frac']:.1f}% ECDaw "
            f"{res['ecd_aw_um']:.1f} | {res['minutes']:.1f} min\n")
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(line)
