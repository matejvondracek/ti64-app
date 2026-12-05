"""The app's user documentation for Claude (fix 6.8.5 item 12, report 1331_idea): documentation.md and docs/*.md
(decisions.md, beta_reconstruction_method.md, ...), read-only. list_pages / search / read are used by the read_docs
MCP tool so the Claude panel can answer "how do I ..." and compare the app's features with its tools."""
from __future__ import annotations

import re
from pathlib import Path

from .settings import REPO_ROOT

MAX_CHARS = 40_000


def pages() -> dict[str, Path]:
    """page name (path relative to the repository, '/' separators) -> file."""
    out: dict[str, Path] = {}
    main = REPO_ROOT / "documentation.md"
    if main.is_file():
        out["documentation.md"] = main
    for f in sorted((REPO_ROOT / "docs").glob("*.md")):
        out[f"docs/{f.name}"] = f
    return out


_SUMMARY = re.compile(r"^\s*(?:<details[^>]*>\s*)?<summary>(.*?)</summary>", re.IGNORECASE)


def _sections(text: str) -> list[tuple[int, int, str]]:
    """(line number from 0, level, heading) of the markdown headings. A collapsed block's <summary> line
    (<details><summary>Implementation: ...</summary>) counts as a heading one level below the heading it is under,
    so read_docs / search find the collapsed parts like any other section (fix 6.8.5+6)."""
    out = []
    in_code = False
    level = 1
    for i, line in enumerate(text.splitlines()):
        if line.startswith("```"):
            in_code = not in_code
        if in_code:
            continue
        m = re.match(r"^(#{1,6})\s+(.*\S)", line)
        if m:
            level = len(m.group(1))
            out.append((i, level, m.group(2)))
            continue
        s = _SUMMARY.match(line)
        if s and s.group(1).strip():
            out.append((i, min(level + 1, 7), re.sub(r"<[^>]+>", "", s.group(1)).strip()))
    return out


def list_pages() -> list[dict]:
    res = []
    for name, f in pages().items():
        t = f.read_text(encoding="utf-8", errors="replace")
        secs = _sections(t)
        res.append({"page": name, "title": secs[0][2] if secs else name, "lines": t.count("\n") + 1,
                    "sections": [h for _, lv, h in secs if lv <= 2][:60]})
    return res


def _resolve(page: str) -> Path:
    ps = pages()
    if page in ps:
        return ps[page]
    hits = [k for k in ps if Path(k).name.lower() == Path(page).name.lower()
            or Path(k).stem.lower() == page.lower()]
    if len(hits) == 1:
        return ps[hits[0]]
    raise KeyError(f"no documentation page {page!r}; pages: {', '.join(ps)}")


def search(query: str, max_hits: int = 30) -> list[dict]:
    """Lines matching every word of the query (case-insensitive), with their page, section and a few lines around."""
    words = [w.lower() for w in re.findall(r"\w+", query)]
    if not words:
        return []
    hits = []
    for name, f in pages().items():
        lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        secs = _sections("\n".join(lines))
        for i, line in enumerate(lines):
            window = " ".join(lines[max(0, i - 1): i + 2]).lower()
            if all(w in window for w in words) and any(w in line.lower() for w in words):
                sec = next((h for j, _, h in reversed(secs) if j <= i), "")
                hits.append({"page": name, "line": i + 1, "section": sec,
                             "text": "\n".join(lines[max(0, i - 2): i + 3])})
                if len(hits) >= max_hits:
                    return hits
    return hits


def read(page: str, section: str | None = None, start_line: int = 1, max_lines: int = 400) -> dict:
    """A page (or one section of it: the heading text, case-insensitive, up to the next heading of the same or a
    higher level) from start_line, at most max_lines lines / MAX_CHARS characters; next_line says where to go on."""
    f = _resolve(page)
    lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
    lo, hi = 0, len(lines)
    if section:
        secs = _sections("\n".join(lines))
        k = next((n for n, (_, _, h) in enumerate(secs) if h.lower() == section.lower()), None)
        if k is None:
            k = next((n for n, (_, _, h) in enumerate(secs) if section.lower() in h.lower()), None)
        if k is None:
            raise KeyError(f"no section {section!r} in {page}; sections: {[h for _, _, h in secs][:80]}")
        lo, lv = secs[k][0], secs[k][1]
        hi = next((j for j, l2, _ in secs[k + 1:] if l2 <= lv), len(lines))
        if _SUMMARY.match(lines[lo]):                     # a collapsed block ends at its </details>
            hi = next((j + 1 for j in range(lo, hi) if "</details>" in lines[j].lower()), hi)
    a = lo + max(0, start_line - 1)
    b = min(hi, a + max_lines)
    text = "\n".join(lines[a:b])
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS]
        b = a + text.count("\n") + 1
    return {"page": next(k for k, v in pages().items() if v == f), "section": section, "from_line": a + 1,
            "to_line": b, "total_lines": hi - lo, "text": text,
            "next_line": (b - lo + 1) if b < hi else None}
