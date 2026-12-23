"""What the generation graph does differently by a course's language (docs/design/execution.md,
"C").

One profile per language: the plan and draft models the plan and generate models answer in,
their JSON Schemas, and where a draft's question is. The prompts are one template filled per
language (graph/prompts.py, from graph/prompt_parts/). Python's profile is the pipeline as it was,
calibrated, and stays byte for byte as it was (tests/test_prompt_pins.py); a new language
adds a profile and its prompt parts, not a new version of the prompts.

A course's language is what its workspace.toml declares ([languages.c] or [languages.cpp];
tutor.languages); every exercise of a C course's batch is C, and of a C++ course's, C++. A
course has one compiled language.
"""

from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel

from tutor import compiled, languages
from tutor.config import WORKSPACE_FILE
from tutor.graph.state import (
    BatchPlan,
    CBatchPlan,
    CExerciseDraft,
    CPlanItem,
    CppBatchPlan,
    CppExerciseDraft,
    CppPlanItem,
    ExerciseDraft,
    JavaBatchPlan,
    JavaExerciseDraft,
    JavaPlanItem,
    PlanItem,
    SQLBatchPlan,
    SQLExerciseDraft,
    SQLPlanItem,
)
from tutor.question import question_source


@dataclass(frozen=True)
class Profile:
    """What the graph needs to know of one language."""

    name: str  # "python", "c" or "cpp", as prompts.LANGUAGES names it
    plan_item: type[PlanItem]
    batch_plan: type[BaseModel]
    draft: type[BaseModel]
    plan_schema: dict
    draft_schema: dict
    student_field: str  # the draft's field that holds student.<suffix>, with the question
    suffix: str  # of the code files: student<suffix>, reference<suffix>, mutants
    reference_field: str  # the draft's field that holds reference<suffix>
    # A compiled language's field for the given driver<suffix> of a function exercise; ""
    # for Python, whose tests import the student's file.
    driver_field: str = ""

    @property
    def compiled(self) -> compiled.Compiled | None:
        """The compiled language's record (compiler, flags, title); None for Python."""
        return compiled.get(self.name)

    def question(self, draft: BaseModel) -> str:
        """The question as the draft writes it: student.py's docstring, or the opening
        comment of student.c (student.cpp); "" when there is none."""
        return question_source(getattr(draft, self.student_field), self.name)


PYTHON = Profile("python", PlanItem, BatchPlan, ExerciseDraft,
                 BatchPlan.model_json_schema(), ExerciseDraft.model_json_schema(),
                 "student_py", ".py", "reference_py")
C = Profile("c", CPlanItem, CBatchPlan, CExerciseDraft,
            CBatchPlan.model_json_schema(), CExerciseDraft.model_json_schema(),
            "student_c", ".c", "reference_c", "driver_c")
CPP = Profile("cpp", CppPlanItem, CppBatchPlan, CppExerciseDraft,
              CppBatchPlan.model_json_schema(), CppExerciseDraft.model_json_schema(),
              "student_cpp", ".cpp", "reference_cpp", "driver_cpp")
JAVA = Profile("java", JavaPlanItem, JavaBatchPlan, JavaExerciseDraft,
               JavaBatchPlan.model_json_schema(), JavaExerciseDraft.model_json_schema(),
               "student_java", ".java", "reference_java", "driver_java")
# SQL shares the single-source layout and has no driver or compiler options.
SQL = Profile("sql", SQLPlanItem, SQLBatchPlan, SQLExerciseDraft,
              SQLBatchPlan.model_json_schema(), SQLExerciseDraft.model_json_schema(),
              "student_sql", ".sql", "reference_sql")
PROFILES = {profile.name: profile for profile in (PYTHON, C, CPP, JAVA, SQL)}


def profile_of_draft(draft: BaseModel) -> Profile:
    """The profile whose draft model `draft` is (each language has a model of its own)."""
    return next(profile for profile in PROFILES.values() if type(draft) is profile.draft)


def course_language(workspace: Path) -> str:
    """The compiled language the course's workspace.toml declares ("c" or "cpp"), else
    "python" (also when it cannot be read: the commands that need it read it again and say
    why). The first, should it declare two: tutor.languages.problems reports that, and
    doctor and the Environment page show it."""
    try:
        with (workspace / WORKSPACE_FILE).open("rb") as f:
            data = tomllib.load(f)
    except (OSError, tomllib.TOMLDecodeError):
        return "python"
    # Only what tutor.languages accepts: a table it refuses is reported, not generated for.
    declared = [key for key in languages.declared(data)
                if key in languages.SUPPORTED and key in PROFILES]
    return declared[0] if declared else "python"


def profile_of(workspace: Path) -> Profile:
    return PROFILES[course_language(workspace)]
