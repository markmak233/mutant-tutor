"""Validation of C++ exercises (metadata "language": "cpp") on this machine's compiler.

The same rules as for C (tests/test_validation_c.py), asked through the language's record
(tutor.compiled): what is checked here is that each of them reads .cpp files, C++'s headers
and C++'s flags. The exercise is a small one written into a temporary folder: a class whose
member functions the student writes, declared in a given student.h and called by a given
driver.cpp. As in the C tests, `checks.image_for` is patched so rule `safe` sees a container
while the runs go to this machine. The runs need `c++`. The repository's two C++ examples
are validated here too; `pytest -m docker` validates them where they count, in a container.
"""

import json
import shutil
from pathlib import Path

import pytest

from tutor import compiled
from tutor.schema import CMetadata, CppMetadata, language_of, metadata_model, problems
from tutor.testkit_c import C_FLAGS_ENV, host_problem
from tutor.validation import checks, load_exercise, validate
from tutor.validation.__main__ import format_report
from tutor.validation.checks import (
    Status,
    check_api_constraints,
    check_distribution,
    check_example,
    check_main,
    check_mutants_killed,
    check_reference_passes,
    check_safety,
    check_skeleton_fails,
)

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
# A whole program on standard input; a class's member functions with a given driver.cpp.
CPP_EXAMPLES = {"station-rain-summary-cpp": "3/3 killed",
                "station-recent-readings-cpp": "4/4 killed"}
needs_cxx = pytest.mark.skipif(host_problem(language=compiled.CPP) is not None,
                               reason=str(host_problem(language=compiled.CPP)))

METADATA = {
    "id": "trip-total-cpp", "title": "A trip's total and average", "topic": "cpp/classes",
    "type": "implementation", "difficulty": "easy", "language": "cpp", "framework": "cpp",
    "interface": "function", "entry_point": ["add", "average"],
    "constraints": {"required_definitions": ["add", "total", "average"],
                    "forbidden_calls": ["accumulate"]},
    "source": "synthetic",
}
HEADER = """\
#ifndef STUDENT_H
#define STUDENT_H

class Trip {
public:
    void add(int km);
    int total() const;
    double average() const;

private:
    int total_ = 0;
    int count_ = 0;
};

#endif
"""
DRIVER = """\
#include <iostream>
#include "student.h"

int main() {
    Trip trip;
    int km;
    while (std::cin >> km) {
        trip.add(km);
    }
    std::cout << trip.total() << "\\n" << trip.average() << "\\n";
    return 0;
}
"""
REFERENCE = """\
#include "student.h"

void Trip::add(int km) {
    total_ += km;
    count_++;
}

int Trip::total() const {
    return total_;
}

double Trip::average() const {
    if (count_ == 0) {
        return 0.0;
    }
    return static_cast<double>(total_) / count_;
}
"""
# Compiles, and gives wrong results: what a skeleton must do.
SKELETON = """\
#include "student.h"

void Trip::add(int km) {
    (void)km;  /* TODO */
}

int Trip::total() const {
    return 0;  /* TODO */
}

double Trip::average() const {
    return 0.0;  /* TODO */
}
"""
# The classic one: the division is done on integers.
MUTANT = REFERENCE.replace("static_cast<double>(total_) / count_", "total_ / count_")
TESTS = """\
from tutor.testkit_c import build

program = build("student.cpp", "driver.cpp")


def test_example_from_question():
    assert program.run(stdin="12 7 6\\n").lines() == ["25", "8.33333"]


def test_no_trips():
    assert program.run(stdin="").lines() == ["0", "0"]
"""


@pytest.fixture
def in_container(monkeypatch):
    """Rule `safe` sees a container; the runs still happen here."""
    monkeypatch.setattr(checks, "image_for", lambda sources: "tutor-run-test:pretend")


def make_exercise(tmp_path: Path, workspace: str | None = None, **changed: str):
    """The exercise above under tmp_path, with `changed` files' contents replaced (by path
    below the exercise's root), and a workspace.toml beside it when given."""
    files = {
        "exercise/student.h": HEADER, "exercise/driver.cpp": DRIVER,
        "exercise/student.cpp": SKELETON, "exercise/test_student.py": TESTS,
        "solution/metadata.json": json.dumps(METADATA), "solution/reference.cpp": REFERENCE,
        "solution/skeleton.cpp": SKELETON, "solution/mutants/m01_integer_division.cpp": MUTANT,
    }
    root = tmp_path / "trip-total-cpp"
    for name, text in {**files, **changed}.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    if workspace is not None:
        (tmp_path / "workspace.toml").write_text(workspace, encoding="utf-8")
    return root, load_exercise(root / "exercise", root / "solution")


# --- format and files -------------------------------------------------------------------


def test_a_cpp_metadata_is_checked_against_its_own_model():
    assert metadata_model(METADATA) is CppMetadata and language_of(METADATA) == "cpp"
    assert problems(CppMetadata, METADATA) == []
    # Each compiled language names itself twice; a C++ exercise is no C one.
    assert any("framework" in p for p in problems(CppMetadata, {**METADATA, "framework": "c"}))
    as_c = {**METADATA, "language": "c"}
    assert metadata_model(as_c) is CMetadata and any("framework" in p
                                                     for p in problems(CMetadata, as_c))


def test_a_cpp_exercise_loads_its_cpp_files_and_runs_them_as_student_cpp(tmp_path):
    _, ex = make_exercise(tmp_path)

    assert (ex.language, ex.student_file, ex.compiled) == ("cpp", "student.cpp", compiled.CPP)
    assert ex.reference.name == "reference.cpp" and ex.skeleton.name == "skeleton.cpp"
    assert [m.name for m in ex.mutants] == ["m01_integer_division.cpp"]
    files = ex.run_files(ex.reference)
    assert files["student.cpp"] == ex.reference
    assert {"driver.cpp", "student.h", "test_student.py"} <= set(files)
    assert not ex.heavy


def test_every_run_gets_the_courses_cpp_flags(tmp_path):
    _, ex = make_exercise(tmp_path / "plain")
    assert ex.run_env == {C_FLAGS_ENV: '["-std=c++17", "-Wall"]'}

    # C's table is another language's: it does not reach a C++ exercise.
    _, ex = make_exercise(tmp_path / "course", 'course = "x"\n[languages.c]\nflags = '
                          '["-std=c99"]\n[languages.cpp]\nflags = ["-Wall", "-std=c++20"]\n')
    assert ex.run_env == {C_FLAGS_ENV: '["-Wall", "-std=c++20"]'}


# --- the rules that only read -------------------------------------------------------------


def test_cpp_is_refused_unless_the_course_runs_its_tests_in_a_container(tmp_path):
    _, ex = make_exercise(tmp_path)
    report = validate(ex)

    safe = report.result("safe")
    assert safe.status is Status.FAIL
    assert safe.detail.startswith('C++ code runs only in a container: set [isolation] runner')
    assert all(r.status is Status.SKIPPED for r in report.results if r.rule not in ("0", "safe"))


def test_safe_reads_every_cpp_file_a_run_compiles_as_cpp(tmp_path, in_container):
    _, ex = make_exercise(tmp_path / "clean")
    # test_student.py; driver.cpp and student.h; the reference, skeleton and mutant.
    assert check_safety(ex).detail == "6 files checked"

    _, ex = make_exercise(tmp_path / "bad", **{
        "exercise/driver.cpp": "#include <thread>\n" + DRIVER,
        "solution/reference.cpp": REFERENCE + 'const char* note = R"(a "raw" one)";\n',
        "solution/mutants/m01_integer_division.cpp":
            MUTANT + '#include <cstdlib>\nint run() { return std::system("ls"); }\n'})
    detail = check_safety(ex).detail
    assert ("driver.cpp line 1: #include <thread> is not allowed (allowed: the C++ standard "
            "headers") in detail
    added = len(REFERENCE.splitlines()) + 1  # the line appended to the reference
    assert f"solution/reference.cpp line {added}: a raw string literal" in detail
    # The mutant is as long as the reference; its include is appended first.
    assert f"mutants/m01_integer_division.cpp line {added + 1}: system is not allowed" in detail
    # <iostream>, which a C exercise could not include, raised nothing.
    assert "iostream" not in detail


def test_a_course_may_allow_more_cpp_headers(tmp_path, in_container):
    _, ex = make_exercise(tmp_path, 'course = "x"\n[safety]\nallow_headers = ["thread"]\n',
                          **{"exercise/driver.cpp": "#include <thread>\n" + DRIVER})

    assert check_safety(ex).status is Status.OK


def test_main_and_api_read_cpp(tmp_path):
    _, ex = make_exercise(tmp_path / "function")
    main = check_main(ex, 30)
    assert (main.status, main.detail) == (Status.NOT_APPLICABLE,
                                          "a function exercise: driver.cpp holds main")
    # Member functions are found by their own names, `const` after the parameters or not.
    assert check_api_constraints(ex).status is Status.OK

    whole = {**METADATA, "interface": "file", "entry_point": ["main"], "constraints": {}}
    _, ex = make_exercise(tmp_path / "program", **{
        "solution/metadata.json": json.dumps(whole),
        "solution/skeleton.cpp": "#include <iostream>\nint main() { return 0; }\n"})
    assert check_main(ex, 30).detail == "reference.cpp define no main: a whole program needs one"

    _, ex = make_exercise(tmp_path / "broken", **{
        "solution/reference.cpp": REFERENCE.replace(
            "int Trip::total() const {\n    return total_;",
            "int Trip::total() const {\n    return std::accumulate(&total_, &total_ + 1, 0);")
        .replace("double Trip::average() const {", "double Trip::mean() const {")})
    assert check_api_constraints(ex).detail == (
        "reference breaks its own constraints: line 9: uses accumulate; does not define average")


# --- the rules that compile and run -------------------------------------------------------


@needs_cxx
def test_a_cpp_exercise_goes_through_rules_1_to_3_and_5(tmp_path, in_container):
    _, ex = make_exercise(tmp_path)

    assert check_reference_passes(ex, 60).status is Status.OK
    skeleton = check_skeleton_fails(ex, 60)
    assert skeleton.status is Status.OK, skeleton.detail
    assert check_mutants_killed(ex, 60).detail.startswith("1/1 killed")
    distribution = check_distribution(ex, 60)
    assert (distribution.status, distribution.detail) == (Status.NOT_APPLICABLE,
                                                          "C++: nothing is distributed")


@needs_cxx
def test_a_cpp_reference_must_compile_without_a_warning(tmp_path, in_container):
    warned = REFERENCE.replace("    total_ += km;", "    int unused = 0;\n    total_ += km;")
    _, ex = make_exercise(tmp_path, **{"solution/reference.cpp": warned,
                                       "solution/skeleton.cpp": warned})

    reference = check_reference_passes(ex, 60)
    assert reference.status is Status.FAIL
    assert "warnings count as errors" in reference.excerpt and "unused" in reference.excerpt
    # Given as a candidate (an owner's own solution in the held-out check), it compiles.
    assert check_reference_passes(ex, 60, candidate=ex.skeleton).status is Status.OK


@needs_cxx
def test_cpp_that_does_not_compile_is_an_error_not_a_failure(tmp_path, in_container):
    _, ex = make_exercise(tmp_path, **{
        "solution/skeleton.cpp": '#include "student.h"\nvoid Trip::add(int km) { return 0 }\n',
        "solution/mutants/m02_typo.cpp": "void Trip::add( {\n"})

    skeleton = check_skeleton_fails(ex, 60)
    assert skeleton.status is Status.FAIL
    assert skeleton.detail.startswith("skeleton errors before any test runs (does it compile?)")
    assert check_mutants_killed(ex, 60).detail == (
        "1/2 killed; cannot run (not a useful mutant): m02_typo")


# --- the repository's examples ------------------------------------------------------------


@needs_cxx
@pytest.mark.parametrize("name", CPP_EXAMPLES)
def test_the_cpp_examples_are_valid(name, in_container):
    report = validate(load_exercise(EXAMPLES / name / "exercise", EXAMPLES / name / "solution"))

    assert report.valid, format_report(report)
    assert report.result("3").detail == CPP_EXAMPLES[name]
    assert report.result("4").status is Status.OK


# --- rule ex: the question's Example against the reference -----------------------------------


@needs_cxx
def test_the_examples_example_is_what_its_reference_prints(in_container):
    """The whole program's Example is run and agrees; the class exercise's Example is a
    list of calls, which the rule leaves alone."""
    whole, calls = (load_exercise(EXAMPLES / name / "exercise", EXAMPLES / name / "solution")
                    for name in CPP_EXAMPLES)

    ran = check_example(whole, 60)
    assert ran.status is Status.OK, ran.detail
    assert ran.detail == "the reference prints the Example's 2 line(s) for its input"
    left = check_example(calls, 60)
    assert left.status is Status.NOT_APPLICABLE
    assert "a function exercise" in left.detail


@needs_cxx
def test_an_example_the_reference_does_not_print_fails_the_exercise(tmp_path, in_container):
    """A space too many in one shown line (what a repair of the tests alone leaves behind):
    every other rule still passes, rule ex names the line and says which side to correct,
    and the exercise is not VALID."""
    name = "station-rain-summary-cpp"
    shutil.copytree(EXAMPLES / name, tmp_path / name)
    for file in ("exercise/student.cpp", "solution/skeleton.cpp"):
        path = tmp_path / name / file
        text = path.read_text(encoding="utf-8")
        assert text.count("\nlake 5 2.5\n") == 1
        path.write_text(text.replace("\nlake 5 2.5\n", "\nlake  5 2.5\n"), encoding="utf-8")

    report = validate(load_exercise(tmp_path / name / "exercise", tmp_path / name / "solution"))

    assert not report.valid
    assert [r.rule for r in report.results if r.status is Status.FAIL] == ["ex"]
    rule = report.result("ex")
    assert rule.detail == (
        "the Example differs from what the reference prints in 1 line(s); the tests pass "
        "with the reference, so correct the Example, and any comment or hint that quotes it")
    assert rule.excerpt == ("line 1: the Example shows 'lake  5 2.5', the program prints "
                            "'lake 5 2.5'")


def test_rule_ex_is_skipped_only_where_it_would_have_run():
    """Asked without running (the reference failed its tests): an exercise the rule applies
    to is skipped, which counts against it; one it does not apply to stays n/a."""
    whole, calls = (load_exercise(EXAMPLES / name / "exercise", EXAMPLES / name / "solution")
                    for name in CPP_EXAMPLES)

    assert check_example(whole, run=False).status is Status.SKIPPED
    assert check_example(calls, run=False).status is Status.NOT_APPLICABLE


def test_the_class_example_names_its_member_functions(in_container):
    """Its constraints are checked on member functions defined outside the class, the
    constructor's initialiser list and the destructor between them."""
    name = "station-recent-readings-cpp"
    ex = load_exercise(EXAMPLES / name / "exercise", EXAMPLES / name / "solution")

    assert check_api_constraints(ex).status is Status.OK
    assert check_safety(ex).status is Status.OK
