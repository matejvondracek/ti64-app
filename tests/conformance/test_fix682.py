"""Fix 6.8.2 conformance, pymtex vs MATLAB/MTEX 7.2: filled reconstruction noise (item 11) and the optional second
voting round for untransformed alpha (item 2, 'reconsider').

  JU02 1000x1000 crop (ideal Burgers in both, as test_phase3): states incl. filled noise equal on >= 99.9 % of
      pixels, with the second round on and off; second-round counts within max(3, 15 %).
  JU02 full map (slow): MATLAB with the Research Assignment 1 deg OR rule and the option OFF stays at the Research Assignment
      reference (47 grains >= 5 um, ECD area-weighted 93.9 um; docs/beta_reconstruction_method.md); the fill does
      not change these numbers (they come from the parent grains). pymtex as test_phase3_full.
  JU04_area1 (raw APEX export, slow): option off and on in both backends: reconstructed fraction within 0.015 (the
      raw map differs by 0.011 already with the option off), the same gain from the second round (within 0.01),
      second-round counts within max(3, 15 %), untransformed and filled pixels close.
"""
from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from tests.conftest import find_data
from ti64app.backends import get_backend
from ti64app.backends.base import RECON_FILLED, RECON_UNTRANSFORMED, LoadParams, ReconParams

pytestmark = [pytest.mark.matlab]
REPO = Path(__file__).resolve().parents[2]


def _be(name):
    be = get_backend(name)
    if not be.is_available():
        pytest.skip(f"{name} unavailable: {be.unavailable_reason()}")
    return be


def _run(name, f, rp, state="oim_cleaned", names=None):
    be = _be(name)
    h = be.load_ebsd(LoadParams(file=f, input_state=state, **({"phase_names": names} if names else {})))
    rh, res = be.reconstruct(h, rp)
    st = be.get_ebsd(rh).props["recon_state"].astype(int)
    be.release(rh)
    be.release(h)
    return res, st


@pytest.mark.parametrize("reconsider", [False, True])
def test_crop_states_and_second_round(crop1000, reconsider):
    rp = ReconParams(orMode="burgers", sweep=[], reconsider=reconsider)
    (a, sa), (b, sb) = _run("pymtex", crop1000, rp), _run("matlab", crop1000, rp)
    assert np.mean(sa == sb) >= 0.999
    fa, fb = sa == RECON_FILLED, sb == RECON_FILLED
    assert fa.sum() > 0 and abs(int(fa.sum()) - int(fb.sum())) <= max(10, 0.01 * fa.sum())
    assert a["reconsider"] is reconsider and b["reconsider"] is reconsider
    if reconsider:
        for k in ("reconsider_grains", "reconsider_px"):
            assert abs(a[k] - b[k]) <= max(3, 0.15 * max(a[k], b[k])), (k, a[k], b[k])
    assert abs(a["n_grains_min_ecd"] - b["n_grains_min_ecd"]) <= max(2, 0.1 * b["n_grains_min_ecd"])


def _full():
    from tests.conftest import reference_file

    return reference_file("*JU02*.ang")           # <data_dir>/reference/JU (Research Assignment reference)


@pytest.mark.slow
def test_ju02_full_matlab_reference_option_off():
    # the Research Assignment rule: refined OR used when <= 1 deg from Burgers (recorded as a legacy OR choice)
    r, st = _run("matlab", _full(), ReconParams(sweep=[], orMode="limit", orMaxDev=1.0))
    assert r["reconsider"] is False
    assert r["or_used"] == "refined"
    assert r["n_grains_min_ecd"] == pytest.approx(47, abs=3)
    assert r["ecd_aw_um"] == pytest.approx(93.9, rel=0.03)
    assert (st == RECON_FILLED).sum() > 0


@pytest.mark.slow
def test_ju02_full_pymtex_option_off_unchanged():
    r, st = _run("pymtex", _full(), ReconParams(sweep=[]))
    assert r["n_grains_min_ecd"] == pytest.approx(53, abs=3) and r["mean_fit_deg"] == pytest.approx(3.566, abs=0.03)
    assert (st == RECON_FILLED).sum() > 0


@pytest.mark.slow
def test_ju04_area1_second_round():
    from ti64app.phases import for_file, load_names

    # written for the Hough export JU04_area1.ang (missing): its reindexed raw map (same scan) instead;
    # the measured numbers below are of the Hough map, the asserted tolerances compare the two backends
    f = find_data("JU04", "EBSD/JU04_area1.ang", "EBSD/*Area 1_OIM Map 1_Rescan.ang")
    names = load_names(for_file(f))
    out = {}
    for rc in (False, True):
        rp = ReconParams(sweep=[], orMode="burgers", reconsider=rc)
        out[rc] = (_run("pymtex", f, rp, "raw", names), _run("matlab", f, rp, "raw", names))
    (a0, s_a0), (b0, s_b0) = out[False]
    (a, sa), (b, sb) = out[True]
    # measured 2026-12-01: the raw map already differs by 0.011 with the option off (pymtex 0.375, MATLAB 0.386);
    # the second round adds the same in both (+0.024 / +0.027, 2 grains / 6 px, untransformed 161 -> 155 px)
    assert abs(a0["rec_frac"] - b0["rec_frac"]) <= 0.015 and abs(a["rec_frac"] - b["rec_frac"]) <= 0.015
    assert abs((a["rec_frac"] - a0["rec_frac"]) - (b["rec_frac"] - b0["rec_frac"])) <= 0.01
    for k in ("reconsider_grains", "reconsider_px"):
        assert abs(a[k] - b[k]) <= max(3, 0.15 * max(a[k], b[k])), (k, a[k], b[k])
    ua, ub = int((sa == RECON_UNTRANSFORMED).sum()), int((sb == RECON_UNTRANSFORMED).sum())
    assert abs(ua - ub) <= max(50, 0.15 * max(ua, ub)), (ua, ub)
    assert ua <= int((s_a0 == RECON_UNTRANSFORMED).sum()) and ub <= int((s_b0 == RECON_UNTRANSFORMED).sum())
    fa, fb = int((sa == RECON_FILLED).sum()), int((sb == RECON_FILLED).sum())
    assert abs(fa - fb) <= max(50, 0.01 * fa)
