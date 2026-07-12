"""Unit tests for the fix-verification version comparison."""
import pytest

from app.application.use_cases.verification import version_ge


@pytest.mark.parametrize(
    "installed,required,expected",
    [
        ("1.2.3", "1.2.0", True),
        ("1.2.3", "1.2.3", True),
        ("^1.2.3", "1.2.3", True),   # caret prefix stripped
        ("~1.4.0", "1.3.9", True),   # tilde prefix stripped
        (">=2.0.0", "2.0.0", True),
        ("v1.5", "1.4", True),       # leading v stripped
        ("1.0.0", "2.0.0", False),
        ("1.2", "1.2.0", True),      # zero-padding on the short side
        ("1.2.0", "1.2", True),
        ("abc", "1.0.0", False),     # no numeric component -> False
        ("1.0.0", "", False),        # empty required -> False
    ],
)
def test_version_ge(installed, required, expected):
    assert version_ge(installed, required) is expected
