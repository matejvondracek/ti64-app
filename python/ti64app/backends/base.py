"""AnalysisBackend protocol: one interface, two implementations (pymtex, matlab).

Rules (CLAUDE.md): same parameter names, units and defaults in both backends; results in a
backend-neutral schema; each backend also draws its own figures with the shared FigureStyle.
A feature missing in one backend raises BackendFeatureUnavailable with a clear message.

Objects stay inside the backend (pymtex: Python objects, matlab: the MATLAB session) and are
referenced by an EBSDHandle; arrays are fetched on demand with get_ebsd().

Planned core operations (added to both backends in the same change, with conformance tests):
cleanup, calc_grains, kam, gb_map, reconstruct_parent (variant graph), grain_geometry and
merge_colonies (grain size, phase 4), figures.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, Protocol, runtime_checkable

import numpy as np
from pydantic import BaseModel, Field, model_validator

from ..sample import InputState


class BackendFeatureUnavailable(NotImplementedError):
    """The requested operation is not available in this backend."""

    def __init__(self, op: str, backend: str):
        alt = "pymtex" if backend == "matlab" else "the other backend"
        super().__init__(f"{op} is not available in the {backend} backend. Run it with {alt}: Settings (gear icon, "
                         "top right) > Analysis backend, or the backend option of the step.")


class BackendUnavailable(RuntimeError):
    """The backend cannot run on this machine (e.g. MATLAB not installed)."""


class EngineRestarted(RuntimeError):
    """The backend's engine (MATLAB) died during a call and was restarted. Objects kept in the old session are
    gone (they are rebuilt from the recipe on the next use), so the interrupted step can simply be run again.
    The message is plain language for the GUI / MCP; `log_file` points to the engine log, `crash_dump` to the
    MATLAB crash dump if one was written."""

    def __init__(self, message: str, log_file: str | None = None, crash_dump: str | None = None):
        super().__init__(message)
        self.log_file = log_file
        self.crash_dump = crash_dump


# ---- parameters ----------------------------------------------------------------------------
class LoadParams(BaseModel):
    file: Path
    input_state: InputState                # part of the cache key; selects later presets
    setting: Literal[0, 1, 2, 3, 4] = 2    # EDAX setting, docs/decisions.md D1
    # {file phase id: name}: phases renamed at load (ti64app.phases: by crystal symmetry -> 'Ti (alpha)' /
    # 'Ti (beta)'); both backends number the phases as in the file header (single-phase file: 1)
    phase_names: dict[int, str] = {}


class CleanupParams(BaseModel):
    """Cleanup of a loaded map; the input map is never changed (a new map is returned).
    Order: CI threshold -> wild-spike removal -> noise removal (EBSD_part2.m) -> fill -> filter.
    Grains for noise/spike detection use alpha = 0 (MTEX 7 / pymtex), so not-indexed regions stay
    separate grains as in MTEX 6.1 (docs/decisions.md D7)."""
    ci_threshold: float | None = None          # pixels with CI < this become not indexed
    spike_removal: bool = False                # 1-pixel indexed grains at spike_angle_deg -> not indexed
    spike_angle_deg: float = 5.0
    noise_angle_deg: float = 3.0               # EBSD_part2 par.cleanAngle
    noise_max_indexed_px: int = 2              # EBSD_part2 par.noiseMaxIndexed (indexed grains <= this removed)
    noise_max_void_px: int = 4                 # EBSD_part2 par.noiseMaxVoid (not-indexed regions <= this filled)
    fill: bool = True                          # grain-dilation-like fill of removed noise + small voids
    hq_filter: bool = False                    # optional halfQuadraticFilter on the orientations
    hq_alpha: float = 0.5                      # regularisation strength of the filter
    hq_threshold_deg: float = 15.0             # filter does not smooth across misorientations above this


CLEANUP_PRESETS: dict[str, CleanupParams] = {
    # Setup guide 'Method notes': raw = CI < 0.1 removed first, then the EBSD_part2 noise cleanup
    "raw": CleanupParams(ci_threshold=0.1),
    # OIM-cleaned: CI already modified by OIM -> no CI filter; same noise cleanup (JU02 reference)
    "oim_cleaned": CleanupParams(ci_threshold=None),
}


# ---- cleanup as separate operations (phase 6.6 fix 5): each is its own recipe step on the output of the previous
# cleanup step of the map, so the user decides the order. Same names, units and defaults in both backends.
class CiThresholdParams(BaseModel):
    ci_threshold: float = Field(0.1, ge=0, le=1)          # indexed points with CI < this -> not indexed


class SpikeRemovalParams(BaseModel):
    spike_angle_deg: float = Field(5.0, gt=0)             # 1-pixel indexed grains at this angle -> not indexed


class NoiseRemovalParams(BaseModel):
    noise_angle_deg: float = Field(3.0, gt=0)             # EBSD_part2 par.cleanAngle
    noise_max_indexed_px: int = Field(2, ge=0)            # indexed grains <= this many pixels are removed
    fill: bool = True                                     # removed points take a neighbour's orientation


class VoidFillParams(BaseModel):
    max_void_px: int = Field(4, ge=0)                     # not-indexed regions <= this many pixels are filled
    angle_deg: float = Field(3.0, gt=0)                   # grain angle of the neighbour vote (which grain wins)


class GrainDilationParams(BaseModel):
    """OIM-style grain dilation: points belonging to no grain of at least min_grain_px (grains at tolerance_deg, hex /
    square neighbours) take the orientation and phase of the neighbouring grain with the most neighbours (ties: first
    neighbour in the fixed order W, E, NW, NE, SW, SE), repeated until nothing changes unless single_iteration."""
    tolerance_deg: float = Field(5.0, gt=0)               # OIM 'grain tolerance angle'
    min_grain_px: int = Field(2, ge=1)                    # OIM 'minimum grain size'
    multi_row: bool = False                               # OIM 'grain must span multiple rows'
    single_iteration: bool = True                         # OIM 'single iteration' (default on, fix 6.7.1)


class GrainCiParams(BaseModel):
    """Grain CI standardization (OIM Analysis 'Grain CI Standardization', fix 6.7.1): every indexed point of a grain
    (grains at tolerance_deg with at least min_grain_px points, as in grain dilation) gets the grain's average CI
    (default) or its maximum CI (as OIM). Orientations and phases are not changed; points outside such grains keep
    their CI. Usually run after grain dilation, so that a later CI threshold keeps whole grains."""
    tolerance_deg: float = Field(5.0, gt=0)               # OIM 'grain tolerance angle'
    min_grain_px: int = Field(2, ge=1)                    # OIM 'minimum grain size'
    mode: Literal["mean", "max"] = "mean"                 # grain's average CI | maximum CI (OIM)


class SmoothingParams(BaseModel):
    hq_alpha: float = Field(0.5, gt=0)                    # halfQuadraticFilter regularisation
    hq_threshold_deg: float = Field(15.0, gt=0)           # no smoothing across misorientations above this


CLEAN_OPS: dict[str, type[BaseModel]] = {
    "ci_threshold": CiThresholdParams, "spike_removal": SpikeRemovalParams, "noise_removal": NoiseRemovalParams,
    "void_fill": VoidFillParams, "grain_dilation": GrainDilationParams, "grain_ci": GrainCiParams,
    "smoothing": SmoothingParams}
CLEAN_LABELS = {"ci_threshold": "CI threshold", "spike_removal": "Wild-spike removal",
                "noise_removal": "Noise-grain removal", "void_fill": "Void fill", "grain_dilation": "Grain dilation",
                "grain_ci": "Grain CI standardization",
                "smoothing": "Smoothing (halfQuadraticFilter)"}
# 'Add default cleanup': the preset of the input state as separate steps in the default order (EBSD_part2.m)
DEFAULT_CLEANUP: dict[str, list[tuple[str, dict]]] = {
    "raw": [("ci_threshold", {"ci_threshold": 0.1}), ("noise_removal", {}), ("void_fill", {})],
    "oim_cleaned": [("noise_removal", {}), ("void_fill", {})],
}


def clean_params(operation: str, params: dict | None = None) -> BaseModel:
    if operation not in CLEAN_OPS:
        raise ValueError(f"unknown cleanup operation {operation!r}; known: {sorted(CLEAN_OPS)}")
    return CLEAN_OPS[operation].model_validate(params or {})


def cleanup_params_for(input_state: str, overrides: dict | None = None) -> CleanupParams:
    """Preset selected by the raw / OIM-cleaned toggle, with explicit user overrides on top."""
    base = CLEANUP_PRESETS[input_state].model_dump()
    base.update({k: v for k, v in (overrides or {}).items()})
    return CleanupParams.model_validate(base)


class CleanupReport(BaseModel):
    n_points: int
    n_indexed_before: int
    n_ci_removed: int
    n_spikes_removed: int
    n_noise_indexed_removed: int               # pixels of removed indexed noise grains
    n_small_void_px: int                       # not-indexed pixels in voids <= noise_max_void_px
    n_filled: int
    n_unfilled: int                            # pixels meant to be filled that had no indexed neighbour
    n_indexed_after: int
    n_filtered_changed: int = 0                # pixels changed by > 0.1 deg by the filter
    params: CleanupParams


class GrainParams(BaseModel):
    """Alpha grain segmentation (user decision 2026-10-31): grains bounded by HAGB >= hagb_deg;
    boundaries lagb_deg..hagb_deg inside grains are LAGB (MTEX calcGrains 'angle', [hagb lagb])."""
    hagb_deg: float = 15.0
    lagb_deg: float = 2.0
    alpha: float = 3.1                        # MTEX/pymtex default for gridded maps, passed explicitly
    min_px: int = 1


# Burgers alpha/alpha misorientation types between variants of one beta grain (angles, deg);
# computed in each backend from orientation.Burgers(csBeta, csAlpha) variants, these are labels only.
BURGERS_TYPES = (10.53, 60.0, 60.83, 63.26, 90.0)


class ColonyParams(BaseModel):
    """Alpha colony / packet segmentation (user decision 2026-10-31, docs/decisions.md D14): neighbouring
    alpha grains (laths) are merged when the misorientation of their MEAN orientations is within
    burgers_tol_deg of the Burgers type-1 alpha/alpha misorientation (10.53 deg about <0001>), i.e. the
    two laths share one {110}beta || (0001)alpha plane (same Ti packet). Merging is transitive (MTEX merge)."""
    burgers_tol_deg: float = 3.0


# per-grain geometry computed by MTEX in each backend (grain_geometry); same keys in both
GEOMETRY_KEYS = ("id", "perimeter_um", "caliper_long_um", "caliper_short_um", "caliper_long_angle_deg")


class MapParams(BaseModel):
    """Per-pixel orientation maps computed inside grains (decided per phase)."""
    kind: Literal["kam", "grod", "gos", "gnd"]
    kam_order: int = 1                        # kernel order (1st..3rd neighbours)
    kam_threshold_deg: float = 5.0            # cutoff: pairs above it are ignored (grain boundaries)
    gnd_phase: str = "Ti (alpha)"
    poisson: float = 0.34                     # Ti; screw line energy = 1 - nu (MTEX GND example)
    gnd_stencil: Literal["1hop", "oneSided", "full"] = "1hop"   # orientation gradient stencil (decisions D8)


@dataclass(frozen=True)
class GrainsHandle:
    backend: str
    id: str
    n_grains: int


@dataclass
class GrainsData:
    """Backend-neutral grains + boundaries. Pixel arrays in FILE order; grain ids are the backend's
    (equal numbering is not required; conformance compares partitions and statistics)."""
    pixel_grain_id: np.ndarray                # 0 = none
    grain: dict[str, np.ndarray]              # id, phase, n_px, area_um2, ecd_um, is_edge, mean_quat (n,4)
    boundary: dict[str, np.ndarray]           # x1 y1 x2 y2 length_um phase1 phase2 grain1 grain2
                                              # mis_deg (NaN unless same indexed phase) burgers_type (1..5, 0)
                                              # burgers_dist_deg inner (bool: LAGB inside a grain)

    def to_arrays(self) -> dict[str, np.ndarray]:
        out = {"pixel_grain_id": self.pixel_grain_id}
        out.update({f"grain_{k}": v for k, v in self.grain.items()})
        out.update({f"gb_{k}": v for k, v in self.boundary.items()})
        return out


# ---- handles and backend-neutral results --------------------------------------------------
@dataclass(frozen=True)
class EBSDHandle:
    backend: str
    id: str
    n_points: int


# Property names in the two engines differ (docs/data_audit.md); results always use the keys.
PROP_NAMES = {
    "pymtex": {"ci": "ci", "iq": "iq", "fit": "fit", "sem": "sem_signal"},
    "matlab": {"ci": "ci", "iq": "iq", "fit": "fit_prias", "sem": "sem"},
}
PHASE_NOT_INDEXED = 0


@dataclass
class EBSDData:
    """Per-pixel data in FILE row order (one entry per data row of the .ang, no padding)."""
    x: np.ndarray                      # um
    y: np.ndarray                      # um
    phase: np.ndarray                  # file phase numbers: 0 = not indexed, 1, 2, ... as in the header
    quat: np.ndarray                   # (n, 4) a, b, c, d; MTEX convention (crystal -> specimen); NaN if not indexed
    props: dict[str, np.ndarray] = field(default_factory=dict)   # ci, iq, fit, sem (neutral names)
    phase_names: dict[int, str] = field(default_factory=dict)
    grid: Literal["hex", "square"] = "hex"
    step_um: float = 0.0
    setting: int = 2
    # crystal reference frame per phase as the backend loaded it, e.g. 'X||a, Y||b*, Z||c' (fix 5); not in meta()
    # (recorded load outputs stay identical), stored in the load step's 'frame' output
    alignment: dict[int, str] = field(default_factory=dict)

    @property
    def n(self) -> int:
        return int(self.x.size)

    def to_arrays(self) -> dict[str, np.ndarray]:
        out = {"x": self.x, "y": self.y, "phase": self.phase, "quat": self.quat}
        out.update({f"prop_{k}": v for k, v in self.props.items()})
        return out

    def meta(self) -> dict:
        return {"phase_names": {str(k): v for k, v in self.phase_names.items()}, "grid": self.grid,
                "step_um": self.step_um, "setting": self.setting, "n": self.n}

    def save_npz(self, path: Path) -> None:
        np.savez(path, **self.to_arrays())

    @classmethod
    def from_npz(cls, path: Path, meta: dict) -> "EBSDData":
        with np.load(path, allow_pickle=False) as z:
            props = {k[5:]: z[k] for k in z.files if k.startswith("prop_")}
            return cls(z["x"], z["y"], z["phase"], z["quat"], props,
                       {int(k): v for k, v in meta["phase_names"].items()},
                       meta["grid"], meta["step_um"], meta["setting"])


def file_order(x: np.ndarray, y: np.ndarray, dy: float) -> np.ndarray:
    """Permutation that puts pixels into OIM file order (row-major: rows by y, then increasing x)."""
    row = np.round(y / dy).astype(np.int64)
    return np.lexsort((x, row))


@dataclass
class RenderSpec:
    """What a backend renderer draws (each backend draws its own figures, CLAUDE.md).
    Per-pixel arrays are in FILE order. Either `rgb` (n,3 in 0..1, NaN = no value, drawn white)
    or `values` (n, scalar, coloured with `cmap`/`clim` by the backend) is given.
    Overlays (boundaries, crack paths, ...) arrive as vector data: segments + colours."""
    rgb: np.ndarray | None = None
    values: np.ndarray | None = None
    cmap: str = "parula"
    clim: tuple[float, float] | None = None
    colorbar_label: str = ""
    seg: dict[str, np.ndarray] | None = None          # x1 y1 x2 y2 (um)
    seg_rgb: np.ndarray | None = None                 # (m, 3)
    seg_width: float = 0.75
    seg_widths: np.ndarray | None = None              # (m,) per-segment widths (overrides seg_width)
    legend: list[tuple[str, tuple[float, float, float]]] = field(default_factory=list)
    title: str = ""
    width_cm: float = 12.0
    dpi: int = 300
    scale_bar: bool = True
    # phase 5 (export): exact figure width (no tight crop), ROI limits, vector annotations
    exact: bool = False                               # figure exactly width_cm wide; map fills it if no decorations
    xlim: tuple[float, float] | None = None           # ROI in map coordinates (um)
    ylim: tuple[float, float] | None = None
    # fix 6.8.1 item 5: not-indexed measurements (file order mask) drawn in ni_rgb (0..1); ni_transparent = no colour
    # (alpha 0 on screen / in pixel exports; the figure background in backend figures)
    ni_mask: np.ndarray | None = None
    ni_rgb: tuple[float, float, float] | None = None
    ni_transparent: bool = False
    # fix 6.8.2 item 1: per-measurement colour overrides (n, 3) in 0..1, NaN rows = none (untransformed alpha of the
    # prior-beta maps), and measurements drawn transparent (px_clear; the figure background in backend figures)
    px_rgb: np.ndarray | None = None
    px_clear: np.ndarray | None = None
    prims: list[dict] = field(default_factory=list)   # drawing primitives, see annotations.to_primitives:
    #   {"type": "line", "xy": (k,2) um, "rgb", "width": pt}   {"type": "poly", "xy": (k,2), "rgb"}
    #   {"type": "text", "xy": (x, y), "text", "rgb", "size": pt}


def rgb_to_rgba8(rgb: np.ndarray) -> np.ndarray:
    """(n,3) colours 0..1 (NaN = no value) -> (n,4) uint8, alpha 0 where there is no value."""
    rgb = np.asarray(rgb, float).reshape(-1, 3)
    ok = np.all(np.isfinite(rgb), axis=1)
    out = np.zeros((rgb.shape[0], 4), np.uint8)
    out[ok, :3] = np.round(255 * np.clip(rgb[ok], 0, 1)).astype(np.uint8)
    out[ok, 3] = 255
    return out


def apply_not_indexed(colors: np.ndarray, spec: "RenderSpec") -> np.ndarray:
    """Per-measurement RGBA (n, 4 uint8) with the not-indexed colour of `spec` (both backends, viewer and pixel
    exports; fix 6.8.1 item 5), and the per-measurement overrides px_rgb / px_clear (fix 6.8.2 item 1)."""
    n = np.asarray(colors).shape[0]
    out = colors
    pr = getattr(spec, "px_rgb", None)
    if pr is not None and np.asarray(pr).shape[0] == n:
        pr = np.asarray(pr, float)
        ok = np.all(np.isfinite(pr), axis=1)
        if ok.any():
            out = np.array(out, copy=True)
            out[ok, :3] = np.round(255 * np.clip(pr[ok], 0, 1)).astype(np.uint8)
            out[ok, 3] = 255
    pc = getattr(spec, "px_clear", None)
    if pc is not None and np.asarray(pc).size == n and np.any(pc):
        out = np.array(out, copy=True)
        out[np.asarray(pc, bool).ravel()] = (0, 0, 0, 0)
    m = spec.ni_mask
    if m is None or not np.any(m) or n != m.size:
        return out
    out = np.array(out, copy=True)
    if spec.ni_transparent:
        out[m] = (0, 0, 0, 0)
    elif spec.ni_rgb is not None:
        out[m, :3] = np.round(255 * np.clip(np.asarray(spec.ni_rgb, float), 0, 1)).astype(np.uint8)
        out[m, 3] = 255
    return out


def solid_legend(legend) -> list:
    """Legend entries that have a colour (entries with rgb None are text-only rows of the app's legends)."""
    return [(l, c) for l, c in (legend or []) if c is not None]


def override_rgb(rgb: np.ndarray, spec: "RenderSpec") -> np.ndarray:
    """(n, 3) colours 0..1 with px_rgb / px_clear (NaN = transparent) and the not-indexed colour applied: what the
    backend figures draw (pymtex_plot, and the MATLAB render via the same arrays)."""
    rgb = np.array(rgb, float, copy=True)
    n = rgb.shape[0]
    if spec.px_rgb is not None and np.asarray(spec.px_rgb).shape[0] == n:
        pr = np.asarray(spec.px_rgb, float)
        ok = np.all(np.isfinite(pr), axis=1)
        rgb[ok] = pr[ok]
    if spec.px_clear is not None and np.asarray(spec.px_clear).size == n:
        rgb[np.asarray(spec.px_clear, bool).ravel()] = np.nan
    return rgb


def value_clim(values: np.ndarray, clim) -> tuple[float, float]:
    """Colour limits as both renderers use them: given clim, else [min, max] of the finite values."""
    if clim is not None and all(np.isfinite(clim)):
        lo, hi = float(clim[0]), float(clim[1])
    else:
        v = np.asarray(values, float)
        v = v[np.isfinite(v)]
        lo, hi = (float(v.min()), float(v.max())) if v.size else (0.0, 1.0)
    if hi <= lo:
        hi = lo + 1.0
    return lo, hi


@runtime_checkable
class AnalysisBackend(Protocol):
    name: str

    def is_available(self) -> bool: ...

    def unavailable_reason(self) -> str: ...

    def versions(self) -> dict[str, str]: ...

    def load_ebsd(self, params: LoadParams) -> EBSDHandle: ...

    def get_ebsd(self, handle: EBSDHandle) -> EBSDData: ...

    def release(self, handle: EBSDHandle) -> None: ...

    def handles(self) -> list[str]: ...

    # prior-beta reconstruction (phase 3)
    def reconstruct(self, handle: EBSDHandle, params: "ReconParams", log_file: str = "") -> tuple[EBSDHandle, dict]: ...

    def check_or(self, handle: EBSDHandle, params: "ReconParams") -> dict:
        """'Check OR refinement' (fix 6.8.8 item 1): the parent-to-child OR refined on the loaded map with the
        reconstruction's noise cleanup and alpha grains (params: cleanAngle, noiseMaxIndexed, noiseMaxVoid,
        segAngle, smoothIter, betaLattice). Returns {dev_deg (from Burgers), refined_quat, burgers_quat (a b c d,
        parent -> child), n_pairs_c2c (alpha/alpha grain pairs >= 5 deg), n_pairs_p2c (beta/alpha pairs, 0 unless
        beta > 1 % of the map), refined / burgers: {plane_parent_xyz, dir_parent_xyz} (parent-frame vectors the OR
        maps onto (0001) / [2-1-10] alpha), seconds}."""
        ...

    def get_recon(self, handle: EBSDHandle) -> "ReconData": ...

    def ipf_colors_quat(self, handle: EBSDHandle, phase: str, quat: np.ndarray, key: str, vec) -> np.ndarray: ...

    # EXPERIMENTAL scratch repair (fix 6.8.3 item 13): pymtex only until the user approves it, then MATLAB
    def burgers_pick(self, handle: EBSDHandle, parent_quat: np.ndarray, neigh_quat: np.ndarray,
                     neigh_w: np.ndarray, p2c_quat=None) -> tuple[np.ndarray, np.ndarray]:
        """For m parent (beta) orientations and k alpha neighbours each ((m, k, 4), NaN rows = no neighbour, weights
        (m, k)): the Burgers variant (orientation.Burgers(beta, alpha), 12 per parent) with the smallest weighted
        mean misorientation to the neighbours. Returns (quat (m, 4), that mean misorientation in deg (m))."""
        ...

    def burgers_variant_ids(self, handle: EBSDHandle, parent_quat: np.ndarray, quat: np.ndarray, p2c_quat=None
                            ) -> tuple[np.ndarray, np.ndarray]:
        """For m parent (beta) orientations and m alpha orientations: which of the 12 Burgers variants of its parent
        each alpha orientation is closest to (index into the backend's variant list) and the angle to it (deg)."""
        ...

    def misorientation_deg(self, handle: EBSDHandle, phase: str, qa: np.ndarray, qb: np.ndarray) -> np.ndarray:
        """Angle (deg) between orientations qa and qb ((n, 4) each) of one phase, with its crystal symmetry."""
        ...

    def replace_points(self, handle: EBSDHandle, idx: np.ndarray, quat: np.ndarray, phase: list[str] | np.ndarray,
                       flag: int) -> EBSDHandle:
        """A new map: the points idx (FILE order) get these orientations and phases (phase names), cleanup flag
        `flag` and prop 'repaired' = 1; every other point and the input map stay unchanged."""
        ...

    def render_chart(self, spec: "ChartSpec", out_png: Path) -> Path: ...


    # map viewer + pixel-exact export (phase 5)
    def cell_image(self, x: np.ndarray, y: np.ndarray, colors: np.ndarray, grid, background) -> np.ndarray:
        """(H, W, 4) uint8 image of a HEXAGONAL-grid map with every measurement (centres x, y in um, file order;
        RGBA colours (n, 4) uint8, alpha 0 = background) drawn as its regular hexagonal cell into `grid`
        (raster.PixelGrid, square pixels). Exports with >= 4 pixels per measurement (decisions D20): pymtex with
        the Python hexagon rasteriser (raster.hexagon_image), MATLAB with matlab/+ti64/hexRasterize.m."""
        ...

    def measurement_colors(self, spec: RenderSpec) -> tuple[np.ndarray, dict]:
        """(n, 4) uint8 RGBA colour of every measurement (file order) as this backend draws `spec`:
        spec.rgb as given, or spec.values through the backend's colour map `spec.cmap` (MATLAB colormaps
        in MATLAB, matplotlib equivalents in pymtex, 256 levels, k = round(255 t)). Alpha 0 = no value.
        Info: {"clim": (lo, hi), "cmap": name, "colorbar": (256, 4) uint8 or None}."""
        ...

    # grain size (phase 4)
    def grain_geometry(self, gh: GrainsHandle) -> dict[str, np.ndarray]:
        """Per grain (MTEX): id, perimeter_um (outer loop), caliper_long_um / caliper_short_um (longest /
        shortest projection width of the outline), caliper_long_angle_deg (direction of the longest
        caliper, from map +x toward +y, 0..180)."""
        ...

    def merge_colonies(self, gh: GrainsHandle, params: ColonyParams) -> GrainsHandle:
        """Alpha colonies: grains of `gh` merged by ColonyParams; get_grains / grain_geometry work on the
        result (pixel ids in file order, edge flags, mean orientations)."""
        ...


# ---- texture and elastic properties (phase 6.7) ------------------------------------------------------------------
# Both backends build the ODF (kernel density, de la Vallee Poussin kernel of the given halfwidth, MTEX calcDensity),
# evaluate pole / inverse pole figure densities in multiples of a random distribution (MRD), export the ODF in MTEX's
# text format, draw PF / IPF figures (equal-area, upper hemisphere, antipodal, one shared colour range, turbo;
# XRD_part2.m style) and rotate / average the single-crystal stiffness (MTEX tensors, Mainprice 2011,
# doi:10.1144/SP360.10). Orientations arrive ALREADY in the specimen frame (ti64app.texture), with weights.
#   odf_build(handle, phase, quat (n,4), weights (n,), halfwidth_deg) -> (OdfHandle, {max_mrd, texture_index, n})
#       handle: any map object of the map (gives the phase's crystal symmetry)
#   odf_pf(odfh, hkl, dirs (m,3)) -> (m,) MRD     odf_ipf(odfh, r (3,), crystal dirs (m,3) cartesian) -> (m,)
#   odf_export(odfh, path)                       render_texture(odfh, spec: TextureFigureSpec, out) -> Path
#   stiffness_rotate(handle, phase, quat, C66, weights=None) -> (C, S): weighted means (6,6) with weights,
#       per orientation (n,6,6) without; Voigt notation, GPa / 1/GPa, specimen frame
#   render_elastic(spec: ElasticFigureSpec, out) -> Path
@dataclass(frozen=True)
class OdfHandle:
    backend: str
    id: str
    phase: str


@dataclass
class TextureFigureSpec:
    """A pole-figure or inverse-pole-figure figure (one panel per pole / specimen direction)."""
    kind: Literal["pf", "ipf"]
    panels: list[dict]                       # pf: {"label", "hkl": tuple}; ipf: {"label", "vector": (x, y, z)}
    mode: Literal["density", "scatter", "both"] = "density"
    scatter_quat: np.ndarray | None = None   # (n, 4) orientations in the frame (scatter mode, subsampled)
    axis_labels: dict[str, str] = field(default_factory=lambda: {"x": "x", "y": "y", "z": "z"})
    clim: tuple[float, float] | None = None  # shared colour range (MRD); None = 0 .. max over all panels
    title: str = ""
    colormap: str = "turbo"                  # figstyle.COLORMAPS (fix 6.8.3 item 10)
    width_cm: float = 16.0
    dpi: int = 300
    marker_size: float = 2.0
    cbar_height: float = 0.8                 # colour bar height / panel height


@dataclass
class ElasticFigureSpec:
    """E(direction) of a stiffness matrix: the stereographic projection (upper hemisphere of the out-of-page axis) in
    the style of stereograph_settings.m, or the 3D surface: one figure each (fix 6.8.3 item 8, part). All vectors are
    in VIEW coordinates (x = right, y = up, z = out of the page; the op rotates the frame, figstyle.view_basis), so
    the renderers only draw. E on direction_grid(); named directions = markers; an axis that is also a named
    direction is labelled once, at the axis end (item 9)."""
    E: np.ndarray                            # (n_rho, n_phi) GPa on elastic.direction_grid
    rho_phi: np.ndarray                      # (2, n_rho, n_phi) rad
    E_surface: np.ndarray                    # (n_theta, n_phi) GPa over the full sphere (3D surface)
    theta_phi: np.ndarray                    # (2, n_theta, n_phi)
    axis_labels: dict[str, str] = field(default_factory=lambda: {"x": "x", "y": "y", "z": "z"})
    markers: list[tuple[str, tuple[float, float, float], float]] = field(default_factory=list)
    title: str = ""
    colormap: str = "turbo"
    width_cm: float = 18.0
    dpi: int = 300
    part: Literal["projection", "sphere"] = "projection"
    axis_E: dict[str, float] = field(default_factory=dict)   # E along the view axes x / y / z (GPa)
    show_values: bool = True                 # E next to the axis labels and markers
    cbar_height: float = 0.8
    clim: tuple[float, float] | None = None  # shared by both parts (None = min .. max of E_surface)



# per-pixel reconstruction state (prop 'recon_state' of the parent map, same codes in both backends)
RECON_NOT_INDEXED, RECON_REMOVED, RECON_TRANSFORMED, RECON_UNTRANSFORMED, RECON_RETAINED_BETA = 0, 1, 2, 3, 4
# fix 6.8.2 item 11: a pixel removed by the reconstruction's own noise cleanup and filled with the parent orientation,
# phase and parent grain of the grain it lies in (majority of its reconstructed neighbours, iterating inward)
RECON_FILLED = 5
RECON_STATE_NAMES = ("not_indexed", "removed_noise", "reconstructed_alpha", "untransformed_alpha", "retained_beta",
                     "filled_noise")
# fix 6.8.9 item 2: the OR check's fit quality, both backends: median misfit (deg) of the alpha/alpha pairs to the
# nearest predicted alpha/alpha misorientation and the share below 2 deg, for Burgers and for the refined OR
OR_MISFIT_KEYS = ("misfit_median_burgers_deg", "misfit_share2_burgers", "misfit_median_refined_deg",
                  "misfit_share2_refined")


@dataclass
class ReconData:
    """Backend-neutral reconstruction result besides the parent map itself.
    The parent map (get_ebsd of the reconstruction handle) is the loaded map with parent (beta)
    orientations on reconstructed pixels, the child orientation on untransformed alpha, removed noise
    = filled from its parent grain (RECON_FILLED, fix 6.8.2); props: parent_grain (id, 0 = none), recon_fit (deg,
    NaN), recon_state (codes above).
    grain: parent grains: id, n_px, area_um2, ecd_um, is_edge, mean_quat (n, 4).
    boundary: segments of the parent grains: x1 y1 x2 y2 length_um grain1 grain2 (0 = map edge or not
      a parent grain) mis_deg (between the two grains' MEAN parent orientations, NaN unless both sides
      are parent grains; EBSD_part2.m).
    pre_boundary: beta/beta boundaries between alpha grains BEFORE merging: x1 y1 x2 y2 length_um
      mis_deg (neighbour beta misorientation, EBSD_part2 diagnostics)."""
    grain: dict[str, np.ndarray]
    boundary: dict[str, np.ndarray]
    pre_boundary: dict[str, np.ndarray]

    def to_arrays(self) -> dict[str, np.ndarray]:
        out = {f"grain_{k}": v for k, v in self.grain.items()}
        out.update({f"gb_{k}": v for k, v in self.boundary.items()})
        out.update({f"pre_{k}": v for k, v in self.pre_boundary.items()})
        return out

    @classmethod
    def from_arrays(cls, d: dict[str, np.ndarray]) -> "ReconData":
        return cls({k[6:]: v for k, v in d.items() if k.startswith("grain_")},
                   {k[3:]: v for k, v in d.items() if k.startswith("gb_")},
                   {k[4:]: v for k, v in d.items() if k.startswith("pre_")})


@dataclass
class ChartSpec:
    """A bar chart (histogram) drawn by the active backend (matplotlib / MATLAB bar).
    Bin values are computed in Python, so both renderers show the same numbers."""
    centers: np.ndarray
    heights: np.ndarray
    bar_width: float
    xlabel: str = ""
    ylabel: str = ""
    title: str = ""
    log_y: bool = False
    vlines: list[tuple[float, str]] = field(default_factory=list)
    color: tuple[float, float, float] = (0.3, 0.45, 0.7)
    curves: list[tuple[np.ndarray, np.ndarray, str]] = field(default_factory=list)   # (x, y, label): fits
    width_cm: float = 12.0
    dpi: int = 300


class ReconParams(BaseModel):
    """Prior-beta reconstruction (docs/beta_reconstruction_method.md, EBSD_part2.m); angles in degrees.
    Names follow EBSD_part2.m `par`; defaults = the final JU02 run."""

    @model_validator(mode="before")
    @classmethod
    def _legacy_or(cls, d):
        """A recorded step without orChoice but with the old OR rule keeps that rule (replays unchanged)."""
        if isinstance(d, dict) and "orChoice" not in d and any(k in d for k in ("orMode", "orMaxDev", "orRefine")):
            d = {**d, "orChoice": "legacy"}
        return d

    cleanAngle: float = 3.0
    noiseMaxIndexed: int = 2
    noiseMaxVoid: int = 4
    segAngle: float = 1.5
    smoothIter: int = 5
    method: Literal["variantGraph", "graph"] = "variantGraph"
    vgThreshold: float = 5.0
    vgTolerance: float = 1.5
    vgNumIter: int = 3
    vgInflation: float = 1.05
    graphThreshold: float = 2.0
    graphTolerance: float = 1.5
    graphInflation: float = 1.6
    minProb: float = 0.0
    orRefine: bool = True
    orMaxDev: float = 1.0                     # refined OR used only if <= this from Burgers (visible setting)
    orMode: Literal["limit", "burgers", "refined"] = "limit"
    mergeMode: Literal["single", "progressive"] = "single"
    mergeThreshold: float = 3.0
    mergeStart: float = 1.0
    mergeStep: float = 0.5
    inclusionMaxSize: int = 5
    badFit: float = 3.0
    histMinECD: float = 5.0
    stepAngle: float = 4.0
    noiseAngle: float = 1.0
    hagbAngle: float = 10.0                   # prior-beta boundaries drawn black in the parent grain map
    misMapMin: float = 1.5                    # boundary misorientation map: shown from ...
    misMapMax: float = 8.0                    # ... colour scale max
    betaLattice: float = 3.32                 # parent beta a (A) ADDED when the map has no cubic phase (Settings)
    # fix 6.8.2 item 2: second voting round for the grains left untransformed: votes from their boundaries to the
    # parent grains already reconstructed (MTEX calcGBVotes 'p2c', as the MTEX 7.2 grain-graph / triple-point
    # examples), parent where the fit is within the threshold (probability ramp threshold +- tolerance / 2), then
    # mergeSimilar (mergeMode / mergeThreshold) and mergeInclusions again. Off = the first reconstruction only.
    reconsider: bool = False
    reconsiderThreshold: float = 2.5
    reconsiderTolerance: float = 1.0
    # fix 6.8.8 item 2: the OR is the user's explicit choice after 'Check OR refinement': 'burgers' (default) or
    # 'refined' (orQuat = the checked OR, parent -> child quaternion a b c d; orCheck = that check step, orCheckDev =
    # its deviation from Burgers in deg). 'legacy' = steps recorded before this choice existed: they replay with
    # orRefine / orMode / orMaxDev as recorded (refined in the run, used if within orMaxDev).
    # 2026-12-08: reconstructed beta grains with an ECD below minParentECD (um) are merged into a parent neighbour and
    # take its orientation; 0 = off (default: results as before). minParentHost: 'boundary' = the neighbour with the
    # longest shared boundary, 'orientation' = the one with the closest mean parent orientation
    minParentECD: float = Field(0.0, ge=0)
    minParentHost: Literal["boundary", "orientation"] = "boundary"
    # 2026-12-09: the same limit in pixels (minParentPx, 0 = off; either limit makes a grain small), and the same
    # merge for the untransformed alpha grains (no beta orientation found): smaller than minChildECD (um) or
    # minChildPx (px) -> merged into a parent neighbour (minChildHost: 'boundary' = longest shared boundary,
    # 'orientation' = the neighbour with a Burgers variant closest to the alpha orientation) and take its orientation
    minParentPx: int = Field(0, ge=0)
    minChildECD: float = Field(0.0, ge=0)
    minChildPx: int = Field(0, ge=0)
    minChildHost: Literal["boundary", "orientation"] = "boundary"
    orChoice: Literal["burgers", "refined", "legacy"] = "burgers"
    orQuat: list[float] | None = None
    orCheck: str | None = None
    orCheckDev: float | None = None
    sweep: list[tuple[str, float]] = [("single", 0.5), ("single", 3.0), ("single", 6.0), ("single", 8.0),
                                      ("progressive", 3.0)]
