"""Check shuffled station ids, repeated observations and missing values."""

from hypothesis import given, settings
from hypothesis import strategies as st

from tutor.testkit_sql import query

from oracle import totals


@settings(max_examples=40, deadline=None)
@given(st.lists(st.integers(1, 50), unique=True, max_size=8), st.data())
def test_random_stations(ids, data):
    # Only generate valid foreign keys. An empty station list implies no readings.
    values = st.one_of(st.none(), st.integers(0, 100))
    readings = data.draw(st.lists(st.tuples(st.sampled_from(ids), values),
                                  max_size=25)) if ids else []
    rows = {"stations": [(i,) for i in ids], "readings": readings}
    assert query(rows) == totals(rows)
