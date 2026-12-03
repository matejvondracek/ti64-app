"""Fix 6.8.3 items 7-12 on the real JU04_A map (projects/_fix683/ju04, scripts/make_fix683_project.py): pole /
inverse pole figures with Miller-Bravais titles, elastic projection + sphere as two figures, porosity, figure style
(colour scale, colour-bar height, values, orientation), redraw with a new style, export. Writes PNGs to
projects/_fix683/figures/. --backend matlab draws the same with the MATLAB backend."""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))

from ti64app import figstyle, service  # noqa: E402
from ti64app.project import Project  # noqa: E402

PROJ = ROOT / "projects" / "_fix683" / "ju04"
OUT = ROOT / "projects" / "_fix683" / "figures"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", default="pymtex")
    a = ap.parse_args()
    be = a.backend
    p = Project.open(PROJ)
    OUT.mkdir(parents=True, exist_ok=True)
    for t in figstyle.FIG_TYPES:                          # start from the defaults
        figstyle.set_project_style(p, t, **figstyle.FigStyle().model_dump())
    t0 = time.time()
    tex = service.apply(p, "texture.run", {"map_id": "JU04_A", "ipf_dirs": ["S", "L", "T"]}, backend=be)
    el = service.apply(p, "elastic.run", {"map_id": "JU04_A", "directions": ["S", "L", "T"], "bootstrap_runs": 30,
                                          "porosity_pct": 0.0}, backend=be)
    print(f"texture {tex.id} elastic {el.id} {time.time() - t0:.0f} s", flush=True)
    for k in ("pf", "ipf"):
        shutil.copy2(p.root / tex.outputs[k].path, OUT / f"{be}_{k}_default.png")
    for k in ("projection", "sphere"):
        shutil.copy2(p.root / el.outputs[k].path, OUT / f"{be}_elastic_{k}_default.png")
    # porosity 5 %
    el5 = service.apply(p, "elastic.run", {"map_id": "JU04_A", "directions": ["S", "L", "T"], "bootstrap_runs": 30,
                                           "porosity_pct": 5.0}, backend=be)
    summ = json.loads((p.root / el5.outputs["summary"].path).read_text(encoding="utf-8"))
    print("porosity 5 %:", [(r["direction"], r["E_hill"], r.get("E_hill_dense"), r.get("sd_hill"))
                            for r in summ["E_table"]], summ["density_g_cm3"])
    print("  note:", [n for n in summ["notes"] if n.startswith("porosity")][0])
    print("  superseded:", el5.metrics.get("superseded"))
    # a new style: viridis, short colour bar, no values, L up, T right (S out of the page)
    figstyle.set_project_style(p, "elastic", colormap="viridis", cbar_height=0.5, show_values=False,
                               view_right="+z", view_up="+y")
    figstyle.set_project_style(p, "pf", colormap="jet", cbar_height=0.6)
    for v in ("projection", "sphere"):
        f = service.render_figure_as(p, el5.id, "png", v)
        shutil.copy2(f, OUT / f"{be}_elastic_{v}_styled.png")
    f = service.render_figure_as(p, tex.id, "png", "pf")
    shutil.copy2(f, OUT / f"{be}_pf_styled.png")
    for fmt in ("svg", "pdf"):
        e = service.export_result(p, el5.id, fmt, OUT / f"{be}_elastic_projection.{fmt}", "projection")
        print("export", fmt, Path(e.file).name, e.params.get("style", {}).get("elastic", {}).get("colormap"))
    print("done", f"{time.time() - t0:.0f} s; PNGs in {OUT}")


if __name__ == "__main__":
    main()
