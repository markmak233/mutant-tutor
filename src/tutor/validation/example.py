"""The question's Example against the reference: does the program print what the Example
shows for the input the Example gives? (docs/design/validation.md, rule `ex`; checks.py
makes its answer a line of the report.)

Why: the tests and the Example are written separately. A repair that corrects the tests'
expected values leaves the Example as it was, and a learner who compares their output with
the Example is then told a wrong thing by the question itself. No other rule reads the
Example (first seen 2026-12-07: an Example with the wrong number of spaces in a padded
line, in an exercise that passed every rule).

Scope: a whole program in a compiled language (C, C++) that reads standard input, whose
Example is one ```text block in one of the two shapes the hand-written examples use
(`parse`). Anything else is not applicable, never a failure: a function exercise's Example
is a call, not an input, and a shape this module cannot read says nothing about the
exercise.

How: the Example's input is given to the reference through a test file this module writes,
run like every rule's tests (`execution.run_pytest`: the course's container for a compiled
language), so no code runs outside the isolated runner. The comparison is in that test
file, with no import from this module: the image's copy of this package may be older.
"""

from __future__ import annotations

import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from tutor.execution import Outcome, run_pytest
from tutor.question import question_source
from tutor.validation.exercise import TEST_FILE, ExerciseFiles

# The name of the test file written for the run; test_student.py is left out of the run, so
# pytest collects this file alone.
EXAMPLE_TEST = "test_example.py"

# What `check` can say. FAIL alone would count against an exercise.
OK = "ok"
FAIL = "FAIL"
NOT_APPLICABLE = "n/a"
ERROR = "error"  # the run itself did not work (no verdict on the Example)


@dataclass(frozen=True)
class Example:
    """What a question's Example block shows: the program's standard input and the lines it
    prints for it."""

    stdin: str
    shown: tuple[str, ...]


@dataclass(frozen=True)
class Compared:
    """The check's answer for one exercise."""

    status: str  # OK, FAIL, NOT_APPLICABLE or ERROR
    detail: str  # one line: why
    duration_s: float = 0.0
    excerpt: str = ""  # on FAIL: the lines that differ, for whoever must fix the Example


# The Example section of a question: from its heading to the next `## ` heading or the end.
_SECTION = re.compile(r"^## Example[ \t]*\n(.*?)(?=^## |\Z)", re.S | re.M)
# A ```text block inside it. Other fences (a trace table is no fence) are not the example.
_BLOCK = re.compile(r"^```text[ \t]*\n(.*?)^```[ \t]*$", re.S | re.M)
# The aligned shape's label lines: the label, then the first line of its content after at
# least one space ("input   12 7", "output  3 8.33").
_LABELLED = re.compile(r"^(input|output)( +)(\S.*)$")


def parse(question: str) -> Example | str:
    """The Example a question shows, or, as a str, why it cannot be read.

    Two shapes are read, the ones the hand-written examples show a model:

        input                  input   12 7
        12 7                           6
        6                      output  3 8.33

        output
        3 8.33

    Left: the labels on lines of their own, one blank line before `output` (not part of the
    input). Right: each label opens its content, and the content's later lines are indented
    to the same column. Everything else (several blocks, other labels, a call in place of
    an input) is not read: a guess here would fail a good exercise.
    """
    section = _SECTION.search(question)
    if not section:
        return "the question has no Example section"
    blocks = _BLOCK.findall(section.group(1))
    if len(blocks) != 1:
        return f"the Example has {len(blocks)} text blocks, not one"
    lines = blocks[0].rstrip("\n").split("\n")
    if lines[0].rstrip() == "input":
        return _labels_alone(lines)
    if _LABELLED.match(lines[0]) and lines[0].startswith("input"):
        return _labels_aligned(lines)
    return "the Example does not start with an `input` line"


def _labels_alone(lines: list[str]) -> Example | str:
    """The first shape: `input`, the input's lines, `output`, the output's lines."""
    at = [i for i, line in enumerate(lines) if line.rstrip() == "output"]
    if len(at) != 1:
        return f"the Example has {len(at)} `output` lines, not one"
    given = lines[1:at[0]]
    # The blank line that separates the two parts belongs to neither.
    if given and not given[-1].strip():
        given = given[:-1]
    return _example(given, lines[at[0] + 1:])


def _labels_aligned(lines: list[str]) -> Example | str:
    """The second shape: `input   <first line>`, its later lines indented to the column the
    content starts in, then `output  <first line>` and its later lines likewise."""
    first = _LABELLED.match(lines[0])
    column = len(first.group(1)) + len(first.group(2))  # where the content starts
    parts: dict[str, list[str]] = {"input": [first.group(3)]}
    current = "input"
    for line in lines[1:]:
        labelled = _LABELLED.match(line)
        if labelled:
            label = labelled.group(1)
            if label in parts or len(label) + len(labelled.group(2)) != column:
                return "the Example's labels are not `input` then `output` in one column"
            parts[label] = [labelled.group(3)]
            current = label
        elif line.rstrip() == "output" and "output" not in parts:
            parts["output"] = []  # a program that prints nothing for this input
            current = "output"
        elif not line.strip():
            parts[current].append("")
        elif line.startswith(" " * column):
            parts[current].append(line[column:])
        else:
            return "a line of the Example is not indented to its content's column"
    if "output" not in parts:
        return "the Example has no `output` part"
    return _example(parts["input"], parts["output"])


def _example(given: list[str], shown: list[str]) -> Example:
    """An Example from its two parts' lines. The input ends with a line break when it has
    any line, as a file typed in an editor does; the shown lines are compared as
    `normalised` leaves them."""
    stdin = "\n".join(given) + "\n" if given else ""
    return Example(stdin, tuple(normalised(shown)))


def normalised(lines: list[str]) -> list[str]:
    """Lines as they are compared: no white space at a line's end and no empty lines at the
    end of the output, which a Markdown file does not keep reliably. Leading and inner
    spaces stay: a padded column is made of them."""
    kept = [line.rstrip() for line in lines]
    while kept and not kept[-1]:
        kept.pop()
    return kept


# The test file written for one exercise. It holds the comparison itself (the same rule as
# `normalised`, which a test keeps equal) and needs only the test kit, which every image of
# a compiled course has. `check=False`: the Example may show a run that ends with an error
# status; only what is printed is compared. A sanitizer's report still fails the run.
_TEST = '''\
"""Written by the validator (tutor.validation.example): the question's Example."""

from tutor.testkit_c import build

program = build({source!r})

STDIN = {stdin!r}
SHOWN = {shown!r}


def test_example_prints_what_the_question_shows():
    printed = [line.rstrip() for line in program.run(stdin=STDIN, check=False).lines()]
    while printed and not printed[-1]:
        printed.pop()
    assert printed == SHOWN, "\\n".join(differences(printed))


def differences(printed):
    """One line per place where the program's output is not the Example's."""
    found = []
    for number in range(max(len(printed), len(SHOWN))):
        ours = printed[number] if number < len(printed) else None
        theirs = SHOWN[number] if number < len(SHOWN) else None
        if ours == theirs:
            continue
        if theirs is None:
            found.append(f"line {{number + 1}}: the program prints {{ours!r}}, the Example "
                         "ends before it")
        elif ours is None:
            found.append(f"line {{number + 1}}: the Example shows {{theirs!r}}, the program "
                         "prints no such line")
        else:
            found.append(f"line {{number + 1}}: the Example shows {{theirs!r}}, the program "
                         f"prints {{ours!r}}")
    return found
'''

# pytest's `E` lines of a failure: the assertion's message, one line per difference.
_E_LINE = re.compile(r"^E +(?:AssertionError: )?(line \d+: .*)$", re.M)


def written_test(example: Example, source: str) -> str:
    """The text of the test file for `example`, building the program from `source`
    (student.c or student.cpp, which the reference is copied in as)."""
    # Java exposes the same stdin and lines interface, compiled by javac.
    template = _TEST.replace("testkit_c", "testkit_java") if source == "student.java" else _TEST
    return template.format(source=source, stdin=example.stdin, shown=list(example.shown))


def applies(ex: ExerciseFiles) -> Example | str:
    """The Example the check would run for `ex`, or, as a str, why it does not apply.
    Nothing is run: the validator asks this when it cannot run the check (the reference
    failed its tests), to tell "not applicable" from "skipped"."""
    if ex.compiled is None:
        return "Python: the Example is not run as a program's input"
    if ex.language == "sql":
        return "SQL examples use database fixtures, not standard input"
    if ex.metadata.get("interface") != "file":
        return "a function exercise: its Example is a call, not a program's input"
    question = question_source(ex.skeleton.read_text(encoding="utf-8"), ex.language)
    example = parse(question)
    return f"not read: {example}" if isinstance(example, str) else example


def check(ex: ExerciseFiles, timeout_s: float | None = None) -> Compared:
    """Compare the Example of `ex`'s question with what its reference prints.

    The question is read where it is written, the opening comment of the student's file
    (question.md is made from it). FAIL names each line that differs; the tests are not
    run here, so which side is wrong is for the caller to say (when rule 1 has passed, the
    tests agree with the reference, and the Example is the side to fix).
    """
    example = applies(ex)
    if isinstance(example, str):
        return Compared(NOT_APPLICABLE, example)
    with tempfile.TemporaryDirectory(prefix="tutor-example-") as tmp:
        # run_pytest copies files from paths, so the written test needs one of its own.
        test = Path(tmp) / EXAMPLE_TEST
        test.write_text(written_test(example, ex.student_file), encoding="utf-8")
        files = ex.run_files(ex.reference)
        files.pop(TEST_FILE, None)  # only the Example's test is collected
        files[EXAMPLE_TEST] = test
        run = run_pytest(files, ex.timeout_s if timeout_s is None else timeout_s,
                         ex.run_env, heavy=ex.heavy)
    if run.outcome is Outcome.PASSED:
        return Compared(OK, f"the reference prints the Example's {len(example.shown)} "
                            "line(s) for its input", run.duration_s)
    if run.outcome is Outcome.FAILED:
        differing = _E_LINE.findall(run.output)
        if differing:
            return Compared(FAIL, f"the Example differs from what the reference prints in "
                                  f"{len(differing)} line(s)", run.duration_s,
                            "\n".join(differing))
        # The program did not finish, or a sanitizer stopped it, on the Example's input.
        return Compared(FAIL, "the reference does not run on the Example's input",
                        run.duration_s, run.output[-1500:])
    return Compared(ERROR, f"the Example's run gave no verdict: {run.outcome.value}",
                    run.duration_s, run.output[-1500:])
