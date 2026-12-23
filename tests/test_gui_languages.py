"""A course's language on the GUI (owner, 2026-11-07): ticking C on the Environment page, the
host refused for a C course, a C compiler that only differs here, asking every lecture again,
and New batch held back for C until C generation is built. No venv, Docker or model: tasks
are recorded instead of started. Lecture lines are made up."""

import json
import tomllib
from pathlib import Path

import pytest

pytest.importorskip("flask")  # the `gui` extra

from tutor.doctor_rows import Row  # noqa: E402
from tutor.gui import courses, doctor_page, environment, languages_page, tasks  # noqa: E402
from tutor.gui.app import create_app  # noqa: E402
from tutor.gui.routes.common import NEEDS_CONTAINER  # noqa: E402
from tutor.materials import cache  # noqa: E402

TOKEN = "test-token"
BASE = "http://127.0.0.1:5000"
TOML = """course = "cdemo"   # the course id

[requires]
python = "3.11"   # the venv's Python

[llm.profiles.cheap]
provider = "glm"
model = "glm-5.3-flash"

[llm.roles]
plan = "cheap"
generate = "cheap"
"""


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


@pytest.fixture
def root(tmp_path):
    _write(tmp_path / "cdemo" / "workspace.toml", TOML)
    entries = [cache.Entry(1, None, "text", "h1", "Compile it:\ngcc -Wall -std=c99 celsius.c"),
               cache.Entry(2, None, "text", "h2", "gcc -std=c99 -Wall -c utility.c")]
    _write(tmp_path / "cdemo" / "cache" / "lectures" / "lecture02.html.md",
           cache.render("lecture02.html", entries))
    return tmp_path


@pytest.fixture
def course(root):
    return courses.get_course(root, "cdemo")


@pytest.fixture
def started(monkeypatch):
    calls = []

    def fake_start(course_root, title, commands, env, meta=None):
        calls.append({"title": title, "commands": commands, "meta": meta})
        return tasks.Task("20260102-100000-0abcde", course_root, title, tasks.RUNNING, "",
                          None, commands, [], 1, meta or {})

    monkeypatch.setattr(tasks, "start", fake_start)
    return calls


def _browser(root):
    client = create_app(root, TOKEN, port=5000).test_client()
    client.get(f"/?token={TOKEN}", base_url=BASE)
    return client


def post(client, path, data=None):
    return client.post(path, base_url=BASE, data=data or {}, headers={"Origin": BASE})


def _data(course) -> dict:
    return tomllib.loads((course.workspace.root / "workspace.toml").read_text(encoding="utf-8"))


def _page(client, path="/c/cdemo/environment/") -> str:
    return client.get(path, base_url=BASE).get_data(as_text=True)


def test_a_python_course_lists_python_alone_and_offers_c_with_why(root):
    """No C settings until C is in the list; "Add a language" offers it, saying the lectures
    compile C, and names the languages not supported yet."""
    text = _page(_browser(root))

    assert "<strong>Python</strong>" in text and "<strong>C</strong>" not in text
    assert "C: compiler settings" not in text and 'name="flags"' not in text
    assert '<option value="c">C</option>' in text
    assert '<option value="java">Java</option>' in text
    assert ("The lectures compile C: 2 of 2 compile lines, e.g. lecture02.html p.1: "
            "<code>gcc -Wall -std=c99 celsius.c") in text


def test_adding_c_from_the_list_uses_the_lectures_flags_and_shows_its_settings(root, course):
    client = _browser(root)
    response = post(client, "/c/cdemo/environment/languages/add", {"language": "c"})

    assert response.status_code == 303 and "notice=language-added" in response.location
    data = _data(course)
    assert data["languages"] == {"c": {"flags": ["-Wall", "-std=c99"]}}
    assert data["requires"]["gcc"] == languages_page.IMAGE_GCC
    text = _page(client)
    assert "<strong>C</strong> <span class=\"muted\">gcc</span>" in text
    assert 'name="version:gcc" value="14"' in text and ">Remove</button>" in text
    assert "C: compiler settings" in text and 'value="-Wall -std=c99"' in text
    assert '<option value="c">' not in text  # added already: no form, the others named
    assert 'name="language"' not in text.split("C: compiler settings")[0].split(
        "Save the versions")[1] and "Not supported yet: assembly, C#, Go" in text


CPP_PAGES = [cache.Entry(1, None, "text", "h1", "Build it:\ng++ -std=c++17 -Wall rain.cpp"),
             cache.Entry(2, None, "text", "h2", "g++ -Wall -std=c++17 -o words words.cpp")]


@pytest.fixture
def cpp_root(root):
    """The course with lectures that compile C++ in place of C."""
    _write(root / "cdemo" / "cache" / "lectures" / "lecture02.html.md",
           cache.render("lecture02.html", CPP_PAGES))
    return root


def test_adding_cpp_writes_its_table_gxx_and_the_editors_cpp_standard(cpp_root, course):
    """C++ goes in as C does, under its own names: [languages.cpp] with the flags of the
    lectures' g++ lines, gxx (not gcc: the image's g++ brings it) and cppStandard."""
    client = _browser(cpp_root)
    before = _page(client)
    assert '<option value="cpp">C++</option>' in before
    assert ("The lectures compile C++: 2 of 2 compile lines, e.g. lecture02.html p.1: "
            "<code>g++ -std=c++17 -Wall rain.cpp") in before
    assert "The lectures compile C:" not in before  # a g++ line is not a C compile line

    response = post(client, "/c/cdemo/environment/languages/add", {"language": "cpp"})

    assert response.status_code == 303 and "notice=language-added-cpp" in response.location
    data = _data(course)
    assert data["languages"] == {"cpp": {"flags": ["-std=c++17", "-Wall"]}}
    assert data["requires"] == {"python": "3.11", "gxx": "14"}
    editor = json.loads((course.workspace.root / ".vscode" / "c_cpp_properties.json")
                        .read_text(encoding="utf-8"))["configurations"][0]
    assert editor["cppStandard"] == "c++17"
    text = _page(client, response.location)
    assert "C++ added: [languages.cpp]" in text
    assert "<strong>C++</strong> <span class=\"muted\">gxx</span>" in text
    assert 'name="version:gxx" value="14"' in text
    assert "C++: compiler settings" in text and 'value="-std=c++17 -Wall"' in text
    assert "with g++ in its image" in text and "Save C++&#39;s settings" in text
    assert '<option value="c">' not in text  # one compiled language: C is not offered now


def test_cpp_settings_take_headers_without_a_suffix_and_removing_takes_all(cpp_root, course):
    client = _browser(cpp_root)
    post(client, "/c/cdemo/environment/languages/add", {"language": "cpp"})

    form = {"c": "on", "language": "cpp", "flags": "-std=c++20 -Wall",
            "headers": "filesystem sys/stat.h"}
    response = post(client, "/c/cdemo/environment/language", form)
    assert response.status_code == 303 and "notice=language-saved-cpp" in response.location
    data = _data(course)
    assert data["languages"] == {"cpp": {"flags": ["-std=c++20", "-Wall"]}}
    assert data["safety"] == {"allow_headers": ["filesystem", "sys/stat.h"]}

    refused = post(client, "/c/cdemo/environment/language", {**form, "headers": "../x"})
    assert refused.status_code == 400
    assert "../x is not a header name such as filesystem" in refused.get_data(as_text=True)

    response = post(client, "/c/cdemo/environment/languages/remove", {"language": "cpp"})
    assert "notice=language-removed-cpp" in response.location
    data = _data(course)
    assert "languages" not in data and "safety" not in data
    assert data["requires"] == {"python": "3.11"}
    assert not (course.workspace.root / ".vscode" / "c_cpp_properties.json").exists()


def test_a_cpp_course_accepting_gcc_from_the_lectures_stays_a_cpp_course(cpp_root, course):
    """Accepting gcc adds C to a course with no compiled language; a C++ course only gets
    the row, beside its gxx."""
    client = _browser(cpp_root)
    post(client, "/c/cdemo/environment/languages/add", {"language": "cpp"})

    # Read again, as each request does: `course` was loaded before C++ was added.
    now = courses.get_course(cpp_root, "cdemo")
    with create_app(cpp_root, TOKEN).test_request_context():
        assert environment.accept(now, {"gcc": "14"}) == []

    data = _data(course)
    assert list(data["languages"]) == ["cpp"]
    assert data["requires"] == {"python": "3.11", "gxx": "14", "gcc": "14"}


def test_a_course_with_c_is_not_given_cpp_as_well(root, course):
    """One compiled language a course: the page does not offer the other, and a request
    for it (an old page, a typed address) changes nothing."""
    client = _browser(root)
    post(client, "/c/cdemo/environment/languages/add", {"language": "c"})
    before = (course.workspace.root / "workspace.toml").read_text(encoding="utf-8")

    response = post(client, "/c/cdemo/environment/languages/add", {"language": "cpp"})

    assert response.status_code == 400
    assert "remove C before adding C++" in response.get_data(as_text=True)
    assert (course.workspace.root / "workspace.toml").read_text(encoding="utf-8") == before


def test_a_language_that_cannot_be_added_is_refused(root, course):
    before = (course.workspace.root / "workspace.toml").read_text(encoding="utf-8")
    response = post(_browser(root), "/c/cdemo/environment/languages/add",
                    {"language": "rust"})
    assert response.status_code == 400 and "not a language that can be added" in (
        response.get_data(as_text=True))
    assert (course.workspace.root / "workspace.toml").read_text(encoding="utf-8") == before


def test_ticking_c_writes_its_table_its_headers_and_gcc_keeping_the_rest(root, course):
    response = post(_browser(root), "/c/cdemo/environment/language",
                    {"c": "on", "flags": " -Wall  -std=c99 ", "headers": "unistd.h, sys/stat.h"})

    assert response.status_code == 303 and "notice=language-saved" in response.location
    data = _data(course)
    assert data["languages"] == {"c": {"flags": ["-Wall", "-std=c99"]}}
    assert data["safety"] == {"allow_headers": ["unistd.h", "sys/stat.h"]}
    assert data["requires"] == {"python": "3.11", "gcc": languages_page.IMAGE_GCC}
    text = (course.workspace.root / "workspace.toml").read_text(encoding="utf-8")
    assert "# the course id" in text and "# the venv's Python" in text
    assert (course.workspace.root / "workspace.toml.bak").is_file()
    # VS Code's C settings follow the flags (step 4b).
    editor = json.loads((course.workspace.root / ".vscode" / "c_cpp_properties.json")
                        .read_text(encoding="utf-8"))
    assert editor["configurations"][0]["cStandard"] == "c99"


def test_removing_c_takes_its_table_headers_and_gcc_and_keeps_the_rest(root, course):
    """gcc is C's row in the language list, so it goes with C (owner, 2026-11-07)."""
    client = _browser(root)
    post(client, "/c/cdemo/environment/language", {"c": "on", "flags": "-Wall", "headers": "x.h"})

    response = post(client, "/c/cdemo/environment/languages/remove", {"language": "c"})

    assert "notice=language-removed" in response.location
    data = _data(course)
    assert "languages" not in data and "safety" not in data
    assert data["requires"] == {"python": "3.11"}
    assert not (course.workspace.root / ".vscode" / "c_cpp_properties.json").exists()


def test_a_courses_own_vs_code_c_settings_are_left_alone(root, course):
    own = course.workspace.root / ".vscode" / "c_cpp_properties.json"
    own.parent.mkdir(exist_ok=True)
    mine = '{"configurations": [{"name": "Mine"}], "version": 4}\n'
    own.write_text(mine, encoding="utf-8")

    response = post(_browser(root), "/c/cdemo/environment/language",
                    {"c": "on", "flags": "-Wall -std=c99", "headers": ""})

    assert "notice=language-saved-own-editor" in response.location
    assert own.read_text(encoding="utf-8") == mine


@pytest.mark.parametrize(("flags", "headers", "says"), [
    ("-Wall extra.c", "", "The compiler flags must be options"),
    ("-Wall", "../secret.h", "../secret.h is not a header name"),
    ("-Wall", "<unistd.h>", "&lt;unistd.h&gt; is not a header name"),  # escaped
])
def test_a_refused_language_form_writes_nothing_and_comes_back_as_typed(root, course, flags,
                                                                         headers, says):
    client = _browser(root)
    post(client, "/c/cdemo/environment/languages/add", {"language": "c"})
    before = (course.workspace.root / "workspace.toml").read_text(encoding="utf-8")

    response = post(client, "/c/cdemo/environment/language",
                    {"c": "on", "flags": flags, "headers": headers})

    text = response.get_data(as_text=True)
    assert response.status_code == 400 and says in text
    assert f'value="{flags}"' in text
    assert (course.workspace.root / "workspace.toml").read_text(encoding="utf-8") == before


def test_a_c_course_cannot_choose_the_host(root, course):
    client = _browser(root)
    post(client, "/c/cdemo/environment/language", {"c": "on", "flags": "-Wall"})

    text = _page(client)
    assert 'value="host" disabled' in text and "not for a C course" in text
    response = post(client, "/c/cdemo/environment/runner", {"runner": "host", "understood": "on"})
    assert response.status_code == 400
    assert "A C course&#39;s tests run only in a container" in response.get_data(as_text=True)
    assert "isolation" not in _data(course)


def test_the_container_rule_names_the_courses_own_compiled_language(root, course,
                                                                   ):
    """The rule is every compiled language's, not C's alone: a C++ course is refused the
    host in its own name, on the Environment page, the course page and the new-batch
    page."""
    path = root / "cdemo" / "workspace.toml"
    path.write_text(TOML + '\n[languages.cpp]\nflags = ["-std=c++17", "-Wall"]\n',
                    encoding="utf-8")
    client = _browser(root)

    assert environment.compiled_without_container(course).title == "C++"
    text = _page(client)
    assert 'value="host" disabled' in text and "not for a C++ course" in text
    response = post(client, "/c/cdemo/environment/runner", {"runner": "host", "understood": "on"})
    assert response.status_code == 400
    assert "A C++ course&#39;s tests run only in a container" in response.get_data(as_text=True)
    assert "isolation" not in _data(course)
    assert "A C++ course&#39;s tests run only in a container" in _page(client, "/c/cdemo/")
    refused = post(client, "/c/cdemo/new-batch", {"label": "w1", "mode": "learn"})
    assert refused.status_code == 409
    assert "A C++ course&#39;s exercises are validated only" in refused.get_data(as_text=True)


def test_a_language_not_supported_is_said_on_the_page_and_the_course_page(root, course):
    path = course.workspace.root / "workspace.toml"
    path.write_text(path.read_text(encoding="utf-8") + "\n[languages.rust]\n", encoding="utf-8")
    client = _browser(root)

    assert "rust is not supported yet" in _page(client)
    assert "rust is not supported yet" in _page(client, "/c/cdemo/")


def test_container_course_uses_doctor_skip_for_host_compiler(root, monkeypatch):
    monkeypatch.setattr(doctor_page, "report", lambda course: [
        Row("SKIP", "tools on this machine: not needed, tests run in the course image "
            "(`tutor test`)")])
    text = _page(_browser(root), "/c/cdemo/environment/check")
    assert "Skipped" in text and "tutor test" in text and "chip-differs" not in text
    assert "chip-done" in text and "not met yet" not in text
    # The legacy Check utility still treats an absent compiler as missing for its other callers.
    missing = {"name": "gcc", "required": "12", "found": None, "ok": False}
    assert environment.Check("/v/python", [missing]).missing == [missing]


def test_every_lecture_can_be_asked_again(root, course, started):
    """Once all are looked at, the page still offers a new look (owner, 2026-11-07)."""
    client = _browser(root)
    response = post(client, "/c/cdemo/environment/draft", {"again": "1"})

    assert response.status_code == 303
    assert started[0]["commands"] == [environment.draft_command(again=True)]
    assert started[0]["commands"][0][-1] == "--again"
    assert started[0]["title"] == "Find requirements in every lecture again"


def test_new_batch_waits_for_a_c_course_to_run_its_tests_in_a_container(root, course,
                                                                        started):
    """Every draft of a C course on this machine would fail rule `safe`: nothing starts."""
    client = _browser(root)
    post(client, "/c/cdemo/environment/language", {"c": "on", "flags": "-Wall"})

    text = _page(client, "/c/cdemo/new-batch")
    assert "validated only in a container, so a batch starts once" in text
    assert 'action="/c/cdemo/new-batch"' not in text  # no form to start one
    form = {"label": "w1", "lecture": "lecture02.html", "mode": "learn", "how": "auto"}
    response = post(client, "/c/cdemo/new-batch", form)
    assert response.status_code == 409
    assert NEEDS_CONTAINER.startswith("A %(language)s course's")
    assert started == []
    assert "A C course&#39;s tests run only in a container" in _page(client, "/c/cdemo/")

    post(client, "/c/cdemo/environment/runner", {"runner": "container"})
    assert 'action="/c/cdemo/new-batch"' in _page(client, "/c/cdemo/new-batch")
    assert "A C course&#39;s tests run only in a container" not in _page(client, "/c/cdemo/")


def test_java_course_round_trip(root, course):
    """Only the JDK version belongs in the list. No C settings or host option."""
    client = _browser(root)
    base = "/c/cdemo/environment/"
    added = post(client, base + "languages/add", {"language": "java"})
    assert added.status_code == 303
    assert _data(course)["languages"] == {"java": {}}
    text = _page(client)
    assert 'name="version:javac" value="21"' in text
    assert "JUnit 5" in text and 'name="flags"' not in text
    assert 'value="host" disabled' in text
    assert not (course.workspace.root / ".vscode" / "c_cpp_properties.json").exists()
    assert post(client, base + "languages", {"version:javac": "8"}).status_code == 400
    assert post(client, base + "languages", {"version:javac": "17"}).status_code == 303
    assert _data(course)["requires"]["javac"] == "17"
    assert post(client, base + "languages/remove", {"language": "java"}).status_code == 303
    assert "javac" not in _data(course)["requires"] and not _data(course).get("languages")


def test_sql_course_round_trip(root, course):
    """SQLite needs a container, with no version row or extra pip requirement."""
    client = _browser(root)
    base = "/c/cdemo/environment/"
    before = _data(course).get("requires")
    assert '<option value="sql">SQL</option>' in _page(client)
    assert post(client, base + "languages/add", {"language": "sql"}).status_code == 303
    assert _data(course)["languages"] == {"sql": {}}
    text = _page(client)
    assert "SQLite" in text and "Included with Python" in text
    assert 'name="version:"' not in text and 'name="flags"' not in text
    assert 'value="host" disabled' in text
    assert _data(course).get("requires") == before
    assert post(client, base + "languages/remove", {"language": "sql"}).status_code == 303
    assert not _data(course).get("languages") and _data(course).get("requires") == before


def test_sql_exercise_page_and_test_action(root, course, started, monkeypatch):
    """Keep query editing and practice in the existing course and task flow."""
    client = _browser(root)
    base = "/c/cdemo/environment/"
    assert post(client, base + "languages/add", {"language": "sql"}).status_code == 303
    # Container selection is the same prerequisite as the CLI uses.
    assert post(client, base + "runner", {"runner": "host"}).status_code == 400
    assert post(client, base + "runner", {"runner": "container"}).status_code == 303
    batch = course.workspace.root / "batches" / "demo"
    folder = batch / "exercises" / "one"
    _write(batch / "manifest.json", json.dumps({"mode": "learn", "exercises": ["one"]}))
    _write(folder / "question.md", "# Count observations\n")
    _write(folder / "student.sql", "SELECT 0;\n")
    _write(folder / "hints.md", "## Hint 1\n\nCount matching rows.\n")
    _write(batch / "solutions" / "one" / "reference.sql", "SELECT secret_answer FROM t;\n")
    url = "/c/cdemo/b/demo/e/one/"
    for page in (url, url + "hints/"):
        text = _page(client, page)
        assert "student.sql" in text and "secret_answer" not in text
    assert "Run my tests in the container" in _page(client, url)
    monkeypatch.setattr(courses, "container_problem", lambda course: None)
    assert post(client, url + "test").status_code == 303
    assert started[0]["commands"][0][-3:] == ["tutor", "test", str(folder)]
