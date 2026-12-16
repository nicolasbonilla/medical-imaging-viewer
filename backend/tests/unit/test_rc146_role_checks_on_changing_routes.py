"""RC-146 (REQ-SAFE-069, HAZ-010/HAZ-011; PRB-035 F3, F8, F12): changing routes check the role; object bindings hold.

Before the fix:
- documents: any authenticated user with access to the patient could change a document's status and delete it,
  permanently too (hard_delete=true);
- segmentations: any such user could delete a segmentation (SEGMENTATION_DELETE never checked);
- studies: creating a study, a series and an upload needed no IMAGE_UPLOAD (a VIEWER could add images);
- care team: DELETE /patients/{A}/care-team/{assignment} revoked an assignment of ANY patient, only A was checked;
- websocket: an authenticated socket was served any file_id, without the image authorization of the REST routes.
"""
from tests.unit.prb035_helpers import run_async
import uuid

import pytest

from app.main import app
from app.core.container import get_document_service, get_segmentation_service, get_study_service
from app.security.resource_access import require_document_access, require_segmentation_access
from app.security.patient_access_dependency import require_patient_access
from app.api.routes import studies as studies_routes
from app.api.routes import patients as patients_routes
from app.core.exceptions import NotFoundException

from tests.unit.capa015_fakes import FakeFirestore
from tests.unit.prb035_helpers import prb035_env  # noqa: F401 — fixture

DOC = str(uuid.uuid4())
SEG = str(uuid.uuid4())
PATIENT_A = str(uuid.uuid4())
PATIENT_B = str(uuid.uuid4())


class _Recorder:
    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        async def call(*a, **k):
            self.calls.append((name, a, k))
            raise NotFoundException("stand-in")   # any reached service call ends here (404)
        return call


@pytest.fixture
def services():
    rec = {"doc": _Recorder(), "seg": _SegService(), "study": _Recorder()}
    app.dependency_overrides[get_document_service] = lambda: rec["doc"]
    app.dependency_overrides[get_segmentation_service] = lambda: rec["seg"]
    app.dependency_overrides[get_study_service] = lambda: rec["study"]
    app.dependency_overrides[require_document_access] = lambda: None
    app.dependency_overrides[require_segmentation_access] = lambda: None
    try:
        yield rec
    finally:
        for dep in (get_document_service, get_segmentation_service, get_study_service, require_document_access,
                    require_segmentation_access):
            app.dependency_overrides.pop(dep, None)


class _SegService:
    def __init__(self):
        self.deleted = []

    def delete_segmentation(self, seg_id):
        self.deleted.append(seg_id)
        return True


# ---- documents ---------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("role, expected", [("viewer", 403), ("tech", 403), ("rad", 404), ("admin", 404)])
def test_rc146_document_status_change_needs_patient_update(prb035_env, services, role, expected):
    env = prb035_env
    r = env.client.patch(f"/api/v1/documents/{DOC}", json={"status": "entered-in-error"},
                         headers=env.bearer(env.users[role]))
    assert r.status_code in ((expected,) if expected == 403 else (404, 422)), r.text
    if expected == 403:
        assert services["doc"].calls == []


@pytest.mark.parametrize("role, hard, allowed", [
    ("viewer", False, False), ("tech", False, False), ("rad", False, True), ("admin", False, True),
    ("viewer", True, False), ("tech", True, False), ("rad", True, False), ("admin", True, True),
])
def test_rc146_document_delete_needs_update_and_hard_delete_needs_an_administrator(prb035_env, services, role, hard,
                                                                                   allowed):
    env = prb035_env
    r = env.client.delete(f"/api/v1/documents/{DOC}", params={"hard_delete": str(hard).lower()},
                          headers=env.bearer(env.users[role]))
    if allowed:
        assert r.status_code == 404 and services["doc"].calls, r.text   # reached the service stand-in
    else:
        assert r.status_code == 403, r.text
        assert services["doc"].calls == [], "nothing may reach the service"


# ---- segmentations -----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("role, allowed", [("viewer", False), ("tech", False), ("rad", True), ("admin", True)])
def test_rc146_segmentation_delete_needs_segmentation_delete(prb035_env, services, role, allowed):
    env = prb035_env
    r = env.client.delete(f"/api/v1/segmentation/{SEG}", headers=env.bearer(env.users[role]))
    if allowed:
        assert r.status_code == 200 and services["seg"].deleted == [SEG], r.text
    else:
        assert r.status_code == 403 and services["seg"].deleted == [], r.text


# ---- studies -----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("method, path, body", [
    ("post", "/api/v1/studies", {"patient_id": PATIENT_A, "modality": "MR", "study_date": "2026-12-01"}),
    ("post", "/api/v1/studies/upload/init", {"study_id": str(uuid.uuid4()), "filename": "a.nii.gz",
                                             "content_type": "application/gzip", "file_size_bytes": 10}),
    ("post", "/api/v1/studies/upload/complete", {"upload_id": "u-1", "checksum_sha256": "a" * 64}),
])
def test_rc146_study_creation_and_upload_need_image_upload(prb035_env, services, monkeypatch, method, path, body):
    env = prb035_env

    async def allow(*a, **k):
        return None

    monkeypatch.setattr(studies_routes, "authorize_patient_id", allow)
    monkeypatch.setattr(studies_routes, "authorize_study_id", allow)
    monkeypatch.setattr(studies_routes.initiators, "authorize", lambda *a, **k: None)
    viewer = getattr(env.client, method)(path, json=body, headers=env.bearer(env.users["viewer"]))
    assert viewer.status_code == 403, viewer.text
    assert services["study"].calls == []
    tech = getattr(env.client, method)(path, json=body, headers=env.bearer(env.users["tech"]))
    assert tech.status_code != 403, tech.text      # past the permission check (the stand-in answers 404, or 422)


def test_rc146_series_creation_needs_image_upload(prb035_env, services):
    env = prb035_env
    study_id = str(uuid.uuid4())
    from app.security.resource_access import require_study_access
    app.dependency_overrides[require_study_access] = lambda: None
    try:
        r = env.client.post(f"/api/v1/studies/{study_id}/series", json={"study_id": study_id, "series_number": 1,
                                                                        "modality": "MR"},
                            headers=env.bearer(env.users["viewer"]))
        assert r.status_code == 403, r.text
    finally:
        app.dependency_overrides.pop(require_study_access, None)


# ---- care team ---------------------------------------------------------------------------------------------------

def _care_team(db):
    from app.services.care_team_service import CareTeamService
    svc = CareTeamService.__new__(CareTeamService)
    svc.db = db
    from app.core.firebase import Collections
    svc.collection = Collections.PATIENT_ASSIGNMENTS
    return svc


def test_rc146_care_team_revoke_only_for_the_authorized_patient():
    db = FakeFirestore()
    svc = _care_team(db)
    db.collection(svc.collection).document("asg-b").set({"patient_id": PATIENT_B, "user_id": "u", "revoked_at": None})
    with pytest.raises(NotFoundException):
        svc.revoke(assignment_id="asg-b", revoked_by="attacker", patient_id=PATIENT_A)
    assert db.docs(svc.collection)["asg-b"]["revoked_at"] is None, "an assignment of another patient is untouched"
    with pytest.raises(NotFoundException):
        svc.revoke(assignment_id="asg-b", revoked_by="attacker")          # no patient given: refused too
    svc.revoke(assignment_id="asg-b", revoked_by="owner", patient_id=PATIENT_B)
    assert db.docs(svc.collection)["asg-b"]["revoked_by"] == "owner"


def test_rc146_care_team_route_passes_the_path_patient(prb035_env):
    env = prb035_env
    seen = {}

    class _CT:
        def revoke(self, **kw):
            seen.update(kw)
            if kw.get("patient_id") != PATIENT_A:
                raise NotFoundException("Assignment not found")

    app.dependency_overrides[patients_routes.get_care_team_service] = lambda: _CT()
    app.dependency_overrides[require_patient_access] = lambda: None
    try:
        r = env.client.delete(f"/api/v1/patients/{PATIENT_A}/care-team/asg-1", headers=env.bearer(env.users["rad"]))
        assert r.status_code == 200, r.text
        assert seen["patient_id"] == PATIENT_A
    finally:
        app.dependency_overrides.pop(patients_routes.get_care_team_service, None)
        app.dependency_overrides.pop(require_patient_access, None)


# ---- websocket ---------------------------------------------------------------------------------------------------

class _Imaging:
    def __init__(self):
        self.asked = []

    async def get_slice(self, file_id, slice_index):
        self.asked.append(file_id)
        return {"data": b"", "window_center": 0, "window_width": 0}

    async def get_file_metadata(self, file_id):
        self.asked.append(file_id)
        return {}


def _ws_service(user, authorize):
    from app.services.websocket_service import WebSocketService
    svc = WebSocketService(imaging_service=_Imaging(), user=user, authorize=authorize)
    svc.errors = []

    async def _send_error(connection_id, code, message):
        svc.errors.append((code, message))

    svc._send_error = _send_error
    return svc


def test_rc146_websocket_authorizes_every_file_request(prb035_env):
    env = prb035_env
    rad = env.users["rad"]

    async def deny(file_id, user):
        raise PermissionError("not this patient")

    class _Ref:
        object_path = "patients/x/studies/y/file.nii.gz"

    async def allow(file_id, user):
        assert user.id == rad.id
        return _Ref()

    denied = _ws_service(rad, deny)
    run_async(denied._send_slice("c1", "patients/other/file.nii.gz", 3))
    run_async(denied._send_metadata("c1", "patients/other/file.nii.gz"))
    assert denied.imaging_service.asked == []
    assert denied.errors == [("NOT_FOUND", "File not found")] * 2

    anonymous = _ws_service(None, allow)
    run_async(anonymous._send_metadata("c1", "x"))
    assert anonymous.imaging_service.asked == [] and anonymous.errors == [("NOT_FOUND", "File not found")]

    allowed = _ws_service(rad, allow)
    run_async(allowed._send_metadata("c1", "raw-client-id"))
    assert allowed.imaging_service.asked == [_Ref.object_path], "served by the authorized, normalised path only"

    env.storage.users[rad.id] = rad.model_copy(update={"is_active": False})   # deactivated while connected
    later = _ws_service(rad, allow)
    run_async(later._send_metadata("c1", "raw-client-id"))
    assert later.imaging_service.asked == []
