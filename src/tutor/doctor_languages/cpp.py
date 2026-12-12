"""C++'s doctor part: C's three conditions under C++'s names (doctor_languages/c.py).

g++ is gcc's C++ compiler and shares its sanitizer library, so the gcc 12 AddressSanitizer
warning holds for a course whose [requires] gxx is 12; C++ does not run natively on Windows
any more than C does; and C++ is validated only in a container.
"""

from __future__ import annotations

from collections.abc import Callable

from tutor.doctor_languages import LanguageDoctor, c
from tutor.doctor_rows import Row


def machine_checks(run: Callable, course=None) -> list[Row]:
    """C's AddressSanitizer row, read from the course's `gxx` entry."""
    return c.machine_checks(run, course, toolchain="gxx", title="C++")


def platform_problem(platform: str, runner: str | None) -> str | None:
    """C's host limit on native Windows, in C++'s name."""
    return c.platform_problem(platform, runner, title="C++")


# The smoke example is the whole-program one: a single student.cpp, no given files.
DOCTOR = LanguageDoctor("cpp", "station-rain-summary-cpp", machine_checks, platform_problem,
                        validation_needs_container=True)
