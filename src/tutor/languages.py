"""Which languages a course's exercises are written in (docs/design/execution.md, "C").

Python needs nothing declared. Another language is declared in workspace.toml by a table of its
own, which only the owner writes (the GUI's Environment page offers it), e.g.

    [languages.c]
    flags = ["-Wall", "-std=c99"]

Other languages: SQL ([languages.sql]), Java ([languages.java]), C and C++ ([languages.cpp]).
A table for any other language, or a [requires] entry naming the toolchain of one (rustc, ...),
is reported as not supported yet, instead of being taken for a pip package and failing
later. The C++ compiler is `gxx` in [requires]: an entry written `g++` is told so, and a
build tool (cmake) is refused, since the test kit compiles every exercise itself.

A course has one compiled language at most (owner, 2026-12-07): its plan, drafts and
prompts are one language's (graph/languages.py), so a second table would be passed over
without a word; `problems` says so instead. compiled_language is that language's record, and
what holds for any compiled language (tests only in a container) asks it.

suggested_flags reads the course's cached lectures for the compiler command lines they show
(gcc's for C, g++'s for C++) and proposes their flags, with the line it took them from; no
model is asked.

student_path tells which file of an exercise folder is the learner's code. It lives here, in
a module of the standard library only, because the attempts plugin (loaded in every pytest
run) and the progress report need it and must stay light.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

from tutor import compiled
from tutor.testkit_c import check_flags

SUPPORTED = ("c", "cpp", "java", "sql")
# The keys a compiled language's table may hold: C's and C++'s are the same.
C_KEYS = frozenset({"flags"})
# The suffix of each language's code files: student<suffix>, skeleton<suffix>,
# reference<suffix>, mutants/*<suffix> (validation/exercise.py lays the files out).
CODE_SUFFIX = {"python": ".py", **{key: found.suffix for key, found in compiled.LANGUAGES.items()}}
# Toolchains of languages not supported yet, by the name a [requires] entry would give them.
TOOLCHAINS = {
    "rustc": "Rust", "cargo": "Rust", "go": "Go", "ghc": "Haskell", "cabal": "Haskell",
    "node": "JavaScript", "nodejs": "JavaScript", "npm": "JavaScript", "tsc": "TypeScript",
    "dotnet": "C#", "rscript": "R", "octave": "MATLAB/Octave", "matlab": "MATLAB",
    "kotlinc": "Kotlin", "scalac": "Scala", "sbt": "Scala", "swift": "Swift",
    "spim": "assembly", "mars": "assembly", "rars": "assembly",
}
_SUPPORTED_TEXT = "exercises can be in Python, C, C++, Java or SQL"
# [requires] names that are C++'s compiler under another spelling: the table's names are
# read as package names, where "+" has no place, so the compiler is `gxx` (as conda has it).
_GXX_SPELLINGS = frozenset({"g++", "clang++", "c++"})
# Build tools no exercise is built with: the test kit runs the compiler itself.
_BUILD_TOOLS = frozenset({"cmake", "maven", "mvn", "gradle"})


def declared(data: Mapping) -> list[str]:
    """The languages the parsed workspace.toml declares besides Python, as written."""
    tables = data.get("languages", {})
    return list(tables) if isinstance(tables, dict) else []


def compiled_language(data: Mapping) -> compiled.Compiled | None:
    """The compiled language the course declares, as tutor.compiled records it; None for a
    Python course. The first supported one, should the file declare two (`problems` reports
    that): what asks this (may tests run on this machine?) must answer for a file that is
    wrong, too."""
    return next((compiled.get(key) for key in declared(data) if key in SUPPORTED), None)


@dataclass(frozen=True)
class Language:
    """A language a course's exercises can be in, as the Environment page lists it. A new
    language adds one here, its parts in graph/, and a settings part on the page."""

    key: str  # [languages.<key>] declares it; Python needs nothing declared
    title: str
    toolchain: str  # the [requires] name that holds its version
    default_version: str  # what adding the language writes in [requires] when missing
    role: str  # what the course uses it for


PYTHON = Language("python", "Python", "python", "",
                  "runs the tests (pytest) and the oracle; every course has it")
# gcc 14: the test image's (Debian trixie's, image_recipe.DEBIAN_BY_GCC), where C is
# validated. Not 12 (bookworm's): its AddressSanitizer hangs on kernels with 32 bits of mmap
# randomisation, as Docker Desktop's WSL 2 VM has (docs/design/execution.md, "C").
C = Language("c", "C", "gcc", "14", "the exercises are written in C, compiled by gcc")
# g++ 14 for the same reason: Debian's g++ is its gcc's version, and so is its sanitizer.
CPP = Language("cpp", "C++", "gxx", "14",
               "the exercises are written in C++, compiled by g++")
# The JDK includes java. Keep the Spark runtime declaration independent.
JAVA = Language("java", "Java", "javac", "21", "Java exercises with OpenJDK and JUnit 5")
# SQLite comes with the image's Python. Never add it as a pip requirement.
SQL = Language("sql", "SQL", "", "", "read-only queries on in-memory SQLite tables")
LANGUAGES = {language.key: language for language in (PYTHON, C, CPP, JAVA, SQL)}


def course_languages(data: Mapping) -> list[Language]:
    """The course's languages, Python first: Python always (the tests are pytest), then the
    supported ones workspace.toml declares."""
    return [PYTHON, *(LANGUAGES[k] for k in SUPPORTED if k in declared(data))]


def not_supported_yet() -> list[str]:
    """Languages named by a toolchain this tool knows of but cannot generate for yet; one
    named inside another ("MATLAB" in "MATLAB/Octave") once."""
    names = set(TOOLCHAINS.values())
    parts = {part for name in names if "/" in name for part in name.split("/")}
    return sorted(names - parts, key=str.lower)


def student_path(exercise_dir: Path) -> Path:
    """The learner's code file in an exercise folder: student.c in a C exercise, else
    student.py (also when neither is there, so a message names the usual file). Told by the
    file that is there, not by metadata.json: that sits in solutions/, and the learner's
    side (the GUI's pages, the attempts plugin) reads only the exercise folder."""
    for suffix in CODE_SUFFIX.values():
        if (path := exercise_dir / f"student{suffix}").is_file():
            return path
    return exercise_dir / "student.py"


def problems(data: Mapping) -> list[str]:
    """What is wrong with the parsed workspace.toml's [languages], one line each."""
    tables = data.get("languages", {})
    if not isinstance(tables, dict):
        return ["[languages] must be a table of languages, e.g. [languages.c]"]
    found = []
    for name, table in tables.items():
        if name not in SUPPORTED:
            found.append(f"[languages.{name}]: {name} is not supported yet ({_SUPPORTED_TEXT})")
            continue
        if not isinstance(table, dict):
            found.append(f"[languages.{name}] must be a table")
            continue
        if name == "sql":
            if table:
                found.append("[languages.sql] takes no options. SQLite comes with Python.")
            continue
        if name == "java":
            # No free compiler arguments or annotation processors from a lecture.
            if table:
                found.append("[languages.java] takes no options. Set javac in [requires].")
            continue
        unknown = sorted(set(table) - C_KEYS)
        if unknown:
            found.append(f"[languages.{name}]: unknown key {', '.join(unknown)} (known: flags)")
        if "flags" in table:
            try:
                check_flags(table["flags"], f"[languages.{name}] flags")
            except ValueError as e:
                found.append(str(e))
    # One compiled language a course: generation reads one (graph/languages.py).
    several = [name for name in tables if name in SUPPORTED]
    if len(several) > 1:
        found.append("a course has one compiled language, and this one declares "
                     + " and ".join(f"[languages.{name}]" for name in several)
                     + ": keep one")
    return found


def toolchain_problem(name: str) -> str | None:
    """Why a [requires] name is refused: the toolchain of a language not supported yet, the
    C++ compiler under a name the table cannot hold, or a build tool; None otherwise."""
    if name.lower() in _GXX_SPELLINGS:
        return (f"[requires] {name}: the C++ compiler is written gxx here (a [requires] name "
                'is read as a package name, which has no "+"), e.g. gxx = "14"')
    if name.lower() in _BUILD_TOOLS:
        return (f"[requires] {name} is a build tool, and exercises are not built with one: "
                "the tests compile each program themselves")
    language = TOOLCHAINS.get(name.lower())
    if language is None:
        return None
    return (f"[requires] {name} is a {language} toolchain, and {language} is not supported yet "
            f"({_SUPPORTED_TEXT})")


# --- the flags the lectures compile with ------------------------------------------------------

# A compile line, by language: the compiler's name as a word of its own (not "access", not
# "gcc-ar"; "clang" is not "clang++", nor "cc" the end of "gcc"), then the rest of the line
# up to a backquote, where its flags are looked for.
_COMMANDS = {
    "c": re.compile(r"(?<![\w.-])(?:gcc|cc|clang)(?![\w.+-])([^\n`]*)"),
    "cpp": re.compile(r"(?<![\w.+-])(?:g\+\+|c\+\+|clang\+\+)(?![\w.+-])([^\n`]*)"),
}
# The flags a course's exercises take from such a line: the standard and the warnings.
_FLAG = re.compile(r"(?<!\S)(-std=[\w+]+|-W[\w=-]+|-pedantic(?:-errors)?|-ansi)(?!\S)")


@dataclass(frozen=True)
class FlagSuggestion:
    """The flags most of the lectures' compile lines use, and where. `count`: how many lines
    use exactly these; `lines`: how many compile lines there are."""
    flags: list[str]
    lecture: str
    page: str
    line: str
    count: int
    lines: int


def suggested_flags(lecture_pages: Iterable[tuple[str, str, str]], language: str = "c"
                    ) -> FlagSuggestion | None:
    """From (lecture, page label, text) of the cached lectures: the set of standard and
    warning flags the most compile lines of `language` ("c" or "cpp") share, in their first
    line's order; None when no line shows any."""
    if language in ("java", "sql"):  # No course-supplied compiler flags.
        return None
    command = _COMMANDS[language]
    # By the set of flags, so "-Wall -std=c99" and "-std=c99 -Wall" count together.
    seen: Counter[frozenset[str]] = Counter()
    # Each set's first line: (its flags in the order written, lecture, page, the line).
    first: dict[frozenset[str], tuple[list[str], str, str, str]] = {}
    total = 0
    for lecture, page, text in lecture_pages:
        for line in text.splitlines():
            match = command.search(line)
            flags = list(dict.fromkeys(_FLAG.findall(match.group(1)))) if match else []
            if not flags:
                continue
            total += 1
            key = frozenset(flags)
            seen[key] += 1
            first.setdefault(key, (flags, lecture, page, line.strip()))
    if not seen:
        return None
    key, count = seen.most_common(1)[0]
    flags, lecture, page, line = first[key]
    return FlagSuggestion(flags, lecture, page, line, count, total)


def lecture_pages(workspace: Path) -> list[tuple[str, str, str]]:
    """(lecture, page label, text) of every cached lecture page, for suggested_flags."""
    from tutor.materials import cache  # here: materials imports far more than this module needs
    from tutor.materials.requires import lecture_files

    pages = []
    for path in lecture_files(workspace):
        lecture = path.name.removesuffix(".md")
        for _, entry in sorted(cache.load(path).items()):
            pages.append((lecture, f"p.{entry.number}", entry.body))
    return pages
