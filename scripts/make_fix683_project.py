"""Scratch project for fix 6.8.3 checks: JU04_A (the user's 'Article JEOL' map with the scratch, report 1417) linked,
loaded, void-filled, grains, prior-beta reconstruction, texture and elastic properties. projects/_fix683/ju04."""
from __future__ import annotations

import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "python"))

from ti64app import service  # noqa: E402
from ti64app.project import Project  # noqa: E402

MAP = ROOT / "data" / "JU04" / "EBSD" / "MVH1_JU04_Area 4_OIM Map 1_Rescan_cleaned_cleaned.ang"
DEST = ROOT / "projects" / "_fix683" / "ju04"


def main() -> None:
    shutil.rmtree(DEST, ignore_errors=True)
    p = Project.create("fix683 JU04", base=DEST.parent)
    if p.root != DEST:
        p.root.rename(DEST)
        p = Project.open(DEST)
    t = time.time()
    service.run(p, "sample.set", {"map_id": "JU04_A", "specimen_id": "JU04", "map_file": str(MAP),
                                  "input_state": "oim_cleaned", "build_direction": {"vector": [1.0, 0.0, 0.0]},
                                  "axes": {"mode": "approximate", "x_label": "S", "y_label": "L", "z_label": "T",
                                           "build_axis": "x"}, "material": "Ti-6Al-4V", "process": "EBM"})
    for op, prm in (("ebsd.load", {}), ("ebsd.clean", {"operation": "void_fill", "params": {"max_void_px": 4}}),
                    ("grains.calc", {}), ("recon.run", {}),
                    ("texture.run", {"ipf_dirs": ["S", "L", "T"]}),
                    ("elastic.run", {"directions": ["S", "L", "T"], "bootstrap_runs": 30})):
        s = service.apply(p, op, {"map_id": "JU04_A", **prm})
        print(f"{op} {s.id} {time.time() - t:.0f} s", flush=True)


if __name__ == "__main__":
    main()
