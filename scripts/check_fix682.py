"""Fix 6.8.2 visual check on the real maps (CLAUDE.md: run each feature on real data, save PNGs in projects/):
JU04 Area 4 (report: white spots in the prior-beta map) reconstructed with pymtex, parent IPF exported with the
removed noise filled / unfilled and untransformed alpha grey / black / alpha IPF; JU04 Area 3 KAM export with the
'MTEX with axes' scale bar of report 2017 (8 pt) and an L/S-only variant. Output: projects/_fix682_check/.
Usage: python scripts/check_fix682.py"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "python"))

from ti64app import service  # noqa: E402
from ti64app.legends import default_item  # noqa: E402
from ti64app.project import Project  # noqa: E402

OUT = REPO / "projects" / "_fix682_check"
A4 = next((REPO / "data" / "JU04").rglob("MVH1_JU04_Area 4_OIM Map 1_Rescan_cleaned_cleaned.ang"))
A3 = next((REPO / "data" / "JU04").rglob("MVH1_JU04_Area 3_OIM Map 1_Rescan_cleaned_cleaned.ang"))


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    p = Project.create("fix682_check", base=OUT)
    pngs = OUT / "png"
    pngs.mkdir(parents=True, exist_ok=True)
    for mid, f in (("JU04_A", A4), ("JU04_A_3", A3)):
        service.run(p, "sample.set", {"map_id": mid, "specimen_id": "JU04", "map_file": str(f),
                                      "input_state": "oim_cleaned"})
        service.run(p, "ebsd.load", {"map_id": mid})
    # report 2017: KAM of JU04_A_3, native export, MTEX with axes, 50 um, labels as on the map sheet
    service.run(p, "grains.calc", {"map_id": "JU04_A_3"})
    service.run(p, "map.compute", {"map_id": "JU04_A_3", "kind": "kam"})
    sb = default_item("scale_bar").model_copy(update={"style": "mtex_axes", "length_um": 50.0, "anchor": "bl"})
    for name, ax in (("kam_scalebar_xyz", None), ("kam_scalebar_x_y_only", ["x", "y"])):
        it = sb.model_copy(update={"axes_shown": ax}) if ax else sb
        s = service.run(p, "export.map", {"map_id": "JU04_A_3", "layer": {"kind": "kam"}, "mode": "native",
                                          "legends": [it.model_dump(mode="json")], "name": name})
        shutil.copy(p.root / s.outputs["export"].path, pngs / f"JU04_A_3_{name}.png")
    # report JU04_A: reconstruction and its parent IPF
    r = service.run(p, "recon.run", {"map_id": "JU04_A", "params": {}})
    sm = json.loads((p.root / r.outputs["summary"].path).read_text(encoding="utf-8"))
    print("JU04_A summary:", {k: sm[k] for k in ("state_counts", "untransformed_pct", "filled_noise_pct",
                                                 "n_grains_min_ecd", "ecd_aw_um", "n_noise_px")})
    cb = default_item("colorbar").model_copy(update={"anchor": "br"})
    for name, lp in (("parent_filled_grey", {}), ("parent_unfilled", {"filled_noise": False}),
                     ("parent_filled_black", {"untransformed": "black"}),
                     ("parent_alpha_ipf", {"untransformed": "alpha_ipf"}), ("variant_grey", {"kind": "variant"})):
        layer = {"kind": "parent_ipf", "ni_color": "white", **lp}
        s = service.run(p, "export.map", {"map_id": "JU04_A", "layer": layer, "mode": "native",
                                          "legends": [cb.model_dump(mode="json")], "name": name})
        shutil.copy(p.root / s.outputs["export"].path, pngs / f"JU04_A_{name}.png")
    from PIL import Image

    for name in ("parent_filled_grey", "parent_unfilled"):
        a = np.asarray(Image.open(pngs / f"JU04_A_{name}.png").convert("RGB"))
        print(name, "white pixels:", int((a == 255).all(axis=2).sum()))
    s2 = service.run(p, "recon.run", {"map_id": "JU04_A", "params": {"reconsider": True}})
    sm2 = json.loads((p.root / s2.outputs["summary"].path).read_text(encoding="utf-8"))
    print("JU04_A second round:", {k: sm2.get(k) for k in ("reconsider_grains", "reconsider_px",
                                                           "untransformed_pct", "n_grains_min_ecd", "ecd_aw_um")})


if __name__ == "__main__":
    main()
