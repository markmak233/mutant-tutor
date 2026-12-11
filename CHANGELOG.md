# Changelog

## Unreleased

- **Hand-calculation answers on the exercise page.** On a batch made with `hide_answers`,
  the exercise page's Question tab shows a "Your answers" form for the top-level numeric
  constants in `student.py` (empty writes `None`; expressions stay read-only for VS Code,
  and saving refuses to overwrite concurrent file edits). Container courses also get a
  "Save and run my tests" button; host courses save and remind to run `pytest` in the
  terminal. Logged runs now record optional per-test pass/fail outcomes in `attempts.jsonl`,
  and the form shows each constant's result from the latest run alongside its input.
- **Hand-calculation batches keep their answers hidden in `tutor test` and `tutor.hint`.**
  Both commands run in a temporary copy without the batch's `pytest.ini`, so `tutor test`
  (and the GUI's "Run my tests") printed failing tracebacks with the expected numbers.
  `tutor test` now adds `--tb=no -rN -v` on a batch made with `hide_answers`, and
  `tutor.hint`'s fallback layer names the failing tests without quoting the assertion.
- **A Concept written apart (off by default).** With the generation setting
  `concept = "apart"`, a learn question's Concept is written by a call of its own, which
  sees the course pages and the knowledge point and not the exercise, so it cannot tell
  how to write it; the exercise's call is shown that Concept and writes none, and a
  repair cannot change it. The default, `inline`, is generation as before. A
  Concept over the line limit is asked again once and then used as it is. Measured on
  one set so far, in part.
- **The question's Example is checked.** A new validation rule, `ex`: for a whole program
  in C or C++, the reference must print what the question's Example shows for the
  Example's input. An Example that a repair left behind (the tests corrected, the Example
  not) now fails the exercise and goes back to repair. Python exercises, function
  exercises and Examples in another shape are not applicable. An older exercise whose
  Example is wrong becomes INVALID when validated again.
- **C++ courses.** A course becomes a C++ course on its Environment page ("Add a
  language"), as it becomes a C one: `[languages.cpp]` with the flags of the lectures'
  g++ lines, `gxx` in `[requires]`, tests only in a container. A course has one compiled
  language, C or C++. A `g++` the lectures compile with is offered among the requirements
  found in them, and accepting it adds C++. An exercise whose metadata says
  `"language": "cpp"` is validated like a C one: pytest tests build it with
  `tutor.testkit_c` (g++ in the test image), the sanitizers are on, and a static check
  reads the C++ sources. Two hand-written examples
  (`examples/station-*-cpp`) and a regression set of ten plan items
  (`examples/regression/cpp-workshop.json`) come with it. The generation pipeline, the
  hints, the teaching judge and the held-out writer have C++ prompts of their own. The
  regression set ran twice with real models (9 of 10, then 10 of 10 VALID, the second
  after a paragraph on padded lines and large inputs was added to the generate prompt);
  the judge's, the hints' and the held-out writer's prompts are tested with a stand-in
  model only.
- **Synthetic C++ lectures.** `examples/lectures/cpp-workshop` holds three weeks of C++
  (streams and strings, vectors and algorithms, classes and memory), written for the
  repository; a test compiles and runs every program in them against the output shown.
  These lectures are what the C++ work is designed against.
- **C exercises on a program of several files.** A function exercise may now give the
  student more C files than the driver and its header: a module with its header, for
  lectures on headers, modules, `static` and `extern`. The student still writes
  `student.c` alone; the given files get the same static check as the driver, and "How
  to run" names every C file to compile. An exercise whose file is the Makefile is not
  built yet.
- **A regression set for C.** `examples/regression/c-workshop.json` holds nine plan items
  over the synthetic C lectures: the same items are generated again when C's prompts
  change, so two versions are compared on the same work. A test reads the set as the
  pipeline reads a plan. `python -m tutor.graph items SET.json --batch LABEL` generates
  every item of a set, with no plan; run again, it goes on with the items left.
  `python -m tutor.eval compare BATCH_A BATCH_B` prints two runs side by side: each
  item's outcome, repair rounds, the check its first draft failed, and tokens.
- **Held-out solutions for C exercises.** "Write held-out solutions" on a C course's batch
  now has a model write a correct solution, the slides' way and typical mistakes as C
  files, and the held-out check runs them in the course's container after the same static
  check the exercise's own C files get. Before, the writer refused a C exercise. Python
  exercises are handled exactly as before, and files already written are kept.
- **"How to run" shows the command a program really takes.** A question in the older plain
  layout printed a bare `python student.py` even for a Spark or MRJob program that needs
  its input and output named; it now shows the command the question itself gives. A
  command with a placeholder (`<input_dir>`) is shown as a comment, and a program that
  takes arguments but names no command gets a note instead of a command that fails.
- **The teaching-quality judge reads C exercises.** "Judge teaching quality" on a C
  course's batch now works; before, it was refused. C exercises get a prompt of their own
  (the same four points, the student's header and driver included), which no ratings have
  checked yet: the page says to read its points as reminders. Python exercises are judged
  exactly as before, and their saved verdicts are kept.
- **Handwritten slides and outlined formulas are read.** A PDF page whose words are drawn
  (handwriting from a tablet, or formulas and pseudocode stored as outlines) now goes to the
  vision model like an image page; before, only its few typed words were read. Such pages
  of a course already read show as pending until the next vision run; other pages are
  untouched.
- **Lectures without slide numbers are cited by PDF page.** Handwritten notes and handouts
  that print no slide number are now planned and checked by page, written `p.12-p.13`; the
  Lectures page says for each lecture whether it is cited by its own slide numbers or by
  PDF pages, and a question's header says "PDF pages 12-13". Before, the plan had no range
  to write for such a lecture, and a stray number at the foot of one page could stop its
  exercises. Lectures that print slide numbers are untouched.
- **A failed image build says why.** When Docker cannot get a course image's base (a
  network timeout, a proxy), the build's log now shows Docker's own last lines, with
  credentials and paths taken out, and where to look next. Before, it said only "base
  snapshot build failed".
- **A release can have its own page.** The manual Release workflow takes a "publish" box:
  ticked, the zip it has just tested becomes a GitHub Release for the version's tag, with
  this file's section for that version as its text. Off by default; still never PyPI.
- **Lectures for demo courses.** `examples/lectures/` holds two short synthetic workshops
  (plain Python, five weeks; C, three weeks) to try the tool on without a course of your
  own. Every piece of code in them is run by a test against the output it shows. The README
  and `docs/details.md` now show the GUI on these courses, and the pipeline as a diagram.
- **Checks after generation in the GUI.** A batch's page starts the judge of teaching
  quality, the writing of held-out solutions and the held-out check as tasks, and shows each
  exercise's verdict: the judge's four letters, once you have rated the exercise yourself, and
  how many held-out checks were flagged. The reasons stay in each task's log.
- **Hints in the GUI.** An exercise's page has a Hints tab: its `hints.md`, each hint closed
  until you open it, and "Check my code", which runs your tests in a temporary copy and names
  a known mistake, as `python -m tutor.hint` does. The page says whether your code goes to a
  model.
- **Keys stay out of test runs on the host.** Exercise code that runs on this machine (a
  course without the container, and your own `pytest`) no longer finds the models' keys in
  its environment. A container run never had them.
- **A stricter static safety check.** Exercise code may use only the test kit of `tutor`,
  only a few attributes of `pytest`, and no module reached through another (`pathlib.os`)
  or through PySpark's JVM handles (`sc._jvm`). The C check reads a name split over two
  lines as one and refuses trigraphs and the digraph for `#`. Existing exercises are
  unaffected.

## 0.1.0 (2026-11-17)

The first release: the whole loop, from a course's lectures to exercises solved in an IDE,
runs end to end. The dependency versions CI passed with are in `constraints.txt`.

Built:

- **Validation before you see an exercise.** Deterministic rules: the metadata contract,
  safety, the reference passes, the skeleton fails, every mutant is caught, the reference
  agrees with an oracle written from the question alone, the distribution checks, and a
  static API check. No LLM judges whether an exercise is valid.
- **Generation.** A LangGraph pipeline plans a batch from the lectures and a coverage file,
  waits for your approval, then generates, validates and repairs each exercise; Python
  (plain, PySpark, MRJob) and C (with sanitizers, in a container).
- **Practice.** Exercises as folders opened in VS Code; every test run recorded on the host;
  hints that name a known mistake or the mutant your code fails like, never the answer.
- **Checks after generation.** Held-out solutions written by another model, and a judge of
  teaching quality calibrated against your ratings (command line).
- **Isolation.** Each test run in a fresh container with no network, or a subprocess with a
  time limit on the host.
- **Models.** Any OpenAI-compatible provider or Anthropic's own API, one model per role,
  shared by all courses; prompts laid out for the providers' prompt caches.
- **A local GUI** on 127.0.0.1 with a launch token: courses, lectures, coverage, models,
  the environment (requirements, runner, test image, `tutor doctor`), plans, batches and
  exercises; tasks with a queue and a Stop button.
- **Install and run.** A wheel installed with uv, `tutor gui`, `tutor shortcut`,
  `tutor doctor`, `tutor test`; install texts for macOS, Linux and Windows, walked through
  on fresh machines; a manual release workflow that runs CI and builds the package.
- **Measurements** behind the choices: the retrieval comparison (no RAG needed), model
  comparisons for each role, and an evaluation report.

Not yet: C++ and Java, the held-out check and judge as GUI buttons, hints in the GUI,
Windows on ARM (planned through x64 emulation). See README, "Status".
