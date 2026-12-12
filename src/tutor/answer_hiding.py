"""Whether a batch hides its tests' expected values (hand-calculation exercises).

A hand-calculation exercise's answers are the numbers its tests expect, so a failing
test's traceback prints the answer. The generation setting `hide_answers` guards against
that in two places (docs/design/generation.md, "Hand-calculation exercises"):

- it writes a `pytest.ini` in the batch folder (`graph/batch.ANSWER_HIDING_INI`) with
  `--tb=no -rN`, which a pytest started inside the batch reads by itself;
- it is saved in the batch's `run.json`, under the workspace's `batches/.drafts/`.

A run in a temporary copy (`tutor test`, `tutor.hint`) has neither file around it: the
copy holds the exercise's own files only, and refuses any pytest configuration among
them. Those commands ask here instead, and hide the answers themselves.

Pytest also puts parameter values into default case IDs. Its attempts plugin uses the
same batch detection for IDE runs, and an explicit option for the isolated learner run.
Standard library only: `tutor test` must work without the generation extra.
"""

from __future__ import annotations

import configparser
import json
import shlex
from pathlib import Path

# The pytest option that leaves tracebacks out, the part of the batch's pytest.ini that
# hides the answers. Its other options (-rN, -v) only shape the report.
_NO_TRACEBACK = "--tb=no"
HIDE_ANSWERS_OPTION = "--tutor-hide-answers"


def exercise_folder(path: Path) -> Path | None:
    """The enclosing batches/<batch>/exercises/<exercise> folder, if present."""
    for folder in (path, *path.parents):
        if folder.parent.name == "exercises" and folder.parent.parent.parent.name == "batches":
            return folder
    return None


def batch_of(exercise_dir: Path) -> Path:
    """The batch folder of `batches/<batch>/exercises/<exercise>`."""
    return exercise_dir.parent.parent


def hides_answers(exercise_dir: Path) -> bool:
    """True when the exercise's batch was made to hide its expected values: its
    pytest.ini leaves tracebacks out, or its run.json has `hide_answers`. Either one is
    enough, since hiding too much only costs a traceback, and hiding too little shows
    the answer."""
    batch = batch_of(exercise_dir)
    return _ini_hides(batch / "pytest.ini") or _run_hides(
        batch.parent / ".drafts" / batch.name / "run.json")


def _ini_hides(ini: Path) -> bool:
    """The batch's own pytest.ini asks for no tracebacks (`addopts` holds --tb=no), as a
    pytest run from the IDE would read it. An unreadable file counts as not asking."""
    if not ini.is_file():
        return False
    # interpolation=None: a `%` in an option is text, not a reference to another key.
    parser = configparser.ConfigParser(interpolation=None)
    try:
        parser.read(ini, encoding="utf-8")
        addopts = parser.get("pytest", "addopts", fallback="")
        return _NO_TRACEBACK in shlex.split(addopts)
    except (configparser.Error, OSError, UnicodeDecodeError, ValueError):
        return False


def _run_hides(run_json: Path) -> bool:
    """The batch's saved generation settings say hide_answers. Written by the pipeline as
    a bool (`graph/__main__._write_run`); the GUI's own reading also takes "true"."""
    try:
        data = json.loads(run_json.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    settings = data.get("settings") if isinstance(data, dict) else None
    if not isinstance(settings, dict):
        return False
    return str(settings.get("hide_answers", "")).lower() == "true"
