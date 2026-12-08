"""The only way to run the tests (CLAUDE.md memory rule): groups one after another, each in a fresh process,
never in parallel, with automatic retries for resource problems.

    python scripts/run_tests.py                      # unit, conformance, integration, gui, matlab (no slow tests)
    python scripts/run_tests.py --heavy              # also the slow tests (full maps, reconstruction, browser)
    python scripts/run_tests.py unit gui             # only these groups
    python scripts/run_tests.py tests/unit/test_fix4.py tests/unit/test_io.py::test_x
    python scripts/run_tests.py --max-attempts 3 --min-free-gb 5

Groups: unit (tests/unit), conformance (tests/conformance), integration (tests/integration), gui (files that
use NiceGUI's simulated user or a browser), matlab (tests marked matlab, all folders).

Before each group: free RAM is checked; below --min-free-gb leftover processes started by tests (app
instances, browsers, MATLAB engines) are closed and the runner waits for memory to come back.
A group that is killed, runs out of memory, crashes or hangs (per-test timeout via pytest-timeout,
per-group timeout) is retried: free memory, wait --retry-wait s, rerun only the tests that did not finish
or failed for a resource reason. Real failures (assertions, exceptions in our code) are NOT retried.
While a group runs, a progress line is updated after every finished test (from the plugin's event file):
    [matlab] 57/127 done - 55 passed, 2 failed, 0 skipped - 9.4 min, about 11 min left
failures are printed as they happen; the number of tests per group (and in all) is printed before anything runs.
A test process tree is stopped at once when free RAM falls below --kill-free-gb (1.0 GB); the test that was running
is then retried alone. Per-test peak RAM is saved in the work folder (<group>_<attempt>_memory.json).
A summary is printed and saved to logs/test_runs/<date-time>.md (git-ignored).
Defaults come from [tool.ti64.run_tests] in pyproject.toml.
"""
from __future__ import annotations

import argparse
import datetime as dt
import gc
import json
import os
import re
import subprocess
import sys
import threading
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

import psutil

REPO = Path(__file__).resolve().parents[1]
GROUP_ORDER = ("unit", "conformance", "integration", "gui", "matlab")
GB = 1024 ** 3

# failure texts that mean "the PC ran out of something", not a bug in our code -> retried
RESOURCE_PATTERNS = [
    r"\bMemoryError\b", r"Unable to allocate", r"ArrayMemoryError", r"_ArrayMemoryError",
    r"paging file is too small", r"WinError 1455\]", r"WinError 8\]", r"Not enough memory resources",
    r"std::bad_alloc", r"out of memory", r"Failed: Timeout >", r"\+{5,} Timeout \+{5,}",
    r"matlab\.engine\.EngineError", r"MATLAB (?:engine|process)[^\n]{0,60}(?:terminated|died|cannot be found)",
    r"ERR_INSUFFICIENT_RESOURCES", r"Target page, context or browser has been closed",
]
_RES_RE = re.compile("|".join(RESOURCE_PATTERNS), re.IGNORECASE)


def is_resource_failure(text: str) -> bool:
    return bool(_RES_RE.search(text or ""))


def load_defaults() -> dict:
    d = {"max_attempts": 5, "min_free_gb": 4.0, "kill_free_gb": 1.0, "retry_wait_s": 30, "ram_wait_s": 600,
         "test_timeout_s": 1200, "group_timeout_s": 10800}
    try:
        cfg = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
        d.update(cfg.get("tool", {}).get("ti64", {}).get("run_tests", {}))
    except (OSError, tomllib.TOMLDecodeError):
        pass
    return d


# ----------------------------------------------------------------------------------------------- grouping
# GUI files: NiceGUI simulated user or a browser (import), or the screenshot click-through script
_GUI_RE = re.compile(r"^\s*(?:from|import)\s+\S*(?:user_simulation|playwright)|gui_screenshots\w*\.py", re.M)


def classify_file(path: Path) -> str:
    rel = path.resolve().relative_to(REPO).as_posix()
    try:
        if _GUI_RE.search(path.read_text(encoding="utf-8", errors="replace")):
            return "gui"
    except OSError:
        pass
    for g in ("conformance", "integration"):
        if rel.startswith(f"tests/{g}/"):
            return g
    return "unit"


def all_test_files() -> list[Path]:
    return sorted(p for p in (REPO / "tests").rglob("test_*.py") if "__pycache__" not in p.parts)


def build_groups(targets: list[str], heavy: bool) -> dict[str, list[str]]:
    """group -> list of pytest arguments (files or node ids)."""
    groups: dict[str, list[str]] = {g: [] for g in GROUP_ORDER}
    names = [t for t in targets if t in GROUP_ORDER or t == "all"]
    paths = [t for t in targets if t not in names]
    wanted = set(GROUP_ORDER) if (not targets or "all" in names) else set(names)
    for f in all_test_files():
        g = classify_file(f)
        if g in wanted:
            groups[g].append(f.relative_to(REPO).as_posix())
        if "matlab" in wanted:
            groups["matlab"].append(f.relative_to(REPO).as_posix())
    for t in paths:
        fpath = REPO / t.split("::")[0]
        if not fpath.exists():
            raise SystemExit(f"run_tests: no such test path: {t}")
        files = [fpath] if fpath.is_file() else sorted(fpath.rglob("test_*.py"))
        for f in files:
            arg = t if fpath.is_file() else f.relative_to(REPO).as_posix()
            g = classify_file(f)
            if arg not in groups[g]:
                groups[g].append(arg)
            if arg not in groups["matlab"]:
                groups["matlab"].append(arg)
    groups["matlab"] = sorted(set(groups["matlab"]))
    return {g: v for g, v in groups.items() if v}


def marker_expr(group: str, heavy: bool) -> str:
    m = "matlab" if group == "matlab" else "not matlab"
    return m if heavy else f"{m} and not slow"


# ------------------------------------------------------------------------------------------ process tools
def _matlab_available() -> bool:
    try:
        import importlib.util
        return importlib.util.find_spec("matlab.engine") is not None
    except (ImportError, ValueError):
        return False


def _matlab_blocked() -> str:
    """'' or why the matlab group cannot run on this machine (Sandboxie box, TI64_NO_MATLAB=1)."""
    # same rule as ti64app.backends.matlab_backend.matlab_blocked_reason (not imported: it loads the backends)
    if os.name == "nt":
        import ctypes
        try:
            if ctypes.windll.kernel32.GetModuleHandleW("SbieDll.dll"):
                return "MATLAB not available in the box - run outside"
        except (OSError, AttributeError):
            pass
    if os.environ.get("TI64_NO_MATLAB", "").strip() not in ("", "0"):
        return "MATLAB not available here (TI64_NO_MATLAB=1)"
    return ""


def free_ram() -> int:
    """Available RAM in bytes (a function, so the runner's self-test can simulate low memory)."""
    return psutil.virtual_memory().available


class TreeMonitor(threading.Thread):
    """Polls the RAM of a process tree every 0.25 s, remembers every descendant, records the peak per test (the
    runner sets `current` from the event stream) and kills the tree AT ONCE when free RAM falls below kill_free_gb
    (default 1.0 GB, so a test is stopped before free RAM reaches 0.5 GB; it is then retried alone)."""

    POLL_S = 0.25

    def __init__(self, proc: subprocess.Popen, kill_free_gb: float):
        super().__init__(daemon=True)
        self.proc, self.kill_free = proc, kill_free_gb
        self.peak_rss = 0
        self.min_free = psutil.virtual_memory().available
        self.seen: dict[int, float] = {}
        self.oom_killed = False
        self.current: str | None = None          # node id of the running test (set by the runner)
        self.per_test: dict[str, dict] = {}      # node id -> peak tree / MATLAB RSS and lowest free RAM (GB)
        self._halt = threading.Event()

    def tree(self) -> list[psutil.Process]:
        try:
            root = psutil.Process(self.proc.pid)
            return [root] + root.children(recursive=True)
        except psutil.Error:
            return []

    def run(self):
        while not self._halt.is_set() and self.proc.poll() is None:
            rss = mat = 0
            for p in self.tree():
                try:
                    r = p.memory_info().rss
                    rss += r
                    if "matlab" in p.name().lower():
                        mat += r
                    self.seen.setdefault(p.pid, p.create_time())
                except psutil.Error:
                    pass
            self.peak_rss = max(self.peak_rss, rss)
            free = free_ram()
            self.min_free = min(self.min_free, free)
            cur = self.current
            if cur:
                m = self.per_test.setdefault(cur, {"peak_gb": 0.0, "matlab_gb": 0.0, "min_free_gb": 99.0})
                m["peak_gb"] = max(m["peak_gb"], rss / GB)
                m["matlab_gb"] = max(m["matlab_gb"], mat / GB)
                m["min_free_gb"] = min(m["min_free_gb"], free / GB)
            if free < self.kill_free * GB:
                self.oom_killed = True
                kill_tree(self.proc.pid)
                break
            self._halt.wait(self.POLL_S)

    def stop(self):
        self._halt.set()


def kill_tree(pid: int) -> None:
    try:
        root = psutil.Process(pid)
        procs = root.children(recursive=True) + [root]
    except psutil.Error:
        return
    for p in procs:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(procs, timeout=10)


_TAGGED_NAMES = ("python", "chrome", "chromium", "headless_shell", "matlab", "msedgewebview2", "node")


def free_memory(run_tag: str, seen: dict[int, float], log) -> int:
    """Close leftover processes started by tests: anything seen in a test process tree that is still alive
    (same pid AND start time, so a reused pid is never hit) or carrying this run's environment tag.
    Never touches the user's own MATLAB, browser or app. Returns the number of processes closed."""
    victims = []
    for p in psutil.process_iter(["name", "create_time"]):
        if p.pid == os.getpid():
            continue
        try:
            ct = p.info["create_time"]
            if p.pid in seen and abs(seen[p.pid] - ct) < 0.01:
                victims.append(p)
                continue
            name = (p.info["name"] or "").lower()
            if any(n in name for n in _TAGGED_NAMES) and p.environ().get("TI64_TEST_RUN") == run_tag:
                victims.append(p)
        except psutil.Error:
            continue
    for p in victims:
        try:
            log(f"  closing leftover test process {p.pid} {p.name()}")
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(victims, timeout=10)
    gc.collect()
    return len(victims)


def wait_for_ram(min_free_gb: float, max_wait_s: float, run_tag: str, seen: dict, log) -> tuple[float, bool]:
    free = psutil.virtual_memory().available / GB
    if free >= min_free_gb:
        return free, True
    log(f"  free RAM {free:.1f} GB < {min_free_gb:.1f} GB: closing leftover test processes and waiting")
    free_memory(run_tag, seen, log)
    t0 = time.time()
    while time.time() - t0 < max_wait_s:
        free = psutil.virtual_memory().available / GB
        if free >= min_free_gb:
            log(f"  free RAM now {free:.1f} GB")
            return free, True
        time.sleep(5)
    log(f"  WARNING: free RAM still {free:.1f} GB after {max_wait_s:.0f} s; running anyway")
    return free, False


# ------------------------------------------------------------------------------------------------ running
@dataclass
class TestState:
    outcome: str = "pending"        # passed / failed / skipped / unfinished / resource / xfailed / xpassed
    text: str = ""
    attempts: int = 0
    resource_hits: int = 0          # attempts that ended unfinished or with a resource failure
    duration: float | None = None
    peak_gb: float = 0.0            # highest RAM of the test process tree (with MATLAB) while it ran


@dataclass
class GroupResult:
    name: str
    tests: dict[str, TestState] = field(default_factory=dict)
    attempts: int = 0
    peak_rss_gb: float = 0.0
    min_free_gb: float = 99.0
    notes: list[str] = field(default_factory=list)
    collect_errors: list[str] = field(default_factory=list)
    seconds: float = 0.0


def read_events(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            pass               # a half-written last line of a killed process
    return out


class EventTail:
    """Reads the plugin's JSONL event file while pytest writes it (only complete lines)."""

    def __init__(self, path: Path):
        self.path, self.pos, self.buf = path, 0, b""

    def new(self) -> list[dict]:
        try:
            with self.path.open("rb") as f:
                f.seek(self.pos)
                chunk = f.read()
                self.pos = f.tell()
        except OSError:
            return []
        self.buf += chunk
        *lines, self.buf = self.buf.split(b"\n")
        out = []
        for ln in lines:
            try:
                out.append(json.loads(ln.decode("utf-8", errors="replace")))
            except json.JSONDecodeError:
                pass
        return out


def wall_durations(events: list[dict]) -> dict[str, float]:
    """node id -> seconds from its start event to its result event (setup + call + teardown)."""
    start, out = {}, {}
    for e in events:
        if e.get("ev") == "start":
            start[e["nodeid"]] = e.get("t", 0.0)
        elif e.get("ev") == "result" and e["nodeid"] in start:
            out[e["nodeid"]] = max(0.0, e.get("t", 0.0) - start[e["nodeid"]])
    return out


def load_history(logdir: Path, skip: Path | None = None, max_runs: int = 40) -> dict[str, float]:
    """Durations of tests in earlier runs (logs/test_runs/*_work/*.jsonl, newest run wins) for the time estimate."""
    hist: dict[str, float] = {}
    works = sorted((d for d in logdir.glob("*_work") if d.is_dir() and d != skip), reverse=True)[:max_runs]
    for d in reversed(works):                             # oldest first, newer runs overwrite
        for f in sorted(d.glob("*.jsonl")):
            if f.stem.endswith("_collect"):
                continue
            hist.update(wall_durations(read_events(f)))
    return hist


def fmt_left(seconds: float) -> str:
    if seconds < 60:
        return "under 1 min left"
    return f"about {seconds / 60:.0f} min left"


class Progress:
    """The live progress line of a group, updated after every finished test:
         [matlab] 57/127 done - 55 passed, 2 failed, 0 skipped - 9.4 min, about 11 min left
    (with 'attempt 2/5:' on retries). Failures are printed on their own line when they happen. The time left is the
    average time per finished test of this group, refined with the durations of the same tests in earlier runs."""

    def __init__(self, group: str, attempt: int, max_attempts: int, t_group: float, hist: dict[str, float],
                 out=None, counted: bool = False):
        self.group, self.attempt, self.max_attempts, self.t_group, self.hist = group, attempt, max_attempts, t_group, hist
        self.out = out or sys.stdout
        self.tty = bool(getattr(self.out, "isatty", lambda: False)())
        self.collected: list[str] = []
        self.done: dict[str, str] = {}                    # node id -> outcome
        self.start: dict[str, float] = {}
        self.walls: dict[str, float] = {}
        self._open = False                                # a '\r' line is on screen
        self.counted = counted                            # '[group] N tests' already printed before the run

    def _write(self, s: str, transient: bool = False) -> None:
        if self.tty and transient:
            self.out.write("\r" + s.ljust(110))
            self._open = True
        else:
            if self._open:
                self.out.write("\n")
                self._open = False
            self.out.write(s + "\n")
        self.out.flush()

    def finish(self) -> None:
        if self._open:
            self.out.write("\n")
            self._open = False
            self.out.flush()

    def estimate_left(self) -> float | None:
        if not self.walls:
            return None
        remaining = [n for n in self.collected if n not in self.done]
        avg = sum(self.walls.values()) / len(self.walls)
        common = [n for n in self.walls if n in self.hist]
        f = 1.0
        if common and sum(self.hist[n] for n in common) > 1.0:
            f = min(2.0, max(0.5, sum(self.walls[n] for n in common) / sum(self.hist[n] for n in common)))
        return sum(self.hist[n] * f if n in self.hist else avg for n in remaining)

    def line(self) -> str:
        oc = list(self.done.values())
        p = sum(o in ("passed", "xfailed", "xpassed") for o in oc)
        fl = sum(o == "failed" for o in oc)
        sk = sum(o == "skipped" for o in oc)
        mins = (time.time() - self.t_group) / 60
        left = self.estimate_left()
        att = f"attempt {self.attempt}/{self.max_attempts}: " if self.attempt > 1 else ""
        s = (f"[{self.group}] {att}{len(self.done)}/{len(self.collected)} done - {p} passed, {fl} failed, "
             f"{sk} skipped - {mins:.1f} min")
        return s + (f", {fmt_left(left)}" if left is not None and len(self.done) < len(self.collected) else "")

    def feed(self, events: list[dict]) -> str | None:
        """Process new events; returns the node id of the test now running (None if none)."""
        changed = False
        for e in events:
            ev = e.get("ev")
            if ev == "collected":
                self.collected = list(e["nodeids"])
                if self.attempt > 1 or not self.counted:          # the first count is printed before the run
                    att = f" (attempt {self.attempt}/{self.max_attempts})" if self.attempt > 1 else ""
                    self._write(f"[{self.group}] {len(self.collected)} tests{att}")
            elif ev == "start":
                self.start[e["nodeid"]] = e.get("t", time.time())
            elif ev == "result":
                n = e["nodeid"]
                out = e.get("outcome") or "passed"
                if out == "failed" and is_resource_failure(e.get("text", "")):
                    self._write(f"  out of resources: {n} (retried)")
                    out = "resource"
                elif out == "failed":
                    self._write(f"  FAILED {n}")
                self.done[n] = out
                if n in self.start:
                    self.walls[n] = max(0.0, e.get("t", time.time()) - self.start[n])
                changed = True
            elif ev == "collect_error":
                self._write(f"  collection error: {e.get('nodeid') or '<collection>'}")
        if changed:
            self._write(self.line(), transient=True)
        running = [n for n in self.start if n not in self.done]
        return running[-1] if running else None


def run_attempt(group: str, args: list[str], opts, run_tag: str, work: Path, attempt: int, log,
                progress: Progress | None = None):
    events = work / f"{group}_{attempt}.jsonl"
    argfile = work / f"{group}_{attempt}.args"
    outlog = work / f"{group}_{attempt}.log"
    events.unlink(missing_ok=True)
    argfile.write_text("\n".join(args) + "\n", encoding="utf-8")
    cmd = [sys.executable, "-m", "pytest", "-p", "ti64_runner_plugin", "-p", "no:cacheprovider",
           "-m", marker_expr(group, opts.heavy), f"--timeout={opts.test_timeout}", "-o", "timeout_method=thread",
           "-q", "-rN", f"@{argfile}"] + list(opts.pytest_args)
    env = dict(os.environ)
    env.update(TI64_TEST_EVENTS=str(events), TI64_TEST_RUN=run_tag, PYTHONUNBUFFERED="1",
               PYTHONPATH=os.pathsep.join([str(REPO / "scripts"), str(REPO / "python"), env.get("PYTHONPATH", "")]))
    t0 = time.time()
    tail = EventTail(events)
    with outlog.open("w", encoding="utf-8", errors="replace") as fo:
        proc = subprocess.Popen(cmd, cwd=REPO, env=env, stdout=fo, stderr=subprocess.STDOUT)
        mon = TreeMonitor(proc, opts.kill_free_gb)
        mon.start()
        timed_out = False
        while proc.poll() is None:                       # follow the events: progress line + test being run
            if progress is not None:
                mon.current = progress.feed(tail.new())
            else:
                for e in tail.new():
                    if e.get("ev") == "start":
                        mon.current = e["nodeid"]
            if time.time() - t0 > opts.group_timeout:
                timed_out = True
                kill_tree(proc.pid)
                proc.wait()
                break
            time.sleep(0.25)
        mon.stop()
        mon.join(5)
        if progress is not None:
            progress.feed(tail.new())
            progress.finish()
    mem = work / f"{group}_{attempt}_memory.json"           # per-test peak RAM (tree, MATLAB) and lowest free RAM
    mem.write_text(json.dumps(dict(sorted(mon.per_test.items(), key=lambda kv: -kv[1]["peak_gb"])), indent=1),
                   encoding="utf-8")
    return dict(rc=proc.returncode, events=read_events(events), log=outlog, timed_out=timed_out,
                oom=mon.oom_killed, peak=mon.peak_rss / GB, min_free=mon.min_free / GB, seen=mon.seen,
                seconds=time.time() - t0, per_test=mon.per_test)


def count_tests(group: str, args: list[str], opts, work: Path) -> int | None:
    """Number of tests pytest collects for a group (a quick --collect-only run with the same marker expression)."""
    events = work / f"{group}_collect.jsonl"
    argfile = work / f"{group}_collect.args"
    events.unlink(missing_ok=True)
    argfile.write_text("\n".join(args) + "\n", encoding="utf-8")
    cmd = [sys.executable, "-m", "pytest", "-p", "ti64_runner_plugin", "-p", "no:cacheprovider", "--collect-only",
           "-q", "-m", marker_expr(group, opts.heavy), f"@{argfile}"] + list(opts.pytest_args)
    env = dict(os.environ)
    env.update(TI64_TEST_EVENTS=str(events), PYTHONUNBUFFERED="1",
               PYTHONPATH=os.pathsep.join([str(REPO / "scripts"), str(REPO / "python"), env.get("PYTHONPATH", "")]))
    try:
        subprocess.run(cmd, cwd=REPO, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)
    except subprocess.TimeoutExpired:
        return None
    cev = next((e for e in read_events(events) if e["ev"] == "collected"), None)
    return len(cev["nodeids"]) if cev else None


def run_group(group: str, args: list[str], opts, run_tag: str, work: Path, log) -> GroupResult:
    res = GroupResult(group)
    queue: list[list[str]] = [list(args)]          # batches still to run (a test stopped for memory runs alone)
    tries: dict[str, int] = {}                     # node id -> attempts it was part of
    seen_all: dict[int, float] = {}
    t_group = time.time()
    hist = getattr(opts, "history", None) or {}
    show = getattr(opts, "progress", True)
    attempt = 0
    while queue and attempt < 3 * opts.max_attempts:
        todo = queue.pop(0)
        attempt += 1
        res.attempts = attempt
        if attempt > 1:
            log(f"  freeing memory and waiting {opts.retry_wait} s before attempt {attempt}")
            free_memory(run_tag, seen_all, log)
            time.sleep(opts.retry_wait)
        free, ok = wait_for_ram(opts.min_free_gb, opts.ram_wait, run_tag, seen_all, log)
        log(f"[{group}] attempt {attempt}/{opts.max_attempts}: {len(todo)} target(s), free RAM {free:.1f} GB")
        prog = (Progress(group, attempt, opts.max_attempts, t_group, hist, counted=bool(getattr(opts, "history", None)
                                                                                         is not None)) if show else None)
        r = run_attempt(group, todo, opts, run_tag, work, attempt, log, prog)
        for n, m in r.get("per_test", {}).items():
            st_ = res.tests.setdefault(n, TestState())
            st_.peak_gb = max(st_.peak_gb, m["peak_gb"])
        seen_all.update(r["seen"])
        res.peak_rss_gb = max(res.peak_rss_gb, r["peak"])
        res.min_free_gb = min(res.min_free_gb, r["min_free"])
        evs = r["events"]
        cev = next((e for e in evs if e["ev"] == "collected"), None)
        collected = cev["nodeids"] if cev else None
        root = Path(cev.get("rootdir") or REPO) if cev else REPO
        results = {e["nodeid"]: e for e in evs if e["ev"] == "result"}
        started = [e["nodeid"] for e in evs if e["ev"] == "start"]
        log_text = r["log"].read_text(encoding="utf-8", errors="replace")
        crash = r["rc"] not in (0, 1, 5) or r["timed_out"] or r["oom"]
        why = ("killed: free RAM below %.1f GB" % opts.kill_free_gb if r["oom"] else
               "group timeout (%d s)" % opts.group_timeout if r["timed_out"] else
               f"process ended with exit code {r['rc']}" if crash else "")
        hung = started[-1] if started and started[-1] not in results else None
        if hung and re.search(r"\+{5,} Timeout \+{5,}", log_text):
            why = why or "per-test timeout"
            crash = True
        if why:
            res.notes.append(f"attempt {attempt}: {why}" + (f" (during {hung})" if hung else ""))
            log(f"  {why}" + (f" during {hung}" if hung else ""))
        for e in evs:
            if e["ev"] == "collect_error":
                if is_resource_failure(e["text"]):
                    crash = True
                    res.notes.append(f"attempt {attempt}: collection of {e['nodeid']} ran out of resources")
                elif e["nodeid"] not in res.collect_errors:
                    res.collect_errors.append(e["nodeid"])
                    res.tests[e["nodeid"] or "<collection>"] = TestState("failed", e["text"], attempt)
        if not crash and r["rc"] in (2, 3, 4) and not collected and not res.collect_errors:
            res.tests["<pytest>"] = TestState("failed", log_text[-4000:], attempt)   # usage / internal error
            break
        if collected is None:
            if crash and attempt < opts.max_attempts:
                queue.insert(0, todo)                    # died before collecting: rerun the same targets
                continue
            if r["rc"] != 5 and not res.collect_errors:  # 5 = nothing collected (e.g. all deselected)
                res.tests["<pytest>"] = TestState("failed", log_text[-4000:], attempt)
            break
        retry: list[str] = []
        for nid in collected:
            st = res.tests.setdefault(nid, TestState())
            st.attempts = attempt
            tries[nid] = tries.get(nid, 0) + 1
            ev = results.get(nid)
            if ev is None:
                st.outcome = "unfinished"
                st.resource_hits += 1
                st.text = why or "did not finish"
                retry.append(nid)
            elif ev["outcome"] == "failed" and is_resource_failure(ev["text"]):
                st.outcome, st.text = "resource", ev["text"]
                st.resource_hits += 1
                retry.append(nid)
            else:
                st.outcome, st.text, st.duration = ev["outcome"], ev["text"], ev.get("duration")
        n_pass = sum(1 for n in collected if res.tests[n].outcome == "passed")
        n_fail = sum(1 for n in collected if res.tests[n].outcome == "failed")
        retry = [n for n in retry if tries[n] < opts.max_attempts]       # at most max_attempts per test
        log(f"  {len(collected)} collected: {n_pass} passed, {n_fail} failed, {len(retry)} to retry, "
            f"peak RAM {r['peak']:.1f} GB, {r['seconds']:.0f} s")
        if not retry:
            continue

        def arg(n: str) -> str:   # node ids are relative to pytest's rootdir; pass them so they resolve from the repo
            return n if root == REPO else str(root / n.split("::")[0]) + n[len(n.split("::")[0]):]

        if r["oom"] and hung in retry:
            # stopped because free RAM ran low: that test runs again ALONE (nothing else in the process), then the rest
            log(f"  {hung} is retried alone (free RAM fell below {opts.kill_free_gb:.1f} GB during it)")
            rest = [arg(n) for n in retry if n != hung]
            queue[:0] = [[arg(hung)]] + ([rest] if rest else [])
        else:
            queue.insert(0, [arg(n) for n in retry])
    if getattr(opts, "progress", True):
        top = sorted(((t.peak_gb, n) for n, t in res.tests.items() if t.peak_gb > 0), reverse=True)[:5]
        if top:
            log(f"[{group}] most memory (whole test process tree, GB): " +
                "; ".join(f"{g:.1f} {n}" for g, n in top))
    res.seconds = time.time() - t_group
    free_memory(run_tag, seen_all, log)
    return res


# ------------------------------------------------------------------------------------------------ summary
def summary_md(results: list[GroupResult], opts, started: dt.datetime) -> str:
    L = [f"# Test run {started:%Y-%m-%d %H:%M:%S}", "",
         f"- command: `python scripts/run_tests.py {' '.join(opts.raw_argv)}`",
         f"- heavy (slow tests): {opts.heavy}; max attempts {opts.max_attempts}; per-test timeout "
         f"{opts.test_timeout} s; group timeout {opts.group_timeout} s; min free RAM {opts.min_free_gb} GB",
         f"- duration: {(dt.datetime.now() - started).total_seconds() / 60:.1f} min", "",
         "| group | passed | failed (real) | unfinished | skipped | flaky (resources) | attempts | peak RAM GB "
         "| min free RAM GB | minutes |", "|---|---|---|---|---|---|---|---|---|---|"]
    tot = dict(passed=0, failed=0, unfinished=0, flaky=0)
    for g in results:
        ts = g.tests.values()
        p = sum(t.outcome in ("passed", "xfailed", "xpassed") for t in ts)
        f = sum(t.outcome == "failed" for t in ts)
        u = sum(t.outcome in ("unfinished", "resource") for t in ts)
        s = sum(t.outcome == "skipped" for t in ts)
        fl = sum(t.outcome == "passed" and t.resource_hits > 0 for t in ts)
        tot["passed"] += p; tot["failed"] += f; tot["unfinished"] += u; tot["flaky"] += fl
        L.append(f"| {g.name} | {p} | {f} | {u} | {s} | {fl} | {g.attempts} | {g.peak_rss_gb:.1f} | "
                 f"{g.min_free_gb:.1f} | {g.seconds / 60:.1f} |")
    L += ["", f"**Total: {tot['passed']} passed, {tot['failed']} failed (real), {tot['unfinished']} unfinished "
          f"after all attempts, {tot['flaky']} flaky (resources).**",
          "", "Status: " + ("DONE - every test finished." if tot["unfinished"] == 0 else
                           "NOT DONE - some tests did not finish; run again.")]
    L += [f"- {n}" for n in getattr(opts, "group_notes", [])]
    for g in results:
        if g.notes:
            L += ["", f"## {g.name}: retries", ""] + [f"- {n}" for n in g.notes]
        fails = [(n, t) for n, t in g.tests.items() if t.outcome == "failed"]
        unfin = [(n, t) for n, t in g.tests.items() if t.outcome in ("unfinished", "resource")]
        flaky = [(n, t) for n, t in g.tests.items() if t.outcome == "passed" and t.resource_hits > 0]
        skips: dict[str, int] = {}
        for t in g.tests.values():
            if t.outcome == "skipped":
                r_ = (t.text or "no reason").strip().replace("Skipped: ", "")[:160]
                skips[r_] = skips.get(r_, 0) + 1
        if skips:                                  # a mass skip (e.g. MATLAB not found) must be visible
            L += ["", f"## {g.name}: skip reasons", ""] +                  [f"- {n} x {r_}" for r_, n in sorted(skips.items(), key=lambda kv: -kv[1])[:8]]
        if fails:
            L += ["", f"## {g.name}: failed (real)", ""]
            for n, t in fails:
                L += [f"### {n}", "", "```", t.text[-3000:].strip(), "```", ""]
        if unfin:
            L += ["", f"## {g.name}: unfinished after {g.attempts} attempts", ""] + \
                 [f"- {n}: {t.text.strip().splitlines()[-1] if t.text.strip() else 'did not finish'}"
                  for n, t in unfin]
        if flaky:
            L += ["", f"## {g.name}: flaky (resources) - passed only on a retry", ""] + \
                 [f"- {n} (passed on attempt {t.attempts})" for n, t in flaky]
    return "\n".join(L) + "\n"


def main(argv: list[str] | None = None) -> int:
    for s in (sys.stdout, sys.stderr):          # a console code page (cp1252) must not end the run on a test's text
        try:
            s.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    d = load_defaults()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("targets", nargs="*", help="groups (%s, all) and/or test paths / node ids" % ", ".join(GROUP_ORDER))
    ap.add_argument("--heavy", action="store_true", help="include slow tests (full maps, reconstruction, browser)")
    ap.add_argument("--max-attempts", type=int, default=int(d["max_attempts"]))
    ap.add_argument("--min-free-gb", type=float, default=float(d["min_free_gb"]))
    ap.add_argument("--kill-free-gb", type=float, default=float(d["kill_free_gb"]),
                    help="kill a group (and retry it) when free RAM stays below this")
    ap.add_argument("--retry-wait", type=float, default=float(d["retry_wait_s"]))
    ap.add_argument("--ram-wait", type=float, default=float(d["ram_wait_s"]))
    ap.add_argument("--test-timeout", type=int, default=int(d["test_timeout_s"]))
    ap.add_argument("--group-timeout", type=int, default=int(d["group_timeout_s"]))
    ap.add_argument("--no-progress", action="store_true",
                    help="no test counts before the run and no live progress line (only the summary)")
    ap.add_argument("--pytest-args", nargs=argparse.REMAINDER, default=[], help="passed on to pytest (last)")
    raw = list(sys.argv[1:] if argv is None else argv)
    opts = ap.parse_args(raw)
    opts.raw_argv = raw
    started = dt.datetime.now()
    run_tag = f"{started:%Y%m%d%H%M%S}-{os.getpid()}"
    logdir = REPO / "logs" / "test_runs"
    work = logdir / f"{started:%Y-%m-%d_%H%M%S}_work"
    work.mkdir(parents=True, exist_ok=True)

    def log(msg: str):
        print(msg, flush=True)

    groups = build_groups(opts.targets, opts.heavy)
    opts.group_notes = []
    blocked = _matlab_blocked()
    if "matlab" in groups and blocked:
        n = f"matlab group skipped: {blocked}"
        log(f"[matlab] {n}")
        opts.group_notes.append(n)
        groups.pop("matlab")
    elif "matlab" in groups and not _matlab_available():
        log("[matlab] MATLAB Engine not installed: group skipped")
        opts.group_notes.append("matlab group skipped: MATLAB Engine not installed")
        groups.pop("matlab")
    log(f"run_tests: groups {', '.join(groups)}; heavy={opts.heavy}; logs in {work.relative_to(REPO)}")
    opts.progress = not opts.no_progress
    if opts.progress:
        opts.history = load_history(logdir, skip=work)
        total, known = 0, True
        for g, args in groups.items():                     # how many tests each group has, before anything runs
            n = count_tests(g, args, opts, work)
            log(f"[{g}] {n if n is not None else '?'} tests")
            total += n or 0
            known = known and n is not None
        log(f"total: {total}{'' if known else '+'} tests in {len(groups)} group(s)")
    results = []
    for g, args in groups.items():
        results.append(run_group(g, args, opts, run_tag, work, log))
    md = summary_md(results, opts, started)
    out = logdir / f"{started:%Y-%m-%d_%H%M%S}.md"
    out.write_text(md, encoding="utf-8")
    print("\n" + md)
    print(f"summary saved: {out.relative_to(REPO)}")
    bad = any(t.outcome in ("failed", "unfinished", "resource") for r in results for t in r.tests.values())
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
