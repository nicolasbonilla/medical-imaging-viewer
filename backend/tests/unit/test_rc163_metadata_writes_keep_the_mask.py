"""RC-163 (REQ-SAFE-081, HAZ-028; PRB-037 item 12 — the open item of PRB-036 §4): changing the label table and
confirming the review of an AI draft store metadata only; they never upload the unchanged mask again.

Before the fix both routes called persist(), which uploads the mask object again: its storage generation advanced and
the clinician's next save — sent with the generation they loaded (If-Match) — was refused with 409, as RC-151 found for
the analysis routes. Real SegmentationService on the PRB-036 in-memory bucket (GCS generation semantics) and metadata
store; end to end through the real routes.
"""
import struct

import numpy as np
import pytest

from app.models.schemas import AIProvenance
from app.services.dis_review_gate import drawn_labels_sha256, stored_labels
from app.services.segmentation_service import SegmentationService
from tests.unit.prb036_helpers import (  # noqa: F401  (prb036_client is a fixture)
    FILE, LABELS, lesion_mask, make_service, prb036_client, seed_saved,
)

MASK_OBJECT = "segmentations/seg-1/masks.nii.gz"
SHA = "a" * 64


def _binary(mask):
    d, h, w = mask.shape
    return struct.pack("<III", d, h, w) + np.ascontiguousarray(mask, dtype=np.uint8).tobytes()


def _mask_uploads(bucket):
    return [name for name in bucket.uploads if name == MASK_OBJECT]


def _save_edit(client, generation):
    edited = lesion_mask()
    edited[5, 10, 10] = 1
    return client.put("/api/v1/segmentation/seg-1/mask/binary", content=_binary(edited),
                      headers={"If-Match": str(generation)})


@pytest.mark.unit
def test_rc163_changing_labels_keeps_the_mask_and_the_next_save_succeeds(prb036_client, tmp_path):
    svc = make_service(tmp_path)
    seed_saved(svc)
    bucket, db = svc.gcs_bucket, svc.db
    assert bucket.store[MASK_OBJECT][0] == 1 and len(_mask_uploads(bucket)) == 1
    client = prb036_client(svc)

    labels = [lab.model_dump(mode="json") for lab in LABELS]
    labels[1]["name"] = "Lesion (renamed)"
    r = client.put("/api/v1/segmentation/seg-1/labels", json=labels)
    assert r.status_code == 200, r.text[:300]
    assert len(_mask_uploads(bucket)) == 1 and bucket.store[MASK_OBJECT][0] == 1     # the mask object untouched
    kind, _doc, fields = db.writes[-1]
    assert kind == "update" and "labels" in fields and "modified_at" in fields
    assert db.docs["seg-1"]["labels"][1]["name"] == "Lesion (renamed)"

    r = _save_edit(client, 1)                                       # the generation the clinician loaded
    assert r.status_code == 200, r.text[:300]
    assert bucket.store[MASK_OBJECT][0] == 2


@pytest.mark.unit
def test_rc163_confirming_an_ai_draft_keeps_the_mask_and_the_next_save_succeeds(prb036_client, tmp_path):
    svc = make_service(tmp_path)
    entry = seed_saved(svc)
    entry["metadata"].ai_provenance = AIProvenance(
        kind="ai_draft", model_name="FLAMeS", model_version="v2.0", model_sha256=SHA, fold=0,
        source_checkpoint_sha256=SHA, pipeline_version="p", runtime="r", generated_at="2026-12-15T10:00:00.000Z",
        lesion_count=2, annotated_voxels=int(entry["masks_3d"].astype(bool).sum()), review_status="unreviewed",
        sequence_evidence="clinician")
    assert svc.persist("seg-1") == "gcs"                            # stored as an AI draft (generation 2)
    svc.list_segmentations = lambda file_id=None, file_ids=None: []
    bucket, db = svc.gcs_bucket, svc.db
    assert bucket.store[MASK_OBJECT][0] == 2
    client = prb036_client(svc)

    r = client.post("/api/v1/segmentation/seg-1/ai-review/confirm", json={
        "mask_sha256": SegmentationService.mask_sha256(entry["masks_3d"]),
        "drawn_labels_sha256": drawn_labels_sha256(stored_labels(LABELS)),
        "displayed_image_file_id": FILE})
    assert r.status_code == 200, r.text[:300]
    assert r.json()["ai_provenance"]["review_status"] == "confirmed"
    assert len(_mask_uploads(bucket)) == 2 and bucket.store[MASK_OBJECT][0] == 2     # the mask object untouched
    assert db.docs["seg-1"]["ai_provenance"]["review_status"] == "confirmed"

    r = _save_edit(client, 2)
    assert r.status_code == 200, r.text[:300]
    assert bucket.store[MASK_OBJECT][0] == 3


@pytest.mark.unit
def test_rc163_a_label_change_that_was_not_stored_is_reported_and_not_kept(prb036_client, tmp_path, monkeypatch):
    svc = make_service(tmp_path)
    seed_saved(svc)
    monkeypatch.setattr(svc, "persist_metadata_fields", lambda *a, **k: None)
    labels = [lab.model_dump(mode="json") for lab in LABELS]
    labels[1]["name"] = "Other"
    r = prb036_client(svc).put("/api/v1/segmentation/seg-1/labels", json=labels)
    assert r.status_code == 503 and "could not be saved" in r.text
    assert svc.db.docs["seg-1"]["labels"][1]["name"] == "Lesion"


@pytest.mark.unit
def test_rc163_labels_over_a_mask_another_session_replaced_are_refused(prb036_client, tmp_path):
    a = make_service(tmp_path / "a")
    seed_saved(a)
    b = make_service(tmp_path / "b", bucket=a.gcs_bucket, db=a.db)        # another instance saves a newer mask
    b.get_loaded("seg-1")["masks_3d"] = lesion_mask() * 0
    assert b.persist("seg-1") == "gcs"
    labels = [lab.model_dump(mode="json") for lab in LABELS]
    labels[1]["name"] = "Stale"
    r = prb036_client(a).put("/api/v1/segmentation/seg-1/labels", json=labels)
    assert r.status_code == 409
    assert a.db.docs["seg-1"]["labels"][1]["name"] == "Lesion"
