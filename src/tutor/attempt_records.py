"""Shared attempt records for host pytest and the container learner command.

Only the host writes attempts and code snapshots. The pytest hooks supply a Tally;
container practice additionally supplies the exact source bytes staged before execution.
Recording is bookkeeping: callers warn on errors without changing the test result.
"""

from __future__ import annotations

import hashlib
import json
import re
import warnings
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from tutor.config import Workspace
from tutor.languages import student_path

ATTEMPTS_FILE = "attempts.jsonl"
CODE_DIR = "code"
_FIRST_ERROR_CHARS = 300
# Bounds on optional per-test outcome maps (`tests` in attempts.jsonl): enough for any
# exercise's tests without letting a huge parametrized suite bloat the attempt log.
MAX_TEST_NAME = 200
MAX_TESTS = 500
# Worst outcome wins when one test reports both a call result and a teardown error.
KIND_RANK = {"passed": 0, "skipped": 1, "failed": 2, "errors": 3}
# Remove terminal colouring before storing a concise, stable first-error message.
_ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")


@dataclass
class Tally:
    """What the tests of one file, or of one exercise, did in this run."""

    passed: int = 0
    failed: int = 0
    errors: int = 0
    skipped: int = 0
    first_error: str | None = None
    # Optional per-test outcome words (test short name -> passed/failed/errors/skipped),
    # never error text or expected values.
    tests: dict[str, str] = field(default_factory=dict)

    def record_test(self, name: str | None, kind: str) -> None:
        """Record `kind` for one named test, keeping the severest outcome seen for it."""
        if not name or len(name) > MAX_TEST_NAME or kind not in KIND_RANK:
            return
        if name not in self.tests and len(self.tests) >= MAX_TESTS:
            return
        previous = self.tests.get(name)
        if previous is None or KIND_RANK[kind] > KIND_RANK[previous]:
            self.tests[name] = kind

    def merge_tests(self, other: Mapping[str, str]) -> None:
        """Combine per-test outcomes from another file of the same exercise."""
        for name, kind in other.items():
            self.record_test(name, kind)


def test_name_of(report) -> str | None:
    """The test item's short name after `::`, or None for a file-level collection report."""
    nodeid = getattr(report, "nodeid", "")
    if not isinstance(nodeid, str) or "::" not in nodeid:
        return None
    name = nodeid.split("::")[-1]
    return name if 0 < len(name) <= MAX_TEST_NAME else None


def short_error(report) -> str:
    """'test_name: AssertionError: got 0 lines, expected 5' from a failed report."""
    crash = getattr(getattr(report, "longrepr", None), "reprcrash", None)
    message = crash.message if crash is not None else ""
    if not message:
        lines = [line for line in str(report.longrepr).splitlines() if line.strip()]
        message = lines[-1] if lines else "error"
    name = report.nodeid.split("::")[-1]
    message = _ANSI.sub("", message)
    return f"{name}: {' '.join(message.split())}"[:_FIRST_ERROR_CHARS]


def write_attempt(workspace: Workspace, batch: str, exercise: str, tally: Tally,
                  duration_s: float, *, interrupted: bool = False, partitions: int = 2,
                  source: bytes | None = None, suffix: str = ".py",
                  stop_reason: str | None = None, selection: str | None = None,
                  rebuild: bool = True) -> dict:
    """Append one host-owned record; optional frozen bytes identify the code actually run."""
    workspace.attempts_dir.mkdir(exist_ok=True)
    result = _result(tally, interrupted)
    line = {
        "time": datetime.now().isoformat(timespec="seconds"),
        "batch": batch, "exercise": exercise,
        "mode": _mode(workspace.batches_dir / batch), "result": result,
        "passed": tally.passed, "failed": tally.failed, "errors": tally.errors,
        "skipped": tally.skipped, "first_error": tally.first_error,
        "partitions": partitions, "duration_s": round(duration_s, 1),
    }
    # Preserve the old vocabulary; additional context never masquerades as a test pass.
    if stop_reason:
        line["stop_reason"] = stop_reason
    if selection:
        line["selection"] = selection
    if tally.tests:
        # Optional field: omitted when empty so older callers and synthetic tallies keep
        # the exact same shape; holds test names and outcome words only, never error text.
        line["tests"] = dict(tally.tests)
    student = student_path(workspace.batches_dir / batch / "exercises" / exercise)
    if code_hash := _code_hash(student, source):
        # Optional 12-hex SHA-256 of the tested student file on every run (passing runs
        # keep no snapshot file), so the GUI can tell when student.py changed after a pass.
        line["code_hash"] = code_hash
    if result in ("failed", "error"):
        if code := _snapshot(student, workspace.attempts_dir, batch, exercise, source, suffix):
            line["code"] = code
    with (workspace.attempts_dir / ATTEMPTS_FILE).open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(line, ensure_ascii=False) + "\n")
    if rebuild:
        rebuild_report(workspace)  # the log is closed before its report is read
    return line


def rebuild_report(workspace: Workspace) -> None:
    """Bring the private report up to date. Imported here as this plugin loads in every pytest
    run of the venv and only a recorded run needs it. The attempt is already safe on disk, so a
    failure here costs a stale report and a warning, and never the test result."""
    try:
        from tutor.eval.report import write_report

        write_report(workspace.root, workspace.course)
    except Exception as e:
        warnings.warn(f"report not updated: {e}", stacklevel=1)


def _code_hash(student: Path, source: bytes | None = None) -> str | None:
    """12-hex SHA-256 fingerprint of the tested student file, or None when none exists."""
    try:
        data = source if source is not None else (
            student.read_bytes() if student.is_file() else None)
    except OSError:
        return None
    return hashlib.sha256(data).hexdigest()[:12] if data is not None else None


def _snapshot(student: Path, attempts_dir: Path, batch: str, exercise: str,
              source: bytes | None = None, suffix: str = ".py") -> str | None:
    """Copy the failing student file into attempts/code/ once per content, keeping its
    suffix (.py, .c) so the held-out check can run it as that language; its path relative
    to attempts/, or None (with a warning) when it cannot be copied."""
    try:
        data = student.read_bytes() if source is None else source
        ending = student.suffix if source is None else suffix
        name = hashlib.sha256(data).hexdigest()[:12] + ending
        relative = Path(CODE_DIR, batch, exercise, name)
        target = attempts_dir / relative
        if not target.exists():  # the same mistake run again is kept once
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        return relative.as_posix()
    except OSError as e:
        warnings.warn(f"failing code not kept: {e}", stacklevel=1)
        return None


def _mode(batch_dir: Path) -> str | None:
    """`mode` from the batch's manifest.json ("learn" / "review"), None if not given."""
    try:
        return json.loads((batch_dir / "manifest.json").read_text(encoding="utf-8")).get("mode")
    except (OSError, ValueError, AttributeError):
        return None


def _result(tally: Tally, interrupted: bool) -> str:
    """A failure the run found comes first; "passed" only if every test ran and passed."""
    if tally.errors:
        return "error"
    if tally.failed:
        return "failed"
    if interrupted:
        return "interrupted"
    if tally.skipped:
        return "incomplete"
    return "passed"
