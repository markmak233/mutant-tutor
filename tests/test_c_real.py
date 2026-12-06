"""C exercises in real containers, the only place they are validated: the examples are valid
there with a course's own flags, and what only Linux has (LeakSanitizer) works under the
container's limits.

Needs Docker running, so plain `pytest` leaves these out: `pytest -m docker`. The first run
builds an image with gcc (about a minute) and later runs reuse it.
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
REQUIRES = {"python": "3.11", "gcc": "14"}


@pytest.fixture(scope="session")
def course(tmp_path_factory) -> Path:
    if problem := docker_problem():
        pytest.skip(problem)
    root = tmp_path_factory.mktemp("c-course")
    (root / "workspace.toml").write_text(
        'course = "dockertest-c"\n[requires]\npython = "3.11"\ngcc = "14"\n'
        '[isolation]\nrunner = "container"\n[languages.c]\nflags = ["-Wall", "-std=c99"]\n',
        encoding="utf-8")
    build(Workspace(root=root, course="dockertest-c", requires=REQUIRES, lecture_dir=root / "l"),
          say=lambda text: None)
    return root


def containers_left() -> str:
    return subprocess.run(["docker", "ps", "-aq", "--filter", "name=tutor-run-"],
                          capture_output=True, text=True).stdout.strip()


@pytest.mark.parametrize("name", ["station-above-average-c", "station-drop-low-c"])
def test_the_c_examples_are_valid_in_the_container(course, name):
    root = course / name
    shutil.copytree(EXAMPLES / name, root, ignore=shutil.ignore_patterns("validation.json"))

    report = validate(load_exercise(root / "exercise", root / "solution"))

    assert report.valid, format_report(report)
    assert report.result("3").detail == "3/3 killed"
    assert containers_left() == ""


def test_a_models_c_files_are_checked_in_the_container(course):
    """The held-out check with a model's C files (heldout_writer.py writes them): a correct
    one passes the tests and agrees with the oracle, a mistake is caught, and a file the
    static check refuses is never compiled. The reference stands in for the model's correct
    solution and a mutant for its mistake."""
    import json

    from tutor.validation import heldout
    from tutor.validation.checks import Status

    root = course / "heldout-c"
    shutil.copytree(EXAMPLES / "station-drop-low-c", root,
                    ignore=shutil.ignore_patterns("validation.json"))
    solution = root / "solution"
    folder = solution / heldout.MODEL_DIR
    folder.mkdir(parents=True)
    reference = (solution / "reference.c").read_text(encoding="utf-8")
    (folder / "correct.c").write_text(reference, encoding="utf-8")
    shutil.copy(solution / "mutants" / "m03_one_past_the_end.c", folder / "wrong_01.c")
    (folder / "wrong_02.c").write_text("#include <unistd.h>\n" + reference, encoding="utf-8")
    (folder / heldout.MODEL_META).write_text(json.dumps(
        {"notes": {"wrong_01.c": "reads one past the end, a sanitizer report"}}),
        encoding="utf-8")

    ex = load_exercise(root / "exercise", solution)
    results = heldout.check_heldout(ex, heldout.model_candidates(solution, ".c"))

    by = {(r.candidate.label, r.check): r for r in results}
    report = heldout.format_report("heldout-c", results)
    assert by[("model correct.c", "tests")].status is Status.OK, report
    assert by[("model correct.c", "oracle")].status is Status.OK, report
    assert by[("model wrong_01.c", "caught")].status is Status.OK, report
    refused = by[("model wrong_02.c", "safety")]
    assert refused.status is Status.SKIPPED and "unistd.h" in refused.detail, report
    assert containers_left() == ""


def test_a_leak_fails_a_run_that_asks_for_the_check(course):
    """LeakSanitizer stops the world with ptrace, which the container's limits (no
    capabilities, no new privileges) leave working (measured 2026-11-07)."""
    folder = course / "leak"
    folder.mkdir()
    (folder / "student.c").write_text(
        "#include <stdlib.h>\n#include <stdio.h>\n"
        "int main(void) { int *p = malloc(64); p[0] = 7; printf(\"%d\\n\", p[0]); return 0; }\n",
        encoding="utf-8")
    (folder / "test_student.py").write_text(
        "from tutor.testkit_c import build\n\nprogram = build('student.c')\n\n\n"
        "def test_runs():\n    assert program.run().lines() == ['7']\n\n\n"
        "def test_frees_what_it_allocates():\n    program.run(leaks=True)\n", encoding="utf-8")

    result = run_pytest({name: folder / name for name in ("student.c", "test_student.py")},
                        timeout_s=60)

    assert result.outcome is Outcome.FAILED
    assert (result.counts.passed, result.counts.failed) == (1, 1)
    assert "LeakSanitizer: detected memory leaks" in result.output


def test_a_generated_c_item_is_validated_in_the_container_and_saved(course):
    """Generation's path for a C course (graph/, step 3): a model's reply (a stand-in) is
    written out, validated in the course's container, and saved."""
    pytest.importorskip("langgraph")
    import json

    from test_graph_c import ITEM, FakeModel, c_draft

    from tutor.graph.build import build_item
    from tutor.graph.nodes import Deps
    from tutor.llm import LLMConfig
    from tutor.materials import cache

    entries = [cache.Entry(n, f"1.{n}", "text", f"h{n}", f"page {n}") for n in range(1, 7)]
    cache.save(cache.cache_path(course, course / "lectures" / "L1.pdf"),
               cache.render("L1.pdf", entries))
    d = Deps(workspace=course, batch_dir=course / "batches" / "2026-11-07_p3-real",
             config=LLMConfig("m", "glm", "http://x/v1", "m"),
             chat=FakeModel(json.dumps(c_draft())), language="c")

    final = build_item(d).invoke({"item": ITEM})

    assert final["outcome"] == "saved", final.get("failure")
    assert (d.batch_dir / "exercises" / "drop-low" / "driver.c").is_file()
    assert containers_left() == ""


def test_a_c_item_of_several_files_is_validated_in_the_container(course):
    """A draft that gives a module beside the driver (given_files): gcc in the course's
    container compiles the module with the reference, the skeleton and every mutant, and
    the exercise is saved with it."""
    pytest.importorskip("langgraph")
    import json

    from test_graph_c import ITEM, FakeModel, several_files_draft

    from tutor.graph.build import build_item
    from tutor.graph.nodes import Deps
    from tutor.llm import LLMConfig
    from tutor.materials import cache

    entries = [cache.Entry(n, f"1.{n}", "text", f"h{n}", f"page {n}") for n in range(1, 7)]
    cache.save(cache.cache_path(course, course / "lectures" / "L1.pdf"),
               cache.render("L1.pdf", entries))
    d = Deps(workspace=course, batch_dir=course / "batches" / "2026-12-06_p3-files",
             config=LLMConfig("m", "glm", "http://x/v1", "m"),
             chat=FakeModel(json.dumps(several_files_draft())), language="c")

    final = build_item(d).invoke({"item": ITEM})

    assert final["outcome"] == "saved", final.get("failure")
    saved = d.batch_dir / "exercises" / "drop-low"
    assert (saved / "report.c").is_file() and (saved / "report.h").is_file()
    assert containers_left() == ""


def test_the_hint_command_reads_gccs_output_in_the_container(course):
    """The hint command runs where the course's tests run: gcc's words (curly quotes,
    "implicit declaration") and its sanitizer reports give the same hints as clang's."""
    from tutor.hint.__main__ import hint_for

    root = course / "hint-drop-low"
    shutil.copytree(EXAMPLES / "station-drop-low-c", root,
                    ignore=shutil.ignore_patterns("validation.json"))
    exercise, solution = root / "exercise", root / "solution"

    def hint_with(source: str):
        (exercise / "student.c").write_text(source, encoding="utf-8")
        return hint_for(exercise, say=lambda text: None)

    reference = (solution / "reference.c").read_text(encoding="utf-8")
    no_header = reference.replace('#include "student.h"', '#include "student.h"\n'
                                  "int stray(void) { return (int)strlen(\"x\"); }", 1)
    mutants = sorted((solution / "mutants").glob("*.c"))

    logic = hint_with(mutants[0].read_text(encoding="utf-8"))
    bounds = hint_with(mutants[2].read_text(encoding="utf-8"))
    header = hint_with(no_header)

    assert (logic.layer, logic.key) == ("mutant", mutants[0].stem)
    assert bounds.key == "c-bounds" and bounds.text.startswith("line 8 of student.c")
    assert header.key == "c-undeclared" and "#include <string.h>" in header.text
    assert containers_left() == ""
