"""RC-153 (REQ-SAFE-076, HAZ-007; PRB-036 F4): a lesion seen at both visits is the same lesion when it overlaps —
by at least half of the smaller one — and its change is classified by volume; several lesions that merged are one
"confluent" group, one lesion that split is a "split" group. The labels stay CANDIDATES (CAPA-013).

Before the fix lesions were paired one-to-one by IoU >= 0.3. A lesion that grew x4 in place has IoU 0.25: it was
reported as one NEW lesion plus one RESOLVED lesion — a false "new lesion" (activity, dissemination in time) — and two
lesions that merged gave one match and one false "resolved".
"""
import numpy as np
import pytest

from app.services.longitudinal_candidate_safety import current_rule_parameters, load_false_candidate_evidence
from app.services.longitudinal_tracking_service import compare_timepoints

SHAPE = (30, 30, 30)
SP = (1.0, 1.0, 1.0)


def _mask(*boxes):
    m = np.zeros(SHAPE, np.uint8)
    for z0, z1, y0, y1, x0, x1 in boxes:
        m[z0:z1, y0:y1, x0:x1] = 1
    return m


def _statuses(result):
    return sorted(c["status"] for c in result["changes"])


@pytest.mark.unit
def test_rc153_a_lesion_that_grows_four_times_in_place_is_enlarged_not_new_plus_resolved():
    tp1 = _mask((5, 8, 5, 8, 5, 8))                          # 27 voxels
    tp2 = _mask((5, 8, 5, 8, 5, 17))                         # 108 voxels, contains tp1 (IoU 0.25)
    r = compare_timepoints(tp1, tp2, SP)
    assert _statuses(r) == ["enlarged"]
    (c,) = r["changes"]
    assert c["iou"] == 0.25 and c["overlap_fraction_of_smaller"] == 1.0
    assert c["change_percent"] == 300.0 and not c["confluent"] and not c["split"]
    assert r["match_rule"] == {"min_overlap_fraction_of_smaller": 0.5}


@pytest.mark.unit
def test_rc153_two_lesions_that_merged_are_one_confluent_group():
    tp1 = _mask((5, 8, 5, 8, 5, 8), (5, 8, 5, 8, 10, 13))    # 27 + 27
    tp2 = _mask((5, 8, 5, 8, 5, 13))                         # one region of 72 covering both
    r = compare_timepoints(tp1, tp2, SP)
    assert _statuses(r) == ["enlarged"]                      # 54 -> 72 mm3, no false "resolved"
    (c,) = r["changes"]
    assert c["confluent"] is True and c["lesions_tp1"] == 2 and c["lesions_tp2"] == 1
    assert r["confluent_count"] == 1 and r["split_count"] == 0


@pytest.mark.unit
def test_rc153_a_lesion_that_split_is_one_split_group_not_new_lesions():
    tp1 = _mask((5, 8, 5, 8, 5, 13))
    tp2 = _mask((5, 8, 5, 8, 5, 8), (5, 8, 5, 8, 10, 13))
    r = compare_timepoints(tp1, tp2, SP)
    assert _statuses(r) == ["shrunk"]                        # 72 -> 54 mm3, no false "new"
    (c,) = r["changes"]
    assert c["split"] is True and c["lesions_tp2"] == 2 and r["split_count"] == 1


@pytest.mark.unit
def test_rc153_a_remote_lesion_is_still_new_and_a_vanished_one_resolved():
    tp1 = _mask((5, 8, 5, 8, 5, 8), (20, 23, 20, 23, 20, 23))
    tp2 = _mask((5, 8, 5, 8, 5, 8), (20, 24, 5, 9, 20, 24))
    r = compare_timepoints(tp1, tp2, SP)
    assert _statuses(r) == ["new", "resolved", "stable"]
    new = next(c for c in r["changes"] if c["status"] == "new")
    assert new["clinically_significant"] is True


@pytest.mark.unit
def test_rc153_a_small_touch_does_not_make_two_lesions_the_same():
    tp1 = _mask((5, 8, 5, 8, 5, 8))                          # 27 voxels
    tp2 = _mask((7, 10, 7, 10, 7, 10))                       # 27 voxels, 1 voxel in common (< 0.5 x 27)
    assert _statuses(compare_timepoints(tp1, tp2, SP)) == ["new", "resolved"]


@pytest.mark.unit
def test_rc153_the_rule_in_force_is_published_and_the_rate_measured_on_the_old_rule_is_withheld():
    params = current_rule_parameters()
    assert params["match_min_overlap_fraction_of_smaller"] == 0.5
    assert "match_iou_threshold" not in params
    assert load_false_candidate_evidence() is None           # RC-061 asset measured on IoU >= 0.3
