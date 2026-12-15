"""RC-154 (REQ-SAFE-075, HAZ-001; PRB-036 F5): two masks on different voxel grids are never given agreement figures.

Before the fix such a pair came back with dice 0.0, volumes 0 and difference 0 % next to an `error` field the screen
did not read: the comparison screen showed "Dice 0.000, volume difference 0.0 %" for two masks that were never
compared. Now the pair has null figures and its reason, and a request where no pair can be compared is refused (422).
"""
import numpy as np
import pytest

from tests.unit.prb036_helpers import (  # noqa: F401  (prb036_client is a fixture)
    FakeRegionSeg, SourceStorage, lesion_mask, prb036_client,
)


def _seg():
    other_grid = np.zeros((12, 20, 20), np.uint8)
    other_grid[2:4, 2:5, 2:5] = 1
    return FakeRegionSeg({"a": lesion_mask(), "b": lesion_mask(), "c": other_grid})


def _spec(*ids):
    return {"masks": [{"type": "segmentation", "id": i, "label": i} for i in ids]}


@pytest.mark.unit
def test_rc154_two_masks_on_different_grids_are_refused_with_the_reason(prb036_client):
    r = prb036_client(_seg(), SourceStorage()).post("/api/v1/segmentation/compare", json=_spec("a", "c"))
    assert r.status_code == 422, r.text[:300]
    message = r.json()["error"]["message"]
    assert "different voxel grids" in message and "Choose masks of the same image" in message


@pytest.mark.unit
def test_rc154_in_a_mixed_set_only_the_comparable_pair_has_figures(prb036_client):
    r = prb036_client(_seg(), SourceStorage()).post("/api/v1/segmentation/compare", json=_spec("a", "b", "c"))
    assert r.status_code == 200, r.text[:300]
    pairs = {(p["label_a"], p["label_b"]): p for p in r.json()["comparisons"]}
    assert pairs[("a", "b")]["comparable"] is True and pairs[("a", "b")]["dice"] == 1.0
    for key in (("a", "c"), ("b", "c")):
        p = pairs[key]
        assert p["comparable"] is False and "different voxel grids" in p["not_comparable_reason"]
        assert p["dice"] is None and p["hausdorff_mm"] is None and p["volume"] is None
        assert p["per_slice_dice"] == []
