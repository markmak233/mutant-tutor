"""Compare the student's query with each independent example."""
import pytest

from tutor.testkit_sql import results


@pytest.mark.parametrize("actual,expected", results())
def test_query(actual, expected):
    assert actual == expected
