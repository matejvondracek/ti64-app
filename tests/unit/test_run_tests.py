"""scripts/run_tests.py: grouping, resource-failure detection, retry of a crashed test, no retry of a real
failure, summary with 'flaky (resources)'."""
import argparse
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "scripts"))
import run_tests as rt  # noqa: E402


def test_resource_patterns():
    assert rt.is_resource_failure("E   MemoryError")
    assert rt.is_resource_failure("numpy.core._exceptions._ArrayMemoryError: Unable to allocate 3.1 GiB")
    assert rt.is_resource_failure("OSError: [WinError 1455] The paging file is too small")
    assert rt.is_resource_failure("Failed: Timeout >1200.0s")
    assert not rt.is_resource_failure("AssertionError: assert 3 == 4")
    assert not rt.is_resource_failure("ValueError: bad step size")


def test_grouping():
    assert rt.classify_file(REPO / "tests/unit/test_gui_layout.py") == "gui"
    assert rt.classify_file(REPO / "tests/integration/test_gui_playwright.py") == "gui"
    assert rt.classify_file(REPO / "tests/unit/test_io.py") == "unit"
    assert rt.classify_file(REPO / "tests/conformance/test_load.py") == "conformance"
    g = rt.build_groups(["unit"], heavy=False)
    assert set(g) == {"unit"} and "tests/unit/test_io.py" in g["unit"]
    assert "tests/unit/test_gui_layout.py" not in g["unit"]
    g = rt.build_groups(["tests/unit/test_io.py"], heavy=False)
    assert g["unit"] == ["tests/unit/test_io.py"]
    assert rt.marker_expr("unit", False) == "not matlab and not slow"
    assert rt.marker_expr("matlab", True) == "matlab"


def test_retry_crash_but_not_real_failure(tmp_path):
    flag = tmp_path / "crashed_once"
    t = tmp_path / "test_fake.py"
    t.write_text(f"""
import os
from pathlib import Path
FLAG = Path({str(flag)!r})
def test_ok():
    pass
def test_crash_once():
    if not FLAG.exists():
        FLAG.write_text('x')
        os._exit(3)          # like a process killed for lack of memory
def test_real():
    assert 1 == 2
""", encoding="utf-8")
    opts = argparse.Namespace(heavy=True, max_attempts=3, min_free_gb=0.0, kill_free_gb=0.0, retry_wait=0,
                              ram_wait=0, test_timeout=120, group_timeout=300, pytest_args=[],
                              raw_argv=["(test)"])
    res = rt.run_group("unit", [str(t)], opts, "selftest", tmp_path, lambda m: None)
    by = {k.split("::")[-1]: v for k, v in res.tests.items()}
    assert res.attempts == 2
    assert by["test_ok"].outcome == "passed" and by["test_ok"].resource_hits == 0
    assert by["test_crash_once"].outcome == "passed" and by["test_crash_once"].resource_hits == 1
    assert by["test_real"].outcome == "failed"          # real failure: reported, not retried
    md = rt.summary_md([res], opts, rt.dt.datetime.now())
    assert "flaky (resources)" in md and "test_crash_once" in md and "failed (real)" in md
