"""RC-144 (REQ-SAFE-068, HAZ-010; PRB-035 F9a): revoked access tokens, shared by every server instance.

The revocation list lived in a per-process set: a logout on one Cloud Run instance did not stop the same access
token on another instance, nor after a restart. Revoked token ids (`jti`) are now written to Firestore
(`revoked_access_tokens/{jti}`, with `expires_at` = the token's own expiry, so the entry is useless afterwards and a
Firestore TTL policy on `expires_at` can delete it; reads ignore expired entries anyway).

Cost: a revoked id is kept in this process for its lifetime; an id not found is remembered as "not revoked" for
`REVOCATION_NEGATIVE_CACHE_SECONDS` (default 15 s), so a token is looked up at most once per 15 s per instance. A
logout made on another instance therefore takes effect here within that time. When the store cannot be read the
check answers "not revoked" and logs ACCESS_REVOCATION_STORE_UNAVAILABLE (fail open, documented residual risk:
RC-143 still refuses deleted, inactive and locked accounts).

Tests install a stand-in with `set_revocation_store()`; the backend is chosen by REVOCATION_BACKEND
(firestore | memory, default firestore, memory when Firestore cannot be reached).
"""
from __future__ import annotations

import os
import threading
import time
from datetime import datetime, timezone
from typing import Dict, Optional, Protocol

from app.core.logging import get_logger

logger = get_logger(__name__)

REVOKED_TOKENS_COLLECTION = "revoked_access_tokens"


class RevocationStore(Protocol):
    def add(self, jti: str, expires_at: datetime) -> None: ...
    def contains(self, jti: str) -> bool: ...


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


class MemoryRevocationStore:
    """Per-process store (tests, or when Firestore is not reachable)."""

    def __init__(self):
        self._items: Dict[str, datetime] = {}
        self._lock = threading.Lock()

    def add(self, jti: str, expires_at: datetime) -> None:
        with self._lock:
            self._items[jti] = _aware(expires_at)

    def contains(self, jti: str) -> bool:
        with self._lock:
            exp = self._items.get(jti)
        return exp is not None and exp > datetime.now(timezone.utc)


class FirestoreRevocationStore:
    """Shared store: one document per revoked token id."""

    def __init__(self, db, collection: str = REVOKED_TOKENS_COLLECTION):
        self._db = db
        self._collection = collection

    def add(self, jti: str, expires_at: datetime) -> None:
        self._db.collection(self._collection).document(jti).set({
            "expires_at": _aware(expires_at),
            "revoked_at": datetime.now(timezone.utc),
        })

    def contains(self, jti: str) -> bool:
        doc = self._db.collection(self._collection).document(jti).get()
        if not doc.exists:
            return False
        exp = (doc.to_dict() or {}).get("expires_at")
        if isinstance(exp, str):
            exp = datetime.fromisoformat(exp)
        return exp is None or _aware(exp) > datetime.now(timezone.utc)


class CachedRevocationCheck:
    """Local knowledge first, then the shared store (RC-144)."""

    def __init__(self, store: RevocationStore, negative_seconds: Optional[float] = None):
        self.store = store
        if negative_seconds is None:
            try:
                negative_seconds = float(os.environ.get("REVOCATION_NEGATIVE_CACHE_SECONDS", 15))
            except ValueError:
                negative_seconds = 15.0
        self.negative_seconds = max(0.0, negative_seconds)
        self._revoked: Dict[str, datetime] = {}
        self._not_revoked: Dict[str, float] = {}
        self._lock = threading.Lock()

    def revoke(self, jti: str, expires_at: datetime) -> None:
        """Record locally at once, then in the shared store (an error there is raised to the caller)."""
        with self._lock:
            self._revoked[jti] = _aware(expires_at)
            self._not_revoked.pop(jti, None)
        self.store.add(jti, expires_at)

    def is_revoked(self, jti: str) -> bool:
        now = time.monotonic()
        with self._lock:
            if jti in self._revoked:
                return True
            seen = self._not_revoked.get(jti)
            if seen is not None and now - seen < self.negative_seconds:
                return False
        try:
            revoked = self.store.contains(jti)
        except Exception as e:  # noqa: BLE001
            logger.error("ACCESS_REVOCATION_STORE_UNAVAILABLE", extra={"error_type": type(e).__name__})
            return False
        with self._lock:
            if revoked:
                self._revoked[jti] = datetime.now(timezone.utc)
            else:
                if len(self._not_revoked) > 50_000:
                    self._not_revoked.clear()
                self._not_revoked[jti] = now
        return revoked


_check: Optional[CachedRevocationCheck] = None
_check_lock = threading.Lock()


def _default_store() -> RevocationStore:
    backend = (os.environ.get("REVOCATION_BACKEND") or "firestore").strip().lower()
    if backend == "firestore":
        try:
            from app.core.firebase import get_firestore_client
            return FirestoreRevocationStore(get_firestore_client())
        except Exception as e:  # noqa: BLE001
            logger.error("ACCESS_REVOCATION_STORE_UNAVAILABLE Firestore unavailable — revoked tokens are kept per "
                         "instance only", extra={"error_type": type(e).__name__})
    return MemoryRevocationStore()


def get_revocation_check() -> CachedRevocationCheck:
    global _check
    if _check is None:
        with _check_lock:
            if _check is None:
                _check = CachedRevocationCheck(_default_store())
    return _check


def set_revocation_store(store: Optional[RevocationStore], **kwargs) -> CachedRevocationCheck:
    """Install a store (tests: a stand-in). None returns to the default on next use."""
    global _check
    with _check_lock:
        _check = CachedRevocationCheck(store, **kwargs) if store is not None else None
        return _check
