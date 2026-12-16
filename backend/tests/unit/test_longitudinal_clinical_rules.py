"""MAGNIMS clinical candidate rules + mutual-best lesion matching (increment C).

Pins:
  * mutual-best matching is conservative + order-independent (it matches the
    highest-IoU reciprocal pair, not whatever a greedy pass reaches first);
  * the ≥3 mm-diameter new-lesion size gate (clinically_significant);
  * the MAGNIMS candidate signals: dit_candidate (≥1 significant new) and
    activity_candidate (≥1 new/enlarging — MAGNIMS 2021: "New and/or enlarging (active)
    T2 lesions are a reliable marker of active inflammatory disease"). CAPA-008 erratum:
    the threshold was ≥2, the Canadian treatment-change threshold, mis-attributed to
    MAGNIMS. These are CANDIDATES, never findings.
"""
import numpy as np

from app.services.longitudinal_tracking_service import (
    compare_timepoints, _match_components, _sphere_volume_mm3, NEW_LESION_MIN_DIAMETER_MM,
)

SPACING = (1.0, 1.0, 1.0)


def _comp(cid, coords):
    """A synthetic component dict for _match_components (id, voxel indices, voxel count)."""
    idx = np.array(coords, dtype=int)
    return {"id": cid, "mask_indices": idx, "voxel_count": int(len(idx))}


def test_two_lesions_overlapping_one_are_a_confluent_group_regardless_of_order():
    """PRB-036 F4 (RC-153) — this test's former expectation was the defect. Two TP1 lesions each covered at >= 50 %
    by one TP2 lesion: the mutual-best IoU rule matched L1 and reported L2 "resolved" (a lesion that merged into
    another one is not resolved). Now both form ONE confluent group with M, whatever the input order."""
    L1 = _comp(1, [(0, 0, x) for x in range(10)])          # 10 voxels
    L2 = _comp(2, [(0, 1, x) for x in range(10)])          # 10 voxels
    M = _comp(9, [(0, 0, x) for x in range(6)] +           # 6 shared with L1 (60 % of L1)
                 [(0, 1, x) for x in range(5)])            # 5 shared with L2 (50 % of L2)  (11 total)
    for order in ([L2, L1], [L1, L2]):
        groups, resolved, new = _match_components(order, [M], (1, 2, 10))
        assert len(groups) == 1
        assert {c["id"] for c in groups[0][0]} == {1, 2} and [c["id"] for c in groups[0][1]] == [9]
        assert groups[0][2] == 11                          # voxels in common
        assert resolved == [] and new == []


def _mask_with_blobs(shape, blobs):
    """blobs: list of (cz,cy,cx,radius). Returns a uint8 mask."""
    m = np.zeros(shape, np.uint8)
    zz, yy, xx = np.ogrid[:shape[0], :shape[1], :shape[2]]
    for cz, cy, cx, r in blobs:
        m[((zz - cz) ** 2 + (yy - cy) ** 2 + (xx - cx) ** 2) <= r * r] = 1
    return m


def test_new_lesion_size_gate_and_dit_candidate():
    shp = (32, 32, 32)
    tp1 = np.zeros(shp, np.uint8)
    big = _sphere_volume_mm3(NEW_LESION_MIN_DIAMETER_MM)   # ≈14.14 mm³ threshold
    # one clearly-suprathreshold new lesion (r=2 ≈ 33 voxels) far from the others
    tp2 = _mask_with_blobs(shp, [(8, 8, 8, 2)])
    res = compare_timepoints(tp1, tp2, voxel_spacing=SPACING)
    new_change = next(c for c in res["changes"] if c["status"] == "new")
    assert new_change["volume_tp2_mm3"] >= big
    assert new_change["clinically_significant"] is True
    assert res["new_clinically_significant_count"] == 1
    assert res["dit_candidate"] is True
    assert res["activity_candidate"] is True               # one new lesion is activity (MAGNIMS 2021)


def test_subthreshold_new_lesion_is_not_a_dit_candidate():
    shp = (32, 32, 32)
    tp1 = np.zeros(shp, np.uint8)
    # a tiny 4-voxel new lesion: above the 3 mm³ noise floor but below 3 mm diameter
    tp2 = np.zeros(shp, np.uint8)
    tp2[8, 8, 8:12] = 1                                    # 4 voxels ≈ 4 mm³ < 14.14
    res = compare_timepoints(tp1, tp2, voxel_spacing=SPACING)
    new_change = next(c for c in res["changes"] if c["status"] == "new")
    assert new_change["clinically_significant"] is False
    assert res["new_clinically_significant_count"] == 0
    assert res["dit_candidate"] is False


def test_region_stratification_assigns_new_lesion_to_its_zone():
    """A new lesion sitting entirely in the periventricular zone is classified PV and
    counted in the region stratification (MSMask/LST-AI priority IT>PV>JC else DWM)."""
    shp = (16, 16, 16)
    zone = np.zeros(shp, np.uint8)
    zone[:, :, :8] = 1     # left half = Periventricular (1)
    zone[:, :, 8:] = 2     # right half = Juxtacortical (2)
    tp1 = np.zeros(shp, np.uint8)
    tp2 = np.zeros(shp, np.uint8)
    tp2[7:10, 7:10, 2:5] = 1   # 27-voxel new lesion fully inside the PV (x<8) half

    res = compare_timepoints(tp1, tp2, SPACING, zone_mask=zone)
    new = next(c for c in res["changes"] if c["status"] == "new")
    assert new["region_id"] == 1 and new["region_name"] == "Periventricular"
    assert res["region_stratification"]["Periventricular"]["new"] == 1
    assert res["region_stratification"]["Juxtacortical"]["new"] == 0


def test_region_stratification_fails_closed_on_grid_mismatch():
    """A zone mask on a different grid must be IGNORED (no region assignment), never
    mis-applied — regions stay None and no stratification is produced."""
    shp = (16, 16, 16)
    tp1 = np.zeros(shp, np.uint8)
    tp2 = np.zeros(shp, np.uint8)
    tp2[7:10, 7:10, 7:10] = 1
    wrong_zone = np.ones((8, 8, 8), np.uint8)   # mismatched grid

    res = compare_timepoints(tp1, tp2, SPACING, zone_mask=wrong_zone)
    new = next(c for c in res["changes"] if c["status"] == "new")
    assert new["region_id"] is None and new["region_name"] is None
    assert res["region_stratification"] is None


def test_activity_candidate_counts_two_new_lesions():
    shp = (48, 48, 48)
    tp1 = np.zeros(shp, np.uint8)
    tp2 = _mask_with_blobs(shp, [(10, 10, 10, 2), (30, 30, 30, 2)])
    res = compare_timepoints(tp1, tp2, voxel_spacing=SPACING)
    assert res["new_clinically_significant_count"] == 2
    assert res["activity_candidate"] is True
    assert res["dit_candidate"] is True


def test_rc035_a_single_enlarging_lesion_is_an_activity_candidate():
    """With the former ">=2" rule a single enlarging lesion raised no signal at all."""
    shp = (48, 48, 48)
    tp1 = _mask_with_blobs(shp, [(24, 24, 24, 4)])
    tp2 = _mask_with_blobs(shp, [(24, 24, 24, 5)])          # same lesion (IoU ~0.5), ~2x volume
    res = compare_timepoints(tp1, tp2, voxel_spacing=SPACING)
    assert res["status_counts"]["enlarged"] == 1, res["status_counts"]
    assert res["new_clinically_significant_count"] == 0
    assert res["activity_candidate"] is True
    assert res["dit_candidate"] is False
