"""Static checks of C and C++ source: read it, never run it (docs/design/execution.md, "Other
languages").

Two uses, as for Python (safety.py and api.py):
- find_hazards, the C part of rule `safe`. A static check cannot bound what C does (pointers,
  casts, system calls), so C exercises are validated only in a container. This check is for
  the other place generated C runs: the learner's own `pytest test_student.py` on their
  machine, which compiles the skeleton and any given driver.c. It stops the obvious:
  1. `#include <...>` only of the C standard headers (C_HEADERS) and a course's extra ones
     (workspace.toml `[safety] allow_headers`); `#include "..."` only of a file of the
     exercise itself, by its plain name; no other form (a macro, `#embed`, `#import`), since
     the compiler would read what it names;
  2. no inline assembly, and no `##` token pasting, which builds names this check cannot see;
  3. none of SYSTEM_NAMES (processes, the shell, sockets, loading code, raw system calls):
     a header check alone misses a function the code declares itself;
  4. no literal path that starts with "/" or "~" or contains ".." in a file-opening call;
  5. no other spelling of what the rules above look for: no trigraph (`??=` is `#`, `??/` a
     backslash) and no digraph `%:` (also `#`, and `%:%:` is `##`). Until 2026-11-18
     `%:include <unistd.h>` was not seen as an include.
- find_violations and defines, the C part of rule `api`: forbidden calls and required
  definitions on the reference.

Both work on tokens, with comments and the contents of string and character literals left
out, so a word in a comment or a printed message is not a use. Lines are joined first where
one ends in a backslash, as a compiler does before it reads any token (`spliced`): until
2026-11-18 a name cut in two that way (`sys\\` then `tem`) was read as two harmless words.
No preprocessor runs: a macro can still hide a name (the reason `##` is refused), so this
is a filter, not a proof.

C++ (`language="cpp"`) is read by the same tokens and rules, with what it adds:
- its standard headers (CPP_HEADERS; C's stay allowed), without threads, the file system and
  the like;
- a number is one token, so that a digit separator (`1'000`) is not taken for the start of a
  character literal, which would put every token after it out of step (C reads numbers the
  same way: in valid C the tokens that matter do not change);
- a raw string literal (`R"(...)"`) is refused, not read: inside one a backslash at a line's
  end joins nothing, while `spliced` joins lines before any token is read, so the two readings
  could be made to differ. The tokens are in step up to the first raw string, so it is seen;
- a literal path in what a file stream is made from (`std::ifstream in("...")`) is held to
  rule 4;
- `defines` knows a member function's `const`, a constructor's initialiser list and a
  function defined inside a class.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass

# The C standard library's headers (C99 and C11), without <threads.h>: what an exercise of a
# programming course needs. A course using POSIX headers (<unistd.h> for getopt) lists them in
# [safety] allow_headers.
C_HEADERS = frozenset({
    "assert.h", "complex.h", "ctype.h", "errno.h", "fenv.h", "float.h", "inttypes.h",
    "iso646.h", "limits.h", "locale.h", "math.h", "setjmp.h", "stdalign.h", "stdarg.h",
    "stdbool.h", "stddef.h", "stdint.h", "stdio.h", "stdlib.h", "stdnoreturn.h", "string.h",
    "tgmath.h", "time.h", "uchar.h", "wchar.h", "wctype.h",
})
# Names that start processes or shells, reach the network, load or map code, or make system
# calls directly. Most need a POSIX header, but C lets code declare a function itself.
SYSTEM_NAMES = frozenset({
    "system", "popen", "fork", "vfork", "clone",
    "execl", "execle", "execlp", "execv", "execve", "execvp", "execvpe", "fexecve",
    "posix_spawn", "posix_spawnp", "syscall", "ptrace", "kill",
    "socket", "connect", "bind", "listen", "accept", "socketpair",
    "dlopen", "dlsym", "mmap", "mprotect",
})
# The C++17 standard library's headers an exercise of a programming course needs, beside C's
# own (<stdio.h> and <cstdio> alike). Left out: threads and what goes with them (<thread>,
# <mutex>, <future>, <atomic>, <condition_variable>), <filesystem>, <random> (a test needs
# the same result every run), <regex>, <csignal> and <csetjmp>. A course lists what it needs
# of them in [safety] allow_headers.
CPP_HEADERS = C_HEADERS | frozenset({
    "algorithm", "array", "bitset", "cassert", "cctype", "cerrno", "cfloat", "chrono",
    "cinttypes", "climits", "cmath", "cstdarg", "cstddef", "cstdint", "cstdio", "cstdlib",
    "cstring", "ctime", "deque", "exception", "fstream", "functional", "initializer_list",
    "iomanip", "ios", "iosfwd", "iostream", "istream", "iterator", "limits", "list", "map",
    "memory", "new", "numeric", "optional", "ostream", "queue", "set", "sstream", "stack",
    "stdexcept", "string", "string_view", "tuple", "type_traits", "typeinfo",
    "unordered_map", "unordered_set", "utility", "variant", "vector",
})
ASM_NAMES = frozenset({"asm", "__asm", "__asm__"})
# Calls whose string arguments are paths (standard C and the POSIX ones a course may allow).
PATH_CALLS = frozenset({"fopen", "freopen", "remove", "rename", "open", "creat", "opendir"})
# C++'s file streams: the string a stream is made from is a path (`.open(...)` is in
# PATH_CALLS already).
STREAM_TYPES = frozenset({"ifstream", "ofstream", "fstream"})
# Names that a "(" follows without their being a function (C++; `defines`).
_NOT_FUNCTIONS = frozenset({
    "if", "for", "while", "switch", "catch", "return", "sizeof", "alignof", "decltype",
    "noexcept", "throw", "new", "delete", "operator", "static_assert", "typeid",
    "static_cast", "dynamic_cast", "const_cast", "reinterpret_cast",
})
# What may stand between a function's ")" and its body.
_AFTER_PARAMETERS = frozenset({"const", "noexcept", "override", "final", "volatile", "&"})

# One pattern for both languages; `{raw}` is C++'s raw-string opening, empty for C (where R
# before a string is an ordinary name). A number is read as a compiler's preprocessor reads
# one: digits, letters, dots, an exponent's sign, and a ' between two of them (C++14's and
# C23's digit separator), so `1'000` is one token and its ' opens no character literal.
_TOKEN_PATTERN = r"""
      (?P<comment>//[^\n]*|/\*.*?(?:\*/|\Z))
    {raw}
    | (?P<string>"(?:\\.|[^"\\\n])*")
    | (?P<number>\.?\d(?:[eEpP][+-]|'?\w|\.)*)
    | (?P<char>'(?:\\.|[^'\\\n])*')
    | (?P<name>[A-Za-z_]\w*)
    | (?P<paste>\#\#)
    | (?P<digraph>%:)
    | (?P<newline>\n)
    | (?P<other>\S)
    | \s
"""
_TOKEN = re.compile(_TOKEN_PATTERN.format(raw=""), re.VERBOSE | re.DOTALL)
# A raw string's opening: an optional encoding prefix, R and the quote, with nothing between.
_TOKEN_CPP = re.compile(_TOKEN_PATTERN.format(raw=r'| (?P<raw>(?:u8|[uUL])?R")'),
                        re.VERBOSE | re.DOTALL)
# A backslash that ends a line (gcc also takes one followed by spaces, with a warning).
_SPLICE = re.compile(r"\\[ \t]*\r?$")
# The nine trigraphs. A compiler reads them only in a strict ISO mode (`-std=c11`, the
# course default, does; `-std=gnu11` does not), so what the code means would depend on the
# flags: they are refused instead of read.
_TRIGRAPH = re.compile(r"\?\?[=/'()!<>-]")
_INCLUDE = re.compile(r"#\s*(include|include_next|import|embed)\b(.*)")
_INCLUDE_NAME = re.compile(r'^(?:<([A-Za-z0-9_./+-]+)>|"([^"]+)")$')


@dataclass(frozen=True)
class Token:
    kind: str  # "name", "string", "char", "number", "paste", "digraph", "raw" (C++: where a
    #            raw string opens) or "other" (one punctuation character)
    text: str
    line: int


def spliced(source: str) -> str:
    """`source` with every line that ends in a backslash joined to the next, which is what
    a C compiler does before anything else reads the text (translation phase 2), inside
    names, strings, comments and directives alike. As many empty lines follow a joined line
    as it took in, so every later line keeps its number."""
    lines = source.split("\n")
    out = []
    i = 0
    while i < len(lines):
        text, taken = lines[i], 0
        while _SPLICE.search(text) and i + 1 < len(lines):
            i += 1
            taken += 1
            text = _SPLICE.sub("", text) + lines[i]
        out.append(text)
        out.extend([""] * taken)
        i += 1
    return "\n".join(out)


def standard_headers(language: str = "c") -> frozenset[str]:
    """The <...> headers an exercise in `language` ("c" or "cpp") may include before the
    course allows more."""
    if language in ("java", "sql"):
        return frozenset()  # Java imports are checked separately.
    return CPP_HEADERS if language == "cpp" else C_HEADERS


def tokens(source: str, language: str = "c") -> list[Token]:
    """The tokens of `source` that matter here, each with its line, without comments.
    `language`: "c" or "cpp" (which has one more kind of token, "raw")."""
    found = []
    line = 1
    for match in (_TOKEN_CPP if language == "cpp" else _TOKEN).finditer(spliced(source)):
        kind = match.lastgroup
        if kind and kind not in ("comment", "newline"):
            found.append(Token(kind, match.group(), line))
        line += match.group().count("\n")
    return found


def without_comments(source: str) -> str:
    """`source` with every comment replaced by spaces, its newlines kept, so line numbers
    stay; a "//" inside a string literal is not a comment."""
    parts = []
    for match in _TOKEN.finditer(spliced(source)):
        text = match.group()
        parts.append(re.sub(r"[^\n]", " ", text) if match.lastgroup == "comment" else text)
    return "".join(parts)


def directives(source: str) -> list[tuple[int, str]]:
    """(line, text) of every preprocessor directive, comments removed and continued lines
    (a backslash at the end) joined: without_comments has joined them already."""
    return [(number, text.strip())
            for number, text in enumerate(without_comments(source).split("\n"), start=1)
            if text.lstrip().startswith("#")]


def find_hazards(source: str, headers: Collection[str], local_files: Collection[str],
                 language: str = "c") -> list[str]:
    """One message per finding, e.g. "line 3: #include <unistd.h> is not allowed".
    `headers`: the allowed <...> headers; `local_files`: the names an `#include "..."` may
    give, the exercise's own files; `language`: "c" or "cpp"."""
    if language == "sql":
        from tutor.testkit_sql import hazards
        return hazards(source)
    if language == "java":
        from tutor.validation import javasource
        return javasource.hazards(source)
    found = []
    cpp = language == "cpp"
    # Rule 5, on the text as written: a trigraph anywhere, a comment or a string included,
    # since `??/` at a line's end would join lines only under some compiler flags.
    for number, text in enumerate(source.split("\n"), start=1):
        found += [f"line {number}: the trigraph {m.group()} is not allowed (it is another "
                  "spelling of a character, read only under some compiler flags)"
                  for m in _TRIGRAPH.finditer(text)]
    for line, text in directives(source):
        include = _INCLUDE.match(text)
        if include:
            found += [f"line {line}: {m}" for m in _include_hazards(include, headers,
                                                                    local_files, cpp)]
    toks = tokens(source, language)
    for i, tok in enumerate(toks):
        if tok.kind == "raw":
            # Refused, not read (the module's docstring says why). Whatever follows may be
            # read out of step, which no longer matters: the file is refused.
            found.append(f"line {tok.line}: a raw string literal (R\"...\") is not allowed: "
                         "this check cannot read one exactly; write an ordinary string")
        elif tok.kind == "paste":
            found.append(f"line {tok.line}: token pasting (##) is not allowed: it builds names "
                         "this check cannot see")
        elif tok.kind == "digraph":
            found.append(f"line {tok.line}: the digraph %: is not allowed (it is another "
                         "spelling of #, which this check would not see)")
        elif tok.kind == "name" and tok.text in ASM_NAMES:
            found.append(f"line {tok.line}: inline assembly ({tok.text}) is not allowed")
        elif tok.kind == "name" and tok.text in SYSTEM_NAMES:
            # Any use, not only a call: `int (*run)(const char *) = system;` calls it too.
            # A variable of one's own with such a name is refused as well, so the message
            # says how to get past that.
            found.append(f"line {tok.line}: {tok.text} is not allowed (processes, network or "
                         "system calls; if it is a name of your own, rename it)")
        elif tok.kind == "name" and tok.text in PATH_CALLS and _next_is(toks, i, "("):
            found += [f"line {s.line}: {tok.text}({s.text}) reaches outside the exercise"
                      for s in _call_strings(toks, i + 1) if _outside(_literal(s.text))]
        elif cpp and tok.kind == "name" and tok.text in STREAM_TYPES:
            found += [f"line {s.line}: {tok.text} {s.text} reaches outside the exercise"
                      for s in _stream_strings(toks, i) if _outside(_literal(s.text))]
    return _sorted(found)


def _include_hazards(include: re.Match, headers: Collection[str],
                     local_files: Collection[str], cpp: bool = False) -> list[str]:
    keyword, rest = include.group(1), include.group(2).strip()
    if keyword != "include":
        return [f"#{keyword} is not allowed"]
    name = _INCLUDE_NAME.match(rest)
    if not name:
        return [f"#include {rest} is not allowed: name a <header> or a \"file\" of the "
                "exercise directly"]
    system, local = name.group(1), name.group(2)
    if system is not None:
        return [] if system in headers else [
            f"#include <{system}> is not allowed (allowed: the {'C++' if cpp else 'C'} "
            "standard headers and the course's [safety] allow_headers)"]
    if local in local_files:
        return []
    return [f'#include "{local}" is not allowed: only a file of the exercise, by its plain name']


def find_violations(source: str, constraints: Mapping[str, list],
                    language: str = "c") -> list[str]:
    """Rule api for C and C++: one message per violation, e.g. "line 12: uses qsort"; empty
    when the code keeps `constraints` (schema.CConstraints)."""
    if language == "sql":
        from tutor.testkit_sql import violations
        return violations(source, constraints)
    if language == "java":
        from tutor.validation import javasource
        return javasource.violations(source, constraints)
    unknown = set(constraints) - {"forbidden_calls", "required_definitions"}
    if unknown:
        return [f"unknown constraint key(s) for C: {', '.join(sorted(unknown))}"]
    forbidden = set(constraints.get("forbidden_calls", []))
    toks = tokens(source, language)
    found = [f"line {t.line}: uses {t.text}" for t in toks
             if t.kind == "name" and t.text in forbidden]
    defined = defines(toks, language)
    found += [f"does not define {name}" for name in constraints.get("required_definitions", [])
              if name not in defined]
    return found


def defines(toks: list[Token] | str, language: str = "c") -> set[str]:
    """The functions `toks` (or a source) defines: a name, its parenthesised parameters, then
    a body `{` (a declaration ends with `;` instead). In C++ (`language="cpp"`) also a
    member function, by its own name (`add` for `void Trip::add(int km) {`), wherever it is
    defined: see _defines_cpp."""
    if language == "java" and isinstance(toks, str):
        from tutor.validation import javasource
        return javasource.defines(toks)
    if isinstance(toks, str):
        toks = tokens(toks, language)
    if language == "cpp":
        return _defines_cpp(toks)
    names = set()
    depth = 0  # of braces: a function is defined at file level only
    for i, tok in enumerate(toks):
        if tok.text == "{":
            depth += 1
        elif tok.text == "}":
            depth = max(0, depth - 1)
        elif depth == 0 and tok.kind == "name" and _next_is(toks, i, "("):
            close = _closing(toks, i + 1)
            if close is not None and close + 1 < len(toks) and toks[close + 1].text == "{":
                names.add(tok.text)
    return names


def _defines_cpp(toks: list[Token]) -> set[str]:
    """`defines` for C++. A function may be defined inside a class or a namespace, so the
    depth of braces says nothing; instead a name counts when "(" follows it, it is not a
    keyword such as `if`, and after the matching ")" comes a body, with only this between:
    `const`, `noexcept`, `override` and the like; a trailing return type (`-> int`); a
    constructor's initialiser list (`: name_(name), climb_(climb)`)."""
    names = set()
    skip_to = 0  # past an initialiser list, whose members also look like "name ( ... ) {"
    for i, tok in enumerate(toks):
        if (i < skip_to or tok.kind != "name" or tok.text in _NOT_FUNCTIONS
                or not _next_is(toks, i, "(")):
            continue
        close = _closing(toks, i + 1)
        if close is None:
            continue
        j = close + 1
        while j < len(toks) and toks[j].text in _AFTER_PARAMETERS:
            j += 1
        if _next_is(toks, j, ">") and toks[j].text == "-":
            # A trailing return type: up to the body, or to the ";" of a declaration.
            while j < len(toks) and toks[j].text not in ("{", ";"):
                j += 1
        elif j < len(toks) and toks[j].text == ":" and not _next_is(toks, j, ":"):
            j = _after_initialisers(toks, j + 1)
        if j < len(toks) and toks[j].text == "{":
            names.add(tok.text)
            skip_to = j
    return names


def _after_initialisers(toks: list[Token], start: int) -> int:
    """The index after a constructor's initialiser list that begins at `start`: each
    initialiser is a name (perhaps qualified) and a group in ( ) or { }, and a comma leads
    to the next. What follows the last group is the constructor's body."""
    j = start
    while j < len(toks):
        while j < len(toks) and toks[j].text not in ("(", "{", ";"):
            j += 1
        if j >= len(toks) or toks[j].text == ";":
            return j
        close = _closing(toks, j)
        if close is None:
            return len(toks)
        j = close + 1
        if j < len(toks) and toks[j].text == ",":
            j += 1
            continue
        return j
    return j


def _next_is(toks: list[Token], i: int, text: str) -> bool:
    return i + 1 < len(toks) and toks[i + 1].text == text


def _closing(toks: list[Token], open_at: int) -> int | None:
    """Index of the ")" matching the "(" at `open_at`; for a "{" there, of its "}"."""
    opening = toks[open_at].text if open_at < len(toks) else "("
    opening, closing = ("{", "}") if opening == "{" else ("(", ")")
    depth = 0
    for j in range(open_at, len(toks)):
        # By kind too: a string or character literal that is just "(" is no bracket.
        if toks[j].kind != "other":
            continue
        if toks[j].text == opening:
            depth += 1
        elif toks[j].text == closing:
            depth -= 1
            if depth == 0:
                return j
    return None


def _call_strings(toks: list[Token], open_at: int) -> Iterable[Token]:
    """The string literals among a call's arguments."""
    close = _closing(toks, open_at)
    end = close if close is not None else len(toks)
    return [t for t in toks[open_at:end] if t.kind == "string"]


def _stream_strings(toks: list[Token], at: int) -> Iterable[Token]:
    """The string literals a file stream named at `at` is made from: in the group that
    follows the type, or the variable's name after it (`std::ifstream in("data.txt")`,
    `std::ofstream out{"log.txt"}`, `std::ifstream("data.txt")`). A parameter or a member
    of that type has no such group and gives none."""
    j = at + 1
    if j < len(toks) and toks[j].kind == "name":
        j += 1
    if j >= len(toks) or toks[j].text not in ("(", "{") or toks[j].kind != "other":
        return []
    close = _closing(toks, j)
    return [t for t in toks[j:close if close is not None else len(toks)] if t.kind == "string"]


def _literal(text: str) -> str:
    return text[1:-1]


def _outside(path: str) -> bool:
    return path.startswith(("/", "~", "\\")) or ".." in path.replace("\\", "/").split("/")


def _sorted(found: list[str]) -> list[str]:
    return sorted(set(found), key=lambda m: (int(m.split(":")[0].split()[1]), m))
