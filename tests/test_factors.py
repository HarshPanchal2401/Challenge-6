"""Every factor carries a range, a unit, a source and an uncertainty note."""

import pytest

from clearair.impact import factors
from clearair.impact.factors import Factor


def test_all_factors_are_documented() -> None:
    found = [v for v in vars(factors).values() if isinstance(v, Factor)]
    assert found
    for f in found:
        assert f.low <= f.value <= f.high
        assert f.unit and len(f.source) > 20 and len(f.note) > 20


def test_factor_value_must_sit_inside_its_range() -> None:
    with pytest.raises(ValueError, match="outside its range"):
        Factor(value=2, low=0, high=1, unit="x", source="s", note="n")
