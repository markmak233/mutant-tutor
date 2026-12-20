"""Java inside a tutor test container. One compilation per pytest collection.

Only the JUnit bridge includes Checks.java. Differential and Example runs build the
candidate alone (with the supplied Driver for a method exercise). No build scripts,
source discovery, downloaded artifacts or request-controlled compiler switches.
"""

import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

from tutor.testkit_c import Run

_JUNIT = "/usr/share/java/junit-platform-console-standalone.jar"

# A constant bridge keeps each JUnit result visible to pytest, attempts and mutant
# signatures. Compiler and launcher errors happen at collection, never as killed bugs.
BRIDGE = '''"""Run the exercise's JUnit checks inside the course image."""
import pytest

from tutor.testkit_java import junit

results = junit()


@pytest.mark.parametrize("method", sorted(results))
def test_java(method):
    assert not results[method], results[method]
'''


def _compile(checks: bool) -> str:
    # A direct host pytest invocation must never launch the compiler. The course
    # selection and sandbox itself are enforced by execution.run_pytest.
    if not Path("/.dockerenv").exists() or Path.cwd() != Path("/work"):
        raise RuntimeError("Java exercises require the course container. Run tutor test.")
    classes = tempfile.mkdtemp(prefix="classes-")
    sources = ["student.java"]
    if Path("driver.java").is_file():
        sources.append("driver.java")
    if checks:
        sources.append("Checks.java")
    # Separate output and source paths exclude stray .class files in the exercise.
    done = subprocess.run(["javac", "-encoding", "UTF-8", "-proc:none", "-sourcepath",
                           classes, "-cp", _JUNIT if checks else classes, "-d", classes,
                           *sources], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=25)
    if done.returncode:
        raise RuntimeError("javac failed:\n" + done.stderr[:4000])
    return classes


class _Program:
    """The caller can supply stdin, never a class name or JVM argument."""

    def __init__(self):
        self.classes = _compile(False)
        self.main = "Driver" if Path("driver.java").is_file() else "Student"

    def run(self, *, stdin: str = "", check: bool = True) -> Run:
        # The outer runner also bounds the whole pytest session.
        result = subprocess.run(["java", "-Xmx256m", "-cp", self.classes, self.main],
                                input=stdin, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", timeout=5)
        if check and result.returncode:
            raise AssertionError(result.stderr[:2000])
        return Run(result.stdout, result.stderr, result.returncode)


def build(source: str = "student.java") -> _Program:
    """Compile the student class and optional driver for stdin/stdout tests."""
    if source != "student.java":
        raise ValueError("only student.java is compiled")
    return _Program()


def junit() -> dict[str, str]:
    """One message per Jupiter method. An empty message means it passed."""
    classes = _compile(True)
    with tempfile.TemporaryDirectory() as reports:
        done = subprocess.run(
            ["java", "-Xmx256m", "-jar", _JUNIT, "--class-path", classes,
             "--select-class", "Checks", "--include-engine", "junit-jupiter",
             "--disable-ansi-colors", "--fail-if-no-tests", "--reports-dir", reports],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20)
        report = Path(reports) / "TEST-junit-jupiter.xml"
        if done.returncode not in (0, 1) or not report.is_file():
            raise RuntimeError("JUnit failed:\n" + (done.stderr + done.stdout)[:2500])
        # Missing, disabled and ambiguous tests cannot establish a pass or a kill.
        suite = ET.parse(report).getroot()
        results = {}
        for case in suite.findall("testcase"):
            name = case.attrib["name"].removesuffix("()")
            if not name.isidentifier() or name in results or case.find("skipped") is not None:
                raise RuntimeError("Use distinct, enabled @Test methods in Checks")
            error = case.find("failure")
            if error is None:
                error = case.find("error")
            # Keep the exception kind for rule-based hints. Assertion messages
            # distinguish failures of the same test under different mutants.
            results[name] = "" if error is None else (
                error.get("type", "JUnit failure") + ": "
                + (error.get("message") or error.text or "no detail"))[:2000]
        if not results or bool(done.returncode) != any(results.values()):
            raise RuntimeError("JUnit results missing or inconsistent with launcher status")
        return results
