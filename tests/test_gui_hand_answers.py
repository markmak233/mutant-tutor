"""Hand-calculation answers on the exercise page (gui/hand_answers.py, routes/pages.py).

Synthetic courses only: verifies AST constant parsing, byte-preserving atomic saves, strict
number validation, concurrent-edit digest checks, and host vs container save notices.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

pytest.importorskip("flask")  # the `gui` extra

from tutor.gui import hand_answers  # noqa: E402
from tutor.gui.app import create_app  # noqa: E402

TOKEN = "test-token"
BASE = "http://127.0.0.1:5000"
BATCH = "2026-12-11_hand"
CODE_BATCH = "2026-12-11_code"
SECRET = "987654.321"
HIDING_INI = "[pytest]\naddopts = --tb=no -rN -v\n"


def _write(path: Path, text: str, *, newline: str | None = "\n") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline=newline)


@pytest.fixture
def root(tmp_path):
    """One course with a hand-calculation batch and an ordinary code batch."""
    course = tmp_path / "courses" / "demo-course"
    _write(course / "workspace.toml",
           'course = "demo"\n[requires]\npython = "3.11"\n[isolation]\nrunner = "container"\n')
    # Hand-calculation batch: CRLF endings, non-ASCII annotation/comments, expression and bool.
    hand = course / "batches" / BATCH
    _write(hand / "pytest.ini", HIDING_INI)
    _write(hand / "manifest.json", '{"mode": "review", "exercises": ["q1"]}')
    _write(hand / "exercises" / "q1" / "question.md", "# Work out the totals\n")
    _write(hand / "exercises" / "q1" / "student.py",
           '"""Docstring stays untouched."""\r\n'
           "_PRIVATE = 99\r\n"
           "TOTAL = None  # fill in\r\n"
           'DELTA: "单位" = -3.5  # non-ASCII before =\r\n'
           "RATIO = 3 / 4\r\n"
           "FLAG = True\r\n"
           "DUP = 1\r\n"
           "DUP = 2\r\n",
           newline="")
    _write(hand / "exercises" / "q1" / "test_student.py",
           f"import student\ndef test_TOTAL():\n    assert student.TOTAL == {SECRET}\n")
    _write(hand / "solutions" / "q1" / "reference.py", f"TOTAL = {SECRET}\n")
    _write(hand / "solutions" / "q1" / "skeleton.py",
           '"""Docstring stays untouched."""\r\n_PRIVATE = 99\r\nTOTAL = None  # fill in\r\n')

    # Ordinary code batch: must never get a Your answers form.
    code = course / "batches" / CODE_BATCH
    _write(code / "manifest.json", '{"mode": "learn", "exercises": ["c1"]}')
    _write(code / "exercises" / "c1" / "question.md", "# Write code\n")
    _write(code / "exercises" / "c1" / "student.py", "LIMIT = None\n")
    return tmp_path / "courses"


@pytest.fixture
def client(root):
    app_client = create_app(root, TOKEN, port=5000).test_client()
    assert app_client.get(f"/?token={TOKEN}", base_url=BASE).status_code == 302
    return app_client


def post(client, path: str, data: dict[str, str]):
    """A browser form POST from the GUI's own origin."""
    return client.post(path, data=data, base_url=BASE, headers={"Origin": BASE})


def test_only_hand_calculation_batches_show_the_answers_form(client):
    code_page = client.get(
        f"/c/demo-course/b/{CODE_BATCH}/e/c1/", base_url=BASE).get_data(as_text=True)
    assert "Your answers" not in code_page
    assert post(client, f"/c/demo-course/b/{CODE_BATCH}/e/c1/answers",
                {"digest": "0" * 64, "ans_LIMIT": "5"}).status_code == 404
    # A cross-origin POST without the GUI's Origin header is refused before touching files.
    assert client.post(f"/c/demo-course/b/{BATCH}/e/q1/answers",
                       data={"digest": "0" * 64}, base_url=BASE).status_code == 403

    page = client.get(f"/c/demo-course/b/{BATCH}/e/q1/", base_url=BASE).get_data(as_text=True)
    assert "Your answers" in page
    assert 'name="ans_TOTAL"' in page and 'value="-3.5"' in page
    # Private names are omitted; expressions, bools and duplicate names stay read-only.
    assert "_PRIVATE" not in page
    assert 'name="ans_RATIO"' not in page and "3 / 4" in page
    assert 'name="ans_FLAG"' not in page
    assert 'name="ans_DUP"' not in page
    assert SECRET not in page

    # The Hints tab does not repeat the Question tab's form.
    hints = client.get(
        f"/c/demo-course/b/{BATCH}/e/q1/hints/", base_url=BASE).get_data(as_text=True)
    assert "Your answers" not in hints


def test_saving_replaces_only_editable_value_bytes_and_preserves_crlf(root, client):
    student = root / "demo-course" / "batches" / BATCH / "exercises" / "q1" / "student.py"
    digest = hashlib.sha256(student.read_bytes()).hexdigest()

    response = post(client, f"/c/demo-course/b/{BATCH}/e/q1/answers",
                    {"digest": digest, "ans_TOTAL": " 07.50 ", "ans_DELTA": "",
                     "ans_RATIO": "999", "ans_FLAG": "0"})
    assert response.status_code == 303
    assert "notice=answers-saved" in response.headers["Location"]
    assert "answers-saved-host" not in response.headers["Location"]

    assert student.read_bytes() == (
        '"""Docstring stays untouched."""\r\n'
        "_PRIVATE = 99\r\n"
        "TOTAL = 7.5  # fill in\r\n"
        'DELTA: "单位" = None  # non-ASCII before =\r\n'
        "RATIO = 3 / 4\r\n"
        "FLAG = True\r\n"
        "DUP = 1\r\n"
        "DUP = 2\r\n"
    ).encode()


def test_host_course_save_reminds_to_run_pytest_in_terminal(root, client):
    toml = root / "demo-course" / "workspace.toml"
    _write(toml, 'course = "demo"\n[requires]\npython = "3.11"\n[isolation]\nrunner = "host"\n')
    student = root / "demo-course" / "batches" / BATCH / "exercises" / "q1" / "student.py"
    digest = hashlib.sha256(student.read_bytes()).hexdigest()

    response = post(client, f"/c/demo-course/b/{BATCH}/e/q1/answers",
                    {"digest": digest, "ans_TOTAL": "42", "ans_DELTA": "-1.25e-3"})
    assert response.status_code == 303
    assert "notice=answers-saved-host" in response.headers["Location"]


@pytest.mark.parametrize("bad", [
    "nan", "inf", "-inf", "1e500", "1_000", "0x10", "1 + 2", "True",
    "__import__('os')", "１２", "12\n3", "9" * 65,
])
def test_non_numbers_are_rejected_and_keep_typed_values(root, client, bad):
    student = root / "demo-course" / "batches" / BATCH / "exercises" / "q1" / "student.py"
    before = student.read_bytes()
    digest = hashlib.sha256(before).hexdigest()

    response = post(client, f"/c/demo-course/b/{BATCH}/e/q1/answers",
                    {"digest": digest, "ans_TOTAL": bad, "ans_DELTA": "18.25"})
    assert response.status_code == 400
    assert student.read_bytes() == before
    body = response.get_data(as_text=True)
    assert "TOTAL: enter a finite number" in body
    assert 'value="18.25"' in body


@pytest.mark.parametrize("raw_in, expected", [
    ("", "None"),
    ("   ", "None"),
    ("0", "0"),
    ("-0", "0"),
    ("07", "7"),
    ("+15", "15"),
    ("-42", "-42"),
    (".5", "0.5"),
    ("5.", "5.0"),
    ("-0.0", "0.0"),
    ("1.25e-5", "1.25e-05"),
])
def test_parse_input_normalizes_numbers_to_python_literals(raw_in, expected):
    assert hand_answers.parse_input(raw_in) == expected


def test_concurrent_vscode_edit_returns_409_without_overwriting(root, client):
    student = root / "demo-course" / "batches" / BATCH / "exercises" / "q1" / "student.py"
    stale_digest = hashlib.sha256(student.read_bytes()).hexdigest()
    # Simulate an edit saved in VS Code while the browser tab was open.
    edited = student.read_bytes().replace(b"TOTAL = None", b"TOTAL = 888")
    student.write_bytes(edited)

    response = post(client, f"/c/demo-course/b/{BATCH}/e/q1/answers",
                    {"digest": stale_digest, "ans_TOTAL": "111", "ans_DELTA": "2"})
    assert response.status_code == 409
    assert student.read_bytes() == edited
    body = response.get_data(as_text=True)
    assert "changed outside this page" in body
    assert 'value="888"' in body


def test_broken_syntax_in_student_py_renders_cleanly_without_500(root, client):
    student = root / "demo-course" / "batches" / BATCH / "exercises" / "q1" / "student.py"
    _write(student, "TOTAL = (\n")

    response = client.get(f"/c/demo-course/b/{BATCH}/e/q1/", base_url=BASE)
    assert response.status_code == 200
    assert "syntax error" in response.get_data(as_text=True)
