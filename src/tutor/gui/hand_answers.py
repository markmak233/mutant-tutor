"""Read and write top-level numeric constants in a hand-calculation exercise's student.py.

On a batch generated with `hide_answers` (hand-calculation exercises), the learner works
numbers out by hand and writes them into `student.py` as named top-level constants, each
starting as `None` (docs/design/generation.md, "Hand-calculation exercises"). The exercise
page shows an input row per constant so the learner can fill in numbers without opening
VS Code, an explicit exception to "Solving stays in the IDE" (docs/design/gui.md).

Safety and scope boundaries:
- Only exercises whose batch hides answers (`tutor.answer_hiding.hides_answers`) and that
  have a plain `student.py` file get a sheet; `solutions/` and `test_student.py` are never
  read.
- Only single-name top-level assignments (`NAME = ...` or `NAME: T = ...`, public names
  not starting with `_`, assigned once at top level) whose value is `None` or a finite
  numeric literal (optional unary `+` or `-`, never `bool`) are editable. Constants whose
  value is an expression (code written in the IDE to compute an answer) are shown
  read-only and their bytes are never touched.
- Every submitted input must be blank (written back as `None`) or match `_NUMBER_RE` and
  parse to a finite `int` or `float`; the parsed number's canonical Python literal is
  written back, so arbitrary code can never enter `student.py`.
- Saving requires the SHA-256 hex digest of `student.py` from when the form rendered,
  parses and patches that exact single byte snapshot (honouring any leading UTF-8 BOM),
  re-parses the patched bytes to verify every constant's value and read-only bytes before
  touching disk, and checks the original bytes again immediately before replacing `student.py`.
"""

from __future__ import annotations

import ast
import hashlib
import math
import os
import re
import shutil
import tempfile
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from threading import Lock

from tutor.answer_hiding import hides_answers
from tutor.attempt_records import KIND_RANK
from tutor.gui import courses
from tutor.gui.i18n import N_
from tutor.gui.i18n import gettext_ as _

# Strict ASCII numeric literal: optional sign, digits with optional fraction (or leading
# dot + digits), and optional scientific exponent. `\A...\Z` refuses trailing newlines too;
# rejects underscores, hex/octal/binary prefixes, NaN/Inf words, full-width digits,
# whitespace inside the number and expressions.
_NUMBER_RE = re.compile(r"\A[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
_UTF8_BOM = b"\xef\xbb\xbf"
# Bounds an input box's length so pasting huge digit runs cannot stall int conversion.
_MAX_INPUT_LEN = 64
# Bound conversion of existing integers too: Python can parse hex literals larger than
# str(int) accepts. The form can edit only numbers whose written value fits its limit.
_INTEGER_LIMIT = 10 ** _MAX_INPUT_LEN
# The GUI runs one server per courses root. Serialize the final check and replace across
# its request threads, while each request prepares and syncs its own temp file independently.
_SAVE_LOCK = Lock()
# How much of a read-only expression is shown next to its constant name on one line.
_PREVIEW_CHARS = 60
# Form field prefix so constant names like `digest` never collide with hidden fields.
FIELD_PREFIX = "ans_"
# Chip text for each constant's outcome word, translated when rendered.
OUTCOME_LABELS = {
    "passed": N_("passed"),
    "failed": N_("failed"),
    "error": N_("error"),
    "skipped": N_("skipped"),
}


@dataclass(frozen=True)
class ConstantRow:
    """One top-level constant assignment in student.py, in source order."""

    name: str
    editable: bool  # True when the value is None or a finite number literal, assigned once
    value: str  # pre-filled input text ("" for None), or a one-line preview when read-only
    start: int  # start UTF-8 byte offset of the value expression in student.py
    end: int  # end UTF-8 byte offset of the value expression in student.py


@dataclass(frozen=True)
class AnswerSheet:
    """The parsed constants of student.py and its SHA-256 digest at read time."""

    digest: str
    rows: list[ConstantRow]
    unreadable: str | None = None  # set when student.py has a syntax or UTF-8 error

    @property
    def has_editable(self) -> bool:
        """Whether at least one constant can be edited and saved from the page."""
        return any(row.editable for row in self.rows)


@dataclass(frozen=True)
class ConstantResults:
    """Per-constant outcomes matched from the latest logged test run."""

    time: str  # local timestamp of the run
    outcomes: dict[str, str]  # constant name -> "passed" | "failed" | "error" | "skipped"
    changed_since: bool  # True when student.py's digest differs from that run's snapshot


def constant_results(sheet: AnswerSheet | None,
                     attempts: Sequence[courses.Attempt]) -> ConstantResults | None:
    """Match the newest logged run's per-test outcomes to `sheet`'s constant names.

    Only `attempts[0]` (the actual latest run) is used: if a newer run recorded no per-test
    outcomes, older runs are not shown as the latest. Matches `test_<NAME>` (exact or unique
    case-insensitive), `<NAME>`, and parametrized ids `test_...[<NAME>]`, without reading
    test_student.py or solutions/.
    """
    if sheet is None or not sheet.rows or not attempts:
        return None
    latest = attempts[0]
    if not latest.tests:
        return None
    names = [row.name for row in sheet.rows]
    exact = {name: name for name in names}
    lower_counts = Counter(name.lower() for name in names)
    unique_lower = {name.lower(): name for name in names if lower_counts[name.lower()] == 1}

    def match_name(candidate: str) -> str | None:
        return exact.get(candidate) or unique_lower.get(candidate.lower())

    raw_kinds: dict[str, str] = {}
    for test_id, kind in latest.tests.items():
        if kind not in KIND_RANK:
            continue
        base, has_bracket, rest = test_id.partition("[")
        stem = base[5:] if base.startswith("test_") else base
        target = match_name(stem)
        if target is None and has_bracket and rest.endswith("]"):
            target = match_name(rest[:-1].strip("\"'"))
        if target is None:
            continue
        previous = raw_kinds.get(target)
        if previous is None or KIND_RANK[kind] > KIND_RANK[previous]:
            raw_kinds[target] = kind
    if not raw_kinds:
        return None
    outcomes = {name: ("error" if kind == "errors" else kind)
                for name, kind in raw_kinds.items()}
    # Compare the tested file's 12-hex SHA-256 (`code_hash`, recorded for passing and
    # failing runs alike, or an older record's `code` stem) against the current file digest.
    changed_since = bool(latest.code_hash and not sheet.digest.startswith(latest.code_hash))
    return ConstantResults(time=latest.time, outcomes=outcomes, changed_since=changed_since)


class SaveConflict(Exception):
    """student.py changed on disk (or could not be written) since the form was rendered."""

    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def _changed_file() -> SaveConflict:
    """The same conflict message for an edit before a request or while it was saving."""
    return SaveConflict(
        _("Nothing was saved: student.py changed outside this page since it opened. "
          "The current values from the file are shown below."))


def _student_file(exercise_dir: Path) -> Path | None:
    """The exercise's plain student.py when its batch hides answers; None otherwise."""
    if not hides_answers(exercise_dir):
        return None
    path = exercise_dir / "student.py"
    if path.is_symlink() or not path.is_file():
        return None
    return path


def _line_starts(body: bytes, offset: int) -> list[int]:
    """0-indexed byte offset in the full file where each 1-indexed AST line begins.
    `offset` accounts for an optional 3-byte UTF-8 BOM stripped before `ast.parse(str)`.
    `bytes.splitlines(keepends=True)` splits on `\\n`, `\\r\\n` and `\\r` only, matching
    Python's tokenizer, and `ast.parse` on a `str` reports UTF-8 byte column offsets."""
    starts = [offset]
    for line in body.splitlines(keepends=True):
        starts.append(starts[-1] + len(line))
    return starts


def _top_assignments(tree: ast.Module) -> list[tuple[str, ast.expr]]:
    """Public single-target top-level assignments (`X = v` and `X: T = v`), in order."""
    found: list[tuple[str, ast.expr]] = []
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1:
            target = node.targets[0]
            if isinstance(target, ast.Name) and not target.id.startswith("_"):
                found.append((target.id, node.value))
        elif (isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name)
              and node.simple == 1 and node.value is not None
              and not node.target.id.startswith("_")):
            found.append((node.target.id, node.value))
    return found


def _literal_number(node: ast.expr) -> int | float | None:
    """The finite int or float of a numeric literal AST node (with optional unary +/-),
    or None when `node` is any other expression (including bool, None or overflowed inf)."""
    sign = 1
    inner = node
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        sign = -1 if isinstance(node.op, ast.USub) else 1
        inner = node.operand
    if isinstance(inner, ast.Constant):
        value = inner.value
        # Integers are finite without conversion to float, which overflows on large values.
        if type(value) is int or (type(value) is float and math.isfinite(value)):
            return sign * value
    return None


def _format_number(value: int | float) -> str:
    """Canonical Python literal text for a finite int or float."""
    if isinstance(value, int):
        return "0" if value == 0 else str(value)
    return "0.0" if value == 0.0 else repr(value)


def _preview(source: str) -> str:
    """Collapse a read-only expression onto one short line for display."""
    flat = " ".join(source.split())
    if len(flat) <= _PREVIEW_CHARS:
        return flat
    return flat[:_PREVIEW_CHARS - 1] + "…"


def _parse_raw(raw: bytes) -> AnswerSheet | None:
    """Parse an already-read student.py byte buffer into an AnswerSheet (single-read helper
    shared by read_sheet, save_answers and post-patch verification)."""
    digest = hashlib.sha256(raw).hexdigest()
    bom = len(_UTF8_BOM) if raw.startswith(_UTF8_BOM) else 0
    body = raw[bom:]
    try:
        # Parse the decoded str (not raw bytes) so UTF-8 BOMs and PEP 263 coding comments
        # cannot shift AST col_offset away from UTF-8 byte offsets in `body`.
        text = body.decode("utf-8")
        tree = ast.parse(text)
    except (UnicodeDecodeError, SyntaxError):
        return AnswerSheet(
            digest=digest, rows=[],
            unreadable=_("student.py has a syntax error: fix it in VS Code, then reload "
                         "this page."))
    candidates = _top_assignments(tree)
    if not candidates:
        return None
    # A name assigned more than once at top level is left read-only so saving is unambiguous.
    counts = Counter(name for name, _ in candidates)
    starts = _line_starts(body, bom)
    rows: list[ConstantRow] = []
    for name, node in candidates:
        start = starts[node.lineno - 1] + node.col_offset
        end = starts[node.end_lineno - 1] + node.end_col_offset
        slice_text = raw[start:end].decode("utf-8").strip()
        if counts[name] > 1:
            rows.append(ConstantRow(name, False, _preview(slice_text), start, end))
            continue
        if isinstance(node, ast.Constant) and node.value is None:
            rows.append(ConstantRow(name, True, "", start, end))
            continue
        number = _literal_number(node)
        if number is not None and (isinstance(number, float) or abs(number) < _INTEGER_LIMIT):
            # Keep the learner's spelling (e.g. "0.50", "1e-4") when it already matches our
            # input grammar; normalize spellings with underscores ("1_000") so re-saving works.
            shown = (slice_text if (_NUMBER_RE.fullmatch(slice_text)
                                    and len(slice_text) <= _MAX_INPUT_LEN)
                     else _format_number(number))
            if len(shown) <= _MAX_INPUT_LEN:
                rows.append(ConstantRow(name, True, shown, start, end))
                continue
        rows.append(ConstantRow(name, False, _preview(slice_text), start, end))
    return AnswerSheet(digest=digest, rows=rows)


def read_sheet(exercise_dir: Path) -> AnswerSheet | None:
    """Parse student.py's top-level constants for a hand-calculation batch; None when the
    exercise is not in a hand-calculation batch or has no top-level constants to show."""
    path = _student_file(exercise_dir)
    if path is None:
        return None
    try:
        raw = path.read_bytes()
    except OSError:
        return None
    return _parse_raw(raw)


def parse_input(raw_input: str) -> str:
    """Turn one form box's text into the canonical Python literal to write (`None`, an int
    literal or a finite float literal). Raises ValueError on anything else."""
    # Surrounding spaces or tabs from pasting out of a calculator are stripped; newlines
    # or other characters fail _NUMBER_RE below.
    cleaned = raw_input.strip(" \t")
    if not cleaned:
        return "None"
    if len(cleaned) > _MAX_INPUT_LEN or not _NUMBER_RE.fullmatch(cleaned):
        raise ValueError("not a number")
    if "." not in cleaned and "e" not in cleaned and "E" not in cleaned:
        return _format_number(int(cleaned))
    number = float(cleaned)
    if not math.isfinite(number):
        raise ValueError("not finite")
    return _format_number(number)


def form_values(form: Mapping[str, str], sheet: AnswerSheet) -> dict[str, str]:
    """Extract {constant_name: submitted_text} for each editable row in `sheet`."""
    return {row.name: form.get(f"{FIELD_PREFIX}{row.name}", "")
            for row in sheet.rows if row.editable}


def _verified_patch(raw: bytes, before: AnswerSheet, updated: bytes,
                    expected: Mapping[str, bytes]) -> bool:
    """Re-parse `updated` and confirm every constant's name, editability and exact value
    bytes match what was intended before touching disk."""
    after = _parse_raw(updated)
    if after is None or after.unreadable or len(after.rows) != len(before.rows):
        return False
    for old_row, new_row in zip(before.rows, after.rows, strict=True):
        if old_row.name != new_row.name or old_row.editable != new_row.editable:
            return False
        actual = updated[new_row.start:new_row.end]
        wanted = (expected[old_row.name] if old_row.editable
                  else raw[old_row.start:old_row.end])
        if actual != wanted:
            return False
    return True


def save_answers(exercise_dir: Path, digest: str,
                 form: Mapping[str, str]) -> tuple[str | None, list[str]]:
    """Validate and atomically write the submitted constants into student.py.

    Returns the saved digest and no problems on success, or no digest and per-field messages
    (HTTP 400, file untouched). Raises SaveConflict (HTTP 409) if the file changed or cannot
    be parsed/written, and FileNotFoundError when the exercise takes no sheet.
    """
    path = _student_file(exercise_dir)
    if path is None:
        raise FileNotFoundError("not a hand-calculation exercise")
    try:
        raw = path.read_bytes()
    except OSError as e:
        raise SaveConflict(_("Nothing was saved: student.py could not be read.")) from e
    if hashlib.sha256(raw).hexdigest() != digest:
        raise _changed_file()
    # Parse only the `raw` bytes verified against `digest`. The later re-read is solely
    # to detect edits while this request was preparing the patch.
    sheet = _parse_raw(raw)
    if sheet is None or sheet.unreadable or not sheet.has_editable:
        raise SaveConflict(
            _("Nothing was saved: student.py has no editable constants to save."))

    replacements: list[tuple[int, int, bytes]] = []
    expected_bytes: dict[str, bytes] = {}
    problems: list[str] = []
    for row in sheet.rows:
        if not row.editable:
            continue
        given = form.get(f"{FIELD_PREFIX}{row.name}", "")
        try:
            literal = parse_input(given)
        except ValueError:
            problems.append(
                _("%(name)s: enter a finite number (such as 12, -3.5 or 1.2e-4), or leave "
                  "it empty for None.") % {"name": row.name})
            continue
        encoded = literal.encode("utf-8")
        expected_bytes[row.name] = encoded
        replacements.append((row.start, row.end, encoded))
    if problems:
        return None, problems

    # Stitch unchanged slices around the editable value spans in forward byte order.
    pieces: list[bytes] = []
    cursor = 0
    for start, end, literal_bytes in replacements:
        pieces.append(raw[cursor:start])
        pieces.append(literal_bytes)
        cursor = end
    pieces.append(raw[cursor:])
    updated = b"".join(pieces)
    if updated == raw:
        return digest, []
    if not _verified_patch(raw, sheet, updated, expected_bytes):
        raise SaveConflict(_("Nothing was saved: the updated file failed a syntax check."))
    _atomic_write(path, updated, raw)
    # Use the bytes just written: another save may replace them before the task is queued.
    return hashlib.sha256(updated).hexdigest(), []


def _atomic_write(path: Path, data: bytes, original: bytes) -> None:
    """Stage and sync `data`, then replace `path` atomically if it still holds `original`."""
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
                mode="wb", dir=path.parent, prefix=".student.py.", suffix=".tmp",
                delete=False) as handle:
            tmp_path = Path(handle.name)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            shutil.copymode(path, tmp_path)
        except OSError:
            pass
        # Recheck after the slow temp-file work. The lock covers other GUI requests;
        # outside editors do not share it, so keep their unchecked window to the rename.
        with _SAVE_LOCK:
            if path.is_symlink() or not path.is_file() or path.read_bytes() != original:
                raise _changed_file()
            os.replace(tmp_path, path)
        tmp_path = None
    except OSError as e:
        raise SaveConflict(
            _("Nothing was saved: student.py could not be written. If it is locked by "
              "another program, close it and try again.")) from e
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
