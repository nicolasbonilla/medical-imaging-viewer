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
import json

import numpy as np
import pytest

from app.models.schemas import ClinicianReview, ClinicianReviewEvent, LabelInfo, SegmentationMetadata
from app.services import dis_review_gate as gate
from app.services import verified_report as VR
from tests.unit.test_prb003_dis_requires_confirmed_segmentation import (  # noqa: F401  (fixture)
    D, FILE, H, MAGNIMS, W, _assert_not_evaluated, _clinician_review, _dis, _drawn, _seed, _service, _sha, client_for,
)
from tests.unit.prb036_helpers import make_service
from tests.unit.test_prb003_review1_findings import _report, e2e  # noqa: F401  (fixture)
from tests.unit.test_rc134_dis_interpretation import LESIONS, _answer
from tests.unit.test_rc141_rc142_paper2_f3_f4 import _no_region_anywhere, _run, ms_server  # noqa: F401  (fixture)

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
    # the history says which lesions counted from each moment (first voxel "z,y,x", largest lesion first), also as stored
    assert [e["typical_lesion_voxels"] for e in svc._db.docs["seg-1"]["clinician_review_history"]] == [
        ["2,2,2", "6,12,12"], ["2,2,2", "6,12,12"], ["6,12,12", "6,2,2"]]
    assert {tuple(e["regions_without_typical_lesion"]) for e in svc._db.docs["seg-1"]["clinician_review_history"]} == {(3,)}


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


# ──────────────────────────────── several instances of the server (cloudbuild.yaml: up to five)
@pytest.fixture
def two_instances(tmp_path):
    """One segmentation, classified and stored, in the memory of two instances of the server that share the object
    storage and the metadata store. A confirmation changes neither the mask object nor its generation."""
    one = make_service(tmp_path / "one")
    two = make_service(tmp_path / "two", one.gcs_bucket, one.db)
    mask = _lesions_mask()
    record = {"method": "msmask", **gate.classification_record(mask, SPACING)}
    one.segmentations_cache["seg-1"] = {
        "metadata": SegmentationMetadata(file_id=FILE, labels=MAGNIMS, analysis_data={"classification": record}),
        "masks_3d": mask, "image_shape": (H, W, D), "source_format": "nifti"}
    assert one.persist("seg-1") == "gcs"
    assert two.get_loaded("seg-1")["metadata"].clinician_review is None
    return one, two


def _judge(client_for, svc, typical, without, username="dr_rev"):
    r = _confirm(client_for(svc, username=username), svc.get_loaded("seg-1"), typical, without)
    assert r.status_code == 200, r.text[:300]
    return r.json()


def _stored(svc):
    """(first voxels of the stored judgement or None, the events of the stored history)."""
    doc = svc.db.docs["seg-1"]
    review = doc["clinician_review"]
    return ([les["first_voxel"] for les in review["typical_lesions"]] if review else None,
            [(e["event"], e["by"] or e["previous_reviewer"], e["reason"]) for e in doc["clinician_review_history"]])


@pytest.mark.unit
def test_rc169_lesions_judged_again_through_another_instance_count_everywhere(client_for, two_instances):
    one, two = two_instances
    _judge(client_for, one, [PV_BIG, JC], [3])
    assert _dis(client_for(two))["dis_met_brain"] is True          # loaded before the confirmation, and it counts
    _judge(client_for, two, [PV_BIG], [2, 3], "dr_second")
    body = _dis(client_for(one))
    assert body["dis_met_brain"] is False, "the result of the earlier judgement was served"
    assert [les["first_voxel"] for les in body["typical_lesions"]] == [PV_BIG]
    assert body["segmentation_review"]["reviewed_by"] == "dr_second"


@pytest.mark.unit
def test_rc169_a_save_through_an_older_copy_does_not_bring_the_earlier_judgement_back(client_for, two_instances):
    one, two = two_instances
    _judge(client_for, one, [PV_BIG, JC], [3])
    assert two.get_current("seg-1")["metadata"].clinician_review is not None          # its copy has the first judgement
    _judge(client_for, one, [PV_BIG], [2, 3])
    assert two.persist("seg-1") == "gcs"                                              # the same mask, the whole document
    assert _stored(one) == ([PV_BIG], [("confirmed", "dr_rev", None)] * 2)
    assert _dis(client_for(two))["dis_met_brain"] is False


@pytest.mark.unit
def test_rc169_a_changed_mask_saved_through_an_older_copy_voids_a_confirmation_it_had_not_seen(client_for, two_instances):
    one, two = two_instances
    _judge(client_for, one, [PV_BIG, JC], [3])
    changed = two.get_loaded("seg-1")
    assert changed["metadata"].clinician_review is None                               # loaded before the confirmation
    changed["masks_3d"] = np.array(changed["masks_3d"])
    changed["masks_3d"][8, 5, 16] = 0
    assert two.persist("seg-1") == "gcs"
    assert _stored(one) == (None, [("confirmed", "dr_rev", None), ("voided", "dr_rev", "mask_changed")])
    _assert_not_evaluated(_dis(client_for(one)))


@pytest.mark.unit
def test_rc169_new_labels_through_an_older_copy_void_a_confirmation_it_had_not_seen(client_for, two_instances):
    one, two = two_instances
    _judge(client_for, one, [PV_BIG, JC], [3])
    metadata = two.get_loaded("seg-1")["metadata"]
    metadata.labels = [LabelInfo(id=lab.id, name=f"{lab.name} (renamed)", color=lab.color) for lab in metadata.labels]
    assert two.persist_metadata_fields("seg-1", ("labels",)) == "firestore"
    assert _stored(one) == (None, [("confirmed", "dr_rev", None), ("voided", "dr_rev", "labels_changed")])
    _assert_not_evaluated(_dis(client_for(one)))


@pytest.mark.unit
def test_rc169_the_first_judgement_given_again_after_another_one_is_a_new_confirmation(client_for, two_instances):
    one, two = two_instances
    _judge(client_for, one, [PV_BIG, JC], [3])
    assert two.get_current("seg-1")["metadata"].clinician_review is not None
    _judge(client_for, one, [PV_BIG], [2, 3])
    assert _judge(client_for, two, [PV_BIG, JC], [3], "dr_second")["already_confirmed"] is False
    assert _stored(one) == ([PV_BIG, JC], [("confirmed", who, None) for who in ("dr_rev", "dr_rev", "dr_second")])


@pytest.mark.unit
def test_rc169_a_voiding_not_stored_yet_stands_and_is_recorded_once(client_for, two_instances):
    """The mask was changed and could not be stored: the stored confirmation belongs to the earlier mask."""
    one, _two = two_instances
    _judge(client_for, one, [PV_BIG, JC], [3])
    save, one._save_segmentation_local = one._save_masks_to_gcs, lambda *a, **k: None

    def down(*a, **k):
        raise OSError("storage down")

    one._save_masks_to_gcs = down
    entry = one.get_loaded("seg-1")
    entry["masks_3d"] = np.array(entry["masks_3d"])
    entry["masks_3d"][8, 5, 16] = 0
    assert one.persist("seg-1") == "local"
    _assert_not_evaluated(_dis(client_for(one)))
    one._save_masks_to_gcs = save
    assert one.persist("seg-1") == "gcs"
    assert _stored(one) == (None, [("confirmed", "dr_rev", None), ("voided", "dr_rev", "mask_changed")])


@pytest.mark.unit
def test_rc169_when_the_stored_confirmation_cannot_be_read_nothing_is_written_over_it(client_for, two_instances):
    one, two = two_instances
    _judge(client_for, one, [PV_BIG, JC], [3])
    before = json.dumps(one.db.docs["seg-1"], sort_keys=True, default=str)
    two._save_segmentation_local = lambda *a, **k: None

    class _Down:
        def collection(self, name):
            raise OSError("metadata store down")

    shared, two._db = two.db, _Down()
    assert two.get_current("seg-1") is two.get_loaded("seg-1")          # reading goes on with this instance's copy
    assert two.persist("seg-1") == "local"                              # a save is never reported as stored
    assert two.persist_metadata_fields("seg-1", ("labels",)) is None
    two._db = shared
    assert json.dumps(one.db.docs["seg-1"], sort_keys=True, default=str) == before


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


# ──────────────────────────────────────────────────────────── the report: numbers only, and in every language
def _counted(*pairs):
    """`region_details` as the DIS route gives it: (judged typical, that could count) for each region."""
    return {name: {"region_id": i, "present": bool(typical), "qualifying_lesion_count": typical,
                   "confirmed_lesion_count": could_count, "below_size_lesion_count": 0, "voxel_count": 977}
            for i, (name, (typical, could_count)) in enumerate(
                zip(("Periventricular", "Juxtacortical", "Infratentorial"), pairs), start=1)}


def _evaluated(details, met, **more):
    return {"evaluation_status": "evaluated", "dis_met": met, "total_dis_regions": 5, "region_details": details,
            "regions_with_lesions": sum(d["present"] for d in details.values()), **more}


def _view(dis, lang, lesion_analysis=True):
    """The record of a report request, through the two projections the route applies (rendered part, RC-064)."""
    request = {"dis_assessment": dis, **({"lesion_analysis": dict(LESIONS)} if lesion_analysis else {})}
    findings, volumetry, _not_included = VR.rendered_request(request, None)
    payload = VR.provider_payload(findings, volumetry)
    return VR.build_view(payload.findings, payload.volumetry, lang)


TYPICAL_LINES = {
    "en": ("Lesions judged typical by the radiologist (no other lesion counts for this result): 3 in the periventricular "
           "region, none in the juxtacortical region.", "Regions without any lesion that can count: infratentorial."),
    "es": ("Lesiones que el radiólogo juzgó típicas (no cuenta ninguna otra para este resultado): 3 en la región "
           "periventricular, ninguna en la región yuxtacortical.",
           "Regiones sin ninguna lesión que pueda contar: infratentorial."),
    "de": ("Radiologisch als typisch beurteilte Läsionen (andere zählen für dieses Ergebnis nicht): 3 in der "
           "periventrikulären Region, keine in der juxtakortikalen Region.",
           "Regionen ohne eine Läsion, die zählen kann: infratentoriell."),
}


@pytest.mark.unit
@pytest.mark.parametrize("lesion_analysis", [True, False], ids=["with-lesions", "dis-only"])
@pytest.mark.parametrize("lang", ["en", "es", "de"])
def test_rc169_the_report_says_how_many_lesions_of_each_region_were_judged_typical(lang, lesion_analysis):
    """"None" is the radiologist's statement; a region where no lesion could count is named apart. The lines pass the
    frozen claim check of the whole report (RC-103), also without a lesion analysis."""
    view = _view(_evaluated(_counted((3, 5), (0, 2), (0, 0)), met=False), lang, lesion_analysis)
    assert view["dis"]["typical_lesions"] == {"Periventricular": 3, "Juxtacortical": 0}
    assert view["dis"]["regions_without_a_lesion_that_can_count"] == ["Infratentorial"]
    findings, _comparison, impression, _limitations = VR.skeleton(view, lang)
    for line in TYPICAL_LINES[lang]:
        assert line in findings and line not in impression
    assembled, fails = VR.check(view, lang, _answer(lang))
    assert fails == [], fails
    assert all(line in assembled for line in TYPICAL_LINES[lang])


@pytest.mark.unit
@pytest.mark.parametrize("lang,judged", [("en", "judged typical"), ("es", "juzgó típicas"), ("de", "als typisch beurteilt")])
def test_rc169_every_text_of_an_evaluated_result_says_which_lesions_count(lang, judged):
    t = VR.T[lang]
    for text in (t["dis_ev"], t["dis_ev_met"], t["dis_ev_nc"], t["dis_ev_nc_met"], VR.DIS_INTERPRETATION[lang],
                 VR.DIS_INTERPRETATION_NOT_MET[lang]):
        assert judged in text, text
    for met in (True, False):
        view = _view(_evaluated(_counted((3, 5), (1, 2) if met else (0, 2), (0, 0)), met=met), lang)
        findings, _comparison, impression, _limitations = VR.skeleton(view, lang)
        assert any(judged in x and "3" in x for x in findings) and judged in " ".join(impression)
        assert "judged typical" in view["dis"]["rule"] and "judged typical" in view["dis"]["interpretation"]


@pytest.mark.unit
def test_rc169_a_missing_count_is_not_computed_and_a_block_without_counts_has_no_line():
    details = _counted((2, 2), (1, 1), (0, 0))
    details["Juxtacortical"]["qualifying_lesion_count"] = "many"
    findings = VR.skeleton(_view(_evaluated(details, met=True), "en"), "en")[0]
    line = next(x for x in findings if x.startswith("Lesions judged typical by the radiologist ("))
    assert line.endswith(": 2 in the periventricular region, not computed in the juxtacortical region.")
    bare = {name: {"present": d["present"]} for name, d in details.items()}
    view = _view(_evaluated(bare, met=True), "en")
    assert "typical_lesions" not in view["dis"] and "regions_without_a_lesion_that_can_count" not in view["dis"]
    assert not any(x.startswith(("Lesions judged typical by the radiologist (", "Regions without any"))
                   for x in VR.skeleton(view, "en")[0])


@pytest.mark.unit
def test_rc169_no_lesion_number_slice_or_position_reaches_the_report_service():
    """RC-064: the judged lesions travel as numbers per region, never as lesions."""
    lesion = {"lesion": 41, "small_component": False, "slice": 97, "first_voxel": [97, 113, 131], "voxels": 853,
              "region": 1, "region_name": "Periventricular"}
    dis = _evaluated(_counted((1, 1), (0, 0), (0, 0)), met=False, typical_lesions=[lesion],
                     regions_without_typical_lesion=[2], regions={"dis_lesions": [lesion]})
    findings, volumetry, _not_included = VR.rendered_request({"dis_assessment": dis}, None)
    assert set(findings["dis_assessment"]) == {"evaluation_status", "dis_met", "regions_with_lesions", "region_details"}
    sent = json.dumps(VR.provider_payload(findings, volumetry).findings) + VR.first_user_message(_view(dis, "en"), "en")
    for value in ("41", "97", "113", "131", "853", "977", "first_voxel", "slice\""):
        assert value not in sent, value


@pytest.mark.unit
def test_rc169_the_words_of_the_new_lines_are_device_words():
    """RC-065: every branch of the text the device writes is in the synthetic records its word list is built from."""
    from app.services.brain_report_service import fixed_prompt_words
    from app.services.report_payload_guard import words_of
    for lang, t in ((lang, VR.T[lang]) for lang in VR.LANGUAGES):
        shapes = [_counted((3, 5), (0, 2), (0, 0)), _counted((0, 0), (1, 1), (None, 1)), _counted((0, 0), (0, 0), (2, 2))]
        lines = [x for details in shapes for x in VR._typical_lines(_view(_evaluated(details, met=False), lang)["dis"], t)]
        words = {w for line in lines for w in words_of(line) if not w.isdigit()}
        assert len(lines) == 6 and words <= fixed_prompt_words(), (lang, words - fixed_prompt_words())


@pytest.mark.unit
def test_rc169_the_report_of_a_confirmed_segmentation_states_the_judgement(e2e):
    """End to end: the real route, the real report service (only the model provider is replaced)."""
    client, svc, provider, _authorized = e2e
    mask = _lesions_mask()
    entry = _seed(svc, mask=mask)
    entry["metadata"].analysis_data = {"classification": {"method": "msmask", **gate.classification_record(mask, SPACING)}}
    stored = _clinician_review(_sha(mask))
    stored["typical_lesions"] = [{"first_voxel": PV_BIG, "region": 1}, {"first_voxel": JC, "region": 2}]
    stored["regions_without_typical_lesion"] = [3]
    entry["metadata"].clinician_review = ClinicianReview(**stored)
    r = _report(client)
    assert r.status_code == 200, r.text[:300]
    line = ("Lesions judged typical by the radiologist (no other lesion counts for this result): 1 in the periventricular "
            "region, 1 in the juxtacortical region, none in the infratentorial region.")
    assert line in r.json()["content"]
    prompt = provider.calls[0]["messages"][0]["content"]
    record = json.loads(prompt.split("```json\n", 1)[1].split("\n```", 1)[0])
    assert record["dis"]["typical_lesions"] == {"Periventricular": 1, "Juxtacortical": 1, "Infratentorial": 0}
    assert record["dis"]["brain_regions_with_lesions"] == 2 and "first_voxel" not in prompt


# ───────────────────────────────────────────────────────────── the assistant: tied to the same state (RC-141)
def _assistant_on(ms_server, monkeypatch, client):
    """The assistant's tools reading the real routes."""
    async def api_get(path, params=None):
        r = client.get(f"/api/v1{path}", params=params)
        assert r.status_code == 200, r.text[:300]
        return r.json()
    monkeypatch.setattr(ms_server, "api_get", api_get)
    return {name: _run(getattr(ms_server, name)("seg-1"))
            for name in ("get_region_classification", "summarize_dis_items", "analyze_lesions")}


@pytest.mark.unit
@pytest.mark.parametrize("confirmed_before_the_rule", [True, False])
def test_rc169_without_a_judgement_the_assistant_receives_no_region_of_any_lesion(
        client_for, ms_server, monkeypatch, confirmed_before_the_rule):
    """The DIS state lists the lesions to judge, with their region, for the radiologist's screen: until the
    judgement is recorded none of it reaches the assistant."""
    svc, entry = _classified()
    if confirmed_before_the_rule:
        old = _clinician_review(_sha(entry["masks_3d"]))
        del old["typical_lesions"], old["regions_without_typical_lesion"]
        entry["metadata"].clinician_review = ClinicianReview(**old)
    client = client_for(svc)
    assert len(_dis(client)["regions"]["dis_lesions"]) == 4
    out = _assistant_on(ms_server, monkeypatch, client)
    assert out["get_region_classification"]["classification"] is None
    assert out["get_region_classification"]["withheld"] is True
    dis = out["summarize_dis_items"]["dis_assessment"]
    assert dis["evaluation_status"] == "not_evaluated" and "dis_interpretation" not in out["summarize_dis_items"]
    assert dis["not_evaluated_reason"] == ("lesions_not_judged" if confirmed_before_the_rule
                                           else "segmentation_not_confirmed")
    for answer in out.values():
        assert _no_region_anywhere(answer) and "Infratentorial" not in repr(answer)
        assert "dis_lesions" not in repr(answer)


@pytest.mark.unit
def test_rc169_with_the_judgement_the_assistant_receives_the_typical_lesions(client_for, ms_server, monkeypatch):
    svc, entry = _classified()
    client = client_for(svc)
    assert _confirm(client, entry, [PV_BIG, JC], [3]).status_code == 200
    out = _assistant_on(ms_server, monkeypatch, client)
    summary = out["summarize_dis_items"]
    assert [les["first_voxel"] for les in summary["dis_assessment"]["typical_lesions"]] == [PV_BIG, JC]
    assert summary["dis_assessment"]["regions_without_typical_lesion"] == [3]
    assert summary["dis_interpretation"] == VR.DIS_INTERPRETATION["en"]
    assert out["get_region_classification"]["classification"] is not None
    assert out["analyze_lesions"]["region_status"]["confirmed"] is True


@pytest.mark.unit
def test_rc169_the_assistant_is_told_which_lesions_the_rule_counts(ms_server):
    for text in (ms_server.mcp.instructions, ms_server.summarize_dis_items.__doc__, ms_server.ms_review_workflow()):
        words = " ".join(text.split())
        assert "RC-169" in words and "judged typical of multiple sclerosis, one by one" in words, words[:200]
    assert "never judge a lesion typical or atypical yourself" in " ".join(ms_server.mcp.instructions.split())
    assert "only those count" in ms_server.NOT_EVALUATED_DIS_MESSAGE
