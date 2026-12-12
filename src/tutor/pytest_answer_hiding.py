"""Keep hand-calculation details out of pytest output, including mixed host runs."""

import warnings
from contextlib import nullcontext
from dataclasses import replace
from pathlib import Path

import pytest

from tutor.answer_hiding import HIDE_ANSWERS_OPTION, exercise_folder, hides_answers
from tutor.attempt_records import short_error

# A pytest session may reach many tests in one batch. Read its settings once per folder.
_HIDDEN = pytest.StashKey[dict[Path, bool]]()
_HIDDEN_DETAIL = "Hand-calculation failure details hidden."


def _hidden(config, path: Path) -> bool:
    """The isolated runner sets an explicit option. A host run checks each test's batch."""
    if config.getoption(HIDE_ANSWERS_OPTION):
        return True
    folder = exercise_folder(path)
    if folder is None:
        return False
    hidden = config.stash.setdefault(_HIDDEN, {})
    if folder not in hidden:
        hidden[folder] = hides_answers(folder)
    return hidden[folder]


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_collection_modifyitems(config, items):
    """Replace pytest's parameter-derived display text without changing test inputs."""
    cases = {}
    for item in items:
        if not isinstance(item, pytest.Function):
            continue
        name, bracket, suffix = item.name.partition("[")
        # Keep simple labels such as [TOTAL], which the GUI uses to match constants.
        # Pytest's automatic IDs for numeric answers cannot be identifiers.
        if not bracket or (suffix.endswith("]") and suffix[:-1].isidentifier()):
            continue
        if not _hidden(config, item.path):
            continue

        # Distinguish multiple cases of the same test, even when their values are hidden.
        # Keep the old name as a -k keyword so existing selections still work. Pytest's
        # nodeid is read-only. Pytest 9.2 uses a structured ID instead of the old string.
        prefix = item.nodeid.removesuffix(item.name) + name
        cases[prefix] = index = cases.get(prefix, 0) + 1
        item.extra_keyword_matches.add(item.name)
        case = f"case-{index}"
        item.name = f"{name}[{case}]"
        if (structured_id := getattr(item, "id", None)) is None:
            item._nodeid = f"{prefix}[{case}]"
        else:
            item._id = replace(structured_id, params=case)
    # The rest of collection, including -k and last-failed handling, sees the safe names.
    yield


def _hide_report(report) -> None:
    """Keep outcomes and the private first error, while replacing public failure text."""
    if report.failed:
        report._tutor_first_error = short_error(report)
        report.longrepr = _HIDDEN_DETAIL
    elif report.skipped and isinstance(report.longrepr, tuple):
        path, line, _ = report.longrepr
        report.longrepr = (path, line, "Skipped")
    if hasattr(report, "wasxfail"):
        report.wasxfail = "Expected failure"
    report.sections.clear()  # captured stdout, stderr and logs can contain answer values


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_runtest_makereport(item):
    """Redact before a test report reaches terminal, summary, or JUnit hooks."""
    outcome = yield
    if _hidden(item.config, item.path):
        _hide_report(outcome.get_result())


@pytest.hookimpl(hookwrapper=True, tryfirst=True)
def pytest_make_collect_report(collector):
    """Import failures and warnings can also expose the values used in the test file."""
    hidden = _hidden(collector.config, collector.path)
    with warnings.catch_warnings(record=True) if hidden else nullcontext():
        outcome = yield
    if hidden:
        _hide_report(outcome.get_result())


@pytest.hookimpl(hookwrapper=True, trylast=True)
def pytest_runtest_protocol(item):
    """Keep warnings from reaching pytest's outer warning summary for this item only.

    The inner context records warnings without changing their filters, so a warning treated
    as an error still fails the same test.
    """
    hidden = _hidden(item.config, item.path)
    with warnings.catch_warnings(record=True) if hidden else nullcontext():
        yield
