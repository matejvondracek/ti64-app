"""Fix 6.8.4 item 1-2 on the real case of report 0813 (JU04_A, line and width as drawn by the user, 15 um): IQ / CI
profile + suggested width, new scratch repair, dependent results updated automatically (reconstruction first).
Works on a COPY of projects/_fix683/ju04 in projects/_fix684/ju04 (made by this script); PNGs of alpha IPF and
prior-beta IPF before / after (zoom on the middle of the scratch) in projects/_fix684/scratch/."""
from __future__ import annotations

import json
import shutil
import sys
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))

from ti64app import service  # noqa: E402,F401  (first: registers the ops)
from ti64app import layers as lay  # noqa: E402
from ti64app import ops_repair  # noqa: E402
from ti64app.project import Project  # noqa: E402
from ti64app.recipe import current_map_step  # noqa: E402

SRC = ROOT / "projects" / "_fix683" / "ju04"
PROJ = ROOT / "projects" / "_fix684" / "ju04"
OUT = ROOT / "projects" / "_fix684" / "scratch"
MID = "JU04_A"
LINE = [(66.0, 299.5997934477021), (300.4, 60.7952263468931)]     # report 0813 (repair a164c518)
WIDTH = float(sys.argv[1]) if len(sys.argv) > 1 else 15.0
ZOOM = (130.0, 240.0, 125.0, 235.0)                                # x0 x1 y0 y1 um, around the middle of the line


def current_recon(p):
    rs = [s for s in p.recipe().steps if s.op == "recon.run" and s.params.get("map_id") == MID and not s.stale]
    return rs[-1] if rs else None


def draw(ax, p, kind, src=None, recon=None, title=""):
    L = lay.get_layer(p, MID, lay.LayerParams(kind=kind, source=src, recon=recon))
    sid = recon if recon else src
    z = np.load(p.root / p.recipe().step(sid).outputs["ebsd"].path)
    x0, x1, y0, y1 = ZOOM
    m = (z["x"] > x0) & (z["x"] < x1) & (z["y"] > y0) & (z["y"] < y1)
    ax.scatter(z["x"][m], z["y"][m], c=L.colors[m][:, :3] / 255.0, s=0.5, marker="s", linewidths=0)
    P = np.asarray(LINE)
    d = np.array([P[1, 1] - P[0, 1], P[0, 0] - P[1, 0]])
    d = d / np.hypot(*d) * WIDTH / 2
    for sgn in (-1, 1):
        ax.plot(P[:, 0] + sgn * d[0], P[:, 1] + sgn * d[1], "w:", lw=0.6)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y1, y0)
    ax.set_aspect("equal")
    ax.set_title(title, fontsize=9)
    ax.set_xticks([])
    ax.set_yticks([])


def main() -> None:
    import matplotlib  # noqa: PLC0415
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # noqa: PLC0415

    OUT.mkdir(parents=True, exist_ok=True)
    if not PROJ.exists():
        shutil.copytree(SRC, PROJ)
    p = Project.open(PROJ)
    while current_map_step(p.recipe().steps, MID).op == "ebsd.scratch_repair" or (
            p.recipe().steps[-1].op == "recon.run" and p.recipe().steps[-1].params.get("map_id") == MID):
        print("undo", service.undo(p))
    base = current_map_step(p.recipe().steps, MID)
    rs = current_recon(p)
    if rs is None or rs.params.get("source") != base.id:
        t0 = time.time()
        rs = service.apply(p, "recon.run", {"map_id": MID})
        print(f"recon of {base.id}: {rs.id} in {time.time() - t0:.0f} s")
    fig, axs = plt.subplots(2, 2, figsize=(10, 10))       # 'before' now: the update replaces the old recon
    draw(axs[0, 0], p, "ipf", src=base.id, title=f"α IPF before ({base.id})")
    draw(axs[1, 0], p, "parent_ipf", recon=rs.id, title=f"prior-β before ({rs.id})")
    t0 = time.time()
    pr = ops_repair.profile(p, MID, LINE)
    (OUT / "profile.png").write_bytes(ops_repair.profile_png(pr, WIDTH))
    print(f"profile in {time.time() - t0:.1f} s: suggested width {pr['suggested_width_um']} um, scratch "
          f"{pr['scratch_from_um']:.1f} .. {pr['scratch_to_um']:.1f} um, KAM {pr['has_kam']}")
    t0 = time.time()
    rep_step = service.apply(p, "ebsd.scratch_repair", {"map_id": MID, "polyline": [list(v) for v in LINE],
                                                        "width_um": WIDTH, "search_um": 5.0})
    t_rep = time.time() - t0
    rep = json.loads((p.root / rep_step.outputs["report"].path).read_text(encoding="utf-8"))
    print(f"repair {rep_step.id} in {t_rep:.0f} s:",
          {k: rep.get(k) for k in ("n_band", "n_repaired", "n_lath", "n_normal", "n_closest_variant", "n_beta",
                                   "n_parent_boundaries_joined", "n_edge_runs", "n_matched", "n_lath_dirs")})
    print("out of date:", [(s.id, s.op) for s in service.out_of_date(p, MID)])
    t0 = time.time()
    res = service.update_dependents(p, MID, on_step=lambda k, n, s, _o: print(f"  updating {k + 1}/{n} {s.op} {s.id}"))
    print(f"update_dependents in {time.time() - t0:.0f} s:", res)
    rs2 = current_recon(p)
    print("new recon", rs2.id, "source", rs2.params.get("source"), "== repair", rs2.params.get("source") == rep_step.id)
    draw(axs[0, 1], p, "ipf", src=rep_step.id, title=f"α IPF repaired ({rep_step.id}, width {WIDTH:g} µm)")
    draw(axs[1, 1], p, "parent_ipf", recon=rs2.id, title=f"prior-β after, updated automatically ({rs2.id})")
    fig.tight_layout()
    fig.savefig(OUT / f"JU04_A_before_after_w{WIDTH:g}.png", dpi=150)
    plt.close(fig)
    (OUT / f"JU04_A_w{WIDTH:g}.json").write_text(json.dumps({"width_um": WIDTH, "seconds_repair": t_rep,
                                                             "report": rep, "update": res}, indent=1, default=str),
                                                 encoding="utf-8")
    print("PNG", OUT / f"JU04_A_before_after_w{WIDTH:g}.png")


if __name__ == "__main__":
    main()
