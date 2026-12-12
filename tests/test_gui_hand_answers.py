"""Hand-calculation answers on the exercise page (gui/hand_answers.py, routes/pages.py).

Synthetic courses only: verifies AST constant parsing, byte-preserving atomic saves, strict
number validation, concurrent-edit digest checks, and host vs container save notices.
"""

from __future__ import annotations

import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

import pytest

pytest.importorskip("flask")  # the `gui` extra

from tutor.gui import courses, hand_answers, tasks  # noqa: E402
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
    "__import__('os')", "１２", "12\n3", "12\n", "9" * 65,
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


def test_save_and_run_my_tests_saves_first_and_starts_container_task(root, client, monkeypatch):
    monkeypatch.setattr(courses, "container_problem", lambda course: None)
    started = []
    student = root / "demo-course" / "batches" / BATCH / "exercises" / "q1" / "student.py"

    def fake_start(course_root, title, commands, env, meta=None):
        # By the time the task starts, the saved numbers must already be on disk.
        assert b"TOTAL = 25.5" in student.read_bytes()
        started.append((title, commands, meta))
        return tasks.Task("20261211-200000-abcdef", course_root, title, "running", "", None,
                          commands, [], 1, meta or {})

    monkeypatch.setattr(tasks, "start", fake_start)

    page = client.get(f"/c/demo-course/b/{BATCH}/e/q1/", base_url=BASE).get_data(as_text=True)
    assert "Save and run my tests" in page and "Save answers" in page

    # Invalid input must never start the test task.
    digest = hashlib.sha256(student.read_bytes()).hexdigest()
    bad = post(client, f"/c/demo-course/b/{BATCH}/e/q1/answers",
               {"digest": digest, "ans_TOTAL": "oops", "ans_DELTA": "1", "after": "test"})
    assert bad.status_code == 400 and started == []

    # Valid input saves student.py and starts `tutor test` in the container.
    ok = post(client, f"/c/demo-course/b/{BATCH}/e/q1/answers",
              {"digest": digest, "ans_TOTAL": "25.5", "ans_DELTA": "1", "after": "test"})
    assert ok.status_code == 303
    assert ok.headers["Location"] == "/c/demo-course/tasks/20261211-200000-abcdef/"
    title, (command,), meta = started[0]
    assert title == "Run my tests: q1"
    saved_digest = hashlib.sha256(student.read_bytes()).hexdigest()
    assert command[1:] == ["-m", "tutor", "test", str(student.parent.resolve()),
                           "--source-digest", saved_digest]
    assert meta == {"kind": "learner-test", "batch": BATCH, "exercise": "q1"}

    # If Docker is stopped, saving still succeeds and the notice explains why nothing ran.
    monkeypatch.setattr(courses, "container_problem", lambda course: "docker-stopped")
    digest2 = hashlib.sha256(student.read_bytes()).hexdigest()
    stopped = post(client, f"/c/demo-course/b/{BATCH}/e/q1/answers",
                   {"digest": digest2, "ans_TOTAL": "30", "ans_DELTA": "1", "after": "test"})
    assert stopped.status_code == 303
    assert stopped.headers["Location"].endswith("/e/q1/?notice=docker-stopped")
    assert b"TOTAL = 30" in student.read_bytes()
    assert len(started) == 1


def test_host_course_shows_save_only_and_never_starts_task(root, client, monkeypatch):
    toml = root / "demo-course" / "workspace.toml"
    _write(toml, 'course = "demo"\n[requires]\npython = "3.11"\n[isolation]\nrunner = "host"\n')
    monkeypatch.setattr(tasks, "start", lambda *a, **k: pytest.fail("nothing may start"))

    page = client.get(f"/c/demo-course/b/{BATCH}/e/q1/", base_url=BASE).get_data(as_text=True)
    assert "Save answers" in page and "Save and run my tests" not in page
    assert "<code>pytest</code>" in page

    student = root / "demo-course" / "batches" / BATCH / "exercises" / "q1" / "student.py"
    digest = hashlib.sha256(student.read_bytes()).hexdigest()
    response = post(client, f"/c/demo-course/b/{BATCH}/e/q1/answers",
                    {"digest": digest, "ans_TOTAL": "42", "ans_DELTA": "0", "after": "test"})
    assert response.status_code == 303
    assert "notice=answers-saved-host" in response.headers["Location"]
    assert b"TOTAL = 42" in student.read_bytes()


def test_per_constant_results_match_latest_run_and_flag_stale_edits(root, client):
    student = root / "demo-course" / "batches" / BATCH / "exercises" / "q1" / "student.py"
    snap_hash = hashlib.sha256(student.read_bytes()).hexdigest()[:12]
    attempts_file = root / "demo-course" / "attempts" / "attempts.jsonl"

    # Older records without `tests` leave the two-column table intact.
    _write(attempts_file, json.dumps({
        "time": "2026-12-11T20:00:00", "batch": BATCH, "exercise": "q1",
        "result": "failed", "passed": 1, "failed": 1, "first_error": SECRET,
    }) + "\n")
    before_page = client.get(
        f"/c/demo-course/b/{BATCH}/e/q1/", base_url=BASE).get_data(as_text=True)
    assert "<th>Result</th>" not in before_page and SECRET not in before_page

    # A newer run with per-test outcomes (exact, lowercase and parametrized) populates chips.
    _write(attempts_file, json.dumps({
        "time": "2026-12-11T20:05:00", "batch": BATCH, "exercise": "q1",
        "result": "failed", "passed": 2, "failed": 1, "first_error": SECRET,
        "code": f"code/{BATCH}/q1/{snap_hash}.py",
        "tests": {
            "test_TOTAL": "failed",
            "test_delta": "passed",
            "test_check[RATIO]": "passed",
            "test_TOTAL_OTHER": "passed",  # must never override TOTAL
        },
    }) + "\n")
    page = client.get(f"/c/demo-course/b/{BATCH}/e/q1/", base_url=BASE).get_data(as_text=True)
    assert "<th>Result</th>" in page
    assert "Last run: 2026-12-11 20:05:00." in page
    assert "changed since then" not in page
    assert '<span class="chip chip-failed">failed</span>' in page
    assert '<span class="chip chip-passed">passed</span>' in page
    assert SECRET not in page

    # Editing student.py afterwards marks the shown results as predating the edit.
    digest = hashlib.sha256(student.read_bytes()).hexdigest()
    assert post(client, f"/c/demo-course/b/{BATCH}/e/q1/answers",
                {"digest": digest, "ans_TOTAL": "10", "ans_DELTA": "-3.5"}).status_code == 303
    after_edit = client.get(
        f"/c/demo-course/b/{BATCH}/e/q1/", base_url=BASE).get_data(as_text=True)
    assert "has changed since then" in after_edit

    # A passing run writes no snapshot file (`code` absent), yet `code_hash` still detects
    # a subsequent edit to student.py.
    passed_hash = hashlib.sha256(student.read_bytes()).hexdigest()[:12]
    _write(attempts_file, json.dumps({
        "time": "2026-12-11T20:10:00", "batch": BATCH, "exercise": "q1",
        "result": "passed", "passed": 2, "failed": 0,
        "code_hash": passed_hash,
        "tests": {"test_TOTAL": "passed", "test_delta": "passed"},
    }) + "\n")
    passed_page = client.get(
        f"/c/demo-course/b/{BATCH}/e/q1/", base_url=BASE).get_data(as_text=True)
    assert "Last run: 2026-12-11 20:10:00." in passed_page
    assert "changed since then" not in passed_page

    digest2 = hashlib.sha256(student.read_bytes()).hexdigest()
    assert post(client, f"/c/demo-course/b/{BATCH}/e/q1/answers",
                {"digest": digest2, "ans_TOTAL": "99", "ans_DELTA": "-3.5"}).status_code == 303
    after_pass_edit = client.get(
        f"/c/demo-course/b/{BATCH}/e/q1/", base_url=BASE).get_data(as_text=True)
    assert "has changed since then" in after_pass_edit

    # The later append wins even in the same second. With no per-test map in that run,
    # the earlier run's chips must no longer be shown.
    with attempts_file.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({
            "time": "2026-12-11T20:10:00", "batch": BATCH, "exercise": "q1",
            "result": "failed", "passed": 0, "failed": 2,
        }) + "\n")
    newest_no_map = client.get(
        f"/c/demo-course/b/{BATCH}/e/q1/", base_url=BASE).get_data(as_text=True)
    assert "<th>Result</th>" not in newest_no_map


def test_utf8_bom_and_coding_cookie_preserve_first_line_bytes(root, client):
    """A UTF-8 BOM (e.g. from Windows Notepad) or coding comment on line 1 must never
    shift byte offsets and corrupt `TOTAL = None` into `TOTAL5one`."""
    student = root / "demo-course" / "batches" / BATCH / "exercises" / "q1" / "student.py"
    initial = b"\xef\xbb\xbfTOTAL = None\r\nDELTA = -2\r\n"
    student.write_bytes(initial)

    page = client.get(f"/c/demo-course/b/{BATCH}/e/q1/", base_url=BASE).get_data(as_text=True)
    assert 'name="ans_TOTAL"' in page and 'value="-2"' in page

    digest = hashlib.sha256(initial).hexdigest()
    response = post(client, f"/c/demo-course/b/{BATCH}/e/q1/answers",
                    {"digest": digest, "ans_TOTAL": "5", "ans_DELTA": "-2.5"})
    assert response.status_code == 303
    assert student.read_bytes() == b"\xef\xbb\xbfTOTAL = 5\r\nDELTA = -2.5\r\n"

    # A misleading PEP 263 coding comment with multi-byte UTF-8 before `=` also round-trips.
    cookie_src = '# coding: latin-1\nDELTA: "单位" = None\n'.encode()
    student.write_bytes(cookie_src)
    cookie_digest = hashlib.sha256(cookie_src).hexdigest()
    assert post(client, f"/c/demo-course/b/{BATCH}/e/q1/answers",
                {"digest": cookie_digest, "ans_DELTA": "12.5"}).status_code == 303
    assert student.read_bytes() == '# coding: latin-1\nDELTA: "单位" = 12.5\n'.encode()


def test_save_rechecks_source_and_rejects_corrupted_patch(root, client, monkeypatch):
    """Read once for the patch and once before replacement, and reject misaligned spans."""
    student = root / "demo-course" / "batches" / BATCH / "exercises" / "q1" / "student.py"
    digest = hashlib.sha256(student.read_bytes()).hexdigest()
    reads = 0
    real_read_bytes = Path.read_bytes

    def counted_read_bytes(self: Path) -> bytes:
        nonlocal reads
        if self == student:
            reads += 1
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", counted_read_bytes)
    response = post(client, f"/c/demo-course/b/{BATCH}/e/q1/answers",
                    {"digest": digest, "ans_TOTAL": "19", "ans_DELTA": "2"})
    assert response.status_code == 303
    assert reads == 2

    # Direct check of the post-patch invariant against the syntactically valid `TOTAL5one`.
    raw = b"TOTAL = None\n"
    before = hand_answers._parse_raw(raw)
    assert before is not None
    assert not hand_answers._verified_patch(raw, before, b"TOTAL5one\n", {"TOTAL": b"5"})


def test_edit_during_save_is_preserved(root, client, monkeypatch):
    """An IDE save while the form's temp file is being prepared returns a conflict."""
    student = root / "demo-course" / "batches" / BATCH / "exercises" / "q1" / "student.py"
    initial = student.read_bytes()
    changed = initial + b"# Edited in the IDE\r\n"
    copy_mode = hand_answers.shutil.copymode

    def edit_before_replace(source, destination):
        student.write_bytes(changed)
        copy_mode(source, destination)

    monkeypatch.setattr(hand_answers.shutil, "copymode", edit_before_replace)
    response = post(client, f"/c/demo-course/b/{BATCH}/e/q1/answers", {
        "digest": hashlib.sha256(initial).hexdigest(), "ans_TOTAL": "19", "ans_DELTA": "2",
    })
    assert response.status_code == 409
    assert student.read_bytes() == changed
    assert not list(student.parent.glob(".student.py.*.tmp"))


def test_two_tabs_cannot_both_save_the_same_version(root, monkeypatch):
    """Both requests prepare a patch before either checks the file for replacement."""
    exercise = root / "demo-course" / "batches" / BATCH / "exercises" / "q1"
    student = exercise / "student.py"
    digest = hashlib.sha256(student.read_bytes()).hexdigest()
    ready = Barrier(2, timeout=5)
    copy_mode = hand_answers.shutil.copymode

    def sync_temp_files(source, destination):
        copy_mode(source, destination)
        ready.wait()

    def save(answer):
        try:
            hand_answers.save_answers(exercise, digest, {"ans_TOTAL": answer, "ans_DELTA": "2"})
        except hand_answers.SaveConflict:
            return None
        return answer

    monkeypatch.setattr(hand_answers.shutil, "copymode", sync_temp_files)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(save, ("19", "27")))
    assert results.count(None) == 1
    winner = next(answer for answer in results if answer is not None)
    assert f"TOTAL = {winner}  # fill in" in student.read_text(encoding="utf-8")


def test_existing_large_integer_stays_read_only_and_can_be_saved_around(root, client):
    """Valid Python integers outside the input limit cannot crash or block the form."""
    student = root / "demo-course" / "batches" / BATCH / "exercises" / "q1" / "student.py"
    large = "9" * 310
    initial = f"TOTAL = None\nLARGE = {large}\n".encode()
    student.write_bytes(initial)
    path = f"/c/demo-course/b/{BATCH}/e/q1/"
    response = client.get(path, base_url=BASE)
    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "edit in VS Code" in page and 'name="ans_LARGE"' not in page
    saved = post(client, f"{path}answers", {
        "digest": hashlib.sha256(initial).hexdigest(), "ans_TOTAL": "5",
    })
    assert saved.status_code == 303
    assert student.read_bytes() == f"TOTAL = 5\nLARGE = {large}\n".encode()
