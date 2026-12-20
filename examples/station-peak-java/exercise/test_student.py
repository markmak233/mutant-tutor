"""Run the exercise's JUnit checks inside the course image."""
import pytest

from tutor.testkit_java import junit

results = junit()


@pytest.mark.parametrize("method", sorted(results))
def test_java(method):
    assert not results[method], results[method]
