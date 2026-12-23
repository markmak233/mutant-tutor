"""Read-only SQLite exercises. This module also runs in the minimal course image.

Only the kit builds tables, using checked identifiers, fixed types and bound values.
Every example gets a fresh in-memory database. The authorizer, SQLite limits and
query budget supplement the outer container and its timeout.
"""

import json
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

# Evaluate all cases at collection. Invalid SQL is a broken candidate, never a
# successful mutant kill. Ordinary answer differences fail individual assertions.
BRIDGE = '''"""Compare the student's query with each independent example."""
import pytest

from tutor.testkit_sql import results


@pytest.mark.parametrize("actual,expected", results())
def test_query(actual, expected):
    assert actual == expected
'''

_NAME = re.compile(r"[a-zA-Z_][a-zA-Z_0-9]*")
_TYPES = {"INTEGER", "TEXT", "REAL"}
# Scan whole tokens outside comments and literals. This provides early feedback,
# while SQLite itself enforces the statement count and the allowed operations.
_TOKEN = re.compile(r"""--[^\n]*|/\*.*?\*/|'(?:''|[^'])*'|"(?:""|[^"])*"|"""
                    r"""`(?:``|[^`])*`|\[[^\]]*\]|[\w$]+|\S""", re.S)
_BLOCKED = set("ATTACH DETACH PRAGMA INSERT UPDATE DELETE DROP ALTER CREATE "
               "VACUUM REINDEX ANALYZE LOAD_EXTENSION READFILE WRITEFILE".split())


def _words(source):
    """Exclude quoted text from keyword checks, retaining statement boundaries."""
    return [m[0].upper() for m in _TOKEN.finditer(source)
            if not m[0].startswith(("--", "/*", "'", '"', "`", "["))]


def hazards(source):
    """A SELECT or WITH query with at most one trailing semicolon."""
    tokens = _words(source)
    if not tokens or tokens[0] not in {"SELECT", "WITH"} or "SELECT" not in tokens:
        return ["expected one read-only SQLite SELECT or WITH query"]
    if ";" in tokens[:-1]:
        return ["only one SQL statement is allowed"]
    return [f"{word} is not allowed" for word in sorted(_BLOCKED.intersection(tokens))]


def violations(source, constraints):
    """Per-exercise teaching constraints, independent of the execution policy."""
    used = set(_words(source))
    return ([f"missing {k}" for k in constraints.get("required_keywords", [])
             if k.upper() not in used]
            + [f"forbidden {k}" for k in constraints.get("forbidden_keywords", [])
               if k.upper() in used])


def _names(names):
    # Restrict identifiers before interpolating them into the kit's own DDL.
    if not names or any(not isinstance(n, str) or not _NAME.fullmatch(n)
                        or n.lower().startswith("sqlite_") for n in names):
        raise ValueError("use nonempty lists of plain SQL identifiers")
    if len(set(n.lower() for n in names)) != len(names):
        raise ValueError("SQL identifiers must be distinct")


def _rows(rows, width):
    if not isinstance(rows, (list, tuple)) or len(rows) > 1000:
        raise ValueError("give at most 1000 rows per table or result")
    for row in rows:
        if not isinstance(row, (tuple, list)) or len(row) != width:
            raise ValueError(f"expected a row with {width} values")
        if any(type(v) not in (int, str, float, type(None)) for v in row):
            raise ValueError("SQLite cells must be numbers, strings or null")


def _check_input(tables, rows):
    if not isinstance(rows, dict) or set(rows) != set(tables):
        raise ValueError("provide every table by name, including empty tables")
    for name, values in rows.items():
        _rows(values, len(tables[name]))


def check_files(database, cases):
    """Validate the JSON contract without executing any SQL on the host."""
    if not isinstance(database, dict) or set(database) != {"tables", "columns", "ordered"}:
        raise ValueError("tables.json needs tables, columns and ordered")
    tables = database["tables"]
    if (not isinstance(tables, dict) or not isinstance(database["columns"], list)
            or type(database["ordered"]) is not bool):
        raise ValueError("expected a table map, an output column list and an order flag")
    _names(tables)
    _names(database["columns"])
    for fields in tables.values():
        if not isinstance(fields, list) or any(
                not isinstance(f, (list, tuple)) or len(f) != 2
                or not isinstance(f[1], str) or f[1] not in _TYPES for f in fields):
            raise ValueError("each column needs a name and INTEGER, REAL or TEXT")
        _names([f[0] for f in fields])
    if not isinstance(cases, list) or not cases:
        raise ValueError("give at least one SQL test case")
    for case in cases:
        if not isinstance(case, dict) or set(case) != {"rows", "expected"}:
            raise ValueError("each case needs rows and expected")
        _check_input(tables, case["rows"])
        _rows(case["expected"], len(database["columns"]))


def _execute(database, rows):
    """Run exactly one statement with access only to the supplied data."""
    if not Path("/.dockerenv").exists() or Path.cwd() != Path("/work"):
        raise RuntimeError("SQL exercises require the course container. Run tutor test.")
    source = Path("student.sql").read_text(encoding="utf-8")
    if problems := hazards(source):
        raise ValueError(problems[0])
    tables = database["tables"]
    _check_input(tables, rows)
    with closing(sqlite3.connect(":memory:")) as db:
        # Bound allocations and keep even SQLite's temporary data in memory.
        db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)
        db.setlimit(sqlite3.SQLITE_LIMIT_SQL_LENGTH, 100_000)
        db.setlimit(sqlite3.SQLITE_LIMIT_ATTACHED, 0)
        db.execute("PRAGMA temp_store=MEMORY")
        for name, fields in tables.items():
            cols = ", ".join(f'"{col}" {kind}' for col, kind in fields)
            db.execute(f'CREATE TABLE "{name}" ({cols})')
            marks = ", ".join("?" for _ in fields)
            db.executemany(f'INSERT INTO "{name}" VALUES ({marks})', rows[name])
        db.execute("PRAGMA query_only=ON")

        def authorize(action, subject, detail, schema, trigger):
            # Reads of metadata, extension loading and all mutations are denied.
            if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE):
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_READ and subject in tables:
                return sqlite3.SQLITE_OK
            if action == sqlite3.SQLITE_FUNCTION and (detail or "").lower() not in {
                    "load_extension", "readfile", "writefile", "random", "randomblob"}:
                return sqlite3.SQLITE_OK
            return sqlite3.SQLITE_DENY

        db.set_authorizer(authorize)
        # Stop runaway joins and recursive CTEs independently of elapsed time.
        steps = iter(range(2000))
        db.set_progress_handler(lambda: next(steps, None) is None, 1000)
        cursor = db.execute(source)
        result = cursor.fetchmany(1001)
        if len(result) > 1000:
            raise ValueError("query exceeded the 1000 row result limit")
        return [c[0] for c in cursor.description], result


def query(rows):
    """Oracle API. Return a list of tuples, preserving SQLite's order and NULLs."""
    database = json.loads(Path("tables.json").read_text(encoding="utf-8"))
    check_files(database, [{"rows": rows, "expected": []}])
    columns, result = _execute(database, rows)
    assert columns == database["columns"], "wrong output column names or order"
    return result


def results():
    """Pair observed and expected results. Unordered answers still count duplicates."""
    database = json.loads(Path("tables.json").read_text(encoding="utf-8"))
    cases = json.loads(Path("cases.json").read_text(encoding="utf-8"))
    check_files(database, cases)
    compare = list if database["ordered"] else Counter
    pairs = []
    for case in cases:
        columns, actual = _execute(database, case["rows"])
        expected = [tuple(row) for row in case["expected"]]
        pairs.append(((columns, compare(actual)), (database["columns"], compare(expected))))
    return pairs
