"""Minimum reconstructed beta grain size (ReconParams.minParentECD, um; 0 = off, 2026-12-08): reconstructed beta
grains with a smaller ECD are merged into the parent neighbour with the longest shared boundary (pymtex, crop300)."""
from __future__ import annotations

import numpy as np
import pytest

from ti64app.backends.base import LoadParams, ReconParams
from ti64app.backends.pymtex_recon import small_parent_pairs


def test_host_is_the_parent_neighbour_with_the_longest_boundary():
    ids, phase = [1, 2, 3, 4, 5], [2, 2, 2, 1, 2]          # parent phase 2; grain 4 is untransformed alpha
    ecd = [3.0, 50.0, 40.0, 1.0, 4.0]
    gb = [[1, 2], [1, 2], [1, 3], [1, 4], [1, 4], [1, 4], [5, 4], [0, 1]]   # 1: 2 x 1.0 to grain 2, 1.5 to 3, 3 to alpha
    L = [1.0, 1.0, 1.5, 1.0, 1.0, 1.0, 2.0, 9.0]
    pairs = small_parent_pairs(ids, phase, ecd, gb, L, 2, 10.0)
    assert pairs.tolist() == [[1, 2]]                      # 5 has only an alpha neighbour and the map edge: stays
    assert small_parent_pairs(ids, phase, ecd, gb, L, 2, 2.0).size == 0
    # closest orientation: grain 3 is 2 deg from grain 1, grain 2 is 20 deg away
    mis = {(1, 2): 20.0, (1, 3): 2.0}
    pairs = small_parent_pairs(ids, phase, ecd, gb, L, 2, 10.0, lambda a, b: [mis[(x, y)] for x, y in zip(a, b)])
    assert pairs.tolist() == [[1, 3]]


def test_chains_and_cycles_of_small_grains_end_at_one_host():
    ids, phase = [1, 2, 3, 4], [2, 2, 2, 2]
    ecd = [3.0, 5.0, 50.0, 4.0]
    # 1 -> 2 (small) -> 3 (large): both into 3;  4 and 1 touch little
    gb, L = [[1, 2], [2, 3], [1, 4]], [5.0, 4.0, 1.0]
    pairs = dict(map(tuple, small_parent_pairs(ids, phase, ecd, gb, L, 2, 10.0).tolist()))
    assert pairs[1] == 3 and pairs[2] == 3
    # two small grains that only touch each other: the smaller goes into the larger
    pairs = small_parent_pairs([1, 2], [2, 2], [3.0, 5.0], [[1, 2]], [1.0], 2, 10.0)
    assert pairs.tolist() == [[1, 2]]


def test_pixel_limit_and_alpha_grains():
    """2026-12-09: the limit in pixels (minParentPx) and the same merge for untransformed alpha (small_phase)."""
    ids, phase = [1, 2, 3, 4], [2, 2, 2, 1]
    ecd, npx = [30.0, 50.0, 40.0, 1.0], [8, 900, 700, 3]
    gb, L = [[1, 2], [1, 3], [4, 3], [4, 2]], [2.0, 1.0, 3.0, 1.0]
    assert small_parent_pairs(ids, phase, ecd, gb, L, 2, 0, npx=npx, min_px=10).tolist() == [[1, 2]]
    assert small_parent_pairs(ids, phase, ecd, gb, L, 2, 0, npx=npx, min_px=10, small_phase=1).tolist() == [[4, 3]]
    assert small_parent_pairs(ids, phase, ecd, gb, L, 2, 2.0, small_phase=1).tolist() == [[4, 3]]


def test_untransformed_alpha_merged():
    """JU02 crop1000 (crop300 has a single untransformed alpha grain): small alpha grains go into a beta neighbour."""
    from pathlib import Path

    from ti64app.backends import get_backend

    f = sorted((Path(__file__).parents[2] / "data" / "test" / "crops").glob("*JU02*_crop1000.ang"))
    if not f:
        pytest.skip("missing data/test/crops/*JU02*_crop1000.ang")
    be = get_backend("pymtex")
    h = be.load_ebsd(LoadParams(file=f[0], input_state="oim_cleaned"))
    try:
        res = {}
        for k, rp in (("off", ReconParams(sweep=[])), ("px", ReconParams(sweep=[], minChildPx=50, minParentPx=200)),
                      ("ori", ReconParams(sweep=[], minChildECD=5.0, minChildHost="orientation"))):
            rh, res[k] = be.reconstruct(h, rp)
            be.release(rh)
    finally:
        be.release(h)
    assert res["off"]["child_merged_grains"] == 0
    for k in ("px", "ori"):
        assert res[k]["child_merged_grains"] > 0 and res[k]["rec_frac"] > res["off"]["rec_frac"], (k, res[k])
    assert res["px"]["min_parent_px"] == 200 and res["px"]["small_merged_grains"] > 0
    assert res["ori"]["min_child_host"] == "orientation"


def test_off_by_default_and_validated():
    assert ReconParams().minParentECD == 0.0
    with pytest.raises(ValueError):
        ReconParams(minParentECD=-1)


def test_small_parent_grains_are_merged(crop300_ju02):
    from ti64app.backends import get_backend

    be = get_backend("pymtex")
    h = be.load_ebsd(LoadParams(file=crop300_ju02, input_state="oim_cleaned"))
    out = {}
    try:
        for m, host in ((0.0, "boundary"), (10.0, "boundary"), (10.1, "orientation")):
            rh, res = be.reconstruct(h, ReconParams(sweep=[], minParentECD=m, minParentHost=host))
            out[m] = (res, be.get_recon(rh))
            be.release(rh)
    finally:
        be.release(h)
    (r0, d0), (r1, d1), (r2, d2) = out[0.0], out[10.0], out[10.1]
    assert r2["min_parent_host"] == "orientation" and r2["small_merged_grains"] > 0
    assert r0["small_merged_grains"] == 0 and r0["min_parent_ecd_um"] == 0
    assert r1["small_merged_grains"] > 0 and r1["small_merged_area_um2"] > 0
    assert r1["n_grains_all"] < r0["n_grains_all"]
    assert r1["n_grains_all"] == len(d1.grain["id"])
    # no parent grain below 10 um still touches another parent grain
    small = set(d1.grain["id"][d1.grain["ecd_um"] < 10.0].astype(int).tolist())
    g1, g2 = d1.boundary["grain1"].astype(int), d1.boundary["grain2"].astype(int)
    touch = ((g1 > 0) & (g2 > 0) & (g1 != g2))
    assert not ({int(x) for x in g1[touch]} | {int(x) for x in g2[touch]}) & small
    assert np.isclose(r1["rec_frac"], r0["rec_frac"], atol=1e-9)        # only parents merged: same alpha transformed
    # the orientation choice keeps the fit at least as good as the boundary choice (small grains go to the closest)
    assert r2["mean_fit_deg"] <= r1["mean_fit_deg"] + 0.05
