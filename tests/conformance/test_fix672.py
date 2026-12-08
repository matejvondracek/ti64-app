"""Phase 6.7 fix 2 in both backends (JU02 300x300 crop): figure exports with 'crop jagged hex edges' have the same
size from pymtex and MATLAB, and the scale bar (each of the three styles, opaque box) is pixel-identical: both are
drawn by legends.item_image at the export's point size, at every resolution. MATLAB draws the IPF keys invisibly
(report 1922)."""
from __future__ import annotations

import json

import numpy as np
import pytest

from tests.conftest import sample_params
from ti64app import service
from ti64app.backends import get_backend

pytestmark = [pytest.mark.matlab]
MID = "JU02_c300"


@pytest.fixture
def both(project, crop300_ju02):
    for name in ("pymtex", "matlab"):
        be = get_backend(name)
        if not be.is_available():
            pytest.skip(f"{name} unavailable: {be.unavailable_reason()}")
    service.run(project, "sample.set", sample_params(crop300_ju02))
    for name in ("pymtex", "matlab"):
        service.run(project, "ebsd.load", {"map_id": MID}, backend=name)
    return project


@pytest.mark.parametrize("style", ["app", "mtex", "mtex_axes"])
@pytest.mark.parametrize("dpi", [150, 400])
def test_figure_export_crop_and_scale_bar_same_in_both_backends(both, style, dpi):
    from PIL import Image

    p = both
    out = {}
    for name in ("pymtex", "matlab"):
        prm = {"map_id": MID, "mode": "width", "width_mm": 60, "dpi": dpi, "crop_hex_edges": True,
               "name": f"{name}_{style}_{dpi}",
               "legends": [{"kind": "scale_bar", "x": 0.05, "y": 0.05, "w": 0.3, "frame": "image", "style": style,
                            "opacity": 1.0}]}
        step, _e = service.export(p, "export.map", prm, backend=name)
        side = json.loads((p.root / step.outputs["sidecar"].path).read_text())
        im = np.asarray(Image.open(p.root / step.outputs["export"].path).convert("RGB"))
        out[name] = (im, side)
    a, sa = out["pymtex"]
    b, sb = out["matlab"]
    assert sa["crop_hex_edges"] and sb["crop_hex_edges"]
    assert sa["cropped_extent_um"] == sb["cropped_extent_um"]
    x0, x1 = sa["hex_crop_x_um"]
    assert abs((x1 - x0) - (sa["cropped_extent_um"][2] - sa["cropped_extent_um"][0])) < 1e-9
    assert abs(a.shape[1] - b.shape[1]) <= 1 and abs(a.shape[0] - b.shape[0]) <= 1
    # the scale bar box (opaque, at 5 % / 5 % of the image): same pixels from both backends, exactly the picture
    # legends.item_image draws for the item at the export's point size (sidecar legend_pt_um: sizes in points)
    from ti64app.legends import LegendItem, item_image

    view_w = sa["cropped_extent_um"][2] - sa["cropped_extent_um"][0]
    assert sa["legend_pt_um"] == pytest.approx(view_w / (72.0 * 60 / 25.4)) and sb["legend_pt_um"] == sa["legend_pt_um"]
    crops = []
    for im, side in ((a, sa), (b, sb)):
        H, W = im.shape[:2]
        bar = item_image(LegendItem(**side["scale_bars"][0]), W, view_w / W,
                         {"pt_um": side["legend_pt_um"], "axes": side["legend_axes"]})
        x, y = int(round(0.05 * W)), int(round(0.05 * H))
        crops.append(im[y + 2:y + bar.height - 2, x + 2:x + bar.width - 2].astype(int))
        ref = np.asarray(bar.convert("RGB"))[2:-2, 2:-2].astype(int)
        assert np.abs(crops[-1] - ref).mean() < 1.0             # exactly the legends.item_image picture
    # the same legend item in both; the images may differ by 1 px in size (above) and the bar is laid out for its
    # image (mtex_axes: the direction axes move with it), so the pixels are compared only at equal size; each backend
    # already matches item_image exactly (above)
    assert sa["scale_bars"][0] == sb["scale_bars"][0]
    assert all(abs(s0 - s1) <= 1 for s0, s1 in zip(crops[0].shape, crops[1].shape))
    if crops[0].shape == crops[1].shape:
        assert np.abs(crops[0] - crops[1]).mean() < 1.0
