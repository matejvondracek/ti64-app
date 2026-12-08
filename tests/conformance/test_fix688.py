"""Phase 6.8 fix 8 conformance, pymtex vs MATLAB/MTEX 7.2: 'Check OR refinement' (ti64.checkOR / check_or) and the
explicit OR choice of the reconstruction.

  JU02 1000x1000 crop: both refine to an OR within 2 deg of Burgers and within 0.5 deg of each other (the two fits
      differ slightly, e.g. 0.82 vs 1.02 deg on JU02), the same number of alpha/alpha pairs within 10 %, the report
      has the same keys; orChoice 'refined' with pymtex's refined quaternion gives the same grain count in both within
      max(2, 10 %), and 'burgers' reports or_used 'burgers' without a deviation (NaN) in both.
"""
from __future__ import annotations

import numpy as np
import pytest

from tests.conftest import CROPS, _one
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


def _quat_angle(a, b) -> float:
    return float(np.degrees(2 * np.arccos(min(1.0, abs(float(np.dot(np.asarray(a), np.asarray(b))))))))


def test_check_or_both_backends(crop1000):
    out = {}
    for name in ("pymtex", "matlab"):
        be = _be(name)
        h = be.load_ebsd(LoadParams(file=crop1000, input_state="oim_cleaned"))
        out[name] = be.check_or(h, ReconParams(sweep=[]))
        be.release(h)
    a, b = out["pymtex"], out["matlab"]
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
def test_reconstruct_with_the_chosen_or(crop1000, choice):
    pa = _be("pymtex")
    h = pa.load_ebsd(LoadParams(file=crop1000, input_state="oim_cleaned"))
    q = pa.check_or(h, ReconParams(sweep=[]))["refined_quat"] if choice == "refined" else None
    pa.release(h)
    rp = ReconParams(sweep=[], orChoice=choice, orQuat=q)
    res = {}
    for name in ("pymtex", "matlab"):
        be = _be(name)
        h = be.load_ebsd(LoadParams(file=crop1000, input_state="oim_cleaned"))
        rh, res[name] = be.reconstruct(h, rp)
        be.release(rh)
        be.release(h)
    a, b = res["pymtex"], res["matlab"]
    assert a["or_used"] == b["or_used"] == choice
    if choice == "burgers":
        assert not (a["or_dev_deg"] > 1e-6) and not (b["or_dev_deg"] > 1e-6)     # NaN: no refinement ran
    else:
        assert a["or_dev_deg"] == pytest.approx(b["or_dev_deg"], abs=0.01)
        assert _quat_angle(a["or_quat"], b["or_quat"]) < 0.05
    assert abs(a["n_grains_min_ecd"] - b["n_grains_min_ecd"]) <= max(2, 0.1 * b["n_grains_min_ecd"])
