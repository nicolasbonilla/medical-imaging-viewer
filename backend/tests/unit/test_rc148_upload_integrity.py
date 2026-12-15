"""RC-148 (REQ-SAFE-071, HAZ-010/HAZ-027; PRB-035 F5): an uploaded image is what was declared, and stays so.

Before the fix:
- the signed upload URL had no size limit and could overwrite the object for its whole validity (60 min): the file
  could be replaced AFTER the completion step had accepted it;
- completion only checked that an object existed: any bytes of any size were registered as an image, and the SHA-256
  compared was only the client's own claim against itself;
- the object name took whatever extension the client's file name had.
Stand-ins only: a fake storage service and a fake signing blob; nothing reaches Cloud Storage.
"""
from tests.unit.prb035_helpers import run_async
import gzip
import hashlib
import struct
import uuid
from datetime import datetime, timedelta

import pytest

from app.core.exceptions import ValidationException
from app.services import study_service_firestore as ssf
from app.services import storage_service as sts


def _nifti1(extra: bytes = b"\0" * 64) -> bytes:
    hdr = bytearray(348)
    hdr[0:4] = struct.pack("<i", 348)
    hdr[344:348] = b"n+1\0"
    return bytes(hdr) + b"\0" * 4 + extra


def _dicom() -> bytes:
    return b"\0" * 128 + b"DICM" + b"\x02\x00\x00\x00" * 8


class FakeStorage:
    """IStorageService stand-in holding objects in memory."""

    def __init__(self, objects=None):
        self.objects = dict(objects or {})
        self.deleted = []
        self.signed = []

    async def generate_signed_upload_url(self, object_name, content_type, expiration_minutes=60,
                                         max_size_bytes=None, forbid_overwrite=False):
        self.signed.append(dict(object_name=object_name, max_size_bytes=max_size_bytes,
                                forbid_overwrite=forbid_overwrite))
        from app.core.interfaces.storage_interface import SignedUrl
        return SignedUrl(url="https://signed.example/" + object_name, expires_at=datetime.utcnow(), method="PUT",
                         headers=sts.upload_condition_headers(max_size_bytes, forbid_overwrite))

    async def describe_object(self, name, bucket_name=None):
        data = self.objects.get(name)
        return None if data is None else {"size": len(data), "crc32c": "c", "md5_hash": "m", "generation": 7}

    async def read_object_head(self, name, length, generation=None, bucket_name=None):
        return self.objects[name][:length]

    async def sha256_of_object(self, name, generation=None, bucket_name=None):
        return hashlib.sha256(self.objects[name]).hexdigest()

    async def delete_file(self, name, bucket_name=None):
        self.deleted.append(name)
        self.objects.pop(name, None)
        return True

    async def file_exists(self, name, bucket_name=None):
        return name in self.objects


def _verify(storage, name, filename, size, sha):
    return run_async(ssf.verify_stored_upload(storage, name, filename, size, sha))


# ---- signed URL conditions ---------------------------------------------------------------------------------------

def test_rc148_signed_conditions_limit_size_and_forbid_overwrite():
    h = sts.upload_condition_headers(1234, True)
    assert h == {"x-goog-content-length-range": "0,1234", "x-goog-if-generation-match": "0"}
    with pytest.raises(ValueError):
        sts.upload_condition_headers(0, True)


def test_rc148_the_signing_call_carries_the_conditions(monkeypatch):
    seen = {}

    class _Blob:
        def generate_signed_url(self, **kw):
            seen.update(kw)
            return "https://signed.example/x"

    class _Bucket:
        def blob(self, name):
            return _Blob()

    class _Client:
        def bucket(self, name):
            return _Bucket()

    svc = sts.GCSStorageService.__new__(sts.GCSStorageService)
    svc._service_account_email = None
    svc._credentials = None
    monkeypatch.setattr(svc, "_get_client", lambda: _Client())

    async def run_sync(fn, *a, **k):
        return fn(*a, **k)

    monkeypatch.setattr(svc, "_run_sync", run_sync)
    url = run_async(svc.generate_signed_upload_url("patients/p/x.nii", "application/x-nifti",
                                                     max_size_bytes=500, forbid_overwrite=True))
    assert seen["headers"] == {"x-goog-content-length-range": "0,500", "x-goog-if-generation-match": "0"}
    assert url.headers == seen["headers"], "the client receives exactly the signed headers to send"


# ---- completion reads back what was stored -----------------------------------------------------------------------

@pytest.mark.parametrize("filename, data", [("brain.nii", _nifti1()), ("brain.nii.gz", gzip.compress(_nifti1())),
                                            ("img.dcm", _dicom()), ("IMG.DICOM", _dicom())])
def test_rc148_a_true_image_passes(filename, data):
    st = FakeStorage({"o": data})
    info = _verify(st, "o", filename, len(data), hashlib.sha256(data).hexdigest())
    assert info["generation"] == 7 and st.deleted == []


@pytest.mark.parametrize("filename, data, why", [
    ("brain.nii", b"MZ\x90\x00" + b"\0" * 400, "an executable named .nii"),
    ("brain.nii.gz", gzip.compress(b"not a nifti header" * 40), "gzip that does not hold a NIfTI"),
    ("brain.nii.gz", _nifti1(), "a .nii.gz that is not gzip"),
    ("img.dcm", b"\0" * 200, "a .dcm without DICM at 128"),
])
def test_rc148_content_that_is_not_the_declared_kind_is_refused_and_deleted(filename, data, why):
    st = FakeStorage({"o": data})
    with pytest.raises(ValidationException) as e:
        _verify(st, "o", filename, len(data), hashlib.sha256(data).hexdigest())
    assert e.value.error_code == "UPLOAD_CONTENT_MISMATCH", why
    assert st.deleted == ["o"]


def test_rc148_size_and_checksum_are_read_from_the_storage_not_trusted():
    data = _nifti1()
    st = FakeStorage({"o": data})
    with pytest.raises(ValidationException) as e:
        _verify(st, "o", "a.nii", len(data) + 1, hashlib.sha256(data).hexdigest())
    assert e.value.error_code == "UPLOAD_SIZE_MISMATCH"
    st = FakeStorage({"o": data})
    with pytest.raises(ValidationException) as e:
        _verify(st, "o", "a.nii", len(data), "0" * 64)          # the client's claim does not match the bytes
    assert e.value.error_code == "CHECKSUM_MISMATCH" and st.deleted == ["o"]
    with pytest.raises(ValidationException) as e:
        _verify(FakeStorage(), "missing", "a.nii", 1, "0" * 64)
    assert e.value.error_code == "FILE_NOT_UPLOADED"


# ---- allow-listed extensions -------------------------------------------------------------------------------------

@pytest.mark.parametrize("name, kind", [("a.nii", "nifti"), ("A.NII.GZ", "nifti_gz"), ("x.dcm", "dicom"),
                                        ("x.dicom", "dicom"), ("x.exe", None), ("x.gz", None), ("x.nii.zip", None),
                                        ("noext", None), ("x.html", None), ("x.nii.gz.exe", None)])
def test_rc148_only_allow_listed_extensions(name, kind):
    assert ssf.upload_kind(name) == kind


def test_rc148_object_names_never_carry_a_client_chosen_extension():
    svc = ssf.StudyServiceFirestore.__new__(ssf.StudyServiceFirestore)
    iid = uuid.uuid4()
    assert svc._build_instance_path("s", iid, "evil.html") == f"s/{iid}"
    assert svc._build_instance_path("s", iid, "brain.nii.gz") == f"s/{iid}.gz"
    assert svc._build_instance_path("s", iid, "brain.nii") == f"s/{iid}.nii"
    assert svc._build_instance_path("s", iid, "img.DCM") == f"s/{iid}.dcm"


class _FakeDb:
    """Enough of Firestore for init_upload / complete_upload."""

    def __init__(self, data):
        self.data = data

    def collection(self, name):
        return _FakeColl(self, (name,))


class _FakeColl:
    def __init__(self, db, path):
        self.db, self.path = db, path

    def document(self, key):
        return _FakeDoc(self.db, self.path + (key,))

    def where(self, *a, **k):
        return self

    def limit(self, n):
        return self

    def get(self):
        return [_Snap(k, v) for k, v in self.db.data.items() if k[:-1] == self.path]


class _Snap:
    def __init__(self, key, value):
        self.id, self._v = key[-1], value
        self.exists = value is not None

    def to_dict(self):
        return dict(self._v) if self._v is not None else None


class _FakeDoc:
    def __init__(self, db, path):
        self.db, self.path = db, path

    def get(self):
        return _Snap(self.path, self.db.data.get(self.path))

    def set(self, value, merge=False):
        self.db.data[self.path] = dict(value)

    def update(self, value):
        self.db.data.setdefault(self.path, {}).update(value)

    def delete(self):
        self.db.data.pop(self.path, None)

    def collection(self, name):
        return _FakeColl(self.db, self.path + (name,))


def _service(storage, data):
    svc = ssf.StudyServiceFirestore.__new__(ssf.StudyServiceFirestore)
    svc.db = _FakeDb(data)
    svc.storage = storage
    return svc


def test_rc148_init_refuses_other_kinds_and_signs_size_and_no_overwrite():
    from app.models.study_schemas import UploadInitRequest
    study_id = uuid.uuid4()
    series_id = str(uuid.uuid4())
    data = {("studies", str(study_id)): {"modality": "MR"},
            ("studies", str(study_id), "series", series_id): {"id": series_id, "series_number": 1,
                                                              "gcs_path": "patients/p/studies/s/series/x"}}
    st = FakeStorage()
    svc = _service(st, data)
    with pytest.raises(ValidationException) as e:
        run_async(svc.init_upload(UploadInitRequest(study_id=study_id, filename="a.exe", content_type="x",
                                                      file_size_bytes=10)))
    assert e.value.error_code == "UPLOAD_TYPE_NOT_ALLOWED" and st.signed == []
    res = run_async(svc.init_upload(UploadInitRequest(study_id=study_id, filename="a.nii.gz",
                                                        content_type="application/gzip", file_size_bytes=4321)))
    assert st.signed[-1]["max_size_bytes"] == 4321 and st.signed[-1]["forbid_overwrite"] is True
    assert res.headers["x-goog-content-length-range"] == "0,4321"
    assert res.headers["x-goog-if-generation-match"] == "0"


def test_rc148_complete_registers_only_a_verified_object():
    from app.models.study_schemas import UploadCompleteRequest
    good = gzip.compress(_nifti1())
    sid, ser, iid = str(uuid.uuid4()), str(uuid.uuid4()), str(uuid.uuid4())
    session = {"upload_id": "u1", "study_id": sid, "series_id": ser, "instance_id": iid, "gcs_object_name": "o",
               "filename": "a.nii.gz", "content_type": "application/gzip", "file_size_bytes": len(good),
               "expected_checksum": None, "expires_at": (datetime.utcnow() + timedelta(minutes=5)).isoformat()}
    for stored, ok in ((b"\x1f\x8b" + b"junk" * 10, False), (good, True)):
        data = {("upload_sessions", "u1"): dict(session, file_size_bytes=len(stored))}
        st = FakeStorage({"o": stored})
        svc = _service(st, data)
        req = UploadCompleteRequest(upload_id="u1", checksum_sha256=hashlib.sha256(stored).hexdigest())
        if ok:
            run_async(svc.complete_upload(req))
            inst = data[("studies", sid, "series", ser, "instances", iid)]
            assert inst["gcs_generation"] == 7
        else:
            with pytest.raises(ValidationException):
                run_async(svc.complete_upload(req))
            assert not any(k[-2:-1] == ("instances",) for k in data), "nothing registered"
