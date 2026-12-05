"""Default export folder and file name, shared by the GUI Export dialogs and the MCP export tools (fix 6.8.5 items
7 and 10, reports 1246, 1249, 1329, 1333).

Folder: the folder of the last export of this map / image / mosaic (gui_state 'export_path'), else the folder of the
last export in the project ('export_folder'), else the user's Pictures folder: the order the Export dialog uses.
Name: <name>_<parts> built by exportname from what the export CONTAINS, with the name parts ticked in the dialog
(gui_state 'export_name_parts'); parts that do not apply (annotations on a map without any, a scale bar that is not
shown) are neither offered nor written.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .exportname import Part, build_name, map_parts, name_parts, next_free, safe_name
from .project import Project

EXT = {"png": ".png", "tiff": ".tif", "tif": ".tif", "svg": ".svg", "pdf": ".pdf", "bigtiff": ".tif", "jpg": ".jpg",
       "csv": ".csv", "xlsx": ".xlsx"}


def _gs(p: Project) -> dict:
    try:
        return p.gui_state() or {}
    except Exception:  # noqa: BLE001
        return {}


def default_folder(p: Project, mem_key: str | None = None) -> Path:
    """The Export dialog's first folder for this map / image / mosaic (mem_key: map id, 'mosaic:<step>:<det>',
    'image:<path>'; None = the project's last export folder)."""
    from .settings import pictures_dir  # noqa: PLC0415

    gs = _gs(p)
    if mem_key:
        mem = (gs.get("export_path") or {}).get(mem_key) or {}
        if mem.get("path") and Path(mem["path"]).parent.is_dir():
            return Path(mem["path"]).parent
    f = gs.get("export_folder") or (gs.get("export") or {}).get("map", {}).get("folder") or ""
    if f and Path(f).is_dir():
        return Path(f)
    return pictures_dir()


def project_exports_folder(p: Project) -> Path:
    """The project's own exports folder (always writable: it is inside the project)."""
    return p.root / "exports"


def folder_problem(folder: Path | str, create: bool = False) -> str:
    """'' when files can be written into `folder`, else a plain reason ('does not exist' / 'cannot be written').
    create=True (when exporting) makes a missing folder first; the Export dialog only checks. Probed with one
    exclusive create of a unique file name (no tempfile: on Windows its retries loop for a very long time on a folder
    without write permission)."""
    import os  # noqa: PLC0415
    import uuid  # noqa: PLC0415

    f = Path(folder)
    if create:
        try:
            f.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    if not f.is_dir():
        return f"the folder {f} does not exist" + (" and cannot be created" if create else "")
    probe = f / f".ti64_write_test_{uuid.uuid4().hex[:8]}"
    try:
        fd = os.open(probe, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        probe.unlink()
    except OSError as e:
        return f"the folder {f} cannot be written ({e.strerror or type(e).__name__})"
    return ""


class ExportFolderUnusable(ValueError):
    """The export folder does not exist or is not writable; nothing was written."""

    def __init__(self, problem: str, alternative: Path):
        self.problem, self.alternative = problem, alternative
        super().__init__(f"Not exported: {problem}. Nothing was written. Choose another folder, or save in the "
                         f"project's exports folder {alternative} (Claude panel tools: file='{alternative}\\').")


def ticked(p: Project) -> dict[str, bool]:
    return dict(_gs(p).get("export_name_parts") or {})


def has_annotations(p: Project, map_id: str, exported_only: bool = True) -> bool:
    """Whether the map has annotations that an export would draw (ROIs are not drawn)."""
    from .annotations import ROI_TYPES, load_annotations  # noqa: PLC0415

    try:
        items = load_annotations(p, map_id)
    except Exception:  # noqa: BLE001
        return False
    return any(a.type not in ROI_TYPES and (a.export or not exported_only) for a in items)


def _res_of(params: dict) -> str | None:
    m = params.get("mode") or "native"
    if params.get("format") in ("svg", "pdf") or m == "width":
        return "width"
    if m == "scale":
        return str(int(params.get("scale") or 2))
    return m


def map_name_parts(p: Project, params: dict) -> list[Part]:
    """Name parts of an export.map with these parameters (as the Export dialog shows them)."""
    from .ops_repair import is_repaired  # noqa: PLC0415

    mid = params["map_id"]
    roi_id = params.get("roi_id")
    region = roi_id or ("view" if params.get("roi") else "map")
    roi_name = None
    if roi_id:
        from .annotations import load_annotations  # noqa: PLC0415

        a = next((a for a in load_annotations(p, mid) if a.id == roi_id or a.text == roi_id), None)
        roi_name = (a.text or a.id) if a is not None else roi_id
    ann = bool(params.get("annotations")) and has_annotations(p, mid)
    try:
        rep = is_repaired(p, mid)
    except Exception:  # noqa: BLE001
        rep = False
    return map_parts(params.get("layer") or {}, overlays=params.get("overlays") or [], annotations=ann,
                     legends=params.get("legends") or [], region=region, roi_name=roi_name, crop=False,
                     fmt=params.get("format") or "png", res=_res_of(params), dpi=params.get("dpi"), repaired=rep)


def map_stem(p: Project, params: dict) -> str:
    from .sample import export_stem  # noqa: PLC0415

    mid = params["map_id"]
    return build_name(export_stem(p.file(mid) if mid in {m.id for m in p.files()} else None, mid),
                      map_name_parts(p, params), ticked(p))


def stitch_stem(p: Project, params: dict) -> str:
    """Default name of a mosaic export (sem.export of a stitch step), as the Stitch tab's Export dialog."""
    det = params.get("detector") or "BSE"
    sample = None
    try:
        sample = p.recipe().step(params["stitch"]).sample_id
    except Exception:  # noqa: BLE001
        pass
    with_strip = bool(params.get("info_strip"))
    mode = params.get("mode") or "native"
    res = ("width" if mode == "width" or params.get("format") in ("svg", "pdf") else
           f"1/{int(round(1 / float(params.get('scale') or 1)))}" if mode == "scale" and float(params.get("scale") or 1) < 1
           else "native")
    sb = with_strip or bool(params.get("scale_bar")) or any(i.get("kind") == "scale_bar"
                                                             for i in params.get("legends") or [])
    parts = name_parts(kind=f"{det}_mosaic", scale_bar="app" if sb else None, fmt=params.get("format") or "png",
                       res=res, dpi=params.get("dpi"))
    return build_name(sample or "mosaic", parts, ticked(p))


def figure_name(p: Project, step, current_map: str | None = None) -> tuple[str, str]:
    """(<name> of a figure export, the name as shown): the map's display name (else the file name); the sample name for
    a texture / elastic result over the whole sample (fix 6.8.4 item 7)."""
    from .sample import display_name, export_stem  # noqa: PLC0415

    mid = step.params.get("map_id") or current_map
    if step.params.get("region") == "sample" and step.sample_id:
        return step.sample_id, step.sample_id
    m_ = p.file(mid) if mid and mid in {m.id for m in p.files()} else None
    return export_stem(m_, mid or "figure"), display_name(m_, mid or "figure")


def figure_kind(step, variant: str | None) -> str:
    if step.op == "texture.run":
        return "PF" if (variant or "pf") == "pf" else "IPF_figure"
    if step.op == "elastic.run":
        return "E_3D" if variant == "sphere" else "E_projection"
    base_ = {"recon.figure": "recon_figure", "grainsize.figure": "grain_size_figure"}.get(step.op, "figure")
    k_ = step.params.get("kind")
    return f"{base_}_{k_}" if k_ else base_


def figure_parts(p: Project, step, fmt: str, variant: str | None) -> list[Part]:
    from .ops_repair import is_repaired  # noqa: PLC0415
    from .settings import load_settings  # noqa: PLC0415

    mid = step.params.get("map_id")
    try:
        rep = bool(mid) and step.params.get("region") != "sample" and is_repaired(p, mid)
    except Exception:  # noqa: BLE001
        rep = False
    return name_parts(kind=figure_kind(step, variant), repaired=rep, fmt=fmt, res="width",
                      dpi=load_settings().figure.dpi)


def result_stem(p: Project, step, fmt: str, variant: str | None = None, table: str | None = None) -> str:
    nm, _ = figure_name(p, step)
    if fmt in ("csv", "xlsx"):
        return safe_name("_".join(b for b in (nm, figure_kind(step, None), table) if b))
    return build_name(nm, figure_parts(p, step, fmt, variant), ticked(p))


def _usable(folder: Path, project_folder: Path | None) -> None:
    """Raise ExportFolderUnusable (plain message + the project's exports folder) before anything is computed."""
    why = folder_problem(folder, create=True)
    if why:
        raise ExportFolderUnusable(why, project_folder or folder)


def resolve_target(file: str | None, folder: Path, stem: str, ext: str,
                   project_folder: Path | None = None) -> tuple[Path, dict[str, Any]]:
    """Where an export goes: `file` (a full path), or <folder or file-as-folder>/<stem><ext> when `file` is None or
    an existing folder (or ends with a slash). A default name never overwrites: an existing file gets the next free
    number (name_2.png ...). Returns (path, info for the tool result)."""
    info: dict[str, Any] = {"default_folder": str(folder), "default_name": stem + ext}
    if file and not (Path(file).is_dir() or str(file).endswith(("/", "\\"))):
        _usable(Path(file).parent, project_folder)
        return Path(file), {**info, "name_from": "file argument"}
    base = Path(file) if file else folder
    _usable(base, project_folder)
    t = base / (stem + ext)
    if t.exists():
        t2 = next_free(t)
        info["renamed"] = f"{t.name} exists; saved as {t2.name} (nothing overwritten)"
        t = t2
    info["name_from"] = "default name (Export dialog scheme)" + (" in the given folder" if file else
                                                                 " in the default folder")
    return t, info


# ---- exported files (fix 6.8.5 item 11): rename / move / delete ONLY files the app exported ------------------------
def exported_file(p: Project, export_id: str):
    """The export log entry and its saved file (must exist); refuses anything not in the export log."""
    from . import exportlog  # noqa: PLC0415

    e = exportlog.get(p.root, export_id)
    if not e.file:
        raise ValueError(f"export {export_id} was only kept in the project (no saved file to change)")
    f = Path(e.file)
    if not f.is_file():
        raise FileNotFoundError(f"the exported file {f} no longer exists")
    return e, f


def manage_export(p: Project, export_id: str, action: str, new_name: str | None = None,
                  folder: str | None = None) -> dict[str, Any]:
    """rename (new_name, same folder; the extension is kept), move (to folder, same name) or delete the file an
    export saved. Only files in the export log; never overwrites (an existing target is refused). The log entry
    follows (file = new path, or '' after delete; the copy in the project stays, so export_again still works)."""
    import shutil  # noqa: PLC0415

    from . import exportlog  # noqa: PLC0415

    e, f = exported_file(p, export_id)
    entries = exportlog.load(p.root)
    if action == "delete":
        f.unlink()
        new = ""
    elif action in ("rename", "move"):
        if action == "rename":
            if not new_name:
                raise ValueError("rename needs new_name")
            t = f.with_name(safe_name(Path(new_name).stem if Path(new_name).suffix.lower() == f.suffix.lower()
                                      else new_name) + f.suffix)
        else:
            if not folder:
                raise ValueError("move needs folder")
            d = Path(folder)
            if not d.is_dir():
                raise FileNotFoundError(f"folder {d} does not exist")
            t = d / f.name
        if t.exists():
            raise FileExistsError(f"{t} already exists (nothing changed); choose another name")
        shutil.move(str(f), str(t))
        new = str(t)
    else:
        raise ValueError("action: rename | move | delete")
    for x in entries:
        if x.id == e.id:
            x.file = new
    exportlog.save(p.root, entries)
    return {"export_id": e.id, "action": action, "old_file": str(f), "file": new,
            "note": "the copy in the project (exports/<id>/) is kept; export_again can write it again"}
