"""Doctor's per-language parts, matching tutor.languages and graph/prompt_parts.

A third language adds one module defining its LanguageDoctor, its entry in DOCTORS,
a shipped example, and tests for its machine checks and platform problem. Nothing in
doctor.py changes. Frameworks use envcheck requirements, not this language registry.
"""

from collections.abc import Callable
from dataclasses import dataclass

from tutor.doctor_rows import Row


def _no_checks(run: Callable, course=None) -> list[Row]:
    """Most languages have no additional machine-wide constraints."""
    return []


def _no_problem(platform: str, runner: str | None) -> str | None:
    """Host practice is allowed unless the language explicitly says otherwise."""
    return None


@dataclass(frozen=True)
class LanguageDoctor:
    """Machine conditions, host practice limits, and validation policy are independent."""

    key: str
    smoke_example: str
    # (run, course): doctor_checks.Course, or None without a course; a condition of the
    # machine may matter only with what the course asks for (C's gcc 12, for one).
    machine_checks: Callable[..., list[Row]] = _no_checks
    platform_problem: Callable[[str, str | None], str | None] = _no_problem
    validation_needs_container: bool = False


# Load parts only after their dataclass exists, avoiding a registry/part import cycle.
from tutor.doctor_languages.c import DOCTOR as C  # noqa: E402
from tutor.doctor_languages.cpp import DOCTOR as CPP  # noqa: E402
from tutor.doctor_languages.python import DOCTOR as PYTHON  # noqa: E402

# The JVM has no C sanitizer checks. Smoke still needs the course image.
JAVA = LanguageDoctor("java", "station-peak-java", validation_needs_container=True)
# Smoke validates the same fixed fixture runner used for learner attempts.
SQL = LanguageDoctor("sql", "station-totals-sql", validation_needs_container=True)
DOCTORS = {part.key: part for part in (PYTHON, C, CPP, JAVA, SQL)}
