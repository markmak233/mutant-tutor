# Regression sets

A regression set is a fixed list of plan items: the same items are generated again when a
language's prompts change, so that two versions of a prompt are compared on the same work
(`docs/design/execution.md`, "C"). The items cite the synthetic lectures in
[`../lectures/`](../lectures/), so a set holds no course's material and anyone can run it.

| File | Lectures | Items |
|---|---|---|
| `sql-workshop.json` | `../lectures/sql-workshop` | 4 covering filtering, counting, outer joins and subqueries |
| `java-workshop.json` | `../lectures/java-workshop` | 4 covering stdin, instance state, list traversal and exceptions |
| `c-workshop.json` | `../lectures/c-workshop` | 9: three whole programs and six function exercises, one of them a debugging exercise, over the three weeks |
| `cpp-workshop.json` | `../lectures/cpp-workshop` | 10: four whole programs and six function exercises, two of them on a class's member functions and one a debugging exercise, over the three weeks |

Each item has the fields of a plan's item (`id`, `knowledge_point`, `lecture`, `slides`,
`type`, `interface`, `framework`, `notes`, `reason`); `tests/test_regression_set.py` reads
the file as the pipeline reads a plan and checks that every cited section exists.

An item that changes starts again: runs made before the change say nothing about it. Two
items of the C++ set were rewritten on 2026-12-07, after its first two runs (`cpp-v1`,
`cpp-v2`): `longest-word-per-line` asked for a string stream, which the lectures do not
teach, and now finds a line's words by their positions; `clamp-and-count` asked for a
function the slide prints whole, and is now `order-and-longest-run`. The other eight are
as those runs had them.

A run calls real models, so it is started by hand, on a course made for it from the
workshop's lectures (`../lectures/README.md`, "Using them"), never on a course in use. The
course's lectures are read into its cache first (the Lectures page does it, or
`python -m tutor.materials <the course's lectures folder>`); without that every item stops
with "no cached pages" before any model is called:

```bash
python -m tutor.graph items examples/regression/c-workshop.json --batch c-v1
```

Each item goes through the pipeline of a batch's item (generate, oracle, validate, repair),
with no plan and no approval; its result is a line in the batch's `generation.jsonl`. An
item that stops on an error does not stop the others, and the same command again goes on
with the items that have no result yet. A new run takes a new `--batch` label.

Two runs are then read side by side, from the course's folder:

```bash
python -m tutor.eval compare batches/<date>_p3-c-v1 batches/<date>_p3-c-v2
```

One row per item: its outcome, repair rounds, the check its first draft failed, and
tokens, with a note when the two runs used different models or settings. With
one run per item, nine results show a direction, not a rate: read which rule each first
draft failed, not only the count.
