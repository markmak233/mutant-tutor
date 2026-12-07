"""C++ exercises in a real container, the only place they are validated: the two examples are
valid there, built by the image's g++ with the sanitizers on.

Needs Docker running, so plain `pytest` leaves these out: `pytest -m docker`. The first run
builds an image with g++ (about a minute) and later runs reuse it.

The course is a C++ course as the Environment page writes one: [languages.cpp] with its
flags, and the compiler in [requires] as `gxx`. The validator itself needs no declaration,
only the exercise's metadata; generation takes the course's language from the declaration.
"""

import shutil
import subprocess
from pathlib import Path

import pytest

from tutor.config import Workspace
from tutor.container import build, docker_problem
from tutor.execution import Outcome, run_pytest
from tutor.validation import load_exercise, validate
from tutor.validation.__main__ import format_report

pytestmark = pytest.mark.docker

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
REQUIRES = {"python": "3.11", "gxx": "14"}


@pytest.fixture(scope="session")
def course(tmp_path_factory) -> Path:
    if problem := docker_problem():
        pytest.skip(problem)
    root = tmp_path_factory.mktemp("cpp-course")
    (root / "workspace.toml").write_text(
        'course = "dockertest-cpp"\n[requires]\npython = "3.11"\ngxx = "14"\n'
        '[isolation]\nrunner = "container"\n'
        '[languages.cpp]\nflags = ["-std=c++17", "-Wall"]\n', encoding="utf-8")
    build(Workspace(root=root, course="dockertest-cpp", requires=REQUIRES,
                    lecture_dir=root / "l"), say=lambda text: None)
    return root


def containers_left() -> str:
    return subprocess.run(["docker", "ps", "-aq", "--filter", "name=tutor-run-"],
                          capture_output=True, text=True).stdout.strip()


@pytest.mark.parametrize(("name", "killed"), [("station-rain-summary-cpp", "3/3 killed"),
                                              ("station-recent-readings-cpp", "4/4 killed")])
def test_the_cpp_examples_are_valid_in_the_container(course, name, killed):
    root = course / name
    shutil.copytree(EXAMPLES / name, root, ignore=shutil.ignore_patterns("validation.json"))

    report = validate(load_exercise(root / "exercise", root / "solution"))

    assert report.valid, format_report(report)
    assert report.result("3").detail == killed
    assert containers_left() == ""


def test_a_new_that_is_never_deleted_fails_a_run_that_asks_for_the_check(course):
    """LeakSanitizer, which only Linux has, sees memory from `new[]` as it sees malloc's,
    under the container's limits."""
    folder = course / "leak"
    folder.mkdir()
    (folder / "student.cpp").write_text(
        "#include <iostream>\n"
        "int main() { int* p = new int[16]; p[0] = 7; std::cout << p[0] << \"\\n\"; "
        "return 0; }\n", encoding="utf-8")
    (folder / "test_student.py").write_text(
        "from tutor.testkit_c import build\n\nprogram = build('student.cpp')\n\n\n"
        "def test_runs():\n    assert program.run().lines() == ['7']\n\n\n"
        "def test_gives_back_what_it_allocates():\n    program.run(leaks=True)\n",
        encoding="utf-8")

    result = run_pytest({name: folder / name for name in ("student.cpp", "test_student.py")},
                        timeout_s=60)

    assert result.outcome is Outcome.FAILED
    assert (result.counts.passed, result.counts.failed) == (1, 1)
    assert "LeakSanitizer: detected memory leaks" in result.output
    assert containers_left() == ""


def test_a_generated_cpp_item_is_validated_in_the_container_and_saved(course):
    """Generation's path with the language named (no course can declare C++ yet): a model's
    reply (a stand-in) is written out, validated by g++ in the course's container, and
    saved."""
    pytest.importorskip("langgraph")
    import json

    from test_graph_cpp import ITEM, FakeModel, class_draft, cpp_course, cpp_deps

    from tutor.graph.build import build_item

    d = cpp_deps(cpp_course(course), FakeModel(json.dumps(class_draft())))

    final = build_item(d).invoke({"item": ITEM})

    assert final["outcome"] == "saved", final.get("failure")
    saved = d.batch_dir / "exercises" / "recent-readings"
    assert (saved / "driver.cpp").is_file() and (saved / "student.h").is_file()
    assert containers_left() == ""


def test_a_course_declaring_cpp_goes_from_a_plan_to_a_saved_exercise(course):
    """The whole path for a course that declares C++, nothing naming the language but its
    workspace.toml: the command's own check lets it start, the plan model's items are C++
    items, and the draft is validated by g++ in the container and saved. The model is a
    stand-in answering by what it is asked for."""
    pytest.importorskip("langgraph")
    import json

    from test_graph_cpp import ITEM, class_draft, cpp_course

    from tutor.graph import batch
    from tutor.graph.__main__ import _check_language
    from tutor.graph.build import build_item
    from tutor.graph.languages import course_language, profile_of
    from tutor.graph.nodes import Deps
    from tutor.llm import LLMConfig, Reply

    cpp_course(course)  # the cached lecture the plan and the item read
    _check_language(course)  # a C++ course on the container: nothing to refuse
    language = course_language(course)
    assert language == "cpp"
    item = ITEM.model_copy(update={"id": "recent-readings-planned"})
    # The draft under the planned item's id (an id of its own: another test of this
    # course saves the example's).
    draft = class_draft()
    draft["metadata"]["id"] = item.id
    replies = {"plan": json.dumps({"items": [{**item.model_dump(), "reason": "a gap"}]}),
               "generate": json.dumps(draft)}
    asked = []

    def model(config, messages, *, purpose, response_schema, **rest):
        asked.append((purpose, response_schema))
        # Anything else (a repair) means the draft was refused: show what it was told.
        assert purpose in replies, f"{purpose}: {messages[-1]['content'][-3000:]}"
        return Reply(replies[purpose], 1000, 500, 0.1, None)

    d = Deps(workspace=course, batch_dir=course / "batches" / "2026-12-07_p5-cpp1",
             config=LLMConfig("m", "glm", "http://x/v1", "m"), chat=model, language=language)

    planned = batch.plan_batch({"lectures": ["week3"], "count": 1}, d)
    assert planned["plan_problems"] == [] and planned["plan"][0]["framework"] == "cpp"
    assert asked[0] == ("plan", profile_of(course).plan_schema)

    chosen = profile_of(course).plan_item.model_validate(planned["plan"][0])
    final = build_item(d).invoke({"item": chosen})

    assert final["outcome"] == "saved", final.get("failure")
    saved = d.batch_dir / "exercises" / "recent-readings-planned"
    assert (saved / "student.cpp").is_file() and (saved / "driver.cpp").is_file()
    assert containers_left() == ""


def test_tutor_test_runs_a_cpp_exercise_in_the_course_image(course, tmp_path, capsys):
    """The learner's command on a C++ exercise: the skeleton fails its tests and the attempt
    keeps a .cpp snapshot; the finished file passes. The course here is a copy of the
    fixture's workspace.toml (the command asks for its [languages.cpp]), so it runs in the
    image built above."""
    import json

    from tutor.test_command import main

    root = tmp_path / "learner"
    exercise = root / "batches" / "b" / "exercises" / "rain"
    shutil.copytree(EXAMPLES / "station-rain-summary-cpp" / "exercise", exercise)
    (root / "workspace.toml").write_text(
        (course / "workspace.toml").read_text(encoding="utf-8"), encoding="utf-8")
    skeleton = (exercise / "student.cpp").read_bytes()

    assert main([str(exercise)]) == 1
    [line] = [json.loads(row) for row in (root / "attempts" / "attempts.jsonl")
              .read_text(encoding="utf-8").splitlines()]
    assert (line["result"], line["passed"], line["failed"]) == ("failed", 1, 5)
    assert line["code"].endswith(".cpp")
    assert (root / "attempts" / line["code"]).read_bytes() == skeleton
    assert (exercise / "student.cpp").read_bytes() == skeleton  # the run changed nothing

    shutil.copy(EXAMPLES / "station-rain-summary-cpp" / "solution" / "reference.cpp",
                exercise / "student.cpp")
    assert main([str(exercise)]) == 0
    assert "6 passed" in capsys.readouterr().out
    assert containers_left() == ""


def test_the_hint_command_reads_gpps_output_in_the_container(course):
    """The hint command runs where the course's tests run: g++'s and libstdc++'s words give
    the hints clang's give, and what only Linux reports (the wrong form of delete) has its
    own."""
    from tutor.hint.__main__ import hint_for

    root = course / "hint-recent"
    shutil.copytree(EXAMPLES / "station-recent-readings-cpp", root,
                    ignore=shutil.ignore_patterns("validation.json"))
    exercise, solution = root / "exercise", root / "solution"
    reference = (solution / "reference.cpp").read_text(encoding="utf-8")

    def hint_with(source: str):
        (exercise / "student.cpp").write_text(source, encoding="utf-8")
        return hint_for(exercise, say=lambda text: None)

    def changed(old: str, new: str) -> str:
        assert reference.count(old) == 1, old
        return reference.replace(old, new)

    logic = hint_with((solution / "mutants" / "m04_integer_division.cpp")
                      .read_text(encoding="utf-8"))
    bounds = hint_with((solution / "mutants" / "m01_one_past_the_end.cpp")
                       .read_text(encoding="utf-8"))
    # at() throws another type than the driver catches: nobody catches it.
    uncaught = hint_with(changed('throw std::out_of_range("no reading at that position");',
                                 'throw std::invalid_argument("no reading there");'))
    wrong_delete = hint_with(changed("delete[] values_;", "delete values_;"))
    no_header = hint_with(changed("#include <stdexcept>\n", ""))
    undefined = hint_with(reference[:reference.index("int RecentReadings::size() const {")]
                          + reference[reference.index("int RecentReadings::at("):])

    assert (logic.layer, logic.key) == ("mutant", "m04_integer_division")
    assert bounds.key == "c-bounds" and "of student.cpp, in RecentReadings::add(int)" in bounds.text
    assert uncaught.key == "cpp-uncaught", uncaught
    assert "std::invalid_argument (no reading there)" in uncaught.text
    assert wrong_delete.key == "cpp-wrong-delete", wrong_delete
    assert "of student.cpp, in RecentReadings::~RecentReadings()" in wrong_delete.text
    assert no_header.key == "cpp-header" and "#include <stdexcept>" in no_header.text, no_header
    assert undefined.key == "c-undefined" and "RecentReadings::size() const" in undefined.text
    assert containers_left() == ""


def test_a_models_cpp_files_are_checked_in_the_container(course):
    """The held-out check with a model's C++ files (heldout_writer.py writes them): a
    correct one passes the tests and agrees with the oracle, a mistake is caught, and a
    file the static check refuses is never compiled. The reference stands in for the
    model's correct solution and a mutant for its mistake."""
    import json

    from tutor.validation import heldout
    from tutor.validation.checks import Status

    root = course / "heldout-cpp"
    shutil.copytree(EXAMPLES / "station-recent-readings-cpp", root,
                    ignore=shutil.ignore_patterns("validation.json"))
    solution = root / "solution"
    folder = solution / heldout.MODEL_DIR
    folder.mkdir(parents=True)
    reference = (solution / "reference.cpp").read_text(encoding="utf-8")
    (folder / "correct.cpp").write_text(reference, encoding="utf-8")
    shutil.copy(solution / "mutants" / "m01_one_past_the_end.cpp", folder / "wrong_01.cpp")
    (folder / "wrong_02.cpp").write_text("#include <thread>\n" + reference, encoding="utf-8")
    (folder / heldout.MODEL_META).write_text(json.dumps(
        {"notes": {"wrong_01.cpp": "writes one past the end, a sanitizer report"}}),
        encoding="utf-8")

    ex = load_exercise(root / "exercise", solution)
    results = heldout.check_heldout(ex, heldout.model_candidates(solution, ".cpp"))

    by = {(r.candidate.label, r.check): r for r in results}
    report = heldout.format_report("heldout-cpp", results)
    assert by[("model correct.cpp", "tests")].status is Status.OK, report
    assert by[("model correct.cpp", "oracle")].status is Status.OK, report
    assert by[("model wrong_01.cpp", "caught")].status is Status.OK, report
    refused = by[("model wrong_02.cpp", "safety")]
    assert refused.status is Status.SKIPPED and "thread" in refused.detail, report
    assert containers_left() == ""
