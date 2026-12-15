"""Shared stand-ins for the PRB-035 risk-control tests (RC-143 .. RC-149).

Everything here is in memory: an in-memory user store, a Firestore stand-in, a fake storage service. Nothing reaches
a cloud service (PRB-002 guard in tests/conftest.py stays in force).
"""
from __future__ import annotations

import asyncio
import uuid
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.security.models import User, UserRole
from app.security.password import PasswordManager
from app.security.user_storage import get_user_storage
from app.security.jwt_manager import get_token_manager

from tests.unit.capa015_fakes import FakeUserStorage

PASSWORD = "Correct-Horse-Battery-9!"


def make_user(username: str, role: UserRole, **kw) -> User:
    now = datetime.utcnow()
    return User(id=str(uuid.uuid4()), username=username, email=f"{username}@clinic.example", full_name=username,
                role=role, is_active=kw.pop("is_active", True), is_locked=kw.pop("is_locked", False),
                email_verified=True, created_at=now, updated_at=now, last_password_change=now,
                failed_login_attempts=0, **kw)


class Env:
    def __init__(self, client, storage, users):
        self.client = client
        self.storage = storage
        self.users = users

    def bearer(self, user: User, role=None) -> dict:
        tok = get_token_manager().create_access_token(user.id, user.username, role or user.role).access_token
        return {"Authorization": "Bearer " + tok}


@pytest.fixture
def prb035_env(monkeypatch):
    """The real app with an in-memory user store behind every account read (routes, AuthService, RC-143 cache)."""
    from app.security import account_state
    from app.api.routes import auth as auth_routes

    storage = FakeUserStorage()
    hashed = PasswordManager().hash_password(PASSWORD)
    users = {
        "viewer": storage.add(make_user("pv_viewer", UserRole.VIEWER), hashed),
        "tech": storage.add(make_user("pv_tech", UserRole.TECHNICIAN), hashed),
        "rad": storage.add(make_user("pv_rad", UserRole.RADIOLOGIST), hashed),
        "admin": storage.add(make_user("pv_admin", UserRole.ADMIN), hashed),
    }
    app.dependency_overrides[get_user_storage] = lambda: storage
    svc = auth_routes.auth_service
    monkeypatch.setattr(svc, "_storage", storage)
    monkeypatch.setattr(svc, "_users", {})
    monkeypatch.setattr(svc, "_user_passwords", {})
    monkeypatch.setattr(svc, "_password_history", {})
    account_state.set_account_reader(storage.lookup_user, ttl_seconds=0)   # every request reads the store
    client = TestClient(app, base_url="https://testserver", raise_server_exceptions=False)
    try:
        yield Env(client, storage, users)
    finally:
        app.dependency_overrides.pop(get_user_storage, None)
        account_state.set_account_reader(None)


def message(r) -> str:
    """The error message of an app response (the app's handlers answer {"error": {"code", "message"}})."""
    body = r.json()
    if isinstance(body, dict) and isinstance(body.get("error"), dict):
        return body["error"].get("message")
    return body.get("detail") if isinstance(body, dict) else None


def is_validation_refusal(r) -> bool:
    """The app answers every request-validation failure with 400 VALIDATION_ERROR (app-wide convention)."""
    try:
        return r.status_code in (400, 422) and r.json()["error"]["code"] == "VALIDATION_ERROR"
    except Exception:
        return r.status_code == 422


def run_async(coro):
    """Run a coroutine on a private loop. Unlike asyncio.run, the thread's current event loop is left untouched (asyncio.run
    sets it to None on exit, which breaks later pytest-asyncio tests that read the current loop)."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()
