"""Fix 6.8.2 (pymtex) on the JU02 1000x1000 crop: untransformed-alpha display (item 1), second voting round (item 2),
filled reconstruction noise (item 11). MATLAB / full-map checks: tests/conformance/test_fix682.py."""
import json

import numpy as np
import pytest
from PIL import Image

from tests.conftest import CROPS, sample_params
from ti64app import service
from ti64app.backends.base import (RECON_FILLED, RECON_REMOVED, RECON_TRANSFORMED, RECON_UNTRANSFORMED, RenderSpec,
                                   apply_not_indexed, override_rgb, solid_legend)
from ti64app.layers import LayerParams, get_layer, recon_display

MAP = "JU02_c1000"


@pytest.fixture(scope="module")
def chain(tmp_path_factory):
    f = sorted(CROPS.glob("*JU02*_crop1000.ang"))
    if not f:
        pytest.skip("crops missing (python scripts/make_crops.py)")
    from ti64app.project import Project

    p = Project.create("recon682", base=tmp_path_factory.mktemp("proj"))
    service.run(p, "sample.set", sample_params(f[0], MAP, 270.0))
    service.run(p, "ebsd.load", {"map_id": MAP})
    service.run(p, "recon.run", {"map_id": MAP, "params": {"orMode": "burgers"}})
    service.run(p, "recon.run", {"map_id": MAP, "params": {"orMode": "burgers", "reconsider": True,
                                                           "reconsiderThreshold": 5.0}})
    return p


def _runs(p):
    return [s for s in p.recipe().steps if s.op == "recon.run"]


def _npz(p, s, name):
    with np.load(p.root / s.outputs[name].path, allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


def _summary(p, s):
    return json.loads((p.root / s.outputs["summary"].path).read_text(encoding="utf-8"))


def test_removed_noise_is_filled_from_its_grain(chain):
    s0 = _runs(chain)[0]
    pm = _npz(chain, s0, "ebsd")
    st = pm["prop_recon_state"].astype(int)
    sm = _summary(chain, s0)
    f = st == RECON_FILLED
    assert f.sum() > 0 and sm["state_counts"]["filled_noise"] == int(f.sum())
    # n_noise_px also counts the removed not-indexed voids (they stay not indexed)
    assert sm["state_counts"]["filled_noise"] + sm["state_counts"]["removed_noise"] <= sm["n_noise_px"]
    pg = pm["prop_parent_grain"]
    assert (pg[f] > 0).all()                                     # parent grain of the grain it lies in
    assert np.isfinite(pm["quat"][f]).all()
    beta = pm["phase"][st == RECON_TRANSFORMED][0]
    assert (pm["phase"][f] == beta).all()
    assert np.isnan(pm["prop_recon_fit"][f]).all()               # no fit for noise
    assert "untransformed_pct" in sm and 0 <= sm["untransformed_pct"] < 100
    # the same orientation as a reconstructed neighbour (a parent orientation of its grain)
    rd = _npz(chain, s0, "recon")
    ids = rd["grain_id"]
    assert np.isin(pg[f], ids).all()


def test_grain_statistics_unchanged_by_fill(chain):
    """grain_shape / variant statistics ignore the filled pixels: same caliper table as without them."""
    from ti64app.modules.recon_analysis import grain_shape
    from ti64app.backends.base import ReconData

    s0 = _runs(chain)[0]
    pm = _npz(chain, s0, "ebsd")
    rd = ReconData.from_arrays(_npz(chain, s0, "recon"))
    st = pm["prop_recon_state"].astype(int)
    pg0 = np.where(st == RECON_FILLED, 0, pm["prop_parent_grain"])
    bd = chain.sample(MAP).build_direction.unit_vector
    a = grain_shape(pm["x"], pm["y"], pg0, rd.grain, bd, 0.2, 1, 5.0)["table"]
    c = grain_shape(pm["x"], pm["y"], pm["prop_parent_grain"], rd.grain, bd, 0.2, 1, 5.0)["table"]
    b = _npz(chain, s0, "grain_table")
    for k in a:
        np.testing.assert_allclose(np.asarray(a[k], float), np.asarray(b[k], float), equal_nan=True)
    assert any(not np.allclose(np.asarray(c[k], float), np.asarray(b[k], float), equal_nan=True) for k in c)


def test_second_round_counts_and_off_by_default(chain):
    s0, s1 = _runs(chain)
    a, b = _summary(chain, s0), _summary(chain, s1)
    assert a.get("reconsider") is False and "reconsider_grains" not in a
    assert b["reconsider"] is True
    assert b["reconsider_grains"] >= 0 and b["reconsider_px"] >= 0
    assert b["state_counts"]["untransformed_alpha"] <= a["state_counts"]["untransformed_alpha"]
    assert b["reconsider_child_grains_after"] <= b["reconsider_child_grains_before"]


@pytest.mark.parametrize("choice", ["grey", "black", "white", "transparent", "alpha_ipf"])
def test_untransformed_display_choices(chain, choice):
    s0 = _runs(chain)[0]
    st = _npz(chain, s0, "ebsd")["prop_recon_state"].astype(int)
    u = st == RECON_UNTRANSFORMED
    if not u.any():
        pytest.skip("no untransformed alpha in the crop")
    L = get_layer(chain, MAP, LayerParams(kind="parent_ipf", recon=s0.id, untransformed=choice))
    c = L.colors[u]
    if choice == "transparent":
        assert (c[:, 3] == 0).all()
    elif choice == "alpha_ipf":
        assert (c[:, 3] == 255).all() and len(np.unique(c[:, :3], axis=0)) > 3
    else:
        want = {"grey": 153, "black": 0, "white": 255}[choice]
        assert (c[:, 3] == 255).all() and (c[:, :3] == want).all()
    labels = [l for l, _ in L.info["legend"]]
    assert any("untransformed" in l for l in labels)


@pytest.mark.parametrize("kind", ["recon_fit", "variant", "packet"])
def test_untransformed_grey_in_every_recon_map(chain, kind):
    s0 = _runs(chain)[0]
    st = _npz(chain, s0, "ebsd")["prop_recon_state"].astype(int)
    u = st == RECON_UNTRANSFORMED
    L = get_layer(chain, MAP, LayerParams(kind=kind, recon=s0.id))
    assert (L.colors[u][:, :3] == 153).all()                    # grey = the Settings default
    f = st == RECON_FILLED
    if kind != "recon_fit":                                      # variant of its own measurement in its grain
        assert (L.colors[f][:, 3] == 255).mean() > 0.9


def test_unfilled_option_draws_not_indexed(chain):
    s0 = _runs(chain)[0]
    st = _npz(chain, s0, "ebsd")["prop_recon_state"].astype(int)
    f = st == RECON_FILLED
    on = get_layer(chain, MAP, LayerParams(kind="parent_ipf", recon=s0.id, ni_color="black"))
    off = get_layer(chain, MAP, LayerParams(kind="parent_ipf", recon=s0.id, ni_color="black", filled_noise=False))
    assert (on.colors[f][:, :3] != 0).any(axis=1).mean() > 0.9
    assert (off.colors[f][:, :3] == 0).all()


def test_recon_figure_with_choice(chain):
    s0 = _runs(chain)[0]
    out = service.run(chain, "recon.figure", {"map_id": MAP, "kind": "parent_ipf", "recon": s0.id,
                                             "untransformed": "black"})
    meta = json.loads((chain.root / out.outputs["meta"].path).read_text(encoding="utf-8"))
    assert meta["recon_display"]["untransformed"] == "black"
    assert Image.open(chain.root / out.outputs["figure"].path).size[0] > 100


def test_recon_display_helper_and_overrides():
    st = np.array([2, 3, 5, 0, 3])
    spec = RenderSpec(rgb=np.array([[1, 0, 0], [np.nan] * 3, [0, 1, 0], [np.nan] * 3, [np.nan] * 3], float))
    spec.ni_mask, spec.ni_rgb = st == 0, (1.0, 1.0, 1.0)
    d = recon_display(spec, st, "parent_ipf", "black", False)
    assert d["untransformed_px"] == 2 and d["filled_px"] == 1 and not d["filled_noise"]
    rgba = apply_not_indexed(np.zeros((5, 4), np.uint8), spec)
    assert (rgba[[1, 4], :3] == 0).all() and (rgba[2, :3] == 255).all()          # filled shown as not indexed
    assert np.isnan(override_rgb(np.ones((5, 3)), RenderSpec(px_clear=np.array([0, 1, 0, 0, 0], bool)))[1]).all()
    assert all(c is not None for _, c in solid_legend(spec.legend))
