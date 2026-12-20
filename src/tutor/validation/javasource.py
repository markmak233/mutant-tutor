"""Conservative source checks for introductory, default-package Java.

This recognises a subset for diagnostics. Only a fresh container isolates execution.
The same checks apply to tests, given files, candidates and held-out solutions.
"""

import re

# Single pass: comment markers in literals and quotes in comments are ordinary data.
# Preserve newlines so that positions remain useful to the repair model.
_SKIP = re.compile(r"""//[^\r\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'""", re.S)
_METHOD = re.compile(r"\b(\w+)\s*\([^(){};]*\)\s*(?:throws\s+[\w.,\s]+)?\s*\{")
_BLOCKED = frozenset("""
package native Runtime Process ProcessBuilder ProcessHandle Class ClassLoader Thread ThreadGroup
SystemTray SecurityManager File FileReader FileWriter FileInputStream FileOutputStream
RandomAccessFile Path Paths Files Socket ServerSocket URL URI HttpClient Executors Timer
getClass forName getDeclaredMethod getDeclaredField setAccessible getRuntime exec getenv
getProperty getProperties setProperty setSecurityManager exit halt load loadLibrary
setOut setErr parallelStream Unsafe
""".split())


def _code(source: str) -> str:
    return _SKIP.sub(lambda match: re.sub(r"[^\r\n]", " ", match[0]), source)


def defines(source: str) -> set[str]:
    """Method names, excluding control-flow blocks and comments."""
    return set(_METHOD.findall(_code(source))) - {"if", "for", "while", "switch", "catch"}


def hazards(source: str) -> list[str]:
    # Unicode escapes are processed before comments in Java. Text blocks have their
    # own quoting rules. Neither can be read safely by the simple lexer above.
    if re.search(r"\\u+[\da-fA-F]{4}", source) or '"""' in source:
        return ["Unicode escapes and Java text blocks are not supported"]
    code = _code(source)
    found = []
    for match in re.finditer(r"[\w$]+", code):
        word = match[0]
        if word in _BLOCKED or not word.isascii() or "$" in word:
            line = code.count("\n", 0, match.start()) + 1
            found.append(f"line {line}: {word} is not allowed")
    # Hard-coded package roots also cover fully qualified references without imports.
    compact = re.sub(r"\s*\.\s*", ".", code)
    for m in re.finditer(r"\b(?:import\s+(?:static\s+)?|(?=(?:java|javax|sun|jdk|org)\.))"
                         r"([\w.*]+)", compact):
        if not m[1].startswith(("java.util.", "java.math.", "java.lang.",
                                "org.junit.jupiter.api.")) or m[1].startswith(
                ("java.lang.reflect.", "java.lang.invoke.", "java.util.concurrent.")):
            found.append(f"{m[1]} is outside the Java exercise API")
    return found


def violations(source: str, constraints: dict) -> list[str]:
    """Check named methods against actual code, excluding comments and literals."""
    code = _code(source)
    calls = set(re.findall(r"\b(\w+)\s*\(", code))
    required = set(constraints.get("required_definitions", []))
    return ([f"uses {name}" for name in constraints.get("forbidden_calls", []) if name in calls]
            + [f"does not define {name}" for name in sorted(required - defines(source))])
