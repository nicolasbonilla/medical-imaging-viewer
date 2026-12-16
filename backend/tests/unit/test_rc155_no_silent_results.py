"""RC-155 (REQ-SAFE-075, HAZ-004 / HAZ-005; PRB-036 F6b, F6c): no "nothing found" for an image nobody analysed, and
no region from a zone map that does not belong to the lesion mask.

Before the fix:
- `POST /ai/anomaly/detect` answered 200 with an empty anomaly list (no model exists: nothing was analysed);
- the LST-AI zone path ran BEFORE the parcellation, never compared the grids, labelled voxel by voxel, and put every
  lesion outside the zones in Deep White Matter without saying so.
"""
from types import SimpleNamespace

import numpy as np
import pytest

import app.api.routes.ai_segmentation as ai_routes
import app.api.routes.segmentation_regions as regions_route
from app.main import app
from app.services.ai_segmentation_service import AISegmentationService
from tests.unit.prb036_helpers import (  # noqa: F401  (prb036_client is a fixture)
    FILE, FakeRegionSeg, SourceStorage, lesion_mask, make_service, prb036_client,
)


@pytest.mark.unit
def test_rc155_anomaly_detection_answers_not_available(prb036_client, tmp_path, monkeypatch):
    async def image_ref(file_id, user):
        return SimpleNamespace(object_path=FILE)
    monkeypatch.setattr(ai_routes, "require_imaging_access", image_ref)
    client = prb036_client(make_service(tmp_path))
    app.dependency_overrides[ai_routes.get_ai_service] = lambda: AISegmentationService()
    r = client.post("/api/v1/ai/anomaly/detect", json={"file_id": FILE, "sensitivity": "medium"})
    assert r.status_code == 501, r.text[:300]
    assert "not available" in r.json()["error"]["message"]
    assert "anomalies" not in r.json()


def _zones(shape=(10, 20, 20)):
    z = np.zeros(shape, np.uint8)
    z[2:4, 2:5, 2:5] = 2                         # a Juxtacortical zone under the first lesion only
    return z


LST = {"lst": {"validation_source": "lst-ai v1.2"}}


@pytest.mark.unit
def test_rc155_an_lst_ai_zone_map_on_another_grid_is_refused(prb036_client):
    seg = FakeRegionSeg({"les": lesion_mask(), "lst": _zones((12, 20, 20))}, meta=LST)
    r = prb036_client(seg, SourceStorage()).post("/api/v1/segmentation/les/classify-regions",
                                                json={"method": "lst-ai"})
    assert r.status_code == 422, r.text[:300]
    assert "another voxel grid" in r.json()["error"]["message"]
    assert seg.persisted == []                                            # the lesion mask was not rewritten


@pytest.mark.unit
def test_rc155_a_lesion_outside_every_lst_ai_zone_is_flagged(prb036_client):
    seg = FakeRegionSeg({"les": lesion_mask(), "lst": _zones()}, meta=LST)
    r = prb036_client(seg, SourceStorage()).post("/api/v1/segmentation/les/classify-regions",
                                                json={"method": "lst-ai"})
    assert r.status_code == 200, r.text[:300]
    body = r.json()
    assert body["method"] == "lst-ai" and body["zone_source_segmentation_id"] == "lst"
    assert body["lesions_without_zone_coverage"] == 1 and "no zone coverage" in body["zone_coverage_note"]
    flagged = [les for les in body["lesions"] if les.get("zone_coverage") == "none"]
    assert len(flagged) == 1 and len(body["lesions"]) == 2


@pytest.mark.unit
def test_rc155_the_parcellation_of_the_image_comes_before_lst_ai_zones(prb036_client, monkeypatch):
    seg = FakeRegionSeg({"les": lesion_mask(), "lst": _zones(), "parc": np.ones((10, 20, 20), np.uint8)},
                        meta={**LST, "parc": {"description": "parc"}})
    monkeypatch.setattr(regions_route, "looks_like_freesurfer_parcellation",
                        lambda labels, desc, foreground_ml=None: desc == "parc")
    monkeypatch.setattr(regions_route, "classify_lesions_with_parcellation", lambda les, parc, sp: {
        "classified_mask": (les > 0).astype(np.uint8), "method": "parcellation", "lesions": [],
        "total_classified": 2, "classification_summary": {}, "processing_time_ms": 1})
    r = prb036_client(seg, SourceStorage()).post("/api/v1/segmentation/les/classify-regions",
                                                json={"method": "auto", "parcellation_id": "parc"})
    assert r.status_code == 200, r.text[:300]
    assert r.json()["method"] == "parcellation"
