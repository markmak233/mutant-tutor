"""The Example check (tutor.validation.example): reading a question's Example block, and the
test file written for it. The run itself is checked on the hand-written examples under the
`docker` mark (a compiled program runs only in a container)."""

from __future__ import annotations

import pytest

from tutor.validation import example
from tutor.validation.example import Example, parse


def question(block: str, fence: str = "text") -> str:
    """A question with `block` as its Example, between the sections that surround it."""
    return (f"# Title\n\n## Output\n\nOne line.\n\n## Example\n\n```{fence}\n{block}\n```\n\n"
            "Some words after the block.\n\n## Constraints\n\n1. None.\n")


def test_labels_on_lines_of_their_own_are_read():
    # The blank line before `output` separates the parts and belongs to neither.
    read = parse(question("input\nridge 12\nlake 0\n\noutput\nlake 5 2.5\nridge 12 8.3"))
    assert read == Example("ridge 12\nlake 0\n", ("lake 5 2.5", "ridge 12 8.3"))


def test_labels_that_open_their_content_are_read():
    # The content's later lines are indented to the column it starts in.
    read = parse(question("input   4\n        10 20\n        30 5\n"
                          "output  average 16.25\n        above 20 30"))
    assert read == Example("4\n10 20\n30 5\n", ("average 16.25", "above 20 30"))


def test_spaces_inside_and_before_a_shown_line_are_kept():
    # A padded column is made of them; only a line's end is trimmed.
    read = parse(question("input\nrope 12.5\n\noutput\nrope         12.50  \n   x"))
    assert read.shown == ("rope         12.50", "   x")


def test_an_empty_line_inside_the_input_stays():
    read = parse(question("input\nridge  loop\n\nnorth\n\noutput\n2 ridge\n0\n1 north"))
    assert read.stdin == "ridge  loop\n\nnorth\n"


def test_an_empty_input_and_an_empty_output_are_read():
    assert parse(question("input\n\noutput\nno numbers")) == Example("", ("no numbers",))
    assert parse(question("input\n7\n\noutput")) == Example("7\n", ())
    assert parse(question("input   7\noutput")) == Example("7\n", ())


@pytest.mark.parametrize("text, says", [
    ("# Title\n\n## Task\n\nDo it.\n", "no Example section"),
    (question("values = {4, 9}\ngaps(values) = {5}"), "does not start with an `input` line"),
    (question("input:  7 3\n3 7 true"), "does not start with an `input` line"),
    (question("input\n1\n\noutput\n1\noutput\n2"), "2 `output` lines"),
    (question("input\n1 2"), "0 `output` lines"),
    (question("input   4\n   10 20\noutput  1"), "not indented"),
    (question("input   4\noutput 1"), "in one column"),
    (question("input   4\n        5"), "no `output` part"),
    (question("input\n1\n\noutput\n1", fence="bash"), "0 text blocks"),
])
def test_what_cannot_be_read_says_why(text, says):
    # Never a guess: an Example in another shape is left alone, with the reason.
    read = parse(text)
    assert isinstance(read, str)
    assert says in read


def test_two_blocks_are_not_an_example_to_run():
    text = question("input\n1\n\noutput\n1").replace(
        "Some words after the block.", "```text\nmore\n```")
    assert "2 text blocks" in parse(text)


def test_the_written_test_compares_as_normalised_does():
    """The test file holds the comparison itself (the image's copy of this package may be
    older): run here with a stand-in program, it accepts and refuses what `normalised`
    would, and names each differing line."""
    shown = Example("7\n", ("rope         12.50", "total"))
    source = example.written_test(shown, "student.cpp")
    assert "build('student.cpp')" in source

    def outcome(printed: str) -> str | None:
        # The stand-in for tutor.testkit_c.build: a program that prints `printed`.
        class Run:
            def lines(self):
                return printed.splitlines()

        class Program:
            def run(self, stdin, check):
                assert (stdin, check) == ("7\n", False)
                return Run()

        scope: dict = {}
        code = source.replace("from tutor.testkit_c import build", "")
        exec(compile(code, "test_example.py", "exec"), {"build": lambda _: Program()}, scope)  # noqa: S102
        try:
            # The function reads the module's names, so they are given as its globals.
            scope["test_example_prints_what_the_question_shows"].__globals__.update(scope)
            scope["test_example_prints_what_the_question_shows"]()
        except AssertionError as e:
            return str(e)
        return None

    assert outcome("rope         12.50\ntotal\n") is None
    assert outcome("rope         12.50   \ntotal\n\n\n") is None  # line ends, last lines
    assert outcome("rope      12.50\ntotal\n") == (
        "line 1: the Example shows 'rope         12.50', the program prints "
        "'rope      12.50'")
    assert "line 3: the program prints 'more', the Example ends before it" in outcome(
        "rope         12.50\ntotal\nmore\n")
    assert "line 2: the Example shows 'total', the program prints no such line" in outcome(
        "rope         12.50\n")
