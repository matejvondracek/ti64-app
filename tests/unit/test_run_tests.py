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


def _opts(**kw):
    o = dict(heavy=True, max_attempts=3, min_free_gb=0.0, kill_free_gb=0.0, retry_wait=0, ram_wait=0,
             test_timeout=120, group_timeout=300, pytest_args=[], raw_argv=["(test)"])
    o.update(kw)
    return argparse.Namespace(**o)


def test_progress_line_counts_failures_and_time_left(tmp_path):
    import io
    import time

    out = io.StringIO()
    t0 = time.time() - 9.4 * 60
    pr = rt.Progress("matlab", 1, 5, t0, {"t::c": 120.0, "t::d": 60.0}, out=out)
    pr.feed([{"ev": "collected", "nodeids": ["t::a", "t::b", "t::c", "t::d"]},
             {"ev": "start", "nodeid": "t::a", "t": 0.0}, {"ev": "result", "nodeid": "t::a", "outcome": "passed",
                                                           "t": 30.0},
             {"ev": "start", "nodeid": "t::b", "t": 30.0},
             {"ev": "result", "nodeid": "t::b", "outcome": "failed", "text": "AssertionError", "t": 60.0}])
    s = out.getvalue()
    assert s.splitlines()[0] == "[matlab] 4 tests"
    assert "  FAILED t::b" in s                                   # printed when it fails
    line = pr.line()
    assert line.startswith("[matlab] 2/4 done - 1 passed, 1 failed, 0 skipped - 9.4 min")
    assert pr.estimate_left() == 180.0                            # c, d from earlier runs (no shared test: factor 1)
    assert line.endswith("about 3 min left")
    pr2 = rt.Progress("unit", 2, 5, time.time(), {}, out=io.StringIO())
    pr2.feed([{"ev": "collected", "nodeids": ["x"]}])
    assert pr2.line().startswith("[unit] attempt 2/5: 0/1 done")


def test_history_from_earlier_runs(tmp_path):
    import json

    w = tmp_path / "2026-01-01_000000_work"
    w.mkdir()
    (w / "unit_1.jsonl").write_text("\n".join(json.dumps(e) for e in [
        {"ev": "start", "nodeid": "a", "t": 10.0}, {"ev": "result", "nodeid": "a", "outcome": "passed", "t": 14.5}]))
    assert rt.load_history(tmp_path) == {"a": 4.5}
    assert rt.load_history(tmp_path, skip=w) == {}


def test_low_memory_stops_the_test_and_retries_it_alone(tmp_path, monkeypatch):
    """Free RAM below --kill-free-gb during a test: the process tree is stopped at once, that test runs again on its
    own, then the tests that did not run; per-test peak RAM is saved."""
    trigger, done = tmp_path / "low_ram_now", tmp_path / "ran_once"
    t = tmp_path / "test_mem.py"
    t.write_text(f"""
import time
from pathlib import Path
def test_a():
    pass
def test_big():
    if not Path({str(done)!r}).exists():
        Path({str(done)!r}).write_text('x')
        Path({str(trigger)!r}).write_text('x')      # the runner now sees 'no free RAM'
        time.sleep(60)
def test_c():
    pass
""", encoding="utf-8")
    real = rt.free_ram

    def fake():
        if trigger.exists():
            trigger.unlink()
            return 0
        return real()

    monkeypatch.setattr(rt, "free_ram", fake)
    res = rt.run_group("unit", [str(t)], _opts(kill_free_gb=0.5), "selftest", tmp_path, lambda m: None)
    by = {k.split("::")[-1]: v for k, v in res.tests.items()}
    assert {k: v.outcome for k, v in by.items()} == {"test_a": "passed", "test_big": "passed", "test_c": "passed"}
    assert res.attempts == 3 and "killed: free RAM below 0.5 GB" in res.notes[0]
    assert (tmp_path / "unit_2.args").read_text().strip().endswith("test_mem.py::test_big")     # alone
    assert (tmp_path / "unit_3.args").read_text().strip().endswith("test_mem.py::test_c")
    assert (tmp_path / "unit_1_memory.json").is_file()
