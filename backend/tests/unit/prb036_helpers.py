"""Shared stand-ins for the PRB-036 risk-control tests (RC-150 .. RC-156).

Everything is in memory: a storage bucket that keeps object generations exactly as Google Cloud Storage does
(`if_generation_match`, `get_blob`), a metadata store with whole-document `set` and field `update` (dotted paths into
maps, as Firestore), the source image as NIfTI bytes with real voxel sizes, and the real SegmentationService on top.
Nothing reaches a cloud service (PRB-002 guard in tests/conftest.py stays in force).
"""
from __future__ import annotations

from datetime import datetime

import nibabel as nib
import numpy as np
import pytest
from fastapi.testclient import TestClient
from google.api_core.exceptions import PreconditionFailed

from app.main import app
from app.core import container
from app.models.schemas import LabelInfo, SegmentationMetadata
from app.security import get_current_active_user
from app.security.models import User, UserRole
import app.security.resource_access as ra
from app.services.segmentation_service import SegmentationService
from tests.unit.firestore_rules import refuse_what_firestore_refuses

FILE = "patients/11111111-1111-1111-1111-111111111111/studies/s/series/x/flair.nii.gz"
D, H, W = 10, 20, 20                 # internal mask (k, a0, a1)
ZOOMS = (1.0, 1.0, 3.0)              # source image (a0, a1, k) -> spacing (dz, dy, dx) = (3, 1, 1)
LABELS = [LabelInfo(id=0, name="Background", color="#000000", opacity=0.0, visible=False),
          LabelInfo(id=1, name="Lesion", color="#FF0000")]


class GenBlob:
    def __init__(self, bucket, name):
        self._bucket, self.name = bucket, name

    @property
    def generation(self):
        entry = self._bucket.store.get(self.name)
        return entry[0] if entry else None

    def exists(self):
        return self.name in self._bucket.store

    def reload(self):
        if self.name not in self._bucket.store:
            raise FileNotFoundError(self.name)

    def download_to_file(self, buf):
        buf.write(self._bucket.store[self.name][1])

    def upload_from_file(self, buf, content_type=None, if_generation_match=None, **kwargs):
        data = buf.read()
        present = self.name in self._bucket.store
        cur = self._bucket.store[self.name][0] if present else None
        if if_generation_match is not None:
            if if_generation_match == 0 and present:
                raise PreconditionFailed("object already exists (create-only)")
            if if_generation_match != 0 and cur != if_generation_match:
                raise PreconditionFailed(f"generation {cur} != expected {if_generation_match}")
        self._bucket.uploads.append(self.name)
        self._bucket.store[self.name] = ((cur or 0) + 1, data)


class GenBucket:
    """Objects with generations (GCS semantics); `uploads` lists every object write."""

    def __init__(self):
        self.store, self.uploads = {}, []

    def blob(self, name):
        return GenBlob(self, name)

    def get_blob(self, name):
        return GenBlob(self, name) if name in self.store else None


class FakeDB:
    """Metadata store: whole-document `set`; field `update` with dotted paths into maps (Firestore semantics); refuses
    what Firestore refuses (PRB-041)."""

    def __init__(self):
        self.docs, self.times, self.writes = {}, {}, []

    def write_option(self, last_update_time=None):
        return {"last_update_time": last_update_time}

    def collection(self, name):
        db = self

        class _C:
            def document(self, doc_id):
                class _Snapshot:
                    def __init__(self):
                        self.exists = doc_id in db.docs
                        self.update_time = db.times.get(doc_id)

                    def to_dict(self):
                        import copy
                        return copy.deepcopy(db.docs.get(doc_id) or {})

                class _D:
                    def set(self, data):
                        refuse_what_firestore_refuses(data)
                        db.writes.append(("set", doc_id, data))
                        db.docs[doc_id] = data
                        db.times[doc_id] = db.times.get(doc_id, 0) + 1

                    def get(self):
                        return _Snapshot()

                    def update(self, data, option=None):
                        from google.api_core.exceptions import NotFound
                        if doc_id not in db.docs:
                            raise NotFound("no such document")
                        if option is not None and option["last_update_time"] != db.times.get(doc_id):
                            from google.api_core.exceptions import FailedPrecondition
                            raise FailedPrecondition("the document changed since it was read")
                        refuse_what_firestore_refuses(data)
                        db.writes.append(("update", doc_id, data))
                        doc = db.docs[doc_id]
                        for path, value in data.items():
                            parts = path.split(".")
                            node = doc
                            for part in parts[:-1]:
                                # Firestore: a dotted path through a null or non-map value replaces it with a map
                                if not isinstance(node.get(part), dict):
                                    node[part] = {}
                                node = node[part]
                            node[parts[-1]] = value
                        db.times[doc_id] = db.times.get(doc_id, 0) + 1
                return _D()
        return _C()


def source_nifti_bytes(zooms=ZOOMS) -> bytes:
    img = nib.Nifti1Image(np.zeros((H, W, D), dtype=np.uint8), np.diag([*zooms, 1.0]))
    img.header.set_zooms(zooms)
    return img.to_bytes()


class SourceStorage:
    """The source image (storage service stand-in): real voxel sizes, or a read failure."""

    def __init__(self, zooms=ZOOMS, fail=False):
        self.zooms, self.fail, self.reads = zooms, fail, 0

    async def download_file(self, bucket, file_id):
        self.reads += 1
        if self.fail:
            raise OSError("source image unreadable")
        return source_nifti_bytes(self.zooms)


def lesion_mask() -> np.ndarray:
    m = np.zeros((D, H, W), dtype=np.uint8)
    m[2:4, 2:5, 2:5] = 1          # 18 voxels
    m[6:8, 12:15, 12:15] = 1      # 18 voxels
    return m


def make_service(tmp_path, bucket=None, db=None) -> SegmentationService:
    """The real SegmentationService on the in-memory bucket and metadata store."""
    svc = SegmentationService(storage_path=str(tmp_path), cache_service=None)
    svc._gcs_bucket = bucket if bucket is not None else GenBucket()
    svc._db = db if db is not None else FakeDB()
    return svc


def seed_saved(svc: SegmentationService, sid="seg-1", mask=None) -> dict:
    """A segmentation saved durably through the real persist() (mask generation 1, metadata document written)."""
    mask = lesion_mask() if mask is None else mask
    svc.segmentations_cache[sid] = {"metadata": SegmentationMetadata(file_id=FILE, labels=LABELS),
                                    "masks_3d": mask, "image_shape": (H, W, D), "source_format": "nifti"}
    assert svc.persist(sid) == "gcs"
    return svc.segmentations_cache[sid]


def user(role=UserRole.RADIOLOGIST) -> User:
    now = datetime.utcnow()
    return User(id="u-1", username="dr_rev", email="dr@example.org", full_name="Dr Rev", role=role,
                created_at=now, updated_at=now)


@pytest.fixture
def prb036_client(monkeypatch):
    """The real app with the segmentation service, the storage and the user replaced; object authorization allowed
    (it has its own tests)."""
    def make(service, storage=None, role=UserRole.RADIOLOGIST):
        async def allow(*a, **k):
            return None

        import app.api.routes.segmentation as seg_routes
        import app.api.routes.segmentation_analysis as an_routes
        import app.api.routes.ai_segmentation as ai_routes
        monkeypatch.setattr(seg_routes, "require_imaging_access", allow)
        monkeypatch.setattr(seg_routes, "authorize_file_scope", allow)
        monkeypatch.setattr(seg_routes, "_seg_patient_service", lambda: None)
        monkeypatch.setattr(seg_routes, "_seg_care_team_service", lambda: None)
        monkeypatch.setattr(an_routes, "authorize_mask_specs", allow)
        monkeypatch.setattr(ai_routes, "authorize_mask_specs", allow)
        app.dependency_overrides[container.get_segmentation_service] = lambda: service
        app.dependency_overrides[container.get_storage_service] = lambda: storage or SourceStorage()
        app.dependency_overrides[get_current_active_user] = lambda: user(role)
        app.dependency_overrides[ra.require_segmentation_access] = lambda: None
        return TestClient(app, raise_server_exceptions=False)

    yield make
    app.dependency_overrides.clear()


class FakeRegionSeg:
    """Segmentation service stand-in for the region routes (classify-regions, generate-zone-map): masks by id,
    per-id metadata (description, validation_source, file_id), a chosen storage tier per persist, and records of
    every mask save, analysis write, creation and deletion."""
    cache = None

    def __init__(self, masks, meta=None, tiers=None, default_tier="gcs"):
        self.masks, self.meta = dict(masks), dict(meta or {})
        self.tiers, self.default_tier = dict(tiers or {}), default_tier
        self.persisted, self.analysis_writes, self.deleted, self.created = [], [], [], None
        self._entries = {}

    def get_loaded(self, sid):
        if sid not in self.masks:
            return None
        if sid not in self._entries:
            m = self.meta.get(sid, {})
            self._entries[sid] = {"masks_3d": self.masks[sid], "metadata": SegmentationMetadata(
                file_id=m.get("file_id", FILE), description=m.get("description"),
                validation_source=m.get("validation_source"), labels=LABELS)}
        return self._entries[sid]

    def get_current(self, sid):
        return self.get_loaded(sid)

    def get_cached(self, sid):
        return self.get_loaded(sid)

    mask_sha256 = staticmethod(SegmentationService.mask_sha256)

    def still_holds(self, sid, entry):                    # RC-170: is this copy still the one in use?
        return self._entries.get(sid) is entry

    def get_current_mask(self, sid):
        e = self.get_loaded(sid)
        return e["masks_3d"] if e else None

    def list_segmentations(self, file_id=None):
        from types import SimpleNamespace
        return [SimpleNamespace(segmentation_id=s, metadata=self.get_loaded(s)["metadata"]) for s in self.masks]

    def persist(self, sid, **kw):
        self.persisted.append(sid)
        return self.tiers.get(sid, self.default_tier)

    def persist_analysis(self, sid, keys, include_modified_at=False):
        self.analysis_writes.append((sid, tuple(keys)))
        return "firestore"

    def delete_segmentation(self, sid):
        self.deleted.append(sid)

    def create_segmentation(self, file_id, image_shape, labels, description):
        from types import SimpleNamespace
        self.created = {"file_id": file_id, "description": description}
        return SimpleNamespace(segmentation_id="zone-new")

    def set_mask(self, sid, mask):
        self.masks[sid] = mask
        self._entries.pop(sid, None)
