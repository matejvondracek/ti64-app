"""Phase 6.8 fix 9 (pymtex side).

item 2: 'Check OR refinement' - the deviation from Burgers is the minimum over both crystal symmetries; the refinement
    is local from Burgers (as MATLAB MTEX); a refined OR that does not fit the alpha/alpha boundaries better than
    Burgers, or lands > 5 deg away, failed and Burgers is kept. JU02 crop: about 1 deg, not failed; JU04 Area 4 (full
    map, slow): failed.
item 5: the ROI part of export names appears once ("_ROI-<name>", "_ROI1" when the name already starts with ROI).
"""
from __future__ import annotations

import numpy as np
import pytest

from tests.conftest import CROPS, _one, find_data
from ti64app import service  # noqa: F401  (imports the ops in the right order)
from ti64app.backends.base import LoadParams, ReconParams
from ti64app.ops_recon import or_check_failure


@pytest.mark.parametrize("roi, part", [("ROI1", "ROI1"), ("crack", "ROI-crack"), ("ROI ROI1", "ROI1"),
                                       ("roi_2", "roi_2"), ("ROI", "ROI")])
def test_roi_appears_once_in_export_names(roi, part):
    """item 5 (report 1830, JU09_A KAM with ROI 'ROI1'): the dialog passed the label 'ROI ROI1' and name_parts added
    'ROI-' again. Now the ROI's own name goes in and 'ROI' appears once."""
    from ti64app.exportname import build_name, map_parts, roi_part

    assert roi_part(roi) == part
    parts = map_parts({"kind": "kam"}, overlays=[], annotations=False, legends=[], region="a1", roi_name=roi,
                      crop=False, fmt="png", res="native", dpi=None, repaired=False)
    name = build_name("JU09_A", parts)
    assert name.lower().count("roi") == 1, name
    assert name.startswith("JU09_A_KAM_" + part.replace(" ", "_")), name


def test_roi_clipped_and_snapped_to_the_map():
    """item 4 (report 1824): an ROI drawn past an edge ends at it, an edge close to the map edge snaps onto it."""
    from ti64app.annotations import clip_roi

    ext = (0.0, 100.0, 0.0, 60.0)
    assert clip_roi([(-5, 10), (40, 80)], ext) == [(0.0, 10.0), (40.0, 60.0)]
    assert clip_roi([(40, 80), (-5, 10)], ext) == [(0.0, 10.0), (40.0, 60.0)]       # corners normalised
    assert clip_roi([(0.4, 10), (99.2, 30)], ext, snap_um=1.0) == [(0.0, 10.0), (100.0, 30.0)]
    assert clip_roi([(2, 10), (50, 30)], ext, snap_um=1.0) == [(2.0, 10.0), (50.0, 30.0)]
    assert clip_roi([(-20, 10), (-5, 30)], ext) is None                               # completely outside
    assert clip_roi([(-1, -1), (50, -2), (50, 70)], ext) == [(0.0, 0.0), (50.0, 0.0), (50.0, 60.0)]


def test_or_check_failure_rule():
    ok = {"dev_deg": 0.96, "misfit_median_burgers_deg": 1.3, "misfit_median_refined_deg": 1.1}
    assert or_check_failure(ok) == ""
    worse = {**ok, "dev_deg": 2.9, "misfit_median_refined_deg": 2.78, "misfit_median_burgers_deg": 2.44}
    assert "does not fit" in or_check_failure(worse) and "2.78" in or_check_failure(worse)
    far = {**ok, "dev_deg": 35.66}
    assert "35.66" in or_check_failure(far)
    assert or_check_failure({"dev_deg": 35.66}) == ""          # an old check without misfit numbers: angle only


def _check(path):
    from ti64app.backends import get_backend

    be = get_backend("pymtex")
    h = be.load_ebsd(LoadParams(file=path, input_state="oim_cleaned"))
    try:
        return be.check_or(h, ReconParams(sweep=[]))
    finally:
        be.release(h)


def _min_dev(q, qB, Gp, Gc) -> float:
    """min over the proper rotations gp, gc of angle(gc * q * gp, qB), deg (independent of MTEX)."""
    def mul(a, b):
        w1, x1, y1, z1 = np.moveaxis(a, -1, 0)
        w2, x2, y2, z2 = np.moveaxis(b, -1, 0)
        return np.stack([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                         w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2], -1)
    d = max(float(np.abs(mul(gc[None, :], mul(np.asarray(q)[None, :], Gp)) @ np.asarray(qB)).max()) for gc in Gc)
    return float(np.degrees(2 * np.arccos(min(1.0, d))))


def test_or_check_ju02_crop_about_1deg_and_deviation_is_the_symmetric_minimum():
    from mtex import orientation

    r = _check(_one(CROPS, "*JU02*_crop1000.ang"))
    assert 0.3 < r["dev_deg"] < 2.0, r["dev_deg"]
    assert r["misfit_median_refined_deg"] < r["misfit_median_burgers_deg"]
    assert or_check_failure(r) == ""
    from ti64app.backends.pymtex_recon import _a

    pB = orientation.Burgers(*_cs_pair())
    Gp = _a(pB.frameA.sym.properGroup().rotations().data).reshape(-1, 4)
    Gc = _a(pB.frameB.sym.properGroup().rotations().data).reshape(-1, 4)
    assert _min_dev(r["refined_quat"], r["burgers_quat"], Gp, Gc) == pytest.approx(r["dev_deg"], abs=1e-3)


def _cs_pair():
    from mtex import crystalFrame

    return (crystalFrame("m-3m", [3.32, 3.32, 3.32], mineral="Ti (beta)"),
            crystalFrame("6/mmm", [2.95, 2.95, 4.68], mineral="Ti (alpha)"))


def test_variant_misfit_formula_of_the_matlab_backend_matches_pymtex():
    """checkOR.m computes the misfit as min_k angle(mori, inv(c_1) * c_k) over the child variants c of one parent;
    pymtex's mtex misfit() must give the same angles."""
    from mtex import orientation
    from mtex.geometry.parent2child import misfit
    from mtex.geometry.standardorientations import variants

    from ti64app.backends.pymtex_recon import _a

    csP, csC = _cs_pair()
    p2c = orientation.Burgers(csP, csC)
    c = variants(p2c, orientation.id(csP)).flatten()
    c2c = [c[0].inv() * c[k] for k in range(1, c.size)]
    # misorientations: the Burgers alpha/alpha ones times small random rotations, plus random ones
    rng = np.random.default_rng(1)
    base = np.concatenate([_a((c[0].inv() * c[k]).data).reshape(-1, 4) for k in range(1, c.size)] * 20)
    small = np.c_[np.ones(len(base)), rng.normal(scale=0.01, size=(len(base), 3))]
    rnd = rng.normal(size=(200, 4))

    def unit(q):
        return q / np.linalg.norm(q, axis=1, keepdims=True)

    def mul(a, b):
        w1, x1, y1, z1 = a.T
        w2, x2, y2, z2 = b.T
        return np.stack([w1 * w2 - x1 * x2 - y1 * y2 - z1 * z2, w1 * x2 + x1 * w2 + y1 * z2 - z1 * y2,
                         w1 * y2 - x1 * z2 + y1 * w2 + z1 * x2, w1 * z2 + x1 * y2 - y1 * x2 + z1 * w2], 1)
    q = np.concatenate([mul(base, unit(small)), unit(rnd)])
    mori = orientation._fromRotation(q, (c2c[0].frameA, c2c[0].frameB)).flatten()
    w_mtex = np.degrees(np.asarray(misfit(mori, p2c), float).reshape(-1))
    w_var = np.degrees(np.min(np.stack([_a(mori.angle(m)).reshape(-1) for m in c2c]), axis=0))
    assert w_mtex[:len(base)].max() < 10 and w_mtex.max() > 10          # perturbed ones close, random ones far
    assert np.allclose(w_mtex, w_var, atol=1e-4)


@pytest.mark.slow
def test_no_small_untransformed_alpha_left_on_ju04_area4():
    """item 3 (report 1752): alpha (no beta) < 1000 px by boundary + beta < 20 um by orientation on JU04 Area 4:
    every small alpha grain merged (pymtex 2026-12-09: 1512 merged, 0 left), the result says what is left."""
    from ti64app.backends import get_backend

    f = find_data("JU04", "EBSD/*Area 4*_Rescan_cleaned_cleaned.ang")
    be = get_backend("pymtex")
    h = be.load_ebsd(LoadParams(file=f, input_state="oim_cleaned"))
    try:
        rh, res = be.reconstruct(h, ReconParams(sweep=[], inclusionMaxSize=10, minParentECD=20.0,
                                                minParentHost="orientation", minChildPx=1000, minChildHost="boundary"))
        be.release(rh)
    finally:
        be.release(h)
    assert res["child_merged_grains"] > 1000 and res["child_left_small"] == 0, res
    assert res["rec_frac"] > 0.9999


@pytest.mark.slow
def test_or_check_ju04_area4_fails_and_keeps_burgers():
    f = find_data("JU04", "EBSD/*Area 4*_Rescan_cleaned_cleaned.ang")
    r = _check(f)
    reason = or_check_failure(r)
    assert reason, r
    print(f"\nJU04 Area 4: dev {r['dev_deg']:.2f} deg, misfit refined {r['misfit_median_refined_deg']:.2f} vs Burgers "
          f"{r['misfit_median_burgers_deg']:.2f} -> {reason}")
