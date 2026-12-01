"""Service functions behind the Claude panel's tools of fix 6.8.1 (items 9-11); the MCP tools are thin wrappers.

- edit_map_sheet / edit_sample_sheet: change single fields of a map sheet / a sample (specimen) sheet as ONE undo
  entry. Changing what results depend on marks the map's steps stale, as in the Files tab (Project.update_file).
- auto_assign_proposal / assign_files: the Files tab's 'Auto-assign' (suggestion from the file / folder name) and
  assigning files to samples (missing samples are created), one undo entry.
- export_table: a result's table as CSV / XLSX (grain-size tables, elastic E table, texture / reconstruction / grains
  summaries), logged in the export log like the figure exports.
- open_file: a project file or result output for Claude: images downscaled (PNG bytes), CSV / XLSX / TXT / JSON as
  text (truncated with a note). Only files linked in the project or inside its folder (outputs, exports, views).
"""
from __future__ import annotations

import io
import json
import shutil
from pathlib import Path
from typing import Any

from . import exportlog, history
from .exportlog import ExportEntry
from .project import Project
from .sample import BuildDirection, FourPointBending, MapAxes, MapPosition, SampleInfo, suggest_sample_id

TABLE_FORMATS = ("csv", "xlsx")
TEXT_EXT = (".csv", ".txt", ".json", ".md", ".log", ".ang", ".tsv")
IMAGE_EXT = (".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif", ".webp")


# ---- sheets --------------------------------------------------------------------------------------------------------
def edit_map_sheet(project: Project, map_id: str, changes: dict[str, Any]) -> dict:
    """Set map-sheet fields of one file (only those given; nested ones merged). One undo entry.
    changes: input_state, build_direction {angle_deg | vector}, position {origin_X_mm, ..., map_x_axis, map_y_axis},
    axes {mode, x_label, y_label, z_label, build_axis}, indexing, role, notes, phase_map, material, process,
    heat_treatment, bending {outer_span_mm, inner_span_mm, width_mm, thickness_mm, load_N}, display_name (the name
    shown in the app and used for export names; "" = the file name again)."""
    m = project.file(map_id)
    if m is None:
        raise KeyError(f"no file {map_id!r} in the project")
    upd: dict[str, Any] = {}
    for k, v in changes.items():
        if v is None:
            continue
        if k == "build_direction":
            upd[k] = BuildDirection.model_validate(v) if v else None
        elif k == "position":
            cur = m.position.model_dump() if m.position else {}
            upd[k] = MapPosition.model_validate({**cur, **v})
        elif k == "axes":
            cur = m.axes.model_dump() if m.axes else {}
            upd[k] = MapAxes.model_validate({**cur, **v})
        elif k == "bending":
            cur = m.bending.model_dump() if m.bending else {}
            upd[k] = FourPointBending.model_validate({**cur, **v})
        elif k == "indexing":
            upd.update(indexing=None if v == "none" else v, indexing_asked=True)
        else:
            upd[k] = v
    if not upd:
        raise ValueError("nothing to change: give at least one field")
    before = history.snapshot(project)
    n0 = sum(s.stale for s in project.recipe().steps)
    new = project.update_file(map_id, **upd)
    n1 = sum(s.stale for s in project.recipe().steps)
    history.commit(project, f"map sheet {map_id}: {', '.join(sorted(upd))}" + (" by Claude" if _claude() else ""),
                   before)
    return {"map_id": map_id, "changed": sorted(k for k in upd if k != "indexing_asked"),
            "sheet": new.model_dump(mode="json", exclude={"size", "mtime", "head_hash"}),
            "steps_made_stale": n1 - n0}


def edit_sample_sheet(project: Project, sample_id: str, changes: dict[str, Any], create: bool = True) -> dict:
    """Set fields of a sample (specimen) sheet; creates the sample if needed. One undo entry.
    changes: material, process, heat_treatment, notes, build_direction_specimen (+X..-Z), tension_side (+Y / -Y),
    bending {outer_span_mm, inner_span_mm, width_mm, thickness_mm, load_N}, new_id (rename)."""
    cur = project.sample_info(sample_id)
    if cur is None and not create:
        raise KeyError(f"no sample {sample_id!r}")
    data = (cur or SampleInfo(id=sample_id)).model_dump()
    new_id = changes.get("new_id")
    for k, v in changes.items():
        if v is None or k == "new_id":
            continue
        if k == "bending":
            data[k] = {**(data.get(k) or {}), **v}
        else:
            data[k] = v
    if new_id:
        data["id"] = new_id
    s = SampleInfo.model_validate(data)
    before = history.snapshot(project)
    project.save_sample_info(s, old_id=sample_id if cur is not None else None)
    history.commit(project, f"sample sheet {s.id}" + (" (new)" if cur is None else "")
                   + (" by Claude" if _claude() else ""), before)
    return {"sample": s.model_dump(mode="json"), "created": cur is None,
            "maps": [m.id for m in project.files() if m.sample_id == s.id]}


def _claude() -> bool:
    import os  # noqa: PLC0415

    return os.environ.get("TI64_ACTOR") == "claude"


# ---- assigning files to samples -------------------------------------------------------------------------------------
def auto_assign_proposal(project: Project, only_unassigned: bool = True) -> list[dict]:
    """As the Files tab's 'Auto-assign': for each (unassigned) file the sample ID suggested from its file / folder
    name (None = no suggestion)."""
    files = [m for m in project.files() if m.sample_id is None] if only_unassigned else project.files()
    return [{"map_id": m.id, "file": Path(m.file).name, **({"display_name": m.display_name} if m.display_name else {}),
             "kind": m.kind, "current": m.sample_id,
             "suggested_sample": suggest_sample_id(m.file)} for m in files]


def assign_files(project: Project, assignments: dict[str, str | None]) -> dict:
    """Assign files (map ids) to samples (None = Unassigned); missing samples are created. One undo entry."""
    bad = [k for k in assignments if project.file(k) is None]
    if bad:
        raise KeyError(f"not in the project: {bad}")
    before = history.snapshot(project)
    created = []
    for sid in sorted({v for v in assignments.values() if v}):
        if project.sample_info(sid) is None:
            project.save_sample_info(SampleInfo(id=sid))
            created.append(sid)
    by: dict[str | None, list[str]] = {}
    for mid, sid in assignments.items():
        by.setdefault(sid or None, []).append(mid)
    for sid, mids in by.items():
        project.assign(mids, sid)
    history.commit(project, f"assign {len(assignments)} file(s)" + (" by Claude" if _claude() else ""), before)
    return {"assigned": assignments, "samples_created": created}


# ---- tables of results --------------------------------------------------------------------------------------------
def _rows_of(project: Project, step) -> dict[str, list[dict]]:
    """Tables of a step as {sheet: [row dicts]} for results without CSV / XLSX outputs."""
    def js(name):
        r = step.outputs.get(name)
        return json.loads((project.root / r.path).read_text(encoding="utf-8")) if r else {}
    s = js("summary")
    if step.op == "elastic.run":
        out = {"E": [dict(r) for r in s.get("E_table", [])]}
        an = s.get("anisotropy") or {}
        if an:
            out["anisotropy"] = [{"average": k, **(v if isinstance(v, dict) else {"value": v})} for k, v in an.items()]
        return out
    flat: list[dict] = []

    def walk(prefix, v):
        if isinstance(v, dict):
            for k, x in v.items():
                walk(f"{prefix}.{k}" if prefix else str(k), x)
        elif isinstance(v, (list, tuple)) and v and all(not isinstance(x, (dict, list)) for x in v):
            flat.append({"quantity": prefix, "value": ", ".join(str(x) for x in v)})
        elif not isinstance(v, (list, tuple)):
            flat.append({"quantity": prefix, "value": v})
    walk("", s)
    out = {"summary": flat}
    if step.op == "recon.run" and s.get("sweep"):
        cols = ["config"] + list(s.get("sweep_columns", []))
        out["merge_sweep"] = [dict(zip(cols, [f"{m} {t:g}"] + list(r)))
                              for (m, t), r in zip(s.get("sweep_configs", []), s["sweep"])]
    return out


def export_table(project: Project, step_id: str, fmt: str, target: str | Path, table: str | None = None) -> ExportEntry:
    """A result's table as CSV / XLSX to `target`, logged in the export log (not a recipe step). table = which CSV
    output of a grain-size step (summary_table, alpha_grains, colonies, prior_beta; default summary_table) or which
    sheet of other results (CSV: one table; XLSX: all sheets)."""
    from .service import find_step, write_csv, write_xlsx  # noqa: PLC0415

    if fmt not in TABLE_FORMATS:
        raise ValueError(f"table format {fmt!r}; choose csv or xlsx")
    s = find_step(project, step_id)
    t = Path(target)
    t.parent.mkdir(parents=True, exist_ok=True)
    outs = {k: r for k, r in s.outputs.items() if r.kind in TABLE_FORMATS}
    if outs:
        if fmt == "xlsx" and "workbook" in outs and table is None:
            shutil.copy2(project.root / outs["workbook"].path, t)
        else:
            name = table or ("summary_table" if "summary_table" in outs else next(iter(outs)))
            if name not in outs:
                raise ValueError(f"table {name!r}; this result has {sorted(outs)}")
            src = project.root / outs[name].path
            if src.suffix.lower() == f".{fmt}":
                shutil.copy2(src, t)
            else:
                import pandas as pd  # noqa: PLC0415

                df = pd.read_csv(src)
                df.to_excel(t, index=False) if fmt == "xlsx" else df.to_csv(t, index=False)
    else:
        rows = _rows_of(project, s)
        if not any(rows.values()):
            raise ValueError(f"{s.op} {step_id} has no table to export")
        tabs = {k: {c: [r.get(c) for r in v] for c in dict.fromkeys(c for r in v for c in r)}
                for k, v in rows.items() if v}
        if fmt == "csv":
            name = table or next(iter(tabs))
            if name not in tabs:
                raise ValueError(f"table {name!r}; this result has {sorted(tabs)}")
            write_csv(t, tabs[name])
        else:
            write_xlsx(t, tabs)
    from .service import RESULT_EXPORT  # noqa: PLC0415

    return exportlog.append(project.root, ExportEntry(
        op=RESULT_EXPORT, params={"step": step_id, "format": fmt, **({"table": table} if table else {}),
                                  "figure_op": s.op, **{k: v for k, v in s.params.items() if k in ("map_id", "kind")}},
        backend=s.backend, versions=s.versions, file=str(t), sample_id=s.sample_id, map_id=s.params.get("map_id")))


# ---- opening files for Claude ---------------------------------------------------------------------------------------
def allowed_path(project: Project, name: str) -> Path:
    """A file Claude may open: a linked file (by map id, file name or path, also its JEOL .txt sidecar) or a file
    inside the project folder (outputs/, exports/, views/, reports of steps). Anything else is refused."""
    root = project.root.resolve()
    linked = {m.id: Path(m.file) for m in project.files()}
    if name in linked:
        return linked[name]
    p = Path(name)
    cands = [p] if p.is_absolute() else [root / p]
    for c in cands:
        try:
            r = c.resolve()
        except OSError:
            continue
        if r.is_file() and (r == root or root in r.parents) and "chat" not in r.relative_to(root).parts[:1]:
            return r
        for f in linked.values():
            fr = f.resolve()
            if r == fr or (r.suffix.lower() == ".txt" and r.with_suffix("") == fr.with_suffix("")):
                return r
    by_name = [f for f in linked.values() if f.name == name] or \
        [Path(m.file) for m in project.files() if m.display_name and m.display_name == name]   # display name
    if len(by_name) == 1:
        return by_name[0]
    raise PermissionError(f"{name!r} is not a file of this project: give a map / file id (project_summary), the name "
                          "of a linked file, or a path inside the project folder (step outputs, exports, figures)")


def open_file(project: Project, name: str, max_px: int = 1568, max_chars: int = 20000, sheet: str | None = None
              ) -> dict:
    """{'kind': 'image', 'png': bytes, 'note'} or {'kind': 'text', 'text', 'note'} for a project file."""
    f = allowed_path(project, name)
    if not f.is_file():
        raise FileNotFoundError(f"{f} is missing (Files tab: Find missing)")
    ext = f.suffix.lower()
    size = f.stat().st_size
    if ext in IMAGE_EXT:
        from PIL import Image  # noqa: PLC0415

        Image.MAX_IMAGE_PIXELS = None
        with Image.open(f) as im:
            w0, h0 = im.size
            im.draft("RGB", (max_px, max_px))
            im = im.convert("RGBA" if im.mode in ("RGBA", "LA", "P") else "RGB")
            im.thumbnail((max_px, max_px))
            buf = io.BytesIO()
            im.save(buf, "PNG", optimize=True)
        return {"kind": "image", "png": buf.getvalue(), "file": str(f),
                "note": f"{f.name}: {w0} x {h0} px" + (f", shown downscaled to {im.size[0]} x {im.size[1]} px"
                                                        if (w0, h0) != im.size else "")}
    if ext in (".xlsx", ".xls"):
        import pandas as pd  # noqa: PLC0415

        books = pd.read_excel(f, sheet_name=sheet if sheet else None)
        books = books if isinstance(books, dict) else {sheet: books}
        text = "\n\n".join(f"## sheet {k} ({len(v)} rows)\n" + v.to_csv(index=False) for k, v in books.items())
    elif ext in TEXT_EXT or size < 2_000_000:
        with open(f, encoding="utf-8", errors="replace") as fh:
            text = fh.read(max_chars + 1)
        if ext not in TEXT_EXT and "\x00" in text:
            raise ValueError(f"{f.name} is a binary file ({ext}); only images and text / table files can be opened")
    else:
        raise ValueError(f"{f.name} ({ext}, {size / 1e6:.0f} MB) is not an image or a text / table file")
    cut = len(text) > max_chars
    return {"kind": "text", "text": text[:max_chars], "file": str(f),
            "note": f"{f.name}: {size / 1e3:.0f} kB" + (f"; truncated to the first {max_chars} characters "
                                                       "(ask for a sheet / a smaller part)" if cut else "")}
