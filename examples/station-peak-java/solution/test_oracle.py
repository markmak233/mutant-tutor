"""Compare the given driver with the prefix specification on varied readings."""

from hypothesis import given, settings
from hypothesis import strategies as st

from tutor.testkit_java import build

from oracle import peaks

program = build()


# Each example launches a JVM. The outer runner owns the timeout.
@settings(max_examples=12, deadline=None)
@given(st.lists(st.integers(-1000, 1000), min_size=1, max_size=20))
def test_prefixes(values):
    text = " ".join(map(str, values))
    assert program.run(stdin=text).lines() == peaks(values)
