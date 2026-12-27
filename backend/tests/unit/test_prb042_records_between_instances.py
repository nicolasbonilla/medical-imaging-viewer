"""PRB-042 (RC-170, REQ-SAFE-074; HAZ-028): what is recorded through one instance of the server is not lost when another
instance, which had loaded the segmentation before, uses or saves it.

The published server runs on up to five instances (cloudbuild.yaml), each with its own copy of a segmentation. Before it is
used, the copy was compared with the stored one by the version of the mask object only (RC-151); a reading, a decision on a
follow-up, new label names or the review of an AI draft does not change that version. Since PRB-040 the confirmation of
dissemination in space is read again from the store; now everything the metadata document holds is.

The real SegmentationService on an in-memory storage and store with the rules of the real ones (object generations, update
times). Offline (PRB-002).
"""
import struct

import numpy as np
import pytest

from app.core.exceptions import ConflictException
from app.models.schemas import AIProvenance, ClinicianReview, LabelInfo, SegmentationMetadata
from app.services.dis_review_gate import drawn_labels_sha256, labels_sha256, stored_labels
from app.services.segmentation_service import SegmentationService
from tests.unit.prb036_helpers import D, FILE, H, LABELS, W, make_service, prb036_client  # noqa: F401  (fixture)

READING = {"lesion_id": 1, "lesion_sha256": "c" * 64, "lesion_voxels": 16, "cvs_status": "positive", "prl_status": None,
           "annotated_by": "u-1", "annotated_at": "2026-12-26T00:00:00", "notes": None}
DECISION = {"seg-0": {"decisions": {"new-1": {"decision": "confirmed", "reviewed_by": "dr_rev"}}, "history": []}}
RENAMED = [LABELS[0], LabelInfo(id=1, name="Renamed", color="#FF0000")]


@pytest.fixture
def two_instances(tmp_path):
    """The same stored segmentation (an AI draft) in the memory of two instances that share the storage and the store."""
    one = make_service(tmp_path / "one")
    two = make_service(tmp_path / "two", one.gcs_bucket, one.db)
    mask = np.zeros((D, H, W), dtype=np.uint8)
    mask[2, 2:6, 2:6] = 1
    draft = AIProvenance(model_name="FLAMeS", model_version="v1", model_sha256="a" * 64, fold=0,
                         source_checkpoint_sha256="b" * 64, pipeline_version="p1", runtime="test",
                         generated_at="2026-12-26T00:00:00Z", lesion_count=1, annotated_voxels=16,
                         sequence_evidence="header")
    one.segmentations_cache["seg-1"] = {
        "metadata": SegmentationMetadata(file_id=FILE, labels=LABELS, ai_provenance=draft),
        "masks_3d": mask, "image_shape": (H, W, D), "source_format": "nifti"}
    assert one.persist("seg-1") == "gcs"
    assert two.get_loaded("seg-1") is not None
    return one, two


def _stored(service):
    return service.db.docs["seg-1"]


def _record(service, **entries):
    """What a route does: the current copy, one more entry, stored as a field."""
    metadata = service.get_current("seg-1")["metadata"]
    metadata.analysis_data = {**(metadata.analysis_data or {}), **entries}
    return service.persist_analysis("seg-1", tuple(entries))


def _confirm_the_draft(service, reviewer="dr_rev"):
    entry = service.get_current("seg-1")
    entry["metadata"].ai_provenance = entry["metadata"].ai_provenance.model_copy(update={
        "review_status": "confirmed", "reviewed_by": reviewer, "reviewed_at": "2026-12-26T00:00:00Z",
        "reviewed_mask_sha256": service.mask_sha256(entry["masks_3d"])})
    return service.persist_metadata_fields("seg-1", ("ai_provenance",))


def _right_before_the_write(db, action):
    """Something another instance does after this one has read the document and before it writes."""
    real = db.write_option

    def once(**kwargs):
        db.write_option = real
        action()
        return real(**kwargs)
    db.write_option = once


@pytest.mark.unit
def test_rc170_prb042_a_save_through_an_older_copy_keeps_what_was_recorded_meanwhile(two_instances):
    one, two = two_instances
    assert _record(one, lesion_annotations=[dict(READING)]) == "firestore"
    assert _record(one, longitudinal_reviews=DECISION) == "firestore"
    one.get_current("seg-1")["metadata"].labels = RENAMED
    assert one.persist_metadata_fields("seg-1", ("labels",)) == "firestore"
    assert two.persist("seg-1") == "gcs"                       # the same mask: the whole document is written
    assert _stored(one)["analysis_data"]["lesion_annotations"] == [READING]
    assert _stored(one)["analysis_data"]["longitudinal_reviews"] == DECISION
    assert [label["name"] for label in _stored(one)["labels"]] == ["Background", "Renamed"]


@pytest.mark.unit
def test_rc170_prb042_a_record_of_another_instance_is_there_before_the_next_one_is_added(two_instances):
    one, two = two_instances
    assert _record(one, lesion_annotations=[dict(READING)]) == "firestore"
    analysis = two.get_current("seg-1")["metadata"].analysis_data or {}      # what the route adds its readings to
    assert analysis.get("lesion_annotations") == [READING]


@pytest.mark.unit
def test_rc170_prb042_a_save_through_an_older_copy_keeps_the_review_of_the_ai_draft(two_instances):
    one, two = two_instances
    assert _confirm_the_draft(one) == "firestore"
    assert two.persist("seg-1") == "gcs"                       # the same mask: that review still holds
    assert _stored(one)["ai_provenance"]["review_status"] == "confirmed"


@pytest.mark.unit
def test_rc170_prb042_a_review_of_the_earlier_mask_does_not_survive_another_mask(two_instances):
    one, two = two_instances
    assert _confirm_the_draft(one) == "firestore"
    two.segmentations_cache["seg-1"]["masks_3d"][5, 5, 5] = 1
    assert two.persist("seg-1") == "gcs"
    assert _stored(one)["ai_provenance"]["review_status"] == "unreviewed"


@pytest.mark.unit
def test_rc170_prb042_a_confirmation_given_with_new_names_survives_a_save_through_an_older_copy(two_instances):
    """Limit 9 of RMF Addendum Q: the older copy still held the earlier names, and its save voided the confirmation."""
    one, two = two_instances
    entry = one.get_current("seg-1")
    entry["metadata"].labels = RENAMED
    assert one.persist_metadata_fields("seg-1", ("labels",)) == "firestore"
    entry["metadata"].clinician_review = ClinicianReview(
        reviewed_by="dr_rev", reviewed_at="2026-12-26T00:00:00Z", reviewed_labels_sha256=labels_sha256(RENAMED),
        reviewed_mask_sha256=one.mask_sha256(entry["masks_3d"]))
    assert one.persist_metadata("seg-1") == "firestore"
    assert two.persist("seg-1") == "gcs"
    assert _stored(one)["clinician_review"]["reviewed_by"] == "dr_rev"
    assert _stored(one)["clinician_review_history"] in (None, [])


@pytest.mark.unit
def test_rc170_prb042_what_this_copy_changed_is_what_it_stores(two_instances):
    """As the region classification does: new labels and a new entry in memory, then the whole document."""
    one, two = two_instances
    assert _record(one, zone_map_seg_id="zone-1", lesion_analysis={"total_count": 1}) == "firestore"
    metadata = two.segmentations_cache["seg-1"]["metadata"]
    metadata.labels = RENAMED
    metadata.analysis_data = {"lesion_analysis": {"total_count": 9}}
    metadata.description = "described here"
    assert two.persist("seg-1") == "gcs"
    assert [label["name"] for label in _stored(one)["labels"]] == ["Background", "Renamed"]
    assert _stored(one)["description"] == "described here"
    assert _stored(one)["analysis_data"] == {"zone_map_seg_id": "zone-1", "lesion_analysis": {"total_count": 9}}
    # an entry removed here is not brought back, and what is known to be stored is what was written
    metadata.analysis_data = {"zone_map_seg_id": "zone-1"}
    assert two.persist("seg-1") == "gcs"
    assert _stored(one)["analysis_data"] == {"zone_map_seg_id": "zone-1"}


@pytest.mark.unit
def test_rc170_prb042_a_record_made_between_the_read_and_the_write_of_a_save_is_kept(two_instances):
    one, two = two_instances
    _right_before_the_write(two.db, lambda: _record(one, lesion_annotations=[dict(READING)]))
    assert two.persist("seg-1") == "gcs"
    assert _stored(one)["analysis_data"]["lesion_annotations"] == [READING]


@pytest.mark.unit
def test_rc170_prb042_a_document_that_never_stops_changing_is_not_written_over(two_instances, monkeypatch):
    one, two = two_instances
    count = iter(range(100))
    real = two.db.write_option

    def every_time(**kwargs):
        _stored(one)["description"] = f"change {next(count)}"
        two.db.times["seg-1"] += 1
        return real(**kwargs)
    monkeypatch.setattr(two.db, "write_option", every_time)
    kept = []
    monkeypatch.setattr(two, "_save_segmentation_local", lambda *a, **k: kept.append(a[0]))
    assert two.persist("seg-1") == "local" and kept == ["seg-1"]      # said to be not durable, never in silence
    assert next(count) == SegmentationService.DOCUMENT_ATTEMPTS


@pytest.mark.unit
def test_rc170_prb042_two_readings_at_the_same_time_the_second_is_refused_not_the_first_lost(two_instances):
    one, two = two_instances
    metadata = two.get_current("seg-1")["metadata"]
    metadata.analysis_data = {"lesion_annotations": [{**READING, "lesion_id": 2, "annotated_by": "u-2"}]}
    assert _record(one, lesion_annotations=[dict(READING)]) == "firestore"        # after `two` has read, before it writes
    assert two.persist_analysis("seg-1", ("lesion_annotations",)) is None
    assert _stored(one)["analysis_data"]["lesion_annotations"] == [READING]


@pytest.mark.unit
def test_rc170_prb042_and_also_when_the_first_arrives_during_the_write_of_the_second(two_instances):
    one, two = two_instances
    metadata = two.get_current("seg-1")["metadata"]
    metadata.analysis_data = {"lesion_annotations": [{**READING, "annotated_by": "u-2"}]}
    _right_before_the_write(two.db, lambda: _record(one, lesion_annotations=[dict(READING)]))
    assert two.persist_analysis("seg-1", ("lesion_annotations",)) is None
    assert _stored(one)["analysis_data"]["lesion_annotations"] == [READING]


@pytest.mark.unit
def test_rc170_prb042_a_computed_result_stored_meanwhile_does_not_refuse_a_reading(two_instances):
    one, two = two_instances
    metadata = two.get_current("seg-1")["metadata"]
    metadata.analysis_data = {"lesion_annotations": [dict(READING)]}
    _right_before_the_write(two.db, lambda: _record(one, lesion_analysis={"total_count": 1}))
    assert two.persist_analysis("seg-1", ("lesion_annotations",)) == "firestore"
    assert _stored(one)["analysis_data"] == {"lesion_analysis": {"total_count": 1}, "lesion_annotations": [READING]}
    # and the next one from the same copy is compared with what it stored itself
    metadata.analysis_data = {"lesion_annotations": [dict(READING), {**READING, "lesion_id": 2}]}
    assert two.persist_analysis("seg-1", ("lesion_annotations",)) == "firestore"


@pytest.mark.unit
def test_rc170_prb042_a_draft_confirmed_by_another_radiologist_meanwhile_is_not_signed_over(two_instances):
    one, two = two_instances
    entry = two.get_current("seg-1")            # the route starts; building its record takes some seconds
    assert _confirm_the_draft(one, "dr_first") == "firestore"
    entry["metadata"].ai_provenance = entry["metadata"].ai_provenance.model_copy(update={
        "review_status": "confirmed", "reviewed_by": "dr_second", "reviewed_at": "2026-12-26T00:01:00Z",
        "reviewed_mask_sha256": two.mask_sha256(entry["masks_3d"])})
    with pytest.raises(ConflictException):
        two.persist_metadata_fields("seg-1", ("ai_provenance",))
    assert _stored(one)["ai_provenance"]["reviewed_by"] == "dr_first"


@pytest.mark.unit
def test_rc170_prb042_a_review_confirmed_through_another_instance_is_shown_not_signed_again(
        two_instances, prb036_client):  # noqa: F811
    one, two = two_instances
    assert _confirm_the_draft(one, "dr_first") == "firestore"
    r = prb036_client(two).post("/api/v1/segmentation/seg-1/ai-review/confirm", json={
        "mask_sha256": SegmentationService.mask_sha256(two.segmentations_cache["seg-1"]["masks_3d"]),
        "drawn_labels_sha256": drawn_labels_sha256(stored_labels(LABELS)), "displayed_image_file_id": FILE})
    assert r.status_code == 200, r.text[:300]
    assert r.json()["ai_provenance"]["reviewed_by"] == "dr_first"
    assert _stored(one)["ai_provenance"]["reviewed_by"] == "dr_first"


@pytest.mark.unit
def test_rc170_prb042_the_list_and_the_opened_segmentation_say_what_is_stored(two_instances, prb036_client):  # noqa: F811
    one, two = two_instances
    one.get_current("seg-1")["metadata"].labels = RENAMED
    assert one.persist_metadata_fields("seg-1", ("labels",)) == "firestore"

    class _Doc:
        id = "seg-1"

        def to_dict(self):
            return dict(_stored(one))
    collection = two.db.collection

    def with_query(name):
        found = collection(name)
        found.where = lambda *a: type("Q", (), {"stream": lambda self: [_Doc()]})()
        return found
    two.db.collection = with_query
    listed = two.list_segmentations(file_id=FILE)              # the instance with the older copy answers; the list first:
    assert [x.name for x in listed[0].metadata.labels][1] == "Renamed" and listed[0].total_slices == D
    two.db.collection = collection                             # opening it brings that copy up to date
    assert two.segmentations_cache["seg-1"]["metadata"].labels[1].name == "Lesion"
    opened = prb036_client(two).get("/api/v1/segmentation/seg-1").json()
    assert [x["name"] for x in opened["metadata"]["labels"]][1] == "Renamed"


@pytest.mark.unit
def test_rc170_prb042_the_drawing_that_is_opened_is_the_stored_one(two_instances, prb036_client):  # noqa: F811
    """The page asks for the names of the regions and for the drawing apart: both are of the stored version."""
    one, two = two_instances
    entry = one.get_current("seg-1")
    entry["masks_3d"] = entry["masks_3d"] * 2
    entry["metadata"].labels = [*LABELS, LabelInfo(id=2, name="Juxtacortical", color="#00FF00")]
    assert one.persist("seg-1") == "gcs"                       # generation 2; the other instance has the first in memory
    r = prb036_client(two).get("/api/v1/segmentation/seg-1/mask/binary")
    assert r.status_code == 200 and r.headers["X-Mask-Generation"] == "2", r.text[:300]
    assert r.content[12:] == entry["masks_3d"].tobytes()


@pytest.mark.unit
def test_rc170_prb042_a_mask_drawn_on_the_stored_version_is_saved_with_its_labels(two_instances, prb036_client):  # noqa: F811
    """The page opened the version of one instance and its save is answered by another one, whose copy is of an earlier
    mask: the labels and the record of the regions stored with that version are kept."""
    one, two = two_instances
    entry = one.get_current("seg-1")
    entry["masks_3d"] = entry["masks_3d"] * 2
    entry["metadata"].labels = [*LABELS, LabelInfo(id=2, name="Juxtacortical", color="#00FF00")]
    assert one.persist("seg-1") == "gcs"                       # generation 2
    assert _record(one, classification={"method": "geometric"}) == "firestore"
    drawn = entry["masks_3d"].copy()
    drawn[7, 7, 7] = 2
    r = prb036_client(two).put(
        "/api/v1/segmentation/seg-1/mask/binary", headers={"If-Match": "2"},
        content=struct.pack("<III", *drawn.shape) + np.ascontiguousarray(drawn, dtype=np.uint8).tobytes())
    assert r.status_code == 200 and r.json()["durable"] is True, r.text[:300]
    assert [label["name"] for label in _stored(one)["labels"]] == ["Background", "Lesion", "Juxtacortical"]
    assert _stored(one)["analysis_data"]["classification"] == {"method": "geometric"}


@pytest.mark.unit
def test_rc170_prb042_a_copy_is_used_as_it_is_when_the_document_cannot_be_read(two_instances, monkeypatch):
    _, two = two_instances
    monkeypatch.setattr(two.db, "collection", lambda name: (_ for _ in ()).throw(RuntimeError("store down")))
    assert two.get_current("seg-1")["metadata"].labels[1].name == "Lesion"
    assert two.persist_metadata_fields("seg-1", ("labels",)) is None
