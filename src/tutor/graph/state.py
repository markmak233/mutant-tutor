"""What flows through the generation graph (docs/design/generation.md, "Generation pipeline").

`ExerciseDraft` is the generate / repair nodes' structured output: its JSON Schema is sent
to the model, and the reply is parsed back into it. Files the pipeline can derive are not
asked for: skeleton.py is student.py, and a mutant is described as replacements in the
reference, so that every mutant differs from it by exactly the stated change.
"""

from __future__ import annotations

import json
import operator
from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, ConfigDict, Field

from tutor.schema import CMetadata, CppMetadata, JavaMetadata, Metadata, SQLMetadata

# Fewer planted mistakes make rule 3 a weak check; a draft keeps at least this many after
# leaving out mutants that cannot be applied (drafts.write_draft).
MIN_MUTANTS = 3


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PlanItem(_Strict):
    """One exercise to generate: written by the plan node (or by hand for one item)."""

    id: Annotated[str, Field(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]
    knowledge_point: str
    lecture: str  # the lecture's file name without .pdf (or .html), as in lectures/
    slides: str  # slide footers, e.g. "4.15-4.24"
    type: Literal["implementation", "completion", "debugging"]
    interface: Literal["function", "file"]
    framework: Literal["python", "mrjob", "pyspark-rdd", "pyspark-df"]
    notes: str = ""  # what the exercise must check, preferences
    reason: str = ""  # why the plan chose it: the gap it fills, the preference it follows


class BatchPlan(_Strict):
    items: Annotated[list[PlanItem], Field(min_length=1)]


class Replacement(_Strict):
    old: Annotated[str, Field(min_length=1)]  # must occur exactly once in reference.py
    new: str


class MutantDraft(_Strict):
    name: Annotated[str, Field(pattern=r"^m\d{2}_[a-z0-9_]+$")]  # file name without .py
    bug: Annotated[str, Field(min_length=1)]  # "<the bug>, <what goes wrong>"
    replacements: Annotated[list[Replacement], Field(min_length=1)]


class ExerciseDraft(_Strict):
    # First, so a model writes it before the files: a scratchpad that also works without
    # thinking (a repair without one tended to copy its previous answer). Never written
    # into the exercise; kept in generation.jsonl.
    diagnosis: str = Field(default="", description=(
        "Repairs only, before any file: which test or rule failed, the right result worked "
        "out by hand from the question, and which file is wrong (test, reference, question "
        "or mutant) and why. Empty for a first draft."))
    metadata: Metadata
    student_py: str  # the question in the module docstring, then the skeleton
    test_student_py: str
    hints_md: str
    data_files: dict[str, str] = {}  # path inside the exercise folder -> content
    reference_py: str
    # With an `oracle` role: only the interface (signatures, a docstring saying what goes in
    # and out, `raise NotImplementedError`); the oracle model writes the bodies. Without
    # one: the whole oracle, as hand drafting does.
    oracle_py: str
    test_oracle_py: str
    mutants: Annotated[list[MutantDraft], Field(min_length=MIN_MUTANTS, max_length=6)]


class OracleDraft(_Strict):
    """The oracle model's answer: oracle.py, written from the question alone."""

    oracle_py: str = Field(description=(
        "The whole oracle.py: the given interface with every function body written."))


# --- C exercises (docs/design/execution.md, "C", step 3) ------------------------------------------
# Models of their own, so the Python ones above, whose JSON Schemas the plan and generate
# models receive, keep their exact text (tests/test_prompt_pins.py). graph/languages.py picks
# the set by the course's language.

class CPlanItem(PlanItem):
    """A plan item of a C course: every exercise is C."""

    framework: Literal["c"]


class CBatchPlan(_Strict):
    items: Annotated[list[CPlanItem], Field(min_length=1)]


class CExerciseDraft(_Strict):
    """A C exercise as the generate and repair models return it. Code in C, tests and the
    oracle in Python (they run the compiled program through tutor.testkit_c)."""

    diagnosis: str = Field(default="", description=(
        "Repairs only, before any file: which test or rule failed, the right result worked "
        "out by hand from the question, and which file is wrong (test, reference, question "
        "or mutant) and why. Empty for a first draft."))
    metadata: CMetadata
    student_c: str  # the question in an opening /* */ comment, then the skeleton
    # Function interface only, both given to the student as they are: the prototypes
    # student.c defines, and the main that reads a test and calls them. "" for a program.
    student_h: str = ""
    driver_c: str = ""
    # Function interface only: more C files given to the student as they are, beside
    # driver.c and student.h (a module student.c calls, with its header), for an exercise
    # on a program of several files. The student still writes student.c alone. The
    # description reaches the model in the draft's JSON Schema.
    given_files: dict[str, str] = Field(default={}, description=(
        "Function exercise only, usually empty: other .c and .h files given to the student "
        "as they are, file name -> content (a module student.c uses, and its header). Plain "
        "lower-case names, not student.c, student.h or driver.c. Every .c here is also named in "
        "build(...)."))
    test_student_py: str
    hints_md: str
    data_files: dict[str, str] = {}  # path inside the exercise folder -> content
    reference_c: str
    oracle_py: str
    test_oracle_py: str
    mutants: Annotated[list[MutantDraft], Field(min_length=MIN_MUTANTS, max_length=6)]


# C++'s models, of their own for the same reason: C's schemas, which a C course's models
# receive, keep their exact text. The shapes are C's (docs/design/execution.md, "Languages
# in the plan"): a whole program in student.cpp, or student.cpp with a given driver.cpp and
# student.h, where a class's declaration goes when the student writes its member functions.

class CppPlanItem(PlanItem):
    """A plan item of a C++ course: every exercise is C++."""

    framework: Literal["cpp"]


class CppBatchPlan(_Strict):
    items: Annotated[list[CppPlanItem], Field(min_length=1)]


class CppExerciseDraft(_Strict):
    """A C++ exercise as the generate and repair models return it. Code in C++, tests and
    the oracle in Python (they run the compiled program through tutor.testkit_c)."""

    diagnosis: str = Field(default="", description=(
        "Repairs only, before any file: which test or rule failed, the right result worked "
        "out by hand from the question, and which file is wrong (test, reference, question "
        "or mutant) and why. Empty for a first draft."))
    metadata: CppMetadata
    student_cpp: str  # the question in an opening /* */ comment, then the skeleton
    # Function interface only, both given to the student as they are: what student.cpp
    # defines (prototypes, or a class's declaration), and the main that reads a test and
    # uses it. "" for a program.
    student_h: str = ""
    driver_cpp: str = ""
    # Function interface only: more C++ files given as they are, as in a C draft.
    given_files: dict[str, str] = Field(default={}, description=(
        "Function exercise only, usually empty: other .cpp and .h files given to the student "
        "as they are, file name -> content (a module student.cpp uses, and its header). Plain "
        "lower-case names, not student.cpp, student.h or driver.cpp. Every .cpp here is also "
        "named in build(...)."))
    test_student_py: str
    hints_md: str
    data_files: dict[str, str] = {}  # path inside the exercise folder -> content
    reference_cpp: str
    oracle_py: str
    test_oracle_py: str
    mutants: Annotated[list[MutantDraft], Field(min_length=MIN_MUTANTS, max_length=6)]


# A Java exercise supplies JUnit source. The bridge into pytest is owned by the
# runner so that tests, mutants and attempt recording use the same outcome rules.
class JavaPlanItem(PlanItem):
    framework: Literal["java"]


class JavaBatchPlan(_Strict):
    items: Annotated[list[JavaPlanItem], Field(min_length=1)]


class JavaExerciseDraft(_Strict):
    diagnosis: str = ""
    metadata: JavaMetadata
    student_java: str
    driver_java: str = ""
    checks_java: Annotated[str, Field(min_length=1)]
    hints_md: str
    data_files: dict[str, str] = {}
    reference_java: str
    oracle_py: str
    test_oracle_py: str
    mutants: Annotated[list[MutantDraft], Field(min_length=MIN_MUTANTS, max_length=6)]


# A SQL exercise supplies structured fixtures. The program owns their filenames
# and the pytest comparison code. The independent oracle sees only the schema.
class SQLPlanItem(PlanItem):
    framework: Literal["sql"]
    interface: Literal["query"]


class SQLBatchPlan(_Strict):
    items: Annotated[list[SQLPlanItem], Field(min_length=1)]


class Database(_Strict):
    tables: dict[str, list[tuple[str, Literal["INTEGER", "TEXT", "REAL"]]]]
    columns: list[str]
    ordered: bool


class SQLCase(_Strict):
    rows: dict[str, list[list[int | float | str | None]]]
    expected: list[list[int | float | str | None]]


class SQLExerciseDraft(_Strict):
    diagnosis: str = ""
    metadata: SQLMetadata
    student_sql: str
    database: Database
    cases: Annotated[list[SQLCase], Field(min_length=2)]
    hints_md: str
    reference_sql: str
    oracle_py: str
    test_oracle_py: str
    mutants: Annotated[list[MutantDraft], Field(min_length=MIN_MUTANTS, max_length=6)]

    @property
    def data_files(self) -> dict[str, str]:
        return {"tables.json": self.database.model_dump_json(indent=2)}

    def cases_json(self) -> str:
        return json.dumps([case.model_dump() for case in self.cases], indent=2)


class Attempt(TypedDict):
    round: int  # 0 = generate, 1-3 = repair
    failure: str | None  # the first failing rule, or a format error; None when VALID
    format_error: bool  # the reply did not parse or could not be written out
    dropped: list[str]  # mutants left out because they could not be applied
    unchanged: bool  # the repair reply repeated the previous draft word for word
    model: str  # the profile that wrote this round's draft
    diagnosis: str  # what that draft's author said was wrong (repairs)


class ItemState(TypedDict, total=False):
    """State of one plan item going through retrieve -> generate -> validate -> repair."""

    item: PlanItem
    context: str  # the course pages the model sees
    # The question's Concept written by a call of its own (graph/concept.py), when the
    # `concept` setting is "apart" and the batch is in learn mode; absent otherwise.
    concept: str
    # That Concept has more written lines than `concept_lines` after its second try and is
    # used all the same (the run's log says so); absent otherwise.
    concept_long: bool
    draft: ExerciseDraft | None  # None after a format error
    draft_json: str  # the last reply, shown to repair
    unchanged: bool  # that reply repeated the one before it (repair says so next time)
    model: str  # the profile that wrote the current draft (generate or repair role)
    round_dir: str  # where the current round's files were written
    failure: str | None  # what repair is asked to fix; None when VALID
    format_error: bool
    round: int
    attempts: list[Attempt]
    tokens: int  # input + output tokens spent on this item
    usage: dict[str, int]  # the same, split: input, cached (part of input), output
    outcome: Literal["saved", "discarded"]
    # The independent oracle (oracle.write_oracle): what it was written from (a hash of the
    # question, the interface and the sample data), its code, and what the node did.
    oracle_key: str
    oracle_py: str
    oracle_status: Literal["written", "kept", "failed", "skipped"]


class BatchState(TypedDict, total=False):
    """State of a whole batch: plan -> approve -> items in parallel -> collect. It is saved
    by the checkpointer, so it holds plain data (dicts), not models."""

    lectures: list[str]  # lecture file names without .pdf (or .html)
    preferences: str
    count: int | None  # None: the plan chooses, up to max_count
    max_count: int
    plan: list[dict]  # PlanItem fields
    plan_problems: list[str]  # what was still wrong with the plan after the retries
    feedback: str  # the owner's answer when sending the plan back
    approved: bool
    # Approval metadata is checkpoint-only: model-facing schemas/prompts stay unchanged.
    selected_ids: list[str] | None  # absent/None in legacy batches: all proposed items
    plan_digest: str | None  # exact plan.json bytes reviewed before approval
    generation_complete: bool  # set after collect, including when no item was saved
    # One summary per item; parallel branches each add theirs.
    results: Annotated[list[dict], operator.add]
