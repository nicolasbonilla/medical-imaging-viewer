"""RC-151 (REQ-SAFE-074, HAZ-028; PRB-036 F2, F6a, F6d, F6e, F6f): looking at a segmentation never changes it, a save
is reported for what it is, and an analysis is computed on the stored version.

Before the fix:
- opening the lesion analysis or the DIS assessment, recording lesion readings or longitudinal decisions and
  propagating a zone map called persist(), which uploaded the unchanged mask again: its storage generation advanced
  and the clinician's next save — sent with the generation they loaded (If-Match) — was refused with 409;
- each instance analysed its own in-memory copy, also after another instance had stored a newer mask;
- the local backup was written as `<image name>_seg.nii.gz` and read as `<segmentation id>*_seg.nii.gz` — never;
- generate-zone-map deleted the stored zone maps although the new one reached only the local copy;
- classify-regions ignored whether the classified mask was stored durably and then stored its analysis anyway.
Real SegmentationService on an in-memory bucket with GCS generation semantics and an in-memory metadata store.
"""
import struct

import numpy as np
import pytest

import app.api.routes.segmentation_regions as regions_route
from app.models.schemas import SegmentationMetadata
from app.services.dis_review_gate import footprint_sha256
from app.services.ms_region_classifier import ZONE_MAP_DESCRIPTION
from tests.unit.prb036_helpers import (  # noqa: F401  (prb036_client is a fixture)
    FILE, LABELS, FakeRegionSeg, SourceStorage, lesion_mask, make_service, prb036_client, seed_saved,
)

MASK_OBJECT = "segmentations/seg-1/masks.nii.gz"


def _binary(mask):
    d, h, w = mask.shape
    return struct.pack("<III", d, h, w) + np.ascontiguousarray(mask, dtype=np.uint8).tobytes()


@pytest.mark.unit
def test_rc151_opening_the_lesion_analysis_does_not_rewrite_the_mask_and_the_next_save_succeeds(
        prb036_client, tmp_path):
    svc = make_service(tmp_path)
    seed_saved(svc)
    bucket, db = svc.gcs_bucket, svc.db
    assert bucket.store[MASK_OBJECT][0] == 1 and len(bucket.uploads) == 1
    client = prb036_client(svc)

    r = client.get("/api/v1/segmentation/seg-1/lesion-analysis")
    assert r.status_code == 200, r.text[:300]
    assert r.json()["total_count"] == 2
    assert len(bucket.uploads) == 1 and bucket.store[MASK_OBJECT][0] == 1        # the mask object untouched
    kind, _doc, fields = db.writes[-1]
    assert kind == "update" and set(fields) == {"analysis_data.lesion_analysis",
                                               "analysis_data.analysis_mask_modified_at",
                                               "analysis_data.analysis_mask_sha256"}     # PRB-045
    assert db.docs["seg-1"]["analysis_data"]["lesion_analysis"]["total_count"] == 2

    # the clinician saves an edit with the generation they loaded (1): accepted, not 409
    edited = lesion_mask()
    edited[5, 10, 10] = 1
    r = client.put("/api/v1/segmentation/seg-1/mask/binary", content=_binary(edited), headers={"If-Match": "1"})
    assert r.status_code == 200, r.text[:300]
    assert r.json()["durable"] is True and bucket.store[MASK_OBJECT][0] == 2


@pytest.mark.unit
def test_rc151_recording_lesion_readings_does_not_rewrite_the_mask(prb036_client, tmp_path):
    svc = make_service(tmp_path)
    seed_saved(svc)
    r = prb036_client(svc).post("/api/v1/segmentation/seg-1/lesion-annotations", json={
        "lesion_footprint_sha256": footprint_sha256(lesion_mask()),
        "annotations": [{"lesion_id": 1, "cvs_status": "positive", "prl_status": None}]})
    assert r.status_code == 200, r.text[:300]
    assert len(svc.gcs_bucket.uploads) == 1 and svc.gcs_bucket.store[MASK_OBJECT][0] == 1
    stored = svc.db.docs["seg-1"]["analysis_data"]["lesion_annotations"]
    assert stored[0]["cvs_status"] == "positive"


@pytest.mark.unit
def test_rc151_a_reading_that_was_not_stored_is_reported(prb036_client, tmp_path, monkeypatch):
    svc = make_service(tmp_path)
    seed_saved(svc)
    monkeypatch.setattr(svc, "persist_analysis", lambda *a, **k: None)
    r = prb036_client(svc).post("/api/v1/segmentation/seg-1/lesion-annotations", json={
        "lesion_footprint_sha256": footprint_sha256(lesion_mask()),
        "annotations": [{"lesion_id": 1, "cvs_status": "positive", "prl_status": None}]})
    assert r.status_code == 503 and "could not be saved" in r.text


@pytest.mark.unit
def test_rc151_an_analysis_of_an_older_mask_is_not_stored(tmp_path):
    a = make_service(tmp_path / "a")
    seed_saved(a)
    b = make_service(tmp_path / "b", bucket=a.gcs_bucket, db=a.db)      # another instance
    entry = b.get_loaded("seg-1")
    entry["masks_3d"] = lesion_mask() * 0
    assert b.persist("seg-1") == "gcs"                                   # generation 2
    a.segmentations_cache["seg-1"]["metadata"].analysis_data = {"lesion_analysis": {"total_count": 2}}
    writes = len(a.db.writes)
    assert a.persist_analysis("seg-1", ("lesion_analysis",)) is None
    assert len(a.db.writes) == writes


@pytest.mark.unit
def test_rc151_the_analysis_routes_read_the_stored_version(tmp_path):
    a = make_service(tmp_path / "a")
    seed_saved(a)
    b = make_service(tmp_path / "b", bucket=a.gcs_bucket, db=a.db)
    newer = lesion_mask()
    newer[6:8, 12:15, 12:15] = 0                                         # one lesion removed elsewhere
    b.get_loaded("seg-1")["masks_3d"] = newer
    assert b.persist("seg-1") == "gcs"
    assert int(a.get_loaded("seg-1")["masks_3d"].sum()) == 36            # the stale copy (unchanged accessor)
    current = a.get_current("seg-1")
    assert np.array_equal(current["masks_3d"], newer) and a.get_generation("seg-1") == 2


@pytest.mark.unit
def test_rc151_the_local_backup_is_read_back(tmp_path):
    svc = make_service(tmp_path)
    mask = lesion_mask()
    meta = SegmentationMetadata(file_id=FILE, labels=LABELS)
    svc._save_segmentation_local("seg-9", mask, meta, "nifti")
    assert (tmp_path / "seg-9_seg.nii.gz").exists()

    class _Down:
        def collection(self, name):
            raise ConnectionError("metadata store unreachable")

    other = make_service(tmp_path, db=_Down())
    assert other._load_segmentation("seg-9") is True
    assert np.array_equal(other.segmentations_cache["seg-9"]["masks_3d"], mask)


def _zone_map_route(monkeypatch):
    async def allow(*a, **k):
        return None
    small = np.zeros((10, 20, 20), np.uint8)
    small[2:8, 2:18, 2:18] = 4
    monkeypatch.setattr(regions_route, "authorize_file_scope", allow)
    monkeypatch.setattr(regions_route, "_patient_service", lambda: None)
    monkeypatch.setattr(regions_route, "_care_team_service", lambda: None)
    monkeypatch.setattr(regions_route, "looks_like_freesurfer_parcellation", lambda *a, **k: True)
    monkeypatch.setattr(regions_route, "generate_zone_map", lambda parc, spacing: {
        "zone_mask": small, "zone_stats": {}, "total_brain_voxels": int(small.astype(bool).sum()),
        "processing_time_ms": 1})


@pytest.mark.unit
def test_rc151_old_zone_maps_are_kept_when_the_new_one_is_not_durable(prb036_client, monkeypatch):
    _zone_map_route(monkeypatch)
    seg = FakeRegionSeg({"parc": np.ones((10, 20, 20), np.uint8), "old": np.zeros((10, 20, 20), np.uint8),
                         "les": lesion_mask()},
                        meta={"old": {"description": ZONE_MAP_DESCRIPTION}}, tiers={"zone-new": "local"})
    r = prb036_client(seg, SourceStorage()).post("/api/v1/segmentation/generate-zone-map",
                                                json={"file_id": FILE, "parcellation_id": "parc"})
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert body["durable"] is False and "NOT saved durably" in body["storage_warning"]
    assert seg.deleted == []                                             # the stored zone maps are kept
    assert seg.analysis_writes == []                                     # nothing points at the temporary one


@pytest.mark.unit
def test_rc151_a_durable_zone_map_replaces_the_old_one_without_rewriting_lesion_masks(prb036_client, monkeypatch):
    _zone_map_route(monkeypatch)
    seg = FakeRegionSeg({"parc": np.ones((10, 20, 20), np.uint8), "old": np.zeros((10, 20, 20), np.uint8),
                         "les": lesion_mask()}, meta={"old": {"description": ZONE_MAP_DESCRIPTION}})
    r = prb036_client(seg, SourceStorage()).post("/api/v1/segmentation/generate-zone-map",
                                                json={"file_id": FILE, "parcellation_id": "parc"})
    assert r.status_code == 200, r.text[:300]
    assert r.json()["durable"] is True and seg.deleted == ["old"]
    assert ("les", ("zone_map_seg_id",)) in seg.analysis_writes
    assert seg.persisted == ["zone-new"]                                 # only the new zone map's mask is saved


def _classify(monkeypatch, client):
    def by_parcellation(lesion, parc, spacing):
        classified = (lesion > 0).astype(np.uint8) * 1
        return {"classified_mask": classified, "method": "parcellation", "lesions": [], "total_classified": 2,
                "classification_summary": {}, "processing_time_ms": 1}
    monkeypatch.setattr(regions_route, "looks_like_freesurfer_parcellation",
                        lambda labels, desc, foreground_ml=None: desc == "parc")
    monkeypatch.setattr(regions_route, "classify_lesions_with_parcellation", by_parcellation)
    return client.post("/api/v1/segmentation/les/classify-regions", json={"method": "parcellation",
                                                                         "parcellation_id": "parc"})


@pytest.mark.unit
def test_rc151_classification_says_when_the_mask_was_not_stored_durably(prb036_client, monkeypatch):
    seg = FakeRegionSeg({"les": lesion_mask(), "parc": np.ones((10, 20, 20), np.uint8)},
                        meta={"parc": {"description": "parc"}}, tiers={"les": "local"})
    r = _classify(monkeypatch, prb036_client(seg, SourceStorage()))
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert body["durable"] is False and body["mask_storage"] == "local"
    assert "NOT saved durably" in body["storage_warning"]
    assert seg.analysis_writes == []                                     # no region record for an unstored mask


@pytest.mark.unit
def test_rc151_a_durable_classification_stores_its_analysis_in_the_metadata_only(prb036_client, monkeypatch):
    seg = FakeRegionSeg({"les": lesion_mask(), "parc": np.ones((10, 20, 20), np.uint8)},
                        meta={"parc": {"description": "parc"}})
    r = _classify(monkeypatch, prb036_client(seg, SourceStorage()))
    assert r.status_code == 200, r.text[:300]
    assert r.json()["durable"] is True and "storage_warning" not in r.json()
    assert seg.persisted == ["les"]                                      # the classified mask, once
    assert seg.analysis_writes == [("les", ("classification", "lesion_analysis", "dis_assessment",
                                            "analysis_mask_modified_at", "analysis_mask_sha256"))]
