"""question.md: the question in student.py's docstring, as Markdown."""

import json
from pathlib import Path

import pytest

from tutor.question import align_tables, main, question_markdown, run_block, write_question

QUESTION = '''"""Average temperature per station with Spark SQL

Concept:
A DataFrame becomes queryable by name only after createOrReplaceTempView.

Task:
Implement average_by_station_sql(spark, readings, min_readings).

Input:  spark      a SparkSession
        readings   a DataFrame (station, temperature)
Example (min_readings = 2):
    input   [("s1", 10.0), ("s1", 20.0)]

    output  [("s1", 15.0)]
Constraints:
- Use spark.sql; no groupBy,
  no agg.
Keep a combiner: a sentence with a colon stays a sentence.
input:  [1, 2]
output: [3]
Run the tests:    pytest test_student.py
"""

def average_by_station_sql(spark, readings, min_readings):
    raise NotImplementedError
'''


def test_labels_become_headings_and_only_examples_and_commands_code_blocks():
    md = question_markdown(QUESTION)
    assert md.startswith("# Average temperature per station with Spark SQL\n")
    for heading in ("Concept", "Task", "Input", "Example (min_readings = 2)", "Constraints",
                    "Run the tests"):
        assert f"\n## {heading}\n" in md
    # outside Example and Run, indented text is plain lines, not a code block
    assert "spark      a SparkSession  \nreadings   a DataFrame" in md
    assert md.count("```text") == 1  # the example only
    # one code block across the blank line inside the indented example
    assert '```text\ninput   [("s1", 10.0), ("s1", 20.0)]\n\noutput  [("s1", 15.0)]\n```' in md
    assert "- Use spark.sql; no groupBy,  \nno agg." in md  # a wrapped list item, not code
    assert "## Keep a combiner" not in md
    # unindented lines keep their line breaks instead of running together
    assert "input:  [1, 2]  \noutput: [3]" in md
    assert "`pytest test_student.py`" in md


def test_no_docstring_or_broken_code_gives_no_question():
    assert question_markdown("def f():\n    pass\n") == ""
    assert question_markdown('"""Half\n') == ""


def test_a_batch_gets_question_md_from_student_py_or_the_skeleton(tmp_path):
    for exercise_id, student in (("a", QUESTION), ("b", "def broken(:\n")):
        (tmp_path / "exercises" / exercise_id).mkdir(parents=True)
        (tmp_path / "exercises" / exercise_id / "student.py").write_text(student, encoding="utf-8")
        (tmp_path / "solutions" / exercise_id).mkdir(parents=True)
        (tmp_path / "solutions" / exercise_id / "skeleton.py").write_text('"""B question"""\n',
                                                                          encoding="utf-8")
    assert main([str(tmp_path)]) == 0
    question_a = tmp_path / "exercises" / "a" / "question.md"
    assert question_a.read_text(encoding="utf-8").startswith("# Average")
    # the owner's half-edited student.py does not parse: the skeleton's question is used
    assert (tmp_path / "exercises" / "b" / "question.md").read_text(encoding="utf-8").startswith(
        "# B question\n")


def test_how_to_run_names_the_exercise_folder(tmp_path):
    outside = tmp_path / "batches" / "b1" / "exercises" / "sum-list"
    block = run_block(outside)
    assert f'cd "{outside.resolve()}"' in block  # a workspace exercise: its absolute path
    assert "pytest test_student.py" in block and "python -m tutor.hint" in block
    assert "`hints.md` in this folder" in block  # never left to the model to mention
    inside = Path(__file__).resolve().parents[1] / "examples" / "station-average-rdd" / "exercise"
    assert 'cd "examples/station-average-rdd/exercise"' in run_block(inside)  # never absolute


# A plain-layout question of a file-level Spark program: its command stands in the text.
FILE_QUESTION = '''"""Station totals

Task:
    Write the totals of every station to the output directory.

Run it yourself:  python student.py sample_input sample_output 3   (output must not exist)
Run the tests:    pytest test_student.py
"""
import sys

if __name__ == "__main__":
    print(sys.argv[1], sys.argv[2], sys.argv[3])
'''


def how_to_run(tmp_path, source, metadata=None):
    """The "How to run" part of the question.md written for `source`."""
    assert write_question(source, tmp_path, location=tmp_path, metadata=metadata)
    return (tmp_path / "question.md").read_text(encoding="utf-8").split("## How to run")[1]


def test_how_to_run_shows_the_command_the_question_gives_not_a_bare_one(tmp_path):
    """A file-level program needs its input and output named; the bare command printed a
    usage line or failed (16 exercises of the first four batches, found 2026-12-05)."""
    block = how_to_run(tmp_path, FILE_QUESTION, {"interface": "file"})

    assert "\npython student.py sample_input sample_output 3\n" in block
    assert "python student.py   " not in block and "(output must not exist)" not in block
    assert "pytest test_student.py      # the tests\n" in block  # the tests' line as before


def test_the_commands_are_read_as_written_each_once():
    from tutor.question import program_commands

    assert program_commands(
        "for this exercise. Run: python student.py sample_input out 3\n"
        "    cat sample_input/a.txt | python student.py map | sort -k1,1 | python student.py "
        "reduce\n"
        "Use `python student.py sample_input --jobconf myjob.settings.k=3` to try it.\n"
        "Again: python student.py sample_input out 3\n"
        "Run it yourself:  python student.py (prints the result for the example above).\n"
        "python is a language, student.py a file.\n") == [
            "python student.py sample_input out 3",
            "cat sample_input/a.txt | python student.py map | sort -k1,1 | python student.py "
            "reduce",
            "python student.py sample_input --jobconf myjob.settings.k=3",
            "python student.py"]


def test_a_command_with_placeholders_is_shown_as_a_comment(tmp_path):
    """Pasted as it is, a shell would take <input_dir> for a file to read from."""
    source = FILE_QUESTION.replace("sample_input sample_output 3", "<input_dir> <output_dir>")
    block = how_to_run(tmp_path, source, {"interface": "file"})

    assert ("\n# python student.py <input_dir> <output_dir>   (put real paths for the <...>)\n"
            in block)


def test_a_program_that_takes_arguments_and_names_no_command_gets_a_note(tmp_path):
    """Both layouts: no bare `python student.py` for a program that cannot run bare."""
    from tutor.question import NEEDS_ARGUMENTS

    plain = '"""Totals\n\nTask:\n    Write the totals.\n"""\nimport sys\nprint(sys.argv[1])\n'
    markdown = 'r"""# Totals\n\n## Task\n\nWrite the totals.\n"""\n'
    for source, metadata in ((plain, None), (markdown, {"interface": "file"})):
        block = how_to_run(tmp_path, source, metadata)
        assert NEEDS_ARGUMENTS + "\n" in block and "\npython student.py" not in block


def test_a_function_exercise_keeps_the_bare_command_in_both_layouts(tmp_path):
    markdown = 'r"""# Add\n\n## Task\n\nAdd them.\n"""\n'
    for source in (QUESTION, markdown):
        block = how_to_run(tmp_path, source, {"interface": "function"})
        assert "\npython student.py           # the program\n" in block


def test_a_run_sections_commands_stay_as_written_in_the_markdown_layout(tmp_path):
    """"## Run" is the model's own command for a file-level exercise: moved, never changed,
    and no note beside it."""
    from tutor.question import NEEDS_ARGUMENTS

    source = ('r"""# Totals\n\n## Task\n\nWrite the totals.\n\n## Run\n\n```bash\n'
              'rm -rf out && python student.py sample_input out\n```\n"""\n')
    block = how_to_run(tmp_path, source, {"interface": "file"})

    assert "\nrm -rf out && python student.py sample_input out\n" in block
    assert NEEDS_ARGUMENTS not in block


def test_the_examples_how_to_run_is_what_the_code_writes_now(tmp_path):
    """The repository's eleven examples keep their committed "How to run", line for line."""
    from tutor import compiled

    examples = Path(__file__).resolve().parents[1] / "examples"
    checked = 0
    for exercise in sorted(examples.glob("station-*/exercise")):
        metadata = json.loads((exercise.parent / "solution" / "metadata.json").read_text(
            encoding="utf-8"))
        found = compiled.get(metadata.get("language"))
        suffix = found.suffix if found else ".py"
        out = tmp_path / exercise.parent.name
        out.mkdir()
        assert write_question((exercise / f"student{suffix}").read_text(encoding="utf-8"),
                              out, location=exercise, metadata=metadata)
        written = (out / "question.md").read_text(encoding="utf-8").split("## How to run")[1]
        committed = (exercise / "question.md").read_text(encoding="utf-8")
        assert written == committed.split("## How to run")[1], exercise.parent.name
        checked += 1
    assert checked == 11


def test_a_draft_question_has_no_how_to_run(tmp_path):
    write_question(QUESTION, tmp_path)
    assert "How to run" not in (tmp_path / "question.md").read_text(encoding="utf-8")
    write_question(QUESTION, tmp_path, location=tmp_path)
    assert "## How to run" in (tmp_path / "question.md").read_text(encoding="utf-8")



# --- the Markdown layout (docs/design/validation.md, "question.md format") ------------------------

MARKDOWN = 'r"""' + r"""# Count the bits

## Concept

### Why it is needed

Counting needs $O(\log n)$ bits.

```text
## not a heading inside a code block
```

## Task

Implement `count(bits)`.

## Slides

Lecture 2, slides 2.4-2.5.

## Run

```bash
python student.py sample_input out
pytest test_student.py
```

`sample_input/` holds the example.
""" + '"""\n\ndef count(bits):\n    raise NotImplementedError\n'
METADATA = {"source": {"lecture": "Lecture 2", "slides": "2.4-2.5"},
            "type": "implementation", "difficulty": "easy"}


@pytest.mark.parametrize("slides, shown", [
    ("p.12-p.13", "PDF pages 12-13"),  # a lecture that prints no slide numbers
    ("p.4", "PDF pages 4"),
    ("p.16, p.15", "PDF pages 16, 15"),
    ("p.1-1.3", "slides p.1-1.3"),  # a footer in it: slides, as written
    ("2.4-2.5", "slides 2.4-2.5"),
])
def test_pdf_pages_are_not_called_slides_under_the_title(tmp_path, slides, shown):
    metadata = {**METADATA, "source": {"lecture": "Lecture 2", "slides": slides}}
    write_question(MARKDOWN, tmp_path, location=tmp_path, metadata=metadata, mode="learn")
    md = (tmp_path / "question.md").read_text(encoding="utf-8")
    assert f"> **Lecture 2** · {shown} · learn mode" in md


def test_the_markdown_layout_gets_its_frame_from_code(tmp_path):
    write_question(MARKDOWN, tmp_path, location=tmp_path, metadata=METADATA, mode="learn")
    md = (tmp_path / "question.md").read_text(encoding="utf-8")

    assert md.startswith("# Count the bits\n\n"
                         "> **Lecture 2** · slides 2.4-2.5 · learn mode · implementation · easy\n")
    assert ("**Contents:** [Concept](#concept) · [Task](#task) · [Slides](#slides) · "
            "[How to run](#how-to-run)") in md
    assert "$O(\\log n)$" in md  # the raw docstring kept the backslash
    assert "## not a heading inside a code block" in md
    # Rules: after the contents, after Concept, before "How to run"; Run folded into it.
    assert md.count("\n---\n") == 3 and "## Run" not in md
    assert ("pytest test_student.py      # the tests\npython student.py sample_input out\n```"
            in md)
    assert "`sample_input/` holds the example." in md.split("## How to run")[1]


def test_a_markdown_draft_has_no_how_to_run_and_works_without_metadata():
    md = question_markdown(MARKDOWN)
    assert md.startswith("# Count the bits\n\n**Contents:** [Concept](#concept)")
    assert "How to run" not in md


def test_the_examples_question_md_matches_their_student_py():
    """question.md is rendered from student.py (student.c, student.cpp): a change to one
    without the other fails."""
    from tutor.languages import student_path

    root = Path(__file__).resolve().parents[1] / "examples"
    for example in sorted(p for p in root.iterdir() if (p / "exercise").is_dir()):
        exercise = example / "exercise"
        metadata = json.loads((example / "solution" / "metadata.json").read_text(encoding="utf-8"))
        student = student_path(exercise)  # the one student file the folder holds
        rendered = exercise / "question.md"
        before = rendered.read_text(encoding="utf-8")
        write_question(student.read_text(encoding="utf-8"), exercise,
                       location=exercise, metadata=metadata, mode="learn")
        try:
            assert rendered.read_text(encoding="utf-8") == before, example.name
        finally:
            rendered.write_text(before, encoding="utf-8")


def test_new_container_questions_recommend_the_learner_command(tmp_path):
    """Only rendered guidance changes; no existing answer or saved question is rewritten."""
    from tutor.question import markdown_run_block

    (tmp_path / "workspace.toml").write_text(
        'course = "demo"\n[isolation]\nrunner = "container"\n', encoding="utf-8")
    location = tmp_path / "batches" / "b" / "exercises" / "e"
    for rendered in (run_block(location), markdown_run_block(location)):
        assert "tutor test" in rendered and "Docker running" in rendered
        assert "run on the host and need its toolchain" in rendered



def test_a_formulas_bar_in_a_table_row_does_not_split_the_cell():
    doc = ('r"""# Sizes\n\n## Input\n\n| Parameter | Meaning |\n|---|---|\n'
           '| `m` | items, $m = |S|$ |\n\nOutside a table $|S|$ stays.\n"""\n')
    md = question_markdown(doc)
    assert "| `m` | items, $m = \\vert S\\vert $ |" in md
    assert "Outside a table $|S|$ stays." in md


def test_a_c_questions_run_line_uses_the_courses_flags_and_the_driver(tmp_path):
    """With no "## Run" section, a C question's run line compiles as the course does
    ([languages.c] flags), with driver.c in a function exercise."""
    from tutor.question import c_run_command

    (tmp_path / "workspace.toml").write_text('course = "x"\n[languages.c]\nflags = ["-Wall", '
                                             '"-std=c99"]\n', encoding="utf-8")
    whole = tmp_path / "batches" / "b" / "exercises" / "whole"
    function = tmp_path / "batches" / "b" / "exercises" / "function"
    whole.mkdir(parents=True)
    function.mkdir(parents=True)
    (function / "driver.c").write_text("int main(void) { return 0; }\n", encoding="utf-8")

    assert c_run_command(whole, {"interface": "file"}) == (
        "cc -Wall -std=c99 student.c -o program && ./program")
    assert c_run_command(function, {"interface": "function"}) == (
        "cc -Wall -std=c99 student.c driver.c -o program && ./program")
    # Outside a course (the repo's examples): testkit_c's defaults.
    assert c_run_command(tmp_path.parent, None).startswith("cc -std=c11 -Wall student.c ")


def test_a_c_exercise_of_several_files_names_each_c_file_to_compile(tmp_path):
    """A given module beside driver.c must be on the command, or the program does not link;
    a header never is. student.c first, driver.c next, the rest in name order."""
    from tutor.question import c_run_command

    for name in ("student.c", "driver.c", "units.c", "format.c", "units.h", "student.h",
                 "test_student.py"):
        (tmp_path / name).write_text("", encoding="utf-8")
    # A folder inside the exercise (sample data) is not searched.
    (tmp_path / "sample").mkdir()
    (tmp_path / "sample" / "old.c").write_text("", encoding="utf-8")

    assert c_run_command(tmp_path, {"interface": "function"}) == (
        "cc -std=c11 -Wall student.c driver.c format.c units.c -o program && ./program")


def test_a_cpp_questions_run_line_uses_cpps_compiler_files_and_flags(tmp_path):
    """The metadata's language picks the compiler, the files' suffix and the table of flags:
    a C++ exercise is compiled by c++ from its .cpp files, and C's flags are not its own."""
    from tutor.question import c_run_command, write_question

    (tmp_path / "workspace.toml").write_text(
        'course = "x"\n[languages.c]\nflags = ["-std=c99"]\n', encoding="utf-8")
    exercise = tmp_path / "batches" / "b" / "exercises" / "trip"
    exercise.mkdir(parents=True)
    for name in ("student.cpp", "driver.cpp", "units.cpp", "student.h", "legacy.c"):
        (exercise / name).write_text("", encoding="utf-8")
    cpp = {"language": "cpp", "interface": "function"}

    assert c_run_command(exercise, cpp) == (
        "c++ -std=c++17 -Wall student.cpp driver.cpp units.cpp -o program && ./program")
    (tmp_path / "workspace.toml").write_text(
        'course = "x"\n[languages.cpp]\nflags = ["-Wall", "-std=c++20"]\n', encoding="utf-8")
    assert c_run_command(exercise, {"language": "cpp", "interface": "file"}).startswith(
        "c++ -Wall -std=c++20 student.cpp driver.cpp ")  # the folder holds a driver

    # The question is the opening comment, as in C; with no "## Run" the line above is used.
    source = "/*\n# Trip\n\n## Task\n\nAdd the trips.\n*/\nint main() { return 0; }\n"
    assert write_question(source, exercise, location=exercise, metadata=cpp)
    written = (exercise / "question.md").read_text(encoding="utf-8")
    assert "# Trip" in written and "\nc++ -Wall -std=c++20 student.cpp driver.cpp " in written


# --- tables padded for reading in an editor (owner, 2026-11-16) ---------------------------


def test_a_tables_columns_line_up():
    """A model writes no padding, so the |s zigzag in VS Code (a week 9 question). After:
    every row's |s at the same columns, every cell's text unchanged, the rest untouched."""
    rows = [["Extract", "Distances it lowers", "Tentative $d$ afterwards"],
            ["$s$ (0)", "$1$: 10, $2$: 5", "$1=10,\\ 2=5$"],
            ["3 (9)", "none", "—"]]
    table = "\n".join(["Intro", "| " + " | ".join(rows[0]) + " |", "|---|---|---|",
                       *("| " + " | ".join(r) + " |" for r in rows[1:]), "After"])
    lines = align_tables(table).split("\n")
    assert lines[0] == "Intro" and lines[-1] == "After"
    table_lines = lines[1:-1]
    pipes = [[i for i, ch in enumerate(line) if ch == "|"] for line in table_lines]
    assert all(p == pipes[0] for p in pipes) and len(pipes[0]) == 4
    cells = [[c.strip() for c in line.strip("|").split("|")] for line in table_lines]
    assert [cells[0], *cells[2:]] == rows
    assert all(set(c) == {"-"} for c in cells[1])


def test_alignment_colons_stay_and_padding_is_idempotent():
    table = "| a | long header |\n|:---|---:|\n| x | 1 |"
    once = align_tables(table)
    assert once.split("\n")[1] == "| :-- | ----------: |"
    assert align_tables(once) == once


def test_an_escaped_pipe_stays_inside_its_cell():
    table = "| x | y |\n|---|---|\n| $\\|x\\|$ | 2 |"
    assert align_tables(table).split("\n")[2] == "| $\\|x\\|$ | 2   |"


def test_wide_characters_count_two_columns():
    table = "| 名称 | n |\n|---|---|\n| ab | 1 |"
    assert align_tables(table).split("\n") == [
        "| 名称 | n   |", "| ---- | --- |", "| ab   | 1   |"]


def test_an_indented_table_keeps_its_indentation():
    table = "    | a | b |\n    |---|---|\n    | long | 1 |"
    assert align_tables(table).split("\n")[2] == "    | long | 1   |"


@pytest.mark.parametrize("text", [
    "| a | b |\n|---|---|\n| only one |",       # an uneven row: left as written
    "| a | b |\nno separator\n| x | y |",         # not a table
    "x = a | b  # a line with pipes in code",
    "| a | b |",                                    # a lone row
])
def test_anything_but_a_whole_even_table_is_left_alone(text):
    assert align_tables(text) == text
