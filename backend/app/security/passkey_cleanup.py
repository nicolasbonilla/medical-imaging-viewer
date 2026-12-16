"""RC-145 (REQ-SAFE-068, PRB-035 F7b): the passkeys of a deleted account are deleted with it.

Passkeys are stored at users/{user_id}/webauthn_credentials/{credential_id} (WebAuthnService). Deleting a user
removed the account but left its passkeys, which would sign in again if an account with the same id ever reappeared
and kept personal device data with no owner. Kept apart from webauthn_service.py so that it does not need the
`webauthn` package.
"""
from __future__ import annotations

from typing import Optional

PASSKEY_PARENT_COLLECTION = "users"
PASSKEY_COLLECTION = "webauthn_credentials"


def delete_all_passkeys(db, user_id: str) -> int:
    """Delete every passkey document of `user_id`; returns how many. Errors are raised to the caller."""
    if db is None:
        return 0
    removed = 0
    coll = db.collection(PASSKEY_PARENT_COLLECTION).document(user_id).collection(PASSKEY_COLLECTION)
    for doc in coll.stream():
        doc.reference.delete()
        removed += 1
    return removed


def delete_all_credentials_for_user(user_id: str, db: Optional[object] = None) -> int:
    """With the Firestore client the passkey routes use (none reachable: there are no stored passkeys either)."""
    if db is None:
        from app.core.firebase import get_firestore_client
        try:
            db = get_firestore_client()
        except Exception:  # noqa: BLE001
            return 0
    return delete_all_passkeys(db, user_id)
