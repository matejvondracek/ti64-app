"""ti64app: EBSD + BSE microstructure analysis of EBM Ti-6Al-4V.

Two interchangeable analysis backends (pymtex, MATLAB/MTEX) behind one interface
(`ti64app.backends.base.AnalysisBackend`), a service layer (project, recipe, jobs, settings),
Python-only modules (`ti64app.modules`) and three front ends (GUI, MCP server, CLI).
"""
__version__ = "0.0.1"

import os as _os
from pathlib import Path as _Path

# numba (used by mtex) keeps its JIT cache next to the package by default. Where site-packages is read-only (the
# Sandboxie box) that probe never ends on Windows: tempfile retries PermissionError on a directory up to 2**31 times,
# so the first map load hung with 100 % kernel CPU (2026-12-05). A per-user cache folder is always writable.
if not _os.environ.get("NUMBA_CACHE_DIR"):
    _os.environ["NUMBA_CACHE_DIR"] = str(_Path(_os.environ.get("LOCALAPPDATA") or _Path.home() / ".cache")
                                         / "ti64app" / "numba_cache")
