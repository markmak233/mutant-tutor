"""validation/csource.py: the C and C++ part of rules `safe` and `api`, on source text only.
Nothing here compiles or runs anything. C++'s tests are the last part."""

from pathlib import Path

import pytest

from tutor.validation.csource import (
    C_HEADERS,
    CPP_HEADERS,
    defines,
    directives,
    find_hazards,
    find_violations,
    spliced,
    standard_headers,
    tokens,
)

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"
LOCAL = {"student.c", "student.h", "driver.c"}


def hazards(source: str, headers=C_HEADERS, local=LOCAL) -> list[str]:
    return find_hazards(source, headers, local)


# --- includes ---------------------------------------------------------------------------


def test_the_standard_headers_and_the_exercises_own_files_may_be_included():
    source = ('#include <stdio.h>\n#include <stdlib.h>\n# include <math.h>\n'
              '#include "student.h"\n')
    assert hazards(source) == []


def test_another_header_needs_the_course_to_allow_it():
    source = "#include <unistd.h>\n"
    assert hazards(source) == ["line 1: #include <unistd.h> is not allowed (allowed: the C "
                               "standard headers and the course's [safety] allow_headers)"]
    assert hazards(source, headers=C_HEADERS | {"unistd.h"}) == []


@pytest.mark.parametrize("name", ["../secret.h", "/etc/passwd", "sub/x.h", "other.h"])
def test_a_quoted_include_names_only_a_file_of_the_exercise(name):
    """The compiler reads what an include names, on the learner's machine too."""
    assert hazards(f'#include "{name}"\n') == [
        f'line 1: #include "{name}" is not allowed: only a file of the exercise, by its plain '
        "name"]


@pytest.mark.parametrize(("line", "message"), [
    ("#include HEADER", "#include HEADER is not allowed"),
    ("#embed \"/etc/passwd\"", "#embed is not allowed"),
    ("#import <stdio.h>", "#import is not allowed"),
    ("#include_next <stdio.h>", "#include_next is not allowed"),
])
def test_other_forms_of_include_are_refused(line, message):
    assert hazards(line + "\n")[0].startswith(f"line 1: {message}")


def test_an_include_continued_over_two_lines_is_read_whole():
    assert hazards("int x;\n#include \\\n  <unistd.h>\n") == [
        "line 2: #include <unistd.h> is not allowed (allowed: the C standard headers and the "
        "course's [safety] allow_headers)"]


def test_an_include_in_a_comment_is_not_one():
    assert hazards("/* #include <unistd.h> */\n// #include <sys/socket.h>\nint x;\n") == []


# --- names and paths --------------------------------------------------------------------


@pytest.mark.parametrize("name", ["system", "popen", "fork", "execve", "socket", "dlopen",
                                  "syscall"])
def test_process_network_and_system_call_names_are_refused(name):
    found = hazards(f"#include <stdlib.h>\nint main(void) {{ {name}(\"x\"); return 0; }}\n")
    assert found == [f"line 2: {name} is not allowed (processes, network or system calls; if "
                     "it is a name of your own, rename it)"]


def test_a_function_declared_by_hand_or_taken_by_address_is_refused_too():
    """A header check alone misses these: C lets code declare a library function itself."""
    source = ("int system(const char *command);\n"
              "int (*run)(const char *) = system;\n")
    assert [h.split(":")[0] for h in hazards(source)] == ["line 1", "line 2"]


def test_names_in_comments_strings_or_longer_names_are_not_uses():
    source = ('/* system("ls") */\n'
              'int systematic = 0; // fork\n'
              'const char *s = "popen(1) and system";\n'
              "char c = 's';\n")
    assert hazards(source) == []


def test_inline_assembly_and_token_pasting_are_refused():
    found = hazards('int main(void) { __asm__("nop"); return 0; }\n#define CAT(a, b) a##b\n')
    assert found == [
        "line 1: inline assembly (__asm__) is not allowed",
        "line 2: token pasting (##) is not allowed: it builds names this check cannot see",
    ]


@pytest.mark.parametrize("call", ['fopen("/etc/passwd", "r")', 'fopen("../data.txt", "r")',
                                  'remove("~/notes")', 'rename("a.txt", "../b.txt")'])
def test_a_literal_path_outside_the_exercise_is_refused(call):
    found = hazards(f"#include <stdio.h>\nvoid f(void) {{ {call}; }}\n")
    assert len(found) == 1 and found[0].startswith("line 2: ")
    assert found[0].endswith("reaches outside the exercise")


def test_paths_inside_the_exercise_or_from_a_variable_are_allowed():
    source = ('#include <stdio.h>\n'
              'void f(const char *path) { fopen("data/in.txt", "r"); fopen(path, "w"); }\n')
    assert hazards(source) == []


def test_line_numbers_count_lines_inside_comments_and_strings():
    source = '/* one\n   two\n*/\nconst char *s = "a\\nb";\n\nint x = system;\n'
    assert hazards(source)[0].startswith("line 6: system")


def test_the_examples_c_files_pass():
    files = [*sorted(EXAMPLES.glob("*-c/exercise/*.[ch]")),
             *sorted(EXAMPLES.glob("*-c/solution/**/*.c"))]
    assert len(files) >= 10
    for path in files:
        root = next(folder for folder in path.parents if (folder / "exercise").is_dir())
        local = {p.name for p in root.glob("exercise/*")} | {"student.c"}
        assert hazards(path.read_text(encoding="utf-8"), local=local) == [], path


# --- rule api ---------------------------------------------------------------------------


def test_a_forbidden_call_is_found_with_its_line_but_not_in_comments_or_strings():
    source = ('#include <stdlib.h>\n'
              '/* qsort would be easier */\n'
              'void sort(int *a, int n) {\n'
              '    puts("no qsort here");\n'
              '    qsort(a, n, sizeof *a, 0);\n'
              '}\n')
    assert find_violations(source, {"forbidden_calls": ["qsort"]}) == ["line 5: uses qsort"]


def test_required_definitions_need_a_body_not_a_prototype():
    source = "int swap(int *a, int *b);\nstatic int helper(void) { return 1; }\n"
    assert find_violations(source, {"required_definitions": ["swap", "helper"]}) == [
        "does not define swap"]


def test_an_unknown_constraint_key_is_reported():
    assert find_violations("", {"forbidden_imports": ["x"]}) == [
        "unknown constraint key(s) for C: forbidden_imports"]


def test_defines_finds_functions_at_file_level_only():
    source = ("struct point { int x, y; };\n"
              "int table[] = { 1, 2 };\n"
              "#define MAX(a, b) ((a) > (b) ? (a) : (b))\n"
              "int main(int argc, char **argv)\n{\n"
              "    if (argc > 1) { return 1; }\n"
              "    while (0) { }\n"
              "    return 0;\n}\n"
              "static int pick(int k) { return k; }\n")
    assert defines(source) == {"main", "pick"}


# --- other spellings: joined lines, digraphs, trigraphs -------------------------------------


@pytest.mark.parametrize(("source", "message"), [
    # A compiler joins a line ending in a backslash to the next before it reads any token.
    ('int main(void) { sys\\\ntem("id"); }\n', "line 1: system is not allowed"),
    ('int main(void) { sys\\  \ntem("id"); }\n', "line 1: system is not allowed"),
    ("#inc\\\nlude <unistd.h>\n", "line 1: #include <unistd.h> is not allowed"),
    # %: is #, so %:%: is the token pasting the check refuses, and %:include an include.
    ("%:include <unistd.h>\n", "line 1: the digraph %: is not allowed"),
    ('#define C(a, b) a%:%:b\nint main(void) { C(sys, tem)("id"); }\n',
     "line 1: the digraph %: is not allowed"),
    # ??= is #, ??/ a backslash, but only under some compiler flags: refused, not read.
    ("??=include <unistd.h>\n", "line 1: the trigraph ??= is not allowed"),
    ('int main(void) { sys??/\ntem("id"); }\n', "line 1: the trigraph ??/ is not allowed"),
    ("// a comment ??/\nint x;\n", "line 1: the trigraph ??/ is not allowed"),
])
def test_another_spelling_does_not_get_past_the_rules(source, message):
    assert any(found.startswith(message) for found in hazards(source)), hazards(source)


def test_ordinary_continued_macros_and_percent_signs_in_strings_pass():
    source = ('#include <stdio.h>\n#define SQUARE(x) \\\n    ((x) * (x))\n'
              'int main(void) { printf("%d%%: done\\n", SQUARE(2)); return 4 % 3; }\n')
    assert hazards(source) == []


def test_joined_lines_leave_every_later_line_its_number():
    source = '#define A \\\n  1\nint main(void) { system("x"); }\n'
    assert spliced(source).count("\n") == source.count("\n")
    assert hazards(source)[0].startswith("line 3: system is not allowed")


def test_tokens_and_directives_leave_comments_out():
    source = '#define A 1 /* note */\nint x = A; // trailing\n'
    assert [t.text for t in tokens(source)] == ["#", "define", "A", "1", "int", "x", "=", "A", ";"]
    assert directives(source) == [(1, "#define A 1")]


# --- C++ --------------------------------------------------------------------------------

CPP_LOCAL = {"student.cpp", "student.h", "driver.cpp"}
LECTURES = EXAMPLES / "lectures" / "cpp-workshop"


def cpp_hazards(source: str, headers=CPP_HEADERS, local=CPP_LOCAL) -> list[str]:
    return find_hazards(source, headers, local, "cpp")


def test_cpp_may_include_its_standard_headers_and_cs():
    source = ('#include <iostream>\n#include <vector>\n#include <cmath>\n#include <stdio.h>\n'
              '#include <fstream>\n#include "student.h"\nint main() { return 0; }\n')
    assert cpp_hazards(source) == []
    assert standard_headers("cpp") == CPP_HEADERS and standard_headers("c") == C_HEADERS
    # A C exercise does not get C++'s headers.
    assert hazards("#include <vector>\n")[0].startswith("line 1: #include <vector> is not")


@pytest.mark.parametrize("header", ["thread", "mutex", "future", "atomic", "filesystem",
                                    "random", "regex", "unistd.h", "bits/stdc++.h"])
def test_cpp_headers_for_threads_the_file_system_and_the_like_need_the_course(header):
    found = cpp_hazards(f"#include <{header}>\n")
    assert found == [f"line 1: #include <{header}> is not allowed (allowed: the C++ standard "
                     "headers and the course's [safety] allow_headers)"]
    assert cpp_hazards(f"#include <{header}>\n", headers=CPP_HEADERS | {header}) == []


def test_std_system_and_the_other_system_names_are_refused_in_cpp():
    source = '#include <cstdlib>\nint main() { return std::system("id"); }\n'
    assert cpp_hazards(source)[0].startswith("line 2: system is not allowed")


def test_a_digit_separator_does_not_hide_what_follows_it():
    # Read as a character literal's opening, the ' would swallow the text up to the next
    # one, and `system` between them would never be seen.
    source = ("int main() {\n"
              "    long big = 1'000'000;\n"
              "    char c = 'x'; system(\"id\"); char d = 'y';\n"
              "    return big > 0 && c < d;\n}\n")
    assert [m.split(":")[1].strip()[:6] for m in cpp_hazards(source)] == ["system"]
    one_line = "int main() { int n = 1'0; system(\"id\"); char c = 'x'; return n + c; }\n"
    assert cpp_hazards(one_line)[0].startswith("line 1: system is not allowed")
    # A number is one token, in C as in C++.
    assert [t.text for t in tokens("x = 1'000 + 0x1Fu + 2.5e-3;", "cpp")] == [
        "x", "=", "1'000", "+", "0x1Fu", "+", "2.5e-3", ";"]
    assert [t.text for t in tokens("c = '1' + 10;")] == ["c", "=", "'1'", "+", "10", ";"]


@pytest.mark.parametrize("opening", ['R"(', 'u8R"x(', 'LR"(', 'uR"(', 'UR"('])
def test_a_raw_string_is_refused_not_read(opening):
    source = f'const char* text = {opening}a "quoted" word)";\nint main() {{ return 0; }}\n'
    assert any(m.startswith("line 1: a raw string literal") for m in cpp_hazards(source))


def test_what_only_looks_like_a_raw_string_is_not_one():
    # A name that ends in R, a space before the quote, and R in C, where it is a name.
    source = ('const char* VAR = "v";\n#define R "r"\n'
              'const char* a = R "x";\nint main() { return VAR == a; }\n')
    assert cpp_hazards(source) == []
    assert hazards('#define R "a"\nconst char *s = R"(";\n') == []


@pytest.mark.parametrize("line", [
    'std::ifstream in("/etc/passwd");', 'std::ofstream out{"../log.txt"};',
    'std::fstream both("~/notes.txt");', 'auto in = std::ifstream("/etc/hosts");',
    'std::ifstream in; in.open("/etc/passwd");'])
def test_a_file_stream_on_a_literal_path_outside_the_exercise_is_refused(line):
    source = f"#include <fstream>\nint main() {{ {line} return 0; }}\n"
    assert len(cpp_hazards(source)) == 1 and "reaches outside the exercise" in cpp_hazards(
        source)[0]


def test_a_file_stream_inside_the_exercise_or_passed_around_is_allowed():
    source = ('#include <fstream>\n#include <iostream>\n#include <string>\n'
              'void show(std::ofstream& out) { out << "/ " << "../" << "\\n"; }\n'
              'int main(int argc, char** argv) {\n'
              '    std::ifstream in("data.txt");\n'
              '    std::ifstream named(argv[argc - 1]);\n'
              '    std::ofstream out("out/result.txt");\n'
              '    show(out);\n    return 0;\n}\n')
    assert cpp_hazards(source) == []


def test_defines_finds_cpp_functions_members_and_constructors():
    source = (
        "#include <string>\n"
        "class Trail {\npublic:\n"
        "    Trail(const std::string& name, int climb);\n"       # declared only
        "    int climb() const { return climb_; }\n"             # defined in the class
        "    std::string label() const;\n"
        "    bool open() const noexcept override { return true; }\n"
        "private:\n    std::string name_;\n    int climb_;\n};\n"
        "Trail::Trail(const std::string& name, int climb) : name_(name), climb_{climb} {}\n"
        "std::string Trail::label() const {\n"
        "    if (climb_ > 800) { return name_ + \"!\"; }\n"
        "    for (int i = 0; i < 2; i++) { }\n"
        "    return name_;\n}\n"
        "auto total(int a, int b) -> int { return a + b; }\n"
        "int declared_only(int x);\n"
        "namespace trip { int nested(int x) { return x; } }\n"
        "int main() {\n"
        "    auto twice = [](int x) { return 2 * x; };\n"
        "    while (false) { }\n"
        "    switch (twice(1)) { default: break; }\n"
        "    try { total(1, 2); } catch (const std::exception& e) { }\n"
        "    return static_cast<int>(sizeof(int) > 2);\n}\n")
    # A member's name alone; neither the initialisers (name_, climb_) nor a keyword.
    assert defines(source, "cpp") == {"Trail", "climb", "label", "open", "total", "nested",
                                      "main"}


def test_cpp_constraints_are_checked_on_cpp_tokens():
    source = ("#include <algorithm>\n#include <vector>\n"
              "// std::sort is not used here\n"
              "void order(std::vector<int>& v) { std::sort(v.begin(), v.end()); }\n"
              "int largest(const std::vector<int>& v) { return v.empty() ? 0 : v[0]; }\n")
    constraints = {"forbidden_calls": ["sort"], "required_definitions": ["largest", "average"]}
    assert find_violations(source, constraints, "cpp") == [
        "line 4: uses sort", "does not define average"]


def test_every_program_of_the_cpp_lectures_passes_the_check():
    """What the synthetic lectures teach must be writable in an exercise: no program of
    theirs trips the static check (and each one defines main)."""
    import html
    import re

    programs = [html.unescape(code)
                for path in sorted(LECTURES.glob("*.html"))
                for code in re.findall(r'<code class="language-cpp">(.*?)</code>',
                                       path.read_text(encoding="utf-8"), re.DOTALL)]
    assert len(programs) >= 20
    for program in programs:
        assert cpp_hazards(program) == [], program
        assert "main" in defines(program, "cpp"), program
