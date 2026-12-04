"""Phase 6.8 fix 5 item 13 (report 1307), MATLAB: a reconstruction computed by MATLAB is drawn by MATLAB in a project
whose backend is pymtex (the viewer starts the engine itself), and exported by MATLAB too."""
from __future__ import annotations

import pytest

from tests.conftest import sample_params
from ti64app import service

pytestmark = [pytest.mark.matlab, pytest.mark.slow]
MID = "JU02_c1000"


def test_matlab_recon_drawn_by_matlab_in_pymtex_project(project, crop1000):
    from ti64app import layers as lay
    from ti64app.backends import get_backend

    if "JU02" not in crop1000.name:
        pytest.skip("one map is enough")
    if get_backend("matlab").unavailable_reason():
        pytest.skip(get_backend("matlab").unavailable_reason())
    assert project.info().backend == "pymtex"
    service.run(project, "sample.set", sample_params(crop1000, MID))
    service.run(project, "ebsd.load", {"map_id": MID}, backend="matlab")
    rec = service.run(project, "recon.run", {"map_id": MID, "params": {"orMode": "burgers"}}, backend="matlab")
    assert rec.backend == "matlab"
    L = lay.get_layer(project, MID, lay.LayerParams(kind="parent_ipf"))
    assert L.info["backend"] == "matlab" and L.colors.shape[0] > 0
    step, _e = service.export(project, "export.map", {"map_id": MID, "layer": {"kind": "parent_ipf"},
                                                      "format": "png", "mode": "native"})
    assert step.backend == "matlab"
