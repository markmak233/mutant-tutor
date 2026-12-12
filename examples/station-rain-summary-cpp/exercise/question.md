# Rain by station

> learn mode · implementation · easy

**Contents:** [Concept](#concept) · [Task](#task) · [Input](#input) · [Output](#output) · [Example](#example) · [Constraints](#constraints) · [Slides](#slides) · [How to run](#how-to-run)

---

## Concept

### Why it is needed

Readings arrive in the order they were taken, mixed across stations. A report groups them:
one record per station, found again each time that station's name comes up, and printed in
an order that does not depend on the input's.

### Grouping into a vector of structs (general programming knowledge; a course exercise names its slides here)

1. A `struct` holds what is known about one station; a `std::vector` holds one per station.
2. For each reading, look for the station's record; change it through a reference, or
   `push_back` a new one.
3. `std::sort` with a rule puts the records in the order of the report.

> Dividing two `int` values gives a whole number: make one side a `double` first.

---

## Task

Write a program in `student.cpp` that reads rain readings from standard input and prints one
line for each station: its name, its wettest day and its mean rain per day.

## Input

Pairs of a station's name and one day's rain in millimetres, separated by white space, until
the input ends. A name is a word of letters; the rain is a whole number from 0 to 100000. A
station has one pair for each day, anywhere in the input. The input may be empty.

## Output

One line for each station, in ascending order of name: the name, the largest of its readings,
and the mean of its readings with one decimal, separated by single spaces. Nothing is printed
for an empty input.

When a reading is not a whole number, is negative, or is missing after a name, the program
prints nothing to standard output, prints `invalid input` to standard error, and exits with
status 1.

## Example

```text
input
ridge 12
lake 0
ridge 7 lake 5
ridge 6

output
lake 5 2.5
ridge 12 8.3
```

## Constraints

1. **Standard library only**, and no file is opened: the input is standard input.

## Slides

None: a synthetic example, not from a course.

---

## How to run

With the repository's virtual environment active:

```bash
cd "examples/station-rain-summary-cpp/exercise"
pytest test_student.py      # the tests
c++ -std=c++17 -Wall student.cpp -o rain && printf 'ridge 12\nlake 0\nridge 7\n' | ./rain
```

> **Stuck?** `hints.md` in this folder has three levels of hints, each more specific; or ask
> for a hint from the repository's folder:
>
> ```bash
> python -m tutor.hint "examples/station-rain-summary-cpp/exercise"
> ```
