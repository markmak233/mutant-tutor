"""Locate the files of one exercise.

An exercise lives in two directories: the student-facing one (student.py, test_student.py,
hints.md, sample_input/) and the validator-only one (metadata.json, skeleton.py,
reference.py, mutants/, oracle.py, test_oracle.py). In examples/ they are exercise/ and
solution/; in a workspace batch they are exercises/<id>/ and solutions/<id>/, so both paths
are passed in.

A C exercise (metadata "language": "c") has the same layout with .c code: student.c,
skeleton.c, reference.c, mutants/*.c, and for a function exercise a driver.c (and any .h) in
the student-facing folder. Its tests and oracle stay Python. A C++ exercise ("language":
"cpp") is the same with .cpp code (student.cpp, a given driver.cpp); tutor.compiled holds what
differs between the two.

Every check works the same way: copy the exercise's test files into a temp dir with one
candidate as student.py (the reference, the skeleton, a mutant, or for the held-out check
the owner's own code) and run pytest there. `ExerciseFiles` answers "which files does
that run need?".
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from tutor import compiled
from tutor.compiled import Compiled
from tutor.execution import DEFAULT_TIMEOUT_S
from tutor.languages import CODE_SUFFIX
from tutor.schema import language_of
from tutor.testkit_c import C_FLAGS_ENV, course_flags

# The file names the format fixes. Tests always import the code under test as `student`.
STUDENT_FILE = "student.py"
TEST_FILE = "test_student.py"
ORACLE_FILE = "oracle.py"
ORACLE_TEST_FILE = "test_oracle.py"

# Never copied into a test run: student.py is replaced by the code under test, and the
# rest is for people (hints) or left behind by running things by hand.
_NOT_COPIED = {STUDENT_FILE, "hints.md", "question.md", "sample_output", "__pycache__"}


# How heavy a framework's test runs are, for the executor's caps (execution.py). Light:
# plain Python in one process. Heavy: a JVM per run (Spark). An MRJob exercise on the
# Hadoop runner is heavy too. A framework in neither set counts as heavy, so a new one is
# slow rather than wrong until it is measured; tests check every framework the format
# allows is listed here.
# C is light: a compile and small programs, no JVM (measured with the examples, 2026-11-07).
LIGHT_FRAMEWORKS = frozenset({"python", "mrjob", "c", "cpp", "sql"})
# JUnit and the Java oracle both start JVMs and share the lower concurrency cap.
HEAVY_FRAMEWORKS = frozenset({"pyspark-rdd", "pyspark-df", "java"})


class ExerciseError(Exception):
    """A required file is missing or malformed. The message names it."""


@dataclass(frozen=True)
class ExerciseFiles:
    """Paths to one exercise's files, found by `load_exercise`. Nothing is read or run
    here except metadata.json, which `load_exercise` has already parsed."""

    exercise_id: str
    exercise_dir: Path  # the student-facing folder; its files are copied into every run
    reference: Path
    skeleton: Path
    mutants: tuple[Path, ...]  # sorted by name, so reports list them in a stable order
    metadata: dict = field(default_factory=dict)  # parsed metadata.json
    oracle: Path | None = None  # plain-Python specification
    oracle_test: Path | None = None  # hypothesis test comparing student.py with the oracle

    @property
    def timeout_s(self) -> float:
        """Per pytest run: metadata `timeout_s` (Hadoop exercises need longer), else the
        runner's default; the format allows null, which means the default."""
        value = self.metadata.get("timeout_s")
        return DEFAULT_TIMEOUT_S if value is None else float(value)

    @property
    def language(self) -> str:
        """"python", "c" or "cpp" (schema.language_of)."""
        return language_of(self.metadata)

    @property
    def compiled(self) -> Compiled | None:
        """The record of a C or C++ exercise's language (tutor.compiled); None for Python.
        What the rules ask instead of comparing the language with "c"."""
        return compiled.get(self.language)

    @property
    def student_file(self) -> str:
        """What the tests compile or import as the code under test: student.py, student.c
        or student.cpp."""
        return "student" + CODE_SUFFIX[self.language]

    @property
    def run_env(self) -> dict[str, str]:
        """Variables every test run of this exercise needs: for C and C++, the course's
        compiler flags for that language, since a run in a container cannot read
        workspace.toml. Empty for Python. ValueError when the course's flags are malformed."""
        language = self.compiled
        if language is None or language is compiled.SQL:
            return {}
        flags = course_flags(self.exercise_dir, language)
        return {C_FLAGS_ENV: json.dumps(list(language.default_flags) if flags is None
                                        else flags)}

    @property
    def heavy(self) -> bool:
        """Its test runs start a JVM (Spark, or the Hadoop runner), or its framework is
        unknown: they run under the executor's lower cap."""
        return (self.metadata.get("framework") not in LIGHT_FRAMEWORKS
                or self.metadata.get("runner") == "hadoop")

    def run_files(self, candidate: Path) -> dict[str, Path]:
        """Everything the tests need (test file, sample data, ...), with `candidate`
        copied in as student.py. This is how one test file checks reference, skeleton
        and every mutant in turn."""
        # Name inside the temp dir -> source path. Hidden files (.pytest_cache, .DS_Store)
        # and the files in _NOT_COPIED stay behind.
        files = {
            path.name: path
            for path in sorted(self.exercise_dir.iterdir())
            if path.name not in _NOT_COPIED and not path.name.startswith(".")
        }
        files[self.student_file] = candidate
        return files

    def differential_files(self, candidate: Path | None = None) -> dict[str, Path]:
        """For rule 4: `candidate` (the reference unless given; the held-out check passes
        the owner's solution) as student.py with oracle.py and test_oracle.py, and without
        test_student.py, so pytest runs only the differential test."""
        if self.oracle is None or self.oracle_test is None:
            raise ExerciseError(f"{self.exercise_id} has no oracle.py / test_oracle.py")
        files = self.run_files(candidate or self.reference)
        files.pop(TEST_FILE, None)
        if self.language == "sql":
            # The separate oracle gets the schema and generates its own data.
            # Keep the fixed cases and expected results out of its temp folder.
            files.pop("cases.json", None)
        files[ORACLE_FILE] = self.oracle
        files[ORACLE_TEST_FILE] = self.oracle_test
        return files


def load_exercise(exercise_dir: Path, solution_dir: Path) -> ExerciseFiles:
    """Find an exercise's files; raise ExerciseError naming the first one missing, or a
    metadata.json without an `id`. Whether metadata fits the format is rule 0's job, so a
    bad field still loads and is reported there; only its language must be known, since it
    names the code files."""
    for path in (exercise_dir / TEST_FILE, solution_dir / "metadata.json"):
        if not path.is_file():
            raise ExerciseError(f"missing {path}")

    try:
        metadata = json.loads((solution_dir / "metadata.json").read_text(encoding="utf-8"))
        exercise_id = metadata["id"]
    except (json.JSONDecodeError, KeyError, TypeError) as e:
        raise ExerciseError(f"{solution_dir / 'metadata.json'} needs an `id`: {e}") from e
    language = metadata.get("language", "python")
    if language not in CODE_SUFFIX:
        raise ExerciseError(f"{solution_dir / 'metadata.json'}: language {language!r} is not "
                            f"one of {', '.join(CODE_SUFFIX)}")
    suffix = CODE_SUFFIX[language_of(metadata)]
    for path in (solution_dir / f"reference{suffix}", solution_dir / f"skeleton{suffix}"):
        if not path.is_file():
            raise ExerciseError(f"missing {path}")

    # No mutants/ folder loads as no mutants; rule 3 then fails with a clear reason.
    mutants_dir = solution_dir / "mutants"
    mutants = tuple(sorted(mutants_dir.glob(f"*{suffix}"))) if mutants_dir.is_dir() else ()
    # Optional here; rule 4 reports their absence instead of loading failing.
    oracle = solution_dir / ORACLE_FILE
    oracle_test = solution_dir / ORACLE_TEST_FILE
    return ExerciseFiles(
        exercise_id=exercise_id,
        exercise_dir=exercise_dir,
        reference=solution_dir / f"reference{suffix}",
        skeleton=solution_dir / f"skeleton{suffix}",
        mutants=mutants,
        metadata=metadata,
        oracle=oracle if oracle.is_file() else None,
        oracle_test=oracle_test if oracle_test.is_file() else None,
    )
