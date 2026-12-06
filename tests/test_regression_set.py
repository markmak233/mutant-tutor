"""The regression set in examples/regression/: plan items a C course can generate from.

The set is a fixed list of plan items over the synthetic C lectures (examples/lectures/
c-workshop), generated again when C's prompts change, so two versions of a prompt are
compared on the same items (docs/design/execution.md, "C"). Nothing is generated here: the
tests check that the pipeline would accept every item as it accepts a plan's, and that each
item cites sections the lectures have. An item the pipeline refuses would end a paid run at
its first line.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tutor.materials.html import read_html

# The plan's own checks live with the graph, which needs the `gen` extra.
pytest.importorskip("langgraph")

from tutor.graph.batch import blocking_problems  # noqa: E402
from tutor.graph.languages import C  # noqa: E402

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
SET = EXAMPLES / "regression" / "c-workshop.json"
LECTURES = EXAMPLES / "lectures" / "c-workshop"


def _items():
    """The set, read as the pipeline reads a C plan: a wrong field or value fails here."""
    rows = json.loads(SET.read_text(encoding="utf-8"))
    return C.batch_plan.model_validate({"items": rows}).items


def _labels() -> dict[str, list[str]]:
    """Each lecture's section labels in order ("week2" -> ["2.1", ..., "2.8"]), read the way
    a course reads the same files."""
    return {path.stem: [page.label for page in read_html(path)]
            for path in sorted(LECTURES.glob("*.html"))}


def test_the_pipeline_accepts_every_item():
    items = _items()
    # No repeated id, no unknown lecture, every slide range in the plan's form; no id is
    # taken, as the set runs in a batch of its own.
    assert blocking_problems(items, sorted(_labels()), existing=[]) == []
    # Every item tells the model what to check, as an approved plan's items do.
    assert all(item.notes.strip() for item in items)


def test_every_item_cites_sections_the_lectures_have():
    labels = _labels()
    for item in _items():
        first, last = item.slides.split("-")
        sections = labels[item.lecture]
        # Both ends exist, in order: a range past the lecture's end would send the model
        # less than the item says, without an error.
        assert first in sections and last in sections, item.id
        assert sections.index(first) <= sections.index(last), item.id


def test_the_set_covers_what_c_exercises_differ_in():
    items = _items()
    # Both shapes (a whole program, functions with a given driver) and every lecture: the
    # C prompts treat the two shapes differently, and week 3 is where malloc comes in.
    assert {item.interface for item in items} == {"file", "function"}
    assert {item.lecture for item in items} == set(_labels())
    # More than one exercise type, so a prompt change that breaks one type shows.
    assert len({item.type for item in items}) >= 2
