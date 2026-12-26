"""PRB-041 (RC-151, REQ-SAFE-074; HAZ-008) — the region classification reaches the metadata store.

Since PRB-003 the classification record held each lesion as a list inside a list, which Firestore (Standard edition)
refuses. The classification then stayed in the memory of one server: after a restart DIS was "not evaluated" until the
regions were classified again, and every later save of that segmentation from the same server was reported as not durable.
No test saw it, because the stand-in of the store accepted everything; it now refuses what the store refuses.

Real routes and the real SegmentationService with the datastore stubbed (PRB-002: nothing reaches a store or a cloud
service).
"""
import numpy as np
import pytest

from app.services import dis_review_gate as gate
from app.services.ms_region_classifier import classify_lesions_geometric
from tests.unit.firestore_rules import refuse_what_firestore_refuses
from tests.unit.prb036_helpers import FILE, lesion_mask, make_service, prb036_client, seed_saved  # noqa: F401  (fixture)

SPACING = (3.0, 1.0, 1.0)            # that of `SourceStorage`


def _two_regions():
    """The two lesions of `lesion_mask`: the first one periventricular, the second one juxtacortical."""
    m = lesion_mask()
    m[6:8] *= 2
    return m


@pytest.fixture
def classify(prb036_client, monkeypatch):  # noqa: F811
    """classify-regions through the real route, with the regions of `_two_regions` (the classifier has its own tests)."""
    import app.api.routes.segmentation_regions as regions_route
    monkeypatch.setattr(regions_route, "prepare_geometric_image", lambda affine, native, shape: np.ones(shape, np.uint8))
    monkeypatch.setattr(regions_route, "classify_lesions_geometric", lambda mask, image, spacing: {
        "classified_mask": _two_regions(), "method": "geometric", "total_classified": 36, "processing_time_ms": 1,
        "lesions": [], "classification_summary": {}})

    def run(service):
        monkeypatch.setattr(service, "list_segmentations", lambda file_id=None, file_ids=None: [], raising=False)
        r = prb036_client(service).post("/api/v1/segmentation/seg-1/classify-regions", json={"method": "geometric"})
        assert r.status_code == 200, r.text[:300]
        return r.json()
    return run


@pytest.mark.unit
def test_rc151_prb041_the_stand_in_refuses_a_list_inside_a_list_as_the_store_does():
    from google.api_core.exceptions import InvalidArgument
    refuse_what_firestore_refuses({"a": [{"first_voxel": [1, 2, 3]}], "b": [1, 2.5, "x", None, True]})     # accepted
    for bad in ({"a": [[1, 2]]}, {"a": {"b": [1, (2, 3)]}}, {"a": [{"b": [[1]]}]}):
        with pytest.raises(InvalidArgument):
            refuse_what_firestore_refuses(bad)
    with pytest.raises(TypeError):
        refuse_what_firestore_refuses({"a": np.int64(3)})


@pytest.mark.unit
def test_rc151_prb041_the_record_of_a_classification_can_be_stored():
    mask = _two_regions()
    mask[2, 2, 2] = 2                                        # a lesion with two regions
    record = gate.classification_record(mask, SPACING)
    refuse_what_firestore_refuses(record)
    assert record["classified_lesion_regions"] == [
        {"first": 2 * 400 + 2 * 20 + 2, "voxels": 18, "region": 0},
        {"first": 6 * 400 + 12 * 20 + 12, "voxels": 18, "region": 2}]


@pytest.mark.unit
def test_rc151_prb041_what_the_classifier_returns_can_be_stored():
    """The rest of the record is the answer of the classifier (without its mask)."""
    from fastapi.encoders import jsonable_encoder
    mask = np.zeros((40, 60, 60), dtype=np.uint8)
    mask[20:23, 28:33, 28:33], mask[8:10, 10:14, 10:14] = 1, 1
    result = classify_lesions_geometric(mask, voxel_spacing=(1.0, 1.0, 1.0))
    refuse_what_firestore_refuses(jsonable_encoder({k: v for k, v in result.items() if k != "classified_mask"}))


@pytest.mark.unit
def test_rc151_prb041_after_a_restart_the_regions_are_still_classified(tmp_path, classify):
    first = make_service(tmp_path / "a")
    seed_saved(first)
    body = classify(first)
    assert body["durable"] is True and body["mask_storage"] == "gcs"
    assert "storage_warning" not in body and "regions_recorded" not in body
    kept = first.db.docs["seg-1"]["analysis_data"]["classification"]
    assert kept["classified_mask_sha256"] == body["classified_mask_sha256"]

    second = make_service(tmp_path / "b", bucket=first.gcs_bucket, db=first.db)       # the server after a restart
    entry = second.get_current("seg-1")
    state = gate.review_state(entry["metadata"], entry["masks_3d"])
    assert state["regions"]["classified"] is True and state["regions"]["lesions_valid"] is True
    assert state["reason"] == "segmentation_not_confirmed"                            # no confirmation, no result
    assert [(c["region"], c["count"]) for c in state["regions"]["dis_lesion_counts"]] == [(1, 1), (2, 1), (3, 0)]


@pytest.mark.unit
def test_rc151_prb041_a_save_after_the_classification_is_durable(tmp_path, classify):
    svc = make_service(tmp_path)
    seed_saved(svc)
    classify(svc)
    entry = svc.get_current("seg-1")
    entry["masks_3d"] = entry["masks_3d"].copy()
    entry["masks_3d"][3, 4, 4] = 0                                                    # an edit by hand
    assert svc.persist("seg-1") == "gcs"
    assert classify(svc)["durable"] is True                                           # and classifying again


@pytest.mark.unit
def test_rc151_prb041_a_record_that_could_not_be_stored_is_said(tmp_path, classify, monkeypatch):
    """The mask is saved and the store refuses the record: the answer says so (it was in the server log only)."""
    svc = make_service(tmp_path)
    seed_saved(svc)
    monkeypatch.setattr(svc, "persist_analysis", lambda *a, **k: None)
    body = classify(svc)
    assert body["durable"] is True and body["regions_recorded"] is False
    assert "could NOT be stored" in body["storage_warning"]
    kept = svc.get_current("seg-1")["metadata"].analysis_data["classification"]       # the copy of this server
    assert "storage_warning" not in kept and "regions_recorded" not in kept


@pytest.mark.unit
def test_rc151_prb041_a_copy_with_the_earlier_form_is_still_read():
    """The form before PRB-041 can only be in a local copy: Firestore never accepted it."""
    mask = _two_regions()
    record = gate.classification_record(mask, SPACING)
    record["classified_lesion_regions"] = [[r["first"], r["voxels"], r["region"]]
                                           for r in record["classified_lesion_regions"]]
    from app.models.schemas import SegmentationMetadata
    from tests.unit.test_prb003_dis_requires_confirmed_segmentation import MAGNIMS
    meta = SegmentationMetadata(file_id=FILE, labels=MAGNIMS, analysis_data={
        "classification": {"method": "msmask", **record}})
    assert gate.regions_state(meta, mask)["classified"] is True
    record["classified_lesion_regions"][0][1] += 1                                    # another lesion: not these
    assert gate.regions_state(meta, mask)["classified"] is False
