"""Java integration with a synthetic course and content-keyed model replies."""

import json
from pathlib import Path

import pytest

from tutor import languages
from tutor.config import load_workspace
from tutor.container import ContainerError, build, docker_problem
from tutor.envcheck import pip_requirements, requires_problems
from tutor.execution import run_pytest
from tutor.image_recipe import dockerfile
from tutor.materials import cache
from tutor.validation import javasource, load_exercise, validate

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "station-peak-java"


def test_java_is_distinct_from_the_spark_runtime():
    """No JUnit download for Spark and no pip package for the JDK."""
    assert not languages.declared({"requires": {"java": "17"}})
    assert not languages.problems({"languages": {"java": {}}})
    assert languages.problems({"languages": {"java": {"flags": ["-processor"]}}})
    assert requires_problems({"java": "17", "javac": "21"})
    assert "junit" not in dockerfile({"java": "17"})
    for version, release in (("17", "bookworm"), ("21", "trixie")):
        recipe = dockerfile({"javac": version})
        assert f"slim-{release}" in recipe and f"openjdk-{version}-jdk-headless junit5" in recipe
        assert not pip_requirements({"javac": version})


def test_java_imports_are_not_python_packages():
    """A trailing comment must not turn a Java import into a Python requirement."""
    from tutor.materials.imports_found import _imports

    lines = ("import java.util.*; // scanner\nimport static org.junit.jupiter.api.Assertions.*;"
             "\nimport java.math.BigDecimal;\nimport statistics")
    assert _imports(lines) == [("import statistics", ["statistics"])]


def test_java_doctor_reports_a_runtime_only_course():
    """Detect both missing prerequisites before the first Java exercise."""
    from types import SimpleNamespace

    from tutor.doctor_checks import declarations

    course = SimpleNamespace(data={"languages": {"java": {}}}, runner="host",
                             ws=SimpleNamespace(effective_requires={"java": "17"}))
    problems = [row.text for row in declarations(course)]
    assert any("javac" in p for p in problems)
    assert any("container" in p for p in problems)


def test_java_source_and_host_guard(tmp_path):
    """Comments and literals do not count. A host course cannot run Java even for a hint."""
    source = 'class Student { int peak() { /* bad(); */ return "bad()".length(); } }'
    assert javasource.defines(source) == {"peak"}
    assert not javasource.violations(source, {"forbidden_calls": ["bad"]})
    assert javasource.violations(source, {"required_definitions": ["bad"]})
    for text in ["Runtime.getRuntime()", "import java.io.*;", r"\u0052untime", "System.exit(0)"]:
        assert javasource.hazards(text)
    with pytest.raises(ContainerError, match="container"):
        run_pytest({"student.java": tmp_path / "student.java"})


def _draft():
    """Use the public example as the reply, with edits that produce three distinct bugs."""
    ex, sol = EXAMPLE / "exercise", EXAMPLE / "solution"
    metadata = json.loads((sol / "metadata.json").read_text(encoding="utf-8"))
    metadata["source"] = dict(lecture="week1", slides="1.1-1.2", pdf_pages="1-2")
    changes = [("zero", "Integer.MIN_VALUE", "0"), ("latest", "if (value > best)", ""),
               ("shared", "private int best", "private static int best")]
    return dict(metadata=metadata, student_java=(ex / "student.java").read_text(encoding="utf-8"),
                driver_java=(ex / "driver.java").read_text(encoding="utf-8"),
                checks_java=(ex / "Checks.java").read_text(encoding="utf-8"),
                reference_java=(sol / "reference.java").read_text(encoding="utf-8"),
                hints_md=(ex / "hints.md").read_text(encoding="utf-8"),
                oracle_py=(sol / "oracle.py").read_text(encoding="utf-8"),
                test_oracle_py=(sol / "test_oracle.py").read_text(encoding="utf-8"),
                mutants=[dict(name=f"m0{i}_{name}", bug=name,
                              replacements=[dict(old=old, new=new)])
                         for i, (name, old, new) in enumerate(changes, 1)])


def test_java_draft_shape_and_prompt(tmp_path):
    """Reject file swaps before writing and keep external material marked."""
    from tutor.graph import prompts
    from tutor.graph.drafts import DraftError, write_draft
    from tutor.graph.state import JavaExerciseDraft

    draft = JavaExerciseDraft.model_validate(_draft())
    assert "JUnit" in prompts.system_prompt("", language="java")
    assert "<question>" in prompts.oracle_prompt("test", "", {}, language="java")
    with pytest.raises(DraftError, match="driver_java"):
        write_draft(draft.model_copy(update={"driver_java": ""}), draft.metadata.id,
                    tmp_path / "bad")
    ex, sol, dropped = write_draft(draft, draft.metadata.id, tmp_path / "good")
    assert not dropped and (ex / "Checks.java").is_file()
    report = validate(load_exercise(ex, sol))
    assert not report.valid and "only in a container" in report.result("safe").detail


@pytest.fixture(scope="module")
def course(tmp_path_factory):
    """A disposable OpenJDK course. No real lectures, model or student work."""
    if problem := docker_problem():
        pytest.skip(problem)
    root = tmp_path_factory.mktemp("java-course")
    (root / "workspace.toml").write_text(
        'course = "dockertest-java"\n[requires]\npython = "3.11"\njavac = "21"\n'
        '[isolation]\nrunner = "container"\n[languages.java]\n', encoding="utf-8")
    build(load_workspace({"WORKSPACE_DIR": str(root)}))
    return root


@pytest.mark.docker
def test_generate_validate_save_and_practise_java(course):
    """Real JUnit failures, mutant kills, random differential tests and attempt recording."""
    pytest.importorskip("langgraph")
    from tutor.graph import batch
    from tutor.graph.__main__ import _check_language
    from tutor.graph.build import build_item
    from tutor.graph.languages import course_language, profile_of
    from tutor.graph.nodes import Deps
    from tutor.llm import LLMConfig, Reply
    from tutor.test_command import main

    path = course / "cache" / "lectures" / "week1.html.md"
    path.parent.mkdir(parents=True)
    pages = [cache.Entry(i, f"1.{i}", "text", str(i), "Instance fields") for i in (1, 2)]
    path.write_text(cache.render("week1.html", pages), encoding="utf-8")
    _check_language(course)
    assert course_language(course) == "java"
    draft = _draft()
    item = dict(id=draft["metadata"]["id"], knowledge_point="Instance fields", lecture="week1",
                slides="1.1-1.2", framework="java", interface="function",
                type="implementation", notes="Test independent objects.", reason="Practice")
    replies = {"plan": {"items": [item]}, "generate": draft}

    def chat(config, messages, *, purpose, **kwargs):
        assert purpose in replies, messages[-1]["content"][-2500:]
        return Reply(json.dumps(replies[purpose]), 100, 100, 0.1, None)

    deps = Deps(workspace=course, batch_dir=course / "batches" / "demo",
                config=LLMConfig("m", "glm", "http://x/v1", "m"), chat=chat, language="java")
    planned = batch.plan_batch({"lectures": ["week1"], "count": 1}, deps)
    assert not planned["plan_problems"]
    chosen = profile_of(course).plan_item.model_validate(planned["plan"][0])
    final = build_item(deps).invoke({"item": chosen})
    assert final["outcome"] == "saved", final.get("failure")
    saved = deps.batch_dir / "exercises" / chosen.id
    assert (saved / "student.java").is_file()
    assert main([str(saved)]) == 1  # the skeleton compiles and fails the JUnit tests
    log = course / "attempts" / "attempts.jsonl"
    record = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert record["result"] == "failed" and record["code"].endswith(".java")


@pytest.mark.docker
def test_java_program_example_and_broken_mutant(course):
    """The Example runs main, and javac failures are errors rather than kills."""
    from tutor.graph.drafts import write_draft
    from tutor.graph.state import JavaExerciseDraft
    from tutor.validation.checks import mutant_verdict

    draft = _draft()
    draft["metadata"].update(interface="file", entry_point=["main"], constraints={})
    program = """import java.util.Scanner;
class Student {
    static String solve(Scanner input) {
        int value = input.nextInt();
        return Integer.toString(value + 1);
    }

    public static void main(String[] args) {
        System.out.println(solve(new Scanner(System.in)));
    }
}
"""
    # Assert both the pure calculation and its connection to stdin and stdout.
    tests = """import java.util.Scanner;
import org.junit.jupiter.api.Test;
import static org.junit.jupiter.api.Assertions.assertEquals;

class Checks {
    @Test void negative() { assertEquals("-3", Student.solve(new Scanner("-4"))); }
    @Test void positive() { assertEquals("5", Student.solve(new Scanner("4"))); }
}
"""
    question = """/*
# Next

## Task

Print the integer after the input number, which lies between -100 and 100.

## Example

```text
input   4
output  5
```
*/
"""
    draft.update(driver_java="", student_java=question + program.replace("value + 1", "0"),
                 reference_java=program, checks_java=tests,
                 oracle_py="def next_number(value):\n    return str(value + 1)\n",
                 test_oracle_py="""from tutor.testkit_java import build
from oracle import next_number

program = build()

def test_range():
    for value in [-100, -1, 0, 100]:
        assert program.run(stdin=str(value)).lines() == [next_number(value)]
""",
                 mutants=[dict(name=f"m0{i}_next", bug="wrong successor", replacements=[
                     dict(old="value + 1", new=expression)]) for i, expression in enumerate(
                         ["value", "value - 1", "Math.abs(value) + 1"], 1)])
    ex, sol, _ = write_draft(JavaExerciseDraft.model_validate(draft), draft["metadata"]["id"],
                             course / "program")
    exercise = load_exercise(ex, sol)
    report = validate(exercise)
    assert report.valid and report.result("ex").status.value == "ok", report.results
    # Check a separate, deliberately uncompilable candidate. Never change an answer.
    broken = sol / "broken.java"
    broken.write_text(program.replace("value + 1", "value +"), encoding="utf-8")
    assert mutant_verdict(exercise, broken, 30)[0] == "broken"


@pytest.mark.docker
def test_java_workshop_programs(course):
    """Run every complete Java lecture example using the course's isolated runner."""
    from test_example_lectures import JAVA_LECTURES, _blocks, _runs

    folder = course / "lecture-check"
    folder.mkdir()
    source, tests = folder / "demo.java", folder / "test_demo.py"
    for path in JAVA_LECTURES:
        blocks = _blocks(path)
        assert any(kind == "java" for kind, _ in blocks)
        for index, (kind, program) in enumerate(blocks):
            if kind != "java":
                continue
            runs = _runs(blocks, index)
            assert runs
            source.write_text(program, encoding="utf-8")
            # Compile once per block, then compare each displayed transcript.
            checks = ["from tutor.testkit_java import build", "program = build()"]
            for i, (given, stream, expected) in enumerate(runs):
                assert stream == "output"
                checks.extend([f"def test_run_{i}():",
                               f"    result = program.run(stdin={given!r})",
                               f"    assert result.lines() == {expected.splitlines()!r}"])
            tests.write_text("\n".join(checks), encoding="utf-8")
            result = run_pytest({"student.java": source, "test_student.py": tests})
            assert result.outcome.value == "passed", result.output


def test_java_hints_and_independent_readers(tmp_path):
    """A second author sees the driver but neither the tests nor the answer."""
    from tutor import heldout_writer
    from tutor.graph.drafts import write_draft
    from tutor.graph.state import JavaExerciseDraft
    from tutor.hint import llm_hint, rules
    from tutor.judge import teaching

    path = tmp_path / "cache" / "lectures" / "week1.html.md"
    path.parent.mkdir(parents=True)
    pages = [cache.Entry(i, f"1.{i}", "text", str(i), "Instance fields") for i in (1, 2)]
    path.write_text(cache.render("week1.html", pages), encoding="utf-8")
    draft = JavaExerciseDraft.model_validate(_draft())
    folder = tmp_path / "batch"
    name = draft.metadata.id
    write_draft(draft, name, folder)
    writer = heldout_writer.gather(folder, name, tmp_path)
    assert "Instance fields" in writer.slides
    assert set(writer.given) == {"driver.java"}
    assert not heldout_writer.c_code_problems(draft.reference_java, writer, frozenset())
    assert heldout_writer.c_code_problems("class Student {}", writer, frozenset())
    judge = teaching.gather(folder, name, tmp_path)
    assert judge.language == "java" and "class Student" in judge.reference
    error = "student.java:4: error: missing expression"
    hint = rules.first_rule("", error, {}, "learn", "java")
    assert hint.key == "javac" and "4" in hint.text
    prompt = llm_hint.user_prompt("</student>", "hint", {}, error, "java")
    assert prompt.count("</student>") == 1 and "<hints>hint</hints>" in prompt.replace("\n", "")
