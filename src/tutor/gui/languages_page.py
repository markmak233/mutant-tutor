"""The language part of a course's Environment page (owner, 2026-11-07; docs/design/execution.md,
"C").

One list, Python first (always: the tests are pytest), each row its [requires] toolchain's
version; below it each language's own settings (Python's packages and tools; a compiled
language's flags and headers). Adding C writes [languages.c] with its compiler flags
(proposed from the gcc lines the lectures show) and `gcc` in [requires]; removing it takes
both away, with [safety] allow_headers. C++ is added and removed the same way, as
[languages.cpp] and `gxx`, from the lectures' g++ lines. A course has one compiled language
(tutor.languages): the other is not offered while one is there, and adding it is refused.
Such a course's tests run only in the container, so "host" is refused for it
(environment.save_runner); on this machine `gcc` may be another compiler (macOS's is clang),
which the learner's own runs can use, so that row is shown as differing, not as missing.

The rest of the page ([requires] as a table, where tests run, the installs, the requirements
draft) is environment.py, whose rules for [requires] this module uses.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import tomlkit

from tutor import compiled, languages, workspace
from tutor.gui import toml_edit
from tutor.gui.courses import Course
from tutor.gui.environment import check_requires, runner, save_requires
from tutor.gui.i18n import gettext_ as _
from tutor.gui.toml_edit import put
from tutor.testkit_c import check_flags

IMAGE_GCC = languages.C.default_version
# A header a course may allow besides the standard library's, by language. C's end in .h
# (unistd.h, sys/stat.h); C++'s own have no suffix (filesystem), and its courses also use
# C's and .hpp files. No "..", no leading "/", nothing but name characters: the name goes
# into the static check's allowlist and into prompts.
_NAME = r"[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*"
HEADERS = {"c": re.compile(rf"^{_NAME}\.h$"), "cpp": re.compile(rf"^{_NAME}(\.h|\.hpp)?$")}
# What the page shows as wrong input's right shape, by language: flags, then headers.
_EXAMPLES = {"c": ("-Wall -std=c99", "unistd.h or sys/stat.h"),
             "cpp": ("-Wall -std=c++17", "filesystem or sys/stat.h")}
# The compiler in the test image, as the page names it (the record's `compiler` is the
# command run on this machine: cc, c++).
IMAGE_COMPILER = {"c": "gcc", "cpp": "g++", "java": "javac", "sql": "SQLite"}


@dataclass(frozen=True)
class LanguageView:
    """Step 1's part for the course's compiled language (C when it has none: the part is
    shown only for a declared one). `flags`: what the box starts with (the course's flags,
    else the lectures', else the default); `problems`: tutor.languages.problems of the
    file."""
    key: str  # "c" or "cpp"
    title: str
    compiler: str  # the image's compiler, by name
    declared: bool
    flags: str
    headers: str
    default_flags: str  # what exercises are compiled with when the course names none
    suggestion: languages.FlagSuggestion | None
    problems: list[str]

    @property
    def c(self) -> bool:
        """Whether the course declares C."""
        return self.declared and self.key == "c"


def language_view(course: Course, key: str | None = None) -> LanguageView:
    """The view of language `key`; by default the course's compiled language, else C."""
    data = _data(course)
    if key is None:
        found = languages.compiled_language(data)
        key = found.key if found else "c"
    record = compiled.get(key)
    is_declared = key in languages.declared(data)
    table = data.get("languages", {}).get(key, {}) if is_declared else {}
    suggestion = languages.suggested_flags(languages.lecture_pages(course.workspace.root), key)
    flags = table.get("flags") if isinstance(table, dict) else None
    if not isinstance(flags, list):
        flags = suggestion.flags if suggestion else list(record.default_flags)
    headers = data.get("safety", {}).get("allow_headers", [])
    return LanguageView(key, record.title, IMAGE_COMPILER[key], is_declared,
                        " ".join(map(str, flags)),
                        " ".join(map(str, headers)) if isinstance(headers, list) else "",
                        " ".join(record.default_flags), suggestion, languages.problems(data))


def save_language(course: Course, key: str, on: bool, flags_text: str, headers_text: str
                  ) -> list[str]:
    """`on`: [languages.<key>] flags, [safety] allow_headers, and the language's compiler in
    [requires] (gcc for C, gxx for C++) when it is not there, then VS Code's
    .vscode/c_cpp_properties.json with the flags' standard. Off: the table, allow_headers,
    the compiler's row and that file go; the rest of [requires] stays."""
    if key not in languages.SUPPORTED:
        return [_("%(key)r is not a language that can be added.") % {"key": key}]
    language = languages.LANGUAGES[key]
    data = _data(course)
    if not isinstance(data.get("languages", {}), dict):
        return [_("[languages] in workspace.toml is not a table of languages: fix it by hand.")]
    # One compiled language a course (tutor.languages): the other goes first.
    other = next((languages.LANGUAGES[k] for k in languages.declared(data)
                  if k in languages.SUPPORTED and k != key), None)
    if on and other:
        return [_("%(other)s is this course's language, and a course has one compiled "
                  "language: remove %(other)s before adding %(language)s.")
                % {"other": other.title, "language": language.title}]
    if key == "sql":
        # The Python image already contains SQLite. Keep all package versions
        # and the owner's editor settings intact on both add and removal.
        if flags_text or headers_text:
            return ["SQL has no compiler flags or headers."]
        tables = dict(data.get("languages", {}))
        if on:
            tables[key] = {}
        else:
            tables.pop(key, None)

        def change_sql(doc):
            if on:
                if "languages" not in doc:
                    doc["languages"] = tomlkit.table(is_super_table=True)
                doc["languages"]["sql"] = tomlkit.table()
            elif "sql" in doc.get("languages", {}):
                del doc["languages"]["sql"]
                if not doc["languages"]:
                    del doc["languages"]

        return toml_edit.edit_tables(course.workspace.root, change_sql, {"languages": tables})
    if key == "java":
        # No C editor file, header list or options. Keep an existing JVM requirement
        # when adding/removing Java on a Spark course.
        if flags_text or headers_text:
            return ["Java takes no C flags or headers."]
        tables = dict(data.get("languages", {}))
        requires = dict(data.get("requires", {}))
        if on:
            version = str(requires.get("java", language.default_version)).split(".")[0]
            requires.setdefault("javac", version)
            if str(requires["javac"]) not in ("17", "21") or (
                    "java" in requires and str(requires["javac"]) != version):
                return ["Choose matching OpenJDK and javac versions (17 or 21)."]
            tables[key] = {}
        else:
            tables.pop(key, None)
            requires.pop("javac", None)

        def change_java(doc):
            if on:
                if "languages" not in doc:
                    doc["languages"] = tomlkit.table(is_super_table=True)
                doc["languages"]["java"] = tomlkit.table()
                if "requires" not in doc:
                    doc["requires"] = tomlkit.table()
                put(doc["requires"], "javac", requires["javac"])
            elif "java" in doc.get("languages", {}):
                del doc["languages"]["java"]
                if not doc["languages"]:
                    del doc["languages"]
                if "javac" in doc.get("requires", {}):
                    del doc["requires"]["javac"]

        return toml_edit.edit_tables(course.workspace.root, change_java,
                                     {"languages": tables, "requires": requires})
    flags = flags_text.split()
    headers = headers_text.replace(",", " ").split()
    flags_example, headers_example = _EXAMPLES[key]
    problems = []
    if on:
        try:
            check_flags(flags, "The compiler flags")
        except ValueError:
            problems.append("The compiler flags must be options separated by spaces, such as "
                            f'"{flags_example}".')
        problems += [f"{h} is not a header name such as {headers_example}." for h in headers
                     if not HEADERS[key].match(h)]
    if problems:
        return problems
    toolchain, version = language.toolchain, language.default_version
    others = {k: v for k, v in data.get("languages", {}).items() if k != key}
    expected_languages = {**others, **({key: {"flags": flags}} if on else {})}
    safety = {k: v for k, v in data.get("safety", {}).items() if k != "allow_headers"}
    expected_safety = {**safety, **({"allow_headers": headers} if on and headers else {})}
    # From the file as it is now, not as the page loaded it: accepting a compiler candidate
    # writes [requires] first and then adds the language, which must keep that version.
    before = data.get("requires", {}) if isinstance(data.get("requires"), dict) else {}
    requires = dict(before)
    if on and toolchain not in requires:
        requires[toolchain] = version
    elif not on:
        requires.pop(toolchain, None)  # its version in the language list goes with it
    expected = {"languages": expected_languages, "safety": expected_safety,
                "requires": requires}

    def change(doc) -> None:
        # The language's own table: made or updated, or taken out (and [languages] with it
        # when nothing is left there).
        if on:
            if "languages" not in doc:
                doc["languages"] = tomlkit.table(is_super_table=True)
            table = doc["languages"].get(key)
            if table is None:
                table = tomlkit.table()
                doc["languages"][key] = table
            put(table, "flags", flags)
        elif "languages" in doc and key in doc["languages"]:
            del doc["languages"][key]
            if not doc["languages"]:
                del doc["languages"]
        # The extra headers: written when there are any, else removed.
        if "allow_headers" in expected_safety:
            if "safety" not in doc:
                doc["safety"] = tomlkit.table()
            put(doc["safety"], "allow_headers", headers)
        elif "safety" in doc and "allow_headers" in doc["safety"]:
            del doc["safety"]["allow_headers"]
            if not doc["safety"]:
                del doc["safety"]
        # The compiler's row, only when this save adds or removes it.
        if requires != before:
            if "requires" not in doc:
                doc["requires"] = tomlkit.table()
            if on:
                put(doc["requires"], toolchain, version)
            else:
                del doc["requires"][toolchain]

    problems = toml_edit.edit_tables(course.workspace.root, change, expected)
    if not problems:
        # VS Code's settings follow the flags (or go with the language), unless the course
        # has a file of its own.
        workspace.write_c_editor_config(course.workspace.root, flags if on else None, key)
    return problems


@dataclass(frozen=True)
class LanguageRow:
    """A row of step 1's language list: the language, its toolchain's version in [requires]
    ("" when none), and whether it can be removed (not Python, which runs the tests)."""
    language: languages.Language
    version: str
    removable: bool


@dataclass(frozen=True)
class LanguagesView:
    """Step 1's language list. `addable`: supported languages the course can still take
    (no compiled one while it has another); `not_yet`: the names this tool knows but cannot
    generate for; `hints`: why an addable language may be the course's (the lectures
    compile it), each with the line that shows it, beside "Add a language"."""
    rows: list[LanguageRow]
    addable: list[languages.Language]
    not_yet: list[str]
    hints: list[tuple[languages.Language, languages.FlagSuggestion]]


def languages_view(course: Course) -> LanguagesView:
    data = _data(course)
    chosen = languages.course_languages(data)
    requires = course.workspace.requires
    rows = [LanguageRow(lang, requires.get(lang.toolchain, ""), lang is not languages.PYTHON)
            for lang in chosen]
    # A course has one compiled language: with one chosen, the others are not offered.
    has_compiled = languages.compiled_language(data) is not None
    addable = [lang for lang in languages.LANGUAGES.values() if lang not in chosen
               and not (has_compiled and lang.key in languages.SUPPORTED)]
    pages = languages.lecture_pages(course.workspace.root) if addable else []
    hints = [(lang, found) for lang in addable if lang.key in languages.SUPPORTED
             and (found := languages.suggested_flags(pages, lang.key))]
    return LanguagesView(rows, addable, languages.not_supported_yet(), hints)


def toolchains(course: Course) -> set[str]:
    """The [requires] names the language list shows (python, and gcc for a C course or gxx
    for a C++ one), which
    the packages-and-tools list leaves out and keeps as they are when it is saved."""
    return {lang.toolchain for lang in languages.course_languages(_data(course)) if lang.toolchain}


def package_rows(course: Course) -> list[tuple[str, str]]:
    """Both declaration tables, without toolchains already shown in the language list."""
    shown = toolchains(course)
    return [(n, v) for n, v in course.workspace.effective_requires.items() if n not in shown]


def with_toolchains(course: Course, names: list[str], versions: list[str]
                    ) -> tuple[list[str], list[str], list[str]]:
    """The packages list as saved, with the language list's rows put back first (the form
    does not carry them); a typed row naming one of them is refused, as its version is set
    in the language list."""
    shown = toolchains(course)
    typed = [n.strip().lower() for n in names]
    problems = [f"{name} is set in the language list above, not here."
                for name in sorted(shown) if name in typed]
    kept = [(n, v) for n, v in course.workspace.requires.items() if n in shown]
    return ([n for n, _ in kept] + names, [v for _, v in kept] + versions, problems)


def save_language_versions(course: Course, versions: dict[str, str]) -> list[str]:
    """The language list's versions ({toolchain: version as typed}) into [requires], by the
    same rules as the packages list."""
    # Editing a toolchain cannot remove bounds in the packages-and-tools list.
    table = dict(course.workspace.effective_requires)
    for toolchain, version in versions.items():
        if toolchain in toolchains(course):
            table[toolchain] = version.strip()
    checked, problems = check_requires(list(table), list(table.values()), runner(course))
    return problems or save_requires(course, checked)


def add_language(course: Course, key: str) -> list[str]:
    """Add a supported language: its table with the lectures' flags (else the default), its
    compiler in [requires] and VS Code's settings; its own settings are then set below the
    list."""
    if key not in languages.SUPPORTED:
        return [_("%(key)r is not a language that can be added.") % {"key": key}]
    if key in ("java", "sql"):
        return save_language(course, key, True, "", "")
    view = language_view(course, key)
    return save_language(course, key, True, view.flags, view.headers)


def remove_language(course: Course, key: str) -> list[str]:
    if key not in languages.SUPPORTED:
        return [_("%(key)r is not a language that can be removed.") % {"key": key}]
    return save_language(course, key, False, "", "")


def _data(course: Course) -> dict:
    return toml_edit.read(course.workspace.root)
