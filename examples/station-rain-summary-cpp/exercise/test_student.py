"""Tests for the rain program. student.cpp is compiled once, below; each test runs the
program on one input and compares what it prints.
"""

from tutor.testkit_c import build

program = build("student.cpp")


def run(text: str) -> list[str]:
    """The lines the program prints for the input `text` (it must exit with status 0)."""
    return program.run(stdin=text).lines()


def test_example_from_question():
    assert run("ridge 12\nlake 0\nridge 7 lake 5\nridge 6\n") == ["lake 5 2.5", "ridge 12 8.3"]


def test_stations_are_printed_by_name_not_by_first_appearance():
    assert run("summit 3\ncreek 4\nlake 1\n") == ["creek 4 4.0", "lake 1 1.0", "summit 3 3.0"]


def test_a_dry_station_and_one_reading():
    assert run("lake 0 lake 0\nridge 9\n") == ["lake 0 0.0", "ridge 9 9.0"]


def test_empty_input_prints_nothing():
    assert run("") == []


def test_many_readings_of_a_few_stations():
    names = ["delta", "alpha", "charlie", "bravo"]
    readings = [(names[i % 4], (i * 37) % 101) for i in range(400)]
    expected = []
    for name in sorted(names):
        values = [mm for station, mm in readings if station == name]
        expected.append(f"{name} {max(values)} {sum(values) / len(values):.1f}")
    assert run("".join(f"{name} {mm}\n" for name, mm in readings)) == expected


def test_invalid_input_prints_the_message_and_exits_1():
    for text in ["ridge\n", "ridge 4\nlake -1\n", "ridge 4\nlake wet\n", "ridge 4 lake"]:
        result = program.run(stdin=text, check=False)
        assert (result.returncode, result.stdout, result.stderr) == (1, "", "invalid input\n"), \
            repr(text)
