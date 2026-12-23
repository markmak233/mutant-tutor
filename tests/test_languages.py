"""A course's languages (tutor.languages): what workspace.toml declares, what is not supported
yet, and the compiler flags the lectures show. The lecture lines here are made up."""

from pathlib import Path

import pytest

from tutor import languages
from tutor.config import Workspace, load_workspace
from tutor.envcheck import check_workspace, requires_problems
from tutor.materials import cache


def test_python_needs_nothing_declared_and_c_is_a_table_of_its_own():
    assert languages.declared({}) == [] and languages.compiled_language({}) is None
    data = {"languages": {"c": {"flags": ["-Wall", "-std=c99"]}}}
    assert languages.declared(data) == ["c"] and languages.compiled_language(data).key == "c"
    assert languages.problems(data) == []


def test_the_compiled_language_is_the_supported_one_the_course_declares():
    """What holds for any compiled language (tests only in a container) asks this; a
    language not supported is none, whatever its table says."""
    assert languages.compiled_language({}) is None
    assert languages.compiled_language({"languages": {"c": {}}}).title == "C"
    assert languages.compiled_language({"languages": {"cpp": {}}}).compiler == "c++"
    assert languages.compiled_language({"languages": {"rust": {}}}) is None


def test_cpp_is_a_course_language_with_gxx_as_its_requires_name():
    data = {"languages": {"cpp": {"flags": ["-std=c++17", "-Wall"]}}}
    assert languages.problems(data) == []
    assert [found.key for found in languages.course_languages(data)] == ["python", "cpp"]
    assert (languages.CPP.toolchain, languages.CPP.default_version) == ("gxx", "14")
    assert "C++" not in languages.not_supported_yet()


def test_a_course_declaring_two_compiled_languages_is_told_to_keep_one():
    """Generation reads one language a course; the second would be passed over silently."""
    both = {"languages": {"cpp": {"flags": ["-std=c++17"]}, "c": {"flags": ["-Wall"]}}}

    [problem] = languages.problems(both)
    assert problem == ("a course has one compiled language, and this one declares "
                       "[languages.cpp] and [languages.c]: keep one")
    # Wrong as the file is, the container rule still has a language to answer for.
    assert languages.compiled_language(both).key == "cpp"
    assert languages.problems({"languages": {"cpp": {"flags": ["-std=c++17"]}}}) == []


@pytest.mark.parametrize(("languages_table", "says"), [
    ({"rust": {}},
     "[languages.rust]: rust is not supported yet "
     "(exercises can be in Python, C, C++, Java or SQL)"),
    ({"c": {"compiler": "clang"}}, "[languages.c]: unknown key compiler (known: flags)"),
    ({"c": {"flags": "-Wall"}}, "[languages.c] flags must be a list of compiler options"),
    ({"c": "yes"}, "[languages.c] must be a table"),
    ("c", "[languages] must be a table of languages"),
])
def test_what_is_wrong_with_languages_is_said(languages_table, says):
    found = languages.problems({"languages": languages_table})
    assert len(found) == 1 and found[0].startswith(says)


def test_the_cpp_compiler_under_another_name_and_a_build_tool_are_told_what_to_write():
    """g++ would be "not a package name" and cmake a pip package installed for nothing."""
    [gxx] = requires_problems({"g++": "14"})
    assert gxx.startswith("[requires] g++: the C++ compiler is written gxx here")
    [cmake] = requires_problems({"cmake": "3"})
    assert cmake.startswith("[requires] cmake is a build tool")
    assert requires_problems({"gxx": "14"}) == []


@pytest.mark.parametrize("name", ["rustc", "swift", "node", "Cargo"])
def test_a_toolchain_of_a_language_not_supported_is_not_taken_for_a_pip_package(name):
    """rustc would be a pip install that fails, which does not say why."""
    [problem] = requires_problems({name: "1"})
    assert "not supported yet (exercises can be in Python, C, C++, Java or SQL)" in problem
    assert languages.toolchain_problem("pyspark") is None


def test_the_check_reports_a_language_not_supported_and_a_toolchain_entry(tmp_path):
    ws = Workspace(root=tmp_path, course="x", requires={"rustc": "17"}, lecture_dir=tmp_path,
                   languages={"rust": {}})
    rustc, language = check_workspace(ws)
    assert (rustc.ok, rustc.found) == (False, None)
    assert rustc.hint.startswith("[requires] rustc is a Rust toolchain")
    assert (language.name, language.ok) == ("languages", False)
    assert "rust is not supported yet" in language.hint


def test_the_workspace_keeps_its_languages_table(tmp_path):
    (tmp_path / "workspace.toml").write_text(
        'course = "x"\n[languages.c]\nflags = ["-Wall"]\n', encoding="utf-8")
    ws = load_workspace({"WORKSPACE_DIR": str(tmp_path)})
    assert ws.languages == {"c": {"flags": ["-Wall"]}}
    assert check_workspace(ws) == []


# --- the flags the lectures compile with ------------------------------------------------------


def test_the_flags_most_compile_lines_share_are_suggested_with_the_first_such_line():
    pages = [
        ("lecture02", "p.4", "gcc -Wall -std=c99 celsius.c -o f2c\nint main(void)"),
        ("lecture02", "p.5", "  gcc -std=c99 -Wall -c utility.c"),  # the same set, reordered
        ("lecture05", "p.1", "CFLAGS = -Wall -std=c99 -ggdb\ngcc -O2 -std=c11 x.c"),
        ("lecture07", "p.2", "cc -std=c99 -Wall -DNUM=100 define.c -o program"),
        ("lecture08", "p.3", "The access rights: -Wall in a sentence, not a compile line"),
    ]
    found = languages.suggested_flags(pages)
    assert found.flags == ["-Wall", "-std=c99"]
    assert (found.lecture, found.page, found.count, found.lines) == ("lecture02", "p.4", 3, 4)
    assert found.line == "gcc -Wall -std=c99 celsius.c -o f2c"


def test_a_cpp_courses_flags_come_from_its_g_plus_plus_lines_only():
    """Each language reads its own compiler's lines: a C line in a C++ lecture (or the
    other way round) says nothing about the course's flags."""
    pages = [
        ("week1", "p.2", "g++ -std=c++17 -Wall rain.cpp -o rain"),
        ("week1", "p.6", "clang++ -Wall -std=c++17 words.cpp"),
        ("week2", "p.1", "c++ -std=c++20 -Wextra sort.cpp"),
        ("week2", "p.3", "gcc -std=c99 -Wall old.c"),  # C's compiler: not a C++ line
        ("week3", "p.1", "Written in C++ -std=c++11 was once new."),  # "C++", not the command
    ]
    found = languages.suggested_flags(pages, "cpp")
    assert found.flags == ["-std=c++17", "-Wall"]
    assert (found.lecture, found.page, found.count, found.lines) == ("week1", "p.2", 2, 3)
    assert languages.suggested_flags(pages).flags == ["-std=c99", "-Wall"]  # C: its one line
    assert languages.suggested_flags(pages[:3]) is None  # no gcc line: nothing for C


def test_no_compile_line_with_flags_suggests_nothing():
    pages = [("l1", "p.1", "gcc hello.c\nmake all"), ("l2", "p.1", "Use the gcc compiler.")]
    assert languages.suggested_flags(pages) is None


def test_lecture_pages_reads_the_cached_lectures(tmp_path):
    entries = [cache.Entry(1, None, "text", "h1", "gcc -Wall -std=c99 a.c"),
               cache.Entry(2, None, "text", "h2", "no command")]
    path = tmp_path / "cache" / "lectures" / "lecture02.html.md"
    path.parent.mkdir(parents=True)
    path.write_text(cache.render("lecture02.html", entries), encoding="utf-8")

    pages = languages.lecture_pages(Path(tmp_path))
    assert pages == [("lecture02.html", "p.1", "gcc -Wall -std=c99 a.c"),
                     ("lecture02.html", "p.2", "no command")]
    assert languages.suggested_flags(pages).flags == ["-Wall", "-std=c99"]
