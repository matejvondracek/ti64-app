"""Phase 6.6 fix 4 on the real data (slow; every sample folder of the read-only data folder, G:/SEM_data in the box;
tests skip naming the missing file): APEX phase names in both backends, PRIAS exports, hex .up2 with padding patterns
+ scan-ID pairing. The original Hough exports JU04_area1-4.ang are missing (their PRIAS exports JU04_areaN_prias.txt
are there); the .up2 files pair with the reindexed 'MVH1_JU04_Area n_OIM Map n_Rescan.ang' maps (same scan ID)."""
from __future__ import annotations

import json

import numpy as np
import pytest

from tests.conftest import data_files, data_samples, find_data
from ti64app.io import prias, up2

pytestmark = pytest.mark.slow
NEW = [f for s in data_samples() for f in data_files(s, "EBSD/*.ang")]      # every sample (JU02 ... JU09)
SMALL = [f for f in NEW if f.stat().st_size < 40e6]          # the large maps only in the script run
UP2 = {"Area 1": "MVH1_JU04_Area 1_OIM Map 1_Rescan.ang", "Area 2": "MVH1_JU04_Area 2_OIM Map 2_Rescan.ang"}


@pytest.mark.parametrize("backend", ["pymtex", pytest.param("matlab", marks=pytest.mark.matlab)])
@pytest.mark.parametrize("ang", SMALL, ids=[f.stem for f in SMALL])
def test_apex_ang_loads_with_canonical_phases(ang, backend, project):
    """'Ti (Titanium, alpha/beta)' -> 'Ti (alpha)' / 'Ti (beta)' by symmetry; single-phase maps are phase 1 (MATLAB
    used to return phase 0 = not indexed); input state suggested from the name (data/JU04, JU06 now also hold the
    OIM-cleaned '_cleaned_cleaned' exports, fix 6.8.5); map id made by the app from the file name (no spaces)."""
    from ti64app import service
    from ti64app.backends import get_backend
    from ti64app.sample import map_id_from_file, suggest_input_state

    be = get_backend(backend)
    if not be.is_available():
        pytest.skip(be.unavailable_reason())
    state = "oim_cleaned" if "cleaned" in ang.stem.lower() else "raw"
    assert suggest_input_state(ang) == state
    project.set_backend(backend)
    mid = map_id_from_file(str(ang))
    service.run(project, "sample.set", {"map_id": mid, "map_file": str(ang), "input_state": state})
    s = service.run(project, "ebsd.load", {"map_id": mid})
    meta = json.loads((project.root / s.outputs["meta"].path).read_text(encoding="utf-8"))
    with np.load(project.root / s.outputs["ebsd"].path) as z:
        ph = z["phase"]
    names = meta["phase_names"]
    assert names["1"] == "Ti (alpha)" and set(names.values()) <= {"Ti (alpha)", "Ti (beta)"}
    # APEX names, or exports that already carry the canonical names (JU06 MID / tENSILE)
    assert {x["original"] for x in meta["phases"]} <= {"Ti (Titanium, alpha)", "Ti (Titanium, beta)", "Ti (alpha)",
                                                       "Ti (beta)"}
    assert (ph == 1).mean() > 0.5                         # alpha is indexed, not 'not indexed'
    if "Ti (beta)" in names.values():
        assert (ph == 2).any()
    s = service.run(project, "figure", {"map_id": mid, "kind": "ipf", "direction": "Z"})
    assert (project.root / s.outputs["figure"].path).stat().st_size > 1000


@pytest.mark.matlab
def test_phase_numbers_same_in_both_backends(project):
    """Per-pixel phase numbers of a single-phase and a two-phase APEX map agree between pymtex and MATLAB."""
    from ti64app.backends import get_backend
    from ti64app.backends.base import LoadParams
    from ti64app.phases import for_file, load_names

    files = [find_data("JU04", "EBSD/*Area 2*_Rescan.ang"), find_data("JU06", "EBSD/JU06_tensile.ang")]
    m = get_backend("matlab")
    if not m.is_available():
        pytest.skip(m.unavailable_reason())
    for f in files:
        lp = LoadParams(file=f, input_state="raw", phase_names=load_names(for_file(f)))      # one- and two-phase
        a = get_backend("pymtex").get_ebsd(get_backend("pymtex").load_ebsd(lp))
        b = m.get_ebsd(m.load_ebsd(lp))
        assert a.phase_names == b.phase_names
        np.testing.assert_array_equal(a.phase, b.phase)


@pytest.mark.parametrize("ang", NEW, ids=[f.stem for f in NEW])
def test_prias_exports_match_their_maps(ang):
    import re

    files = prias.find_files(ang)
    if not files:
        m = re.search(r"JU04_Area (\d)", ang.name)
        if m:                                  # JU04: the PRIAS exports belong to the missing Hough exports
            n = m.group(1)
            there = [f.name for f in ang.parent.glob(f"JU04_area{n}_prias.txt*")]
            if there:
                pytest.skip(f"JU04_area{n}.ang (Hough export) missing - its PRIAS export JU04_area{n}_prias.txt is "
                            "there")
        pytest.skip(f"missing data: no PRIAS export {ang.stem}_prias.txt next to {ang.name}")
    for f in files:
        c = prias.check(f, ang)
        assert c["ok"], c["message"]
        assert c["key"] == "top"


@pytest.mark.up2
@pytest.mark.parametrize("area", sorted(UP2))
def test_up2_hex_padding_and_pairing(area, tmp_path):
    """Scan ID pairs the .up2 with its .ang; the overview (every 2nd row / column) correlates with the .ang IQ at
    zero shift (after removing the smooth shading); the old reader (padding counted as points) gives r ~ 0."""
    import dataclasses

    from ti64app.modules import up2_overview as uo
    from ti64app.modules import up2_pair as pr

    f = find_data("JU04", f"EBSD/*{area}*.up2")
    h = up2.read_header(f)
    assert h.hex_grid and h.extra_patterns and h.size_ok and h.n_patterns == h.n_rows * h.n_cols
    pair = pr.paired(None, f)
    assert pair is not None and pair.ang.name == UP2[area]
    from ti64app.io.ang import read_header

    assert read_header(pair.ang).n_points == h.n_points
    ov = uo.compute(f, tmp_path, 2)                         # cache and outputs in tmp_path, never next to the data
    c = pr.compare(ov, pair)
    assert c["shift"] == (0, 0) and c["r"] > 0.3, c
    bad = dataclasses.replace(h, extra_patterns=False)        # the old reader: n_cols - 1 patterns per short row
    orig = up2.read_header
    try:
        up2.read_header = lambda p: bad
        ov_old = uo.compute(f, tmp_path / "old", 2)
    finally:
        up2.read_header = orig
    assert abs(pr.compare(ov_old, pair)["r"]) < 0.1


@pytest.mark.up2
def test_up2_padding_at_end_full_resolution(tmp_path):
    """Full resolution, JU04 Area 2: odd (short) rows correlate as well as even rows with the padding at the end;
    with the padding at the start they drop (module doc of io/up2.py)."""
    from ti64app.modules import up2_overview as uo
    from ti64app.modules import up2_pair as pr

    f = find_data("JU04", "EBSD/*Area 2*.up2")
    pair = pr.paired(None, f)
    c = pr.compare(uo.compute(f, tmp_path, 1), pair)
    assert c["odd"] > c["even"] - 0.03, c
    try:
        up2.PAD_AT_END = False
        c2 = pr.compare(uo.compute(f, tmp_path / "start", 1), pair)
    finally:
        up2.PAD_AT_END = True
    assert c2["odd"] < c["odd"] - 0.1, (c, c2)
