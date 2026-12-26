"""PRB-040 / RC-169 (REQ-SAFE-087, HAZ-008) — dissemination in space counts only the lesions a radiologist judged
typical of multiple sclerosis, one by one.

The McDonald 2024 criteria count TYPICAL lesions. Until this rule, one confirmation of the whole segmentation made the
app count every lesion marked, also in a segmentation confirmed without looking. Now:
- the DIS state lists the lesions that can count (`regions.dis_lesions`): one region among periventricular,
  juxtacortical and infratentorial, not a small component, at least 3 mm in largest extent (RC-133);
- the confirmation carries the radiologist's judgement: in every region with such lesions, at least one marked as
  typical, or the region declared without any — never both, never neither (409, naming the regions);
- the rule reads the typical lesions only; what is not counted is stated, never lost;
- a confirmation recorded before this rule, or for other lesions, makes no DIS evaluable, and a stored result of
  another judgement is never served;
- while DIS is not evaluated, the AI assistant receives no region of any lesion (RC-141).

Real routes and the real SegmentationService with the datastore stubbed (PRB-002: nothing reaches a store or a cloud
service). Negative controls: scripts/safety/prb040_negative_controls.py.
"""
import numpy as np
import pytest

from app.models.schemas import ClinicianReview, ClinicianReviewEvent, LabelInfo
from app.services import dis_review_gate as gate
from tests.unit.test_prb003_dis_requires_confirmed_segmentation import (  # noqa: F401  (fixture)
    CONCLUSION_KEYS, D, FILE, H, W, _assert_not_evaluated, _classification, _clinician_review, _dis, _drawn, _seed,
    _service, _sha, client_for,
)

SPACING = (3.0, 1.0, 1.0)            # that of `_Storage`: voxels of 3 mm³

# First voxels, computed by hand from `_lesions_mask` (raster order: z, then y, then x).
PV_BIG, PV_SMALL, JC, IT = [2, 2, 2], [6, 2, 2], [6, 12, 12], [8, 5, 16]
JC_UNDER_3MM, DWM = [2, 12, 12], [4, 17, 2]


def _lesions_mask():
    """Two periventricular lesions, one juxtacortical, one infratentorial that can count; one juxtacortical lesion of
    1 mm (above the 3-mm³ floor, under the 3-mm extent) and one in the deep white matter, which cannot."""
    m = np.zeros((D, H, W), dtype=np.uint8)
    m[2:4, 2:5, 2:5] = 1          # periventricular, 18 voxels
    m[6, 2, 2:7] = 1              # periventricular, 5 voxels, 4 mm long
    m[6:8, 12:15, 12:15] = 2      # juxtacortical, 18 voxels
    m[2, 12, 12:14] = 2           # juxtacortical, 2 voxels, 1 mm long: does not count
    m[8, 5:9, 16] = 3             # infratentorial, 4 voxels, 3 mm long
    m[4, 17, 2:8] = 4             # deep white matter: no region of the rule
    return m


def _classified(mask=None, spacing=SPACING, with_spacing=True, **meta):
    """A stored segmentation with the record classify-regions writes for it (from the atlas, not the geometric
    fallback, whose own rule is RC-090)."""
    mask = _lesions_mask() if mask is None else mask
    svc = _service()
    entry = _seed(svc, mask=mask, **meta)
    record = {"method": "msmask", **gate.classification_record(mask, spacing)}
    if not with_spacing:
        del record["voxel_spacing_mm"]                 # a classification recorded before PRB-040
    entry["metadata"].analysis_data = {"classification": record}
    return svc, entry


def _body(client, entry, typical=None, without=None, **extra):
    body = {"mask_sha256": _sha(entry["masks_3d"]), "drawn_labels_sha256": _drawn(client),
            "displayed_image_file_id": FILE}
    if typical is not None:
        body["typical_lesions"] = typical
    if without is not None:
        body["regions_without_typical_lesion"] = without
    return {**body, **extra}


def _confirm(client, entry, typical=None, without=None, **extra):
    return client.post("/api/v1/segmentation/seg-1/review/confirm",
                       json=_body(client, entry, typical, without, **extra))


def _refused(response, entry, *words):
    """Refused, in words that name the problem, and nothing recorded."""
    assert response.status_code == 409, response.text[:300]
    message = response.json()["error"]["message"]
    for word in words:
        assert word in message, message
    assert entry["metadata"].clinician_review is None and entry["metadata"].clinician_review_history == []
    return message


def _count(body, region, key="qualifying_lesion_count"):
    return body["region_details"][region][key]


# ────────────────────────────────────────────────────────── the lesions the radiologist has to judge
@pytest.mark.unit
def test_rc169_the_dis_state_lists_the_lesions_that_can_count_largest_first(client_for):
    svc, _entry = _classified()
    regions = _dis(client_for(svc))["regions"]
    listed = regions["dis_lesions"]
    assert [(les["first_voxel"], les["region"], les["voxels"]) for les in listed] == [
        (PV_BIG, 1, 18), (JC, 2, 18), (PV_SMALL, 1, 5), (IT, 3, 4)]
    assert [les["region_name"] for les in listed] == [
        "Periventricular", "Juxtacortical", "Periventricular", "Infratentorial"]
    # named as the lesion table and the viewer name them (number and slice), as the geometric list is
    assert set(listed[0]) == {"lesion", "small_component", "slice", "first_voxel", "voxels", "region", "region_name"}
    assert all(isinstance(les["lesion"], int) and les["small_component"] is False for les in listed)
    assert [les["slice"] for les in listed] == [3, 7, 6, 8]
    assert regions["dis_lesion_counts"] == [
        {"region": 1, "region_name": "Periventricular", "count": 2, "listed": 2},
        {"region": 2, "region_name": "Juxtacortical", "count": 1, "listed": 1},
        {"region": 3, "region_name": "Infratentorial", "count": 1, "listed": 1}]
    assert regions["dis_lesions_size_checked"] is True


@pytest.mark.unit
def test_rc169_a_small_component_and_a_lesion_under_3_mm_are_not_listed():
    """The size rule of the computation itself: the 3-mm³ floor and the 3-mm largest extent, each on its own."""
    m = np.zeros((D, H, W), dtype=np.uint8)
    m[2:4, 5, 5] = 1              # voxels of 0.75 mm³: 1.5 mm³ in all (a small component), but 3 mm long
    m[6, 10:13, 10:12] = 2        # 6 voxels, 4.5 mm³, 1.1 mm long
    m[8, 2, 2:9] = 3              # 7 voxels, 5.25 mm³, 3 mm long
    spacing = (3.0, 0.5, 0.5)
    _svc, entry = _classified(m, spacing=spacing)
    regions = gate.regions_state(entry["metadata"], m)
    assert [les["first_voxel"] for les in regions["dis_lesions"]] == [[8, 2, 2]]
    from app.services.lesion_analysis_service import compute_dis_criteria
    details = compute_dis_criteria(m, voxel_spacing=spacing)["region_details"]
    assert [details[r]["qualifying_lesion_count"] for r in ("Periventricular", "Juxtacortical", "Infratentorial")] == [
        c["count"] for c in regions["dis_lesion_counts"]] == [0, 0, 1]


@pytest.mark.unit
def test_rc169_a_classification_without_spacing_lists_every_lesion_and_says_so(client_for):
    """A record written before PRB-040: the 3-mm extent cannot be checked, so the lesion is listed, not hidden."""
    svc, _entry = _classified(with_spacing=False)
    regions = _dis(client_for(svc))["regions"]
    assert regions["dis_lesions_size_checked"] is False
    assert JC_UNDER_3MM in [les["first_voxel"] for les in regions["dis_lesions"]]
    assert DWM not in [les["first_voxel"] for les in regions["dis_lesions"]]


@pytest.mark.unit
def test_rc169_at_most_40_lesions_per_region_are_listed_and_the_number_is_stated(client_for):
    m = np.zeros((D, H, W), dtype=np.uint8)
    for i in range(45):
        m[1:3, 2 * (i // 10), 2 * (i % 10)] = 1        # 45 periventricular lesions of 2 voxels (3 mm)
    m[1:4, 8, 18] = 1                                  # one more, the largest, late in raster order
    m[6:8, 12:15, 12:15] = 2
    svc, _entry = _classified(m)
    regions = _dis(client_for(svc))["regions"]
    periventricular = [les for les in regions["dis_lesions"] if les["region"] == 1]
    assert len(periventricular) == 40 and regions["dis_lesion_counts"][0] == {
        "region": 1, "region_name": "Periventricular", "count": 46, "listed": 40}
    assert periventricular[0]["first_voxel"] == [1, 8, 18] and periventricular[0]["voxels"] == 3
    assert regions["dis_lesion_counts"][1]["listed"] == 1


@pytest.mark.unit
def test_rc169_nothing_is_listed_while_the_regions_are_not_classified(client_for):
    svc = _service()
    _seed(svc, mask=_lesions_mask())
    regions = _dis(client_for(svc))["regions"]
    assert regions["dis_lesions"] == [] and regions["dis_lesion_counts"] == []
    assert regions["dis_lesions_size_checked"] is None


# ─────────────────────────────────────────────────────────── the confirmation needs a complete judgement
@pytest.mark.unit
def test_rc169_a_confirmation_without_a_judgement_is_refused_and_names_every_region(client_for):
    """'Confirm this segmentation' without looking: what made every lesion count until this rule."""
    svc, entry = _classified()
    client = client_for(svc)
    _refused(_confirm(client, entry), entry,
             "Periventricular (2)", "Juxtacortical (1)", "Infratentorial (1)", "typical of multiple sclerosis")
    body = _dis(client)
    _assert_not_evaluated(body)
    assert body["not_evaluated_reason"] == "segmentation_not_confirmed"


@pytest.mark.unit
def test_rc169_a_region_neither_marked_nor_declared_is_named_alone(client_for):
    svc, entry = _classified()
    message = _refused(_confirm(client_for(svc), entry, [PV_BIG], [2]), entry, "Infratentorial (1)")
    assert "Periventricular" not in message and "Juxtacortical" not in message


@pytest.mark.unit
def test_rc169_a_region_marked_and_declared_without_any_is_refused(client_for):
    svc, entry = _classified()
    message = _refused(_confirm(client_for(svc), entry, [PV_BIG, JC, IT], [2]), entry,
                       "Juxtacortical", "Keep one of the two")
    assert "Periventricular" not in message and "Infratentorial" not in message


@pytest.mark.unit
@pytest.mark.parametrize("voxel", [
    DWM,                          # a lesion in no region of the rule
    JC_UNDER_3MM,                 # a lesion under 3 mm
    [2, 2, 3],                    # a voxel of a listed lesion, not the one that names it
    [0, 0, 0],                    # no lesion at all
    [99, 0, 0],                   # outside the mask
    [-4, 12, 12],                 # a negative position is not wrapped around
], ids=["deep-white-matter", "under-3-mm", "not-the-first-voxel", "background", "outside", "negative"])
def test_rc169_a_lesion_that_is_not_in_the_list_is_refused(client_for, voxel):
    svc, entry = _classified()
    _refused(_confirm(client_for(svc), entry, [PV_BIG, JC, IT, voxel], []), entry,
             "1 lesion(s) marked as typical are not among the lesions that can count")


@pytest.mark.unit
def test_rc169_a_region_without_lesions_that_can_count_cannot_be_declared(client_for):
    m = _lesions_mask()
    m[8, 5:9, 16] = 0                                  # no infratentorial lesion
    svc, entry = _classified(m)
    client = client_for(svc)
    _refused(_confirm(client, entry, [PV_BIG, JC], [3]), entry, "Infratentorial", "no lesion there can count")
    assert _confirm(client, entry, [PV_BIG, JC], []).status_code == 200      # and it needs no statement


@pytest.mark.unit
@pytest.mark.parametrize("typical,without", [
    ("all", []), ([[2, 2]], []), ([[2.0, 2, 2]], []), ([[True, 2, 2]], []), ([None], []), ({"a": 1}, []),
    ([PV_BIG, JC], [4]), ([PV_BIG, JC], ["3"]), ([PV_BIG, JC], [True]), ([PV_BIG, JC], "3"), ([PV_BIG, JC], [0]),
])
def test_rc169_a_malformed_judgement_is_refused(client_for, typical, without):
    svc, entry = _classified()
    _refused(_confirm(client_for(svc), entry, typical, without), entry, "must be given as")


@pytest.mark.unit
def test_rc169_one_typical_lesion_per_region_is_enough_and_only_those_count(client_for):
    svc, entry = _classified()
    client = client_for(svc)
    r = _confirm(client, entry, [IT, JC, PV_SMALL], [])
    assert r.status_code == 200 and r.json()["already_confirmed"] is False, r.text[:300]
    review = entry["metadata"].clinician_review
    assert sorted(les["first_voxel"] for les in review.typical_lesions) == sorted([PV_SMALL, JC, IT])
    assert review.regions_without_typical_lesion == []
    assert entry["metadata"].clinician_review_history[-1].typical_lesion_count == 3
    body = _dis(client)
    assert body["evaluation_status"] == "evaluated" and body["dis_met_brain"] is True
    assert body["brain_regions_with_lesions"] == 3
    # the periventricular lesion not judged typical is stated, not counted
    assert (_count(body, "Periventricular"), _count(body, "Periventricular", "confirmed_lesion_count")) == (1, 2)
    assert [les["first_voxel"] for les in body["typical_lesions"]] == [JC, PV_SMALL, IT]
    assert {les["region_name"] for les in body["typical_lesions"]} == {
        "Periventricular", "Juxtacortical", "Infratentorial"}
    assert body["regions_without_typical_lesion"] == []


@pytest.mark.unit
def test_rc169_the_judgement_decides_the_result(client_for):
    """The same mask, confirmed twice: two regions with a typical lesion meet the brain criterion, one does not."""
    svc, entry = _classified()
    client = client_for(svc)
    assert _confirm(client, entry, [PV_BIG], [2, 3]).status_code == 200
    body = _dis(client)
    assert body["evaluation_status"] == "evaluated"
    assert body["dis_met_brain"] is False and body["dis_met"] is False and body["brain_regions_with_lesions"] == 1
    assert body["regions_without_typical_lesion"] == [2, 3]
    for region in ("Juxtacortical", "Infratentorial"):
        assert body["region_details"][region]["present"] is False
        assert (_count(body, region), _count(body, region, "confirmed_lesion_count")) == (0, 1)
    r = _confirm(client, entry, [PV_BIG, JC], [3])
    assert r.status_code == 200, r.text[:300]
    body = _dis(client)
    assert body["dis_met_brain"] is True and body["brain_regions_with_lesions"] == 2


@pytest.mark.unit
def test_rc169_no_lesion_typical_in_any_region_is_a_complete_judgement(client_for):
    svc, entry = _classified()
    client = client_for(svc)
    assert _confirm(client, entry, [], [3, 1, 2]).status_code == 200
    body = _dis(client)
    assert body["evaluation_status"] == "evaluated" and body["dis_met"] is False
    assert body["brain_regions_with_lesions"] == 0 and body["typical_lesions"] == []
    assert body["regions_without_typical_lesion"] == [1, 2, 3]
    assert [_count(body, r, "confirmed_lesion_count") for r in ("Periventricular", "Juxtacortical", "Infratentorial")] \
        == [2, 1, 1]


@pytest.mark.unit
def test_rc169_a_mask_without_lesions_that_can_count_needs_no_mark(client_for):
    m = np.zeros((D, H, W), dtype=np.uint8)
    m[4, 17, 2:8] = 4
    svc, entry = _classified(m)
    client = client_for(svc)
    assert _confirm(client, entry).status_code == 200
    body = _dis(client)
    assert body["evaluation_status"] == "evaluated" and body["dis_met"] is False
    assert body["typical_lesions"] == [] and body["regions_without_typical_lesion"] == []


# ─────────────────────────────────────────── repeating a confirmation, and confirming with another judgement
@pytest.mark.unit
def test_rc169_the_same_judgement_again_is_a_repetition_another_one_is_a_new_confirmation(client_for):
    svc, entry = _classified()
    first = client_for(svc, username="dr_first")
    assert _confirm(first, entry, [PV_BIG, JC], [3]).status_code == 200
    given = entry["metadata"].clinician_review.reviewed_at
    second = client_for(svc, username="dr_second")
    again = _confirm(second, entry, [JC, PV_BIG, JC], [3, 3])         # the same lesions in another order, one twice
    assert again.status_code == 200 and again.json()["already_confirmed"] is True, again.text[:300]
    review = entry["metadata"].clinician_review
    assert (review.reviewed_by, review.reviewed_at) == ("dr_first", given)
    other = _confirm(second, entry, [PV_SMALL, JC], [3])
    assert other.status_code == 200 and other.json()["already_confirmed"] is False, other.text[:300]
    review = entry["metadata"].clinician_review
    assert review.reviewed_by == "dr_second"
    assert [les["first_voxel"] for les in review.typical_lesions] == [JC, PV_SMALL]
    assert [(e.event, e.by, e.typical_lesion_count) for e in entry["metadata"].clinician_review_history] == [
        ("confirmed", "dr_first", 2), ("confirmation_repeated", "dr_second", 2), ("confirmed", "dr_second", 2)]


@pytest.mark.unit
def test_rc169_events_stored_before_this_rule_are_not_duplicated_in_the_history(client_for):
    """The history of the document and that of this instance are merged: an event stored without the new field is the
    same event."""
    svc, entry = _classified()
    old = {"event": "confirmed", "by": "dr_old", "by_id": "u-0", "at": "2026-10-01T00:00:00Z",
           "mask_sha256": "a" * 64, "labels_sha256": "b" * 64, "reason": None, "previous_reviewer": None,
           "region_correction_count": 0}                               # as written before PRB-040
    entry["metadata"].clinician_review_history = [ClinicianReviewEvent(**old)]
    svc._db.docs["seg-1"]["clinician_review_history"] = [dict(old)]
    assert _confirm(client_for(svc), entry, [PV_BIG, JC], [3]).status_code == 200
    stored = svc._db.docs["seg-1"]["clinician_review_history"]
    assert [(e["event"], e["by"], e["typical_lesion_count"]) for e in stored] == [
        ("confirmed", "dr_old", None), ("confirmed", "dr_rev", 2)]


# ──────────────────────────────────────────── confirmations recorded before the rule, or for other lesions
@pytest.mark.unit
@pytest.mark.parametrize("countable", [True, False], ids=["with-lesions-that-count", "without"])
def test_rc169_a_confirmation_recorded_before_this_rule_makes_no_dis_evaluable(client_for, countable):
    mask = _lesions_mask()
    if not countable:
        mask[np.isin(mask, (1, 2, 3))] = 0
    svc, entry = _classified(mask)
    old = _clinician_review(_sha(mask), mask=mask)
    del old["typical_lesions"], old["regions_without_typical_lesion"]
    entry["metadata"].clinician_review = ClinicianReview(**old)
    assert entry["metadata"].clinician_review.typical_lesions is None
    client = client_for(svc)
    body = _dis(client)
    _assert_not_evaluated(body)
    assert body["not_evaluated_reason"] == "lesions_not_judged"
    assert "typical of multiple sclerosis" in body["reason_detail"]
    assert body["segmentation_review"]["status"] == "outdated" and body["segmentation_review"]["reviewed_by"] is None
    assert "typical_lesions" not in body and "regions_without_typical_lesion" not in body
    # the radiologist judges now: a new confirmation, never a repetition of the old one
    r = _confirm(client, entry, [PV_BIG, JC], [3]) if countable else _confirm(client, entry)
    assert r.status_code == 200 and r.json()["already_confirmed"] is False, r.text[:300]
    assert _dis(client)["evaluation_status"] == "evaluated"


@pytest.mark.unit
@pytest.mark.parametrize("change", ["region-missing", "unknown-lesion", "both", "no-voxel"])
def test_rc169_a_stored_judgement_that_does_not_fit_the_lesions_of_now_does_not_count(client_for, change):
    svc, entry = _classified()
    stored = _clinician_review(_sha(entry["masks_3d"]))
    lesion = {"first_voxel": PV_BIG, "region": 1}
    stored["typical_lesions"], stored["regions_without_typical_lesion"] = {
        "region-missing": ([lesion], [2]), "unknown-lesion": ([lesion, {"first_voxel": DWM, "region": 1}], [2, 3]),
        "both": ([lesion], [1, 2, 3]), "no-voxel": ([lesion, {"region": 2}], [3])}[change]
    entry["metadata"].clinician_review = ClinicianReview(**stored)
    body = _dis(client_for(svc))
    _assert_not_evaluated(body)
    assert body["not_evaluated_reason"] == "lesions_not_judged"


@pytest.mark.unit
def test_rc169_changing_the_mask_voids_the_judgement(client_for):
    """A judgement belongs to the exact mask: one voxel more, and the lesions are judged again."""
    svc, entry = _classified()
    client = client_for(svc)
    assert _confirm(client, entry, [PV_BIG, JC], [3]).status_code == 200
    changed = entry["masks_3d"].copy()
    changed[6, 2, 7] = 1                               # the small periventricular lesion grows by one voxel
    entry["masks_3d"] = changed
    svc.persist("seg-1")
    assert entry["metadata"].clinician_review is None
    _assert_not_evaluated(_dis(client))
    entry["metadata"].analysis_data = {"classification": {
        "method": "msmask", **gate.classification_record(changed, SPACING)}}          # classified again
    _assert_not_evaluated(_dis(client))
    r = _confirm(client, entry)
    assert r.status_code == 409 and "Periventricular (2)" in r.json()["error"]["message"], r.text[:300]


# ──────────────────────────────────────────────────────────────────────── a stored result, and its judgement
def _spy(monkeypatch):
    """The masks the DIS route gives the rule, in order."""
    import app.api.routes.segmentation_analysis as analysis
    seen, real = [], analysis.compute_dis_criteria

    def compute(masks_3d, *a, **k):
        seen.append(np.array(masks_3d))
        return real(masks_3d, *a, **k)
    monkeypatch.setattr(analysis, "compute_dis_criteria", compute)
    return seen


@pytest.mark.unit
def test_rc169_a_stored_result_is_served_only_for_the_same_judgement(client_for, monkeypatch):
    svc, entry = _classified()
    client = client_for(svc)
    assert _confirm(client, entry, [PV_BIG, JC], [3]).status_code == 200
    seen = _spy(monkeypatch)
    first = _dis(client)
    assert first["dis_met_brain"] is True and len(seen) == 2
    stored = entry["metadata"].analysis_data["dis_assessment"]
    assert [les["first_voxel"] for les in stored["typical_lesions"]] == [PV_BIG, JC]
    assert _dis(client)["dis_met_brain"] is True and len(seen) == 2          # the same judgement: served
    assert _confirm(client, entry, [PV_BIG], [2, 3]).status_code == 200      # another one, on the same mask
    body = _dis(client)
    assert body["dis_met_brain"] is False and len(seen) == 4                 # computed again, never the stored one


@pytest.mark.unit
def test_rc169_a_result_stored_before_this_rule_is_never_served(client_for):
    """It counted every lesion: the same mask, marked as evaluated, without any judgement."""
    svc, entry = _classified()
    client = client_for(svc)
    assert _confirm(client, entry, [PV_BIG], [2, 3]).status_code == 200
    good = _dis(client)
    stored = dict(entry["metadata"].analysis_data["dis_assessment"])
    del stored["typical_lesions"], stored["regions_without_typical_lesion"]
    stored.update(dis_met=True, dis_met_brain=True, brain_regions_with_lesions=3)
    entry["metadata"].analysis_data = {**entry["metadata"].analysis_data, "dis_assessment": stored}
    body = _dis(client)
    assert good["dis_met_brain"] is False and body["dis_met_brain"] is False
    assert body["brain_regions_with_lesions"] == 1


# ──────────────────────────────────────────────────────────────────────────────────── what the rule reads
@pytest.mark.unit
def test_rc169_the_rule_reads_the_typical_lesions_and_the_whole_mask_gives_what_is_not_counted(client_for, monkeypatch):
    svc, entry = _classified()
    client = client_for(svc)
    assert _confirm(client, entry, [PV_SMALL, JC], [3]).status_code == 200
    seen = _spy(monkeypatch)
    body = _dis(client)
    expected = np.zeros((D, H, W), dtype=np.uint8)
    expected[6, 2, 2:7], expected[6:8, 12:15, 12:15], expected[4, 17, 2:8] = 1, 2, 4
    assert np.array_equal(seen[0], expected) and np.array_equal(seen[1], _lesions_mask())
    assert np.array_equal(entry["masks_3d"], _lesions_mask())                # the stored mask is not touched
    # RC-133: the lesion under 3 mm is still counted apart, from the whole mask
    assert body["below_size_lesion_count"] == 1
    assert _count(body, "Juxtacortical", "below_size_lesion_count") == 1
    assert body["region_details"]["Infratentorial"] == {
        **body["region_details"]["Infratentorial"], "present": False, "qualifying_lesion_count": 0,
        "confirmed_lesion_count": 1, "voxel_count": 4}


@pytest.mark.unit
def test_rc169_only_typical_lesions_keeps_the_other_labels_and_whole_lesions():
    m = _lesions_mask()
    m[0, 18, 18], m[9, 0, 0] = 5, 6                    # Active (Gd+) and Black Hole (T1): not regions
    out = gate.only_typical_lesions(m, [{"first_voxel": PV_BIG, "region": 1}])
    assert {int(v): int((out == v).sum()) for v in np.unique(out)} == {
        0: out.size - 18 - 6 - 2, 1: 18, 4: 6, 5: 1, 6: 1}
    assert int((m == 1).sum()) == 23                   # the mask given is not modified
    assert not np.isin(gate.only_typical_lesions(m, []), (1, 2, 3)).any()
    with pytest.raises(ValueError):
        gate.only_typical_lesions(m, [{"first_voxel": [0, 0, 0], "region": 1}])


@pytest.mark.unit
def test_rc169_diagonal_neighbours_are_one_lesion_as_in_the_classifier():
    """18-connected components (RC-030): two parts that touch by an edge are judged, and kept, together."""
    m = np.zeros((D, H, W), dtype=np.uint8)
    m[2, 2, 2:6] = 1
    m[3, 3, 2:6] = 1                                   # touches the first by an edge only
    _svc, entry = _classified(m)
    listed = gate.regions_state(entry["metadata"], m)["dis_lesions"]
    assert [(les["first_voxel"], les["voxels"]) for les in listed] == [([2, 2, 2], 8)]
    assert np.array_equal(gate.only_typical_lesions(m, listed), m)


# ──────────────────────────────────────────────────────────────────────────────────────── classify-regions
@pytest.mark.unit
def test_rc169_classifying_again_counts_the_typical_lesions_only(client_for, monkeypatch):
    """A confirmed segmentation classified again with the same regions keeps its confirmation, and the DIS stored with
    the classification rests on the same judgement."""
    import app.api.routes.segmentation_regions as regions

    svc, entry = _classified()
    # the label scheme as classify-regions stores it: with the two lesion types (a confirmation is bound to it)
    entry["metadata"].labels = [*entry["metadata"].labels, LabelInfo(id=5, name="Active (Gd+)", color="#FF00FF"),
                                LabelInfo(id=6, name="Black Hole (T1)", color="#9932CC")]
    client = client_for(svc)
    assert _confirm(client, entry, [PV_BIG], [2, 3]).status_code == 200
    monkeypatch.setattr(svc, "list_segmentations", lambda file_id=None, file_ids=None: [], raising=False)
    monkeypatch.setattr(regions, "looks_mni", lambda *a, **k: True)
    monkeypatch.setattr(regions, "classify_lesions_with_atlas", lambda mask, image, spacing: {
        "classified_mask": _lesions_mask(), "method": "msmask", "total_classified": 53, "processing_time_ms": 1,
        "lesions": [], "classification_summary": {}})
    r = client.post("/api/v1/segmentation/seg-1/classify-regions", json={"method": "msmask"})
    assert r.status_code == 200, r.text[:300]
    assert r.json()["voxel_spacing_mm"] == list(SPACING)              # recorded with the lesions, for their size
    stored = entry["metadata"].analysis_data["dis_assessment"]
    assert stored["evaluation_status"] == "evaluated"
    assert stored["dis_met_brain"] is False and stored["brain_regions_with_lesions"] == 1
    assert _count(stored, "Infratentorial", "confirmed_lesion_count") == 1
    assert [les["first_voxel"] for les in stored["typical_lesions"]] == [PV_BIG]
    assert stored["regions_without_typical_lesion"] == [2, 3]
