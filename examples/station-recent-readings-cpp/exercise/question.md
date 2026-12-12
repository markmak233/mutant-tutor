# The most recent readings

> learn mode · implementation · medium

**Contents:** [Concept](#concept) · [Task](#task) · [Input](#input) · [Output](#output) · [Example](#example) · [Constraints](#constraints) · [Slides](#slides) · [How to run](#how-to-run)

---

## Concept

### Why it is needed

A station's display shows only its latest readings. A class can own an array of a fixed size,
made in its constructor and given back in its destructor, and decide by itself what happens
when the array is full: the rest of the program only adds readings and asks for them.

### A class that owns an array (general programming knowledge; a course exercise names its slides here)

1. The constructor makes the array with `new int[capacity]`; the destructor gives it back
   with `delete[]`. Nothing else in the program deletes it.
2. The class keeps how many elements are in use. Every member function leaves that count
   between 0 and the capacity.
3. A member function that is given a position checks it, and throws `std::out_of_range`
   instead of reading outside the part in use.

> The last element of an array of `capacity` ints is at `capacity - 1`: writing at
> `capacity` is outside the array.

---

## Task

Implement the member functions of `RecentReadings`, declared in `student.h`, in
`student.cpp`: the constructor, the destructor, `add`, `size`, `at` and `average`. The class
keeps the most recent readings, at most `capacity` of them.

## Input

| Member function | Meaning |
|---|---|
| `RecentReadings(capacity)` | an empty object that keeps at most `capacity` readings; `capacity` is at least 1 |
| `add(reading)` | keeps `reading` as the newest; when `capacity` readings are already kept, the oldest is dropped first |
| `size()` | how many readings are kept |
| `at(position)` | the reading at `position`, where 0 is the oldest kept and `size() - 1` the newest |
| `average()` | the mean of the kept readings |

## Output

`at` throws `std::out_of_range` when `position` is below 0 or not below `size()`.
`average` returns `0.0` when no reading is kept.

## Example

```text
RecentReadings recent(3);
recent.add(4); recent.add(9); recent.add(2); recent.add(7);   // 4 is dropped
recent.size()      3
recent.at(0)       9
recent.at(2)       7
recent.average()   6.0
recent.at(3)       throws std::out_of_range
```

## Constraints

1. **`new[]` and `delete[]`**: the array is made once, in the constructor, with `capacity`
   elements, and deleted in the destructor. No `malloc` or `free`.
2. **`student.h` stays as it is**: the class has the members declared there.

## Slides

None: a synthetic example, not from a course.

---

## How to run

With the repository's virtual environment active:

```bash
cd "examples/station-recent-readings-cpp/exercise"
pytest test_student.py      # the tests
c++ -std=c++17 -Wall student.cpp driver.cpp -o recent && echo "3 add 4 add 9 add 2 add 7 size at 0 average at 3" | ./recent
```

`driver.cpp` reads the capacity and then commands from standard input (`add N`, `size`, `at N`, `average`) and prints what `size`, `at` and `average` give.

> **Stuck?** `hints.md` in this folder has three levels of hints, each more specific; or ask
> for a hint from the repository's folder:
>
> ```bash
> python -m tutor.hint "examples/station-recent-readings-cpp/exercise"
> ```
