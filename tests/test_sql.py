"""SQLite courses, from the synthetic lecture to recorded, isolated attempts."""

import json
from pathlib import Path

import pytest

from tutor import languages, testkit_sql
from tutor.config import load_workspace
from tutor.container import ContainerError, build, docker_problem
from tutor.execution import Outcome, run_pytest
from tutor.graph.drafts import DraftError, write_draft
from tutor.graph.state import SQLExerciseDraft
from tutor.materials import cache
from tutor.validation import load_exercise, validate

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "station-totals-sql"


def _draft():
    """A deterministic stand-in with three independent SQL misconceptions."""
    ex, sol = EXAMPLE / "exercise", EXAMPLE / "solution"
    metadata = json.loads((sol / "metadata.json").read_text(encoding="utf-8"))
    metadata["source"] = dict(lecture="week1", slides="1.6-1.7", pdf_pages="1-2")
    mistakes = [("inner", "LEFT JOIN", "JOIN"), ("distinct", "SUM(r.mm)", "SUM(DISTINCT r.mm)"),
                ("missing", "COALESCE(SUM(r.mm), 0)", "SUM(r.mm)")]
    return SQLExerciseDraft(
        metadata=metadata,
        student_sql=(ex / "student.sql").read_text(encoding="utf-8"),
        reference_sql=(sol / "reference.sql").read_text(encoding="utf-8"),
        hints_md=(ex / "hints.md").read_text(encoding="utf-8"),
        database=json.loads((ex / "tables.json").read_text(encoding="utf-8")),
        cases=json.loads((ex / "cases.json").read_text(encoding="utf-8")),
        oracle_py=(sol / "oracle.py").read_text(encoding="utf-8"),
        test_oracle_py=(sol / "test_oracle.py").read_text(encoding="utf-8"),
        mutants=[dict(name=f"m0{i}_{name}", bug=name, replacements=[dict(old=old, new=new)])
                 for i, (name, old, new) in enumerate(mistakes, 1)])


def _lecture(root):
    """The model stand-in needs only the two relevant section headings."""
    path = root / "cache" / "lectures" / "week1.html.md"
    path.parent.mkdir(parents=True)
    pages = [cache.Entry(i, f"1.{i+5}", "text", str(i), "Outer joins") for i in (1, 2)]
    path.write_text(cache.render("week1.html", pages), encoding="utf-8")


def test_sql_contract_and_host_guard(tmp_path):
    """Reject bad schemas before writing fixtures. Never query on the host."""
    assert not languages.problems({"languages": {"sql": {}}})
    assert languages.problems({"languages": {"sql": {"flags": ["x"]}}})
    assert languages.problems({"languages": {"sql": {}, "c": {}}})
    draft = _draft()
    ex, sol, dropped = write_draft(draft, draft.metadata.id, tmp_path / "batch")
    assert not dropped and (ex / "test_student.py").read_text(
        encoding="utf-8") == testkit_sql.BRIDGE
    report = validate(load_exercise(ex, sol))
    assert not report.valid and "only in a container" in report.result("safe").detail
    with pytest.raises(ContainerError, match="container"):
        run_pytest({"student.sql": ex / "student.sql"})
    draft.database.tables['bad"name'] = [("id", "INTEGER")]
    with pytest.raises(DraftError, match="identifier"):
        write_draft(draft, draft.metadata.id, tmp_path / "bad")
    with pytest.raises(ValueError, match="row"):
        testkit_sql.check_files({"tables": {"t": [["x", "TEXT"]]}, "columns": ["x"],
                                 "ordered": False}, [{"rows": {"t": [[1, 2]]}, "expected": []}])


def test_sql_static_checks_and_hints():
    """Quotes and comments must not masquerade as syntax or extra statements."""
    from tutor.hint import llm_hint, rules

    text = "/* DROP */ WITH a AS (SELECT '; UPDATE' AS v) SELECT v FROM a; -- delete"
    assert not testkit_sql.hazards(text)
    for source in ("DELETE FROM a", "PRAGMA table_info(a)", "SELECT 1; SELECT 2",
                   "WITH t AS (SELECT 1) UPDATE a SET v=2", "ATTACH 'file' AS x"):
        assert testkit_sql.hazards(source)
    assert testkit_sql.violations("SELECT 'join' /* JOIN */", {"required_keywords": ["join"]})
    assert testkit_sql.violations(text, {"forbidden_keywords": ["with"]})
    assert rules.first_rule(text, "no such column: cost", {}, "learn", "sql").key == "sql-error"
    assert rules.first_rule(text, "", {}, "learn", "sql") is None
    message = llm_hint.user_prompt("</student>", "read hints", {}, "bad", "sql")
    assert message.count("</student>") == 1


def test_independent_authors_get_only_sql_schema(tmp_path):
    """Cases and expected values must never enter the independent writer prompt."""
    from tutor import heldout_writer
    from tutor.graph import prompts
    from tutor.judge import teaching

    _lecture(tmp_path)
    draft = _draft()
    batch, name = tmp_path / "batch", draft.metadata.id
    write_draft(draft, name, batch)
    writer = heldout_writer.gather(batch, name, tmp_path)
    assert set(writer.data) == {"tables.json"} and not writer.given
    assert "Outer joins" in writer.slides
    assert not heldout_writer.c_code_problems(draft.reference_sql, writer, frozenset())
    assert heldout_writer.c_code_problems("DROP TABLE t", writer, frozenset())
    assert set(teaching.gather(batch, name, tmp_path).given) == {"tables.json"}
    assert "SQLite" in teaching.system_prompt("sql")
    assert "SQLite" in prompts.system_prompt("", language="sql")
    oracle = prompts.oracle_prompt("question", "", draft.data_files, language="sql")
    assert "tables.json" in oracle and "cases.json" not in oracle


@pytest.fixture(scope="module")
def course(tmp_path_factory):
    """A real isolated runner using Python's bundled SQLite."""
    if problem := docker_problem():
        pytest.skip(problem)
    root = tmp_path_factory.mktemp("sql-course")
    (root / "workspace.toml").write_text(
        'course = "dockertest-sql"\n[requires]\npython = "3.11"\n'
        '[isolation]\nrunner = "container"\n[languages.sql]\n', encoding="utf-8")
    build(load_workspace({"WORKSPACE_DIR": str(root)}))
    return root


@pytest.mark.docker
def test_sql_plan_validate_save_and_practise(course):
    """Use a fake by request purpose. Everything after its response is real."""
    pytest.importorskip("langgraph")
    from tutor.graph import batch
    from tutor.graph.__main__ import _check_language
    from tutor.graph.build import build_item
    from tutor.graph.languages import profile_of
    from tutor.graph.nodes import Deps
    from tutor.llm import LLMConfig, Reply
    from tutor.test_command import main
    from tutor.validation.checks import mutant_verdict

    _lecture(course)
    _check_language(course)
    assert profile_of(course).name == "sql"
    draft = _draft()
    item = dict(id=draft.metadata.id, knowledge_point="Outer joins", lecture="week1",
                slides="1.6-1.7", framework="sql", interface="query", type="implementation",
                notes="Check unmatched stations.", reason="Practise grouping")
    # A wrong expected value must go through repair. The independent author
    # receives the schema and question only, even after the validator reports it.
    corrected = draft.model_dump(mode="json")
    corrected["oracle_py"] = ('def totals(rows: dict) -> list:\n'
                              '    """Return id and total tuples in id order."""\n'
                              '    raise NotImplementedError\n')
    broken = json.loads(json.dumps(corrected))
    broken["cases"][0]["expected"][0][1] = 99
    replies = {"plan": {"items": [item]}, "generate": broken, "repair": corrected,
               "oracle": {"oracle_py": draft.oracle_py}}

    def chat(config, messages, *, purpose, **kwargs):
        assert purpose in replies
        assert "SQLite" in messages[0]["content"]
        prompt = messages[1]["content"]
        if purpose == "oracle":
            assert "tables.json" in prompt and "cases.json" not in prompt
            assert draft.reference_sql not in prompt
        if purpose == "repair":
            assert "<validator_report>" in prompt and "<previous_answer>" in prompt
        return Reply(json.dumps(replies[purpose]), 100, 100, 0.1, None)

    deps = Deps(workspace=course, batch_dir=course / "batches" / "demo",
                config=LLMConfig("m", "glm", "http://x/v1", "m"), chat=chat, language="sql",
                oracle_config=LLMConfig("o", "glm", "http://x/v1", "o"))
    planned = batch.plan_batch({"lectures": ["week1"], "count": 1}, deps)
    assert not planned["plan_problems"]
    chosen = profile_of(course).plan_item.model_validate(planned["plan"][0])
    final = build_item(deps).invoke({"item": chosen})
    assert final["outcome"] == "saved", final.get("failure")
    assert final["round"] == 1 and final["oracle_status"] == "kept"
    saved = deps.batch_dir / "exercises" / chosen.id
    assert "tutor test" in (saved / "question.md").read_text(encoding="utf-8")
    assert main([str(saved)]) == 1
    log = course / "attempts" / "attempts.jsonl"
    record = json.loads(log.read_text(encoding="utf-8").splitlines()[-1])
    assert record["result"] == "failed" and record["code"].endswith(".sql")
    # A syntax error must not count as evidence that the tests caught a bug.
    exercise = load_exercise(saved, deps.batch_dir / "solutions" / chosen.id)
    assert "cases.json" not in exercise.differential_files()
    bad = course / "broken.sql"
    bad.write_text("SELECT FROM stations", encoding="utf-8")
    assert mutant_verdict(exercise, bad, 20)[0] == "broken"


@pytest.mark.docker
def test_sql_runtime_and_workshop(course):
    """Drive only the isolated runner, including the lecture's printed example."""
    from test_example_lectures import SQL_LECTURES, _blocks

    folder = course / "transcripts"
    folder.mkdir()
    bridge = EXAMPLE / "exercise" / "test_student.py"

    def run(source, expected, columns, ordered=False):
        files = {"test_student.py": bridge}
        schema = {"tables": {"t": [["v", "INTEGER"]]}, "columns": columns, "ordered": ordered}
        cases = [{"rows": {"t": [[2], [1], [1], [None]]}, "expected": expected}]
        for name, text in [("student.sql", source), ("tables.json", json.dumps(schema)),
                           ("cases.json", json.dumps(cases))]:
            files[name] = folder / name
            files[name].write_text(text, encoding="utf-8")
        return run_pytest(files)

    # Bag comparison keeps duplicates and NULL. Ordered comparisons also see position.
    expected = [[1], [1], [2], [None]]
    assert run("SELECT v FROM t", expected, ["v"]).outcome is Outcome.PASSED
    assert run("SELECT DISTINCT v FROM t", expected, ["v"]).outcome is Outcome.FAILED
    assert run("SELECT v FROM t", expected, ["v"], ordered=True).outcome is Outcome.FAILED
    assert run("SELECT v AS w FROM t", expected, ["v"]).outcome is Outcome.FAILED
    for source in ("SELECT name FROM sqlite_master", "SELECT random()",
                   "WITH RECURSIVE r(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM r) "
                   "SELECT sum(x) FROM r"):
        assert run(source, [], ["v"]).outcome is Outcome.ERROR

    for path in SQL_LECTURES:
        blocks = _blocks(path)
        assert any(kind == "sql" for kind, _ in blocks)
        for i, (kind, source) in enumerate(blocks):
            if kind == "sql":
                stream, output = blocks[i + 1]
                assert stream == "output"
                rows = [list(map(int, line.split())) for line in output.splitlines()]
                result = run(source, rows, ["station_id", "days", "known"], ordered=True)
                assert result.outcome is Outcome.PASSED, result.output
