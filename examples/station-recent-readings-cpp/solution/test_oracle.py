"""Validation rule 4: the reference (copied in as student.cpp, with driver.cpp) agrees with
oracle.py on random commands. Validator-only; never shown to the student.
"""

from hypothesis import given, settings
from hypothesis import strategies as st

from tutor.testkit_c import build

from oracle import expected

program = build("student.cpp", "driver.cpp")

# Readings of one sign, so that no average rounds to a negative zero ("-0.00"), which the
# question does not speak of. Positions around the capacity, on both sides.
commands = st.one_of(
    st.tuples(st.just("add"), st.integers(0, 3) | st.integers(0, 100_000)),
    st.tuples(st.just("add"), st.integers(0, 3)),
    st.tuples(st.just("at"), st.integers(-1, 6)),
    st.tuples(st.sampled_from(["size", "average"]), st.just(0)),
)


@settings(max_examples=100, deadline=None, derandomize=True)
@given(capacity=st.integers(1, 5), commands=st.lists(commands, max_size=30))
def test_matches_oracle(capacity, commands):
    words = [command if command in ("size", "average") else f"{command} {number}"
             for command, number in commands]
    text = f"{capacity}\n{' '.join(words)}\n"
    assert program.run(stdin=text).lines() == expected(capacity, commands)
