"""Style of the texture / elastic figures (fix 6.8.3 items 10, 11; reports 1431, 1433).

One style per figure type (pf = pole figures, ipf = inverse pole figures, elastic = E(direction) projection and 3D
sphere): colour scale, colour-bar height (fraction of the plot height), values at the axis ends (elastic) and the
view orientation (elastic: which frame axis points right and up; out of the page = right x up, right-handed).

Where it lives: the project's gui_state.json ('fig_style' -> type -> fields), written at once like every view
setting; new projects start from Settings > figure > figure_styles ('Save as default'), else the defaults below.
The style a figure was drawn with is recorded in its step (params 'style'); a later style change redraws the figure
(service.render_figure_as) without re-running the analysis. Both backends get the same colour table.
"""
from __future__ import annotations

import re
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field, field_validator

FIG_TYPES = ("pf", "ipf", "elastic")
# colour scales offered (matplotlib names; MATLAB uses its own function when it has one, else the same RGB table)
COLORMAPS = {"turbo": "turbo", "viridis": "viridis", "parula": "parula (MATLAB)", "jet": "jet", "plasma": "plasma",
             "inferno": "inferno", "magma": "magma", "cividis": "cividis", "hot": "hot", "gray": "gray",
             "coolwarm": "coolwarm (diverging)"}
MATLAB_NATIVE = ("turbo", "parula", "jet", "hot", "gray")
AXES = ("+x", "-x", "+y", "-y", "+z", "-z")
ElasticPart = Literal["projection", "sphere"]


class FigStyle(BaseModel):
    colormap: str = "turbo"
    cbar_height: float = Field(0.8, ge=0.2, le=1.0)     # colour bar height / plot height
    show_values: bool = True                           # elastic: E at the axis ends
    view_right: str = "+x"                             # elastic: frame axis pointing right
    view_up: str = "+y"                                # elastic: frame axis pointing up

    @field_validator("colormap")
    @classmethod
    def _cm(cls, v: str) -> str:
        if v not in COLORMAPS:
            raise ValueError(f"colour scale {v!r}; choose one of {list(COLORMAPS)}")
        return v

    @field_validator("view_right", "view_up")
    @classmethod
    def _ax(cls, v: str) -> str:
        v = v.strip().lower()
        v = v if v[0] in "+-" else "+" + v
        if v not in AXES:
            raise ValueError(f"axis {v!r}; choose one of {AXES}")
        return v


def _vec(a: str) -> np.ndarray:
    v = np.zeros(3)
    v["xyz".index(a[1])] = 1.0 if a[0] == "+" else -1.0
    return v


def view_basis(right: str, up: str) -> np.ndarray:
    """Rows: the frame directions pointing right, up and out of the page (out = right x up). Raises for parallel
    axes."""
    r, u = _vec(right), _vec(up)
    if abs(r @ u) > 0.5:
        raise ValueError(f"'right' ({right}) and 'up' ({up}) must be different axes")
    return np.stack([r, u, np.cross(r, u)])


def row_axis(v: np.ndarray) -> str:
    k = int(np.argmax(np.abs(v)))
    return ("+" if v[k] > 0 else "-") + "xyz"[k]


_OPPOSITE = {"right": "left", "left": "right", "down": "up", "up": "down", "into the screen": "out of the screen",
             "out of the screen": "into the screen"}


def axis_label(labels: dict[str, str], axis: str) -> str:
    """Label of a signed frame axis ('+x' ... '-z'): a negative axis gets '−' and its screen direction flipped
    ('y (down)' -> '−y (up)'); labels without a known direction only get the '−'."""
    name = labels.get(axis[1], axis[1])
    if axis[0] == "+":
        return name
    m = re.fullmatch(r"(.*)\((.+)\)\s*", name)
    if m and m.group(2).strip() in _OPPOSITE:
        return f"−{m.group(1)}({_OPPOSITE[m.group(2).strip()]})"
    return f"−{name}"


def view_labels(labels: dict[str, str], B: np.ndarray) -> dict[str, str]:
    """Plot-axis labels (x = right, y = up, z = out) from the frame's axis labels (axis_label)."""
    return {k: axis_label(labels, row_axis(row)) for k, row in zip("xyz", B)}


def defaults(fig_type: str) -> FigStyle:
    from .settings import load_settings  # noqa: PLC0415

    d = (load_settings().figure.figure_styles or {}).get(fig_type) or {}
    try:
        return FigStyle.model_validate(d)
    except ValueError:
        return FigStyle()


def project_style(project, fig_type: str) -> FigStyle:
    """The project's style of a figure type (gui_state 'fig_style'), over the Settings default."""
    base = defaults(fig_type).model_dump()
    try:
        cur = (project.gui_state().get("fig_style") or {}).get(fig_type) or {}
    except Exception:  # noqa: BLE001
        cur = {}
    try:
        return FigStyle.model_validate({**base, **cur})
    except ValueError:
        return FigStyle.model_validate(base)


def set_project_style(project, fig_type: str, **values) -> FigStyle:
    """Change fields of a figure type's style in the project (atomic write of gui_state.json)."""
    if fig_type not in FIG_TYPES:
        raise ValueError(f"figure type {fig_type!r}; choose one of {FIG_TYPES}")
    st = FigStyle.model_validate({**project_style(project, fig_type).model_dump(), **values})
    view_basis(st.view_right, st.view_up)
    d = project.gui_state()
    d.setdefault("fig_style", {})[fig_type] = st.model_dump()
    project.save_gui_state(d)
    return st


def save_as_default(fig_type: str, style: FigStyle) -> None:
    from .settings import load_settings, save_preferences  # noqa: PLC0415

    s = load_settings()
    s.figure.figure_styles = {**(s.figure.figure_styles or {}), fig_type: style.model_dump()}
    save_preferences(s)


def colormap_rgb(name: str, n: int = 256) -> np.ndarray:
    """(n, 3) RGB table of a colour scale (parula: MATLAB's table where MATLAB draws; viridis in matplotlib)."""
    from matplotlib import colormaps  # noqa: PLC0415

    return np.asarray(colormaps[mpl_name(name)].resampled(n)(np.arange(n))[:, :3], float)


def mpl_name(name: str) -> str:
    """matplotlib colour map for a style name (parula has no matplotlib twin: viridis, the closest perceptual map)."""
    return {"parula": "viridis"}.get(name, name)
