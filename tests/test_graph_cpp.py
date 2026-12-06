"""C++ drafts in the generation pipeline (docs/design/execution.md, "Languages in the plan",
step 3): the C++ plan and draft models, a C++ draft written out as files through the
language's profile, what makes one a format error, and the written exercise through the real
validator on this machine's compiler. The drafts are built from the repository's two
synthetic C++ examples. C's own tests (tests/test_graph_c.py) show that C's side of the
shared code is as it was. No course can declare C++ yet, so nothing here reads a course's
language: the tests name it.
"""

import json
import re
from pathlib import Path

import pytest

from tutor import compiled
from tutor.graph.drafts import DraftError, apply_mutant, write_draft
from tutor.graph.languages import CPP, PROFILES, C, course_language, profile_of_draft
from tutor.graph.state import CExerciseDraft, CppExerciseDraft, MutantDraft
from tutor.question import align_tables
from tutor.testkit_c import host_problem
from tutor.validation import checks, load_exercise, validate
from tutor.validation.__main__ import format_report

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
CLASS, PROGRAM = "station-recent-readings-cpp", "station-rain-summary-cpp"
SOURCE = {"lecture": "week3", "slides": "3.6-3.6", "pdf_pages": "6-6"}
needs_cxx = pytest.mark.skipif(host_problem(language=compiled.CPP) is not None,
                               reason=str(host_problem(language=compiled.CPP)))


def _read(example: str, *parts: str) -> str:
    return EXAMPLES.joinpath(example, *parts).read_text(encoding="utf-8")


def _mutant(name: str, bug: str, old: str, new: str) -> dict:
    return {"name": name, "bug": bug, "replacements": [{"old": old, "new": new}]}


def class_draft(**changes) -> dict:
    """The class example as a model would return it: its files as fields, mutants as
    replacements in the reference. A function exercise: student.h holds the class."""
    metadata = json.loads(_read(CLASS, "solution", "metadata.json"))
    metadata.update(id="recent-readings", source=SOURCE)
    data = {
        "metadata": metadata,
        "student_cpp": _read(CLASS, "exercise", "student.cpp"),
        "student_h": _read(CLASS, "exercise", "student.h"),
        "driver_cpp": _read(CLASS, "exercise", "driver.cpp"),
        "test_student_py": _read(CLASS, "exercise", "test_student.py"),
        "hints_md": _read(CLASS, "exercise", "hints.md"),
        "reference_cpp": _read(CLASS, "solution", "reference.cpp"),
        "oracle_py": _read(CLASS, "solution", "oracle.py"),
        "test_oracle_py": _read(CLASS, "solution", "test_oracle.py"),
        "mutants": [
            _mutant("m01_one_past_the_end", "making room reads one past the array's end",
                    "int i = 1; i < size_; i++", "int i = 1; i <= size_; i++"),
            _mutant("m02_at_checks_the_capacity", "at accepts positions with no reading yet",
                    "position >= size_", "position >= capacity_"),
            _mutant("m03_integer_division", "the average loses its decimals */ at once",
                    "static_cast<double>(total) / size_", "total / size_"),
        ],
    }
    data.update(changes)
    return data


def program_draft(**changes) -> dict:
    """The whole-program example as a draft: student_cpp alone, no driver and no header."""
    metadata = json.loads(_read(PROGRAM, "solution", "metadata.json"))
    metadata.update(id="rain-summary", source=SOURCE)
    data = {
        "metadata": metadata,
        "student_cpp": _read(PROGRAM, "exercise", "student.cpp"),
        "test_student_py": _read(PROGRAM, "exercise", "test_student.py"),
        "hints_md": _read(PROGRAM, "exercise", "hints.md"),
        "reference_cpp": _read(PROGRAM, "solution", "reference.cpp"),
        "oracle_py": _read(PROGRAM, "solution", "oracle.py"),
        "test_oracle_py": _read(PROGRAM, "solution", "test_oracle.py"),
        "mutants": [
            _mutant("m01_integer_division", "the mean is a division of two ints",
                    "static_cast<double>(station.total) / station.days",
                    "station.total / station.days"),
            _mutant("m02_descending", "the stations are printed in descending order of name",
                    "return a.name < b.name;", "return a.name > b.name;"),
            _mutant("m03_negative_accepted", "a negative reading is taken as rain",
                    " || mm < 0", ""),
        ],
    }
    data.update(changes)
    return data


@pytest.fixture
def in_container(monkeypatch):
    """Rule `safe` sees a container; the runs still happen here."""
    monkeypatch.setattr(checks, "image_for", lambda sources: "tutor-run-test:pretend")


# --- the models and the profile -----------------------------------------------------------


def test_cpp_has_a_profile_and_models_of_its_own():
    """Its draft names its files by its own fields; C's models are another language's."""
    assert PROFILES["cpp"] is CPP and CPP.compiled is compiled.CPP
    assert (CPP.student_field, CPP.reference_field, CPP.driver_field, CPP.suffix) == (
        "student_cpp", "reference_cpp", "driver_cpp", ".cpp")
    draft = CppExerciseDraft.model_validate(class_draft())
    assert profile_of_draft(draft) is CPP
    assert set(CPP.draft_schema["properties"]) >= {"student_cpp", "driver_cpp", "student_h",
                                                   "given_files", "reference_cpp"}
    assert "student_c" not in CPP.draft_schema["properties"]
    # A C++ draft is no C draft, and a C plan item no C++ one.
    with pytest.raises(ValueError):
        CExerciseDraft.model_validate(class_draft())
    item = {"id": "x", "knowledge_point": "k", "lecture": "week3", "slides": "3.1-3.1",
            "type": "implementation", "interface": "function"}
    assert CPP.batch_plan.model_validate({"items": [{**item, "framework": "cpp"}]})
    with pytest.raises(ValueError):
        CPP.batch_plan.model_validate({"items": [{**item, "framework": "c"}]})
    with pytest.raises(ValueError):
        C.batch_plan.model_validate({"items": [{**item, "framework": "cpp"}]})


def test_a_course_cannot_be_a_cpp_course_yet(tmp_path):
    """[languages.cpp] is refused by tutor.languages until a course can declare it, so the
    pipeline does not take such a course for a C++ one (nor for a C one)."""
    (tmp_path / "workspace.toml").write_text('course = "x"\n[languages.cpp]\n', encoding="utf-8")
    assert course_language(tmp_path) == "python"


# --- a draft written out ------------------------------------------------------------------


def test_a_cpp_draft_is_written_as_cpp_files_with_the_given_driver_and_header(tmp_path):
    draft = CppExerciseDraft.model_validate(class_draft())
    exercise, solution, dropped = write_draft(draft, "recent-readings", tmp_path / "r", "learn",
                                              "week3.html")

    assert dropped == {}
    assert {p.name for p in exercise.iterdir()} == {
        "student.cpp", "student.h", "driver.cpp", "test_student.py", "hints.md", "question.md"}
    assert (exercise / "student.cpp").read_text(encoding="utf-8") == align_tables(
        draft.student_cpp)
    assert (solution / "skeleton.cpp").read_text(encoding="utf-8") == align_tables(
        draft.student_cpp)
    assert (solution / "reference.cpp").is_file() and not (solution / "reference.c").exists()
    assert sorted(p.name for p in (solution / "mutants").iterdir()) == [
        "m01_one_past_the_end.cpp", "m02_at_checks_the_capacity.cpp",
        "m03_integer_division.cpp"]
    # The bug takes the place of the reference's opening // line (a "*/" in it broken up),
    # so the mutant is as long as the reference and a diff shows only the bug.
    mutant = (solution / "mutants" / "m03_integer_division.cpp").read_text(encoding="utf-8")
    assert mutant.splitlines()[0] == (
        "/* Mutant: the average loses its decimals * / at once. */")
    assert mutant.count("\n") == draft.reference_cpp.count("\n")
    question = (exercise / "question.md").read_text(encoding="utf-8")
    assert question.startswith(
        "# The most recent readings\n\n> **week3.html** · slides 3.6-3.6 · learn mode")
    metadata = json.loads((solution / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["language"] == "cpp" and "standalone" not in metadata


def test_a_whole_program_is_student_cpp_alone(tmp_path):
    draft = CppExerciseDraft.model_validate(program_draft())
    exercise, _, _ = write_draft(draft, "rain-summary", tmp_path / "r")
    assert {p.name for p in exercise.iterdir()} == {"student.cpp", "test_student.py",
                                                    "hints.md", "question.md"}

    with_driver = program_draft(driver_cpp="int main() { return 0; }\n")
    with pytest.raises(DraftError, match="leave driver_cpp and student_h"):
        write_draft(CppExerciseDraft.model_validate(with_driver), "rain-summary", tmp_path / "d")
    with_files = program_draft(given_files={"units.cpp": "int x;\n"})
    with pytest.raises(DraftError, match="is student_cpp alone: leave given_files empty"):
        write_draft(CppExerciseDraft.model_validate(with_files), "rain-summary", tmp_path / "f")


def test_given_cpp_files_are_written_beside_the_driver(tmp_path):
    given = {"units.h": "#ifndef UNITS_H\n#define UNITS_H\nint to_mm(int cm);\n#endif\n",
             "units.cpp": '#include "units.h"\nint to_mm(int cm) { return cm * 10; }\n'}
    draft = CppExerciseDraft.model_validate(class_draft(given_files=given))
    exercise, _, _ = write_draft(draft, "recent-readings", tmp_path / "r")

    assert (exercise / "units.cpp").read_text(encoding="utf-8") == given["units.cpp"]
    assert (exercise / "units.h").is_file()


@pytest.mark.parametrize(("changes", "says"), [
    ({"driver_cpp": ""}, "a function exercise needs driver_cpp"),
    ({"student_h": " "}, "a function exercise needs driver_cpp"),
    ({"student_cpp": '#include "student.h"\nint RecentReadings::size() const { return 0; }'},
     "student_cpp must start with the question in a /* ... */ comment"),
    ({"data_files": {"helper.cpp": "int x;"}},
     "C++ code is not a data file; give it in student_cpp, driver_cpp, student_h or given_files"),
    ({"data_files": {"helper.h": "int x;"}}, "C++ code is not a data file"),
    # A given file is a .cpp or a .h of its own name: C files belong to a C exercise.
    ({"given_files": {"units.c": "int x;\n"}}, "give a plain .cpp or .h file name"),
    ({"given_files": {"Units.cpp": "int x;\n"}}, "give a plain .cpp or .h file name"),
    ({"given_files": {"student.cpp": "int x;\n"}}, "and not one of driver.cpp, reference.cpp"),
    ({"given_files": {"units.h": " \n"}}, "given file 'units.h' is empty"),
])
def test_a_cpp_draft_that_cannot_be_laid_out_is_a_format_error(tmp_path, changes, says):
    with pytest.raises(DraftError, match=re.escape(says)):
        write_draft(CppExerciseDraft.model_validate(class_draft(**changes)),
                    "recent-readings", tmp_path)


def test_a_cpp_mutant_says_its_bug_in_a_comment_on_the_first_line():
    mutant = MutantDraft(name="m01_x", bug="off by one", replacements=[{"old": "<", "new": "<="}])
    # No opening comment: one line more. A // line or a one-line /* */: replaced.
    assert apply_mutant("bool f(int n) { return n < 1; }\n", mutant, "cpp") == (
        "/* Mutant: off by one. */\nbool f(int n) { return n <= 1; }\n")
    for opening in ("// Reference: compares.", "/* Reference: compares. */"):
        assert apply_mutant(f"{opening}\nbool f(int n) {{ return n < 1; }}\n", mutant, "cpp") == (
            "/* Mutant: off by one. */\nbool f(int n) { return n <= 1; }\n")
    # C keeps its own rule: a // line is no comment in C89, and is left where it is.
    assert apply_mutant("// note\nint f(int n) { return n < 1; }\n", mutant, "c").startswith(
        "/* Mutant: off by one. */\n// note\n")
    twice = MutantDraft(name="m02_y", bug="b", replacements=[{"old": "n", "new": "m"}])
    with pytest.raises(DraftError, match=re.escape("occurs 4 times in reference.cpp")):
        apply_mutant("bool f(int n) { return n < 1; }\n", twice, "cpp")


# --- the written exercise through the validator --------------------------------------------


@needs_cxx
@pytest.mark.parametrize(("build", "exercise_id"), [(class_draft, "recent-readings"),
                                                    (program_draft, "rain-summary")])
def test_a_written_cpp_draft_is_valid(tmp_path, in_container, build, exercise_id):
    """What generation hands the validator: the files write_draft lays out, mutants applied
    from their replacements, pass every rule."""
    draft = CppExerciseDraft.model_validate(build())
    exercise, solution, dropped = write_draft(draft, exercise_id, tmp_path / "r")

    report = validate(load_exercise(exercise, solution))

    assert dropped == {} and report.valid, format_report(report)
    assert report.result("3").detail == "3/3 killed"
