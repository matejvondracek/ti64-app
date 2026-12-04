"""Shared fixtures. Data live in data/test (git-ignored); tests that need them skip when missing.

Crops are made with:  python scripts/make_crops.py   (300: unit tests, 1000: reconstruction tests)
"""
from __future__ import annotations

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
    """Skip tests whose data are not available: marker up2 (the .up2 pattern files) and marker hough (the original
    Hough-indexed JU04_area*.ang exports; the restored JU04 maps are reindexed). TI64_RUN_UP2=1 / TI64_RUN_HOUGH=1
    run them again."""
    import os

    for marker, env in (("up2", "TI64_RUN_UP2"), ("hough", "TI64_RUN_HOUGH")):
        if os.environ.get(env) == "1":
            continue
        skip = pytest.mark.skip(reason=f"{marker} tests skipped (set {env}=1 to run them)")
        for item in items:
            if marker in item.keywords:
                item.add_marker(skip)


@pytest.fixture
def up2_file() -> Path:
    return _one(DATA, "*.up2")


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
