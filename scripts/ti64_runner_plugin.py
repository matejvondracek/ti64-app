"""pytest plugin used by scripts/run_tests.py: streams collection and per-test results to a JSONL file
(env TI64_TEST_EVENTS) as they happen, so the runner still knows which tests finished when the process is
killed, runs out of memory or hangs. Not meant to be used on its own."""
from __future__ import annotations

import json
import os
import time

_PATH = os.environ.get("TI64_TEST_EVENTS")
_state: dict[str, dict] = {}


def _emit(rec: dict) -> None:
    if not _PATH:
        return
    rec["t"] = time.time()
    with open(_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec) + "\n")
        f.flush()
        os.fsync(f.fileno())


def pytest_collectreport(report):
    if report.failed:
        _emit({"ev": "collect_error", "nodeid": report.nodeid, "text": str(report.longrepr)[-6000:]})


def pytest_collection_finish(session):
    _emit({"ev": "collected", "nodeids": [i.nodeid for i in session.items], "rootdir": str(session.config.rootpath)})


def pytest_runtest_logstart(nodeid, location):
    _state[nodeid] = {"outcome": None, "text": "", "when": ""}
    _emit({"ev": "start", "nodeid": nodeid})


def pytest_runtest_logreport(report):
    st = _state.setdefault(report.nodeid, {"outcome": None, "text": "", "when": ""})
    if report.failed:
        if st["outcome"] != "failed":
            st.update(outcome="failed", when=report.when, text=str(report.longrepr)[-6000:])
    elif report.skipped and st["outcome"] is None:
        lr = report.longrepr
        reason = lr[2] if isinstance(lr, tuple) and len(lr) == 3 else str(lr or "")
        st.update(outcome="xfailed" if hasattr(report, "wasxfail") else "skipped", when=report.when,
                  text=str(reason)[-500:])
    elif report.passed and report.when == "call" and st["outcome"] is None:
        st.update(outcome="xpassed" if hasattr(report, "wasxfail") else "passed", when="call")
    if report.when == "call":
        st["duration"] = report.duration


def pytest_runtest_logfinish(nodeid, location):
    st = _state.pop(nodeid, {"outcome": None})
    _emit({"ev": "result", "nodeid": nodeid, "outcome": st.get("outcome") or "passed",
           "when": st.get("when", ""), "text": st.get("text", ""), "duration": st.get("duration")})
