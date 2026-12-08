"""Phase 6.8 fix 8, dark theme and legends (pymtex, runs in the box): the dark accent reaches text and icons (CSS
layer), contrast of the dark colours, export name part _colourbar, every installed font offered, the colour map of a
map (stored per map, used by the figure; MATLAB gets a table for maps it has no function for)."""
from __future__ import annotations

import re

from tests.conftest import sample_params
from ti64app import service

MID = "JU02_c300"


# ---- dark theme: the accent wins over Quasar's !important colours ------------------------------------------------
def test_important_rules_go_to_the_overrides_layer():
    from ti64app.gui.theme import CSS, DARK_CSS, layer_importants

    out = layer_importants(DARK_CSS)
    head, layered = out.split("@layer overrides {", 1)
    assert ".body--dark .text-primary { color: #7cb3ff !important; }" in layered
    assert "!important" not in head                              # every important rule is layered
    assert ".body--dark .q-menu" in head                         # plain rules stay unlayered (they win that way)
    for css in (CSS, DARK_CSS):                                  # no rule lost
        n = len(re.findall(r"\{[^{}]*\}", re.sub(r"/\*.*?\*/", "", css, flags=re.S)))
        o = layer_importants(css)
        assert o.count("}") - (1 if "@layer" in o else 0) == n


def _ratio(a: str, b: str) -> float:
    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]
    x, y = sorted((lum(a), lum(b)))
    return (y + 0.05) / (x + 0.05)


def test_dark_accent_contrast():
    from ti64app.gui import theme as t

    for bg in (t.D_CARD, t.D_RAISED, t.D_PAGE):
        for fg in (t.D_ACCENT, t.D_LINK, t.D_MUTED, t.D_TEXT):
            assert _ratio(fg, bg) >= 4.5, (fg, bg)


# ---- legends: export names, fonts -----------------------------------------------------------------------------------
def test_export_name_colourbar_after_scale():
    from ti64app.exportname import build_name, map_parts, name_parts

    stem = build_name("JU02", name_parts(kind="kam", scale_bar="app", colourbar=True, res="native"))
    assert stem == "JU02_KAM_scale_colourbar_native_resolution"
    stem = build_name("JU02", name_parts(kind="ipf", scale_bar="mtex_axes", colourbar=True, legend=True, res="8"))
    assert stem == "JU02_IPF_scale_directions_colourbar_legend_8x_resolution"
    parts = map_parts({"kind": "kam"}, overlays=[], annotations=False, legends=[{"kind": "colorbar"}], region="map",
                      roi_name=None, crop=False, fmt="png", res="native", dpi=None, repaired=False)
    assert [p.key for p in parts] == ["kind", "colourbar", "resolution"]


def test_all_installed_fonts_offered():
    from matplotlib import font_manager

    from ti64app.legends import FONT_CHOICES, available_fonts

    f = available_fonts()
    names = {x.name for x in font_manager.fontManager.ttflist}
    assert set(f) == {n for n in names if n and not n.startswith(".")}
    first = [c for c in FONT_CHOICES if c in names]
    assert f[:len(first)] == first


# ---- colour map of a map ----------------------------------------------------------------------------------------------
def test_map_colour_map_choice(project, crop300_ju02):
    from ti64app import viewstate as vst
    from ti64app.gui.shell import CMAPS

    assert set(CMAPS) == {"viridis", "turbo", "jet", "plasma", "inferno", "cividis", "gray", "parula"}
    gs: dict = {}
    vst.set_map_colours(gs, MID, "kam", cmap="inferno")
    gs["layer"] = {MID: {"alpha": "kam"}}
    assert vst.layer_params(project, gs, MID, "alpha")["cmap"] == "inferno"
    vst.set_map_colours(gs, MID, "kam", cmap="")                         # back to the Settings default
    assert "cmap" not in vst.layer_params(project, gs, MID, "alpha")
    service.run(project, "sample.set", sample_params(crop300_ju02))
    service.run(project, "ebsd.load", {"map_id": MID})
    service.run(project, "grains.calc", {"map_id": MID})
    service.run(project, "map.compute", {"map_id": MID, "kind": "kam"})
    s = service.run(project, "figure", {"map_id": MID, "kind": "kam", "cmap": "plasma"})
    assert (project.root / s.outputs["figure"].path).stat().st_size > 1000
    assert s.params["cmap"] == "plasma"


def test_matlab_gets_a_table_for_colour_maps_it_lacks(monkeypatch):
    from ti64app.backends.matlab_backend import MatlabBackend

    be = MatlabBackend.__new__(MatlabBackend)
    monkeypatch.setattr(MatlabBackend, "_mat", staticmethod(lambda a: ("table", len(a))))
    assert be._cmap_arg("parula") == "parula" and be._cmap_arg("turbo") == "turbo"
    assert be._cmap_arg("inferno") == ("table", 256) and be._cmap_arg("cividis") == ("table", 256)
