"""RC-143 (REQ-SAFE-068, HAZ-010; PRB-035): the account state behind every authenticated request.

PRB-035 F1: `get_current_user` built the caller only from the access token and never read the user store, so an
account deactivated, locked or moved to a lower role kept its old rights for the whole life of its token (15 min),
and could even restore itself through `PATCH /auth/me`. Every authenticated request now reads the account from the
persistent store (`SecureUserStorage.lookup_user`, the strict lookup that tells "no such account" from "the store
could not be read") and is refused when the account is unknown, inactive, locked, or holds a role other than the
token's (the client then refreshes, and the refresh route issues a token with the current role).

Cost: one store read per account per instance every `ACCOUNT_STATE_CACHE_SECONDS` (default 15 s). A change made on
this instance (update, delete) drops the cached entry at once; a change made on another instance reaches this one
within that time. When the store cannot be read, an entry read within `ACCOUNT_STATE_STALE_SECONDS` (default 300 s)
is used; otherwise the request is refused with 503 (fail closed, nothing is revoked).

Tests substitute the reader with `set_account_reader()`; nothing here reaches a cloud service by itself.
"""
from __future__ import annotations

import os
import threading
import time
from typing import Callable, Dict, Optional, Tuple

from app.core.logging import get_logger
from .models import User

logger = get_logger(__name__)

AccountReader = Callable[[str], Optional[User]]


class AccountStoreUnavailable(Exception):
    """The account could not be read and no recent copy is available."""


def _default_reader(user_id: str) -> Optional[User]:
    from app.security.user_storage import get_user_storage
    return get_user_storage().lookup_user(user_id)


def _seconds(name: str, default: float) -> float:
    try:
        return max(0.0, float(os.environ.get(name, default)))
    except ValueError:
        return default


class AccountStateCache:
    """Per-instance, time-bounded copy of the stored accounts (RC-143)."""

    def __init__(self, reader: Optional[AccountReader] = None,
                 ttl_seconds: Optional[float] = None, stale_seconds: Optional[float] = None):
        self._reader = reader or _default_reader
        self.ttl = _seconds("ACCOUNT_STATE_CACHE_SECONDS", 15.0) if ttl_seconds is None else ttl_seconds
        self.stale = _seconds("ACCOUNT_STATE_STALE_SECONDS", 300.0) if stale_seconds is None else stale_seconds
        self._entries: Dict[Tuple[int, str], Tuple[float, Optional[User]]] = {}
        self._lock = threading.Lock()

    def get(self, user_id: str, reader: Optional[AccountReader] = None) -> Optional[User]:
        """The stored account (None when it does not exist). Raises AccountStoreUnavailable.

        `reader` (optional) is the store to read, e.g. the request's injected `SecureUserStorage.lookup_user`; the
        copy is kept per store, so two stores never share entries."""
        read = reader or self._reader
        key = (id(getattr(read, "__self__", read)), user_id)
        now = time.monotonic()
        with self._lock:
            cached = self._entries.get(key)
        if cached and now - cached[0] < self.ttl:
            return cached[1]
        try:
            user = read(user_id)
        except Exception as e:  # noqa: BLE001 — any read error is "could not read", never "no such account"
            if cached and now - cached[0] < self.stale:
                logger.warning("ACCOUNT_STATE_STALE_COPY_USED", extra={"error_type": type(e).__name__})
                return cached[1]
            logger.error("ACCOUNT_STATE_UNAVAILABLE", extra={"error_type": type(e).__name__})
            raise AccountStoreUnavailable(type(e).__name__) from e
        with self._lock:
            if len(self._entries) > 10_000:
                self._entries.clear()
            self._entries[key] = (now, user)
        return user

    def invalidate(self, user_id: Optional[str] = None) -> None:
        with self._lock:
            if user_id is None:
                self._entries.clear()
            else:
                for key in [k for k in self._entries if k[1] == user_id]:
                    self._entries.pop(key, None)


_cache: Optional[AccountStateCache] = None
_cache_lock = threading.Lock()


def get_account_state_cache() -> AccountStateCache:
    global _cache
    with _cache_lock:
        if _cache is None:
            _cache = AccountStateCache()
        return _cache


def set_account_reader(reader: Optional[AccountReader], **kwargs) -> AccountStateCache:
    """Install a reader (tests: an in-memory stand-in; None restores the store reader). Returns the new cache."""
    global _cache
    with _cache_lock:
        _cache = AccountStateCache(reader, **kwargs)
        return _cache


def invalidate_account(user_id: Optional[str] = None) -> None:
    get_account_state_cache().invalidate(user_id)


def refusal_reason(stored: Optional[User], token_role) -> Optional[str]:
    """Why a request carrying a valid token must still be refused (None when it may proceed)."""
    from datetime import datetime
    if stored is None:
        return "user_unknown"
    if not stored.is_active:
        return "user_inactive"
    if stored.is_locked and (stored.locked_until is None or datetime.utcnow() < stored.locked_until):
        return "user_locked"
    stored_role = getattr(stored.role, "value", stored.role)
    if stored_role != getattr(token_role, "value", token_role):
        return "role_changed"
    return None
