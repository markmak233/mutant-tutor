"""Read-only pages (the courses, a course, a batch, an exercise) and the actions on
them: open a folder or VS Code, save hand-calculation answers, run the learner's tests,
rate a passed exercise, and validate a batch.

Routes are registered on the app by `register` (see gui/routes/__init__.py)."""

from __future__ import annotations

from flask import Flask, abort, redirect, render_template, request, url_for

from tutor import compiled
from tutor.gui import (
    after_checks,
    course_setup,
    courses,
    environment,
    generation,
    hand_answers,
    hints_page,
    lectures,
    plan_items,
    ratings,
    rendering,
    tasks,
)
from tutor.gui.i18n import N_
from tutor.gui.routes.common import (
    RECENT_TASKS,
    STATUS_LABELS,
    act,
    batch_or_404,
    course_or_404,
    exercise_or_404,
    start_task,
)
from tutor.languages import student_path


def register(app: Flask) -> None:
    """Add this module's routes to `app`; their endpoint names are their function names."""
    launcher = app.config["LAUNCHER"]  # what opens folders and VS Code

    @app.get("/favicon.ico")
    def favicon():
        """Browsers ask for it on their own; no icon, and no 404 in their console."""
        return "", 204

    @app.get("/")
    def home():
        """Every course under the root, and each folder that holds a workspace.toml but
        could not be read as one."""
        found, problems = courses.find_courses(app.config["ROOT"])
        return render_template("courses.html", root=app.config["ROOT"],
                               views=[courses.course_view(c) for c in found], problems=problems,
                               labels=STATUS_LABELS)

    @app.get("/c/<name>/")
    def course(name: str):
        """One course: its batches, recent runs and tasks, open plans and setup gaps."""
        view = courses.course_view(course_or_404(name))
        tasks.kick(view.course.workspace.root)  # a queue a dead runner left: it goes on
        history = tasks.list_tasks(view.course.workspace.root)
        queue = [t for t in reversed(history) if t.queued]
        return render_template("course.html", view=view, labels=STATUS_LABELS,
                               tasks=[t for t in history if not t.queued][:RECENT_TASKS],
                               queue=queue,
                               plans=generation.open_plans(view.course, history),
                               gaps=course_setup.setup_gaps(view.course,
                                                        lectures.lecture_rows(view.course)))

    @app.get("/c/<name>/b/<batch>/")
    def batch(name: str, batch: str):
        """One batch's exercises, and the plan items that did not become one."""
        course, view = batch_or_404(name, batch)
        # The checks after generation (gui/after_checks.py): each exercise's verdicts, what
        # the batch has on file, the last run of each (for its log) and the models used.
        checks = after_checks.verdicts(course, batch, [r.id for r in view.exercises])
        return render_template("batch.html", course=course, batch=view, labels=STATUS_LABELS,
                               missing=plan_items.not_succeeded(course, batch),
                               plan_label=generation.plan_label(course, batch),
                               checks=checks, check_counts=after_checks.counts(checks),
                               last_judge=after_checks.last_task(course, batch,
                                                                 after_checks.JUDGE),
                               last_heldout=after_checks.last_task(course, batch,
                                                                   after_checks.CHECK),
                               judge_model=after_checks.role_model(course, "judge"),
                               heldout_model=after_checks.role_model(course, "heldout"),
                               compiled=environment.compiled_language(course))

    @app.get("/c/<name>/b/<batch>/e/<exercise>/")
    def exercise(name: str, batch: str, exercise: str):
        """One exercise: its question, its runs, and its rating once it has passed."""
        return exercise_page(name, batch, exercise, "question")

    @app.get("/c/<name>/b/<batch>/e/<exercise>/hints/")
    def exercise_hints(name: str, batch: str, exercise: str):
        """The same page on its Hints tab: a page of its own, so a link (and a finished
        hint task) can land on it without a script."""
        return exercise_page(name, batch, exercise, "hints")

    def exercise_page(name: str, batch: str, exercise: str, tab: str, *,
                      answer_values: dict[str, str] | None = None,
                      answer_problems: list[str] | None = None, status: int = 200):
        course, view, row, folder = exercise_or_404(name, batch, exercise)
        # The stored rating fills the form in, so changing it starts from what was given.
        rating = ratings.find(course.workspace.root, batch, exercise)
        text = courses.question(course, batch, exercise)
        # The file the learner writes in: student.py, or student.c in a C exercise.
        student = student_path(folder).name
        # On a hand-calculation batch's Question tab, the top-level constants of student.py
        # and each constant's pass/fail status from the newest logged run.
        sheet = hand_answers.read_sheet(folder) if tab == "question" else None
        attempts = courses.exercise_attempts(course, batch, exercise)
        results = hand_answers.constant_results(sheet, attempts)
        # This exercise's runs: the logged attempts, and the test tasks started from this
        # page (their logs), newest first.
        runs = [t for t in tasks.list_tasks(course.workspace.root)
                if t.meta.get("kind") == "learner-test" and t.meta.get("batch") == batch
                and t.meta.get("exercise") == exercise]
        return render_template("exercise.html", course=course, batch=view, row=row,
                               tab=tab,
                               # The Hints tab (gui/hints_page.py): hints.md in its parts,
                               # the hints given on the learner's code, and the model that
                               # would read that code, if the course names one.
                               hint_parts=hints_page.parts(course, batch, exercise),
                               hints_given=hints_page.given(course, batch, exercise),
                               hint_model=after_checks.role_model(course, "hint"),
                               question=rendering.question_html(text) if text else None,
                               answer_sheet=sheet,
                               answer_values=answer_values or {},
                               answer_problems=answer_problems or [],
                               answer_prefix=hand_answers.FIELD_PREFIX,
                               constant_results=results,
                               outcome_labels=hand_answers.OUTCOME_LABELS,
                               attempts=attempts,
                               test_tasks=runs,
                               labels=STATUS_LABELS, student=student,
                               # "Run my tests" only where tutor test works: a container
                               # course (owner, 2026-11-10); a host course runs pytest.
                               in_container=environment.runner(course) == "container",
                               # A compiled language's question is its student file's
                               # opening comment (student.c, student.cpp).
                               question_in=("the opening comment"
                                            if compiled.of_suffix(student_path(folder).suffix)
                                            else "the docstring"),
                               rating=rating, can_rate=ratings.can_rate(row.status, rating),
                               rating_points=ratings.POINTS,
                               remark_max=ratings.REMARK_MAX), status

    def start_learner_tests(course, batch: str, row, folder, back: str, *,
                            source_digest: str | None = None):
        """Start `tutor test <folder>` in the course image as a task, or bounce back with the
        reason it cannot run (a host course, Docker stopped, or a missing image)."""
        if environment.runner(course) != "container":
            return redirect(f"{back}?notice=tests-host-course", code=303)
        if problem := courses.container_problem(course):
            return redirect(f"{back}?notice={problem}", code=303)
        command = [courses.task_python(course), "-m", "tutor", "test", str(folder)]
        # A task queued by the answers form belongs to that save, even if it starts later.
        if source_digest is not None:
            command.extend(["--source-digest", source_digest])
        return start_task(course, f"Run my tests: {row.id}", [command],
                          meta={"kind": "learner-test", "batch": batch, "exercise": row.id})

    @app.post("/c/<name>/b/<batch>/e/<exercise>/answers")
    def save_exercise_answers(name: str, batch: str, exercise: str):
        """Write the numbers from the Your answers form into student.py (gui/hand_answers.py),
        replacing only the editable constant values and refusing if the file changed. When
        `after=test` on a container course, start the learner test task right after saving."""
        course, _, row, folder = exercise_or_404(name, batch, exercise)
        try:
            saved_digest, problems = hand_answers.save_answers(
                folder, request.form.get("digest", ""), request.form)
        except FileNotFoundError:
            abort(404, N_("This exercise does not take hand-calculation answers."))
        except hand_answers.SaveConflict as e:
            return exercise_page(name, batch, exercise, "question",
                                 answer_problems=[str(e)], status=e.status)
        if problems:
            sheet = hand_answers.read_sheet(folder)
            values = hand_answers.form_values(request.form, sheet) if sheet else {}
            return exercise_page(name, batch, exercise, "question",
                                 answer_values=values, answer_problems=problems, status=400)
        back = url_for("exercise", name=name, batch=batch, exercise=exercise)
        if environment.runner(course) != "container":
            return redirect(f"{back}?notice=answers-saved-host", code=303)
        if request.form.get("after") == "test":
            return start_learner_tests(course, batch, row, folder, back, source_digest=saved_digest)
        return redirect(f"{back}?notice=answers-saved", code=303)

    @app.post("/c/<name>/b/<batch>/e/<exercise>/rate")
    def rate_exercise(name: str, batch: str, exercise: str):
        """Save the owner's teaching-quality rating (gui/ratings.py), back to the exercise
        with a notice. Checked here again, not only by the page: a form can be sent for an
        exercise that has not passed, or with a point left out."""
        course, _, row, _ = exercise_or_404(name, batch, exercise)
        back = url_for("exercise", name=name, batch=batch, exercise=exercise)
        root = course.workspace.root
        if not ratings.can_rate(row.status, ratings.find(root, batch, exercise)):
            return redirect(f"{back}?notice=rating-not-passed", code=303)
        given = ratings.parse(request.form)
        if given is None:
            return redirect(f"{back}?notice=rating-incomplete", code=303)
        try:
            ratings.save(root, batch, exercise, *given)
        except OSError:
            return redirect(f"{back}?notice=rating-not-saved", code=303)
        return redirect(f"{back}?notice=rating-saved", code=303)

    @app.post("/c/<name>/b/<batch>/e/<exercise>/test")
    def test_exercise(name: str, batch: str, exercise: str):
        """The learner's own tests in the course image (`tutor test`, the command the
        README gives for the terminal), as a task: live output on the task page, the
        attempt recorded on the host as by the terminal (owner, 2026-11-10: a button, so
        no terminal is needed). A run whose tests fail is a failed task, which stays on
        its log, where the failures are; one that passes goes back to the exercise."""
        course, _, row, folder = exercise_or_404(name, batch, exercise)
        back = url_for("exercise", name=name, batch=batch, exercise=exercise)
        return start_learner_tests(course, batch, row, folder, back)

    @app.post("/c/<name>/b/<batch>/e/<exercise>/hint")
    def hint_exercise(name: str, batch: str, exercise: str):
        """`python -m tutor.hint <exercise folder>` as a task: the learner's tests in a
        temporary copy (not recorded as an attempt, the student file untouched), then a
        rule, a known mistake, or the course's `hint` model. The box "without the model"
        adds --no-llm, so the code goes to no provider."""
        course, _, row, folder = exercise_or_404(name, batch, exercise)
        back = url_for("exercise_hints", name=name, batch=batch, exercise=exercise)
        if problem := courses.container_problem(course):
            return redirect(f"{back}?notice={problem}", code=303)
        command = [courses.task_python(course), "-m", "tutor.hint"]
        if request.form.get("no_llm"):
            command.append("--no-llm")
        return start_task(course, f"Hint: {row.id}", [[*command, str(folder)]],
                          meta={"kind": hints_page.HINT, "batch": batch, "exercise": exercise})

    # --- actions: POST only, each back to its page with a notice ----------------------------

    @app.post("/c/<name>/open-folder")
    def open_course_folder(name: str):
        """The course folder in the file manager."""
        folder = course_or_404(name).workspace.root
        return act(lambda: launcher.open_folder(folder), url_for("course", name=name))

    @app.post("/c/<name>/b/<batch>/open-folder")
    def open_batch_folder(name: str, batch: str):
        """The batch's exercises folder (never its solutions) in the file manager."""
        course, _ = batch_or_404(name, batch)
        folder = courses.exercises_dir(course, batch)
        if folder is None:
            abort(404, N_("This batch has no exercises folder."))
        return act(lambda: launcher.open_folder(folder),
                   url_for("batch", name=name, batch=batch))

    @app.post("/c/<name>/b/<batch>/e/<exercise>/open-folder")
    def open_exercise_folder(name: str, batch: str, exercise: str):
        """The exercise's folder in the file manager."""
        *_, folder = exercise_or_404(name, batch, exercise)
        return act(lambda: launcher.open_folder(folder),
                   url_for("exercise", name=name, batch=batch, exercise=exercise))

    @app.post("/c/<name>/b/<batch>/e/<exercise>/open-ide")
    def open_exercise_in_ide(name: str, batch: str, exercise: str):
        """VS Code on the course folder, so its terminal uses the course's venv, with the
        exercise's student file open (its folder when the file is missing)."""
        course, _, _, folder = exercise_or_404(name, batch, exercise)
        student = student_path(folder)  # student.py, or student.c in a C exercise

        def ide():
            launcher.open_in_vscode(course.workspace.root,
                                    student if student.is_file() else folder)

        return act(ide, url_for("exercise", name=name, batch=batch, exercise=exercise),
                   done="opened-ide")

    @app.post("/c/<name>/b/<batch>/validate")
    def validate_batch(name: str, batch: str):
        """`python -m tutor.validation` on every exercise the manifest lists, in its order.
        Each run rewrites that exercise's validation.json, as on the command line."""
        course, view = batch_or_404(name, batch)
        if problem := courses.container_problem(course):
            return redirect(url_for("batch", name=name, batch=batch) + f"?notice={problem}",
                            code=303)
        commands = []
        python = courses.task_python(course)  # the course's .venv on this machine
        for row in view.exercises:
            exercise = courses.exercise_dir(course, batch, row.id)
            solution = courses.solution_dir(course, batch, row.id)
            if exercise and solution:
                commands.append([python, "-m", "tutor.validation", str(exercise),
                                 str(solution)])
        if not commands:
            abort(404, N_("This batch has no exercise to validate."))
        return start_task(course, f"Validate {batch}", commands,
                          meta={"kind": "validate", "batch": batch})
