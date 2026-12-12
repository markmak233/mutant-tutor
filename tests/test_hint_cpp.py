"""Hints for C++ exercises (docs/design/execution.md, "Languages in the plan", step 4).

Layer 1 has C's rules in C++'s words and C++'s own (an exception nobody caught, the wrong
form of delete, a member function never defined, the header g++ names), read from what the
compiler, the standard library and the sanitizers print: real runs on this machine's `c++`
where a test needs one, and text measured with g++ 14 in the test image (2026-12-06) for
what only g++ and Linux print. Layer 2 reads a C++ mutant's comment; layer 3 names
student.cpp to the model. tests/test_cpp_real.py runs the command with g++ in a container.
"""

import shutil
import tempfile
from pathlib import Path

import pytest

from tutor import compiled
from tutor.execution import run_pytest
from tutor.hint import llm_hint, mutants
from tutor.hint.__main__ import hint_for
from tutor.hint.rules import first_rule
from tutor.testkit_c import host_problem
from tutor.validation.exercise import load_exercise

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
PROGRAM, CLASS = "station-rain-summary-cpp", "station-recent-readings-cpp"
needs_cxx = pytest.mark.skipif(host_problem(language=compiled.CPP) is not None,
                               reason=str(host_problem(language=compiled.CPP)))


def copy_example(tmp_path: Path, name: str) -> Path:
    """A copy, so the mutant signatures the hint command caches stay out of the repo."""
    root = tmp_path / name
    shutil.copytree(EXAMPLES / name, root, ignore=shutil.ignore_patterns("validation.json"))
    return root


def run_as_student(source: str, example: str = PROGRAM) -> str:
    """The test output of an example with `source` as student.cpp."""
    root = EXAMPLES / example
    ex = load_exercise(root / "exercise", root / "solution")
    student = Path(tempfile.mkdtemp()) / "student.cpp"
    student.write_text(source, encoding="utf-8")
    return run_pytest(ex.run_files(student), 60, {}).output


def rule(source: str, output: str, mode: str = "learn", constraints: dict | None = None):
    return first_rule(source, output, constraints or {}, mode, "cpp")


def line_of(source: str, text: str) -> int:
    """The line of `source` that holds `text`, so no test counts lines by hand."""
    return next(n for n, line in enumerate(source.splitlines(), 1) if text in line)


# --- layer 1, on real runs ----------------------------------------------------------------

MAIN = ("#include <iostream>\n#include <stdexcept>\n#include <vector>\n"
        "int main() {{\n{body}\n    return 0;\n}}\n")


@needs_cxx
@pytest.mark.parametrize("body, key, says", [
    ("    std::cout << 1 << \"\\n\"", "c-compile", "of student.cpp: expected ';'"),
    # An exception nobody caught: the library's own, and one the code throws.
    ("    std::vector<int> v(2);\n    return v.at(5);", "cpp-uncaught",
     "an exception nobody caught ended the program: std::out_of_range"),
    ("    throw std::invalid_argument(\"bad n\");", "cpp-uncaught",
     "std::invalid_argument (bad n)"),
    ("    int* p = new int[3];\n    p[3] = 7;\n    delete[] p;", "c-bounds",
     "of student.cpp, in main: an index outside an array or a vector"),
    ("    int* p = new int(4);\n    delete p;\n    std::cout << *p << \"\\n\";",
     "c-use-after-free", "memory is used after delete gave it back"),
    ("    int* p = nullptr;\n    std::cout << *p << \"\\n\";", "c-bad-pointer",
     "is it still nullptr?"),
])
def test_a_cpp_mistake_gets_its_rule_with_the_line(body, key, says):
    source = MAIN.format(body=body)
    hint = rule(source, run_as_student(source))

    assert hint is not None and hint.key == key, hint
    assert says in hint.text
    if key in ("c-bounds", "c-use-after-free", "c-bad-pointer"):
        fault = body.splitlines()[-1] if key != "c-bounds" else "p[3] = 7;"
        assert f"line {line_of(source, fault.strip())} of student.cpp" in hint.text


@needs_cxx
def test_a_member_function_never_defined_is_named_with_its_class():
    """The linker's error, which has no line: the name as the class declares it."""
    reference = (EXAMPLES / CLASS / "solution" / "reference.cpp").read_text(encoding="utf-8")
    start = reference.index("int RecentReadings::size() const {")
    source = reference[:start] + reference[reference.index("int RecentReadings::at("):]
    hint = rule(source, run_as_student(source, CLASS))

    assert hint.key == "c-undefined"
    assert hint.text.startswith("`RecentReadings::size() const` is declared and called but "
                                "not defined anywhere")


@needs_cxx
def test_a_vector_read_past_its_end_names_the_students_line_when_available():
    """Prefer the student's ASan frame; a libstdc++ assertion has no such frame."""
    source = MAIN.format(body="    std::vector<int> v(3);\n    int s = 0;\n"
                              "    for (std::size_t i = 0; i <= v.size(); i++) s += v[i];\n"
                              "    std::cout << s << \"\\n\";")
    output = run_as_student(source)
    hint = rule(source, output)

    assert hint.key == "c-bounds"
    if "AddressSanitizer: heap-buffer-overflow" in output:
        assert hint.text.startswith(f"line {line_of(source, 's += v[i]')} of student.cpp, in main")
    else:
        assert "the C++ standard library stopped an out-of-range vector subscript" in hint.text


# --- layer 1, on what g++ and Linux print (measured in the test image) ----------------------

# Each is pytest's output as measured, a line per entry; long lines are split in the
# source only (adjacent literals), not in the text.
GCC_UNCAUGHT = "\n".join([
    'E       AssertionError: the program was killed by SIGABRT (abort: an assert fail'
    'ed, or the C library found a fault); it printed to stderr:',
    "E       terminate called after throwing an instance of 'std::out_of_range'",
    'E         what():  vector::_M_range_check: __n (which is 5) >= this->size() (whi'
    'ch is 2)',
]) + "\n"
GCC_MISMATCH = "\n".join([
    'E       AssertionError: the sanitizer stopped the program (a memory error or und'
    'efined behaviour):',
    'E       ERROR: AddressSanitizer: alloc-dealloc-mismatch (operator new [] vs oper'
    'ator delete) on 0x502000000010',
    'E           #0 0xffffb800bcd4 in operator delete(void*, unsigned long) ../../../'
    '../src/libsanitizer/asan/asan_new_delete.cpp:164',
    'E           #1 0xaaaae27e149c in RecentReadings::~RecentReadings() /tmp/tmpoo95_'
    'cla/student.cpp:12',
    'E           #2 0xaaaae27e15a0 in main /tmp/tmpoo95_cla/driver.cpp:44',
    'E           #0 0xffffb800b090 in operator new[](unsigned long) ../../../../src/l'
    'ibsanitizer/asan/asan_new_delete.cpp:98',
    'E           #1 0xaaaae27e12b4 in RecentReadings::RecentReadings(int) /tmp/tmpoo9'
    '5_cla/student.cpp:8',
    'E       SUMMARY: AddressSanitizer: alloc-dealloc-mismatch ../../../../src/libsan'
    'itizer/asan/asan_new_delete.cpp:164 in operator delete(void*, unsigned long)',
]) + "\n"
GCC_HEADER = "\n".join([
    'E   tutor.testkit_c.CompileError: student.cpp did not compile:',
    'E   student.cpp:1:19: error: ‘cout’ is not a member of ‘std’',
    'E   student.cpp:1:1: note: ‘std::cout’ is defined in header ‘<iostream>’; this i'
    's probably fixable by adding ‘#include <iostream>’',
]) + "\n"
GCC_LINKER = "\n".join([
    'E   tutor.testkit_c.CompileError: student.cpp driver.cpp did not compile:',
    'E   /tmp/tmp6yceuldf/driver.cpp:2:(.text+0x90): undefined reference to `T::size('
    ") const'",
    'E   collect2: error: ld returned 1 exit status',
]) + "\n"
GCC_VECTOR = "\n".join([
    'E       ERROR: AddressSanitizer: heap-buffer-overflow on address 0x50200000001c '
    'at pc 0xaaaabdae44f0',
    'E           #0 0xaaaabdae5d88 in std::__new_allocator<int>::allocate(unsigned lo'
    'ng, void const*) /usr/include/c++/14/bits/new_allocator.h:151',
    'E           #1 0xaaaabdae44ec in gaps(std::vector<int, std::allocator<int> > con'
    'st&) /tmp/tmpqhhrd6y4/student.cpp:9',
    'E       SUMMARY: AddressSanitizer: heap-buffer-overflow /tmp/tmpqhhrd6y4/student'
    '.cpp:9 in gaps',
]) + "\n"
# GCC 15 in Linux CI stopped at the library assertion before the sanitizer could print
# a stack trace. Keep the shape of that diagnostic, independent of the host compiler.
GCC_VECTOR_ASSERT = (
    "E   AssertionError: the program was killed by SIGABRT; it printed to stderr:\n"
    "/usr/include/c++/15/bits/stl_vector.h:1263: std::vector<_Tp, _Alloc>::reference "
    "std::vector<_Tp, _Alloc>::operator[](size_type) [with _Tp = int; "
    "_Alloc = std::allocator<int>; reference = int&; size_type = long unsigned int]: "
    "Assertion '__n < this->size()' failed.\n"
)


@pytest.mark.parametrize("output, key, says", [
    (GCC_UNCAUGHT, "cpp-uncaught",
     "std::out_of_range (vector::_M_range_check: __n (which is 5) >= this->size() (which is 2))"),
    # The first frame is the sanitizer's own operator delete: the place is the destructor's.
    (GCC_MISMATCH, "cpp-wrong-delete",
     "line 12 of student.cpp, in RecentReadings::~RecentReadings(): memory from new[] is "
     "given back with delete"),
    (GCC_HEADER, "cpp-header",
     "line 1 of student.cpp: `std::cout` is used without its header; add #include <iostream>"),
    (GCC_LINKER, "c-undefined", "`T::size() const` is declared and called but not defined"),
    (GCC_VECTOR, "c-bounds",
     "line 9 of student.cpp, in gaps(std::vector<int, std::allocator<int> > const&)"),
    (GCC_VECTOR_ASSERT, "c-bounds", "an out-of-range vector subscript"),
])
def test_what_gpp_and_linux_print_is_read(output, key, says):
    hint = rule("", output)
    assert hint.key == key and says in hint.text, hint


def test_review_mode_names_only_the_kind_of_error():
    assert rule("", GCC_UNCAUGHT, "review").text == "an exception that is not caught"
    assert rule("", GCC_MISMATCH, "review").text == "the wrong form of delete"
    assert rule("", GCC_VECTOR_ASSERT, "review").text == "an index outside an array or a vector"


def test_a_forbidden_function_is_named_by_its_own_name_after_the_compilers_errors():
    source = ("#include <numeric>\n#include <vector>\n"
              "int total(const std::vector<int>& v) {\n"
              "    return std::accumulate(v.begin(), v.end(), 0);\n}\n")
    banned = {"forbidden_calls": ["accumulate"]}

    hint = rule(source, "E   AssertionError: assert 1 == 2", constraints=banned)
    assert hint.key == "forbidden-api" and "line 4: uses accumulate" in hint.text
    # A compile error comes first: the code must compile before its calls matter.
    assert rule(source, GCC_HEADER, constraints=banned).key == "cpp-header"
    assert rule(source, "E   AssertionError: assert 1 == 2") is None


def test_cs_rules_still_pass_by_the_sanitizers_own_cpp_files():
    """gcc's sanitizer library is C++: in a C run its frames name .cpp files, which C's
    patterns do not take for the exercise's code."""
    output = ("E   ERROR: AddressSanitizer: heap-buffer-overflow on address 0x1\n"
              "E       #0 0xffff in memcpy ../../../../src/libsanitizer/asan/"
              "asan_interceptors.cpp:22\n"
              "E       #1 0xaaaa in main /tmp/tutor-run-x/driver.c:9\n")
    hint = first_rule("", output, {}, "learn", "c")
    assert hint.key == "c-bounds" and hint.text.startswith("line 9 of driver.c, in main")


# --- layer 2 and the whole command ----------------------------------------------------------


def test_a_cpp_mutants_bug_is_read_from_either_kind_of_comment(tmp_path):
    for name, text in (("m01.cpp", "// Mutant: integer division, so the mean loses its "
                                   "fraction.\n"),
                       ("m02.cpp", "/* Mutant: integer division,\n   so the mean loses its "
                                   "fraction. */\n")):
        (tmp_path / name).write_text(text + "#include <iostream>\n", encoding="utf-8")
        assert mutants.bug_of(tmp_path / name) == ("integer division",
                                                   "the mean loses its fraction")
    # A C mutant's comment is /* */ only, as it was.
    (tmp_path / "m03.c").write_text("// Mutant: x, so y.\nint main(void) { return 0; }\n",
                                    encoding="utf-8")
    assert mutants.bug_of(tmp_path / "m03.c") == ("", "")


def test_two_runs_of_one_cpp_mistake_have_one_signature():
    """What differs between runs (process id, temp folder, addresses) is taken out."""
    first = ("_ test_x _\nE   ==101==ERROR: AddressSanitizer: heap-buffer-overflow on 0x10\n"
             "E   #0 0x10 in RecentReadings::add(int) /tmp/tutor-run-a/student.cpp:19\n")
    second = ("_ test_x _\nE   ==202==ERROR: AddressSanitizer: heap-buffer-overflow on 0x20\n"
              "E   #0 0x20 in RecentReadings::add(int) /tmp/tutor-run-b/student.cpp:19\n")

    assert mutants.signature(first) == mutants.signature(second)


@needs_cxx
def test_the_hint_command_on_a_cpp_exercise(tmp_path):
    """Each mutant of the class example given as the student's file: a logic mistake matches
    its mutant (layer 2, the bug from its // comment); the write past the array's end gets
    its rule (layer 1); the reference passes."""
    root = copy_example(tmp_path, CLASS)
    exercise, solution = root / "exercise", root / "solution"
    found = {}
    for mutant in sorted((solution / "mutants").glob("*.cpp")):
        shutil.copy(mutant, exercise / "student.cpp")
        found[mutant.stem] = hint_for(exercise, say=lambda text: None)
    shutil.copy(solution / "reference.cpp", exercise / "student.cpp")

    assert found["m01_one_past_the_end"].key == "c-bounds"
    assert "of student.cpp, in RecentReadings::add(int)" in found["m01_one_past_the_end"].text
    for name in ("m02_drops_the_newest", "m03_at_checks_the_capacity", "m04_integer_division"):
        assert (found[name].layer, found[name].key) == ("mutant", name)
    bug, _ = mutants.bug_of(solution / "mutants" / "m04_integer_division.cpp")
    assert found["m04_integer_division"].text.startswith(
        f"your tests fail exactly as a known mistake: {bug}")
    assert hint_for(exercise, say=lambda text: None) is None


# --- layer 3 --------------------------------------------------------------------------------


def test_the_model_is_told_the_question_is_student_cpps_opening_comment():
    cpp = llm_hint.user_prompt("int f();", "", {}, "E   x", "cpp")
    assert cpp.startswith("## student.cpp (the question is its opening comment; the rest is "
                          "the student's code)\n\nint f();")


def test_the_leak_check_reads_cpp_comments_as_comments():
    reference = ("/* # The question\n   double RecentReadings::average() const */\n"
                 "    for (int i = 0; i < size_; i++) {  // every reading in use\n"
                 "        total += values_[i];\n")
    copies_code = "Write `for (int i = 0; i < size_; i++) { total += values_[i];` here."
    quotes_comment = "The question gives `double RecentReadings::average() const`."

    assert llm_hint.leak(copies_code, reference, "", 0, "cpp")
    assert llm_hint.leak(quotes_comment, reference, "", 0, "cpp") is None
