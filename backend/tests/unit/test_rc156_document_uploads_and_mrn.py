"""RC-156 (REQ-SAFE-077, HAZ-009 / HAZ-010 / HAZ-027; PRB-036 F7a, F7b — pending items of PRB-035): a patient's
document is the file that was declared, once; and a refused registration does not repeat the record number.

Before the fix:
- the document upload URL had no size limit and could overwrite the object for its whole validity; completion only
  checked that an object existed, so any bytes of any size became the patient's document and could be replaced later;
- the duplicate record-number error put the record number in its message and its details.
"""
import hashlib
import uuid
from datetime import date
from types import SimpleNamespace

import pytest

import app.services.document_service_firestore as docs
from app.core.exceptions import ConflictException, ValidationException
from app.models.document_schemas import DocumentUploadInit
from app.models.patient_schemas import PatientCreate
from app.services.document_service_firestore import DocumentServiceFirestore
from app.services.patient_service_firestore import PatientServiceFirestore

BODY = b"%PDF-1.4 report of the patient"
SHA = hashlib.sha256(BODY).hexdigest()


class _Storage:
    def __init__(self, stored=BODY):
        self.stored, self.signed, self.deleted = stored, [], []

    async def generate_signed_upload_url(self, **kw):
        self.signed.append(kw)
        return SimpleNamespace(url="https://upload.invalid/x", headers={})

    async def describe_object(self, name):
        return None if self.stored is None else {"size": len(self.stored), "generation": 7}

    async def sha256_of_object(self, name, generation=None):
        return hashlib.sha256(self.stored).hexdigest()

    async def delete_file(self, name):
        self.deleted.append(name)


def _service(storage):
    svc = DocumentServiceFirestore.__new__(DocumentServiceFirestore)     # no metadata store needed here
    svc.storage, svc.db, svc._upload_sessions = storage, None, {}
    return svc


def _init(size):
    return DocumentUploadInit(patient_id=uuid.uuid4(), title="Report", category="radiology-report",
                              document_date=date(2026, 12, 1), filename="report.pdf",
                              content_type="application/pdf", file_size_bytes=size)


@pytest.mark.unit
@pytest.mark.asyncio
async def test_rc156_an_oversized_document_is_refused_before_any_url_is_signed(monkeypatch):
    monkeypatch.setattr(docs, "max_document_upload_bytes", lambda: 1000)
    storage = _Storage()
    with pytest.raises(ValidationException) as e:
        await _service(storage).init_upload(_init(1001))
    assert e.value.error_code == "UPLOAD_TOO_LARGE" and storage.signed == []


@pytest.mark.unit
@pytest.mark.asyncio
async def test_rc156_the_upload_url_accepts_only_the_declared_size_and_never_overwrites():
    storage = _Storage()
    await _service(storage).init_upload(_init(len(BODY)))
    (kw,) = storage.signed
    assert kw["max_size_bytes"] == len(BODY) and kw["forbid_overwrite"] is True


@pytest.mark.unit
@pytest.mark.asyncio
@pytest.mark.parametrize("stored, code", [(BODY + b"extra", "UPLOAD_SIZE_MISMATCH"),
                                          (BODY[::-1], "CHECKSUM_MISMATCH")])
async def test_rc156_a_stored_file_other_than_the_declared_one_is_deleted_and_refused(stored, code):
    storage = _Storage(stored)
    with pytest.raises(ValidationException) as e:
        await docs.verify_stored_document(storage, "patients/p/documents/d/v1/report.pdf", len(BODY), SHA)
    assert e.value.error_code == code
    assert storage.deleted == ["patients/p/documents/d/v1/report.pdf"]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_rc156_the_declared_file_is_accepted_and_a_missing_one_refused():
    ok = _Storage()
    await docs.verify_stored_document(ok, "obj", len(BODY), SHA.upper())
    assert ok.deleted == []
    with pytest.raises(ValidationException) as e:
        await docs.verify_stored_document(_Storage(None), "obj", len(BODY), SHA)
    assert e.value.error_code == "FILE_NOT_UPLOADED"


class _Query:
    def where(self, filter=None):
        return self

    def limit(self, n):
        return self

    def get(self):
        return [SimpleNamespace(id="existing")]


@pytest.mark.unit
@pytest.mark.asyncio
async def test_rc156_a_duplicate_record_number_is_refused_without_repeating_it():
    svc = PatientServiceFirestore.__new__(PatientServiceFirestore)
    svc.db, svc.collection = SimpleNamespace(collection=lambda name: _Query()), "patients"
    with pytest.raises(ConflictException) as e:
        await svc.create_patient(PatientCreate.model_construct(mrn="mrn-77412"))
    text = f"{e.value.message} {e.value.details}"
    assert e.value.error_code == "PATIENT_MRN_EXISTS"
    assert "77412" not in text and "MRN-77412" not in text
