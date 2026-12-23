"""Layer 1 of the hint command: known low-level mistakes, recognised without a model.

Each rule looks at the student's source or the first failures of their test run and names
the line and the cause. The rules come from mistakes seen while tutoring (docs/design/roadmap.md,
roadmap 3c). In review mode a hint names only the kind of error, as the tutoring rules do.

A C exercise has rules of its own (C_RULES): the compiler's first error, a missing #include
or prototype, a function that is not defined, a program that never finishes, and what the
sanitizers report (an index outside an array, memory used after free, a bad pointer,
integer overflow, ...), read from the run's output the way testkit_c words it.

A C++ exercise has C's rules reworded for C++ (CPP_RULES: new and delete for malloc and
free), read with patterns of their own (file names ending in .cpp, function names such as
`Trip::add(int)` in a sanitizer's stack), and what only C++ has: an exception nobody
caught, memory given back with the wrong form of delete, a member function that is declared
and never defined, and the header g++ says a name needs. Each pattern was written from
output measured with clang (macOS) and g++ 14 (the test image) on 2026-12-06.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Callable
from dataclasses import dataclass

from tutor import compiled
from tutor.validation import csource
from tutor.validation.api import find_violations

# Punctuation a Chinese input method types in place of the ASCII one Python needs.
FULL_WIDTH = {"，": ",", "：": ":", "（": "(", "）": ")", "“": '"', "”": '"', "‘": "'",
              "’": "'", "；": ";", "【": "[", "】": "]", "　": " "}


@dataclass(frozen=True)
class Hint:
    layer: str  # "rule", "mutant" or "none"
    key: str  # which rule or mutant, for the attempt log
    text: str


@dataclass(frozen=True)
class Rule:
    key: str
    learn: str  # may name the cause and the direction
    review: str  # the kind of error only
    found: Callable[[str, str], str | None]  # (source, pytest output) -> detail or None


def _full_width(source: str, _output: str) -> str | None:
    """Only the character Python stops at: in comments and strings full-width punctuation
    is fine, and a hint about it would hide the real mistake."""
    try:
        ast.parse(source)
    except SyntaxError as e:
        found = re.search(r"U\+([0-9A-F]{4,6})", e.msg)
        char = chr(int(found[1], 16)) if found else ""
        if char in FULL_WIDTH:
            return f"line {e.lineno}: {char!r} should be {FULL_WIDTH[char]!r}"
    return None


def _syntax(source: str, _output: str) -> str | None:
    try:
        ast.parse(source)
    except SyntaxError as e:
        return f"line {e.lineno}: {e.msg}"
    return None


def _in_output(pattern: str) -> Callable[[str, str], str | None]:
    regex = re.compile(pattern)

    def found(_source: str, output: str) -> str | None:
        match = regex.search(output)
        return match.group(0) if match else None
    return found


RULES = [
    Rule("full-width", "a full-width character where Python needs ASCII ({detail}); "
         "switch the input method to English for code", "a character Python cannot read",
         _full_width),
    Rule("syntax", "student.py does not parse ({detail})", "a syntax error", _syntax),
    Rule("python-version", "Spark's workers run another Python than the tests; set "
         "PYSPARK_PYTHON to this venv's python (docs/setup)", "an environment problem",
         _in_output(r"PYTHON_VERSION_MISMATCH")),
    Rule("todo-left", "a function still raises NotImplementedError: its TODO is not "
         "written yet", "an unfinished function", _in_output(r"NotImplementedError")),
    Rule("rdd-on-driver", "an RDD is used like a Python list on the driver ({detail}). An "
         "RDD is a plan the cluster runs: transform it, or bring results back with an "
         "action such as collect()", "an RDD used like a local collection",
         _in_output(r"'(?:Pipelined)?RDD' object is not (?:iterable|subscriptable)")),
    Rule("spark-context-left", "a SparkContext is still running from an earlier test, "
         "which crashed before sc.stop(); stop it in a finally block",
         "a Spark session left open", _in_output(r"Cannot run multiple SparkContexts")),
    Rule("tuple-output", "the output lines are Python tuples such as ('a', 1): format "
         "each record as the question shows before saving it", "output in the wrong format",
         _in_output(r"unexpected: \[\s*['\"]\(")),
    Rule("not-saved", "nothing was saved to outputPath itself: save the result there with "
         "one saveAsTextFile(outputPath)", "no output where the tests look",
         _in_output(r"no output was saved to outputPath")),
]


def first_rule(source: str, output: str, constraints: dict, mode: str,
               language: str = "python") -> Hint | None:
    """The first rule that applies, or None. A forbidden API comes after the source-level
    rules (the code must parse) and before the run's errors."""
    if language == "sql":
        # Surface hints about the learner's query, without copying the answer.
        from tutor.testkit_sql import hazards, violations
        if bad := hazards(source) or violations(source, constraints):
            return Hint("rule", "sql-shape", bad[0] if mode == "learn" else "Check SQL rules")
        for message, idea in (("no such column", "check column names and aliases"),
                              ("no such table", "compare table names with the schema"),
                              ("ambiguous column", "qualify the column with its table alias"),
                              ("syntax error", "check the clause order and punctuation"),
                              ("interrupted", "check join conditions or recursion limits"),
                              ("not authorized", "read only the given tables")):
            if message in output:
                return Hint("rule", "sql-error", message + (f": {idea}" if mode == "learn"
                                                            else ""))
        return None
    if language == "java":
        # Keep diagnostics tied to the learner's file, never a test or driver line.
        if error := re.search(r"student\.java:(\d+): error: ([^\n]+)", output):
            detail = f" on line {error[1]}: {error[2]}" if mode == "learn" else ""
            return Hint("rule", "javac", "Java compile error" + detail)
        if bad := csource.find_violations(source, {
                "forbidden_calls": constraints.get("forbidden_calls", [])}, "java"):
            return Hint("rule", "forbidden-api", "A forbidden Java call"
                        + (f": {bad[0]}" if mode == "learn" else ""))
        for name, idea in (("NullPointerException", "check which object has no value"),
                           ("IndexOutOfBoundsException", "check the first and last index"),
                           ("ArithmeticException", "check the operands")):
            if name in output:
                return Hint("rule", name, name + (f": {idea}" if mode == "learn" else ""))
        return None
    if compiled.get(language):  # C and C++: the compiler's and the sanitizers' rules
        return _first_c_rule(source, output, constraints, mode, language)
    for rule in RULES[:2]:
        if (detail := rule.found(source, output)):
            return _hint(rule, detail, mode)
    banned = {k: v for k, v in constraints.items() if k in ("forbidden_calls",
                                                             "forbidden_imports")}
    if banned and (violations := find_violations(source, banned)):
        text = (f"this exercise does not allow it: {violations[0]}" if mode == "learn"
                else "an API this exercise does not allow")
        return Hint("rule", "forbidden-api", text)
    for rule in RULES[2:]:
        if (detail := rule.found(source, output)):
            return _hint(rule, detail, mode)
    return None


def _hint(rule: Rule, detail: str, mode: str) -> Hint:
    text = rule.learn.format(detail=detail) if mode == "learn" else rule.review
    return Hint("rule", rule.key, text)



# --- C exercises (docs/design/execution.md, "C", step 4b) -----------------------------------------
# What the compiler and the sanitizers print, as testkit_c passes it into the test output.
# A place is "student.c:14" or "student.c:14:5", maybe with folders before the file name
# (gcc in the container may print them), which are left out of the hint.
_C_FILE = r"(?:[^\s:'\"`]*/)?([\w.-]+\.[ch])"
_C_ERROR = re.compile(_C_FILE + r":(\d+):\d+: (?:fatal )?error: ([^\n]+)")
# clang: "call to undeclared library function 'printf' ..." / "call to undeclared function
# 'helper'"; gcc: "implicit declaration of function 'printf'" (quotes may be curly).
_C_UNDECLARED = re.compile(_C_FILE + r":(\d+):\d+: (?:error|warning): (?:call to undeclared "
                           r"(library )?function|implicit declaration of function) "
                           r"[‘'](\w+)[’']")
# The header a compiler's note suggests: clang "include the header <stdio.h>", gcc
# "include '<stdio.h>'".
_C_HEADER_NOTE = re.compile(r"note: include (?:the header )?[‘']?<([\w./]+)>")
# The linker: gcc "undefined reference to `name'", macOS "_name", referenced from".
_C_UNDEFINED = re.compile(r"undefined reference to [`‘'](\w+)[’']|\"_(\w+)\", referenced from")
# One frame of a sanitizer's stack: "#2 0x00010413d3b8 in read_readings student.c:14".
_C_FRAME = re.compile(r"#\d+ 0x[0-9a-f]+ in (\w+) " + _C_FILE + r":(\d+)")
_C_UBSAN = re.compile(_C_FILE + r":(\d+):\d+: runtime error: ([^\n]+)")
# ASan's kind ("heap-buffer-overflow", "SEGV", "double-free"); LeakSanitizer's "detected".
_C_ASAN = re.compile(r"(?:ERROR|SUMMARY): (?:Address|Leak)Sanitizer:? (?:attempting )?([\w-]+)")
_STUDENT_FILES = ("student.c", "student.h")


def _c_place(output: str, cpp: bool = False) -> str:
    """Where a sanitizer's report points: the first frame in the student's own file, else
    the first in any C file (driver.c, given), e.g. "line 14 of student.c, in read_readings";
    "" when the report names none. `cpp`: a C++ run's output (_cpp_frames)."""
    frames = _cpp_frames(output) if cpp else [(m[1], m[2], m[3])
                                              for m in _C_FRAME.finditer(output)]
    if not frames:
        if found := (_CPP_UBSAN if cpp else _C_UBSAN).search(output):
            return f"line {found[2]} of {found[1]}"
        return ""
    own = _CPP_STUDENT_FILES if cpp else _STUDENT_FILES
    function, file, line = next((f for f in frames if f[1] in own), frames[0])
    return f"line {line} of {file}, in {function}"


def _c_full_width(source: str, _output: str) -> str | None:
    """A full-width character in the code itself, where the compiler stops; in a comment
    (the question is one) or a string it is fine."""
    code = _C_STRINGS.sub(lambda m: " " * len(m.group()), csource.without_comments(source))
    for number, line in enumerate(code.splitlines(), 1):
        for char in line:
            if char in FULL_WIDTH:
                return f"line {number}: {char!r} should be {FULL_WIDTH[char]!r}"
    return None


_C_STRINGS = re.compile(r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'')


def _c_undeclared(_source: str, output: str) -> str | None:
    found = _C_UNDECLARED.search(output)
    if not found:
        return None
    where, name = f"line {found[2]} of {found[1]}", found[4]
    header = _C_HEADER_NOTE.search(output, found.end())
    if found[3] or header:  # a library function: its header is missing
        include = f"#include <{header[1]}>" if header else "the header that declares it"
        return f"{where}: `{name}` is used without its header; add {include} at the top"
    return (f"{where}: `{name}` is called before the compiler has seen it; declare it (a "
            "prototype) above that line, or define it earlier in the file")


def _c_undefined(_source: str, output: str) -> str | None:
    if found := _C_UNDEFINED.search(output):
        return found[1] or found[2]
    return None


def _compile_error(error: re.Pattern) -> Callable[[str, str], str | None]:
    """A finder for the compiler's first error, by the language's pattern (_C_ERROR,
    _CPP_ERROR): its line, file and message."""
    def found(_source: str, output: str) -> str | None:
        if hit := error.search(output):
            # gcc quotes with ‘ ’ in a UTF-8 locale and with ' ' in the C locale (clang
            # always with ' '), so one mistake reads the same on every machine.
            message = hit[3].strip().replace("‘", "'").replace("’", "'")
            return f"line {hit[2]} of {hit[1]}: {message}"
        return None
    return found


_c_compile = _compile_error(_C_ERROR)


def _c_report(pattern: str, cpp: bool = False) -> Callable[[str, str], str | None]:
    """A finder for the sanitizer reports `pattern` matches (ASan's kind or UBSan's
    message); its detail is where the report points. `cpp`: read a C++ run's output."""
    regex = re.compile(pattern)
    ubsan = _CPP_UBSAN if cpp else _C_UBSAN

    def found(_source: str, output: str) -> str | None:
        kinds = [m[1] for m in _C_ASAN.finditer(output)] + [m[3] for m in
                                                             ubsan.finditer(output)]
        hit = next((kind for kind in kinds if regex.search(kind)), None)
        if hit is None:
            return None
        return _c_place(output, cpp) or "where the report points"
    return found


C_RULES = [
    Rule("full-width", "a full-width character where C needs ASCII ({detail}); switch the "
         "input method to English for code", "a character C cannot read", _c_full_width),
    Rule("c-undeclared", "{detail}", "a function used before it is declared", _c_undeclared),
    Rule("c-undefined", "`{detail}` is called but not defined anywhere: check its name and "
         "parameters against the question (and student.h, if there is one)",
         "a function that is not defined", _c_undefined),
    Rule("c-compile", "the code does not compile: {detail}. Fix the first error first: later "
         "ones often follow from it", "a compile error", _c_compile),
    # A forbidden function comes here (source rules first, then the run's errors).
    Rule("c-timeout", "the program did not finish: a loop whose condition never becomes "
         "false, or a read waiting for input the test does not give (is the end of the input "
         "handled?)", "a program that does not finish",
         _in_output(r"did not finish within")),
    Rule("c-bounds", "{detail}: an index outside an array (the sanitizer stopped it there). An "
         "array of n elements has indexes 0 to n - 1: check the loop's bounds against the "
         "array's size", "an index outside an array",
         _c_report(r"buffer-overflow|buffer-underflow|container-overflow|out of bounds")),
    Rule("c-use-after-free", "{detail}: memory is used after free() gave it back; use it "
         "first, free it last", "memory used after it was freed",
         _c_report(r"use-after-free|use-after-return|use-after-scope")),
    Rule("c-double-free", "{detail}: the same memory is freed twice (or memory malloc did "
         "not give is freed); free each block exactly once", "a wrong free()",
         _c_report(r"double-free|bad-free|free on address")),
    Rule("c-bad-pointer", "{detail}: a NULL or invalid pointer is followed. Check it points "
         "at memory before using it: was it set, and was malloc's result checked?",
         "a bad pointer", _c_report(r"SEGV|null pointer|misaligned address")),
    Rule("c-stack-overflow", "{detail}: the stack ran out, usually a recursion that never "
         "reaches its base case (or a very large local array)", "a stack overflow",
         _c_report(r"stack-overflow")),
    Rule("c-leak", "{detail}: memory from malloc is never freed; free it once you are done "
         "with it", "memory not freed", _c_report(r"^detected$")),
    Rule("c-overflow", "{detail}: an int result goes past the largest int; use a wider type "
         "(long long) or check before it overflows", "an integer overflow",
         _c_report(r"signed integer overflow")),
    Rule("c-division", "{detail}: a division by zero; check the divisor first (an empty "
         "input?)", "a division by zero", _c_report(r"division by zero")),
    Rule("c-shift", "{detail}: a shift by a negative amount or by the type's width or more",
         "a bad shift", _c_report(r"shift exponent|left shift of")),
    Rule("c-undefined-behaviour", "{detail}: undefined behaviour, which the sanitizer "
         "stopped; read its message in the test output", "undefined behaviour",
         _c_report(r".")),
    Rule("c-crash", "the program was killed by {detail}: a bad pointer or index is the usual "
         "cause in C", "a crash", _in_output(r"SIG(?:SEGV|BUS|ABRT|FPE)")),
]
_C_SOURCE_RULES = 4  # full-width and the compiler's errors come before a forbidden function


# --- C++ exercises (docs/design/execution.md, "Languages in the plan") ----------------------------
# Patterns of their own, not C's widened: gcc's sanitizer library is C++ too
# ("asan_malloc_linux.cpp:69" in a C run's stack), and C's patterns must go on passing it by.
_CPP_FOLDER = r"((?:[^\s:'\"`]*/)?)"
_CPP_NAME = r"([\w.-]+\.(?:cpp|h))"
_CPP_ERROR = re.compile(r"(?:[^\s:'\"`]*/)?" + _CPP_NAME
                        + r":(\d+):\d+: (?:fatal )?error: ([^\n]+)")
_CPP_UBSAN = re.compile(r"(?:[^\s:'\"`]*/)?" + _CPP_NAME + r":(\d+):\d+: runtime error: ([^\n]+)")
# One frame: "#1 0xaaaa in RecentReadings::add(int) /tmp/x/student.cpp:14". The function may
# hold spaces, colons and brackets (templates), so it is everything up to the file.
_CPP_FRAME = re.compile(r"#\d+ 0x[0-9a-f]+ in (.+?) " + _CPP_FOLDER + _CPP_NAME + r":(\d+)")
_CPP_STUDENT_FILES = ("student.cpp", "student.h")
# Where the standard library and the sanitizers' own code live, as a frame's folder shows it.
_CPP_LIBRARY = re.compile(r"^/usr/|libsanitizer|/c\+\+/|/include/")
# The header g++ names for a name used without it: "note: ‘std::cout’ is defined in header
# ‘<iostream>’; this is probably fixable by adding ‘#include <iostream>’". clang has no such note.
_CPP_HEADER_NOTE = re.compile(r"note: [‘'](.+?)[’'] is defined in header [‘']<([\w./]+)>[’']")
# The linker, with C++ names: gcc "undefined reference to `Trip::total() const'", macOS
# '"Trip::total() const", referenced from'.
_CPP_UNDEFINED = re.compile(r"undefined reference to [`‘']([^’'\n]+)[’']"
                            r'|"([^"\n]+)", referenced from')
# An exception nobody caught: libstdc++ (g++) "terminate called after throwing an instance of
# 'std::out_of_range'" then "  what():  <message>"; libc++ (clang) "terminating due to
# uncaught exception of type std::out_of_range: <message>". pytest puts "E " before each line.
_CPP_UNCAUGHT_GCC = re.compile(r"terminate called after throwing an instance of '([^'\n]+)'"
                               r"(?:\n[E ]*what\(\):[ \t]*([^\n]*))?")
_CPP_UNCAUGHT_CLANG = re.compile(r"terminating due to uncaught exception of type "
                                 r"([\w:<>, ]+?)(?:: ([^\n]*))?$", re.MULTILINE)
# GCC 15's libstdc++ enables index assertions on unoptimized builds. The assertion
# can stop vector::operator[] before ASan sees the access, without a student stack frame.
_CPP_VECTOR_ASSERT = (r"\bstl_vector\.h:\d+:[^\n]*\boperator\[\][^\n]*"
                      r"\bAssertion ['‘]__n < this->size\(\)['’] failed")


def _cpp_frames(output: str) -> list[tuple[str, str, str]]:
    """(function, file, line) of a C++ sanitizer report's frames in the exercise's own
    code: the standard library's and the sanitizers' frames are left out, so a report whose
    first frame is `operator delete` or `std::vector<int>::at` points at the code that
    called it."""
    return [(m[1], m[3], m[4]) for m in _CPP_FRAME.finditer(output)
            if not _CPP_LIBRARY.search(m[2])
            and (m[3] in _CPP_STUDENT_FILES or m[3].endswith(".cpp"))]


def _cpp_header(_source: str, output: str) -> str | None:
    """g++ says which header a name needs; the place is its first error's."""
    note = _CPP_HEADER_NOTE.search(output)
    error = _CPP_ERROR.search(output)
    if not note or not error:
        return None
    return (f"line {error[2]} of {error[1]}: `{note[1]}` is used without its header; add "
            f"#include <{note[2]}> at the top")


def _cpp_undefined(_source: str, output: str) -> str | None:
    if found := _CPP_UNDEFINED.search(output):
        return found[1] or found[2]
    return None


def _cpp_uncaught(_source: str, output: str) -> str | None:
    """The exception's type and its message, e.g. "std::invalid_argument (bad n)"."""
    found = _CPP_UNCAUGHT_GCC.search(output) or _CPP_UNCAUGHT_CLANG.search(output)
    if not found:
        return None
    message = (found[2] or "").strip()
    return found[1].strip() + (f" ({message})" if message else "")


# C's rules in C++'s words, in C's order, with C's keys where the mistake is the same (the
# attempt log counts mistakes by key), and C++'s own between them.
CPP_RULES = [
    Rule("full-width", "a full-width character where C++ needs ASCII ({detail}); switch the "
         "input method to English for code", "a character C++ cannot read", _c_full_width),
    Rule("cpp-header", "{detail}", "a name used without its header", _cpp_header),
    Rule("c-undefined", "`{detail}` is declared and called but not defined anywhere: define "
         "it in student.cpp with the same name, parameters and `const` as in student.h, and "
         "the class's name in front of a member function (`Trip::add`)",
         "a function that is not defined", _cpp_undefined),
    Rule("c-compile", "the code does not compile: {detail}. Fix the first error first: later "
         "ones often follow from it", "a compile error", _compile_error(_CPP_ERROR)),
    # A forbidden function comes here (source rules first, then the run's errors).
    Rule("c-timeout", "the program did not finish: a loop whose condition never becomes "
         "false, or a read waiting for input the test does not give (is the end of the input "
         "handled?)", "a program that does not finish",
         _in_output(r"did not finish within")),
    # Before the crash rule below: an uncaught exception ends the program by SIGABRT.
    Rule("cpp-uncaught", "an exception nobody caught ended the program: {detail}. Find what "
         "threw it: a `throw` of your own that the question does not ask for, or a call that "
         "throws on a bad value (`.at()` with a position outside the container throws "
         "std::out_of_range)", "an exception that is not caught", _cpp_uncaught),
    Rule("c-bounds", "the C++ standard library stopped an out-of-range vector subscript. "
         "A vector of n elements has positions 0 to n - 1: check the index against its size",
         "an index outside an array or a vector", _in_output(_CPP_VECTOR_ASSERT)),
    Rule("c-bounds", "{detail}: an index outside an array or a vector (the sanitizer stopped "
         "it there). A container of n elements has positions 0 to n - 1: check the loop's "
         "bounds against its size", "an index outside an array or a vector",
         _c_report(r"buffer-overflow|buffer-underflow|container-overflow|out of bounds", True)),
    Rule("c-use-after-free", "{detail}: memory is used after delete gave it back (or "
         "through a reference or iterator to something that is gone); use it first, delete "
         "it last", "memory used after it was given back",
         _c_report(r"use-after-free|use-after-return|use-after-scope", True)),
    Rule("cpp-wrong-delete", "{detail}: memory from new[] is given back with delete, or "
         "memory from new with delete[]; an array made with new[] needs delete[]",
         "the wrong form of delete", _c_report(r"alloc-dealloc-mismatch", True)),
    Rule("c-double-free", "{detail}: the same memory is deleted twice (two objects that "
         "own one array, after a copy?), or memory new did not give is deleted; delete each "
         "block exactly once", "a wrong delete",
         _c_report(r"double-free|bad-free|free on address", True)),
    Rule("c-bad-pointer", "{detail}: a null or invalid pointer is followed. Check it points "
         "at an object before using it: was it set, or is it still nullptr?",
         "a bad pointer", _c_report(r"SEGV|null pointer|misaligned address", True)),
    Rule("c-stack-overflow", "{detail}: the stack ran out, usually a recursion that never "
         "reaches its base case (or a very large local array)", "a stack overflow",
         _c_report(r"stack-overflow", True)),
    Rule("c-leak", "{detail}: memory from new is never deleted; delete it once you are done "
         "with it (in the destructor, when a class owns it)", "memory not given back",
         _c_report(r"^detected$", True)),
    Rule("c-overflow", "{detail}: an int result goes past the largest int; use a wider type "
         "(long long) or check before it overflows", "an integer overflow",
         _c_report(r"signed integer overflow", True)),
    Rule("c-division", "{detail}: a division by zero; check the divisor first (an empty "
         "input?)", "a division by zero", _c_report(r"division by zero", True)),
    Rule("c-shift", "{detail}: a shift by a negative amount or by the type's width or more",
         "a bad shift", _c_report(r"shift exponent|left shift of", True)),
    Rule("c-undefined-behaviour", "{detail}: undefined behaviour, which the sanitizer "
         "stopped; read its message in the test output", "undefined behaviour",
         _c_report(r".", True)),
    Rule("c-crash", "the program was killed by {detail}: a bad pointer or index is the usual "
         "cause", "a crash", _in_output(r"SIG(?:SEGV|BUS|ABRT|FPE)")),
]
_CPP_SOURCE_RULES = 4  # as C's: the compiler's and the linker's errors come first


def _first_c_rule(source: str, output: str, constraints: dict, mode: str,
                  language: str = "c") -> Hint | None:
    """The first of the language's rules that applies ("c": C_RULES, "cpp": CPP_RULES), a
    forbidden function between the source rules and the run's errors."""
    rules, source_rules = ((CPP_RULES, _CPP_SOURCE_RULES) if language == "cpp"
                           else (C_RULES, _C_SOURCE_RULES))
    for rule in rules[:source_rules]:
        if (detail := rule.found(source, output)):
            return _hint(rule, detail, mode)
    banned = constraints.get("forbidden_calls") or []
    if banned and (violations := csource.find_violations(source, {"forbidden_calls": banned},
                                                         language)):
        text = (f"this exercise does not allow it: {violations[0]}" if mode == "learn"
                else "a function this exercise does not allow")
        return Hint("rule", "forbidden-api", text)
    for rule in rules[source_rules:]:
        if (detail := rule.found(source, output)):
            return _hint(rule, detail, mode)
    return None
