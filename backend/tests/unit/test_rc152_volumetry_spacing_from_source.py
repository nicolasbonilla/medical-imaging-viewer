"""RC-152 (REQ-SAFE-075, RC-024, HAZ-014 / HAZ-002; PRB-036 F3): brain volumes are computed with the voxel spacing of
the segmentation's source image — never with the client's value and never with an assumed 1 mm.

Before the fix `POST /ai/volumetry/compute` used `request.voxel_spacing` (the viewer always sent [1, 1, 1]); for
[1, 1, 1] it read the stored mask's header (identity 1 mm when the source was unreadable at save time) and any failure
fell back to 1 mm in silence. A 3 mm-slice study was measured as 1 mm: every volume a third of the truth.
"""
import pytest

import app.api.routes.ai_segmentation as ai_routes
from app.main import app
from tests.unit.prb036_helpers import (  # noqa: F401  (prb036_client is a fixture)
    SourceStorage, make_service, prb036_client, seed_saved,
)


class _Volumetry:
    def __init__(self):
        self.spacings = []

    def compute_volumes(self, mask, voxel_spacing, segmentation_id, patient_age=None, patient_sex=None):
        self.spacings.append(tuple(voxel_spacing))
        return {"segmentation_id": segmentation_id, "structures": [], "total_brain_volume_ml": 0.0,
                "intracranial_volume_ml": 0.0, "processing_time_ms": 1}


@pytest.fixture
def volumetry():
    rec = _Volumetry()
    app.dependency_overrides[ai_routes.get_volumetry_service] = lambda: rec
    yield rec


@pytest.mark.unit
def test_rc152_the_source_image_spacing_is_used_and_the_client_value_ignored(prb036_client, tmp_path, volumetry):
    svc = make_service(tmp_path)
    seed_saved(svc)
    storage = SourceStorage(zooms=(1.0, 1.0, 3.0))
    r = prb036_client(svc, storage).post("/api/v1/ai/volumetry/compute",
                                         json={"segmentation_id": "seg-1", "voxel_spacing": [1, 1, 1]})
    assert r.status_code == 200, r.text[:300]
    assert storage.reads == 1
    assert volumetry.spacings == [(3.0, 1.0, 1.0)]                        # (dz, dy, dx) from the source NIfTI


@pytest.mark.unit
def test_rc152_an_unreadable_source_image_is_refused_not_measured_at_1_mm(prb036_client, tmp_path, volumetry):
    svc = make_service(tmp_path)
    seed_saved(svc)
    r = prb036_client(svc, SourceStorage(fail=True)).post("/api/v1/ai/volumetry/compute",
                                                          json={"segmentation_id": "seg-1"})
    assert r.status_code == 422, r.text[:300]
    assert r.json()["error"]["code"] == "VOXEL_SPACING_UNAVAILABLE"
    assert volumetry.spacings == []                                       # nothing computed
