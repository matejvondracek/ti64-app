"""Phase 6.8 fix 8 (pymtex, runs in the box): the user decides the orientation relationship (OR check step, choice,
outdated check -> Burgers, legacy steps, MCP refusal above 5 deg), scratch repair keeps measured points that fit,
repeated cleanup / load steps replace each other, the feedback draft, a missing map file never errors."""
from __future__ import annotations

import json

import numpy as np
import pytest

from tests.conftest import sample_params
from ti64app import service

MID = "JU02_c300"


def _load(project, f):
    service.run(project, "sample.set", sample_params(f))
    return service.apply(project, "ebsd.load", {"map_id": MID})


def _summary(project, step, key="summary"):
    return json.loads((project.root / step.outputs[key].path).read_text(encoding="utf-8"))


# ---- OR description (app-side math) ----------------------------------------------------------------------------
def test_or_description_of_ideal_burgers_is_exact():
    from ti64app.ops_recon import or_description

    d = or_description({"refined": {"plane_parent_xyz": [0, -1, -1], "dir_parent_xyz": [1, -1, 1]}})
    assert d["plane_dev_deg"] == pytest.approx(0, abs=1e-6) and d["dir_dev_deg"] == pytest.approx(0, abs=1e-6)
    assert d["plane_hkl"] == [1, 1, 0] and d["dir_uvw"] == [-1, 1, -1]
    tilt = np.radians(2.0)
    d2 = or_description({"refined": {"plane_parent_xyz": [np.cos(tilt), np.cos(tilt), np.sqrt(2) * np.sin(tilt)],
                                     "dir_parent_xyz": [-1, 1, -1]}})
    assert d2["plane_dev_deg"] == pytest.approx(2.0, abs=1e-3)


def test_legacy_or_params_are_kept_and_new_default_is_burgers():
    from ti64app.backends.base import ReconParams

    assert ReconParams().orChoice == "burgers"
    old = ReconParams.model_validate({"orMode": "limit", "orMaxDev": 1.0})
    assert old.orChoice == "legacy" and old.orMode == "limit"
    assert ReconParams.model_validate({"orChoice": "refined", "orMode": "limit"}).orChoice == "refined"


# ---- OR check, choice, outdated check ------------------------------------------------------------------------------
def test_or_check_choice_and_fallback(project, crop300_ju02):
    from ti64app.ops_recon import or_check_status

    _load(project, crop300_ju02)
    chk = service.apply(project, "recon.or_check", {"map_id": MID})
    rep = _summary(project, chk, "or_check")
    assert rep["backend"] == "pymtex" and 0 < rep["dev_deg"] < 5 and rep["recommended"] == "refined"
    assert rep["n_pairs_c2c"] > 100 and len(rep["refined_quat"]) == 4
    assert "(0001)α ∥" in rep["refined_or"]["text"]
    assert or_check_status(project, MID, {"segAngle": 1.5})["state"] == "current"
    assert "segAngle" in or_check_status(project, MID, {"segAngle": 2.0})["why"]

    r1 = service.apply(project, "recon.run", {"map_id": MID, "params": {"orChoice": "refined"}})
    s1 = _summary(project, r1)
    assert r1.params["params"]["orCheck"] == chk.id and r1.params["params"]["orQuat"] == rep["refined_quat"]
    assert s1["or_used"] == "refined" and s1["or_dev_deg"] == pytest.approx(rep["dev_deg"], abs=1e-6)
    assert len(s1["or_quat"]) == 4

    r2 = service.apply(project, "recon.run", {"map_id": MID, "params": {"orChoice": "burgers"}})
    assert _summary(project, r2)["or_used"] == "burgers"

    # a second check replaces the first one (one check per map)
    chk2 = service.apply(project, "recon.or_check", {"map_id": MID})
    assert [s.id for s in project.recipe().steps if s.op == "recon.or_check"] == [chk2.id]

    # a cleanup makes the check outdated: a refined choice falls back to Burgers with a notice
    service.apply(project, "ebsd.clean", {"map_id": MID, "operation": "ci_threshold", "params": {"ci_threshold": 0.05}})
    st = or_check_status(project, MID)
    assert st["state"] == "outdated" and "map changed" in st["why"]
    service.pop_notices()
    r3 = service.apply(project, "recon.run", {"map_id": MID, "params": {"orChoice": "refined"}})
    assert r3.params["params"]["orChoice"] == "burgers" and _summary(project, r3)["or_used"] == "burgers"
    assert any("Refined OR not used" in n for n in service.pop_notices())


def test_legacy_step_replays_unchanged(project, crop300_ju02):
    _load(project, crop300_ju02)
    r = service.apply(project, "recon.run", {"map_id": MID, "params": {"orMode": "limit", "orMaxDev": 0.5}})
    s = _summary(project, r)
    assert r.params["params"]["orChoice"] == "legacy" and r.params["params"]["orMode"] == "limit"
    assert s["or_used"] == ("refined" if s["or_dev_deg"] <= 0.5 else "burgers")
    assert "recorded before the explicit OR choice" in s["or_rule"]


def test_mcp_refuses_refined_or_above_5deg_without_confirmation(project, crop300_ju02, monkeypatch):
    from ti64app import mcp_server, ops_recon

    _load(project, crop300_ju02)
    monkeypatch.setattr(mcp_server, "_project", lambda name: project)
    out = mcp_server.reconstruct_beta(project.name, MID, or_choice="refined")
    assert "run check_or_refinement first" in out["error"]
    chk = mcp_server.check_or_refinement(project.name, MID)
    assert chk["report"]["dev_deg"] > 0
    monkeypatch.setattr(ops_recon, "OR_WARN_DEG", 0.01)              # every refined OR is "far" now
    out = mcp_server.reconstruct_beta(project.name, MID, or_choice="refined")
    assert "ask whether to use it anyway" in out["error"] and out["dev_deg"] == chk["report"]["dev_deg"]
    ok = mcp_server.reconstruct_beta(project.name, MID, or_choice="refined", refined_above_5deg_confirmed=True)
    assert ok["summary"]["or_used"] == "refined"


# ---- B8: repeated cleanup / load steps replace each other ----------------------------------------------------------
def test_repeated_cleanup_and_load_replace(project, crop300_ju02):
    _load(project, crop300_ju02)
    for thr in (0.05, 0.1):
        service.apply(project, "ebsd.clean", {"map_id": MID, "operation": "ci_threshold",
                                               "params": {"ci_threshold": thr}})
    cl = [s for s in project.recipe().steps if s.op == "ebsd.clean"]
    assert len(cl) == 1 and cl[0].params["params"]["ci_threshold"] == 0.1
    service.apply(project, "ebsd.load", {"map_id": MID})
    steps = project.recipe().steps
    assert len([s for s in steps if s.op == "ebsd.load"]) == 1
    assert len([s for s in steps if s.op == "ebsd.clean"]) == 1


# ---- B7: scratch repair keeps measured points that fit -------------------------------------------------------------
def test_damaged_points_rule():
    from ti64app.ops_repair import ScratchRepairParams, damaged_points

    M = {"phase": np.array([1, 0, 1, 1, 1, 1]), "prop_ci": np.array([0.5, 0.5, 0.05, 0.5, 0.5, 0.5])}
    R = {"prop_recon_fit": np.array([1.0, 1.0, 1.0, 9.0, np.nan, 1.0])}
    pg = np.array([3, 3, 3, 3, 3, 0])
    p = ScratchRepairParams(map_id="m", polyline=[(0, 0), (1, 1)], width_um=2.0, ci_min=0.1)
    assert damaged_points(M, R, pg, p).tolist() == [False, True, True, True, False, True]


def test_scratch_repair_old_steps_keep_their_method():
    from ti64app.ops_repair import ScratchRepairParams

    assert ScratchRepairParams(map_id="m", polyline=[(0, 0), (1, 1)], width_um=2.0).only_damaged is True
    old = ScratchRepairParams.model_validate({"map_id": "m", "polyline": [(0, 0), (1, 1)], "width_um": 2.0,
                                              "method": "normal_parents+lath_alpha"})
    assert old.only_damaged is False


# ---- B11 / B12 ----------------------------------------------------------------------------------------------------
def test_feedback_placeholder_depends_on_type():
    from ti64app.gui import shell

    assert set(shell.FEEDBACK_PLACEHOLDER) >= {"bug", "idea", "question"}
    assert len({shell.FEEDBACK_PLACEHOLDER[k] for k in ("bug", "idea", "question")}) == 3


def test_missing_map_file_is_a_friendly_error(project, tmp_path, crop300_ju02):
    import shutil

    f = tmp_path / "gone.ang"
    shutil.copy(crop300_ju02, f)
    service.run(project, "sample.set", sample_params(f))
    f.unlink()
    with pytest.raises(service.MapFileMissing, match="Find missing") as ei:
        service.apply(project, "ebsd.load", {"map_id": MID})
    assert ei.value.map_id == MID


def test_matlab_results_have_the_pymtex_shape(monkeypatch):
    """MATLAB returns the OR quaternion as 1x4 and checkOR's n_noise_px: both reach Python like pymtex's (MATLAB run
    2026-12-08: nested or_quat broke the OR comparison and compare_backends)."""
    from ti64app.backends.base import ReconParams
    from ti64app.backends.matlab_backend import MatlabBackend

    be = MatlabBackend.__new__(MatlabBackend)
    monkeypatch.setattr(MatlabBackend, "_num", staticmethod(lambda a: a))
    q = [[0.88, -0.11, 0.36, 0.28]]
    rec = {"or_quat": q, "or_used": "refined", "sweep": [], "mis_share": [1.0], "fit_quantiles": [1.0, 2.0],
           "n_noise_px": 3.0, "n_child_grains": 4.0, "n_grains_min_ecd": 5.0, "n_grains_all": 6.0}
    chk = {"dev_deg": 0.9, "refined_quat": q, "burgers_quat": q, "n_pairs_c2c": 10.0, "n_pairs_p2c": 2.0,
           "refined_plane_xyz": [[0.2129, 0, 0]], "refined_dir_xyz": [[0, 1, 0]], "burgers_plane_xyz": [[1, 0, 0]],
           "burgers_dir_xyz": [[0, 1, 0]], "seconds": 1.0, "beta_added": False, "n_child_grains": 4.0,
           "n_noise_px": 3.0}
    monkeypatch.setattr(MatlabBackend, "call", lambda self, fn, *a, nargout=1: ("r1", rec) if fn == "ti64.reconstruct"
                        else chk)
    from ti64app.backends.base import EBSDHandle

    h = EBSDHandle("matlab", "h1", 10)
    _rh, out = be.reconstruct(h, ReconParams(sweep=[]))
    assert out["or_quat"] == q[0]
    c = be.check_or(h, ReconParams(sweep=[]))
    assert c["n_noise_px"] == 3 and c["refined_quat"] == q[0]
    assert c["refined"]["plane_parent_xyz"] == [1.0, 0.0, 0.0]          # lattice units (1/c) -> unit vector


def test_or_check_vectors_are_unit_vectors(crop300_ju02):
    """MATLAB run 2026-12-08: Miller.xyz is in lattice units (plane 1/c = 0.213); both backends return unit vectors."""
    from ti64app.backends import get_backend
    from ti64app.backends.base import LoadParams, ReconParams

    be = get_backend("pymtex")
    h = be.load_ebsd(LoadParams(file=crop300_ju02, input_state="oim_cleaned"))
    try:
        r = be.check_or(h, ReconParams(sweep=[]))
    finally:
        be.release(h)
    for k in ("refined", "burgers"):
        for v in ("plane_parent_xyz", "dir_parent_xyz"):
            assert np.linalg.norm(r[k][v]) == pytest.approx(1, abs=1e-6), (k, v)
