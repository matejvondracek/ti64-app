"""Fix 6.8.3 items 4 / 6 on the JU02 300-px crop: native / 2x / raw / 8x exports (aspect) and the vector SVG (grain-mean
and IPF maps), rendered to PNG with Chromium for a visual check. Output: projects/_fix683/export/."""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))
sys.path.insert(0, str(ROOT))

from tests.conftest import CROPS, sample_params  # noqa: E402
from ti64app import service  # noqa: E402
from ti64app.legends import default_item  # noqa: E402
from ti64app.ops_export import svg_estimate  # noqa: E402
from ti64app.project import Project  # noqa: E402

OUT = ROOT / "projects" / "_fix683" / "export"


def main(crop: str = "crop300") -> None:
    shutil.rmtree(OUT, ignore_errors=True)
    OUT.mkdir(parents=True)
    f = sorted(CROPS.glob(f"*JU02*_{crop}.ang"))[0]
    p = Project.create("exp683", base=OUT / "proj")
    mid = "JU02_c"
    service.run(p, "sample.set", sample_params(f, mid))
    service.run(p, "ebsd.load", {"map_id": mid})
    service.run(p, "grains.calc", {"map_id": mid})
    legs = [default_item("scale_bar").model_dump(), default_item("colorbar").model_dump()]
    res = {}
    for name, extra in {"native": {"mode": "native"}, "x2": {"mode": "scale", "scale": 2},
                        "x8": {"mode": "scale", "scale": 8}, "raw": {"mode": "raw"}}.items():
        step, e = service.export(p, "export.map", {"map_id": mid, "layer": {"kind": "ipf"}, "format": "png",
                                                   **extra}, target=OUT / f"ipf_{name}.png")
        side = json.loads((p.root / e.sidecar).read_text(encoding="utf-8"))
        res[name] = {"px": side["image_px"], "pixel_um": side["pixel_size_um"], "cells": side["cells"],
                     "aspect": side["image_px"][0] * side["pixel_size_um"][0] / (side["image_px"][1] *
                                                                              side["pixel_size_um"][1])}
    for kind in ("ipf", "phase", "ci"):
        lay = {"kind": kind}
        prm = {"map_id": mid, "layer": lay, "format": "svg", "mode": "width", "width_mm": 120,
               "overlays": ["hagb"], "legends": legs, "crop_hex_edges": True}
        try:
            est = svg_estimate(p, prm)
        except Exception as ex:  # noqa: BLE001
            print(kind, "skipped:", ex)
            continue
        step, e = service.export(p, "export.map", prm, target=OUT / f"{kind}.svg")
        side = json.loads((p.root / e.sidecar).read_text(encoding="utf-8"))
        res[kind] = {"estimate_MB": round(est["bytes"] / 1e6, 2), "real_MB": round(side["vector"]["bytes"] / 1e6, 2),
                     **{k: side["vector"][k] for k in ("cells", "lone_cells", "colour_paths", "overlay_segments")}}
    print(json.dumps(res, indent=1))
    render(sorted(OUT.glob("*.svg")))


def render(svgs) -> None:
    from playwright.sync_api import sync_playwright

    with sync_playwright() as pw:
        b = pw.chromium.launch()
        pg = b.new_page(viewport={"width": 1400, "height": 1300})
        for s in svgs:
            pg.goto(s.as_uri())
            pg.screenshot(path=str(s.with_suffix(".render.png")), full_page=True, timeout=300000)
            pg.set_viewport_size({"width": 1400, "height": 1300})
            pg.evaluate("""() => {const s=document.querySelector('svg'); s.setAttribute('width','6000px');
                         s.removeAttribute('height');}""")
            pg.screenshot(path=str(s.with_suffix(".zoom.png")), clip={"x": 0, "y": 0, "width": 1400, "height": 1000}, timeout=300000)
        b.close()


if __name__ == "__main__":
    main(*(sys.argv[1:]))
