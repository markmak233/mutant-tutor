"""Validation rule 4: the reference (copied in as student.cpp) agrees with oracle.py on random
inputs. Validator-only; never shown to the student.
"""

from hypothesis import given, settings
from hypothesis import strategies as st

from tutor.testkit_c import build

from oracle import expected

program = build("student.cpp")

# Few names, so that a station comes up again; few distinct readings, so that means with a
# decimal of 5 (2.5, 0.25) come up; and now and then a word that is no reading.
names = st.sampled_from(["ridge", "lake", "summit", "creek", "Alder"])
rain = st.integers(0, 4).map(str) | st.integers(0, 100_000).map(str)
words = st.one_of(rain, rain, rain, rain, st.sampled_from(["-1", "wet", "-20"]))


@settings(max_examples=100, deadline=None, derandomize=True)
@given(pairs=st.lists(st.tuples(names, words), max_size=30),
       separator=st.sampled_from([" ", "\n", " \n "]), cut=st.booleans())
def test_matches_oracle(pairs, separator, cut):
    """cut: the last reading is left out, so a name with nothing after it is tried too."""
    tokens = [word for pair in pairs for word in pair]
    if cut and tokens:
        tokens.pop()
    text = separator.join(tokens) + "\n"
    run = program.run(stdin=text, check=False)
    assert (run.returncode, run.stdout, run.stderr) == expected(text)
