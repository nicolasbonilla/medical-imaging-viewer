"""RC-147 (REQ-SAFE-070, HAZ-010/HAZ-027; PRB-035 F2): the request limiter and input validation run; CAPTCHA has no answer.

Before the fix:
- both middlewares listed '/' as exempt and compared with startswith, so EVERY path was exempt: no limit on sign-in
  attempts per address and no input validation on any route;
- the validation middleware, had it run, answered 200 without running the route in lenient mode, ran a route twice
  when the route itself failed, turned a strict refusal into a 500, validated passwords, and wrote typed values to
  the audit log;
- POST /auth/captcha returned the answer in `challenge_text`.
"""
import base64
import json
import re
from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core.security import rate_limit_middleware as rlm
from app.core.security import validation_middleware as vm
from app.core.security import validators as v
from app.core.security.rate_limiter import RateLimiter, RATE_LIMIT_CONFIGS


def test_rc147_root_is_exempt_only_as_itself():
    exempt = ['/api/health', '/api/docs', '/api/redoc', '/api/openapi.json', '/']
    assert rlm.should_bypass('/', exempt)
    assert rlm.should_bypass('/api/health', exempt)
    for path in ('/api/v1/auth/login', '/api/v1/patients', '/api/v1/imaging/slice/x/1', '/api/healthz', '/x'):
        assert not rlm.should_bypass(path, exempt), path
    assert not rlm.RateLimitMiddleware(app=MagicMock(), rate_limiter=RateLimiter())._should_bypass('/api/v1/auth/login')
    assert not vm.InputValidationMiddleware(app=MagicMock())._should_bypass('/api/v1/patients')


def _limited_app():
    app = FastAPI()
    app.add_middleware(rlm.RateLimitMiddleware, rate_limiter=RateLimiter(), enabled=True)

    @app.post("/api/v1/auth/login")
    async def login():
        return {"ok": True}

    @app.get("/")
    async def health():
        return {"ok": True}

    @app.post("/api/v1/segmentation/{sid}/save")
    async def save(sid: str):
        return {"ok": True}

    return TestClient(app)


def test_rc147_sign_in_attempts_are_limited_per_address():
    client = _limited_app()
    limit = RATE_LIMIT_CONFIGS['auth.login']['limit']
    codes = [client.post("/api/v1/auth/login").status_code for _ in range(limit + 1)]
    assert codes[:limit] == [200] * limit
    assert codes[limit] == 429
    assert all(client.get("/").status_code == 200 for _ in range(limit + 3)), "the health check stays exempt"


def test_rc147_segmentation_editing_takes_the_general_limit_not_five_per_minute():
    mw = rlm.RateLimitMiddleware(app=MagicMock(), rate_limiter=RateLimiter())
    assert mw._get_config_for_path('/api/v1/segmentation/abc/save') == RATE_LIMIT_CONFIGS['api.general']
    client = _limited_app()
    assert all(client.post("/api/v1/segmentation/s1/save").status_code == 200 for _ in range(10))


def test_rc147_shipped_defaults_run_both_middlewares():
    from app.core.config import Settings
    fields = Settings.model_fields
    assert fields['RATE_LIMIT_ENABLED'].default is True
    assert fields['INPUT_VALIDATION_ENABLED'].default is True
    assert fields['INPUT_VALIDATION_STRICT'].default is False, "detection only until the owner decides (PRB-035)"


def _validated_app(strict, calls, recorder):
    app = FastAPI()
    app.add_middleware(vm.InputValidationMiddleware, enabled=True, strict_mode=strict)

    @app.post("/api/v1/notes")
    async def notes(body: dict):
        calls.append(body)
        if body.get("boom"):
            raise HTTPException(status_code=409, detail="route refused")
        return {"saved": True}

    @app.post("/api/v1/auth/login")
    async def login(body: dict):
        calls.append(body)
        return {"ok": True}

    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def recorder(monkeypatch):
    rec = MagicMock()
    monkeypatch.setattr(v, "audit_logger", rec)
    monkeypatch.setattr(vm, "audit_logger", rec)
    return rec


def test_rc147_detection_mode_records_and_runs_the_route_exactly_once(recorder):
    calls = []
    client = _validated_app(False, calls, recorder)
    r = client.post("/api/v1/notes?q=<script>alert(1)</script>", json={"text": "fine"})
    assert r.status_code == 200 and r.json() == {"saved": True}, "never answered without running the route"
    assert len(calls) == 1
    assert recorder.log_security_event.called, "the detection is recorded"
    dumped = json.dumps([c.kwargs for c in recorder.log_security_event.call_args_list], default=str)
    assert "alert(1)" not in dumped, "the typed value never reaches the audit log"
    calls.clear()
    r = client.post("/api/v1/notes", json={"boom": True, "text": "x"})
    assert r.status_code == 409 and len(calls) == 1, "a failing route is never run a second time"


def test_rc147_strict_mode_refuses_with_400_not_500(recorder):
    calls = []
    client = _validated_app(True, calls, recorder)
    r = client.post("/api/v1/notes", json={"text": "<script>alert(1)</script>"})
    assert r.status_code == 400 and calls == []


def test_rc147_passwords_and_passkey_blobs_are_never_validated(recorder):
    calls = []
    client = _validated_app(True, calls, recorder)
    r = client.post("/api/v1/auth/login", json={"username": "dr_rad", "password": "x' OR '1'='1'; --$(rm)",
                                               "credential": {"id": "ab--cd", "response": {"sig": "--/*x*/"}}})
    assert r.status_code == 200 and len(calls) == 1
    assert not recorder.log_security_event.called


def test_rc147_prb046_the_permit_of_an_ai_run_is_not_taken_for_an_attack(recorder):
    """One permit in a hundred holds "--", or letters that spell a word of the list: it was recorded as an attack, and in
    strict mode the clinician would have been refused the result of a run."""
    from app.api.routes.clinical_tools import QualityGateRequest
    assert "run_token" in QualityGateRequest.model_fields      # the name it travels with
    calls = []
    client = _validated_app(True, calls, recorder)
    r = client.post("/api/v1/notes", json={"file_id": "patients/p1/a.nii.gz", "run_token": "qg1.eyJhIjoxfQ.ab--cdEXECgh"})
    assert r.status_code == 200 and len(calls) == 1
    assert not recorder.log_security_event.called


def test_rc147_validators_never_write_the_typed_value(recorder):
    secret = "Robert'); DROP TABLE students;--"
    with pytest.raises(v.SQLInjectionDetected):
        v.SQLValidator.validate(secret, "full_name")
    with pytest.raises(v.CommandInjectionDetected):
        v.CommandInjectionValidator.validate("a; rm -rf /", "x")
    with pytest.raises(v.XSSDetected):
        v.XSSValidator.validate("<script>steal()</script>", "x")
    dumped = json.dumps([c.kwargs for c in recorder.log_security_event.call_args_list], default=str)
    for typed in ("students", "rm -rf", "steal()"):
        assert typed not in dumped


def test_rc147_captcha_response_holds_a_picture_and_never_the_answer():
    from app.main import app
    from app.security.captcha import get_captcha_manager, CAPTCHAManager
    mgr = CAPTCHAManager()
    app.dependency_overrides[get_captcha_manager] = lambda: mgr
    try:
        r = TestClient(app).post("/api/v1/auth/captcha", json={"difficulty": "medium"})
    finally:
        app.dependency_overrides.pop(get_captcha_manager, None)
    assert r.status_code == 200, r.text
    body = r.json()
    assert "challenge_text" not in body
    answer = mgr._challenges[body["challenge_id"]].challenge_text
    assert re.fullmatch(r"\d{6}", answer)
    assert answer not in r.text and " ".join(answer) not in r.text
    assert body["challenge_image"].startswith("data:image/png;base64,")
    png = base64.b64decode(body["challenge_image"].split(",", 1)[1])
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert mgr.validate_captcha(body["challenge_id"], answer) is True
