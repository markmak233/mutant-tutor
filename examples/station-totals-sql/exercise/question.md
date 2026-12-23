# Rainfall by station

> learn mode · implementation · easy

**Contents:** [Concept](#concept) · [Task](#task) · [Input](#input) · [Output](#output) · [Example](#example) · [Constraints](#constraints) · [Slides](#slides) · [How to run](#how-to-run)

---

## Concept

A station can have several readings, one reading, or none. A report with
one row per station must keep stations that have no matching readings.
A missing measurement is stored as NULL.

---

## Task

Write a single SQLite query that reports the total rainfall at every station.

## Input

| Table | Columns |
| --- | --- |
| stations | id INTEGER (unique, non-null) |
| readings | station_id INTEGER, mm INTEGER |

Every reading belongs to an existing station. Only mm can be NULL.

## Output

Return exactly two columns named id and total, in ascending id order.
Use zero when a station has no known rainfall.

## Example

```text
stations: (2), (1), (3)
readings: (1, 4), (1, 4), (2, NULL)
result:
1  8
2  0
3  0
```

## Constraints

1. Count **every** reading, including repeated amounts.
2. Known measurements are **nonnegative integers**.
3. Both tables may be empty.

## Slides

Synthetic example for practising joins and grouping.

---

## How to run

With a SQL course image built and Docker running, run `tutor doctor <course> --smoke` with your course folder. This checks the example in a temporary copy.
