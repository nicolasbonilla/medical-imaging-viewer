"""RC-144 (REQ-SAFE-068, HAZ-010; PRB-035 F9): a logout holds on every server instance; token errors are generic.

Before the fix the revoked-token list was a per-process set: a token revoked on one Cloud Run instance kept working on
the others and after a restart. And a refused token answered with its reason ("Could not validate credentials:
ExpiredSignatureError: ..." / "...Token has been revoked").
"""
from datetime import datetime, timedelta, timezone

import pytest

from app.security import revocation_store as rs
from app.security.jwt_manager import TokenManager, get_token_manager
from app.security.models import UserRole

from tests.unit.capa015_fakes import FakeFirestore
from tests.unit.prb035_helpers import prb035_env, message  # noqa: F401 — fixture

PROTECTED = "/api/v1/ws/stats"


@pytest.fixture
def shared_store():
    store = rs.MemoryRevocationStore()
    rs.set_revocation_store(store, negative_seconds=0)
    try:
        yield store
    finally:
        rs.set_revocation_store(None)


def _other_instance() -> TokenManager:
    """A second server instance: same signing key, its own process memory."""
    main = get_token_manager()
    return TokenManager(secret_key=main.secret_key, algorithm=main.algorithm,
                        access_token_expire_minutes=main.access_token_expire_minutes)


def test_rc144_a_logout_on_one_instance_holds_on_another(shared_store):
    a, b = _other_instance(), _other_instance()
    token = a.create_access_token("u-1", "someone", UserRole.RADIOLOGIST).access_token
    assert b.decode_token(token)["user_id"] == "u-1"
    a.revoke_token(token)
    assert token and b._revoked_tokens == set(), "B never saw the logout in its own memory"
    with pytest.raises(Exception):
        b.decode_token(token)


def test_rc144_revoked_token_refused_by_the_app_with_the_generic_message(prb035_env, shared_store):
    env = prb035_env
    user = env.users["rad"]
    headers = env.bearer(user)
    assert env.client.get(PROTECTED, headers=headers).status_code == 200
    _other_instance().revoke_token(headers["Authorization"][7:])     # logout handled by ANOTHER instance
    r = env.client.get(PROTECTED, headers=headers)
    assert r.status_code == 401
    assert message(r) == "Could not validate credentials"


@pytest.mark.parametrize("make", ["expired", "garbage", "bad_signature"])
def test_rc144_every_token_refusal_reads_the_same(prb035_env, make):
    env = prb035_env
    user = env.users["rad"]
    tm = get_token_manager()
    if make == "expired":
        tok = tm.create_access_token(user.id, user.username, user.role,
                                     expires_delta=timedelta(seconds=-5)).access_token
    elif make == "garbage":
        tok = "not.a.token"
    else:
        tok = TokenManager(secret_key="another-secret-key-of-at-least-32-characters!").create_access_token(
            user.id, user.username, user.role).access_token
    r = env.client.get(PROTECTED, headers={"Authorization": "Bearer " + tok})
    assert r.status_code == 401
    body = r.text
    assert message(r) == "Could not validate credentials"
    for leak in ("Expired", "Signature", "revoked", "Decode", "Error"):
        assert leak not in body


def test_rc144_firestore_store_keeps_entries_until_the_token_expiry():
    db = FakeFirestore()
    store = rs.FirestoreRevocationStore(db)
    now = datetime.now(timezone.utc)
    store.add("live", now + timedelta(minutes=10))
    store.add("old", now - timedelta(minutes=1))
    assert store.contains("live") is True
    assert store.contains("old") is False, "an entry past the token's expiry is useless and ignored"
    assert store.contains("never") is False
    assert set(db.docs(rs.REVOKED_TOKENS_COLLECTION)) == {"live", "old"}


def test_rc144_negative_answers_are_cached_for_a_bounded_time():
    calls = []

    class Counting(rs.MemoryRevocationStore):
        def contains(self, jti):
            calls.append(jti)
            return super().contains(jti)

    check = rs.CachedRevocationCheck(Counting(), negative_seconds=60)
    assert check.is_revoked("j") is False and check.is_revoked("j") is False
    assert calls == ["j"], "one store read per token per negative-cache period"
    check.revoke("j", datetime.now(timezone.utc) + timedelta(minutes=5))
    assert check.is_revoked("j") is True, "a revocation made here is effective at once"


def test_rc144_store_errors_fail_open_but_are_logged(monkeypatch):
    class Broken:
        def add(self, jti, expires_at):
            raise RuntimeError("down")

        def contains(self, jti):
            raise RuntimeError("down")

    from unittest.mock import MagicMock
    log = MagicMock()
    monkeypatch.setattr(rs, "logger", log)
    check = rs.CachedRevocationCheck(Broken(), negative_seconds=0)
    assert check.is_revoked("x") is False
    assert "ACCESS_REVOCATION_STORE_UNAVAILABLE" in repr(log.error.call_args)
