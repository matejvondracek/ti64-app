"""Shared fixtures. Test maps, crops and stitch tiles live in data/test (git-ignored); all other measurement data in
the read-only data folder (paths.data_dir, TI64_DATA_DIR; G:/SEM_data in the box) and are found with find_data() /
data_files(). Tests that need missing data skip naming the missing file; they never write next to the data.

Crops are made with:  python scripts/make_crops.py   (300: unit tests, 1000: reconstruction tests)
"""
from __future__ import annotations

import fnmatch
import functools
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
DATA = REPO / "data" / "test"
CROPS = DATA / "crops"
MAPS = ("JU02", "RI02", "RM02")


def _one(folder: Path, pattern: str) -> Path:
    hits = sorted(folder.glob(pattern))
    if not hits:
        pytest.skip(f"test data missing: {folder / pattern} (git-ignored; see docs/data_audit.md)")
    return hits[0]


# ---- measurement data outside the repo (read-only; G:\SEM_data in the box): <data_dir>/<sample>/EBSD, /SE_BSE ---------
def data_root() -> Path | None:
    """paths.data_dir of the settings (TI64_DATA_DIR overrides it); None when not set or not reachable."""
    from ti64app.settings import data_dir

    d = data_dir()
    return d if d is not None and d.is_dir() else None


@functools.lru_cache(maxsize=None)
def data_samples() -> tuple[str, ...]:
    """Every sample folder of the data folder: <data_dir>/<name> with an EBSD or SE_BSE subfolder (JU02, JU04, ...,
    whatever is there); tests that loop over real maps or images take all of them, never a fixed list."""
    root = data_root()
    if root is None:
        return ()
    return tuple(sorted(d.name for d in root.iterdir()
                        if d.is_dir() and ((d / "EBSD").is_dir() or (d / "SE_BSE").is_dir())))


@functools.lru_cache(maxsize=None)
def _listing(sample: str) -> tuple[Path, ...]:
    """Every file under <data_dir>/<sample>, listed once per session (the data drive is an HDD)."""
    root = data_root()
    if root is None or not (root / sample).is_dir():
        return ()
    return tuple(sorted(p for p in (root / sample).rglob("*") if p.is_file()))


def data_files(sample: str, pattern: str) -> list[Path]:
    """Files of <data_dir>/<sample> whose path relative to the sample folder matches `pattern` (fnmatch, case
    ignored, '*' also crosses folders), e.g. data_files('JU04', 'EBSD/*Area 1*_Rescan.ang'). Empty list when the data
    are not there (safe at collection time)."""
    base = (data_root() or Path(".")) / sample
    pat = pattern.lower()
    return [p for p in _listing(sample) if fnmatch.fnmatch(p.relative_to(base).as_posix().lower(), pat)
            or fnmatch.fnmatch(p.name.lower(), pat)]


def find_data(sample: str, *patterns: str) -> Path:
    """The first existing file for `patterns`, tried in order: the first pattern is the file the test was written for,
    the others are equivalent files that exist (some originals are missing, CLAUDE.md). Skips the test naming the
    exact missing file when none exists."""
    for pat in patterns:
        hits = data_files(sample, pat)
        if hits:
            return hits[0]
    root = data_root()
    where = (root / sample) if root else "paths.data_dir / TI64_DATA_DIR (not set or not reachable)"
    alt = f" (no equivalent either: {', '.join(patterns[1:])})" if len(patterns) > 1 else ""
    pytest.skip(f"missing data: {sample}/{patterns[0]} not found in {where}{alt}")


def reference_file(pattern: str) -> Path:
    """A file of the earlier results to reproduce: <data_dir>/reference/JU/<pattern> (copy of EBSD_data/JU of the
    Research Assignment). The JU02 map there is the same file as data/test's, which is used when the data folder is
    not reachable; anything else skips naming the missing file."""
    hits = data_files("reference", f"JU/{pattern}")
    if hits:
        return hits[0]
    local = sorted(DATA.glob(pattern))
    if local and "JU02" in pattern:
        return local[0]
    root = data_root()
    pytest.skip(f"missing data: reference/JU/{pattern} not found in "
                f"{root or 'paths.data_dir / TI64_DATA_DIR (not set or not reachable)'}")


def sample_folder(sample: str, sub: str = "") -> Path:
    """<data_dir>/<sample>/<sub>, or skip naming it."""
    root = data_root()
    f = (root / sample / sub) if root else None
    if f is None or not f.is_dir():
        pytest.skip(f"missing data: folder {sample}/{sub} not found in "
                    f"{root or 'paths.data_dir / TI64_DATA_DIR (not set or not reachable)'}")
    return f


@pytest.fixture(params=MAPS)
def crop300(request) -> Path:
    return _one(CROPS, f"*{request.param}*_crop300.ang")


@pytest.fixture
def crop300_ju02() -> Path:
    return _one(CROPS, "*JU02*_crop300.ang")


@pytest.fixture(params=MAPS)
def crop1000(request) -> Path:
    return _one(CROPS, f"*{request.param}*_crop1000.ang")


@pytest.fixture(params=MAPS)
def full_map(request) -> Path:
    return _one(DATA, f"*{request.param}*.ang")


def pytest_collection_modifyitems(config, items):
    """Tests marked matlab are skipped where MATLAB cannot run (Sandboxie box, TI64_NO_MATLAB=1); the user runs them
    outside the box with `scripts/run_tests.py matlab`. Data tests skip through find_data() naming the missing file."""
    from ti64app.backends.matlab_backend import in_sandboxie, matlab_blocked_reason

    if matlab_blocked_reason():
        why = MATLAB_BOX_SKIP if in_sandboxie() else f"MATLAB not available ({matlab_blocked_reason()})"
        skip_m = pytest.mark.skip(reason=why)
        for item in items:
            if "matlab" in item.keywords:
                item.add_marker(skip_m)


MATLAB_BOX_SKIP = "MATLAB not available in the box - run outside"


@pytest.fixture(autouse=True)
def _matlab_engine_guard(request, monkeypatch):
    """Only tests marked matlab may start the MATLAB engine (they are skipped in the Sandboxie box and run outside with
    `scripts/run_tests.py matlab`). Any other test that reaches MatlabBackend.engine() fails here with a clear
    message instead of starting MATLAB, waiting for a licence or hanging."""
    if request.node.get_closest_marker("matlab") is not None:
        return
    from ti64app.backends.matlab_backend import MatlabBackend

    def refuse(*_a, **_k):
        pytest.fail(f"{request.node.nodeid} tries to start the MATLAB engine but is not marked matlab. Add "
                    "@pytest.mark.matlab (MATLAB tests run outside the box: scripts/run_tests.py matlab), or set "
                    "TI64_NO_MATLAB=1 in the test if it checks the 'MATLAB unavailable' path.", pytrace=False)

    monkeypatch.setattr(MatlabBackend, "engine", refuse)
    monkeypatch.setattr(MatlabBackend, "_start", refuse)
    if request.config.getoption("--find-matlab-tests"):
        # behave as outside the box (MATLAB installed, mtex_path set), so tests that would start the engine there
        # reach the guard here too; TI64_NO_MATLAB / a missing mtex_path set by a test still count
        from ti64app.backends import matlab_backend as mb

        monkeypatch.setattr(mb, "in_sandboxie", lambda: False)
        monkeypatch.setattr(mb, "engine_package_problem", lambda: "")   # never import the real 'matlab' in the box
        # some backend methods import the 'matlab' package before they reach engine() (load_ebsd, _num, _mat); in
        # the box that loads MATLAB's DLLs and kills the process (0xC0000005): the import is refused like engine()
        if "matlab" not in sys.modules:
            monkeypatch.setattr(sys, "meta_path", [_RefuseMatlabImport(refuse)] + sys.meta_path)


class _RefuseMatlabImport:
    """meta_path finder that fails the test on `import matlab` / `import matlab.engine` (discovery mode only)."""

    def __init__(self, refuse) -> None:
        self.refuse = refuse

    def find_spec(self, name, path=None, target=None):
        if name == "matlab" or name.startswith("matlab."):
            self.refuse()
        return None


# ---- memory between modules (MATLAB group: peak 9.1 GB / 0.2 GB free on 2026-12-05) ------------------------------------
MATLAB_KEEP_GB = 2.5         # an engine that grew beyond this is quit at the end of a module (a new one starts if needed)
MATLAB_MIN_FREE_GB = 4.0     # ... and so is any engine when less RAM than this is free


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_teardown(item, nextitem):
    """At the end of each module (after its fixtures are torn down): release the backend objects the module left in
    the session (maps, grains, reconstructions in pymtex AND in the MATLAB workspace) and quit the MATLAB engine when
    the next module does not use it, when it grew beyond MATLAB_KEEP_GB or when free RAM is low. One engine at a
    time: the backend keeps one engine per process."""
    yield
    if nextitem is not None and nextitem.module is item.module:
        return
    why = module_cleanup(next_uses_matlab=nextitem is not None and nextitem.get_closest_marker("matlab") is not None)
    if why:
        print(f"\n[memory] {item.module.__name__}: {why}", flush=True)


def module_cleanup(next_uses_matlab: bool) -> str:
    """Release session objects, collect garbage, quit MATLAB if needed; returns what was done ('' = nothing)."""
    import gc

    done = []
    service = sys.modules.get("ti64app.service")
    if service is not None and service.SESSION:
        n = 0
        for key in list(service.SESSION):
            h = service.SESSION.pop(key, None)
            try:
                service.get_backend(key[2]).release(h)
                n += 1
            except Exception:  # noqa: BLE001  (engine gone / restarted)
                pass
        done.append(f"released {n} backend object(s)")
    gc.collect()
    backends = sys.modules.get("ti64app.backends")
    be = getattr(backends, "_instances", {}).get("matlab") if backends is not None else None
    if be is not None and getattr(be, "running", False):
        import psutil

        try:
            rss = psutil.Process(be._pid).memory_info().rss / 1024 ** 3 if be._pid else 0.0
        except psutil.Error:
            rss = 0.0
        free = psutil.virtual_memory().available / 1024 ** 3
        reason = ("the next module does not use it" if not next_uses_matlab else
                  f"it uses {rss:.1f} GB (> {MATLAB_KEEP_GB} GB)" if rss > MATLAB_KEEP_GB else
                  f"only {free:.1f} GB RAM free" if free < MATLAB_MIN_FREE_GB else "")
        if reason:
            be.close()
            gc.collect()
            done.append(f"MATLAB engine quit ({reason})")
    return "; ".join(done)


def pytest_addoption(parser):
    parser.addoption("--find-matlab-tests", action="store_true",
                     help="behave as outside the box in unmarked tests, so every test that would start the MATLAB "
                          "engine there fails on the MATLAB guard (finds missing matlab markers inside the box)")


@pytest.fixture
def up2_file() -> Path:
    """A real .up2 pattern file (only its header and a few patterns are read): the DED map in the data folder, else
    any JU04 one."""
    root = data_root()
    hits = sorted(root.glob("*.up2")) if root else []
    return hits[0] if hits else find_data("JU04", "EBSD/*.up2")


@pytest.fixture(autouse=True)
def _isolated_user_state(tmp_path_factory, monkeypatch):
    """Never write the user's real preferences or projects/ from tests."""
    monkeypatch.setenv("TI64_PREFS", str(tmp_path_factory.mktemp("prefs") / "preferences.json"))
    monkeypatch.setenv("TI64_PROJECTS_DIR", str(tmp_path_factory.mktemp("projects")))
    monkeypatch.setenv("TI64_CRASH_DIR", str(tmp_path_factory.mktemp("crashes")))
    monkeypatch.setenv("TI64_PICTURES_DIR", str(tmp_path_factory.mktemp("pictures")))   # default export folder


@pytest.fixture
def project(tmp_path):
    from ti64app.project import Project

    return Project.create("t", base=tmp_path)


def sample_params(map_file: Path, map_id: str = "JU02_c300", angle: float = 270.0) -> dict:
    return {"map_id": map_id, "specimen_id": "EBMX-1", "map_file": str(map_file),
            "input_state": "oim_cleaned", "build_direction": {"angle_deg": angle}}
