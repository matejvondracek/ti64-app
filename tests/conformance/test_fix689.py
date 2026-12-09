"""Phase 6.8 fix 9 item 2 conformance, pymtex vs MATLAB/MTEX 7.2: the OR check's fit numbers and failure verdict.

  JU02 1000x1000 crop: both refine to about 1 deg, the refined OR fits the alpha/alpha boundaries better than Burgers
      in both (not failed), the median misfits agree within 0.3 deg (same pairs, same definition: checkOR.m orMisfit
      = pymtex misfit, tests/unit/test_fix689.py).
  JU04 Area 4 (full map, slow): the refinement fails in both (pymtex 2026-12-09: refined 2.9 deg from Burgers with a
      larger median misfit, 2.78 vs 2.44 deg) -> "OR refinement failed - Burgers kept".

Memory: one map per backend at a time, released in `finally`; _free() between the backends (conftest.module_cleanup).
"""
from __future__ import annotations

import pytest

from tests.conftest import CROPS, _one, find_data, module_cleanup
from ti64app import service  # noqa: F401  (imports the ops in the right order)
from ti64app.backends import get_backend
from ti64app.backends.base import OR_MISFIT_KEYS, LoadParams, ReconParams
from ti64app.ops_recon import or_check_failure

pytestmark = [pytest.mark.matlab]


def _check(name, path) -> dict:
    be = get_backend(name)
    if not be.is_available():
        pytest.skip(f"{name} unavailable: {be.unavailable_reason()}")
    h = be.load_ebsd(LoadParams(file=path, input_state="oim_cleaned"))
    try:
        return be.check_or(h, ReconParams(sweep=[]))
    finally:
        be.release(h)
        why = module_cleanup(next_uses_matlab=True)
        if why:
            print(f"\n[memory] test_fix689: {why}", flush=True)


def test_or_check_fit_both_backends_ju02_crop():
    crop = _one(CROPS, "*JU02*_crop1000.ang")
    a, b = _check("pymtex", crop), _check("matlab", crop)
    for r in (a, b):
        assert set(OR_MISFIT_KEYS) <= set(r), sorted(r)
        assert 0.3 < r["dev_deg"] < 2.0 and or_check_failure(r) == "", r
    assert abs(a["misfit_median_burgers_deg"] - b["misfit_median_burgers_deg"]) < 0.3
    assert abs(a["misfit_median_refined_deg"] - b["misfit_median_refined_deg"]) < 0.3


@pytest.mark.slow
def test_or_check_fails_on_ju04_area4_both_backends():
    f = find_data("JU04", "EBSD/*Area 4*_Rescan_cleaned_cleaned.ang")
    for name in ("pymtex", "matlab"):
        r = _check(name, f)
        reason = or_check_failure(r)
        print(f"\n{name}: dev {r['dev_deg']:.2f} deg, misfit refined {r.get('misfit_median_refined_deg')} vs "
              f"Burgers {r.get('misfit_median_burgers_deg')} -> {reason or 'not failed'}")
        assert reason, (name, r)
