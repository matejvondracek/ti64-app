"""Settings: machine paths (outside the repo) and the shared figure style.

Machine-specific paths are read from the first TOML file found in this order:
  1. the file named by the environment variable TI64_SETTINGS
  2. <repo>/settings.local.toml            (git-ignored)
  3. %APPDATA%/ti64app/settings.toml        (~/.config/ti64app/settings.toml elsewhere)
See settings.example.toml. Missing files are not an error; paths are then empty.
"""
from __future__ import annotations

import json
import os
import tomllib
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

REPO_ROOT = Path(__file__).resolve().parents[2]

BackendName = Literal["pymtex", "matlab"]
IpfKeyName = Literal["ipfHKLKey", "ipfTSLKey", "ipfHSVKey", "ipfSpotKey"]
RefDirection = Literal["X", "Y", "Z", "build", "custom"]


class Paths(BaseModel):
    mtex_path: str = ""
    matlab_root: str = ""
    literature_dir: str = ""
    data_dir: str = ""               # measurement data, read-only: <data_dir>/<sample>/EBSD and /SE_BSE (TI64_DATA_DIR)
    cache_dir: str = ""


class IpfKeySetting(BaseModel):
    key: IpfKeyName = "ipfHKLKey"
    direction: RefDirection = "Z"
    custom_vector: tuple[float, float, float] | None = None
    key_in_figure: bool = True          # False: export the key as its own image


ScaleBarStyleName = Literal["app", "mtex", "mtex_axes"]
Corner = Literal["bottom-left", "bottom-right", "top-left", "top-right"]


class ScaleBarSettings(BaseModel):
    """Scale bar (phase 6.7 fix 2, report 1925_idea), drawn the same way by both renderers, on screen and in exports:
      app        white box, black bar, label on top (the app's earlier one)
      mtex       semi-transparent dark box, white label "25 µm" above a white bar (MTEX 7 scaleBar)
      mtex_axes  as mtex, with the map axes drawn as white arrows and labelled (x right, y down, z = circled dot out of
                 / circled cross into the page; labels of the map sheet's axes, default x y z)
    length_um None = automatic "nice" length; size scales box, bar and text (1 = 22 % of the map width); opacity = the
    box's opacity (None = the style's default: app 0.88, MTEX 0.55)."""
    style: ScaleBarStyleName = "app"
    length_um: float | None = Field(None, gt=0)
    corner: Corner = "bottom-left"
    size: float = Field(1.0, gt=0.1, le=4.0)
    opacity: float | None = Field(None, ge=0, le=1)


LegendSlot = Literal["scale_bar", "colorbar", "ipf_key"]


class LegendStyle(BaseModel):
    """Look of one legend (fix 6.8.2 items 3-4, reports 2017 / 1835 / 1351), shared by the scale bar, the colour bar /
    swatch legend (KAM, GROD, GOS, GND, CI, IQ, fit; phase, ID and boundary legends) and the IPF key. Sizes are in
    points of the printed figure: the map printed at Settings > figure width (or the export width in mm), so text,
    arrows and bars keep their size whatever the box or the zoom (legends.py). Empty / None = the legend's default."""
    font: str = ""                                    # family ('' = MTEX styles Times New Roman bold, others Arial)
    font_pt: float = Field(8.0, ge=3, le=72)          # text size; arrows, bar thickness and padding follow it
    bold: bool | None = None                          # None = default (bold for the MTEX scale bars)
    orientation: Literal["horizontal", "vertical"] = "horizontal"
    title: bool = True                                # scale bar: the length label; colour bar: its quantity
    title_text: str = ""                              # '' = automatic (colour bar label; none for swatches / key)
    title_pos: Literal["top", "bottom"] = "top"
    ticks: int = Field(2, ge=2, le=11)                # colour bar tick labels (2 = both ends)
    number_format: str = ""                           # '' = 3 significant digits, else a Python format ('.1f', '.0f')
    box: bool = True
    box_color: str = ""                               # '' = default (white; dark for the MTEX scale bars), '#rrggbb'
    box_opacity: float | None = Field(None, ge=0, le=1)
    padding_pt: float | None = Field(None, ge=0, le=40)   # None = a third of the font size (as MTEX's scaleBar)


class FigureStyle(BaseModel):
    """Shared by both renderers (MATLAB +ti64/+plot and backends/pymtex_plot.py)."""
    # default IPF key: ipfTSLKey (OIM-like colours) for alpha Ti, ipfHKLKey for beta Ti (fix 6.8.4 item 3, report
    # 1006); maps that already had a key keep it (PREFS_VERSION migration, viewstate.pin_old_ipf_keys)
    ipf: dict[str, IpfKeySetting] = Field(
        default_factory=lambda: {"Ti (alpha)": IpfKeySetting(key="ipfTSLKey"), "Ti (beta)": IpfKeySetting()})
    colormap_scalar: str = "parula"     # CI / IQ / fit maps
    colormap_kam: str = "turbo"
    boundary_line_width: float = 1.0
    boundary_color: str = "k"
    scale_bar: bool = True
    scale_bar_style: ScaleBarSettings = Field(default_factory=ScaleBarSettings)   # default of new views (fix 6.7.2)
    # colour of not-indexed measurements on screen and in every export (fix 6.8.1 item 5): black | white | grey |
    # transparent | '#rrggbb'; each map can override it (Map colours section)
    not_indexed_color: str = "white"
    # fix 6.8.2: default look of new legends per kind ('Save as default' in the legend-style editor) and how the
    # prior-beta maps draw alpha that got no parent (untransformed) and the reconstruction's removed noise
    legend_styles: dict[str, LegendStyle] = Field(default_factory=dict)
    scale_bar_axes: list[Literal["x", "y", "z"]] = Field(default_factory=lambda: ["x", "y", "z"])
    untransformed_color: str = "grey"   # grey | black | white | transparent | alpha_ipf | '#rrggbb'
    filled_noise: bool = True           # show removed noise filled with its parent grain (False: as not indexed)
    # fix 6.8.3 item 10: default style of new projects per figure type (pf | ipf | elastic): colour scale, colour-bar
    # height, values at the axis ends, view orientation (figstyle.FigStyle; 'Save as default' on the result tabs)
    figure_styles: dict[str, dict] = Field(default_factory=dict)

    width_cm: float = 12.0
    dpi: int = 600


class MatlabSettings(BaseModel):
    """MATLAB engine options (phase 6.7 fix 2). software_opengl starts the engine with -softwareopengl (no GPU driver;
    the engine draws invisible figures only). Takes effect at the next engine start."""
    software_opengl: bool = False


class ClaudeSettings(BaseModel):
    """Claude panel (phase 6.8): your own Claude Code in a terminal on the right of the window, signed in with your
    Claude plan. model = Claude Code's --model ('' = Claude Code's default; aliases such as opus / sonnet / haiku or a
    full model name); claude_path = claude.exe if it is not on PATH; guide_done = the first-use guide was closed."""
    model: str = ""
    claude_path: str = ""
    guide_done: bool = False
    panel_width: int = 560


class FeedbackSettings(BaseModel):
    """Feedback button (fix 3.2): where GitHub issues go (the e-mail option was removed in fix 4; an 'email' key in
    old preference files is ignored)."""
    repo_url: str = "https://github.com/matejvondracek/ti64-app"


class PhaseSettings(BaseModel):
    """Lattice of the parent beta phase that the prior-beta reconstruction ADDS to maps without a cubic phase
    (raw APEX exports with alpha only, fix 6.7.1 item 1). a = 3.32 A as EBSD_part2.m (bcc Ti at room temperature)."""
    beta_lattice_a: float = 3.32       # angstrom


def _elastic():
    from .elastic import ElasticSettings  # noqa: PLC0415

    return ElasticSettings()


ThemeName = Literal["system", "light", "dark"]
PREFS_VERSION = 2        # 2 (fix 6.8.4): alpha IPF key default ipfHKLKey -> ipfTSLKey
PREF_KEYS = ("backend", "figure", "feedback", "elastic", "phases", "matlab", "claude", "auto_update", "theme",
             "prefs_version", "legacy_alpha_key")


class Settings(BaseModel):
    backend: BackendName = "pymtex"
    # fix 6.8.4 item 2: when a step changes the map, the results that depend on it are re-run automatically
    auto_update: bool = True
    # fix 6.8.4 item 5: the GUI's colours (maps, figures and exports keep their own); system = follow Windows
    theme: ThemeName = "system"
    prefs_version: int = PREFS_VERSION
    # the alpha IPF key the maps showed before the default changed ('' = none to keep; viewstate.pin_old_ipf_keys)
    legacy_alpha_key: str = ""
    paths: Paths = Field(default_factory=Paths)
    figure: FigureStyle = Field(default_factory=FigureStyle)
    feedback: FeedbackSettings = Field(default_factory=FeedbackSettings)
    elastic: "ElasticSettings" = Field(default_factory=_elastic)     # single-crystal constants (phase 6.7)
    phases: PhaseSettings = Field(default_factory=PhaseSettings)      # parent beta lattice (fix 6.7.1)
    matlab: MatlabSettings = Field(default_factory=MatlabSettings)    # engine options (fix 6.7.2)
    claude: ClaudeSettings = Field(default_factory=ClaudeSettings)    # Claude panel (phase 6.8)


def settings_file_candidates() -> list[Path]:
    c: list[Path] = []
    if os.environ.get("TI64_SETTINGS"):
        c.append(Path(os.environ["TI64_SETTINGS"]))
    c.append(REPO_ROOT / "settings.local.toml")
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    c.append(Path(base) / "ti64app" / "settings.toml")
    return c


def find_settings_file() -> Path | None:
    return next((p for p in settings_file_candidates() if p.is_file()), None)


def preferences_path() -> Path:
    """User preferences written by the Settings page (default backend, figure style), JSON.
    TI64_PREFS overrides the location (tests)."""
    if os.environ.get("TI64_PREFS"):
        return Path(os.environ["TI64_PREFS"])
    base = os.environ.get("APPDATA") or str(Path.home() / ".config")
    return Path(base) / "ti64app" / "preferences.json"


def load_settings(path: Path | None = None) -> Settings:
    """Machine paths from the TOML settings file + preferences saved by the Settings page.
    Returns defaults if neither exists."""
    path = path or find_settings_file()
    data: dict = {}
    if path is not None:
        with open(path, "rb") as fh:
            data = tomllib.load(fh)
    prefs = preferences_path()
    if prefs.is_file():
        p = json.loads(prefs.read_text(encoding="utf-8"))
        p = _migrate_prefs(p, prefs)
        data.update({k: v for k, v in p.items() if k in PREF_KEYS})
        # paths edited on the Settings page override the TOML file, field by field (empty = keep TOML)
        data["paths"] = {**data.get("paths", {}), **{k: v for k, v in p.get("paths", {}).items() if v}}
    return Settings.model_validate(data)


def save_preferences(settings: Settings, paths: dict[str, str] | None = None) -> Path:
    """Save the user-editable part (backend, figure style). Machine paths stay in the TOML file unless
    `paths` is given (Settings page): those fields are stored here and override the TOML file."""
    p = preferences_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    old = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
    d = settings.model_dump(mode="json", include=set(PREF_KEYS))
    d["paths"] = old.get("paths", {}) if paths is None else {k: v for k, v in paths.items() if k in Paths.model_fields}
    tmp = p.with_name(f".{p.name}.tmp")                 # atomic: temp file + rename
    tmp.write_text(json.dumps(d, indent=1), encoding="utf-8")
    tmp.replace(p)
    return p


def _migrate_prefs(p: dict, path: Path) -> dict:
    """Preferences of an older version: the alpha IPF key saved as the old default ipfHKLKey becomes the new default
    ipfTSLKey (fix 6.8.4 item 3); the old key is kept as legacy_alpha_key so maps opened before keep their colours.
    Written back once."""
    if int(p.get("prefs_version", 1) or 1) >= PREFS_VERSION:
        return p
    ipf = ((p.get("figure") or {}).get("ipf") or {})
    a = ipf.get("Ti (alpha)") or {}
    if a.get("key", "ipfHKLKey") == "ipfHKLKey":
        ipf["Ti (alpha)"] = {**a, "key": "ipfTSLKey"}
        p.setdefault("figure", {})["ipf"] = ipf
        p["legacy_alpha_key"] = "ipfHKLKey"
    p["prefs_version"] = PREFS_VERSION
    try:
        from .project import atomic_write_text  # noqa: PLC0415

        atomic_write_text(path, json.dumps(p, indent=1))
    except Exception:  # noqa: BLE001  (read-only preferences: migrated again next time)
        pass
    return p


def data_dir() -> Path | None:
    """The measurement-data folder (read-only for the app; <sample>/EBSD, <sample>/SE_BSE): the environment variable
    TI64_DATA_DIR, else paths.data_dir of the settings; None when neither is set."""
    v = os.environ.get("TI64_DATA_DIR") or load_settings().paths.data_dir
    return Path(v) if v else None


def pictures_dir() -> Path:
    """The user's Pictures folder (Windows known folder FOLDERID_Pictures, so OneDrive redirection is followed);
    ~/Pictures elsewhere or if the shell call fails; the home folder if that does not exist. Default export folder
    (fix 3.3). TI64_PICTURES_DIR overrides it (tests: never the user's real folder)."""
    forced = os.environ.get("TI64_PICTURES_DIR")
    if forced:
        try:
            Path(forced).mkdir(parents=True, exist_ok=True)
        except OSError:          # an unusable folder is named by the export checks (exportdefaults.folder_problem)
            pass
        return Path(forced)
    if os.name == "nt":
        try:
            import ctypes  # noqa: PLC0415
            import uuid  # noqa: PLC0415
            from ctypes import wintypes  # noqa: PLC0415

            class GUID(ctypes.Structure):
                _fields_ = [("Data1", wintypes.DWORD), ("Data2", wintypes.WORD), ("Data3", wintypes.WORD),
                            ("Data4", wintypes.BYTE * 8)]

            u = uuid.UUID("{33E28130-4E1E-4676-835A-98395C3BC3BB}")          # FOLDERID_Pictures
            g = GUID(u.fields[0], u.fields[1], u.fields[2], (wintypes.BYTE * 8).from_buffer_copy(u.bytes[8:]))
            out = ctypes.c_wchar_p()
            shell32, ole32 = ctypes.windll.shell32, ctypes.windll.ole32
            if shell32.SHGetKnownFolderPath(ctypes.byref(g), 0, None, ctypes.byref(out)) == 0:
                path = Path(out.value)
                ole32.CoTaskMemFree(out)
                if path.is_dir():
                    return path
        except Exception:  # noqa: BLE001
            pass
    p = Path.home() / "Pictures"
    return p if p.is_dir() else Path.home()


def logs_dir() -> Path:
    """GUI log files (the desktop app has no console): %APPDATA%/ti64app/logs (next to the preferences)."""
    return preferences_path().parent / "logs"


from .elastic import ElasticSettings  # noqa: E402  (forward reference of Settings.elastic)

Settings.model_rebuild()
