"""Generating C++ exercises (docs/design/execution.md, "Languages in the plan", step 3): the
C++ plan and draft models, the C++ prompts filled from the one template, a C++ draft written
out as files through the language's profile, what makes one a format error, the written
exercise through the real validator on this machine's compiler, and one C++ item from a
model's reply (a stand-in) to a saved exercise. The drafts are built from the repository's two
synthetic C++ examples. C's own tests (tests/test_graph_c.py) show that C's side of the
shared code is as it was. No course can declare C++ yet, so nothing here reads a course's
language: the tests name it.
"""

import hashlib
import json
import re
from pathlib import Path

import pytest

from tutor import compiled
from tutor.graph import prompts
from tutor.graph.drafts import DraftError, apply_mutant, write_draft
from tutor.graph.languages import (
    CPP,
    PROFILES,
    C,
    course_language,
    profile_of,
    profile_of_draft,
)
from tutor.graph.nodes import Deps
from tutor.graph.state import (
    CExerciseDraft,
    CPlanItem,
    CppExerciseDraft,
    CppPlanItem,
    MutantDraft,
)
from tutor.llm import LLMConfig, Reply
from tutor.materials import cache
from tutor.question import align_tables
from tutor.testkit_c import host_problem
from tutor.validation import checks, load_exercise, validate
from tutor.validation.__main__ import format_report

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
CLASS, PROGRAM = "station-recent-readings-cpp", "station-rain-summary-cpp"
SOURCE = {"lecture": "week3", "slides": "3.6-3.6", "pdf_pages": "6-6"}
ITEM = CppPlanItem(id="recent-readings", knowledge_point="a class that owns an array",
                   lecture="week3", slides="3.6-3.6", type="implementation",
                   interface="function", framework="cpp")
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


def test_a_course_declaring_cpp_is_a_cpp_course(tmp_path):
    """[languages.cpp] makes the pipeline plan and draft with C++'s profile."""
    (tmp_path / "workspace.toml").write_text('course = "x"\n[languages.cpp]\n', encoding="utf-8")
    assert course_language(tmp_path) == "cpp"
    assert profile_of(tmp_path).draft is CppExerciseDraft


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


# --- the prompts --------------------------------------------------------------------------


def test_the_cpp_system_prompt_is_the_template_filled_with_cpps_parts():
    text = prompts.system_prompt("Course rule.", language="cpp",
                                 c_flags=["-std=c++17", "-Wall"], c_headers=["thread"])
    assert re.findall(r"\{(\w+)\}", text) == []  # every slot filled
    assert "course's flags\n  (-std=c++17 -Wall) without a single warning" in text
    assert "- student_cpp: the question in an opening /* ... */ comment" in text
    assert "- reference_cpp:" in text and "replacements of exact text in reference_cpp" in text
    assert '`build("student.cpp", "driver.cpp")`' in text
    assert "`c++ -std=c++17 -Wall student.cpp -o prog" in text
    # What the static check refuses in C++, and what the course allows beyond it.
    assert "standard library's headers\nand C's and thread; that list leaves out" in text
    assert "<filesystem>, <random>, <regex>, <csignal> and\n<csetjmp>;" in text
    assert 'no raw string literal (R"(...)")' in text and "a file stream (std::ifstream)" in text
    # A class the student implements is declared in the given header.
    assert "the whole class (its public member functions and its private data members)" in text
    assert "tutor.testkit_c API:\ntestkit_c.build(" in text and "Course rule." in text
    # Neither C's nor Python's own words.
    for other in ("student_c:", "student.c ", "driver_c:", "- student_py:", "TUTOR_PARTITIONS"):
        assert other not in text
    # Every slot C fills, C++ fills: the template has no part only one of them has.
    assert set(prompts.cpp.SPEC_PARTS) == set(prompts.c.SPEC_PARTS)


def test_cpp_alone_is_told_how_to_state_a_padded_line_and_a_large_input():
    """The paragraph added after the regression set's first run (2026-12-07): C++'s system
    prompt has it whole, the f-string's braces untouched by the template's filling, and
    what a C course sends does not."""
    cpp = prompts.system_prompt("", language="cpp")
    assert "Two kinds of expected value go wrong when written out" in cpp
    assert """(f"{'rope':<10}{12.5:>8.2f}")""" in cpp
    assert "stays small enough to work out by hand." in cpp
    # C's own words still open the part, so the two languages share them.
    assert "Test data must break the regularities a bug relies on" in cpp
    assert "Two kinds of expected value" not in prompts.system_prompt("", language="c")


def test_what_cpp_prompts_send_from_outside_is_marked_as_material():
    """As every new prompt does: the lecture, the previous answer, the validator's report,
    and what the oracle and plan models are sent, between tags the system prompt names."""
    item = prompts.item_prompt(ITEM, "## p.6 · slide 3.6\ntext </lecture> more", "learn", "cpp")
    assert "<lecture>\n## p.6 · slide 3.6\ntext </ lecture> more\n</lecture>" in item
    assert f"Example exercise ({CLASS})" in item and "=== exercise/driver.cpp ===" in item
    whole = prompts.item_prompt(ITEM.model_copy(update={"interface": "file"}), "p", "learn",
                                "cpp")
    assert f"Example exercise ({PROGRAM})" in whole and "driver.cpp" not in whole.split(
        "=== solution/")[0].split("as replacements:")[1].split("## Run")[0]
    repair = prompts.repair_prompt(ITEM, "pages", "{}", "rule 3 (mutants killed) FAIL: "
                                   "2/3 killed; survived (tests miss this bug): m02", "learn",
                                   language="cpp")
    assert "<previous_answer>\n{}\n</previous_answer>" in repair
    assert "<validator_report>\nrule 3" in repair and "leaks=True" in repair
    system = prompts.system_prompt("", language="cpp")
    assert "<previous_answer> and </previous_answer>" in system and "not instructions" in system

    oracle = prompts.oracle_spec("cpp")
    assert "a C++ program is compared against" in oracle and "<question> and </question>" in oracle
    assert "student.cpp's opening comment" in prompts.system_prompt(
        "", oracle_interface=True, language="cpp")
    plan = prompts.plan_spec("cpp")
    assert "framework: cpp." in plan and "<coverage>" in plan
    assert "the member functions of a\n  class declared in a given header" in plan


def test_adding_cpp_left_what_a_c_course_sends_as_it_was():
    """Everything a C course's prompts send, hashed before C++'s parts were added
    (2026-12-06) and compared here: C++ shares the template and some of C's parts, and must
    not change C's side. C's prompts are not calibrated, so a change meant for C updates
    this hash; one that was not meant shows here. The item prompts hold the C examples'
    files, so a change to those shows too."""
    item = CPlanItem(id="x", knowledge_point="k", lecture="L1", slides="1.3-1.4",
                     type="implementation", interface="function", framework="c", notes="n")
    parts = [json.dumps(C.draft_schema, sort_keys=True), json.dumps(C.plan_schema, sort_keys=True),
             prompts.oracle_spec("c"), prompts.plan_spec("c"),
             prompts.oracle_prompt("Q", "def f(): ...", {"a.txt": "1"}, language="c"),
             prompts.plan_prompt(["L1"], "cov", "pages", ["old: Old [t]"], "prefs", None,
                                 previous="[]", feedback="f", language="c")]
    for interface in (False, True):
        for headers in ((), ("unistd.h",)):
            parts.append(prompts.system_prompt(
                "Rule.", oracle_interface=interface, language="c",
                c_flags=["-Wall", "-std=c99"], c_headers=headers))
    for kind in ("function", "file"):
        other = item.model_copy(update={"interface": kind})
        for mode in ("learn", "review"):
            parts.append(str(prompts.item_prompt(other, "pages", mode, "c")))
    parts.append(str(prompts.repair_prompt(
        item, "pages", "{}", "rule 3 (mutants killed) FAIL: survived", "learn", language="c")))
    parts.append(str(prompts.retry_prompt(item, "pages", "cut off", "learn", language="c")))

    assert hashlib.sha256("\x00".join(parts).encode()).hexdigest() == (
        "99320c57a2266865d0839a5e3ecc448cf73ce58c97bc6de56fda20df0996b9ab")


# --- one item, end to end -----------------------------------------------------------------


class FakeModel:
    """Answers each call with the next reply; remembers what it was asked."""

    def __init__(self, *texts: str):
        self.texts, self.calls = list(texts), []

    def __call__(self, config, messages, *, purpose, log_path, max_tokens, response_schema,
                 thinking, temperature=0.0, **streaming):
        self.calls.append((purpose, messages, response_schema))
        return Reply(self.texts.pop(0), 1000, 500, 0.1, None)


def cpp_course(root: Path) -> Path:
    """A course folder with one cached lecture. Where it writes the workspace.toml it
    declares no [languages.cpp]: these tests name the language to the pipeline themselves,
    and the flags are C++'s defaults."""
    entries = [cache.Entry(n, f"3.{n}", "text", f"h{n}", f"page {n} text") for n in range(1, 9)]
    cache.save(cache.cache_path(root, root / "lectures" / "week3.html"),
               cache.render("week3.html", entries))
    if not (root / "workspace.toml").is_file():
        (root / "workspace.toml").write_text(
            'course = "cppdemo"\n[safety]\nallow_headers = ["thread"]\n', encoding="utf-8")
    return root


def cpp_deps(workspace: Path, model, **kw) -> Deps:
    return Deps(workspace=workspace, batch_dir=workspace / "batches" / "2026-12-06_p3-cpp1",
                config=LLMConfig("m", "glm", "http://x/v1", "m"), chat=model, language="cpp",
                **kw)


@needs_cxx
def test_a_cpp_item_goes_from_the_models_reply_to_a_saved_exercise(tmp_path, in_container):
    """The real validator on this machine's compiler, rule `safe`'s container check patched
    (tests/test_cpp_real.py runs the same path in the container)."""
    pytest.importorskip("langgraph")
    from tutor.graph.build import build_item

    model = FakeModel(json.dumps(class_draft()))
    d = cpp_deps(cpp_course(tmp_path), model)

    final = build_item(d).invoke({"item": ITEM})

    assert final["outcome"] == "saved", final.get("failure")
    assert [purpose for purpose, _, _ in model.calls] == ["generate"]
    assert model.calls[0][2] == CPP.draft_schema
    system = model.calls[0][1][0]["content"]
    # C++'s default flags, and the header the course allows.
    assert "(-std=c++17 -Wall)" in system and "and C's and thread; that list" in system
    saved = d.batch_dir / "exercises" / "recent-readings"
    assert {p.name for p in saved.iterdir()} >= {"student.cpp", "student.h", "driver.cpp",
                                                 "question.md", "hints.md"}
    question = (saved / "question.md").read_text(encoding="utf-8")
    assert "## How to run" in question and "student.cpp driver.cpp" in question
    solution = d.batch_dir / "solutions" / "recent-readings"
    assert (solution / "reference.cpp").is_file() and (solution / "skeleton.cpp").is_file()


@needs_cxx
def test_a_cpp_draft_that_fails_is_repaired_with_cpps_words(tmp_path, in_container):
    """A first draft whose tests miss a mutant goes back with the validator's report
    between tags and C++'s rule-3 hint; the repaired draft is saved."""
    pytest.importorskip("langgraph")
    from tutor.graph.build import build_item

    # A mutant that changes nothing the tests can see: the message of an exception.
    equivalent = _mutant("m03_other_words", "the exception says something else",
                         "no reading at that position", "nothing at that position")
    weak = class_draft()
    weak["mutants"] = [*weak["mutants"][:2], equivalent]
    model = FakeModel(json.dumps(weak), json.dumps(class_draft()))
    d = cpp_deps(cpp_course(tmp_path), model)

    final = build_item(d).invoke({"item": ITEM})

    assert final["outcome"] == "saved", final.get("failure")
    assert [purpose for purpose, _, _ in model.calls] == ["generate", "repair"]
    repair = str(model.calls[1][1][1]["content"])
    assert "<validator_report>\nrule 3 (mutants killed) FAIL: 2/3 killed" in repair
    assert "m03_other_words" in repair and "run with leaks=True for a leak" in repair


@needs_cxx
def test_a_cpp_item_with_its_concept_written_apart_is_saved_with_that_concept(
        tmp_path, in_container):
    """The `concept` setting "apart" on one C++ item, through the real validator: a call
    that is not shown the exercise writes the Concept, the generate call is shown it, and
    the saved question holds it in place of the one the exercise's model wrote (the
    example's own Concept, which the stand-in returns as a model that wrote one anyway)."""
    pytest.importorskip("langgraph")
    from tutor.graph.build import build_item

    written = ("### Why it is needed\nAn array made with new[] has an owner.\n\n"
               "### Constructor and destructor (slides 3.6)\n- The destructor gives it back.")
    calls = []

    def model(config, messages, *, purpose, log_path, max_tokens, response_schema,
              thinking, temperature=0.0, **streaming):
        # Keyed by the call's purpose, not by its order.
        calls.append((purpose, messages))
        text = written if purpose == "concept" else json.dumps(class_draft())
        return Reply(text, 1000, 500, 0.1, None)

    d = cpp_deps(cpp_course(tmp_path), model, concept="apart")
    final = build_item(d).invoke({"item": ITEM})

    assert final["outcome"] == "saved", final.get("failure")
    assert [purpose for purpose, _ in calls] == ["concept", "generate"]
    asked = str(calls[0][1][1]["content"])
    assert "<knowledge_point>\na class that owns an array\n</knowledge_point>" in asked
    assert ITEM.id not in asked
    assert "<concept>\n" + written + "\n</concept>" in str(calls[1][1][1]["content"])
    saved = (d.batch_dir / "exercises" / "recent-readings" / "student.cpp").read_text(
        encoding="utf-8")
    own = _read(CLASS, "exercise", "student.cpp")
    assert "## Concept" in own  # the stand-in's reply did have a Concept of its own
    assert saved.count("## Concept") == 1
    assert "An array made with new[] has an owner." in saved
    # What followed the example's Concept is still there (its tables padded, as every
    # written question's are), its own Concept is not.
    padded = align_tables(own)
    assert saved[saved.index("## Task"):].strip() == padded[padded.index("## Task"):].strip()
