# Highest reading so far

> learn mode · implementation · easy

**Contents:** [Concept](#concept) · [Task](#task) · [Input](#input) · [Output](#output) · [Example](#example) · [Constraints](#constraints) · [Slides](#slides) · [How to run](#how-to-run)

---

## Concept

Each object has its own fields. A method can read a value stored by an earlier
call on that same object, even after calls on other objects.

---

## Task

Implement `record(int value)` and `peak()` in `Student`. Each instance represents
one station. Report the largest reading recorded at that station so far.

## Input

The given driver reads one or more space-separated integers for one station.

## Output

After each reading the driver prints the station's current peak on its own line.

## Example

```text
Input
-4 -8 2
Output
-4
-4
2
```

## Constraints

1. Each reading is between **-1000 and 1000** inclusive.
2. Callers only ask for a peak after recording at least one value.
3. Two stations must work independently.

## Slides

Synthetic example for practising instance fields.

---

## How to run

With a Java course image built and Docker running, run `tutor doctor <course> --smoke` with your course folder. This checks the example in a temporary copy.
