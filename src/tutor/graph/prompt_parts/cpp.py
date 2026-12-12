"""C++'s parts of the generation prompts (see prompt_parts/__init__.py; docs/design/execution.md,
"Languages in the plan"): the exercise's code is C++, and its tests run the compiled program
(tutor.testkit_c), as for C. Written after C's parts, slot by slot; what is the same in both
languages (the marks on outside text, the oracle written whole, the test kit's API, the hint
for a surviving mutant) is C's own object, imported, so the two cannot drift apart.

Not calibrated: C++ is designed against synthetic lectures (examples/lectures/cpp-workshop),
and examples/regression/ holds the fixed set of items to generate again when a part below
changes. What a prompt sends from outside these instructions is marked, and named as
material, as every new prompt does (AGENTS.md, "Prompts").
"""

from __future__ import annotations

from tutor.graph.prompt_parts import LanguagePrompts
from tutor.graph.prompt_parts import c as c_parts

# SPEC's slots, filled in by prompts.system_prompt(); {flags} (the course's compiler flags),
# {headers} (its [safety] allow_headers) and {imports} are filled there too.
SPEC_PARTS = {
    "language": "C++",
    # What the validator checks, in its order (validation/checks.py).
    "rules": """\
- rule 0: metadata fits the format below;
- safe: a static check rejects unsafe code (see "Code rules"); C++ tests run only in a
  container;
- 1: the reference passes test_student.py, and compiles with the course's flags
  ({flags}) without a single warning;
- 2: the skeleton (student.cpp as given to the student) fails test_student.py by failing
  tests, not by failing to compile: it compiles, and its stubs give wrong results;
- 3: every mutant fails test_student.py (the tests catch each bug); a mutant that does not
  compile shows nothing and counts as broken;
- 4: the reference agrees with oracle.py on random inputs (test_oracle.py, hypothesis);
- main: a whole program (file interface) has main in student.cpp and in the reference; a
  function exercise has none there, as the given driver.cpp has it;
- api: constraints in metadata (forbidden calls, required definitions) hold.
Every test compiles the code with AddressSanitizer and UndefinedBehaviorSanitizer: an index
out of bounds, a use after delete, a delete of the wrong form or a signed overflow stops
the program, and its test fails.""",
    # The student's file: the question, then a skeleton that compiles.
    "student": """\
- student_cpp: the question in an opening /* ... */ comment, then the skeleton: the
  #include lines, the functions (or main, or a class's member functions) with their
  signatures, and bodies that compile but do not do the work (`return 0;` with a // TODO
  comment). The comment holds the Markdown as it is, with no " * " before each line and
  never the two characters */ inside it. The question is Markdown, read as question.md, as
  in the example exercise below: a `# <title>` line, then these `## ` sections in this
  order:""",
    "run_section": """\
    ## Run         the commands that compile and run it, in a ```bash block, with the
                   course's flags (`c++ {flags} student.cpp -o prog && ./prog < input.txt`;
                   a function exercise compiles student.cpp with driver.cpp, and with
                   every .cpp of given_files)""",
    "main_rule": """\
A whole program (file interface) has its main in student.cpp and reads what the
  question says (standard input, command-line arguments, files), as the slides' programs
  do; it exits with status 0 unless the question says otherwise. A function exercise has
  no main in student.cpp: the given driver.cpp has it.""",
    "tests": """\
- test_student_py: pytest tests using tutor.testkit_c (API below): at the top
  `program = build("student.cpp")`, or `build("student.cpp", "driver.cpp")` for a function
  exercise (then every .cpp of given_files too, never a header); each test runs the
  program with `program.run(...)` on its input and compares the lines it prints, its exit
  status, or both. Never import student.""",
    "reference": """\
- reference_cpp: the worked solution, as numbered steps (`// Step N: what and why`),
  each with a comment showing the values after that step on the question's example. Never
  one long expression. Write it the way a good student would with what the slides teach
  (a range for loop, a standard algorithm or a class only where the slides have taught it).
  A whole program has the same main as student.cpp; a function exercise, the functions
  (or the class's member functions) only. No warning under the course's flags.""",
    # A function exercise's given files. A class the student implements is declared in
    # student.h, so the driver and the student's file agree on it.
    "extra_files": """\
- student_h: function exercise only, else "": what student.cpp defines, with an include
  guard: the functions' prototypes, or, when the student writes a class's member
  functions, the whole class (its public member functions and its private data members).
  student.cpp and driver.cpp both include it. Given to the student, who never changes it.
- driver_cpp: function exercise only, else "": a main that reads one test from standard
  input, calls the student's functions (or makes an object and calls its member functions)
  and prints the results, one per line. Where the question says a function throws, the
  driver catches that exception and prints a fixed line for it. Given to the student, who
  never changes it.
- given_files: function exercise only, and only when the item is about a program of
  several files (a module and its header); else leave it empty. Other .cpp and .h files
  given to the student as they are, file name -> content, beside student.h and driver.cpp:
  a module that student.cpp or driver.cpp uses, with its header. Each header has an
  include guard. student.cpp stays the one file the student writes, and no given file
  holds any part of its answer. Names are plain and lower-case (units.cpp, units.h), never
  student.cpp, student.h or driver.cpp.
""",
    "oracle_test": c_parts.SPEC_PARTS["oracle_test"],
    "reference_field": "reference_cpp",
    "misconception": """\
(for
  example, for vectors: a loop that runs while i <= v.size(), one past the end, which the
  sanitizer stops)""",
    "mutant_notes": """
  In C++: a mutant that only leaks memory needs a test that runs with `leaks=True`; never
  a mutant whose only fault is reading uninitialised memory or relying on unspecified
  behaviour (the order std::sort leaves equal elements in, for one), which no test catches
  every time.""",
    # C's words, then two kinds of expected value the set's first run got wrong (2026-12-07,
    # batch cpp-v1): a padded line written with hand-counted spaces, and every line of a
    # large input worked out by a formula of the test's own. The template already asks for
    # expected values worked out by hand on small data; this names where that slips.
    "test_data": c_parts.SPEC_PARTS["test_data"] + """
Two kinds of expected value go wrong when written out: a line padded to a column width,
and the lines of a large input. For a padded line, write the expected text in the test
with the question's own widths (f"{'rope':<10}{12.5:>8.2f}"), never as a literal whose
spaces you counted. For a test on a large input, check what needs no simulation of the
program: its exit status, how many lines it prints, its last line; the test that checks
every line stays small enough to work out by hand.""",
    "how": """\
Making "how" testable, not only the output: check the exit status and what goes to
standard error; run an exercise that uses `new` with `leaks=True`; give the largest input
the question allows, so an array too small shows; forbidden calls and required definitions
in metadata are checked on the reference, each named by its own name alone, without
`std::` or a class's name (sort, accumulate, average).""",
    # The static check's rules for C++ (validation/csource.py), then the Python files'.
    "code_rules": """\
Code rules (the "safe" check): `#include <...>` only of the C++ standard library's headers
and C's{headers}; that list leaves out, unless one is named just before, <thread>, <mutex>,
<future>, <atomic>, <condition_variable>, <filesystem>, <random>, <regex>, <csignal> and
<csetjmp>;
`#include "..."` only of the exercise's own files by plain name (student.h, a header of
given_files); no raw string literal (R"(...)"); no inline
assembly and no ## token pasting; none of system, popen, fork, the exec family, socket,
dlopen, syscall and the like, not even as a name of your own; no literal absolute or `~`
paths and no `..` in fopen, a file stream (std::ifstream) and the like. Python files (the
tests, the oracle): imports only from {imports}; no conftest.py or pytest.ini.""",
    # The marks are the same in every language that marks its material.
    "boundary": c_parts.SPEC_PARTS["boundary"],
}

# The oracle is Python, a specification of what the program prints: C's words for a whole
# oracle fit as they are; an interface names the file the question is in.
ORACLE_WHOLE = c_parts.ORACLE_WHOLE
ORACLE_INTERFACE = (
    "- oracle_py: only the interface of a plain-Python specification of what the program\n"
    "  prints for an input: imports, the functions test_oracle_py calls, each with type hints,\n"
    "  a docstring saying exactly what goes in and what comes out, and the body\n"
    "  `raise NotImplementedError`. Another model writes the bodies from the question in\n"
    "  student.cpp's opening comment, this interface and the sample data alone; it never sees\n"
    "  your reference. So the question must say everything the result depends on. Then\n"
    "  ")

# What the oracle is compared with; the material its prompt marks is C's.
ORACLE_COMPARED = ("the obviously correct, simple result that a C++ program is compared "
                   "against on\nrandom inputs: what it prints for an input.")

# The kinds of exercise a plan may choose.
PLAN_KINDS = """\
- type: implementation (write it), completion (fill in parts), debugging (fix a given
  program that is wrong); interface: function (functions, or the member functions of a
  class declared in a given header, that a given driver program calls: on vectors,
  strings, structs or objects) or file (a whole program: standard input, command-line
  arguments or files in, standard output out); framework: cpp. Where the slides teach
  programs of several files, a function item may give other modules beside the driver:
  say so in `notes`, with what the student's file must do and what the given files hold.
  The student writes one .cpp file, never a header or a Makefile."""

PROMPTS = LanguagePrompts(
    spec=SPEC_PARTS,
    oracle_whole=ORACLE_WHOLE,
    oracle_interface=ORACLE_INTERFACE,
    oracle_compared=ORACLE_COMPARED,
    oracle_boundary=c_parts.ORACLE_BOUNDARY,
    plan_kinds=PLAN_KINDS,
    plan_boundary=c_parts.PLAN_BOUNDARY,
    rule_3_hint=c_parts.RULE_3_HINT,
    question_place="student.cpp's opening comment",
    marks_material=True,
    # The two hand-written, validated C++ examples: a whole program, and a class whose
    # member functions the student writes.
    examples={
        ("cpp", "file"): "station-rain-summary-cpp",
        ("cpp", "function"): "station-recent-readings-cpp",
    },
    # The same test kit as C's tests: build() tells the language by the files' suffix.
    api=c_parts.api,
)
