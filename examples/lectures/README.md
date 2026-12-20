# Synthetic lectures for demo courses

Four short workshops written for this repository.
They copy no course's material and are under the repository's MIT licence, so the docs can
show a whole course in public: lectures, a plan, generated exercises.

| Course | File | Topic |
|---|---|---|
| `java-workshop` | `week1.html` | stdin, counters, objects, lists, exceptions and JUnit |
| `python-workshop` | `week1.html` | values and types, strings, lists, loops, conditions |
| | `week2.html` | tuples, dictionaries, functions, comprehensions, sorting |
| | `week3.html` | reading and writing files, exceptions, a small program |
| | `week4.html` | sets, nested data, text processing, formatting |
| | `week5.html` | classes, data classes, modules |
| `c-workshop` | `week1.html` | a first program, types, conditions, loops, functions, input |
| | `week2.html` | arrays, strings, pointers |
| | `week3.html` | structs, `malloc` and `free`, reading lines, a small program |
| `cpp-workshop` | `week1.html` | streams, strings, words and lines, references, `const`, formatting |
| | `week2.html` | vectors, the range `for`, algorithms, structs, sorting with a rule, overloading |
| | `week3.html` | classes, constructors, exceptions, `new` and `delete`, destructors, smart pointers |

Each lecture has eight sections, one per `<h2>`, which the tool reads as slides N.1 to N.8
(`materials/html.py`). Every piece of code is followed by the output it prints, or by the
last line of the error it raises; `tests/test_example_lectures.py` runs each Python block
and checks each C and C++ program. `tests/test_java.py` checks Java output in Docker.

## Using them

A course's lectures must sit outside any git repository, so make a new course for each
workshop and upload its files on the GUI's Lectures page (or copy the folder out and point
`LECTURE_DIR` at the copy).

- `python-workshop` needs no framework and no `[languages]` table: its exercises are plain
  Python.
- `c-workshop` is a C course: declare `[languages.c]` in its `workspace.toml` (the GUI's
  Environment page proposes the flags the lectures compile with, `-Wall -std=c11`) and give
  it the container, since C is validated only in one.
- `cpp-workshop` is a C++ course: add C++ on the Environment page ("Add a language"),
  which writes `[languages.cpp]` with the flags the lectures compile with
  (`-std=c++17 -Wall`) and `gxx` in `[requires]`, and give it the container, as for C.
  C++ exercises were designed against these lectures (`docs/design/execution.md`,
  "Languages in the plan").

Exercises generated from these lectures stay in your workspace, like any course's.

## Java preview

1. Create a separate course outside the repository. On **Environment**, add **Java**,
   choose OpenJDK 17 or 21, select the container runner and build the image with Docker.
   The matching settings in an existing course's `workspace.toml` are shown below.
2. Run `tutor doctor <course-folder> --smoke` to check the shipped
   [station exercise](../station-peak-java/exercise/question.md) without calling a model.
3. Upload [week1.html](java-workshop/week1.html) on **Lectures** and read it. Plan a
   batch from week1. The [four sample items](../regression/java-workshop.json) show
   what the sections cover. Generating a batch uses your configured models.
4. In a generated exercise, edit `student.java` and run `tutor test`. The course
   container compiles the answer and runs the supplied JUnit tests.

```toml
[requires]
javac = "21"

[isolation]
runner = "container"

[languages.java]
```

Merge the entries into existing tables. Keep any Spark `java` requirement at the
same major version as `javac`. Each exercise uses a single student source file.
Programs use standard input and output. Maven, Gradle and filesystem tasks are
outside the preview.
