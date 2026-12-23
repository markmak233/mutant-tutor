"""Run an exercise's tests in a throwaway directory, with a timeout: in a container if the
course asks for it, else in a child process on this machine.

The child process is isolation from the workspace, not a sandbox: it can still read and write
outside its directory and use the network. The container is the sandbox, and a course that asks
for it never falls back to the host (docs/design/execution.md, "Code execution safety"). Both give
the
same RunResult, so the callers do not know which one ran.

This module decides what runs and what its result means; tutor.processes starts the run's
processes, ends them all together, and removes its temp dir.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from enum import Enum
from pathlib import Path

from tutor import compiled
from tutor.answer_hiding import HIDE_ANSWERS_OPTION
from tutor.attempt_transport import EVENT_FILE, EXPORT_ENV, LearnerData, read_events
from tutor.container import ContainerError, image_for, image_problem, run_command
from tutor.image_recipe import runner_uid
from tutor.processes import ContainerRun, ProcessTree, remove_run_tmp, stream_output
from tutor.runtime_env import key_names, without_credentials

DEFAULT_TIMEOUT_S = 30.0
REPORT_FILE = "tutor-pytest-report.xml"  # pytest's JUnit XML, written inside the temp dir
# no:cacheprovider: no .pytest_cache; the temp dir is discarded anyway.
# --junitxml: the counts that tell "all passed" from "all skipped" (see _outcome).
_PYTEST_ARGS = ["-m", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={REPORT_FILE}"]
# A container can leave anything under the report's name, and the host reads it after the run.
_MAX_REPORT_BYTES = 50_000_000
_DOCKER_FAILED = 125  # Docker's own exit code: the container never ran
_KILLED = 137  # 128 + SIGKILL: the memory limit, or the container's own `timeout`
# How many child runs may be alive at once in this process. Validation runs its checks in
# parallel and a batch validates several exercises at once, so one cap holds for all of
# them, and there are two: a heavy run starts a JVM that uses every core (Spark, Hadoop),
# a light one is plain Python in one process. Heavy default: a third of the cores (4 on 12):
# measured 2026-10-30 on a Spark exercise, 4 and 6 at once took the same 47 s, 8 and 12
# pushed its hypothesis run past the 30 s timeout, a false INVALID; 2 Hadoop and 13 Spark
# exercises validated together twice, all VALID. Light default: half the cores.
# TUTOR_MAX_HEAVY_RUNS and TUTOR_MAX_RUNS override them (read once, at the first run).
MAX_HEAVY_RUNS_ENV = "TUTOR_MAX_HEAVY_RUNS"
MAX_RUNS_ENV = "TUTOR_MAX_RUNS"
_slots: dict[bool, threading.BoundedSemaphore] = {}  # heavy? -> its cap
_slots_lock = threading.Lock()
# Every run's time limit is multiplied by this. Windows: 4, because Spark cannot fork a
# Python worker daemon there and starts a new Python process for every task, one after
# another, about 0.6 s each (measured 2026-10-31: a 4-task RDD job 2.4 s, a JVM-only job
# 0.09 s); an example's 25-case hypothesis check took 101 s against the 30 s it needs on
# macOS, and validated with 120 s. TUTOR_TIMEOUT_FACTOR overrides it (read at every run).
TIMEOUT_FACTOR_ENV = "TUTOR_TIMEOUT_FACTOR"
WINDOWS_TIMEOUT_FACTOR = 4.0

# The file a learner's run tests, by the exercise's language: student.py, student.c,
# student.cpp.
STUDENT_FILES = ("student.py", *(f"student{language.suffix}"
                                 for language in compiled.LANGUAGES.values()))


def timeout_factor() -> float:
    raw = os.environ.get(TIMEOUT_FACTOR_ENV, "")
    try:
        if float(raw) > 0:
            return float(raw)
    except ValueError:
        pass  # unset or not a number: the platform default
    return WINDOWS_TIMEOUT_FACTOR if sys.platform == "win32" else 1.0


def max_runs(heavy: bool) -> int:
    raw = os.environ.get(MAX_HEAVY_RUNS_ENV if heavy else MAX_RUNS_ENV, "")
    if raw.strip().isdigit() and int(raw) > 0:
        return int(raw)
    return max(1, (os.cpu_count() or 3) // (3 if heavy else 2))


def _slot(heavy: bool) -> threading.BoundedSemaphore:
    """The process-wide cap for this kind of run; a run waits for a free slot before its
    timeout starts."""
    with _slots_lock:
        if heavy not in _slots:
            _slots[heavy] = threading.BoundedSemaphore(max_runs(heavy))
        return _slots[heavy]


class Outcome(Enum):
    """What happened to one pytest run. Validation needs FAILED and ERROR kept apart:
    a skeleton must fail its tests, not crash before any test runs. The exit code alone is
    not enough: pytest also exits 0 when every test was skipped, and 1 when only a
    fixture broke, so the counts from the JUnit report decide (see _outcome)."""

    PASSED = "passed"  # tests ran, every one passed, none skipped
    FAILED = "failed"  # at least one test ran and failed an assertion
    ERROR = "error"  # nothing was verified: import/syntax error, no tests, skipped tests,
    #                  or only setup/teardown errors
    TIMEOUT = "timeout"  # killed after the time limit


@dataclass(frozen=True)
class TestCounts:
    """From pytest's JUnit XML report. errors = setup/teardown/collection errors."""

    __test__ = False  # not a pytest test class, despite the name

    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0


@dataclass(frozen=True)
class RunResult:
    outcome: Outcome
    returncode: int | None  # None when the run timed out
    duration_s: float
    output: str  # pytest's stdout and stderr, interleaved
    counts: TestCounts | None = None  # None when pytest wrote no report (timeout, crash)
    stop_reason: str | None = None  # learner Ctrl+C/timeout; old validation semantics stay
    learner: LearnerData | None = None


@dataclass(frozen=True)
class LearnerOptions:
    """Only supported learner options, not unrestricted pytest or shell arguments."""

    student_file: str
    selection: str | None = None
    verbosity: int = 0
    # A hand-calculation batch hides failure details and uses safe parameter case names.
    # The temp copy has no batch pytest.ini, so pass these options directly.
    hide_answers: bool = False
    source_digest: str | None = None  # a queued save-and-test action binds the saved file

    def arguments(self) -> list[str]:
        # Live tee output is useful for code exercises. Hand-calculation runs capture it
        # because a test can print its expected value even with tracebacks disabled.
        capture = "fd" if self.hide_answers else "tee-sys"
        args = ["-p", "tutor.attempts", f"--capture={capture}", "test_student.py"]
        if self.selection:
            args += ["-k", self.selection]
        verbosity = self.verbosity
        if self.hide_answers:
            # The batch ini's options: no tracebacks, no short summary, and each test's
            # name with its result (-v), the only feedback left, unless -q asked for less.
            args += [HIDE_ANSWERS_OPTION, "--disable-warnings", "--tb=no", "-rN"]
            verbosity = max(verbosity, 1) if verbosity >= 0 else verbosity
        args += ["-q"] if verbosity < 0 else ["-v"] * verbosity
        return args


def run_pytest(
    files: Mapping[str, Path],
    timeout_s: float = DEFAULT_TIMEOUT_S,
    env: Mapping[str, str] | None = None,
    heavy: bool = True,
    *,
    learner: LearnerOptions | None = None,
    on_output: Callable[[str], None] | None = None,
) -> RunResult:
    """Copy `files` into a fresh temp dir and run pytest there.

    `files` maps the name inside the temp dir to a source file or directory, so the
    same tests can run against different code, e.g.
    {"student.py": mutant_path, "test_student.py": tests_path}.
    `env` adds environment variables for this run only, e.g. {"TUTOR_PARTITIONS": "4"}.
    The temp dir, and anything the run leaves behind (spark-warehouse/, caches), is
    deleted afterwards; the source files are never modified.
    `heavy`: the run starts a JVM (see ExerciseFiles.heavy); unknown code counts as heavy.
    Raises ContainerError when the course asks for a container and none can run: that is not
    a verdict on the code, so it must not come back as a failed run.
    """
    image = image_for(files.values())
    # Hints also reach this path, without first calling validation.check_safety.
    if "student.sql" in files and not image:
        raise ContainerError("SQL exercises require a container course. Build the image first.")
    if "student.java" in files and not image:
        raise ContainerError("Java exercises require a container course. Build the image first.")
    # A learner's run names its student file: one of the languages' (student.py, .c, .cpp).
    if learner and (not image or learner.student_file not in STUDENT_FILES):
        raise ContainerError("learner runs require a container course and a student file")
    with _slot(heavy), tempfile.TemporaryDirectory(prefix="tutor-run-") as tmp:
        workdir = _copy_in(files, Path(tmp))
        # Read staged bytes before untrusted code can rewrite them or the editor can change.
        source = None
        if learner:
            source = (workdir / learner.student_file).read_bytes()
            # Check the actual staged code, closing the gap between checking the original
            # file and copying it. A stale task leaves no attempt behind.
            if (learner.source_digest is not None
                    and hashlib.sha256(source).hexdigest() != learner.source_digest):
                raise ValueError(f"{learner.student_file} changed after this test run was "
                                 "requested. Run my tests again from the exercise page.")
        if image:
            result = _run_in_container(image, workdir, timeout_s, env or {},
                                       learner=learner, on_output=on_output)
        else:
            result = _run_in(workdir, timeout_s, env or {}, on_output=on_output,
                             sources=files.values())
        if learner:
            try:
                events = read_events(workdir / EVENT_FILE, partial=bool(result.stop_reason))
                if (not result.stop_reason and events.exitstatus is not None
                        and events.exitstatus != result.returncode):
                    raise ValueError("attempt exit status disagrees with pytest")
                data = LearnerData(source, Path(learner.student_file).suffix, events)
            except (OSError, ValueError) as e:
                data = LearnerData(source, Path(learner.student_file).suffix, problem=str(e))
            result = replace(result, learner=data)
        return result


def run_script(
    files: Mapping[str, Path],
    script: str,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    env: Mapping[str, str] | None = None,
    heavy: bool = True,
) -> RunResult:
    """`python <script>` with no arguments, in a fresh temp dir holding `files`, the way a
    student runs `python student.py` in the exercise folder; isolated like run_pytest.
    PASSED: exit code 0; anything else is ERROR (or TIMEOUT)."""
    image = image_for(files.values())
    with _slot(heavy), tempfile.TemporaryDirectory(prefix="tutor-run-") as tmp:
        workdir = _copy_in(files, Path(tmp))
        if image:
            return _run_in_container(image, workdir, timeout_s, env or {}, script)
        return _run_in(workdir, timeout_s, env or {}, [sys.executable, script],
                       sources=files.values())


def _copy_in(files: Mapping[str, Path], workdir: Path) -> Path:
    """Copy each source to its name inside `workdir`; directories whole (links followed)."""
    for name, source in files.items():
        target = workdir / name
        if source.is_dir():
            shutil.copytree(source, target)
        else:
            shutil.copy2(source, target)
    return workdir


def copied_files(files: Mapping[str, Path]) -> dict[str, Path]:
    """Every file run_pytest copies in for `files`, by its path in the run directory:
    directories whole, with links followed as copytree follows them."""
    found = {}
    for name, source in files.items():
        if not source.is_dir():
            found[name] = source
            continue
        for root, dirs, names in os.walk(source, followlinks=True):
            dirs.sort()
            for file in sorted(names):
                path = Path(root) / file
                found[f"{name}/{path.relative_to(source).as_posix()}"] = path
    return found


def links(files: Mapping[str, Path]) -> list[str]:
    """The links among `files` and inside their directories (symbolic links, and
    directory junctions on Windows), by path in the run directory; run_pytest would copy
    what each one points to."""
    found = []
    for name, source in files.items():
        if _is_link(source):
            found.append(name)
        elif source.is_dir():
            for root, dirs, names in os.walk(source):
                found += [f"{name}/{(Path(root) / n).relative_to(source).as_posix()}"
                          for n in sorted(dirs + names) if _is_link(Path(root) / n)]
                # Not into linked directories: os.walk skips symbolic links itself, but
                # walks into a junction, which it does not count as a link.
                dirs[:] = [d for d in dirs if not _is_link(Path(root) / d)]
    return found


def _is_link(path: Path) -> bool:
    """A symbolic link, or on Windows a directory junction. A junction needs no privilege
    to create (a symbolic link needs Developer Mode), copytree follows it like a link, and
    is_symlink() is False for it: measured 2026-10-31, a junction to a folder outside the
    exercise passed the link check and its file was copied into the run. Only the junction
    tag counts, not every reparse point: OneDrive's files-on-demand are reparse points too."""
    if path.is_symlink():
        return True
    if sys.platform != "win32":
        return False
    try:
        tag = path.lstat().st_reparse_tag  # 0 for an ordinary file or folder
    except OSError:
        return False
    return tag == stat.IO_REPARSE_TAG_MOUNT_POINT


def _run_in(workdir: Path, timeout_s: float, extra_env: Mapping[str, str],
            script: list[str] | None = None, *,
            on_output: Callable[[str], None] | None = None,
            base_env: Mapping[str, str] | None = None,
            sources: Iterable[Path] = ()) -> RunResult:
    """Run pytest in `workdir`, or the command `script` (a Python file run directly).
    `timeout_s` is scaled by timeout_factor() here, so every caller (validation, hints,
    held-out checks) keeps stating the limit an exercise needs on macOS or Linux.

    The child gets this process's environment without its credentials (`sources`: the
    files the run was copied from, whose course may name a key's variable). The validator
    and the generation pipeline load `.env`, keys included, and the code run here may be a
    model's, written from material that can carry instructions; the static check lets it
    read `os.environ`. `base_env`, when given, is the whole environment as the caller made
    it (the doctor's probe, already without credentials)."""
    timeout_s *= timeout_factor()
    # sys.executable: the project venv, so student code can import pyspark and mrjob.
    cmd = script or [sys.executable, *_PYTEST_ARGS]
    # PYSPARK_PYTHON: Spark workers otherwise start the `python3` on PATH, which may be a
    # different minor version than the driver (PYTHON_VERSION_MISMATCH).
    # PYTHONIOENCODING: the child's stdout is a pipe, and on Windows Python would write it
    # in the ANSI code page (cp1252), failing on any non-Latin character in test output.
    # Only stdio: what the code under test opens keeps the platform default, as in the
    # learner's own runs.
    # TEMP / TMP / TMPDIR: a temp dir of its own per run, outside workdir so the tests see
    # the same files as before. On Windows, spark-submit.cmd writes its launch command to
    # %TEMP%\spark-class-launcher-output-%RANDOM%.txt, and cmd seeds %RANDOM% from the
    # second it starts: Spark runs started in the same second (parallel validation) shared
    # one file, and one of them hung until the timeout (3 of 30 runs; 0 of 48 with this).
    run_tmp = tempfile.mkdtemp(prefix="tutor-tmp-")
    inherited = (without_credentials(os.environ, key_names(sources)) if base_env is None
                 else base_env)
    env = {
        **inherited,
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYSPARK_PYTHON": sys.executable,
        "PYTHONIOENCODING": "utf-8",
        "TEMP": run_tmp,
        "TMP": run_tmp,
        "TMPDIR": run_tmp,
        **extra_env,
    }
    try:
        return _run_with_env(cmd, workdir, env, timeout_s, script, on_output=on_output)
    finally:
        remove_run_tmp(Path(run_tmp))


def _run_in_container(image: str, workdir: Path, timeout_s: float,
                      extra_env: Mapping[str, str], script: str | None = None, *,
                      learner: LearnerOptions | None = None,
                      on_output: Callable[[str], None] | None = None,
                      parent_env: Mapping[str, str] | None = None) -> RunResult:
    """The same run in a fresh container of its own, so that one run's processes, memory and
    /tmp cannot touch another's. `workdir` is the only folder of this machine it can write."""
    if learner is None:
        timeout_s *= timeout_factor()  # learner --timeout is already actual wall-clock time
    # Here, before the time limit starts: this waits while a stopped VM wakes, and those
    # seconds must not count against the code. Every run asks, so that Docker going away in the
    # middle of a batch stops the batch with the reason, and not as failed runs.
    # Explicit diagnostic callers strip credentials even from Docker's readiness probe;
    # ordinary execution retains its established environment and injectable helper.
    def readiness(command, **kwargs):
        return subprocess.run(command, **kwargs, env=parent_env, encoding="utf-8")

    if problem := (image_problem(image) if parent_env is None else image_problem(image, readiness)):
        raise ContainerError(problem)
    getuid = getattr(os, "getuid", None)
    if getuid and getuid() != runner_uid():  # root on the host: the runner is another user
        workdir.chmod(0o777)
    name = f"tutor-run-{uuid.uuid4().hex[:12]}"
    command = ["python", script] if script else ["python", *_PYTEST_ARGS]
    if learner:
        command = ["python", "-u", "-m", "pytest", "-p", "no:cacheprovider",
                   f"--junitxml={REPORT_FILE}", *learner.arguments()]
        extra_env = {**extra_env, EXPORT_ENV: "1"}
    # Resolved: on macOS the temp dir's path goes through a link, and Docker shares the target.
    cmd = run_command(image, name, workdir.resolve(), timeout_s, extra_env, command)
    result = _run_with_env(cmd, workdir, os.environ if parent_env is None else parent_env,
                           timeout_s, command if script else None,
                           make_tree=lambda *args: ContainerRun(name, *args), on_output=on_output)
    if result.returncode == _DOCKER_FAILED or (learner and result.returncode in (126, 127)):
        raise ContainerError(f"docker run failed: {result.output.strip()}")
    if result.returncode == _KILLED:
        return replace(result, output=f"{result.output}\n(the run was killed, exit {_KILLED}: "
                                      "most likely over the container's memory limit)")
    return result


def run_environment_probe(script: str, *, sources: Iterable[Path] = (),
                          python: Path | None = None, image: str | None = None,
                          env: Mapping[str, str] | None = None,
                          timeout_s: float = DEFAULT_TIMEOUT_S) -> RunResult:
    """Run a tool-written diagnostic through the same isolation/process cleanup as tests.

    Doctor supplies fixed probe code, never a failure log/model's executable text. Sources
    establish the original course policy without mounting/copying its private files. An
    explicitly supplied disposable image may replace the course image, never its runner.
    Only the explicit runtime map reaches child processes; old execution callers retain
    their environment behavior. A venv subprocess is isolation, not a security sandbox.
    """
    required = image_for(sources)
    if required and python is not None:
        raise ContainerError("a container course cannot verify on a host interpreter")
    selected = image or required
    if selected and python is not None:
        raise ContainerError("choose one diagnostic interpreter or image")
    with _slot(True), tempfile.TemporaryDirectory(prefix="tutor-doctor-probe-") as tmp:
        workdir = Path(tmp)
        (workdir / "probe.py").write_text(script, encoding="utf-8")
        if selected:
            return _run_in_container(selected, workdir, timeout_s, {}, "probe.py",
                                     parent_env=env or {})
        return _run_in(workdir, timeout_s, {}, [str(python or sys.executable), "probe.py"],
                       base_env=env or {})


def _run_with_env(cmd: list[str], workdir: Path, env: Mapping[str, str], timeout_s: float,
                  script: list[str] | None, make_tree: Callable | None = None, *,
                  on_output: Callable[[str], None] | None = None) -> RunResult:
    """Run `cmd` in `workdir` with `env` and turn the result into a RunResult."""
    start = time.monotonic()
    with (make_tree or ProcessTree)(cmd, workdir, env) as tree:
        proc = tree.proc
        reason = None
        try:
            if on_output is None:
                output, _ = proc.communicate(timeout=timeout_s)
            else:
                output, reason = stream_output(tree, on_output, start + timeout_s)
        except subprocess.TimeoutExpired:
            tree.kill()
            output, _ = proc.communicate()  # what it printed before the kill
            return RunResult(Outcome.TIMEOUT, None, time.monotonic() - start, output)
        duration = time.monotonic() - start
        tree.kill()  # streaming owns exceptional cleanup; default container exit does too
    if reason:
        outcome = Outcome.TIMEOUT if reason == "timeout" else Outcome.ERROR
        return RunResult(outcome, None, duration, output, stop_reason=reason)
    if script:  # no test report: the exit code is the whole answer
        outcome = Outcome.PASSED if proc.returncode == 0 else Outcome.ERROR
        return RunResult(outcome, proc.returncode, duration, output)
    counts = _read_counts(workdir / REPORT_FILE)
    return RunResult(_outcome(proc.returncode, counts), proc.returncode, duration, output,
                     counts)


def _read_counts(report: Path) -> TestCounts | None:
    """Totals over every <testsuite> in pytest's JUnit XML; None if it is missing or broken,
    or not an ordinary file of a sane size: code in a container can leave a link there to
    make this machine read something else, a FIFO to make it hang, or gigabytes of XML."""
    try:
        info = report.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_REPORT_BYTES:
            return None
        root = ET.parse(report).getroot()
    except (OSError, ET.ParseError):
        return None
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    tests = failed = errors = skipped = 0
    for suite in suites:
        tests += int(suite.get("tests", 0))
        failed += int(suite.get("failures", 0))
        errors += int(suite.get("errors", 0))
        skipped += int(suite.get("skipped", 0))
    passed = tests - failed - errors - skipped
    return TestCounts(passed=passed, failed=failed, errors=errors, skipped=skipped)


def _outcome(returncode: int, counts: TestCounts | None) -> Outcome:
    """Exit code 0 counts as PASSED only if tests really ran and none was skipped: an
    all-skipped run (exit 0) proves nothing, so a reference or oracle test must not pass
    that way. Exit code 1 counts as FAILED only if the report shows a failed test: a run
    where only a fixture broke, or one that ended before pytest wrote its report (the
    process exited from inside a test), never checked the code, so it must not count as
    killing a mutant."""
    if returncode == 0:
        if counts is None or counts.passed == 0 or counts.skipped > 0:
            return Outcome.ERROR
        return Outcome.PASSED
    if returncode == 1:
        if counts is None or counts.failed == 0:
            return Outcome.ERROR
        return Outcome.FAILED
    return Outcome.ERROR
