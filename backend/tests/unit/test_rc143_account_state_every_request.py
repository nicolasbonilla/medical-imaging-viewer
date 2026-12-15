"""RC-143 (REQ-SAFE-068, HAZ-010; PRB-035 F1): the account behind every authenticated request is read from the store.

Before the fix:
- PATCH /auth/me accepted `UserUpdate` (role, is_active) and copied them: a deactivated or demoted user could restore
  itself with its still-valid token;
- `get_current_user` built the caller from the token alone, so a deactivated, locked or demoted account kept its
  rights for the whole life of the token.
"""
from datetime import datetime, timedelta

import pytest

from app.security import account_state
from app.security.models import UserRole

from tests.unit.prb035_helpers import prb035_env, message, is_validation_refusal  # noqa: F401 — fixture

PROTECTED = "/api/v1/ws/stats"   # any route behind get_current_active_user


@pytest.mark.parametrize("field, value", [("role", "admin"), ("is_active", True), ("is_locked", False),
                                          ("email_verified", True)])
def test_rc143_own_profile_refuses_any_field_but_email_and_name(prb035_env, field, value):
    env = prb035_env
    r = env.client.patch("/api/v1/auth/me", json={field: value}, headers=env.bearer(env.users["viewer"]))
    assert is_validation_refusal(r), r.text      # extra field refused (the app answers 400 VALIDATION_ERROR)
    assert "extra_forbidden" in r.text
    assert env.storage.users[env.users["viewer"].id].role == UserRole.VIEWER


def test_rc143_deactivated_user_cannot_reactivate_itself(prb035_env):
    env = prb035_env
    user = env.users["tech"]
    headers = env.bearer(user)             # token issued while active
    env.storage.users[user.id] = user.model_copy(update={"is_active": False})
    r = env.client.patch("/api/v1/auth/me", json={"is_active": True}, headers=headers)
    assert r.status_code == 401 or is_validation_refusal(r), r.text
    assert env.storage.users[user.id].is_active is False


def test_rc143_own_profile_name_change_still_works(prb035_env):
    env = prb035_env
    user = env.users["rad"]
    r = env.client.patch("/api/v1/auth/me", json={"full_name": "Dr Changed"}, headers=env.bearer(user))
    assert r.status_code == 200, r.text
    stored = env.storage.users[user.id]
    assert stored.full_name == "Dr Changed" and stored.role == UserRole.RADIOLOGIST and stored.is_active


def test_rc143_valid_token_of_a_deactivated_account_is_refused(prb035_env):
    env = prb035_env
    user = env.users["rad"]
    headers = env.bearer(user)
    assert env.client.get(PROTECTED, headers=headers).status_code == 200
    env.storage.users[user.id] = user.model_copy(update={"is_active": False})
    r = env.client.get(PROTECTED, headers=headers)
    assert r.status_code == 401
    assert message(r) == "Could not validate credentials"


def test_rc143_valid_token_of_a_locked_account_is_refused_until_the_lock_ends(prb035_env):
    env = prb035_env
    user = env.users["rad"]
    headers = env.bearer(user)
    env.storage.users[user.id] = user.model_copy(update={"is_locked": True,
                                                         "locked_until": datetime.utcnow() + timedelta(minutes=30)})
    assert env.client.get(PROTECTED, headers=headers).status_code == 401
    env.storage.users[user.id] = user.model_copy(update={"is_locked": True,
                                                         "locked_until": datetime.utcnow() - timedelta(minutes=1)})
    assert env.client.get(PROTECTED, headers=headers).status_code == 200


def test_rc143_token_of_a_demoted_account_is_refused(prb035_env):
    env = prb035_env
    user = env.users["admin"]
    headers = env.bearer(user)                       # token says admin
    env.storage.users[user.id] = user.model_copy(update={"role": UserRole.VIEWER})
    assert env.client.get(PROTECTED, headers=headers).status_code == 401
    # a token with the CURRENT role (what the refresh route issues) is accepted
    assert env.client.get(PROTECTED, headers=env.bearer(user, role=UserRole.VIEWER)).status_code == 200


def test_rc143_token_of_a_deleted_account_is_refused(prb035_env):
    env = prb035_env
    user = env.users["viewer"]
    headers = env.bearer(user)
    env.storage.delete_user(user.id)
    assert env.client.get(PROTECTED, headers=headers).status_code == 401


def test_rc143_get_me_applies_the_same_rule(prb035_env):
    env = prb035_env
    user = env.users["viewer"]
    headers = env.bearer(user)
    assert env.client.get("/api/v1/auth/me", headers=headers).status_code == 200
    env.storage.users[user.id] = user.model_copy(update={"is_active": False})
    assert env.client.get("/api/v1/auth/me", headers=headers).status_code == 401


def test_rc143_store_unreadable_without_a_recent_copy_is_503_never_a_pass(prb035_env, monkeypatch):
    env = prb035_env

    def broken(_user_id):
        raise RuntimeError("store down")

    monkeypatch.setattr(env.storage, "lookup_user", broken)
    assert env.client.get(PROTECTED, headers=env.bearer(env.users["rad"])).status_code == 503


def test_rc143_cache_bounds_store_reads_and_uses_a_recent_copy_when_the_store_fails():
    reads = []
    state = {"fail": False}

    def reader(uid):
        reads.append(uid)
        if state["fail"]:
            raise RuntimeError("down")
        return "U"

    cache = account_state.AccountStateCache(reader, ttl_seconds=60, stale_seconds=300)
    assert cache.get("a") == "U" and cache.get("a") == "U"
    assert reads == ["a"], "one read per account per TTL"
    cache.invalidate("a")
    state["fail"] = True
    with pytest.raises(account_state.AccountStoreUnavailable):
        cache.get("a")
    expired = account_state.AccountStateCache(reader, ttl_seconds=0, stale_seconds=300)
    state["fail"] = False
    expired.get("b")
    state["fail"] = True
    assert expired.get("b") == "U", "a copy read within the stale window is used while the store fails"
