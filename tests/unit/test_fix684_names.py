"""Fix 6.8.4 items 7-8: export file names from their content, safe names, next free number."""
from __future__ import annotations

from ti64app.exportname import (build_name, compose, map_parts, name_parts, next_free, resolution_text,
                                safe_name)


def _stem(parts, name="JU02_microstructure", ticked=None):
    return build_name(name, parts, ticked)


def test_examples_from_the_spec():
    assert _stem(name_parts(kind="ipf", res="8")) == "JU02_microstructure_IPF_8x_resolution"
    assert _stem(name_parts(kind="ipf", scale_bar="app", res="width", dpi=200)) == \
        "JU02_microstructure_IPF_scale_200_dpi"
    assert _stem(name_parts(kind="ipf", gb=True, scale_bar="mtex_axes", legend=True, annotations=True, res="8")) == \
        "JU02_microstructure_IPF_GB_scale_directions_legend_annotations_8x_resolution"


def test_kinds_repaired_roi_and_vector_formats():
    assert _stem(name_parts(kind="kam", res="native"), "A") == "A_KAM_native_resolution"
    assert _stem(name_parts(kind="phase", fmt="svg", res="width", dpi=600), "A") == "A_phase_map"
    assert _stem(name_parts(kind="parent_ipf", repaired=True, roi="left", fmt="pdf"), "A") == \
        "A_repaired_prior_beta_IPF_ROI-left"
    assert _stem(name_parts(kind="gos", crop=True, res="4"), "A") == "A_GOS_crop_4x_resolution"
    assert resolution_text("png", "native") == "native_resolution"
    assert resolution_text("svg", "8") == ""


def test_range_is_unticked_by_default_and_can_be_ticked():
    parts = name_parts(kind="kam", clim=(0, 2), res="8")
    assert _stem(parts, "A") == "A_KAM_8x_resolution"
    assert _stem(parts, "A", {"range": True}) == "A_KAM_0-2deg_8x_resolution"
    assert _stem(parts, "A", {"resolution": False}) == "A_KAM"
    assert not any(p.key == "range" for p in name_parts(kind="ipf", clim=(0, 2)))   # no range on IPF maps


def test_map_parts_from_the_export_content():
    legends = [{"kind": "scale_bar", "style": "mtex_axes"}, {"kind": "ipf_key"}]
    parts = map_parts({"kind": "ipf"}, overlays=["hagb"], annotations=True, legends=legends, region="map",
                      roi_name=None, crop=False, fmt="png", res="8", dpi=None, repaired=True)
    assert _stem(parts, "JU04") == "JU04_repaired_IPF_GB_scale_directions_legend_annotations_8x_resolution"
    parts = map_parts({"kind": "ipf"}, overlays=["crack"], annotations=False, legends=[], region="r1",
                      roi_name="grain A", crop=False, fmt="png", res="native", dpi=None, repaired=False)
    assert _stem(parts, "JU04") == "JU04_IPF_ROI-grain_A_native_resolution"      # crack is no GB overlay


def test_safe_name():
    assert safe_name("JU04 β grains 50µm (Matěj)") == "JU04_beta_grains_50um_Matej"
    assert safe_name("αβ ±5° 3×") == "alpha_beta_pm_5_deg_3_x"
    assert safe_name('a<b>c:d"e/f\\g|h?i*j') == "a_b_c_d_e_f_g_h_i_j"
    assert safe_name("  __x__..  ") == "x"
    assert safe_name("ŘEŽ čáp") == "REZ_cap"
    assert safe_name("CON") == "CON_file"
    assert safe_name("lpt3") == "lpt3_file"
    assert safe_name("日本") == "export"
    assert safe_name("Case Kept") == "Case_Kept"


def test_compose_shortens_the_name_not_the_parts(tmp_path):
    parts = name_parts(kind="ipf", res="8")
    p, short = compose(tmp_path, "JU02", parts, None, ".png")
    assert p.name == "JU02_IPF_8x_resolution.png" and not short
    long = "n" * 400
    p, short = compose(tmp_path, long, parts, None, ".png")
    assert short and len(str(p)) <= 250 and p.name.endswith("_IPF_8x_resolution.png")


def test_next_free(tmp_path):
    a = tmp_path / "name.png"
    a.write_bytes(b"")
    assert next_free(a).name == "name_2.png"
    (tmp_path / "name_2.png").write_bytes(b"")
    (tmp_path / "name_3.png").write_bytes(b"")
    assert next_free(a).name == "name_4.png"
    assert next_free(tmp_path / "name_2.png").name == "name_4.png"      # never name_2_2
    assert next_free(tmp_path / "x_9.png").name == "x_10.png"
