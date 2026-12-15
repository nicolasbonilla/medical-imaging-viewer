"""RC-145 (REQ-SAFE-068, HAZ-010; PRB-035 F7, F10): passkeys read the stored account; refusals do not enumerate.

Before the fix:
- the passkey sign-in read this instance's in-memory copy of the account, so an account deactivated or locked on
  another instance still signed in with its passkey;
- deleting an account left its passkeys in users/{id}/webauthn_credentials;
- a locked or inactive account answered 403 "Account is locked until ..." / "Account is inactive", and an account
  without passkeys "No passkeys registered for this user" — all different from a wrong credential, so an attacker
  could tell which accounts exist.
"""
from datetime import datetime, timedelta

import pytest

from app.api.routes import auth as auth_routes
from app.api.routes import authentication as authn
from app.security.captcha import get_captcha_manager
from app.main import app

from tests.unit.prb035_helpers import prb035_env, PASSWORD, message  # noqa: F401 — fixture

WRONG = "Incorrect username or password"


class _WA:
    """Passkey service stand-in: records whether a credential was ever verified."""

    def __init__(self, creds=()):
        self.verified = []
        self.creds = list(creds)

    def verify_authentication(self, user_id, credential_json):
        self.verified.append(user_id)
        return True

    def generate_authentication(self, user_id):
        if not self.creds:
            raise ValueError("Invalid credentials")
        return {"challenge": "c"}


@pytest.fixture(autouse=True)
def _clean_attempts():
    authn.attempt_tracker._attempts.clear()
    app.dependency_overrides[get_captcha_manager] = lambda: type("C", (), {"validate_captcha": lambda *a, **k: True})()
    yield
    authn.attempt_tracker._attempts.clear()
    app.dependency_overrides.pop(get_captcha_manager, None)


def _login(env, username, password):
    env.client.cookies.clear()
    return env.client.post("/api/v1/auth/login", json={"username": username, "password": password})


def test_rc145_locked_and_inactive_accounts_answer_like_a_wrong_password(prb035_env):
    env = prb035_env
    rad, tech = env.users["rad"], env.users["tech"]
    env.storage.users[rad.id] = rad.model_copy(update={"is_locked": True,
                                                       "locked_until": datetime.utcnow() + timedelta(minutes=30)})
    env.storage.users[tech.id] = tech.model_copy(update={"is_active": False})
    wrong = _login(env, env.users["viewer"].username, "Wrong-password-12345!")
    unknown = _login(env, "nobody_here", "Wrong-password-12345!")
    locked = _login(env, rad.username, PASSWORD)          # the RIGHT password of a locked account
    inactive = _login(env, tech.username, PASSWORD)       # the RIGHT password of an inactive account
    for r in (wrong, unknown, locked, inactive):
        assert (r.status_code, message(r)) == (401, WRONG), r.text
    assert "locked" not in locked.text.lower() and "inactive" not in inactive.text.lower()


def test_rc145_passkey_begin_answers_the_same_for_unknown_and_for_no_passkey(prb035_env, monkeypatch):
    env = prb035_env
    monkeypatch.setattr(auth_routes, "_get_webauthn_service", lambda: _WA(creds=[]))
    unknown = env.client.post("/api/v1/auth/webauthn/login/begin", json={"username": "nobody_here"})
    no_keys = env.client.post("/api/v1/auth/webauthn/login/begin", json={"username": env.users["rad"].username})
    assert unknown.status_code == no_keys.status_code == 400
    assert unknown.json() == no_keys.json() and message(unknown) == "Invalid credentials"


def test_rc145_passkey_begin_refuses_an_inactive_account_like_an_unknown_one(prb035_env, monkeypatch):
    env = prb035_env
    rad = env.users["rad"]
    monkeypatch.setattr(auth_routes, "_get_webauthn_service", lambda: _WA(creds=["k"]))
    assert env.client.post("/api/v1/auth/webauthn/login/begin", json={"username": rad.username}).status_code == 200
    env.storage.users[rad.id] = rad.model_copy(update={"is_active": False})
    r = env.client.post("/api/v1/auth/webauthn/login/begin", json={"username": rad.username})
    assert (r.status_code, message(r)) == (400, "Invalid credentials")


def test_rc145_passkey_complete_reads_the_store_not_the_instance_copy(prb035_env, monkeypatch):
    env = prb035_env
    rad = env.users["rad"]
    wa = _WA(creds=["k"])
    monkeypatch.setattr(auth_routes, "_get_webauthn_service", lambda: wa)
    # this instance still holds the account as active; the store (the truth) says it was deactivated elsewhere
    auth_routes.auth_service._users[rad.id] = rad
    env.storage.users[rad.id] = rad.model_copy(update={"is_active": False})
    r = env.client.post("/api/v1/auth/webauthn/login/complete", json={"username": rad.username, "credential": {}})
    assert (r.status_code, message(r)) == (401, "Invalid credentials"), r.text
    assert wa.verified == [], "the passkey must not even be verified for a refused account"
    env.storage.users[rad.id] = rad.model_copy(update={"is_locked": True, "locked_until": None})
    r = env.client.post("/api/v1/auth/webauthn/login/complete", json={"username": rad.username, "credential": {}})
    assert (r.status_code, message(r)) == (401, "Invalid credentials")
    assert wa.verified == []


class _Doc:
    def __init__(self, coll, key):
        self.coll, self.key = coll, key
        self.reference = self

    def delete(self):
        self.coll.docs.pop(self.key, None)


class _Coll:
    def __init__(self):
        self.docs = {}
        self.children = {}

    def document(self, key):
        return self.children.setdefault(key, _Parent())

    def stream(self):
        return [_Doc(self, k) for k in list(self.docs)]


class _Parent:
    def __init__(self):
        self.colls = {}

    def collection(self, name):
        return self.colls.setdefault(name, _Coll())


class _Db:
    def __init__(self):
        self.root = {}

    def collection(self, name):
        return self.root.setdefault(name, _Coll())


def test_rc145_deleting_a_user_deletes_its_passkeys(prb035_env, monkeypatch):
    env = prb035_env
    rad, other = env.users["rad"], env.users["tech"]
    db = _Db()
    keys = db.collection("users").document(rad.id).collection("webauthn_credentials")
    keys.docs.update({"cred-1": {}, "cred-2": {}})
    db.collection("users").document(other.id).collection("webauthn_credentials").docs["cred-x"] = {}
    import app.core.firebase as fb
    monkeypatch.setattr(fb, "get_firestore_client", lambda: db)
    auth_routes.auth_service.delete_user(rad.id, deleted_by=env.users["admin"].id)
    assert keys.docs == {}, "the deleted account's passkeys are gone"
    assert db.collection("users").document(other.id).collection("webauthn_credentials").docs == {"cred-x": {}}
