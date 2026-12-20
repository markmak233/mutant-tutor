"""A course's environment (GUI step 7a): what its tests need, whether this machine has it,
and the two installs the GUI may start (docs/design/gui.md, "Local GUI", Environment page).

- The shared course_requirements probe uses the course's .venv, rather than the GUI/tool
  interpreter. This GUI keeps its existing child-only .env lookup for JAVA_HOME/HADOOP_HOME;
  doctor's default worker does not load .env. JSON decoding and errors are shared.
- Prefixes and numeric package comparisons share one table, checked by envcheck's rules
  (plus a Hadoop release the image can build). requirement_versions writes the existing
  [requires]/[package-bounds] tables together through toml_edit.
- Installs (owner, 2026-11-06): Python packages into the course's .venv, by running
  `tutor.workspace init` again, which installs [requires] too; and the test image, by
  `tutor.container build` with the course's venv, so the image's packages match the venv's.
  Both are tasks, each shown in full before its button. Never a system install: Java,
  Hadoop or another Python the user installs in their own terminal, then checks again.
- Where tests run: [isolation] runner, written only when the user chooses; "host" only with
  a tick saying that generated code then runs with their rights. Nothing switches by itself.
- Step 7b: a model's draft of [requires] from the lectures (tutor.materials.requires) is
  shown as candidates, each with the pages and words that show it; only the entries the
  owner ticks are added, by the same rules as a typed row. It can be asked again for every
  lecture (owner, 2026-11-07).
- The course's languages: languages_page.py, which uses this module's [requires] rules.
"""

from __future__ import annotations

import os
import re
import shlex
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import tomlkit

from tutor import (
    compat,
    compiled,
    container,
    course_requirements,
    image_recipe,
    languages,
    package_bounds,
    project_source,
    workspace,
)
from tutor.envcheck import NOT_PIP, pip_requirements, requires_problems, version_matches
from tutor.gui import llm_settings, requirement_versions, tasks, toml_edit
from tutor.gui.courses import Course
from tutor.gui.i18n import N_
from tutor.gui.i18n import gettext_ as _
from tutor.gui.toml_edit import put
from tutor.materials import imports_found
from tutor.materials import requires as requires_draft

CHECK_TIMEOUT_S = 60  # java -version, in a venv that may be cold; measured 0.2 s warm
RUNNERS = ("container", "host")
# What each special [requires] name stands for; any other name is a pip package.
# What each name in [requires] is, as the page says it (N_(): translated when shown).
KINDS = {"python": N_("Python version"), "java": N_("JDK (Java)"), "hadoop": N_("Hadoop"),
         "gcc": N_("C compiler"), "gxx": N_("C++ compiler (g++)"),
         "javac": N_("Java compiler (OpenJDK)")}
# The compilers among them: checked on this machine by asking gcc and g++ (envcheck).
COMPILERS = ("gcc", "gxx")
MODULE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")  # a top-level module, as allow_imports holds
HADOOP_DOWNLOAD = "about 730 MB"  # measured 2026-11-05, see image_recipe.HADOOP_MIRRORS
# What an image weighs, for scale: the two built here on 2026-11-06.
IMAGE_SCALE = "a Python-only image is about 0.2 GB; one with Java, Hadoop and Spark about 1.7 GB"


@dataclass(frozen=True)
class Check:
    """envcheck's answer for the course's venv. `results`: its dicts (name, required, found,
    hint, ok), in [requires] order. `problem`: why there are none."""
    python: str | None
    results: list[dict] = field(default_factory=list)
    problem: str | None = None

    @property
    def ok(self) -> bool:
        return self.problem is None and not self.missing

    @property
    def missing(self) -> list[dict]:
        """The results not met: not ok, and not a C compiler that only differs."""
        return [r for r in self.results if not r.get("ok") and not differs(r)]


def differs(result: dict) -> bool:
    """A `gcc` (or `g++`, [requires] gxx) this machine has, of another version or another
    make (macOS's are clang): the learner's own runs compile with it, and validation uses
    the image's."""
    return (result.get("name") in COMPILERS and bool(result.get("found"))
            and not result.get("ok"))


@dataclass(frozen=True)
class DockerView:
    """The test image's state. `state`: "cannot-build" ([requires] has no recipe),
    "docker-missing", "docker-stopped", "image-missing" or "ready"; `detail` says more."""
    runner: str | None  # [isolation] runner, None when not chosen
    image: str | None
    state: str
    detail: str = ""
    size: int | None = None  # bytes, when ready
    recipe: str | None = None  # what Build would send; None without the course's venv
    downloads: list[tuple[str, str]] = field(default_factory=list)  # (what, from where)


def venv_python(course: Course) -> Path:
    return workspace.venv_python(course.workspace.root / ".venv")


def compiled_language(course: Course) -> compiled.Compiled | None:
    """The compiled language the course declares (C; C++ once a course can declare it), or
    None: what a static check cannot bound, so its tests run only in a container."""
    return languages.compiled_language(_data(course))


def compiled_without_container(course: Course) -> compiled.Compiled | None:
    """The course's compiled language when its tests would not run in a container (no batch
    can start then), else None."""
    language = compiled_language(course)
    return language if language and runner(course) != "container" else None


def runner(course: Course) -> str | None:
    """[isolation] runner as written, None when not chosen (or the file cannot be read)."""
    return _data(course).get("isolation", {}).get("runner")


def check(course: Course, run: Callable | None = None) -> Check:
    """The same course interpreter/probe as doctor; retain consumers' Check interface."""
    found = course_requirements.check(course.workspace, run=run, settings_dir=tasks.REPO)
    return Check(found.python, found.results, found.problem)


def docker_view(course: Course, run: Callable = subprocess.run) -> DockerView:
    """Where the image stands, with Build's recipe and what it downloads. Asking Docker
    waits while a stopped VM wakes (container.image_problem), hence its own htmx part."""
    chosen = runner(course)
    requires = course.workspace.effective_requires
    try:
        image = image_recipe.image_name(course.workspace.course, requires)
    except container.ContainerError as e:
        return DockerView(chosen, None, "cannot-build", str(e))
    python = venv_python(course)
    recipe = None
    if python.exists():
        try:
            done = _run_in_venv(course, python, ["-m", "tutor.container", "recipe"], run)
            recipe = done.stdout if done.returncode == 0 else None
        except (OSError, subprocess.TimeoutExpired):
            pass
    parts = {"runner": chosen, "image": image, "recipe": recipe,
             "downloads": downloads(requires)}
    # One `docker info`: no command and no Docker Desktop is "missing" (install it); any
    # other problem, an installed Desktop this server's PATH predates included, shows its
    # own sentence and fix under "not running" (container.docker_state).
    docker = container.docker_state(run)
    if docker.kind == container.MISSING:
        return DockerView(state="docker-missing", **parts)
    if docker.kind is not None:
        return DockerView(state="docker-stopped", detail=docker.message, **parts)
    size = container.image_size(image, run)
    if size is None:
        return DockerView(state="image-missing", detail="Build it below.", **parts)
    return DockerView(state="ready", size=size, **parts)


def downloads(requires: dict[str, str]) -> list[tuple[str, str]]:
    """What a build fetches and from where, read off the same rules as the recipe."""
    python = requires.get("python") or f"{sys.version_info.major}.{sys.version_info.minor}"
    found = [(image_recipe.base_image(requires), "Docker Hub, the official Python image")]
    if compiler := requires.get("javac"):
        found.append((f"openjdk-{compiler}-jdk-headless, junit5 and procps",
                      "Debian's package mirrors (apt)"))
    elif java := requires.get("java"):
        found.append((f"openjdk-{java.split('.')[0]}-jre-headless and procps",
                      "Debian's package mirrors (apt)"))
    if hadoop := requires.get("hadoop"):
        release = image_recipe.hadoop_release(hadoop)
        found.append((f"Hadoop {release}, {HADOOP_DOWNLOAD}",
                      f"{' or '.join(image_recipe.HADOOP_MIRRORS)}, checked against a fixed "
                      "SHA-512"))
    packages = [name for name in ("pytest", "hypothesis") if name not in requires]
    packages += [name for name in requires if name not in NOT_PIP]
    packages += compat.companions(requires, python)  # as the recipe adds them
    found.append((", ".join(packages), "PyPI (pip)"))
    return found


def install_shown(course: Course) -> str:
    """The pip command `init` runs, as the page shows it before its button."""
    if project_source.checkout() is None:
        # Show the actual bundled-source installer, without inventing a checkout root.
        return shlex.join(install_command(course))
    command = workspace.install_command(course.workspace.root / ".venv",
                                        workspace.DEFAULT_EXTRAS,
                                        pip_requirements(course.workspace.effective_requires))
    return shlex.join(command)


def install_command(course: Course) -> list[str]:
    """`tutor.workspace init` again: makes the .venv if missing, installs [requires]."""
    return [sys.executable, "-m", "tutor.workspace", "init", str(course.workspace.root)]


def build_command(course: Course) -> list[str]:
    """`tutor.container build` with the course's venv, whose versions the image takes."""
    return [str(venv_python(course)), "-m", "tutor.container", "build"]


def kind(name: str) -> str:
    if name == "languages":  # envcheck's line for a language not supported yet
        return "workspace.toml [languages]"
    if name.endswith(" imports"):  # envcheck's probe: a package imports a removed module
        return N_("removed standard-library module")
    return KINDS.get(name, N_("pip package"))


def check_requires(names: list[str], versions: list[str], chosen: str | None
                   ) -> tuple[dict[str, str] | None, list[str]]:
    """The complete version list, accepting the existing prefix/comparison grammars."""
    table: dict[str, str] = {}
    problems = []
    for raw_name, raw_version in zip(names, versions, strict=False):
        name, version = raw_name.strip(), raw_version.strip()
        if not name and not version:
            continue
        # Toolchain names are lower case; pip identities also ignore -_. separators.
        name = name.lower() if name.lower() in NOT_PIP else name
        if not name:
            problems.append(_("The version %(version)s has no name.") % {"version": version})
        elif not version:
            problems.append(_("%(name)s: give a version prefix, such as 3.5 for any 3.5.x.")
                            % {"name": name})
        elif requires_draft.pip_key(name) in {requires_draft.pip_key(n) for n in table}:
            problems.append(_("%(name)s is listed twice.") % {"name": name})
        else:
            table[name] = version
    problems += requires_problems(table, allow_bounds=True)
    if not problems:
        try:
            prefixes, bounds = requirement_versions.partition(table)
            table = package_bounds.merge(prefixes, bounds)
        except ValueError as exc:
            problems.append(str(exc))
    if not problems and chosen == "container" and "hadoop" in table:
        try:
            image_recipe.hadoop_release(table["hadoop"])
        except container.ContainerError as e:
            problems.append(_("%(error)s; the container's image could not be built.")
                            % {"error": e})
    return (None if problems else table), problems


def allowed(course: Course) -> list[str]:
    """[safety] allow_imports: the modules exercises may import besides the core ones."""
    names = _data(course).get("safety", {}).get("allow_imports", [])
    return [n for n in names if isinstance(n, str)] if isinstance(names, list) else []


@dataclass(frozen=True)
class ListRow:
    """A row of step 1's list. `key` ties its "exercises may import" tick and module box to
    it, as rows are added and removed in the page; `pip`: only a pip package can be ticked."""
    name: str
    version: str
    key: str
    module: str  # the module exercises would import it as
    ticked: bool  # in [safety] allow_imports


def list_rows(course: Course, rows: list[tuple[str, str]], draft: requires_draft.Draft,
              typed: dict[str, tuple[str, bool]] | None = None) -> list[ListRow]:
    """The list's rows with their import ticks: as allow_imports holds them, or as typed
    (`typed`: key -> (module, ticked)) when a refused form comes back."""
    now = allowed(course)
    seen = {requires_draft.pip_key(c.name): c.modules for c in draft.candidates if c.modules}
    result = []
    for i, (name, version) in enumerate(rows):
        key = f"r{i}"
        if typed is not None and key in typed:
            module, ticked = typed[key]
        else:
            module = module_for(name, seen)
            ticked = bool(name) and module in now
        result.append(ListRow(name, version, key, module, ticked))
    return result


def module_for(name: str, seen: dict[str, list[str]]) -> str:
    """The module a pip package is imported as: what the lectures' code imports it as, when
    the draft saw it (scikit-learn is sklearn), else its name with - as _ (a guess the owner
    can correct in the box)."""
    known = seen.get(requires_draft.pip_key(name)) if name else None
    return known[0] if known else name.replace("-", "_").replace(".", "_")


def check_imports(rows: list[tuple[str, str]], ticked: set[str], modules: dict[str, str],
                  current: list[str]) -> tuple[list[str] | None, list[str]]:
    """[safety] allow_imports after the list is saved: each pip row's module added when its
    box is ticked, removed when not; modules no row names (an OS course's `subprocess`) stay.
    `rows`: (name, key) as typed. Widening the static check is the owner's tick, per package."""
    allow, problems = list(current), []
    for name, key in rows:
        name = name.strip()
        if not name or name.lower() in NOT_PIP:
            continue
        module = modules.get(key, "").strip() or module_for(name, {})
        if key in ticked:
            if not MODULE.match(module):
                problems.append(_("%(name)s: %(module)r is not a module name to import, such "
                                  "as sklearn for scikit-learn.")
                                % {"name": name, "module": module})
            elif module not in allow:
                allow.append(module)
        elif module in allow:
            allow.remove(module)
    return (None if problems else allow), problems


def found_imports(course: Course) -> list[imports_found.Found]:
    """The modules and headers the lectures' code uses that exercises may not use yet, each
    with where it was seen (materials/imports_found; owner, 2026-11-10). [] with no lecture
    read, or a workspace.toml whose [safety] lists are not lists (the page says so there)."""
    try:
        return imports_found.found_in_lectures(course.workspace.root)
    except (OSError, ValueError):
        return []


def allow_found(course: Course, modules: list[str], headers: list[str]) -> list[str]:
    """Add the ticked modules to [safety] allow_imports and the ticked headers to
    allow_headers, each checked as a name of its kind; nothing else in the table moves.
    The problems, else []."""
    problems = []
    modules = [m.strip() for m in modules if m.strip()]
    headers = [h.strip() for h in headers if h.strip()]
    for module in modules:
        if not MODULE.match(module):
            problems.append(_("%(module)r is not a module name.") % {"module": module})
    for header in headers:
        if not re.fullmatch(r"[\w.-]+\.h", header):
            problems.append(_("%(header)r is not a header file name such as stack.h.")
                            % {"header": header})
    if not modules and not headers:
        problems.append(_("Tick what the exercises may use first."))
    if problems:
        return problems
    safety = toml_edit.read(course.workspace.root).get("safety", {})
    current_modules = [m for m in safety.get("allow_imports", []) if isinstance(m, str)]
    current_headers = [h for h in safety.get("allow_headers", []) if isinstance(h, str)]
    new_modules = current_modules + [m for m in modules if m not in current_modules]
    new_headers = current_headers + [h for h in headers if h not in current_headers]
    expected = {k: v for k, v in safety.items() if k not in ("allow_imports", "allow_headers")}
    if new_modules:
        expected["allow_imports"] = new_modules
    if new_headers:
        expected["allow_headers"] = new_headers

    def change(doc) -> None:
        if "safety" not in doc:
            doc["safety"] = tomlkit.table()
        if new_modules:
            put(doc["safety"], "allow_imports", new_modules)
        if new_headers:
            put(doc["safety"], "allow_headers", new_headers)

    return toml_edit.edit(course.workspace.root, "safety", change, expected)


def save_requires(course: Course, table: dict[str, str], allow: list[str] | None = None
                  ) -> list[str]:
    """Save the complete list in the two existing tables, with optional import consent."""
    return requirement_versions.save(course, table, allow)


def save_runner(course: Course, chosen: str, understood: bool) -> list[str]:
    """[isolation] runner = chosen; the table's other keys stay."""
    if chosen not in RUNNERS:
        return [_("Choose where tests run: container or host.")]
    if chosen == "host" and (language := compiled_language(course)):
        # The language's name is filled in, so a C course reads what it always read.
        return [_("A %(language)s course's tests run only in a container: a static check "
                  "cannot bound what %(language)s code does (docs/design/execution.md, "
                  "\"C\").") % {"language": language.title}]
    if chosen == "host" and not understood:
        return [_("To run tests on this machine, tick that you understand generated code "
                  "then runs with your rights.")]
    old = _data(course).get("isolation", {})
    expected = {**old, "runner": chosen}

    def change(doc) -> None:
        if "isolation" not in doc:
            section = tomlkit.table()
            section.comment('"container" or "host", set on the GUI\'s Environment page')
            doc["isolation"] = section
        put(doc["isolation"], "runner", chosen)

    return toml_edit.edit(course.workspace.root, "isolation", change, expected)



@dataclass(frozen=True)
class DraftRow:
    """A candidate as the page shows it. `status`: "new", "listed", or "listed, other
    version" (the slides state versions and [requires] holds none of them)."""
    candidate: requires_draft.Candidate
    status: str
    version: str  # what the version box starts with


@dataclass(frozen=True)
class DraftView:
    draft: requires_draft.Draft
    rows: list[DraftRow]  # what [requires] can hold: pip packages, python, java, hadoop
    others: list[requires_draft.Candidate]  # software envcheck cannot check, shown only
    model: str | None  # the model a run would ask, as the page names it; None: no model
    tokens_k: int  # about how many thousand input tokens the lectures to do would send
    all_tokens_k: int = 0  # the same for asking every lecture again


def draft_view(course: Course) -> DraftView:
    """The stored answers, checked and merged, against [requires] as it is."""
    found = requires_draft.draft(course.workspace.root)
    current = course.workspace.effective_requires
    rows, others = [], []
    for candidate in found.candidates:
        if candidate.kind == "other":
            others.append(candidate)
            continue
        listed = _listed(current, candidate.name)
        if listed is None:  # N_(): the page shows the status translated, in a chip
            status = N_("new")
        elif candidate.versions and not any(version_matches(v, current[listed])
                                            for v in candidate.versions):
            status = N_("listed, other version")
        else:
            status = N_("listed")
        version = (prefix(candidate.kind, candidate.versions[0]) if candidate.versions
                   else current.get(listed, "") if listed else "")
        rows.append(DraftRow(candidate, status, version))
    # About 4 characters a token for English slides; the instructions add under a thousand.
    tokens = sum(chars for _, chars in found.todo) // 4
    return DraftView(found, rows, others, setup_model(course), round(tokens / 1000),
                     round(found.chars / 4 / 1000))


def prefix(kind: str, version: str) -> str:
    """What the version box starts with: a slide's "3.5.1" as 3.5, any 3.5.x, since pinning
    the patch release is rarely meant; Java, gcc and g++ by their major version only. The slide's
    own version stays in view next to the box."""
    parts = version.split(".")
    return ".".join(parts[:1] if kind in ("java", *COMPILERS) else parts[:2])


def setup_model(course: Course) -> str | None:
    """The model a draft would ask (requires_draft.model's choice), as a page names it;
    None when the course has no models, as the page then cannot tell whether a run
    could ask any (the LLM_* variables of .env, which the GUI does not read)."""
    found = setup_profile(course)
    if found is None:
        return None
    profile, role, data = found
    return (f"{profile} ({data.get('provider', '?')}: "
            f"{data.get('model') or data.get('provider')}), the {role} model")


def setup_profile(course: Course) -> tuple[str, str, dict] | None:
    """(profile name, the role that names it, its [llm.profiles] table) of the model a
    draft would ask: the setup role's, else plan's, else generate's; None without one."""
    llm = llm_settings.section(course)  # the shared models too (owner, 2026-11-12)
    if not llm:
        return None
    named = llm.get("roles", {})
    role = next((r for r in (*requires_draft.ROLES, "generate") if named.get(r)), None)
    data = llm.get("profiles", {}).get(named[role]) if role else None
    if not isinstance(data, dict):
        return None
    return named[role], role, data


def chat_profiles(course: Course) -> list[tuple[str, str, str]]:
    """Every profile of the course a chat request could go to, as (name, provider,
    model), in the file's order; the one the embedding role names is left out (an
    embedding model answers no chat). For the Language page's model choice (owner,
    2026-11-10: every course's setup model was the same Sonnet, so the choice was none)."""
    llm = llm_settings.section(course)  # the shared models too (owner, 2026-11-12)
    embedding = llm.get("roles", {}).get("embedding") if isinstance(llm, dict) else None
    found = []
    for name, data in (llm.get("profiles", {}) if isinstance(llm, dict) else {}).items():
        if name != embedding and isinstance(data, dict):
            provider = str(data.get("provider", "?"))
            found.append((name, provider, str(data.get("model") or provider)))
    return found


def draft_command(again: bool = False) -> list[str]:
    """`again`: every lecture, also those asked before and unchanged."""
    return [sys.executable, "-m", "tutor.materials.requires", *(["--again"] if again else [])]


def accept(course: Course, chosen: dict[str, str]) -> list[str]:
    """Add the ticked candidates ({name: version as typed}) to [requires], or replace the
    version of one listed already, by the same rules as the table's rows."""
    if not chosen:
        return [_("Tick the entries to add first.")]
    # A draft changes only its selected entries; existing comparisons must stay visible.
    table = dict(course.workspace.effective_requires)
    for name, version in chosen.items():
        table[_listed(table, name) or name] = version
    checked, problems = check_requires(list(table), list(table.values()), runner(course))
    problems = problems or save_requires(course, checked)
    # A compiler is a language's toolchain: accepting gcc adds C to the course's languages
    # (owner, 2026-11-07), and gxx C++, with the version just written. Not for a course
    # with a compiled language already: a C++ course that lists gcc beside gxx stays a C++
    # course. With both ticked at once the course becomes a C++ one (a C++ course's
    # lectures compile C as well, seldom the other way round); the page can change it.
    for language in (languages.CPP, languages.C):
        if not problems and language.toolchain in chosen and not compiled_language(course):
            # Imported here: languages_page imports this module for its [requires] rules.
            from tutor.gui import languages_page

            problems = languages_page.add_language(course, language.key)
    return problems


def _listed(table: dict[str, str], name: str) -> str | None:
    """The key [requires] holds `name` under (pip ignores case and -_.), or None."""
    key = requires_draft.pip_key(name)
    return next((n for n in table if requires_draft.pip_key(n) == key), None)


def _run_in_venv(course: Course, python: Path, args: list[str], run: Callable):
    """A short command with the course's venv, from the repository (where .env is), with
    the course's paths set as tasks have them."""
    env = {**os.environ, "WORKSPACE_DIR": str(course.workspace.root),
           "LECTURE_DIR": str(course.workspace.lecture_dir)}
    return run([str(python), *args], capture_output=True, text=True,
               timeout=CHECK_TIMEOUT_S, cwd=tasks.REPO, env=env)


def _data(course: Course) -> dict:
    return toml_edit.read(course.workspace.root)
