"""Phase 6.8 fix 4 (pymtex, crops): dependent results follow a map change, new IPF key / export defaults, old maps keep
their key, Settings scale bar 'none'."""
from __future__ import annotations

import json

import pytest

from tests.conftest import sample_params
from ti64app import service

MID = "JU02_c300"


@pytest.fixture
def loaded(project, crop300_ju02):
    service.run(project, "sample.set", sample_params(crop300_ju02))
    load = service.apply(project, "ebsd.load", {"map_id": MID})
    return project, load


# ---- item 2: dependent steps re-run after a map change ------------------------------------------------------------
def test_update_dependents_after_cleanup(loaded):
    p, _load = loaded
    g = service.apply(p, "grains.calc", {"map_id": MID, "grains": {"hagb_deg": 15}})
    k = service.apply(p, "map.compute", {"map_id": MID, "kind": "kam"})
    assert service.out_of_date(p, MID) == []
    c = service.apply(p, "ebsd.clean", {"map_id": MID, "operation": "noise_removal", "params": {}})
    old = {s.id for s in service.out_of_date(p, MID)}
    assert {g.id, k.id} <= old                                               # the map changed under them
    seen = []
    res = service.update_dependents(p, MID, on_step=lambda i, n, s, _op: seen.append(s.id))
    assert res["failed"] == [] and len(res["updated"]) >= 2
    assert {o for o, _n in res["updated"]} >= {g.id, k.id} and seen
    assert service.out_of_date(p, MID) == []                                 # nothing left
    ids = [s.id for s in p.recipe().steps if s.params.get("map_id") == MID]
    assert ids.index(c.id) < min(ids.index(n_) for _o, n_ in res["updated"])
    assert service.update_dependents(p, MID) == {"updated": [], "failed": []}


def test_texture_follows_the_map(loaded):
    """texture.run has no 'source' parameter, only the map it used in 'resolved': still out of date after a map
    change, and updated."""
    p, _load = loaded
    t = service.apply(p, "texture.run", {"map_id": MID})
    assert service.out_of_date(p, MID) == []
    service.apply(p, "ebsd.clean", {"map_id": MID, "operation": "noise_removal", "params": {}})
    assert t.id in {s.id for s in service.out_of_date(p, MID)}
    res = service.update_dependents(p, MID)
    assert [o for o, _n in res["updated"]] == [t.id] and service.out_of_date(p, MID) == []


def test_map_changing_ops_and_settings_default():
    from ti64app.settings import Settings

    assert "ebsd.scratch_repair" in service.MAP_CHANGING_OPS and "recon.run" in service.DEPENDENT_OPS
    s = Settings()
    assert s.auto_update is True and s.theme == "system"
    assert s.figure.ipf["Ti (alpha)"].key == "ipfTSLKey" and s.figure.ipf["Ti (beta)"].key == "ipfHKLKey"


# ---- item 3: default IPF key, old preferences / maps keep theirs ------------------------------------------------
def test_prefs_migration_alpha_key(tmp_path, monkeypatch):
    from ti64app.settings import PREFS_VERSION, load_settings

    f = tmp_path / "preferences.json"
    monkeypatch.setenv("TI64_PREFS", str(f))
    f.write_text(json.dumps({"figure": {"ipf": {"Ti (alpha)": {"key": "ipfHKLKey"}}}}), encoding="utf-8")
    s = load_settings()
    assert s.figure.ipf["Ti (alpha)"].key == "ipfTSLKey" and s.legacy_alpha_key == "ipfHKLKey"
    assert json.loads(f.read_text(encoding="utf-8"))["prefs_version"] == PREFS_VERSION   # written back once
    f.write_text(json.dumps({"figure": {"ipf": {"Ti (alpha)": {"key": "ipfHSVKey"}}}}), encoding="utf-8")
    s = load_settings()
    assert s.figure.ipf["Ti (alpha)"].key == "ipfHSVKey" and s.legacy_alpha_key == ""   # an own choice stays


def test_old_maps_keep_their_key(loaded, monkeypatch):
    from ti64app import viewstate as vst
    from ti64app.settings import load_settings, save_preferences

    p, _load = loaded
    assert vst.pin_old_ipf_keys(p) == 0                                     # fresh preferences: nothing to keep
    s = load_settings()
    s.legacy_alpha_key = "ipfHKLKey"
    save_preferences(s)
    assert vst.pin_old_ipf_keys(p) == 1
    assert p.gui_state()["map_colours"][MID]["key_alpha"] == "ipfHKLKey"
    assert vst.pin_old_ipf_keys(p) == 0                                     # once per project


# ---- item 6: Settings scale bar 'none' ----------------------------------------------------------------------------
def test_default_legends_follow_settings():
    from ti64app.legends import default_legends
    from ti64app.settings import load_settings, save_preferences

    assert [d["kind"] for d in default_legends()] == ["scale_bar"]
    s = load_settings()
    s.figure.scale_bar = False
    save_preferences(s)
    assert default_legends() == []
