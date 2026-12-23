"""The compiled languages an exercise's code can be in, one record each
(docs/design/execution.md, "Languages in the plan").

C and C++ go down one path: pytest tests build the code with tutor.testkit_c and run the
program, a static check reads the sources (validation/csource.py), and validation runs only
in a container. What differs between them is data, kept here, so that the code which asks
"is this exercise compiled, and how" reads a record instead of comparing with "c".

Only the standard library is imported: tutor.testkit_c reads this module inside the test
container, where none of tutor's dependencies is installed.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass


@dataclass(frozen=True)
class Compiled:
    """What building one compiled language's exercises needs to know."""

    key: str  # metadata.json's "language", and the table [languages.<key>] in workspace.toml
    title: str  # as messages name it
    suffix: str  # of the code files: student<suffix>, reference<suffix>, mutants/*<suffix>
    compiler_env: str  # the variable that names another compiler, as make reads it
    compiler: str  # the command when that variable is not set
    install: str  # what to install, for a "no compiler" message
    default_flags: tuple[str, ...]  # without a course: a current standard, the usual warnings
    always_flags: tuple[str, ...]  # added to every build, after the course's flags
    toolchain: str  # the [requires] name that holds the compiler's version


# Added to every build of either language.
_SANITIZER_FLAGS = (
    "-g",  # line numbers in a sanitizer's report
    "-fsanitize=address,undefined",
    # UBSan prints and carries on by default; this makes it stop the program, so a test fails.
    "-fno-sanitize-recover=all",
    "-fno-omit-frame-pointer",  # readable stack traces in ASan's reports
)

C = Compiled(
    key="c", title="C", suffix=".c", compiler_env="CC", compiler="cc", install="gcc or clang",
    default_flags=("-std=c11", "-Wall"),
    # C99 lets code call a function it never declared; the static check of headers relies on
    # that being an error.
    always_flags=(*_SANITIZER_FLAGS, "-Werror=implicit-function-declaration"),
    toolchain="gcc")
# C++ refuses an undeclared function by itself, and g++ refuses the option above as one "not
# valid for C++" once warnings are errors (measured with g++ 14, 2026-12-06), so it is C's
# alone. `c++` is the name both gcc (g++) and clang (clang++) install. Its [requires] name
# is spelled `gxx`: every name of that table is read as a package name in many places, and
# a "+" is not one (package_bounds.identity).
CPP = Compiled(
    key="cpp", title="C++", suffix=".cpp", compiler_env="CXX", compiler="c++",
    install="g++ or clang", default_flags=("-std=c++17", "-Wall"),
    always_flags=_SANITIZER_FLAGS, toolchain="gxx")

# Java uses a separate test kit. Its build options are fixed by the runner.
JAVA = Compiled("java", "Java", ".java", "JAVAC", "javac", "OpenJDK", (), (), "javac")
# SQLite prepares the statement inside the course image. It shares the
# container-only source layout but has no external compiler or version field.
SQL = Compiled("sql", "SQL", ".sql", "", "", "SQLite bundled with Python", (), (), "")
LANGUAGES = {language.key: language for language in (C, CPP, JAVA, SQL)}


def get(key: object) -> Compiled | None:
    """The record of the language `key` names ("c", "cpp"); None for Python and anything
    else."""
    return LANGUAGES.get(key) if isinstance(key, str) else None


def of_suffix(suffix: str) -> Compiled | None:
    """The language whose code files end in `suffix` (".c", ".cpp"); None for any other."""
    return next((language for language in LANGUAGES.values() if language.suffix == suffix),
                None)


def of_sources(sources: Iterable[str]) -> Compiled:
    """The language a build of `sources` (file names) is in: C++ when one of them is a .cpp
    file, else C. ValueError when .c and .cpp files are mixed: one compiler builds one
    program here, and each language has its own flags."""
    names = list(sources)
    cpp = [name for name in names if name.endswith(CPP.suffix)]
    c = [name for name in names if name.endswith(C.suffix)]
    if cpp and c:
        raise ValueError(f"a program is built from C files or from C++ files, not both: "
                         f"{', '.join(names)}")
    return CPP if cpp else C
