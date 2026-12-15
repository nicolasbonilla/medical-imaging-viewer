"""RC-149 (REQ-SAFE-072, HAZ-010; PRB-035 F4, F6, F11): patient data does not leak through logs, caches, URLs or
open surfaces.

Before the fix:
- the request log wrote the concrete path and the whole query string (an MRN, a name, a token);
- patient creation logged the medical record number; an unknown MRN answered "Patient with MRN 'X' not found" with
  the MRN echoed (different from a refused one: enumeration);
- GET /auth/me accepted the token in ?token=;
- Firestore and Storage rules let ANY signed-in Firebase user read and write patients, studies, images;
- no response carried nosniff / X-Frame-Options / Referrer-Policy / HSTS (only added with TLS_ENABLED, off on Cloud
  Run); NIfTI images and masks were sent with "Cache-Control: public, max-age=3600"; the interactive API description
  was served in production.
"""
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.responses import Response
from fastapi.testclient import TestClient

from app.main import app, api_docs_enabled
from app.core.config import get_settings
from app.core.container import get_patient_service, get_storage_service
from app.core.logging import middleware as log_mw
from app.core.security.baseline_headers import BaselineSecurityHeadersMiddleware, PATIENT_DATA_CACHE_CONTROL
from app.api.routes import imaging as imaging_routes

from tests.unit.prb035_helpers import prb035_env, message  # noqa: F401 — fixture

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent

BASELINE = {"x-content-type-options": "nosniff", "x-frame-options": "DENY", "referrer-policy": "no-referrer"}


def test_rc149_every_response_carries_the_baseline_headers(prb035_env):
    env = prb035_env
    for r in (env.client.get("/"), env.client.get("/api/v1/ws/stats"),                      # 200 and 403/401
              env.client.get("/api/v1/ws/stats", headers=env.bearer(env.users["rad"]))):
        for k, val in BASELINE.items():
            assert r.headers.get(k) == val, (r.request.url, k)
        assert r.headers.get("strict-transport-security", "").startswith("max-age=31536000")
        assert r.headers.get("cache-control") == "no-store"


def test_rc149_a_route_cache_header_is_kept():
    mini = FastAPI()
    mini.add_middleware(BaselineSecurityHeadersMiddleware)

    @mini.get("/x")
    async def x():
        return Response(b"1", headers={"Cache-Control": "private, no-store", "X-Frame-Options": "SAMEORIGIN"})

    r = TestClient(mini).get("/x")
    assert r.headers["cache-control"] == "private, no-store"
    assert r.headers["x-frame-options"] == "SAMEORIGIN", "never replaced, only added when absent"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_rc149_patient_images_are_sent_private_no_store(prb035_env, monkeypatch):
    env = prb035_env

    async def authorized(file_id, user):
        return SimpleNamespace(object_path="patients/p/studies/s/series/r/i.nii.gz")

    class _Storage:
        async def download_file(self, bucket, name):
            return b"\x1f\x8b" + b"\0" * 64

    monkeypatch.setattr(imaging_routes, "require_imaging_access", authorized)
    app.dependency_overrides[get_storage_service] = lambda: _Storage()
    try:
        r = env.client.get("/api/v1/imaging/nifti/patients/p/studies/s/series/r/i.nii.gz",
                           headers=env.bearer(env.users["rad"]))
    finally:
        app.dependency_overrides.pop(get_storage_service, None)
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"] == PATIENT_DATA_CACHE_CONTROL == "private, no-store"


def test_rc149_no_patient_data_route_allows_a_shared_cache():
    offenders = []
    for path in (BACKEND / "app" / "api" / "routes").glob("*.py"):
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"Cache-Control.*public", line):
                offenders.append(f"{path.name}:{n}")
    assert offenders == []


def test_rc149_api_description_is_off_in_production():
    assert api_docs_enabled("production") is False
    assert api_docs_enabled(" Production ") is False
    assert api_docs_enabled("testing") is True
    expected = "/api/openapi.json" if api_docs_enabled(get_settings().ENVIRONMENT) else None
    assert app.openapi_url == expected and app.docs_url == (expected and "/api/docs")


def test_rc149_request_log_holds_the_route_template_never_the_path_or_query(prb035_env, monkeypatch):
    env = prb035_env
    rec = MagicMock()
    monkeypatch.setattr(log_mw, "logger", rec)

    class _Svc:
        async def get_patient_by_mrn(self, mrn):
            return None

    app.dependency_overrides[get_patient_service] = lambda: _Svc()
    try:
        r = env.client.get("/api/v1/patients/by-mrn/MRN-778899?name=Jane%20Doe&token=abc.def.ghi",
                           headers=env.bearer(env.users["rad"]))
    finally:
        app.dependency_overrides.pop(get_patient_service, None)
    assert r.status_code == 404
    logged = repr(rec.mock_calls)
    for secret in ("MRN-778899", "Jane", "abc.def.ghi", "query_params"):
        assert secret not in logged, secret
    assert "/api/v1/patients/by-mrn/{mrn}" in logged


def test_rc149_unknown_mrn_answers_exactly_like_a_refused_patient(prb035_env):
    env = prb035_env

    class _Svc:
        async def get_patient_by_mrn(self, mrn):
            return None

    app.dependency_overrides[get_patient_service] = lambda: _Svc()
    try:
        r = env.client.get("/api/v1/patients/by-mrn/MRN-12345", headers=env.bearer(env.users["rad"]))
    finally:
        app.dependency_overrides.pop(get_patient_service, None)
    assert (r.status_code, message(r)) == (404, "Patient not found")
    assert "mrn" not in r.text.lower()
    assert "MRN-12345" not in r.text


def test_rc149_patient_service_never_logs_the_mrn():
    src = (BACKEND / "app" / "services" / "patient_service_firestore.py").read_text(encoding="utf-8")
    for call in re.finditer(r"logger\.\w+\((.*?)\n\s*\)", src, re.S):
        assert "mrn" not in call.group(1).lower(), call.group(0)[:200]


def test_rc149_token_in_the_url_is_not_accepted(prb035_env):
    env = prb035_env
    token = env.bearer(env.users["rad"])["Authorization"][7:]
    assert env.client.get("/api/v1/auth/me", headers={"Authorization": "Bearer " + token}).status_code == 200
    assert env.client.get(f"/api/v1/auth/me?token={token}").status_code == 401


@pytest.mark.parametrize("name", ["firestore.rules", "storage.rules"])
def test_rc149_firebase_rules_deny_every_client(name):
    text = (REPO / name).read_text(encoding="utf-8")
    code = "\n".join(line.split("//", 1)[0] for line in text.splitlines())
    allows = re.findall(r"allow\s+[^;]*;", code)
    assert "allow read, write: if false;" in allows, "no deny-all rule"
    assert re.search(r"match /\{(document|allPaths)=\*\*\}\s*\{\s*allow read, write: if false;", code), \
        "the catch-all match does not deny everything"
    assert allows and all(re.fullmatch(r"allow [a-z, ]+: if false;", x) for x in allows), allows
    assert "request.auth" not in code
