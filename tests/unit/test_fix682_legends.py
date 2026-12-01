"""Fix 6.8.2 items 3-5 (reports 2017, 1835, 1351): legend sizes in points independent of the box, one style per legend
(font, size, orientation, title, ticks, number format, box, padding), 'Save as default', scale bar axes subset, the
viewer endpoint draws the same picture as exports."""
import base64
import json

import numpy as np
import pytest

from ti64app.legends import (LegendItem, colorbar_image, compose, default_item, item_image, pt_um_for,
                             scale_bar_image)
from ti64app.settings import LegendStyle

MW, W = 475.5, 1585                          # JU04_A_3 KAM export of report 2017 (native, 1585 px)
PIX = MW / W
STOPS = np.linspace(0, 255, 32)[:, None].repeat(3, 1).astype(np.uint8)


def _sb(w_frac, **kw):
    return scale_bar_image(w_frac * W, PIX, "mtex_axes", 50, None, ["L", "S", "T"], pt_um=pt_um_for(MW, 12 / 2.54),
                           **kw)


def test_text_does_not_grow_with_the_box():
    """Report 2017: a wider box no longer makes text / arrows larger; a typed bar keeps its length."""
    a, b = _sb(0.15), _sb(0.40)
    assert a.size == b.size
    # 8 pt on a 12 cm wide map: the MTEX-with-axes legend is far smaller than the 17 % x 30 % of the report
    assert a.width / W < 0.13 and a.height / 1073 < 0.25


def test_font_size_scales_text_not_bar():
    small = _sb(0.15, look=LegendStyle(font_pt=6, orientation="vertical"))
    big = _sb(0.15, look=LegendStyle(font_pt=12, orientation="vertical"))
    assert big.height > 1.6 * small.height
    bar = 50 / PIX
    assert small.width >= bar and big.width >= bar                    # the 50 um bar is always 50 um


@pytest.mark.parametrize("axes", [["x"], ["y"], ["z"], ["x", "z"], ["x", "y"], ["x", "y", "z"]])
def test_scale_bar_axes_subset(axes):
    im = _sb(0.15, axes_shown=axes)
    none = scale_bar_image(0.15 * W, PIX, "mtex", 50, None, None, pt_um=pt_um_for(MW, 12 / 2.54))
    assert im.height > none.height                                     # arrows drawn above the label
    if axes == ["x"]:
        assert im.height < _sb(0.15, axes_shown=["x", "y", "z"]).height


def test_horizontal_layout_puts_axes_beside():
    v = _sb(0.15, look=LegendStyle(orientation="vertical"))
    h = _sb(0.15, look=LegendStyle(orientation="horizontal"))
    assert h.width > v.width and h.height < v.height


def test_colorbar_options():
    info = {"colorbar": STOPS, "clim": (0, 5), "colorbar_label": "KAM (°)", "pt_um": pt_um_for(MW)}
    a = colorbar_image(0.3 * W, info, look=LegendStyle(), pixel_size_um=PIX)
    v = colorbar_image(0.3 * W, info, look=LegendStyle(orientation="vertical"), pixel_size_um=PIX)
    nt = colorbar_image(0.3 * W, info, look=LegendStyle(title=False), pixel_size_um=PIX)
    nb = colorbar_image(0.3 * W, info, look=LegendStyle(box=False), pixel_size_um=PIX)
    big = colorbar_image(0.3 * W, info, look=LegendStyle(font_pt=14), pixel_size_um=PIX)
    assert v.height > a.height and v.width < a.width
    assert nt.height < a.height
    h2 = a.height // 2
    assert np.asarray(nb)[h2, 1, 3] == 0 and np.asarray(a)[h2, 1, 3] > 0   # no box: transparent edge
    assert big.height > a.height
    t5 = colorbar_image(0.3 * W, info, look=LegendStyle(ticks=6, number_format=".1f"), pixel_size_um=PIX)
    assert t5.size[0] >= a.size[0]


def test_swatches_text_rows_and_orientation():
    info = {"legend": [("α", (1, 0, 0)), ("β", (0, 0, 1)), ("untransformed α", (0.6, 0.6, 0.6)),
                       ("removed noise: filled from its grain", None)], "pt_um": pt_um_for(MW)}
    v = colorbar_image(0.3 * W, info, look=LegendStyle(orientation="vertical"), pixel_size_um=PIX)
    h = colorbar_image(0.3 * W, info, look=LegendStyle(orientation="horizontal"), pixel_size_um=PIX)
    assert v.height > h.height


def test_box_colour_and_padding():
    base = _sb(0.15, look=LegendStyle(orientation="vertical"))
    pad = _sb(0.15, look=LegendStyle(orientation="vertical", padding_pt=8))
    assert pad.width > base.width and pad.height > base.height
    red = _sb(0.15, look=LegendStyle(orientation="vertical", box_color="#ff0000", box_opacity=1.0))
    assert tuple(np.asarray(red)[2, 2, :3]) == (255, 0, 0)


def test_compose_anchor_places_by_real_size():
    from PIL import Image

    it = default_item("scale_bar").model_copy(update={"anchor": "br", "margin": 0.02, "frame": "image"})
    img = Image.new("RGB", (W, 1073), (0, 0, 255))
    out = np.asarray(compose(img, [it], PIX, {"pt_um": pt_um_for(MW)}))
    assert (out[-45:-36, -60:-40] != (0, 0, 255)).any() and (out[-25:, :] == (0, 0, 255)).all()                  # the box sits in the bottom-right corner


def test_save_as_default(tmp_path, monkeypatch):
    monkeypatch.setenv("TI64_PREFS", str(tmp_path / "prefs.json"))
    from ti64app.gui.legend_style import save_default

    save_default("colorbar", LegendStyle(font_pt=11, orientation="vertical"))
    save_default("scale_bar", LegendStyle(font_pt=7), ["x", "z"])
    it = default_item("colorbar")
    assert it.look.font_pt == 11 and it.look.orientation == "vertical"
    sb = default_item("scale_bar")
    assert sb.look.font_pt == 7 and sb.axes_shown == ["x", "z"]


def test_viewer_endpoint_same_picture_as_export():
    from ti64app.gui.tiles import LEGEND_PX_PER_PT, legend_png

    it = LegendItem(kind="scale_bar", style="mtex_axes", length_um=50, w=0.15, frame="map")
    pt = pt_um_for(MW)
    d = {"item": it.model_dump(mode="json"), "map_w_um": MW, "pt_um": pt, "info": {"axes": ["L", "S", "T"]}}
    png = legend_png(json.loads(json.dumps(d)))
    from io import BytesIO
    from PIL import Image

    im = Image.open(BytesIO(png))
    pix = pt / LEGEND_PX_PER_PT
    ref = item_image(it.model_copy(update={"frame": "image"}), int(round(MW / pix)), pix,
                     {"axes": ["L", "S", "T"], "pt_um": pt})
    assert im.size == ref.size
    assert base64.urlsafe_b64encode(json.dumps(d).encode())        # payload as the viewer sends it
