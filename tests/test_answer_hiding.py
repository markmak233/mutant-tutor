"""Hand-calculation batches hide their tests' expected values in temporary-copy runs.

The batch's pytest.ini hides them from an IDE run; `tutor test` and `tutor.hint` run in a
temp copy without it, so they ask tutor.answer_hiding and hide the values themselves.
Synthetic batches only; no Docker (the runner is a stand-in) and no model.
"""

import json

import pytest
from test_hint import TESTS, batch

from tutor.answer_hiding import HIDE_ANSWERS_OPTION, hides_answers
from tutor.attempt_records import Tally
from tutor.attempt_transport import AttemptEvents, LearnerData
from tutor.execution import LearnerOptions, Outcome, RunResult
from tutor.hint.__main__ import hint_for
from tutor.test_command import main

# The pipeline's own file (graph/batch.ANSWER_HIDING_INI), copied so this test does not
# need the generation extra.
HIDING_INI = ("[pytest]\n# Hand-calculation batch: a traceback or summary would print "
              "the right numbers.\naddopts = --tb=no -rN -v\n")


def exercise_in(tmp_path):
    """An empty exercise folder laid out as batches/<batch>/exercises/<exercise>."""
    exercise = tmp_path / "batches" / "b" / "exercises" / "e"
    exercise.mkdir(parents=True)
    return exercise


def test_the_batch_pytest_ini_marks_a_hand_calculation_batch(tmp_path):
    exercise = exercise_in(tmp_path)
    assert not hides_answers(exercise)
    (exercise.parent.parent / "pytest.ini").write_text(HIDING_INI, encoding="utf-8")
    assert hides_answers(exercise)


def test_an_owner_ini_without_tb_no_does_not(tmp_path):
    exercise = exercise_in(tmp_path)
    (exercise.parent.parent / "pytest.ini").write_text("[pytest]\naddopts = -v\n",
                                                       encoding="utf-8")
    assert not hides_answers(exercise)
    # Not a pytest.ini at all: read as not asking, never an error.
    (exercise.parent.parent / "pytest.ini").write_text("not = [an ini", encoding="utf-8")
    assert not hides_answers(exercise)


@pytest.mark.parametrize("value, hidden", [(True, True), ("true", True), (False, False)])
def test_run_json_hide_answers_marks_it_too(tmp_path, value, hidden):
    exercise = exercise_in(tmp_path)
    draft = tmp_path / "batches" / ".drafts" / "b"
    draft.mkdir(parents=True)
    (draft / "run.json").write_text(json.dumps({"settings": {"hide_answers": value}}),
                                    encoding="utf-8")
    assert hides_answers(exercise) is hidden


@pytest.mark.parametrize("verbosity, last", [(0, ["-v"]), (2, ["-v", "-v"]), (-1, ["-q"])])
def test_hidden_learner_runs_leave_tracebacks_and_the_summary_out(verbosity, last):
    args = LearnerOptions("student.py", None, verbosity, hide_answers=True).arguments()
    assert "--tb=no" in args and "-rN" in args
    assert HIDE_ANSWERS_OPTION in args and "--capture=fd" in args
    assert args[args.index("-rN") + 1:] == last
    # A code batch keeps pytest's tracebacks: they are its feedback.
    assert "--tb=no" not in LearnerOptions("student.py").arguments()


def test_tutor_test_hides_answers_in_a_hand_calculation_batch(tmp_path, capsys):
    exercise = exercise_in(tmp_path)
    (tmp_path / "workspace.toml").write_text(
        'course = "demo"\n[requires]\npython = "3.11"\n[isolation]\nrunner = "container"\n',
        encoding="utf-8")
    (exercise / "student.py").write_text("TOTAL = None\n", encoding="utf-8")
    (exercise / "test_student.py").write_text("def test_TOTAL():\n    assert False\n",
                                              encoding="utf-8")
    (exercise.parent.parent / "pytest.ini").write_text(HIDING_INI, encoding="utf-8")
    seen = []

    def run(files, timeout, env, *, learner, on_output):
        """Records the options the command chose; the batch ini is not among the files."""
        seen.append(learner.hide_answers)
        assert "pytest.ini" not in files
        return RunResult(Outcome.FAILED, 1, 0.1, "", learner=LearnerData(
            b"TOTAL = None\n", ".py", AttemptEvents(Tally(failed=1), 1)))

    assert main([str(exercise)], run_tests=run) == 1
    assert seen == [True]
    assert "no expected values" in capsys.readouterr().out


def test_a_hint_in_a_hand_calculation_batch_names_the_tests_not_the_values(tmp_path):
    # Fails only test_example (assert 0 == 6), which no mutant does: the last layer.
    only_example = "def total(xs):\n    return 0 if len(xs) == 3 else sum(xs)\n"
    shown = hint_for(batch(tmp_path / "a", only_example), say=lambda _: None)
    assert "== 6" in shown.text  # a code batch shows the first error
    exercise = batch(tmp_path / "b", only_example)
    (exercise.parent.parent / "pytest.ini").write_text(HIDING_INI, encoding="utf-8")
    # Pytest puts the automatic ID `[6]` in the failure header before the traceback.
    parametrized = TESTS.replace("def test_example():", (
        '@pytest.mark.parametrize("expected", [6])\ndef test_example(expected):'))
    (exercise / "test_student.py").write_text(
        "import pytest\n" + parametrized.replace(" == 6", " == expected"), encoding="utf-8")
    hidden = hint_for(exercise, say=lambda _: None)
    assert hidden.layer == "none" and "test_example" in hidden.text
    assert "6" not in hidden.text.replace("test_example", "")
