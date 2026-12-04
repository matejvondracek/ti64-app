"""Fix 6.8.4 item 1 (report 0813): scratch repair geometry - parents along the band normal with boundaries joined
across the band, lath directions, the width profile. Synthetic grids, no backend."""
from __future__ import annotations

import numpy as np

from ti64app import scratch as sc


def _grid(w=100.0, h=60.0, step=0.5):
    xs, ys = np.meshgrid(np.arange(0, w, step), np.arange(0, h, step))
    return xs.ravel(), ys.ravel(), step


def test_band_coords_signed_offset_and_arclength():
    x = np.array([5.0, 5.0, 12.0])
    y = np.array([1.0, -2.0, 0.0])
    d, s, t, seg = sc.band_coords(x, y, [(0, 0), (10, 0)])
    assert np.allclose(d, [1, 2, 2]) and np.allclose(s, [5, 5, 10])
    assert t[0] > 0 > t[1]                                    # left of the drawing direction > 0


def test_parent_boundary_is_joined_from_entry_to_exit_point():
    """A slanted parent boundary x = 40 + (y - 20) (45 deg) crosses a horizontal band y = 30 +- 5: the filled band
    has the boundary on that same line, not along the band's middle nor as nearest-grain cells."""
    x, y, step = _grid()
    truth = np.where(x < 40 + (y - 20), 1, 2)
    line = [(0.0, 30.0), (99.5, 30.0)]
    w = 10.0
    d, s, t, _ = sc.band_coords(x, y, line)
    band = d <= w / 2
    s_st, lab = sc.edge_labels(x, y, ~band, truth, line, w, 5.0, step)
    bi = np.flatnonzero(band)
    pid = sc.fill_parents(s[bi], (t[bi] + w / 2) / w, s_st, lab, max_shift_um=3 * w)
    away = np.abs(x[bi] - (40 + (y[bi] - 20))) > 1.0           # not on the boundary itself
    assert (pid[away] == truth[bi][away]).mean() > 0.99


def test_grain_touching_one_edge_ends_at_the_band_middle():
    x, y, step = _grid()
    truth = np.ones(x.size, np.int64)
    truth[(y < 25) & (x > 45) & (x < 55)] = 3                 # a grain below the band only
    line = [(0.0, 30.0), (99.5, 30.0)]
    w = 10.0
    d, s, t, _ = sc.band_coords(x, y, line)
    band = d <= w / 2
    s_st, lab = sc.edge_labels(x, y, ~band, truth, line, w, 5.0, step)
    bi = np.flatnonzero(band)
    pid = sc.fill_parents(s[bi], (t[bi] + w / 2) / w, s_st, lab, max_shift_um=3 * w)
    assert set(np.unique(pid)) == {1, 3}
    top = t[bi] > 0.6 * w / 2                                 # the half next to the plus (upper) edge... y < 30 side
    lower = y[bi] < 30
    assert (pid[lower & (np.abs(x[bi] - 50) < 3) & (np.abs(y[bi] - 30) > 3)] == 3).all()   # fills its half
    assert (pid[~lower & (y[bi] > 31)] == 1).all()                                          # never past the middle
    assert top.any()


def test_short_runs_of_the_damaged_fringe_are_merged():
    a = np.array([1] * 20 + [7] * 2 + [1] * 20 + [2] * 30)
    out = sc._merge_short(a, 5)
    assert 7 not in out and (out[:42] == 1).all() and (out[42:] == 2).all()


def test_lath_directions_from_elongated_patches():
    rng = np.random.default_rng(0)
    x, y, step = _grid(60, 60, 0.5)
    ang = np.radians(30)
    u = x * np.cos(ang) + y * np.sin(ang)           # along the lath
    v = -x * np.sin(ang) + y * np.cos(ang)          # across
    groups = np.where((np.floor(v / 3) % 2) == 0, 5, -1)      # 1.5 um wide laths every 3 um
    groups[rng.random(x.size) < 0.02] = -1
    dirs = sc.lath_directions(x, y, groups, step)
    d = dirs[5]
    assert abs(abs(d @ np.array([np.cos(ang), np.sin(ang)])) - 1) < 0.02
    assert -1 not in dirs


def test_ray_exit_reaches_the_band_edge():
    lam = sc.ray_exit(np.array([5.0]), np.array([0.0]), np.array([0.0]), np.array([1.0]), np.array([0.0]),
                      np.array([0]), [(0, 0), (10, 0)], 4.0)
    assert np.isclose(lam[0], 2.0)
    lam = sc.ray_exit(np.array([5.0]), np.array([0.0]), np.array([1.0]), np.array([0.0]), np.array([0.0]),
                      np.array([0]), [(0, 0), (10, 0)], 4.0)
    assert np.isinf(lam[0])                                     # parallel to the band


def test_width_profile_finds_the_scratch():
    rng = np.random.default_rng(1)
    x, y, step = _grid(80, 60, 0.25)
    line = [(0.0, 30.0), (80.0, 30.0)]
    _d, _s, t, _ = sc.band_coords(x, y, line)
    iq = 100 + rng.normal(0, 3, x.size)
    iq[np.abs(t - 0.5) < 2.0] = 30 + rng.normal(0, 3, (np.abs(t - 0.5) < 2.0).sum())   # 4 um wide, 0.5 um off
    ci = np.clip(0.8 + rng.normal(0, 0.05, x.size), 0, 1)
    ci[np.abs(t - 0.5) < 2.0] = 0.1
    prof = sc.width_profile(x, y, line, {"iq": iq, "ci": ci}, half_um=15, step=step)
    assert prof["scratch_from_um"] <= -1.25 and prof["scratch_to_um"] >= 2.25
    assert 4.5 <= prof["suggested_width_um"] <= 6.5
    flat = sc.width_profile(x, y, line, {"iq": 100 + rng.normal(0, 3, x.size)}, half_um=15, step=step)
    assert flat["suggested_width_um"] is None
