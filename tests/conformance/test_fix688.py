"""Phase 6.8 fix 8 conformance, pymtex vs MATLAB/MTEX 7.2: 'Check OR refinement' (ti64.checkOR / check_or) and the
explicit OR choice of the reconstruction.

  JU02 1000x1000 crop: both refine to an OR within 2 deg of Burgers and within 0.5 deg of each other (the two fits
      differ slightly, e.g. 0.82 vs 1.02 deg on JU02), the same number of alpha/alpha pairs within 10 %, the report
      has the same keys; orChoice 'refined' with pymtex's refined quaternion gives the same grain count in both within
      max(2, 10 %), and 'burgers' reports or_used 'burgers' without a deviation (NaN) in both.

Memory (MATLAB runs of 2026-12-08: the first attempt was stopped below 1 GB free in the refined test, peak 9.1 GB):
pymtex's check runs once per module; every map is released in `finally`, and between the backends _free() collects
garbage and quits a MATLAB engine that grew beyond 2.5 GB or when less than 4 GB RAM is free (conftest.module_cleanup).
"""
from __future__ import annotations

import numpy as np
import pytest

from tests.conftest import CROPS, _one, module_cleanup
from ti64app.backends import get_backend
from ti64app.backends.base import LoadParams, ReconParams

pytestmark = [pytest.mark.matlab]


@pytest.fixture(scope="module")
def crop1000():
    return _one(CROPS, "*JU02*_crop1000.ang")


def _be(name):
    be = get_backend(name)
    if not be.is_available():
        pytest.skip(f"{name} unavailable: {be.unavailable_reason()}")
    return be


def _free(next_uses_matlab: bool = True) -> None:
    why = module_cleanup(next_uses_matlab=next_uses_matlab)
    if why:
        print(f"\n[memory] test_fix688: {why}", flush=True)


def _check(name, crop) -> dict:
    be = _be(name)
    h = be.load_ebsd(LoadParams(file=crop, input_state="oim_cleaned"))
    try:
        return be.check_or(h, ReconParams(sweep=[]))
    finally:
        be.release(h)
        _free()


def _reconstruct(name, crop, rp) -> dict:
    be = _be(name)
    h = be.load_ebsd(LoadParams(file=crop, input_state="oim_cleaned"))
    rh = None
    try:
        rh, res = be.reconstruct(h, rp)
        return res
    finally:
        if rh is not None:
            be.release(rh)
        be.release(h)
        _free()


@pytest.fixture(scope="module")
def pymtex_check(crop1000):
    """pymtex's OR check of the crop, once per module (also gives the refined quaternion for the reconstruction)."""
    return _check("pymtex", crop1000)


def _quat_angle(a, b) -> float:
    return float(np.degrees(2 * np.arccos(min(1.0, abs(float(np.dot(np.asarray(a), np.asarray(b))))))))


def test_check_or_both_backends(crop1000, pymtex_check):
    a, b = pymtex_check, _check("matlab", crop1000)
    assert set(a) >= {"dev_deg", "refined_quat", "burgers_quat", "n_pairs_c2c", "n_pairs_p2c", "refined", "burgers"}
    assert set(b) >= set(a) - {"beta_added", "n_child_grains"}
    assert 0 < a["dev_deg"] < 2 and 0 < b["dev_deg"] < 2
    assert abs(a["dev_deg"] - b["dev_deg"]) < 0.5
    assert abs(a["n_pairs_c2c"] - b["n_pairs_c2c"]) <= 0.1 * max(a["n_pairs_c2c"], b["n_pairs_c2c"])
    # same Burgers reference (up to the quaternion sign) and parallel-plane vectors of unit length
    assert _quat_angle(a["burgers_quat"], b["burgers_quat"]) < 0.01
    for r in (a, b):
        assert np.linalg.norm(r["refined"]["plane_parent_xyz"]) == pytest.approx(1, abs=1e-3)


@pytest.mark.parametrize("choice", ["burgers", "refined"])
def test_reconstruct_with_the_chosen_or(crop1000, pymtex_check, choice):
    q = pymtex_check["refined_quat"] if choice == "refined" else None
    rp = ReconParams(sweep=[], orChoice=choice, orQuat=q)
    a = _reconstruct("pymtex", crop1000, rp)
    b = _reconstruct("matlab", crop1000, rp)
    assert a["or_used"] == b["or_used"] == choice
    if choice == "burgers":
        assert not (a["or_dev_deg"] > 1e-6) and not (b["or_dev_deg"] > 1e-6)     # NaN: no refinement ran
    else:
        assert a["or_dev_deg"] == pytest.approx(b["or_dev_deg"], abs=0.01)
        assert _quat_angle(a["or_quat"], b["or_quat"]) < 0.05
    assert abs(a["n_grains_min_ecd"] - b["n_grains_min_ecd"]) <= max(2, 0.1 * b["n_grains_min_ecd"])


@pytest.mark.parametrize("host", ["boundary", "orientation"])
def test_minimum_beta_grain_size_both_backends(crop1000, host):
    """minParentECD 10 um (2026-12-08): both backends merge the small beta grains into a neighbour (by boundary or by
    orientation); merged-grain and grain counts within max(3, 15 %), the same reconstructed fraction within 0.002."""
    rp = ReconParams(sweep=[], minParentECD=10.0, minParentHost=host)
    a = _reconstruct("pymtex", crop1000, rp)
    b = _reconstruct("matlab", crop1000, rp)
    assert a["min_parent_host"] == b["min_parent_host"] == host
    assert a["small_merged_grains"] > 0 and b["small_merged_grains"] > 0
    for k in ("small_merged_grains", "n_grains_all"):
        assert abs(a[k] - b[k]) <= max(3, 0.15 * max(a[k], b[k])), (k, a[k], b[k])
    assert abs(a["rec_frac"] - b["rec_frac"]) < 0.002


@pytest.mark.parametrize("host", ["boundary", "orientation"])
def test_minimum_alpha_and_pixel_size_both_backends(crop1000, host):
    """2026-12-09: untransformed alpha grains < 5 um merged into a beta neighbour, beta grains < 200 px merged; counts
    within max(3, 15 %), reconstructed fraction within 0.005."""
    rp = ReconParams(sweep=[], minChildECD=5.0, minChildHost=host, minParentPx=200)
    a = _reconstruct("pymtex", crop1000, rp)
    b = _reconstruct("matlab", crop1000, rp)
    for k in ("child_merged_grains", "small_merged_grains", "n_grains_all"):
        assert a[k] > 0 and b[k] > 0
        assert abs(a[k] - b[k]) <= max(3, 0.15 * max(a[k], b[k])), (k, a[k], b[k])
    assert abs(a["rec_frac"] - b["rec_frac"]) < 0.005
