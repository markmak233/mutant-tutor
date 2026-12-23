"""The regression sets in examples/regression/: plan items a C, C++, Java or SQL course can generate
from.

A set is a fixed list of plan items over a language's synthetic lectures
(examples/lectures/c-workshop, cpp-workshop), generated again when that language's prompts
change, so two versions of a prompt are compared on the same items
(docs/design/execution.md, "C"). Nothing is generated here: the tests check that the pipeline
would accept every item as it accepts a plan's, and that each item cites sections the
lectures have. An item the pipeline refuses would end a paid run at its first line.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tutor.materials.html import read_html

# The plan's own checks live with the graph, which needs the `gen` extra.
pytest.importorskip("langgraph")

from tutor.graph.batch import blocking_problems  # noqa: E402
from tutor.graph.languages import PROFILES  # noqa: E402

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
# Each set: its file and lectures folder (one name), and the language whose plan it is.
SETS = {"c-workshop": "c", "cpp-workshop": "cpp", "java-workshop": "java",
        "sql-workshop": "sql"}
each_set = pytest.mark.parametrize("name", SETS)


def _items(name: str):
    """The set, read as the pipeline reads a plan of its language: a wrong field or value
    (a C++ set's item with framework "c", for one) fails here."""
    rows = json.loads((EXAMPLES / "regression" / f"{name}.json").read_text(encoding="utf-8"))
    return PROFILES[SETS[name]].batch_plan.model_validate({"items": rows}).items


def _labels(name: str) -> dict[str, list[str]]:
    """Each lecture's section labels in order ("week2" -> ["2.1", ..., "2.8"]), read the way
    a course reads the same files."""
    return {path.stem: [page.label for page in read_html(path)]
            for path in sorted((EXAMPLES / "lectures" / name).glob("*.html"))}


def test_every_set_in_the_folder_is_checked_here():
    found = {path.stem for path in (EXAMPLES / "regression").glob("*.json")}
    assert found == set(SETS)


@each_set
def test_the_pipeline_accepts_every_item(name):
    items = _items(name)
    # No repeated id, no unknown lecture, every slide range in the plan's form; no id is
    # taken, as the set runs in a batch of its own.
    assert blocking_problems(items, sorted(_labels(name)), existing=[]) == []
    # Every item tells the model what to check, as an approved plan's items do.
    assert all(item.notes.strip() for item in items)


@each_set
def test_every_item_cites_sections_the_lectures_have(name):
    labels = _labels(name)
    for item in _items(name):
        first, last = item.slides.split("-")
        sections = labels[item.lecture]
        # Both ends exist, in order: a range past the lecture's end would send the model
        # less than the item says, without an error.
        assert first in sections and last in sections, item.id
        assert sections.index(first) <= sections.index(last), item.id


@each_set
def test_the_set_covers_what_its_exercises_differ_in(name):
    items = _items(name)
    # Both shapes (a whole program, functions with a given driver) and every lecture: the
    # prompts treat the two shapes differently, and week 3 is where malloc (C) and classes
    # that own memory (C++) come in.
    # SQL has a single query interface, with data supplied by the runner.
    expected = {"query"} if SETS[name] == "sql" else {"file", "function"}
    assert {item.interface for item in items} == expected
    assert {item.lecture for item in items} == set(_labels(name))
    # More than one exercise type, so a prompt change that breaks one type shows.
    assert len({item.type for item in items}) >= 2


def test_the_cpp_set_has_items_on_classes():
    """What C++ adds to C's shapes: a function exercise whose student writes a class's
    member functions, declared in the given header."""
    on_classes = [item for item in _items("cpp-workshop")
                  if item.interface == "function" and "class" in item.notes.lower()]
    assert len(on_classes) >= 2
