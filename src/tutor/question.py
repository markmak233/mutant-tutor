"""The question of an exercise as Markdown, for reading in a previewer.

The question lives in student.py's module docstring, the one source; question.md is made
from it by code (no model), so the two never disagree. A C or C++ exercise keeps it in the
opening /* ... */ comment of student.c (student.cpp), in the Markdown layout
(question_source). Two layouts:

- Markdown (docs/design/validation.md, "question.md format"; generated batches from 2026-10-31): the
  docstring is already Markdown, a raw string so LaTeX keeps its backslashes, starting with
  "# <title>". Code adds what a model should not have to keep right: the line under the
  title (lecture, slides, mode, type, difficulty, from metadata.json), the contents line,
  the rules (---) and "How to run" with the real folder; a "## Run" section's commands
  are folded into it.
- Plain (earlier batches): section labels on their own lines ("Task:"), indented data. A
  docstring is plain text read in an editor, which the owner found hard to read
  (2026-10-29); in Markdown its labels become headings and its indented data, tables and
  commands become code blocks.

    python -m tutor.question BATCH_DIR   writes question.md for every exercise of a batch
"""

from __future__ import annotations

import ast
import json
import re
import sys
import textwrap
import tomllib
from pathlib import Path

from tutor import compiled
from tutor.testkit_c import course_flags

QUESTION_FILE = "question.md"
REPO = Path(__file__).resolve().parents[2]

# A section label at the start of a line: "Input:", "Example (min_readings = 2):",
# "Run the tests:". Only labels starting with these words, so a sentence with a colon
# ("Keep a combiner: the fix is ...") stays a sentence.
_LABEL = re.compile(
    r"^((?:Concept|Symptom|Task|Your|Input|Output|Example|Examples|Constraints|Order|"
    r"Parameter|Parameters|Slides|Source|Teaching|Notes|Run)\b[^:{}]{0,40}):(?:\s+(.*))?$")
_LIST_ITEM = re.compile(r"^\s*(?:[-*]|\d+[.)])\s")
COPYABLE = ("Example", "Run")  # sections whose indented lines become code blocks
# The Markdown layout's section heading, and an inline formula.
_HEADING = re.compile(r"^## (.+?)\s*$")
_MATH = re.compile(r"\$[^$\n]+\$")


def _docstring(student_source: str) -> str:
    """student.py's module docstring, cleaned of its indentation; "" if none or broken."""
    try:
        return ast.get_docstring(ast.parse(student_source), clean=True) or ""
    except SyntaxError:
        return ""


def c_comment(student_source: str) -> str:
    """student.c's (student.cpp's) opening /* ... */ comment, the question; "" when the file
    does not start with one. A " * " in front of every line, a common C style, is taken off."""
    text = student_source.lstrip()
    if not text.startswith("/*") or "*/" not in text:
        return ""
    lines = text[2:text.index("*/")].splitlines()
    starred = [line for line in lines if line.strip()]
    if starred and all(line.lstrip().startswith("*") for line in starred):
        lines = [re.sub(r"^\s*\* ?", "", line) for line in lines]
    return textwrap.dedent("\n".join(lines)).strip()


def question_source(student_source: str, language: str = "python") -> str:
    """The question as written: student.py's docstring, or the opening comment of a compiled
    language's student file (student.c, student.cpp)."""
    return c_comment(student_source) if compiled.get(language) else _docstring(student_source)


# A `## ` section heading as written in the student file: any indentation and a C
# comment's " * " go before it (group 1), and before every line put in beside it.
_WRITTEN_HEADING = re.compile(r"^(\s*(?:\* ?)?)## (.+?)\s*$")


def with_concept(student_source: str, concept: str, language: str = "python") -> str | None:
    """`student_source` with `concept` as the question's `## Concept` section, above its
    first section; None when the question has no `## ` section to put it above.

    For a Concept written by a call of its own (graph/concept.py): the exercise's model
    writes the question without one, and code puts it in, so the two cannot be mixed. A
    `## Concept` the model wrote all the same is replaced. Only the question is searched
    (the docstring, or the opening comment), so a `## ` line in the code below it is left
    alone. A Python docstring that is not raw becomes raw when the Concept has a
    backslash (LaTeX) and the docstring itself has none: nothing in it changes meaning."""
    lines = student_source.split("\n")
    if compiled.get(language):
        text = student_source.lstrip()
        if not text.startswith("/*") or "*/" not in text:
            return None
        # The line the comment closes on: nothing after it is the question.
        end = student_source[:student_source.index("*/")].count("\n") + 1
        opener = None
    else:
        try:
            tree = ast.parse(student_source)
        except SyntaxError:
            return None
        if ast.get_docstring(tree) is None:
            return None
        opener, end = tree.body[0].lineno - 1, tree.body[0].end_lineno
    headings = [(n, found) for n in range(end)
                if (found := _WRITTEN_HEADING.match(lines[n]))]
    # A Concept of the model's own goes, up to the next section.
    for at, (n, found) in enumerate(headings):
        if found.group(2) == "Concept":
            if at + 1 == len(headings):
                return None  # nothing but a Concept: no section to stand above
            stop = headings[at + 1][0]
            del lines[n:stop]
            headings = [(m - (stop - n) if m > n else m, f)
                        for m, f in headings[:at] + headings[at + 1:]]
            break
    if not headings:
        return None
    first, found = headings[0]
    prefix = found.group(1)
    block = [prefix + "## Concept", "", *concept.strip().split("\n"), ""]
    # The section's lines under the same indentation (or " * ") as the heading; a blank
    # line keeps no trailing space.
    lines[first:first] = [(prefix + line if line else prefix).rstrip() if n else line
                          for n, line in enumerate(block)]
    if opener is not None and "\\" in concept:
        quote = re.match(r"^(\s*)([A-Za-z]*)(\"\"\"|''')", lines[opener])
        body = "\n".join(student_source.split("\n")[opener:end])
        if quote and "r" not in quote.group(2).lower() and "\\" not in body:
            lines[opener] = quote.group(1) + "r" + lines[opener][len(quote.group(1)):]
    return "\n".join(lines)


# A Markdown table row: a line that starts and ends with "|" (after any indentation).
_ROW = re.compile(r"^(?P<indent>[ \t]*)\|(?P<cells>.*)\|[ \t]*$")
# A cell of the separator row under the header: dashes, a colon at either end for alignment.
_RULE_CELL = re.compile(r"^\s*(?P<left>:?)-+(?P<right>:?)\s*$")
# A cell boundary: a "|" not escaped as "\|" (a formula's | in a table is written \|).
_CELL_SPLIT = re.compile(r"(?<!\\)\|")


def _width(text: str) -> int:
    """How many columns `text` takes in a monospaced editor: two for a wide character
    (Chinese, Japanese, Korean), none for a combining mark, one for the rest."""
    import unicodedata

    return sum(0 if unicodedata.combining(ch) else
               2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def _aligned(rows: list[list[str]], rules: list[tuple[str, str]], indent: str) -> list[str]:
    """The table's lines with every column padded to its widest cell; the separator row
    keeps each column's alignment colons and gets as many dashes as the column is wide."""
    widths = [max(3, *(_width(row[i]) for row in rows)) for i in range(len(rules))]
    lines = []
    for n, row in enumerate(rows):
        cells = [cell + " " * (widths[i] - _width(cell)) for i, cell in enumerate(row)]
        lines.append(indent + "| " + " | ".join(cells) + " |")
        if n == 0:  # the separator goes under the header
            dashes = [left + "-" * (widths[i] - len(left) - len(right)) + right
                      for i, (left, right) in enumerate(rules)]
            lines.append(indent + "| " + " | ".join(dashes) + " |")
    return lines


def align_tables(text: str) -> str:
    """`text` with each Markdown table's columns padded so they line up when read as plain
    text, as a question is in an editor (student.py's docstring, student.c's comment).

    Why (owner, 2026-11-16): a model writes a table's cells with no padding, so its "|"
    zigzag in VS Code, though the table renders well in the pages. Code pads them when a
    draft is written (graph/drafts.write_draft); the prompt is not asked to, as it is
    pinned and a model rarely counts spaces right. Only spaces inside table rows change,
    so the rendered Markdown and the tests are the same. A table is a header row, a
    separator row of dashes, then rows, all with the same indentation and number of
    cells; anything else (a row with a different count, a lone line with pipes) is left
    as it is."""
    lines = text.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        header = _ROW.match(lines[i])
        rule = _ROW.match(lines[i + 1]) if header and i + 1 < len(lines) else None
        rule_cells = _CELL_SPLIT.split(rule["cells"]) if rule else []
        if (not rule or rule["indent"] != header["indent"]
                or not all(_RULE_CELL.match(c) for c in rule_cells)):
            out.append(lines[i])
            i += 1
            continue
        indent = header["indent"]
        rules = [(m["left"], m["right"]) for m in map(_RULE_CELL.match, rule_cells)]
        rows = [[c.strip() for c in _CELL_SPLIT.split(header["cells"])]]
        end = i + 2
        while end < len(lines) and (row := _ROW.match(lines[end])) and row["indent"] == indent:
            rows.append([c.strip() for c in _CELL_SPLIT.split(row["cells"])])
            end += 1
        if any(len(row) != len(rules) for row in rows):
            out.extend(lines[i:end])  # an uneven table: Markdown's own reading is unclear
        else:
            out.extend(_aligned(rows, rules, indent))
        i = end
    return "\n".join(out)


def is_markdown(doc: str) -> bool:
    """The Markdown layout starts with a "# " title; the plain one with bare title text."""
    return doc.startswith("# ")


def question_markdown(student_source: str, metadata: dict | None = None,
                      mode: str | None = None, language: str = "python") -> str:
    """student.py's module docstring (student.c's opening comment) as Markdown, without
    "How to run"; "" when it has none. `metadata` and `mode` fill the Markdown layout's
    line under the title."""
    doc = question_source(student_source, language)
    if not doc:
        return ""
    if is_markdown(doc):
        return markdown_question(doc, metadata, mode)
    title, *lines = doc.splitlines()
    out = [f"# {title.strip()}", ""]
    i, in_list, copyable = 0, False, False
    while i < len(lines):
        line = lines[i]
        label = _LABEL.match(line)
        if label:
            out += ["", f"## {label.group(1)}", ""]
            rest, in_list = label.group(2), False
            # Code blocks only where there is something to copy: the example (code, sample
            # data) and the commands. Elsewhere indented text is plain lines, since a page
            # of grey boxes is harder to read (owner, 2026-10-30).
            copyable = label.group(1).startswith(COPYABLE)
            i += 1
            if rest:
                # Lines aligned under the inline text ("Input:  spark -- ...\n        rows")
                # belong to it: one code block where copyable, else plain lines.
                start, block = line.index(rest), [rest]
                while i < len(lines) and lines[i].startswith(" ") and lines[i].strip():
                    block.append(lines[i][start:] if lines[i][:start].isspace()
                                 else lines[i].strip())
                    i += 1
                if len(block) > 1:
                    out += (_fence(block) if copyable else [b.strip() for b in block]) + [""]
                else:  # a sentence that may go on in the next lines
                    out.append(_command(rest))
            continue
        if in_list and line.startswith(" ") and line.strip():
            out.append(line.strip())  # a list item's wrapped line, not a code block
            i += 1
            continue
        if line.startswith("    "):
            block = []
            # One code block for the indented run, blank lines inside it included.
            while i < len(lines) and (lines[i].startswith("    ") or (
                    not lines[i].strip() and i + 1 < len(lines)
                    and lines[i + 1].startswith("    "))):
                block.append(lines[i])
                i += 1
            if copyable:
                out += _fence(textwrap.dedent("\n".join(block)).splitlines()) + [""]
            else:  # plain lines, left-aligned: Markdown reads 4 spaces as a code block
                out += [b.strip() for b in block] + [""]
            continue
        in_list = bool(_LIST_ITEM.match(line)) or (in_list and bool(line.strip()))
        out.append(line.strip())
        i += 1
    return re.sub(r"\n{3,}", "\n\n", "\n".join(_keep_breaks(out))).strip() + "\n"


def _keep_breaks(out: list[str]) -> list[str]:
    """End a text line followed by another with a Markdown line break, so the question
    keeps its lines ("input: ..." then "output: ...") instead of running them together."""
    fenced = False
    result = []
    for line, after in zip(out, [*out[1:], ""], strict=True):
        if line.startswith("```"):
            fenced = not fenced
        plain = (line.strip() and not fenced and not line.startswith(("#", "```"))
                 and after.strip() and not after.startswith(("#", "```"))
                 and not _LIST_ITEM.match(after))
        result.append(line + "  " if plain else line)
    return result


def _command(text: str) -> str:
    """"python student.py   (prints ...)" with the command as code; other text as it is."""
    match = re.match(r"((?:python|pytest) .*?)(\s{2,}.*|\s+\(.*)?$", text)
    return f"`{match.group(1)}`{match.group(2) or ''}" if match else text


def _fence(block: list[str]) -> list[str]:
    """Lines as a plain-text code block."""
    return ["```text", *block, "```"]


def _shown(location: Path) -> str:
    """The folder as "How to run" shows it. A workspace exercise shows its absolute path,
    which pastes anywhere (the workspace is private); one inside the repository shows a
    path from the repository's folder, since public files never hold a real absolute path."""
    location = location.resolve()
    try:
        return location.relative_to(REPO).as_posix()
    except ValueError:
        return str(location)


# The line "How to run" shows for a program whose command is not known but which takes
# arguments: a comment, so that pasting the block starts nothing that fails or waits.
NEEDS_ARGUMENTS = ("# the program takes arguments, python student.py ...: the question above "
                   "says which")
# Where a command starts in a line of a plain-layout question: at the line's start, after a
# label's colon ("Run: ...", "Run it yourself:  ...") or inside `...`. It begins with
# `python student.py`, or with what a pipeline feeds it (`cat`, `echo`, `printf`, `export`).
_PROGRAM = re.compile(r"(?:^|:\s+|`)\s*((?:(?:cat|echo|printf|export) [^`\n]*?)?"
                      r"python student\.py[^`\n]*)")
# What follows a command on its line and is not part of it: "   (prints ...)" after two
# spaces or more, " (prints ...)." in brackets, a sentence's final full stop.
_REMARK = re.compile(r"(\s{2,}\S.*|\s+\(.*|\.)$")


def program_commands(doc: str) -> list[str]:
    """The command lines a plain-layout question gives for running the program, in order,
    each once: every `python student.py ...` it writes, a pipeline around it included, as
    written (a placeholder such as <input_dir> stays one). [] when it gives none.

    Why (owner, 2026-12-05): the plain layout's "How to run" printed a bare
    `python student.py` for every exercise, also for a file-level Spark or MRJob program
    that needs its input and output named, while the real command stood in the text above:
    16 exercises of the first four batches. Read from the text, never guessed from the
    code: a wrong argument order would be worse than none."""
    found = []
    for line in doc.splitlines():
        match = _PROGRAM.search(line.strip())
        if not match:
            continue
        command = _REMARK.sub("", match.group(1).strip()).strip()
        if command not in found:
            found.append(command)
    return found


def takes_arguments(student_source: str, metadata: dict | None) -> bool:
    """Whether running the program bare cannot work: a file-level exercise (its program
    reads the paths it is given), or code that reads sys.argv. Told from the metadata and
    the text of the code, no import and no run."""
    return (metadata or {}).get("interface") == "file" or "sys.argv" in student_source


# A placeholder in a command, to be replaced by the learner: <input_dir>, <output-dir>.
_PLACEHOLDER = re.compile(r"<[A-Za-z][\w-]*>")


def _program_lines(commands: list[str], needs_arguments: bool, default: str) -> list[str]:
    """The program's lines of a "How to run" block: the question's own commands; with none,
    a note when the program needs arguments, else the bare `default` command. A command
    with a placeholder is shown as a comment: pasted as it is, a shell would read
    `<input_dir>` as "take input from the file input_dir"."""
    if commands == [default]:  # the question's command is the bare one: keep its comment
        commands = []
    if commands:
        return [f"# {command}   (put real paths for the <...>)"
                if _PLACEHOLDER.search(command) else command for command in commands]
    if needs_arguments:
        return [NEEDS_ARGUMENTS]
    # Aligned with "# the tests", and at least one space before the comment.
    return [f"{default:<27} # the program"]


def run_block(location: Path, doc: str = "", needs_arguments: bool = False) -> str:
    """How to run the exercise from a terminal (owner, 2026-10-30): its folder, the tests,
    the program, a hint. The plain layout's version: its Run section stays above it, and
    the commands that section gives (`doc`: the question's text) are the program's lines
    here too; with none, see _program_lines."""
    shown = _shown(location)
    command, intro, note = _practice_help(location)
    program = "\n".join(_program_lines(program_commands(doc), needs_arguments,
                                       "python student.py"))
    return (
        "\n## How to run\n\n"
        f"{intro}\n\n"
        "```bash\n"
        f'cd "{shown}"\n'
        f"{command:<27} # the tests\n"
        f"{program}\n"
        f"```\n\n{note}"
        "Stuck? `hints.md` in this folder has three levels of hints, each more specific; "
        f'or, from the repository\'s folder: `python -m tutor.hint "{shown}"`\n'
    )


def _practice_help(location: Path) -> tuple[str, str, str]:
    """Prefer the approved container command for new questions; keep examples unchanged.

    Only the course's runner is read, never .env or model settings. Bad configuration is
    diagnosed by execution, not repaired or silently rewritten while rendering guidance.
    """
    for folder in (location, *location.parents):
        marker = folder / "workspace.toml"
        if not marker.is_file():
            continue
        try:
            data = tomllib.loads(marker.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            break
        if data.get("isolation", {}).get("runner") == "container":
            return ("tutor test", "With tutor installed and Docker running:",
                    "`tutor test` uses the course image. The program commands above and "
                    "`pytest test_student.py` run on the host and need its toolchain.\n\n")
        break
    return "pytest test_student.py", "With the repository's virtual environment active:", ""


# --- the Markdown layout ----------------------------------------------------------------


def markdown_question(doc: str, metadata: dict | None = None, mode: str | None = None,
                      location: Path | None = None, language: str = "python",
                      default_run: str | None = None, needs_arguments: bool = False) -> str:
    """A Markdown-layout docstring as question.md: the title, the line under it, the
    contents, a rule; Concept, a rule; the other sections; a rule and "How to run" when
    `location` is known (a draft has none). The model writes only the title and the
    sections. `needs_arguments`: the program cannot run bare (takes_arguments), so a
    question with no "## Run" section gets a note in place of a bare command."""
    title, *lines = doc.splitlines()
    # (heading, its lines); text before the first "## " heading is kept unheaded.
    sections: list[tuple[str, list[str]]] = [("", [])]
    in_code = False
    for line in lines:
        if line.lstrip().startswith("```"):
            in_code = not in_code
        heading = None if in_code else _HEADING.match(line)
        if heading:
            sections.append((heading.group(1), []))
        else:
            sections[-1][1].append(line)
    # "## Run" (a file-level program's command lines) moves into "How to run".
    commands, notes = _run_section(next((body for h, body in sections if h == "Run"), []))
    sections = [(h, body) for h, body in sections if h != "Run" and (h or _text(body))]
    headings = [h for h, _ in sections if h] + (["How to run"] if location else [])

    out = [title, ""]
    if under := _under_title(metadata, mode):
        out += [under, ""]
    out += ["**Contents:** " + " · ".join(f"[{h}](#{_anchor(h)})" for h in headings), "",
            "---", ""]
    for i, (heading, body) in enumerate(sections):
        # A rule after Concept: the lecture part ends and the task begins.
        if i > 0 and sections[i - 1][0] == "Concept":
            out += ["---", ""]
        out += ([f"## {heading}", ""] if heading else []) + [_text(body), ""]
    if location is not None:
        out += ["---", "", markdown_run_block(location, commands, notes, language,
                                              default_run, needs_arguments)]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip() + "\n"


def _text(lines: list[str]) -> str:
    """A section's lines as one block, a formula's | made safe in table rows."""
    out, in_code = [], False
    for line in lines:
        if line.lstrip().startswith("```"):
            in_code = not in_code
        elif not in_code and line.lstrip().startswith("|"):
            # In a table row every | ends a cell, also inside $...$ ($m = |S|$ split a
            # generated table, 2026-10-31): there it becomes \vert, which KaTeX draws the same.
            line = _MATH.sub(lambda m: m.group(0).replace("|", "\\vert "), line)
        out.append(line)
    return "\n".join(out).strip()


def _run_section(lines: list[str]) -> tuple[list[str], list[str]]:
    """A "## Run" section's commands (the lines of its code blocks, without the pytest
    line "How to run" has already) and its notes (the text around them)."""
    commands, notes, in_code = [], [], False
    for line in lines:
        if line.lstrip().startswith("```"):
            in_code = not in_code
        elif in_code and line.strip() and not line.strip().startswith("pytest"):
            commands.append(line.strip())
        elif not in_code and line.strip():
            notes.append(line.strip())
    return commands, notes


# A range whose every end is a PDF page: "p.13", "p.12-p.13", "p.16, p.15".
_PDF_PAGES = re.compile(r"p\.\d+(\s*[-,]\s*p\.\d+)*")


def pdf_pages_only(slides: str) -> str | None:
    """"p.12-p.13" -> "12-13": the pages of a range that names PDF pages only, for showing
    it as "PDF pages 12-13" instead of "slides p.12-p.13". None for a range with a slide
    footer in it, which is shown as slides. "p.N" is how a page without a printed slide
    number is cited (materials/cache.page_ref); it lives here, not there, because this
    module also runs where the PDF reader is not installed."""
    slides = slides.strip()
    return slides.replace("p.", "") if _PDF_PAGES.fullmatch(slides) else None


def _under_title(metadata: dict | None, mode: str | None) -> str:
    """"> **Lecture 3** · slides 3.10-3.14 · learn mode · implementation · medium";
    whatever is known of it. "" when nothing is. "PDF pages 12-13" in place of the slides
    for an exercise from a lecture that prints no slide numbers."""
    metadata = metadata or {}
    source = metadata.get("source")
    parts = []
    if isinstance(source, dict):  # "synthetic" for the repository's examples
        if source.get("lecture"):
            parts.append(f"**{source['lecture']}**")
        if source.get("slides"):
            # "p.12-p.13" cites PDF pages (the lecture prints no slide numbers): say so,
            # so nobody looks for a slide 12 on the page.
            pages = pdf_pages_only(str(source["slides"]))
            parts.append(f"PDF pages {pages}" if pages else f"slides {source['slides']}")
    if mode:
        parts.append(f"{mode} mode")
    parts += [str(metadata[key]) for key in ("type", "difficulty") if metadata.get(key)]
    return "> " + " · ".join(parts) if parts else ""


def _anchor(heading: str) -> str:
    """The link target a previewer gives a heading: "How to run" -> "how-to-run"."""
    return re.sub(r"[^\w\- ]", "", heading.lower()).strip().replace(" ", "-")


def markdown_run_block(location: Path, commands: list[str] | None = None,
                       notes: list[str] | None = None, language: str = "python",
                       default: str | None = None, needs_arguments: bool = False) -> str:
    """The Markdown layout's "How to run": the folder, the tests, the program (the "## Run"
    section's commands as written, else `default`: plain `python student.py`, or for C and
    C++ a compile and run (c_run_command)), the Run section's notes, and the hint command. A
    Python program that takes arguments and has no "## Run" gets a note instead of the
    bare command (`needs_arguments`); a compiled one keeps its compile line, which is right
    either way."""
    shown = _shown(location)
    test_command, intro, note = _practice_help(location)
    # A compiled language's own compiler and file: cc and student.c, c++ and student.cpp.
    found = compiled.get(language)
    if found in (compiled.JAVA, compiled.SQL):
        # The shipped example has no course image of its own. Doctor copies it
        # into a scratch space and runs it with the configured Java toolchain.
        if location.resolve().is_relative_to(REPO / "examples"):
            return (f"## How to run\n\nWith a {found.title} course image built and Docker running, "
                    "run `tutor doctor <course> --smoke` with your course folder. "
                    "This checks the example in a temporary copy.\n")
        # Both languages use the shipped pytest bridge in the course image.
        intro = ("Run the SQLite query against the sample tables with Docker running."
                 if found is compiled.SQL else
                 "Run the JUnit tests inside the Java course image with Docker running.")
        test_command, note, commands = "tutor test", "", []
    default = default or (f"{found.compiler} -Wall student{found.suffix} -o program && ./program"
                          if found else "python student.py")
    # "## Run" commands are kept exactly as written, a bare one included.
    program = commands or _program_lines([], needs_arguments and not found, default)
    if found in (compiled.JAVA, compiled.SQL):
        program = []  # Never recommend a native compile in this course.
    return "\n".join([
        "## How to run", "",
        intro, "",
        "```bash", f'cd "{shown}"', f"{test_command:<27} # the tests", *program,
        "```", "", *([note.rstrip(), ""] if note else []),
        *([" ".join(notes), ""] if notes else []),
        "> **Stuck?** `hints.md` in this folder has three levels of hints, each more "
        "specific; or ask",
        "> for a hint from the repository's folder:", ">",
        "> ```bash", f'> python -m tutor.hint "{shown}"', "> ```", ""])


def c_run_command(exercise_dir: Path, metadata: dict | None) -> str:
    """How a learner compiles and runs a C or C++ exercise by hand when its question gives no
    "## Run" section: the compiler of the metadata's language (C without one), the course's
    own flags ([languages.<key>] flags of the workspace.toml above the folder, else the
    language's defaults), and every file of that language the exercise gives beside the
    student's: a function exercise's driver, then any other module, in name order."""
    language = compiled.get((metadata or {}).get("language")) or compiled.C
    suffix = language.suffix
    try:
        flags = course_flags(exercise_dir, language) or list(language.default_flags)
    except ValueError:  # malformed flags: the tests say so; the question keeps the defaults
        flags = list(language.default_flags)
    # The folder says which files there are: a program of several files links only when
    # each source file is named (headers are found through #include, never compiled on
    # their own).
    student, driver = f"student{suffix}", f"driver{suffix}"
    given = sorted(path.name for path in exercise_dir.glob(f"*{suffix}")
                   if path.name != student)
    # The driver, which has main, comes right after the student's file; a function exercise
    # names it even where the folder does not hold it yet.
    function = (metadata or {}).get("interface") == "function" or driver in given
    files = [student, *([driver] if function else []),
             *(name for name in given if name != driver)]
    return f"{language.compiler} {' '.join(flags)} {' '.join(files)} -o program && ./program"


def write_question(student_source: str, exercise_dir: Path,
                   location: Path | None = None, metadata: dict | None = None,
                   mode: str | None = None) -> bool:
    """Write exercise_dir/question.md; False (nothing written) when there is no question.
    `location`: where the exercise lives for good, for the "How to run" block (none
    while it is still a draft, whose folder is temporary). `metadata` (metadata.json) and
    `mode` (the batch's) fill the Markdown layout's line under the title; its language says
    where the question is (a C or C++ exercise's in its student file's opening comment)."""
    language = (metadata or {}).get("language", "python")
    doc = question_source(student_source, language)
    if not doc:
        return False
    # A file-level program, or one that reads sys.argv, cannot run bare: with no command in
    # the question, "How to run" says so instead of printing one that fails.
    needs = takes_arguments(student_source, metadata)
    if is_markdown(doc):
        default = c_run_command(exercise_dir, metadata) if language in ("c", "cpp") else None
        text = markdown_question(doc, metadata, mode, location, language, default, needs)
    else:
        text = question_markdown(student_source)
        if location is not None:
            text += run_block(location, doc, needs)
    (exercise_dir / QUESTION_FILE).write_text(text, encoding="utf-8")
    return True


def main(argv: list[str]) -> int:
    """python -m tutor.question BATCH_DIR: question.md for every exercise of the batch."""
    if len(argv) != 1:
        print(__doc__.split("\n\n")[-1])
        return 2
    batch = Path(argv[0])
    manifest = batch / "manifest.json"
    mode = (json.loads(manifest.read_text(encoding="utf-8")).get("mode")
            if manifest.is_file() else None)
    for solution in sorted((batch / "solutions").glob("*/")):
        exercise = batch / "exercises" / solution.name
        if not exercise.is_dir():
            continue
        meta = solution / "metadata.json"
        metadata = json.loads(meta.read_text(encoding="utf-8")) if meta.is_file() else None
        # student.py holds the question in every batch (week 1-3 skeletons are code only);
        # the skeleton is the fallback when the owner's half-edited student.py does not parse.
        found = compiled.get((metadata or {}).get("language"))
        suffix = found.suffix if found else ".py"
        sources = [exercise / f"student{suffix}", solution / f"skeleton{suffix}"]
        written = any(path.is_file() and write_question(path.read_text(encoding="utf-8"),
                                                         exercise, exercise, metadata, mode)
                      for path in sources)
        print(f"{solution.name}: {'question.md' if written else 'no question'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
