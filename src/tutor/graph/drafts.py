"""A round's draft on disk and through the validator (validate_draft): the model's reply is
written out as an exercise and its solution (write_draft), each mutant applied to the
reference (apply_mutant), and the validator's failing rules become the failure text that
repair sees, with rule 4's verdict as a tie-breaker between the reference and the tests.
"""

from __future__ import annotations

import ast
import difflib
import io
import re
import shutil
import textwrap
import tokenize
from pathlib import Path, PurePosixPath

from tutor import compiled
from tutor.graph.languages import PYTHON, Profile, profile_of_draft
from tutor.graph.nodes import Deps
from tutor.graph.state import (
    MIN_MUTANTS,
    CExerciseDraft,
    CppExerciseDraft,
    ExerciseDraft,
    ItemState,
    JavaExerciseDraft,
    MutantDraft,
    SQLExerciseDraft,
)
from tutor.question import QUESTION_FILE, align_tables, question_markdown
from tutor.validation.checks import Status, ValidationReport


class DraftError(Exception):
    """The reply could not be turned into exercise files (a format failure, not a
    validation failure)."""


# Files of the exercise folder that data_files must not replace.
OWN_FILES = {"student.py", "test_student.py", "hints.md", "question.md"}
# A C draft's given_files: a plain file name ending in .c or .h (it becomes a file of the
# exercise folder and a word on a compiler's command line), and none of the names a C
# exercise's own fields are written to. reference.c and skeleton.c live in solutions/, but
# a given file of that name beside student.c would read as the answer. Lower case only: on
# macOS and Windows "Student.c" and "student.c" are one file. A C++ draft's are the same
# with .cpp for .c; the header stays student.h.
GIVEN_STEM = r"[a-z0-9_]+"


def _given_name(suffix: str) -> re.Pattern:
    """A given file's name in a language whose code files end in `suffix`: that or .h."""
    return re.compile(GIVEN_STEM + r"(?:" + re.escape(suffix) + r"|\.h)")


def _own_files(suffix: str) -> set[str]:
    """The names a compiled exercise's own fields are written to."""
    return {f"student{suffix}", "student.h", f"driver{suffix}", f"reference{suffix}",
            f"skeleton{suffix}"}


GIVEN_NAME = _given_name(".c")
C_OWN_FILES = _own_files(".c")


# --- validate ---------------------------------------------------------------------------

def validate_draft(state: ItemState, deps: Deps) -> ItemState:
    """Write the draft out and run the validator. The failure shown to repair lists the
    failing rules only, not the passing ones."""
    item, round_ = state["item"], state.get("round", 0)
    attempts = list(state.get("attempts", []))
    failure, format_error, round_dir = state.get("failure"), state.get("format_error", False), ""
    dropped: dict[str, str] = {}
    if state.get("draft") is not None:
        round_dir_path = deps.drafts / item.id / f"round-{round_}"
        try:
            exercise, solution, dropped = write_draft(state["draft"], item.id, round_dir_path,
                                                      deps.mode, item.lecture)
        except DraftError as e:
            failure, format_error = f"format: {e}", True
        else:
            round_dir = str(round_dir_path)
            report = deps.check(exercise, solution)
            (round_dir_path / "report.txt").write_text(_report_text(report), encoding="utf-8")
            # The failure text: each failing rule with pytest's excerpt, for repair.
            failure = None if report.valid else "\n".join(
                f"rule {r.rule} ({r.name}) FAIL: {r.detail}"
                + ("\n" + textwrap.indent(r.excerpt, "    ") if r.excerpt else "")
                for r in report.results if r.status is Status.FAIL)
            # Rule 4 as a tie-breaker: when it disagrees, repair sees the oracle's code;
            # when rule 1 fails but rule 4 agrees, the tests are the likely culprit.
            status = {r.rule: r.status for r in report.results}
            disagrees = any(r.rule == "4" and r.detail.startswith("reference disagrees")
                            for r in report.results)  # not a test that cannot run
            if deps.oracle_config is not None and disagrees:
                failure += ORACLE_DISAGREES + state["draft"].oracle_py
            elif status.get("1") is Status.FAIL and status.get("4") is Status.OK:
                failure += ORACLE_AGREES.format(
                    oracle="oracle.py, which another model wrote from the question alone"
                    if deps.oracle_config is not None else "oracle.py")
            if failure and dropped:
                # Not a failure by itself (a VALID draft is saved without them), but a
                # repair round may as well fix them.
                failure += ("\nLeft out, could not be applied (fix them too):\n"
                            + "\n".join(dropped.values()))
    attempts.append({"round": round_, "failure": failure, "format_error": format_error,
                     "dropped": sorted(dropped), "unchanged": state.get("unchanged", False),
                     "model": state.get("model", deps.config.name),
                     "diagnosis": state["draft"].diagnosis if state.get("draft") else ""})
    return {"failure": failure, "format_error": format_error, "attempts": attempts,
            "round_dir": round_dir}


ORACLE_DISAGREES = (
    "\nAbout rule 4: oracle.py was written by another model from your question, oracle "
    "interface and sample data alone; it never saw your reference. If the reference is "
    "right, the question is ambiguous or incomplete there: make it say exactly what it "
    "means (the oracle is then written again). If the reference is wrong, fix it. Keep "
    "oracle_py an interface: never copy this code into it. The oracle it wrote:\n")


ORACLE_AGREES = (
    "\nAbout rule 1: rule 4 ran anyway, and on random inputs the reference agrees with "
    "{oracle}. So the tests are the likely side to fix: their expected values (work them "
    "out again from the question on each test's data) or how they run.")


def _report_text(report: ValidationReport) -> str:
    """The round's report.txt: one line per rule, then VALID or INVALID."""
    return "\n".join(f"{r.rule:>4} {r.status.value:<5} {r.name}: {r.detail}"
                     for r in report.results) + ("\nVALID\n" if report.valid else "\nINVALID\n")


def write_draft(draft: ExerciseDraft | CExerciseDraft | CppExerciseDraft | JavaExerciseDraft
                | SQLExerciseDraft,
                exercise_id: str, root: Path,
                mode: str | None = None, lecture: str | None = None
                ) -> tuple[Path, Path, dict[str, str]]:
    """root/exercises/<id> and root/solutions/<id>, laid out like a batch, and the mutants
    left out: one that cannot be applied is left out (name -> why) while MIN_MUTANTS others
    remain, so one copying slip does not cost the whole exercise; fewer is a format error.
    `mode`: the batch's, for the question's line under the title. `lecture`: the plan item's,
    the name of its cache file. A C draft (CExerciseDraft) writes .c files, and for a
    function exercise the given student.h and driver.c; a C++ draft the same with .cpp.
    Which fields hold what, and the suffix, come from the language's profile."""
    profile = profile_of_draft(draft)
    c = profile.compiled is not None  # a compiled language: C or C++
    if draft.metadata.id != exercise_id:
        raise DraftError(f"metadata.id is {draft.metadata.id!r}, the plan names {exercise_id!r}")
    if draft.metadata.source == "synthetic":
        # The example exercise says synthetic, and a model copies it; a generated exercise
        # always comes from course pages, which it must cite.
        raise DraftError('metadata.source is "synthetic": give the lecture, slides and PDF '
                         "pages the exercise comes from")
    if not c and escaped_docstring(draft.student_py):
        raise DraftError('student.py\'s docstring has a backslash but is not a raw string: '
                         'Python reads "\\frac" as a form feed and "\\neq" as a line break. '
                         'Write it as r"""...""" so the LaTeX stays as written')
    java = isinstance(draft, JavaExerciseDraft)
    sql = isinstance(draft, SQLExerciseDraft)
    if sql:
        from tutor.testkit_sql import check_files
        if not profile.question(draft).startswith("# "):
            raise DraftError("student_sql needs Markdown in an opening /* ... */")
        try:
            check_files(draft.database.model_dump(), [case.model_dump() for case in draft.cases])
        except ValueError as error:
            raise DraftError(f"invalid SQL fixtures: {error}") from error
    elif java:
        # A whole program owns main. For methods the given driver is the oracle's
        # command-line adapter. The JUnit tests call the methods directly.
        if not profile.question(draft):
            raise DraftError("student_java needs a question in an opening /* ... */")
        if bool(draft.driver_java.strip()) != (draft.metadata.interface == "function"):
            raise DraftError("give driver_java for function exercises only")
        if draft.data_files:
            raise DraftError("Java exercises use standard input. Leave data_files empty.")
    elif c:
        _check_c_shape(draft, profile)
    if root.exists():
        shutil.rmtree(root)
    exercise, solution = root / "exercises" / exercise_id, root / "solutions" / exercise_id
    metadata = draft.metadata
    if not c and metadata.standalone is None:
        # A generated exercise is always under rule "main"; only the model's explicit
        # false (a framework-launched program) is kept.
        metadata = metadata.model_copy(update={"standalone": True})
    if lecture is not None:
        # The exact file in place of the model's words: the judge and the held-out writer find
        # the pages by it, so a course may name its files anything, and a course code or a year
        # in free text cannot cost them their slides. Only the file written changes, so a repair
        # round's prompt stays as the model wrote it.
        source = metadata.source.model_copy(update={"lecture": lecture})
        metadata = metadata.model_copy(update={"source": source})
    student = getattr(draft, profile.student_field)
    reference = getattr(draft, profile.reference_field)
    suffix = profile.suffix
    # The question's tables padded so their columns line up in an editor (owner,
    # 2026-11-16; question.align_tables). Only the files written change: student, its
    # skeleton and question.md agree, and a repair round still sees the model's own text.
    student = align_tables(student)
    # Fixed bridges keep comparisons out of model-generated Python.
    if sql:
        from tutor.testkit_sql import BRIDGE
    elif java:
        from tutor.testkit_java import BRIDGE
    files = {
        exercise / f"student{suffix}": student,
        exercise / "test_student.py": BRIDGE if java or sql else draft.test_student_py,
        exercise / "hints.md": draft.hints_md,
        solution / "metadata.json": metadata.model_dump_json(
            indent=2, exclude_unset=True, exclude_none=True) + "\n",
        solution / f"reference{suffix}": reference,
        solution / f"skeleton{suffix}": student,  # what the student starts from
        solution / "oracle.py": draft.oracle_py,
        solution / "test_oracle.py": draft.test_oracle_py,
    }
    if sql:
        files[exercise / "cases.json"] = draft.cases_json()
    elif java:
        files[exercise / "Checks.java"] = draft.checks_java
        if draft.driver_java.strip():
            files[exercise / "driver.java"] = draft.driver_java
    elif c and getattr(draft, profile.driver_field):
        # Given to the student as they are; the tests compile driver.c with student.c.
        files[exercise / f"driver{suffix}"] = getattr(draft, profile.driver_field)
        files[exercise / "student.h"] = draft.student_h
        # A program of several files: the other modules and headers, given as they are too
        # (their names were checked by _check_c_shape). Rule `safe` reads them like
        # driver.c, as it reads every .c and .h of the exercise folder.
        for name, content in draft.given_files.items():
            files[exercise / name] = content
    question = question_markdown(student, metadata.model_dump(mode="json"), mode,
                                 profile.name)
    if question:  # the question again as Markdown, for reading in a previewer
        files[exercise / QUESTION_FILE] = question
    for name, content in draft.data_files.items():
        target = exercise / _data_path(name, profile)
        if target in files:  # "a.csv" and "./a.csv"
            raise DraftError(f"data file {name!r} is given twice")
        files[target] = content
    dropped = {}  # every mutant that cannot be applied, so one repair round fixes them all
    for mutant in draft.mutants:
        try:
            files[solution / "mutants" / f"{mutant.name}{suffix}"] = apply_mutant(
                reference, mutant, profile.name)
        except DraftError as e:
            dropped[mutant.name] = str(e)
    if dropped and len(draft.mutants) - len(dropped) < MIN_MUTANTS:
        raise DraftError("\n".join(dropped.values()))
    for path, content in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if content.endswith("\n") else content + "\n", encoding="utf-8")
    return exercise, solution, dropped


def _check_c_shape(draft: CExerciseDraft | CppExerciseDraft, profile: Profile) -> None:
    """What a C or C++ draft's files must be for its interface, before anything is written:
    the question in the student file's opening comment; a function exercise's given driver
    and student.h; none for a whole program, whose main is the student file's. The messages
    name the draft's own fields (student_c, driver_c; student_cpp, driver_cpp), as the
    model that reads them in a repair round knows them."""
    student, driver, suffix = profile.student_field, profile.driver_field, profile.suffix
    driver_text = getattr(draft, driver)
    if not profile.question(draft):
        raise DraftError(f"{student} must start with the question in a /* ... */ comment, "
                         "with no */ inside it")
    if draft.metadata.interface == "function" and not (driver_text.strip()
                                                       and draft.student_h.strip()):
        raise DraftError(f"a function exercise needs {driver} (the main that calls the "
                         "student's functions) and student_h (their prototypes)")
    if draft.metadata.interface == "file" and (driver_text.strip()
                                               or draft.student_h.strip()):
        raise DraftError(f"a whole program (file interface) has its main in {student}: leave "
                         f'{driver} and student_h ""')
    if draft.metadata.interface == "file" and draft.given_files:
        # One shape at a time: a whole program is student.c alone, which the tests, the
        # question's run command and rule "main" all count on.
        raise DraftError(f"a whole program (file interface) is {student} alone: leave "
                         "given_files empty, or make it a function exercise")
    name_rule, own = _given_name(suffix), _own_files(suffix)
    for name, content in draft.given_files.items():
        if not name_rule.fullmatch(name) or name in own:
            raise DraftError(f"given file {name!r}: give a plain {suffix} or .h file name "
                             "(lower-case letters, digits, _), with no folder, and not one of "
                             + ", ".join(sorted(own)))
        if not content.strip():
            raise DraftError(f"given file {name!r} is empty")


def escaped_docstring(code: str) -> bool:
    """The module docstring holds a backslash but is not a raw string. In a plain string
    Python turns "\\frac" into a form feed and "\\neq" into a line break, quietly; the
    Markdown question's LaTeX needs r\"\"\"...\"\"\" (docs/design/validation.md, "question.md
    format")."""
    try:
        tokens = list(tokenize.generate_tokens(io.StringIO(code).readline))
    except (tokenize.TokenError, SyntaxError):
        return False  # code that does not tokenize fails elsewhere, with a clearer message
    for token in tokens:
        if token.type in (tokenize.COMMENT, tokenize.NL, tokenize.NEWLINE, tokenize.ENCODING):
            continue  # comments and blank lines may come before the docstring
        if token.type != tokenize.STRING:
            return False  # the module has no docstring
        prefix = re.match(r"[A-Za-z]*", token.string).group(0).lower()
        return "\\" in token.string and "r" not in prefix
    return False


def _data_path(name: str, profile: Profile = PYTHON) -> PurePosixPath:
    """A data file's path inside the exercise folder, or DraftError: no absolute path,
    no "..", no hidden part, no Python file, none of the exercise's own files, and no code
    file of the draft's language (`profile`)."""
    # Checked after PurePosixPath has normalised it: "./hints.md" is hints.md.
    path = PurePosixPath(name)
    if (path.is_absolute() or ".." in path.parts or not path.parts or name.startswith("~")
            or any(part.startswith(".") for part in path.parts) or str(path) in OWN_FILES
            or path.suffix == ".py"):
        raise DraftError(f"data file {name!r}: give a relative path inside the exercise "
                         "folder, not a Python file or one of student.py / test_student.py "
                         "/ hints.md / question.md")
    # Code goes in its own fields (student_c, driver_c, student_h, given_files; a C++
    # draft's student_cpp, driver_cpp), where the checks and the question see it, never in
    # a data file. .c and .h are refused in every language, as they were before C++.
    language = profile.compiled
    if path.suffix in {".c", ".h"} | ({language.suffix} if language else set()):
        title = language.title if language else "C"
        student = profile.student_field if language else "student_c"
        driver = profile.driver_field if language else "driver_c"
        raise DraftError(f"data file {name!r}: {title} code is not a data file; give it in "
                         f"{student}, {driver}, student_h or given_files")
    return path


def _closest(code: str, old: str) -> str:
    """The reference line most like the first line of `old`, copied exactly: a model's
    `old` often differs only in quotes or indentation, and repair needs the real text."""
    lines = [line for line in code.splitlines() if line.strip()]
    first = old.strip().splitlines()[0] if old.strip() else old
    match = difflib.get_close_matches(first.strip(), [line.strip() for line in lines], n=1,
                                      cutoff=0.5)
    if not match:
        return ""
    exact = next(line for line in lines if line.strip() == match[0])
    return f"; the closest line in reference.py is, exactly: {exact!r}"


def apply_mutant(reference: str, mutant: MutantDraft, language: str = "python") -> str:
    """The reference with the mutant's replacements, and its docstring (in C and C++ its
    opening comment) saying the bug."""
    code = reference
    found = compiled.get(language)
    suffix = found.suffix if found else ".py"
    # Each replacement must hit exactly one place, so the mutant is the change it states.
    for r in mutant.replacements:
        count = code.count(r.old)
        if count != 1:
            raise DraftError(f"mutant {mutant.name}: {r.old!r} occurs {count} times in "
                             f"reference{suffix}; `old` must be exact text that occurs once"
                             + _closest(code, r.old))
        code = code.replace(r.old, r.new)
    if code == reference:
        raise DraftError(f"mutant {mutant.name} changes nothing")
    if found:
        # A comment, not a docstring, which would not compile; one line in place of the
        # reference's opening one-line comment, so a diff shows only the bug. C++ compiles
        # the same /* */ comment; its reference may open with a // line instead, which is
        # replaced too.
        note = f"/* Mutant: {mutant.bug.rstrip('.').replace('*/', '* /')}. */"
        lines = code.splitlines()
        first = lines[0].strip() if lines else ""
        if (first.startswith("/*") and first.endswith("*/")) or (
                found is compiled.CPP and first.startswith("//")):
            return "\n".join([note, *lines[1:]]) + "\n"
        return f"{note}\n{code}"
    doc = f'"""Mutant: {mutant.bug.rstrip(".")}."""'
    try:
        first = ast.parse(code).body[0]
    except (SyntaxError, IndexError):
        return f"{doc}\n{code}"
    lines = code.splitlines()
    if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) \
            and isinstance(first.value.value, str):
        lines[first.lineno - 1:first.end_lineno] = [doc]  # replace the reference's docstring
        return "\n".join(lines) + "\n"
    return f"{doc}\n{code}"
