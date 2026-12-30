"""PRB-042 (OPEN — HAZ-028, REQ-SAFE-074): what a radiologist records as single fields of the metadata document can be lost
between two instances of the server.

The published server runs on up to five instances (cloudbuild.yaml), each with its own copy of a segmentation. Before it is
used, the copy is compared with the stored one by the version of the mask object only (RC-151); a reading, a decision on a
follow-up or the review of an AI draft does not change that version. Since PRB-040 the confirmation of dissemination in space
is read again from the store (`_take_stored_review`); these records are not.

Each test says what must hold and is a strict xfail: it fails today, and the suite says so when the problem is corrected
(the marker is then removed). Offline (PRB-002).
"""
import numpy as np
import pytest

from app.models.schemas import AIProvenance, SegmentationMetadata
from tests.unit.prb036_helpers import D, FILE, H, LABELS, W, make_service

OPEN = pytest.mark.xfail(strict=True, raises=AssertionError,
                         reason="PRB-042, open: only the DIS confirmation is read again from the store")
READING = {"lesion_id": 1, "cvs_status": "positive", "prl_status": None, "annotated_by": "u-1",
           "annotated_at": "2026-12-26T00:00:00", "notes": None}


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


def _record_a_reading(service):
    metadata = service.get_current("seg-1")["metadata"]
    metadata.analysis_data = {**(metadata.analysis_data or {}), "lesion_annotations": [dict(READING)]}
    assert service.persist_analysis("seg-1", ("lesion_annotations",)) == "firestore"
    assert service.db.docs["seg-1"]["analysis_data"]["lesion_annotations"] == [READING]


@OPEN
@pytest.mark.unit
def test_prb042_a_save_through_an_older_copy_keeps_a_reading_stored_meanwhile(two_instances):
    one, two = two_instances
    _record_a_reading(one)
    assert two.persist("seg-1") == "gcs"                       # the same mask: the whole document is written
    assert ((one.db.docs["seg-1"].get("analysis_data") or {}).get("lesion_annotations")) == [READING]


@OPEN
@pytest.mark.unit
def test_prb042_a_reading_recorded_through_another_instance_is_there_before_the_next_one_is_added(two_instances):
    one, two = two_instances
    _record_a_reading(one)
    analysis = two.get_current("seg-1")["metadata"].analysis_data or {}      # what the route adds its readings to
    assert analysis.get("lesion_annotations") == [READING]


@OPEN
@pytest.mark.unit
def test_prb042_a_save_through_an_older_copy_keeps_the_review_of_the_ai_draft(two_instances):
    one, two = two_instances
    entry = one.get_loaded("seg-1")
    entry["metadata"].ai_provenance = entry["metadata"].ai_provenance.model_copy(update={
        "review_status": "confirmed", "reviewed_by": "dr_rev", "reviewed_at": "2026-12-26T00:00:00Z",
        "reviewed_mask_sha256": one.mask_sha256(entry["masks_3d"])})
    assert one.persist_metadata_fields("seg-1", ("ai_provenance",)) == "firestore"
    assert two.persist("seg-1") == "gcs"                       # the same mask: that review still holds
    assert one.db.docs["seg-1"]["ai_provenance"]["review_status"] == "confirmed"
