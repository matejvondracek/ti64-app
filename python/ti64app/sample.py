"""Sample sheet, one per EBSD map: entered by the user (GUI or MCP), never guessed by the app.

Fields: specimen ID, map file, input state (raw | OIM-cleaned), build direction (required),
4-point-bending geometry and load, position of the map on the specimen.

Conventions (docs/decisions.md):
- Map frame = the .ang loaded with EDAX setting 2: x to the right, y DOWN, z into the screen (D1).
- Build direction as an in-plane angle: measured from map +x toward map +y (D4). Because y points
  down, positive angles turn clockwise on screen. Example JU02 (thesis EBMX): S = -y -> 270 deg.
- Units (D2): microstructure um/deg, specimen geometry mm, load N, stress MPa; names carry the unit.
- Sample frame (CLAUDE.md): X = beam axis, Y = thickness (neutral axis at Y = 0), Z = width.
"""
from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

InputState = Literal["raw", "oim_cleaned"]
Axis = Literal["+X", "-X", "+Y", "-Y", "+Z", "-Z"]
PhaseRole = Literal["alpha", "beta", "other"]

_CLEANED = re.compile(r"clean", re.IGNORECASE)


def suggest_input_state(filename: str | Path) -> InputState:
    """Suggestion for the GUI/MCP default; the user confirms or changes it."""
    return "oim_cleaned" if _CLEANED.search(Path(filename).stem) else "raw"


def map_id_from_file(filename: str | Path) -> str:
    """Short map ID from a file name, e.g. 'EBM_Ti64_JU02_C_Area 3_...ang' -> 'JU02_C_Area3'."""
    stem = Path(filename).stem
    m = re.search(r"([A-Z]{2}\d{2})_?([A-Z])?_?(Area\s*\d+)?", stem)
    if m:
        parts = [p.replace(" ", "") for p in m.groups() if p]
        return "_".join(parts)
    return re.sub(r"[^A-Za-z0-9_-]+", "_", stem)[:40]


class BuildDirection(BaseModel):
    """Build direction in MAP coordinates. Give exactly one of `vector` or `angle_deg`."""
    vector: tuple[float, float, float] | None = None
    angle_deg: float | None = None          # in-plane, from +x toward +y (clockwise on screen)

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.vector is None) == (self.angle_deg is None):
            raise ValueError("build direction: give exactly one of 'vector' or 'angle_deg'")
        if self.vector is not None and math.hypot(*self.vector) < 1e-9:
            raise ValueError("build direction vector must not be zero")
        return self

    @property
    def unit_vector(self) -> tuple[float, float, float]:
        if self.angle_deg is not None:
            a = math.radians(self.angle_deg)
            v = (math.cos(a), math.sin(a), 0.0)
        else:
            n = math.sqrt(sum(c * c for c in self.vector))
            v = tuple(c / n for c in self.vector)
        return tuple(0.0 if abs(c) < 1e-12 else c for c in v)


class FourPointBending(BaseModel):
    outer_span_mm: float = Field(gt=0)
    inner_span_mm: float = Field(gt=0)
    width_mm: float = Field(gt=0)            # along sample Z
    thickness_mm: float = Field(gt=0)        # along sample Y
    load_N: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def _spans(self):
        if self.inner_span_mm >= self.outer_span_mm:
            raise ValueError("inner span must be smaller than outer span")
        return self


class MapPosition(BaseModel):
    """Where the map sits on the specimen: sample-frame position of the map origin (first pixel) and
    which sample axes the map +x / +y point along."""
    origin_X_mm: float = 0.0                 # along the beam axis, from the specimen centre
    origin_Y_mm: float = 0.0                 # through the thickness, from the neutral axis
    origin_Z_mm: float = 0.0                 # across the width, from the centre line
    map_x_axis: Axis = "+X"
    map_y_axis: Axis = "-Y"

    @model_validator(mode="after")
    def _orthogonal(self):
        if self.map_x_axis[1] == self.map_y_axis[1]:
            raise ValueError("map x and y axes must be along different sample axes")
        return self


AxisKey = Literal["x", "y", "z"]
AXIS_KEYS: tuple[str, str, str] = ("x", "y", "z")
AXIS_ROLE = {"x": "horizontal (x)", "y": "vertical (y)", "z": "normal (z, beam)"}
AXIS_VECTORS = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}


class MapAxes(BaseModel):
    """How the map's axes are named (fix 6.7.1 item 9), per map, prefilled from the sample's other maps.

    exact        (default) the build direction (angle / vector) and the position on the specimen define the specimen
                 frame; derived directions keep their names (BD, beam axis, thickness, width). Without a position the
                 map axes are used, named by the labels below (default x, y, z).
    approximate  the user names the map's horizontal (x), vertical (y) and normal (z, electron beam) axes, e.g. L / S /
                 T or BD / TD / ND, and marks one of them as the build direction. No rotation: the frame is the map
                 frame, only the names change. The labels appear wherever directions are named (pole-figure and IPF
                 axes, IPF direction choices, texture and elastic results, exports, MCP)."""
    mode: Literal["exact", "approximate"] = "exact"
    x_label: str = "x"
    y_label: str = "y"
    z_label: str = "z"
    build_axis: AxisKey | None = None        # approximate: which labelled axis is the build direction

    @field_validator("x_label", "y_label", "z_label")
    @classmethod
    def _label(cls, v: str) -> str:
        v = (v or "").strip()
        if not v or len(v) > 24:
            raise ValueError("axis labels: 1-24 characters")
        return v

    @model_validator(mode="after")
    def _distinct(self):
        if len({self.x_label.lower(), self.y_label.lower(), self.z_label.lower()}) < 3:
            raise ValueError("the three axis labels must differ")
        return self

    def label(self, k: str) -> str:
        return {"x": self.x_label, "y": self.y_label, "z": self.z_label}[k]

    @property
    def labels(self) -> dict[str, str]:
        return {k: self.label(k) for k in AXIS_KEYS}

    @property
    def build_direction(self) -> "BuildDirection | None":
        """Approximate mode: the marked axis as a map-frame build direction (sign irrelevant: directions are axial)."""
        if self.mode != "approximate" or self.build_axis is None:
            return None
        return BuildDirection(vector=AXIS_VECTORS[self.build_axis])

    def text(self) -> str:
        """'x = L, y = S (BD), z = T' for the map info."""
        return ", ".join((k if self.label(k) == k else f"{k} = {self.label(k)}")
                         + (" (BD)" if self.mode == "approximate" and self.build_axis == k else "") for k in AXIS_KEYS)


class SheetIncomplete(ValueError):
    """A step needs a value of the map sheet that the user has not entered (e.g. the build direction). Loading and
    most steps work without it; only the steps that need it raise this, naming what is missing and where to enter it.
    The GUI shows it with an 'Open map sheet' button (Files tab, this file selected)."""

    def __init__(self, map_id: str, missing: str, needed_for: str) -> None:
        self.map_id, self.missing, self.needed_for = map_id, missing, needed_for
        super().__init__(f"{needed_for} needs the {missing} of map {map_id!r}; enter it on the Files tab "
                         f"(select the file, section 'Map sheet')")


class SampleSheet(BaseModel):
    """Effective sheet of one map. Only the map ID, file and input state are needed to load it (phase 6.6 fix 2):
    the sample and the build direction may still be missing; steps that need the build direction call
    require_build_direction()."""
    map_id: str
    specimen_id: str | None = Field(None, min_length=1)
    map_file: str
    input_state: InputState
    build_direction: BuildDirection | None = None
    bending: FourPointBending | None = None
    position: MapPosition | None = None
    axes: MapAxes | None = None              # map axis names / exact vs approximate (fix 6.7.1); None = exact, x y z
    material: str = "Ti-6Al-4V"
    process: str = "EBM"
    notes: str = ""
    # {file phase id: role} set by the user when the crystal symmetry does not decide (ti64app.phases); None = by
    # symmetry. Part of what the load step depends on: changing it marks the map's results stale.
    phase_map: dict[str, PhaseRole] | None = None

    @field_validator("map_id")
    @classmethod
    def _safe_id(cls, v: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", v):
            raise ValueError("map_id: letters, digits, '_', '-', '.' only (max 64)")
        return v


# ---- phase 6.6: Project -> Sample -> files -----------------------------------------------------------
# SampleInfo = one specimen (entered once); MapInfo = one linked file, linked to its sample. A file's
# effective sheet (SampleSheet above, used by every EBSD op) = its MapInfo + the inherited sample values.
Role = Literal["tension", "middle", "compression"]
FileKind = Literal["ang", "image", "up2", "other"]
INHERITED = ("material", "process", "heat_treatment", "bending")       # sample values a file may override
_ID = re.compile(r"[A-Za-z0-9_.-]{1,64}")
_SAMPLE_IN_NAME = re.compile(r"(?<![A-Za-z0-9])([A-Z]{2}\d{2})(?!\d)")
IMAGE_SUFFIXES = {".bmp", ".tif", ".tiff", ".png", ".jpg", ".jpeg"}


def _check_id(v: str, what: str) -> str:
    if not _ID.fullmatch(v):
        raise ValueError(f"{what}: letters, digits, '_', '-', '.' only (max 64)")
    return v


class SampleInfo(BaseModel):
    """Specimen data, entered once and inherited by the sample's files."""
    id: str                                   # specimen ID, e.g. JU04
    material: str = "Ti-6Al-4V"
    process: str = "EBM"
    heat_treatment: str = ""
    bending: FourPointBending | None = None
    build_direction_specimen: Axis | None = None      # in the specimen frame (X beam, Y thickness, Z width)
    tension_side: Literal["+Y", "-Y"] | None = None   # which face is in tension (drives the role suggestion)
    notes: str = ""

    @field_validator("id")
    @classmethod
    def _safe(cls, v: str) -> str:
        return _check_id(v, "sample ID")


class MapInfo(BaseModel):
    """One linked file (by absolute path, never copied) and its map sheet. `None` = not entered / from sample."""
    id: str                                   # map ID (= map_id of the recipe steps)
    file: str                                 # absolute path
    kind: FileKind = "other"
    sample_id: str | None = None              # None = Unassigned
    size: int | None = None                   # when linked / last used by a step
    mtime: float | None = None
    head_hash: str | None = None              # sha256 of the first MB (Find missing: tells same-name files apart)
    input_state: InputState | None = None
    build_direction: BuildDirection | None = None
    position: MapPosition | None = None
    axes: MapAxes | None = None               # map axes: exact (BD + position) or approximate (labels + BD axis)
    role: Role | None = None
    phase_map: dict[str, PhaseRole] | None = None   # {file phase id: role}; None = by crystal symmetry
    notes: str = ""
    material: str | None = None               # per-file overrides of the sample values (INHERITED)
    process: str | None = None
    heat_treatment: str | None = None
    bending: FourPointBending | None = None
    # how the EBSD map was indexed (fix 5): 'hough' (microscope default) | 'spherical' (re-indexed in OIM Analysis);
    # None = no label. Metadata only (reports, exports, MCP); it changes no result.
    indexing: Literal["hough", "spherical"] | None = None
    indexing_asked: bool = False              # the 're-indexed with spherical indexing?' question was answered
    # fix 6.8.2 item 7: the name the app shows for this file (file lists, selectors, map info, reports, MCP results,
    # export names) while the file keeps its name on disk; None = the file name. See display_name().
    display_name: str | None = None

    @field_validator("id")
    @classmethod
    def _safe(cls, v: str) -> str:
        return _check_id(v, "map ID")

    @field_validator("display_name")
    @classmethod
    def _display(cls, v: str | None) -> str | None:
        v = " ".join((v or "").split())
        if not v:
            return None
        if len(v) > 120:
            raise ValueError("display name: at most 120 characters")
        return v


def display_name(m: "MapInfo | None", fallback: str = "") -> str:
    """THE name of a linked file in the app (fix 6.8.2 item 7): the display name the user gave it, else the file name.
    Every list, selector, title, report and MCP result uses this (or file_label), so the name is the same everywhere;
    the real file name stays visible in the file details (Files tab)."""
    if m is None:
        return fallback
    return m.display_name or Path(m.file).name


def file_label(m: "MapInfo") -> str:
    """'<sample> / <display name>' for the 'Sample / file' selectors and headers."""
    return f"{m.sample_id or 'Unassigned'} / {display_name(m)}"


_WIN_BAD = re.compile(r'[\\/:*?"<>|\x00-\x1f]+')


def export_stem(m: "MapInfo | None", map_id: str) -> str:
    """Start of export file names: the display name (Windows-safe, without the file's extension) when one is set,
    else the file name without extension (fix 6.8.4 item 7; the map ID when there is no file)."""
    if m is None:
        return map_id
    name = m.display_name or Path(m.file).stem
    suf = Path(m.file).suffix
    if suf and name.lower().endswith(suf.lower()):
        name = name[: -len(suf)]
    name = _WIN_BAD.sub("_", name).strip(" .")
    return name or map_id


INDEXING_LABELS = {"hough": "Hough", "spherical": "Spherical"}
OLD_PHASE_NAMES = ("Ti (alpha)", "Ti (beta)")         # OIM Analysis re-index exports; APEX: 'Ti (Titanium, alpha)'


def reindex_hint(path: str | Path) -> str | None:
    """Why an .ang looks re-indexed in OIM Analysis (spherical indexing): 'Rescan' in the file name, or the older
    phase names 'Ti (alpha)' / 'Ti (beta)' in its header (the raw APEX exports say 'Ti (Titanium, alpha)'). None =
    looks like a raw APEX (Hough) export: no question, no label."""
    p = Path(path)
    if p.suffix.lower() != ".ang":
        return None
    if "rescan" in p.name.lower():
        return "'Rescan' in the file name"
    try:
        from .io.ang import read_header  # noqa: PLC0415

        names = [" ".join(str(ph.get("MaterialName", "")).split()) for ph in read_header(p).phases]
    except OSError:
        return None
    old = [n for n in names if n in OLD_PHASE_NAMES]
    return f"phase names {', '.join(repr(n) for n in old)} (OIM Analysis re-index)" if old else None


def needs_indexing_question(m: "MapInfo") -> str | None:
    """The reason to ask 'Was this map re-indexed with spherical indexing?' (once per file), else None."""
    if m.kind != "ang" or m.indexing_asked or m.indexing is not None:
        return None
    return reindex_hint(m.file)


def indexing_label(m: "MapInfo | None") -> str | None:
    return INDEXING_LABELS.get(m.indexing) if m is not None and m.indexing else None


def file_kind(path: str | Path) -> FileKind | None:
    """Kind of a file to link; None for sidecars that are never listed: JEOL .txt (shown with their image) and PRIAS
    exports <map>_prias.txt next to their .ang (shown in its map sheet, used automatically)."""
    s = Path(path).suffix.lower()
    if s == ".txt":
        from .io.prias import ang_of, is_prias_file  # noqa: PLC0415

        if is_prias_file(path) and ang_of(path) is not None:
            return None
    if s == ".ang":
        return "ang"
    if s in IMAGE_SUFFIXES:
        return "image"
    if s == ".up2":
        return "up2"
    if s == ".txt" and any(Path(path).with_suffix(x).is_file() for x in (".bmp", ".tif", ".tiff", ".BMP", ".TIF")):
        return None
    return "other"


def suggest_sample_id(path: str | Path) -> str | None:
    """Sample ID from the file name, else from the folder names: JU04 in 9445_MVH1_JU04_SED_1.bmp,
    JU02 in EBM_Ti64_JU02_C_Area 3.ang. A suggestion only (the user confirms the list)."""
    p = Path(path)
    for part in [p.stem, *[q.name for q in p.parents][:3]]:
        m = _SAMPLE_IN_NAME.search(part)
        if m:
            return m.group(1)
    return None


def effective(m: MapInfo, s: SampleInfo | None, which: str) -> tuple[object, bool]:
    """(value, inherited) of an inheritable field."""
    own = getattr(m, which)
    if own is not None:
        return own, False
    return (getattr(s, which) if s is not None else None), True


def effective_sheet(m: MapInfo, s: SampleInfo | None) -> SampleSheet:
    """The SampleSheet the EBSD ops use: map values + inherited sample values. Loads with whatever is known: the
    input state falls back to the suggestion from the file name (CLAUDE.md: auto-suggested, the user can change it);
    sample and build direction stay None until entered (never guessed), see require_build_direction()."""
    ax = m.axes
    bd = ax.build_direction if ax is not None and ax.mode == "approximate" else m.build_direction
    return SampleSheet(map_id=m.id, specimen_id=s.id if s else None, map_file=m.file,
                       input_state=m.input_state or suggest_input_state(m.file), axes=ax,
                       build_direction=bd, bending=effective(m, s, "bending")[0], position=m.position,
                       material=effective(m, s, "material")[0] or "", process=effective(m, s, "process")[0] or "",
                       notes=m.notes, phase_map=m.phase_map)


def require_build_direction(sheet: SampleSheet, needed_for: str) -> BuildDirection:
    """The build direction of a map, or SheetIncomplete naming the step that needs it."""
    if sheet.build_direction is None:
        raise SheetIncomplete(sheet.map_id, "build direction", needed_for)
    return sheet.build_direction


SHEET_RESULT_KEYS = ("map_file", "input_state", "phase_map", "build_direction", "bending", "position", "axes")
BD_OPS = ("grainsize.run", "grainsize.figure", "grainsize.compare_oim")   # use the build direction (length / width)
FRAME_OPS = ("texture.run", "texture.export_odf", "elastic.run")     # use the frame: BD, position, axis labels


def stale_on_sheet_change(map_id: str, old: dict | None, new: dict):
    """Which steps of a map a sheet change makes stale (predicate on RecipeStep). File or input state: everything of
    the map (the cleanup preset depends on it). Build direction: only what uses it (grain size along / across BD,
    figures / exports coloured along 'build'), so entering it after loading keeps the loaded map, grains and
    reconstruction. Position / 4PB: nothing yet (no step uses them; the 4PB stress map will)."""
    import json  # noqa: PLC0415

    changed = {k for k in SHEET_RESULT_KEYS if (old or {}).get(k) != (new or {}).get(k)}
    if old is None or changed & {"map_file", "input_state", "phase_map"}:
        return lambda s: s.params.get("map_id") == map_id
    bd = "build_direction" in changed
    frame = bool(changed & {"build_direction", "position", "axes"})
    if bd or frame:
        return lambda s: s.params.get("map_id") == map_id and (
            (bd and (s.op in BD_OPS or '"build"' in json.dumps(s.params))) or (frame and s.op in FRAME_OPS))
    return lambda s: False


def missing_fields(m: MapInfo) -> list[str]:
    """What the user has not entered yet for a map (shown as hints; nothing here blocks loading)."""
    out = []
    if m.sample_id is None:
        out.append("sample")
    if m.input_state is None:
        out.append("input state (suggested from the file name until set)")
    if m.build_direction is None and (m.axes is None or m.axes.build_direction is None):
        out.append("build direction")
    return out


def split_sheet(sheet: SampleSheet, sample: SampleInfo | None) -> tuple[SampleInfo, dict]:
    """Legacy SampleSheet -> (SampleInfo, MapInfo fields). Values that differ from an existing sample become
    per-file overrides, so effective_sheet() gives the same sheet back."""
    if sample is None:
        if not sheet.specimen_id:
            raise ValueError("specimen_id is required to store a sheet")
        sample = SampleInfo(id=sheet.specimen_id, material=sheet.material, process=sheet.process,
                            bending=sheet.bending)
    m = {"input_state": sheet.input_state, "build_direction": sheet.build_direction, "position": sheet.position,
         "notes": sheet.notes, "phase_map": sheet.phase_map, "axes": sheet.axes}
    for k in ("material", "process", "bending"):
        if getattr(sheet, k) != getattr(sample, k):
            m[k] = getattr(sheet, k)
    return sample, m


def suggest_role(m: MapInfo, s: SampleInfo | None) -> tuple[Role | None, str]:
    """Role suggested from the position through the thickness (sample Y, neutral axis at 0) and the sample's
    tension side. Returns (role, reason); never guesses the tension side."""
    if m.position is None:
        return None, "enter the position on the specimen first"
    y = m.position.origin_Y_mm
    b = effective(m, s, "bending")[0]
    band = 0.1 * b.thickness_mm / 2 if b else 0.05
    if abs(y) <= band:
        return "middle", f"|Y| = {abs(y):g} mm ≤ {band:g} mm from the neutral axis"
    side = s.tension_side if s else None
    if side is None:
        return None, "set the tension side (+Y / -Y) on the sample sheet"
    role = "tension" if (y > 0) == (side == "+Y") else "compression"
    return role, f"Y = {y:g} mm, tension side {side}"
