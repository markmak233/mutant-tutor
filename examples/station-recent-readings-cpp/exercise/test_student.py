"""Tests for RecentReadings. student.cpp and the given driver.cpp are compiled once, below;
each test runs the driver on a capacity and a list of commands, and reads the lines it prints.
"""

from tutor.testkit_c import build

program = build("student.cpp", "driver.cpp")


def answers(capacity: int, commands: str, leaks: bool = False) -> list[str]:
    """What `size`, `at N` and `average` print, one line each, for the commands in order."""
    return program.run(stdin=f"{capacity}\n{commands}\n", leaks=leaks).lines()


def test_example_from_question():
    assert answers(3, "add 4 add 9 add 2 add 7 size at 0 at 2 average at 3") == [
        "3", "9", "7", "6.00", "out of range"]


def test_an_empty_object():
    assert answers(4, "size average at 0") == ["0", "0.00", "out of range"]


def test_readings_are_kept_oldest_first_until_full():
    assert answers(5, "add 8 add -3 add 5 size at 0 at 1 at 2") == ["3", "8", "-3", "5"]


def test_a_position_with_no_reading_is_out_of_range():
    # Below the capacity, yet no reading is kept there; and a negative one.
    assert answers(5, "add 8 add 3 at 2 at 4 at -1 at 5") == ["out of range"] * 4


def test_the_average_has_decimals():
    assert answers(4, "add 1 add 2 average add 2 average") == ["1.50", "1.67"]


def test_the_oldest_is_dropped_each_time_once_full():
    commands = " ".join(f"add {n}" for n in range(1, 11)) + " size at 0 at 1 at 2 average"
    assert answers(3, commands) == ["3", "8", "9", "10", "9.00"]


def test_a_capacity_of_one_keeps_the_newest():
    assert answers(1, "add 6 add 7 size at 0 at 1", leaks=True) == ["1", "7", "out of range"]


def test_many_readings():
    readings = [(i * 37) % 101 - 50 for i in range(300)]
    kept = readings[-40:]
    commands = " ".join(f"add {r}" for r in readings) + " size at 0 at 39 average"
    assert answers(40, commands) == ["40", str(kept[0]), str(kept[39]),
                                     f"{sum(kept) / 40:.2f}"]
