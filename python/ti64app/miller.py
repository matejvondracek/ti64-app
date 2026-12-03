"""Miller / Miller-Bravais index labels for figures (fix 6.8.3 item 7, report 1426).

Pole-figure titles are written without braces, one digit per index with a bar over negative ones (10-10 -> 1 0 1̄ 0);
crystal directions (IPF corners, IPF keys) keep their square brackets ([2 1̄ 1̄ 0]). The same text is produced for
matplotlib (mathtext), MATLAB (LaTeX interpreter) and HTML / plain Unicode (tables, GUI), so both backends and the
app label figures the same way.
"""
from __future__ import annotations

import re

_BRACKETS = "{}[]()<>"


def indices(label: str) -> tuple[list[int], str]:
    """'{10-10}' / '[2-1-10]' / '0001' / (1, 0, -1, 0) -> ([1, 0, -1, 0], bracket kind '' | '[' | '{' ...)."""
    if not isinstance(label, str):
        return [int(round(float(v))) for v in label], ""
    s = label.strip()
    br = s[0] if s and s[0] in "{[(<" else ""
    s = s.strip(_BRACKETS).strip()
    if re.fullmatch(r"-?\d+(\s+-?\d+)+", s):           # '1 0 -1 0'
        return [int(v) for v in s.split()], br
    if not re.fullmatch(r"(-?\d)+", s):
        raise ValueError(f"not a Miller index: {label!r}")
    return [int(v) for v in re.findall(r"-?\d", s)], br


def is_index(label) -> bool:
    try:
        indices(label)
        return True
    except (ValueError, TypeError, IndexError):
        return False


def mathtext(label, brackets: bool | None = None) -> str:
    """matplotlib mathtext: $1\\ 0\\ \\bar{1}\\ 0$ (brackets: None = keep [ ] of a direction, drop { } of a plane)."""
    v, br = indices(label)
    body = r"\ ".join(rf"\bar{{{abs(i)}}}" if i < 0 else str(i) for i in v)
    keep = (br == "[") if brackets is None else brackets
    return rf"$[{body}]$" if keep else rf"${body}$"


def latex(label, brackets: bool | None = None) -> str:
    """MATLAB 'Interpreter','latex': $1\\,0\\,\\bar{1}\\,0$."""
    v, br = indices(label)
    body = r"\,".join(rf"\bar{{{abs(i)}}}" if i < 0 else str(i) for i in v)
    keep = (br == "[") if brackets is None else brackets
    return rf"$[{body}]$" if keep else rf"${body}$"


def unicode(label, brackets: bool | None = None) -> str:
    """Plain text with a combining overline: '1 0 1̄ 0'."""
    v, br = indices(label)
    body = " ".join(f"{abs(i)}̅" if i < 0 else str(i) for i in v)
    keep = (br == "[") if brackets is None else brackets
    return f"[{body}]" if keep else body


def html(label, brackets: bool | None = None) -> str:
    v, br = indices(label)
    body = " ".join(f"<span style='text-decoration:overline'>{abs(i)}</span>" if i < 0 else str(i) for i in v)
    keep = (br == "[") if brackets is None else brackets
    return f"[{body}]" if keep else body


def title(label: str, fmt: str = "mathtext") -> str:
    """A pole-figure title: the index formatted (no braces); anything else unchanged."""
    if not is_index(label):
        return label
    return {"mathtext": mathtext, "latex": latex, "unicode": unicode, "html": html}[fmt](label, brackets=False)


def direction(label, fmt: str = "mathtext") -> str:
    """A crystal direction (IPF corner): [2 1̄ 1̄ 0]."""
    return {"mathtext": mathtext, "latex": latex, "unicode": unicode, "html": html}[fmt](label, brackets=True)
