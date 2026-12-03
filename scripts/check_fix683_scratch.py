"""Fix 6.8.3 item 13 (EXPERIMENTAL scratch repair) on JU04_A (projects/_fix683/ju04): preview the band, repair it,
reconstruct again, compare the reconstruction states inside the band before / after, undo. PNGs of the prior-beta
IPF before / after (zoom on the scratch) in projects/_fix683/scratch/."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))

from ti64app import service  # noqa: E402,F401  (first: registers the ops)
from ti64app import layers as lay  # noqa: E402
from ti64app import ops_repair, scratch, service  # noqa: E402
from ti64app.project import Project  # noqa: E402

PROJ = ROOT / "projects" / "_fix683" / "ju04"
OUT = ROOT / "projects" / "_fix683" / "scratch"
LINE = [(62.0, 300.0), (130.0, 235.0), (200.0, 160.0), (300.0, 62.0)]   # along the scratch (um, y down)
WIDTH = 6.0


def states(p, rs, band):
    z = np.load(p.root / rs.outputs["ebsd"].path)
    st = z["prop_recon_state"][band]
    return {n: int((st == k).sum()) for k, n in enumerate(("not_indexed", "removed", "reconstructed", "untransformed",
                                                             "retained_beta", "filled"))}


def png(p, rs_id, name):
    import matplotlib  # noqa: PLC0415
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # noqa: PLC0415

    L = lay.get_layer(p, "JU04_A", lay.LayerParams(kind="parent_ipf", recon=rs_id))
    z = np.load(p.root / p.recipe().step(rs_id).outputs["ebsd"].path)
    m = (z["x"] > 110) & (z["x"] < 220) & (z["y"] > 130) & (z["y"] < 250)
    c = L.colors[m][:, :3] / 255.0
    fig, ax = plt.subplots(figsize=(6, 6.5))
    ax.scatter(z["x"][m], z["y"][m], c=c, s=0.6, marker="s", linewidths=0)
    P = np.asarray(LINE)
    ax.plot(P[:, 0], P[:, 1], "w--", lw=0.6)
    ax.set_xlim(110, 220)
    ax.set_ylim(250, 130)
    ax.set_aspect("equal")
    ax.set_title(name)
    fig.savefig(OUT / f"{name}.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    p = Project.open(PROJ)
    t0 = time.time()
    pv = ops_repair.preview(p, "JU04_A", LINE, WIDTH)
    print("preview", pv)
    rs0 = service.latest_step(p, ("recon.run",), map_id="JU04_A")
    M = np.load(p.root / p.recipe().step(rs0.params["source"]).outputs["ebsd"].path)
    band = scratch.band_mask(M["x"], M["y"], LINE, WIDTH)
    print("before", rs0.id, states(p, rs0, band))
    png(p, rs0.id, "prior_beta_before")
    rep = service.apply(p, "ebsd.scratch_repair", {"map_id": "JU04_A", "polyline": LINE, "width_um": WIDTH})
    print("repair", rep.id, f"{time.time() - t0:.0f} s")
    print(json.loads((p.root / rep.outputs["report"].path).read_text(encoding="utf-8"))["summary"])
    rs1 = service.apply(p, "recon.run", {"map_id": "JU04_A", **({"params": rs0.params["params"]}
                                                                if rs0.params.get("params") else {})})
    print("recon again", rs1.id, rs1.params.get("source"), f"{time.time() - t0:.0f} s")
    print("after", states(p, rs1, band))
    png(p, rs1.id, "prior_beta_after")
    L = lay.get_layer(p, "JU04_A", lay.LayerParams(kind="ipf", mark_repaired=True))
    print("legend", [l for l, _c in L.info["legend"] if "repaired" in l])
    print("done", f"{time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
