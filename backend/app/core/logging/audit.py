"""
Security Audit Logging System
ISO 27001 A.12.4.1 - Event logging
ISO 27001 A.12.4.3 - Administrator and operator logs

Provides comprehensive audit trail for security-critical events including:
- Authentication events (login, logout, failed attempts)
- Authorization events (access granted/denied)
- Data access events (PHI access, file access)
- Configuration changes
- Security incidents
- Administrative actions

CAPA-015 (RC-067, REQ-SEC-024; HAZ-010): every record is (1) written at once as one structured
JSON line on stdout for Cloud Logging and (2) queued for the append-only Firestore collection
`audit_logs` (see audit_sink.py). The local file is kept only outside Cloud Run, where it is a
developer convenience — on Cloud Run the disk is per-instance memory that vanishes on restart.
Records are built by `build_audit_record`: an allow-list of fields — no request body, no query
string, no description text, no image data; identifiers only, file names hashed.

@module core.logging.audit
"""

import asyncio
import ipaddress
import json
import hashlib
import hmac
import os
import re
import sys
import threading
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from enum import Enum
from typing import Optional, Dict, Any, Iterable, List, Set
from pathlib import Path
from dataclasses import dataclass, asdict, field

from app.core.logging.config import get_logger
from app.core.logging.context import get_request_id

logger = get_logger(__name__)


class AuditEventType(str, Enum):
    """
    Audit event types (ISO 27001 A.12.4.1).

    Categorizes security events for compliance reporting and incident response.
    """
    # Authentication Events (A.9.4.2)
    AUTH_LOGIN_SUCCESS = "auth.login.success"
    AUTH_LOGIN_FAILED = "auth.login.failed"
    AUTH_LOGOUT = "auth.logout"
    AUTH_TOKEN_REFRESH = "auth.token.refresh"
    AUTH_TOKEN_REVOKED = "auth.token.revoked"
    AUTH_PASSWORD_CHANGE = "auth.password.change"
    AUTH_PASSWORD_RESET = "auth.password.reset"
    AUTH_ACCOUNT_LOCKED = "auth.account.locked"
    AUTH_ACCOUNT_UNLOCKED = "auth.account.unlocked"
    AUTH_TOKEN_INVALID = "auth.token.invalid"                # CAPA-015: refused for a missing/expired token
    AUTH_TOKEN_REUSE_DETECTED = "auth.token.reuse_detected"  # CAPA-015: a rotated refresh token was replayed
    AUTH_CREDENTIAL_REGISTER = "auth.credential.register"    # CAPA-015 review M3: passkey registration
    AUTH_CREDENTIAL_REGISTER_BEGIN = "auth.credential.register_begin"  # re-review: a registration only started
    AUTH_CREDENTIAL_DELETE = "auth.credential.delete"        # CAPA-015 review M3: passkey deletion

    # Authorization Events (A.9.4.1)
    AUTHZ_ACCESS_GRANTED = "authz.access.granted"
    AUTHZ_ACCESS_DENIED = "authz.access.denied"
    AUTHZ_PERMISSION_CHANGED = "authz.permission.changed"
    AUTHZ_ROLE_ASSIGNED = "authz.role.assigned"
    AUTHZ_ROLE_REVOKED = "authz.role.revoked"

    # Data Access Events (A.9.4.5, HIPAA)
    DATA_ACCESS_PHI = "data.access.phi"
    DATA_ACCESS_FILE = "data.access.file"
    DATA_ACCESS_METADATA = "data.access.metadata"
    DATA_EXPORT = "data.export"
    DATA_DELETE = "data.delete"
    DATA_MODIFY = "data.modify"
    DATA_ACCESS_READ = "data.access.read"          # CAPA-015: read of patient-scoped data (deduplicated)

    # Clinical Events (CAPA-015, RC-067) — actions that create, change or decide on clinical data
    CLINICAL_SEGMENTATION_CREATE = "clinical.segmentation.create"
    CLINICAL_SEGMENTATION_SAVE = "clinical.segmentation.save"
    CLINICAL_SEGMENTATION_MODIFY = "clinical.segmentation.modify"
    CLINICAL_SEGMENTATION_DELETE = "clinical.segmentation.delete"
    CLINICAL_SEGMENTATION_CONFIRM = "clinical.segmentation.confirm"
    CLINICAL_LESION_ANNOTATION = "clinical.lesion.annotation"
    CLINICAL_LONGITUDINAL_REVIEW = "clinical.longitudinal.review"
    CLINICAL_AI_REPORT_GENERATE = "clinical.ai_report.generate"
    # RC-104 (REQ-SAFE-050; DRAFT, PENDING owner approval): each model attempt of the verified report and its outcome
    CLINICAL_AI_REPORT_ATTEMPT = "clinical.ai_report.attempt"
    CLINICAL_AI_REPORT_VERIFICATION = "clinical.ai_report.verification"
    CLINICAL_AI_RUN = "clinical.ai.run"
    # Fifth review of PR #81 (F4; DRAFT): a consultation of the single quality gate is not an AI run
    QUALITY_GATE_CONSULTATION = "clinical.quality_gate.consultation"

    # System Events (A.12.4.1)
    SYSTEM_STARTUP = "system.startup"
    SYSTEM_SHUTDOWN = "system.shutdown"
    SYSTEM_CONFIG_CHANGE = "system.config.change"
    SYSTEM_KEY_ROTATION = "system.key.rotation"
    SYSTEM_BACKUP_CREATED = "system.backup.created"
    SYSTEM_RESTORE_COMPLETED = "system.restore.completed"

    # Security Events (A.16.1.1)
    SECURITY_INTRUSION_DETECTED = "security.intrusion.detected"
    SECURITY_BRUTE_FORCE = "security.brute_force"
    SECURITY_MALWARE_DETECTED = "security.malware.detected"
    SECURITY_POLICY_VIOLATION = "security.policy.violation"
    SECURITY_ENCRYPTION_FAILURE = "security.encryption.failure"
    SECURITY_DATA_INTEGRITY_VIOLATION = "security.data.integrity_violation"
    SECURITY_KEY_COMPROMISED = "security.key.compromised"
    # PRB-032: the input validators referenced these four members, which never existed, so every detection raised
    # AttributeError before its audit event and its *Detected exception (500 instead of 400, nothing audited).
    SECURITY_INJECTION_ATTEMPT = "security.injection.attempt"
    SECURITY_XSS_ATTEMPT = "security.xss.attempt"
    SECURITY_PATH_TRAVERSAL = "security.path_traversal"
    SECURITY_INVALID_INPUT = "security.invalid_input"

    # Administrative Events (A.12.4.3)
    ADMIN_USER_CREATED = "admin.user.created"
    ADMIN_USER_DELETED = "admin.user.deleted"
    ADMIN_USER_MODIFIED = "admin.user.modified"
    ADMIN_ROLE_CREATED = "admin.role.created"
    ADMIN_ROLE_DELETED = "admin.role.deleted"
    ADMIN_PERMISSION_MODIFIED = "admin.permission.modified"
    ADMIN_CARE_TEAM_CHANGED = "admin.care_team.changed"   # CAPA-015

    # Audit trail access (CAPA-015): reading the trail is itself recorded
    AUDIT_LOG_READ = "audit.log.read"

    # Compliance Events (A.18.1.1)
    COMPLIANCE_AUDIT_STARTED = "compliance.audit.started"
    COMPLIANCE_AUDIT_COMPLETED = "compliance.audit.completed"
    COMPLIANCE_VIOLATION_DETECTED = "compliance.violation.detected"
    COMPLIANCE_REPORT_GENERATED = "compliance.report.generated"


class AuditSeverity(str, Enum):
    """Severity levels for audit events."""
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class AuditOutcome(str, Enum):
    """Outcome of audited action."""
    SUCCESS = "success"
    FAILURE = "failure"
    PARTIAL = "partial"
    DENIED = "denied"


@dataclass
class AuditEvent:
    """
    Immutable audit event record (ISO 27001 A.12.4.1).

    Captures all relevant information about a security event for
    compliance reporting, incident response, and forensic analysis.
    """
    # Required fields (no defaults)
    event_type: AuditEventType
    severity: AuditSeverity
    outcome: AuditOutcome

    # Event identification (with defaults). CAPA-015: a random UUID — it is the record's
    # Firestore document id, so it must never collide (the former time + id() hash could).
    event_id: str = field(default_factory=lambda: uuid.uuid4().hex)

    # Temporal information
    timestamp: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    # Actor information (who)
    user_id: Optional[str] = None
    username: Optional[str] = None
    user_role: Optional[str] = None
    session_id: Optional[str] = None

    # Source information (from where)
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    source_system: Optional[str] = None

    # Target information (what)
    resource_type: Optional[str] = None
    resource_id: Optional[str] = None
    resource_name: Optional[str] = None

    # Action details (how)
    action: Optional[str] = None
    method: Optional[str] = None
    endpoint: Optional[str] = None

    # Additional context
    description: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)

    # Security context
    risk_score: Optional[int] = None  # 0-100
    threat_indicators: List[str] = field(default_factory=list)

    # Compliance tags
    iso27001_controls: List[str] = field(default_factory=list)
    hipaa_requirements: List[str] = field(default_factory=list)

    # Integrity protection
    checksum: Optional[str] = None

    # CAPA-015 (RC-067): request correlation and structured, identifier-only context
    request_id: Optional[str] = None
    trace_id: Optional[str] = None
    status_code: Optional[int] = None
    resource_ids: Dict[str, str] = field(default_factory=dict)
    reason: Optional[str] = None
    details: Dict[str, Any] = field(default_factory=dict)
    attempted_identifier_hmac: Optional[str] = None
    source: str = "explicit"          # "explicit" (emitted by the code that acted) | "middleware"

    def __post_init__(self):
        """Calculate checksum for tamper detection."""
        if not self.checksum:
            self.checksum = self._calculate_checksum()

    def _calculate_checksum(self) -> str:
        """
        Calculate SHA-256 checksum of event data for integrity verification.

        ISO 27001 A.12.4.2 - Protection of log information
        """
        # Create deterministic string representation
        data = {
            'event_id': self.event_id,
            'event_type': self.event_type.value,
            'timestamp': self.timestamp.isoformat(),
            'user_id': self.user_id,
            'ip_address': self.ip_address,
            'resource_id': self.resource_id,
            'action': self.action,
            'outcome': self.outcome.value,
        }

        data_str = json.dumps(data, sort_keys=True)
        return hashlib.sha256(data_str.encode()).hexdigest()

    def verify_integrity(self) -> bool:
        """
        Verify event integrity using checksum.

        Returns:
            True if checksum is valid, False if tampered
        """
        current_checksum = self.checksum
        self.checksum = None
        calculated = self._calculate_checksum()
        self.checksum = current_checksum
        return calculated == current_checksum

    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        data = asdict(self)
        # Convert enums to strings
        data['event_type'] = self.event_type.value
        data['severity'] = self.severity.value
        data['outcome'] = self.outcome.value
        # Convert timestamp to ISO format
        data['timestamp'] = self.timestamp.isoformat()
        return data

    def to_json(self) -> str:
        """Serialize to JSON."""
        return json.dumps(self.to_dict(), default=str)


# =============================================================================
# CAPA-015 (RC-067): the audit RECORD — what reaches stdout and Firestore.
# An allow-list: fields not built here never leave the process. No description text, no
# request body, no query string, no image data. Identifiers are kept only when they look like
# identifiers; anything else (a typed login name, a file name) is reduced to a SHA-256 prefix.
# =============================================================================

RECORD_SCHEMA_VERSION = 1

_CLOUD_SEVERITY = {
    AuditSeverity.LOW: "INFO",
    AuditSeverity.MEDIUM: "NOTICE",
    AuditSeverity.HIGH: "WARNING",
    AuditSeverity.CRITICAL: "CRITICAL",
}

_CODE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_IDENT = re.compile(r"^[A-Za-z0-9_.:-]{1,128}$")
_USERNAME = re.compile(r"^[A-Za-z0-9_.@-]{1,100}$")
_ENDPOINT = re.compile(r"^/[A-Za-z0-9_./{}:-]{0,200}$")
_METHODS = {"GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"}

# Keys of `details`: short codes, counts and flags only — never free text.
DETAIL_KEYS = frozenset({
    "template_type", "language", "decisions", "failed_attempts", "fields_changed", "new_role",
    "revoked_sessions", "rotation_count", "deduplicated_window_s", "role", "durable_suppressed",
    # the single quality gate (tenth review of PR #81, S4): its codes, visit labels and flags reach the durable record
    "causes", "warnings", "attested_visits", "decision", "mode", "released", "withheld_by",
    "skull_report",            # K4 (twelfth review): the skull outcome as the browser reported it, labelled as such
    "full_reason",             # A2 (thirteenth review): a reason longer than the code field, kept whole
    "route_record",            # K1 (fourteenth review): the middleware's record where the route's could not be confirmed
    # RC-104 (verified AI report, DRAFT): codes, counts and the SHA-256 of the request — never its text
    "flow", "attempt", "model_id", "model_answered", "prompt_sha256", "verdict", "rule_ids", "latency_ms",
    "stop_reason", "input_tokens", "output_tokens", "error", "report_outcome", "interpretive_text", "attempts",
    "llm_reason",
    # (eleventh review of PR #78, C2: a regeneration the time budget no longer allowed — a flag, not an attempt)
    "retry_skipped_budget",
    "passkeys_removed",        # RC-145 (PRB-035 F7b): count of passkeys removed with a deleted account, or "failed"
})

# K7 (fourteenth review of PR #81): the CLOSED registry of audit reasons. A reason is persisted — in full, however long
# (A2) — only when it is a registered code or ':'-joined registered codes; anything else is the fixed code
# reason_unregistered: no text, no hash, no fragment of it reaches the trail (an e-mail, a file name, a sentence).
# Registered here: the authentication and session codes; each module that writes other reasons registers its own
# (the agent platform its event types and refusal codes, the agent scope, the quality gate).
REASON_UNREGISTERED = "reason_unregistered"
_REASON_TOKEN = re.compile(r"^[a-z][a-z0-9_.-]{0,63}$")
_REASON_CODES: Set[str] = {
    # authentication, sessions and accounts (routes/auth.py, routes/authentication.py, security/auth.py)
    "refresh_cookie", "session_not_revoked", "store_unavailable", "unknown_session", "no_session", "password_change",
    "passkey", "passkey_error", "passkey_invalid", "passkey_user_not_found", "username_exists", "email_exists",
    "password_policy_violation", "self_registration", "captcha_required", "captcha_invalid", "user_not_found",
    "account_locked", "account_inactive", "invalid_password", "excessive_failed_logins", "password_expired",
    "invalid_current_password", "password_in_history", "foreign_origin", "user_unknown", "user_inactive", "user_locked", "reuse_detected",
    "grace_replay",
    # refresh-token refusals (security/refresh_tokens.py RefreshError codes)
    "missing", "unknown", "revoked", "absolute_expired", "idle_expired",
    # the security service's own actions (security/auth.py _AUDIT_EVENT_TYPES; the reason of a failed action)
    "register_user", "register_user_failed", "privileged_account_created", "login_success", "login_failed",
    "password_changed", "password_change_failed", "user_updated", "user_deleted", "logout",
}
_REASON_LOCK = threading.Lock()


def register_reason_codes(codes: Iterable[str]) -> None:
    """Add codes to the closed registry of audit reasons (K7). Only lower-case code tokens are accepted."""
    with _REASON_LOCK:
        for code in codes:
            text = code.value if isinstance(code, Enum) else code
            if isinstance(text, str) and _REASON_TOKEN.match(text):
                _REASON_CODES.add(text)


def registered_reason(value: Any) -> bool:
    """True when the reason is a registered code or ':'-joined registered codes (K7)."""
    if not isinstance(value, str) or not value:
        return False
    return all(token in _REASON_CODES for token in value.split(":"))

# Review m10: identifiers that must not be stored (typed login names, file names, MRNs, accession
# numbers) are reduced to HMAC-SHA-256 with a secret key — a plain SHA-256 of a small space (an MRN,
# a username) is reversible by trying every value. Key: AUDIT_HASH_KEY if set, otherwise derived
# from the server secret as HMAC-SHA-256(JWT_SECRET_KEY, "mstool-audit-identifier-hash-v1")
# (the JWT key itself is never used raw). Rotating the source secret changes every value, so
# records written before and after a rotation can no longer be matched — set AUDIT_HASH_KEY to
# keep values stable across a JWT-secret rotation.
_HASH_KEY: Optional[bytes] = None


def _hash_key() -> bytes:
    global _HASH_KEY
    if _HASH_KEY is None:
        explicit = os.environ.get("AUDIT_HASH_KEY")
        if explicit:
            _HASH_KEY = explicit.encode("utf-8")
        else:
            secret = os.environ.get("JWT_SECRET_KEY", "")
            if not secret:
                try:
                    from app.core.config import get_settings
                    secret = get_settings().SECRET_KEY
                except Exception:  # pragma: no cover
                    secret = ""
            _HASH_KEY = hmac.new(secret.encode("utf-8"), b"mstool-audit-identifier-hash-v1", hashlib.sha256).digest()
    return _HASH_KEY


def reset_audit_hash_key() -> None:
    """Forget the cached key (tests; after changing AUDIT_HASH_KEY)."""
    global _HASH_KEY
    _HASH_KEY = None


def keyed_hash(value: str, length: int = 16) -> str:
    return hmac.new(_hash_key(), str(value).encode("utf-8"), hashlib.sha256).hexdigest()[:length]


_UA_BROWSERS = (("edg/", "edge"), ("opr/", "opera"), ("firefox/", "firefox"), ("chrome/", "chrome"),
                ("safari/", "safari"), ("curl/", "curl"), ("python", "python"), ("testclient", "testclient"))
_UA_OS = (("windows", "windows"), ("android", "android"), ("iphone", "ios"), ("ipad", "ios"),
          ("mac os", "mac"), ("linux", "linux"))


def classify_user_agent(ua: Optional[str]) -> Optional[str]:
    """Review m10: a coarse class ("chrome/windows"), never the full string (which can carry a
    device name or other identifying text)."""
    if not ua:
        return None
    low = str(ua).lower()
    browser = next((name for key, name in _UA_BROWSERS if key in low), "other")
    os_name = next((name for key, name in _UA_OS if key in low), "other")
    return f"{browser}/{os_name}"


def _code(value) -> Optional[str]:
    if value is None:
        return None
    s = value.value if isinstance(value, Enum) else str(value)
    return s if _CODE.match(s) else None


def _ip(value) -> Optional[str]:
    try:
        return str(ipaddress.ip_address(str(value).strip())) if value else None
    except ValueError:
        return None


def _safe_ids(ids: Optional[Dict[str, Any]]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for k, v in (ids or {}).items():
        if not _CODE.match(str(k)) or v is None:
            continue
        s = str(v)
        out[str(k)] = s if _IDENT.match(s) else "hmac:" + keyed_hash(s)
    return out


_LONG_CODE_KEYS = frozenset({"full_reason"})


def _reason(value: Any) -> tuple:
    """A2 (thirteenth review) + K7 (fourteenth review of PR #81): a REGISTERED reason as a valid code of at most 64
    characters — itself when it fits, else its start and a stable hash of the whole — and the whole reason when it was
    shortened (never dropped); any other reason is the fixed code reason_unregistered and nothing of it is kept."""
    if value is None:
        return None, None
    whole = value.value if isinstance(value, Enum) else str(value)
    if not registered_reason(whole):
        return REASON_UNREGISTERED, None
    if _CODE.match(whole):
        return whole, None
    return f"{whole[:51]}-{hashlib.sha256(whole.encode('utf-8')).hexdigest()[:12]}", whole


def _safe_details(details: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for k, v in (details or {}).items():
        if k not in DETAIL_KEYS:
            continue
        if k in _LONG_CODE_KEYS:
            if registered_reason(v):                      # K7: only a registered composition, else nothing
                out[k] = v
            continue
        if isinstance(v, bool) or (isinstance(v, (int, float)) and not isinstance(v, bool)):
            out[k] = v
        elif isinstance(v, (list, tuple)):
            vals = [c for c in (_code(x) for x in list(v)[:20]) if c]
            out[k] = vals
        else:
            c = _code(v)
            if c:
                out[k] = c
    return out


def build_audit_record(event: AuditEvent) -> Dict[str, Any]:
    """The allow-listed, identifier-only audit record of an event (schema v1)."""
    role = event.user_role.value if isinstance(event.user_role, Enum) else event.user_role
    endpoint = event.endpoint if event.endpoint and _ENDPOINT.match(event.endpoint) else None
    reason, full_reason = _reason(event.reason)
    details = {**(event.details or {}), **({"full_reason": full_reason} if full_reason else {})}
    record = {
        "schema_version": RECORD_SCHEMA_VERSION,
        "event_id": event.event_id,
        "event_type": event.event_type.value,
        "severity": event.severity.value,
        "outcome": event.outcome.value,
        "action": _code(event.action),
        "source": _code(event.source),
        "client_timestamp": event.timestamp.isoformat(),
        "actor_user_id": event.user_id if event.user_id and _IDENT.match(str(event.user_id)) else None,
        "actor_username": event.username if event.username and _USERNAME.match(str(event.username)) else None,
        "actor_role": _code(str(role).lower()) if role else None,
        "attempted_identifier_hmac": _code(event.attempted_identifier_hmac),
        "ip_address": _ip(event.ip_address),
        "user_agent": classify_user_agent(event.user_agent),
        "request_id": _code(event.request_id),
        "trace_id": _code(event.trace_id),
        "method": event.method if event.method in _METHODS else None,
        "endpoint": endpoint,
        "status_code": int(event.status_code) if isinstance(event.status_code, int) else None,
        "resource_type": _code(event.resource_type),
        "resource_ids": _safe_ids({**({"resource_id": event.resource_id} if event.resource_id else {}),
                                   **(event.resource_ids or {})}),
        "reason": reason,
        "details": _safe_details(details),
        "service_revision": _code(os.environ.get("K_REVISION")),
        "checksum": event.checksum,
    }
    return {k: v for k, v in record.items() if v not in (None, {}, [])}


# Review m9 / re-review N4 — per-source budget for durable records that a stranger can cause at
# will: records WITHOUT an authenticated actor (anonymous requests, forged or expired tokens, failed
# sign-ins for unknown users). AUDIT_SOURCE_BUDGET records per AUDIT_SOURCE_WINDOW_S seconds per
# source IP (defaults 30 per 60 s, per instance); beyond it the record goes to the server log only,
# flagged durable_suppressed. Every record of an authenticated actor — success, failure or denial —
# is always durable.
_BUDGET_LOCK = threading.Lock()
_BUDGET: Dict[str, tuple] = {}


def _needs_budget(record: Dict[str, Any]) -> bool:
    # re-review N4: ONLY anonymous records. An authenticated user's records (success, failure or
    # denial) are always durable — per-user rate limits already bound them; budgeting them let 30
    # anonymous junk requests push a radiologist's failed clinical action out of the trail.
    return not record.get("actor_user_id")


def _take_budget(source: str) -> bool:
    import time as _time
    limit = int(os.environ.get("AUDIT_SOURCE_BUDGET", "30"))
    window = float(os.environ.get("AUDIT_SOURCE_WINDOW_S", "60"))
    now = _time.monotonic()
    with _BUDGET_LOCK:
        start, count = _BUDGET.get(source, (now, 0))
        if now - start >= window:
            start, count = now, 0
        if count >= limit:
            _BUDGET[source] = (start, count)
            return False
        _BUDGET[source] = (start, count + 1)
        if len(_BUDGET) > 50_000:
            _BUDGET.clear()
        return True


def reset_audit_budget() -> None:
    """Forget the per-source budgets (tests)."""
    with _BUDGET_LOCK:
        _BUDGET.clear()


class AuditWrite:
    """K1 (fourteenth review of PR #81): the outcome of ONE log_event — ``logged``: the record was built, checked and
    written to the server log; ``future``: its durable write, resolved True only once the append-only store holds it
    (None when no durable write was made). The record EXISTS DURABLY iff ``await confirmed(...)`` is True: a failed
    integrity check, a build, stdout or durable error, a write that was not made, given up or is still retrying are
    all False. Durable writes are asynchronous (never block a request), so the answer is awaited, bounded."""

    __slots__ = ("logged", "future", "expected")

    def __init__(self, logged: bool = False, future: Any = None, expected: bool = True):
        self.logged = logged is True
        self.future = future
        # S2 (fifteenth review): whether a durable write was MEANT to be made (a durable backend configured and the
        # record not kept to the server log on purpose — the anonymous budget, a read deduplicated)
        self.expected = expected is True

    def durable_now(self) -> bool:
        f = self.future
        try:
            return (self.logged and f is not None and f.done() and not f.cancelled() and f.exception() is None
                    and f.result() is True)
        except Exception:  # noqa: BLE001 — anything unexpected is not a durable record
            return False

    async def confirmed(self, timeout: float) -> bool:
        """True iff the record exists as it was meant to: logged, and — when a durable write was made — held by the
        durable store within ``timeout`` seconds (never raises). A record deliberately kept to the server log (no
        durable backend, the anonymous budget) is the record, as on the base (fifteenth review, S2)."""
        f = self.future
        if not self.logged:
            return False
        if not self.expected:
            return True
        if f is None:
            return False
        if not f.done() and timeout > 0:
            try:
                await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(f)), timeout)
            except Exception:  # noqa: BLE001 — not confirmed in time: not a durable record
                return False
        return self.durable_now()


NOT_WRITTEN = AuditWrite(False, None)


def durable_write_expected() -> bool:
    """S2 / R8 (sixteenth review): THE rule for "a durable write is meant to be made" — a durable sink configured, any
    backend but "off". Read by log_event for every record (AuditWrite.expected) and for a failed attempt; the
    middleware reads AuditWrite.expected only."""
    try:
        from app.core.logging.audit_sink import get_durable_audit_sink
        return getattr(get_durable_audit_sink(), "backend", "firestore") != "off"
    except Exception:  # noqa: BLE001 — unknown: a durable record is expected
        return True


def _attempt_failed(event) -> "AuditWrite":
    """S2 (fifteenth review): an explicit record that could not be logged is still known to the request as an attempt,
    so the middleware records the request itself — tagged as the route's record not being there (when a durable write
    was expected: the one rule)."""
    write = AuditWrite(False, None, durable_write_expected())
    try:
        ctx = _request_audit.get()
        if ctx is not None and getattr(event, "source", None) == "explicit":
            ctx.explicit_writes.append(write)
    except Exception:  # noqa: BLE001
        pass
    return write


# Per-request audit context (set by AuditMiddleware): the durable writes a request produced
# (so the middleware can wait for them) and whether the code emitted its own explicit event.
class RequestAuditContext:
    __slots__ = ("futures", "explicit", "explicit_writes")

    def __init__(self):
        self.futures: List[Any] = []
        self.explicit = False
        # K1 (fourteenth review): the outcome of each explicit record, so the middleware stays silent only for a
        # request whose own record is confirmed durable
        self.explicit_writes: List[AuditWrite] = []


_request_audit: ContextVar[Optional[RequestAuditContext]] = ContextVar("request_audit", default=None)


def begin_request_audit():
    """Start a request's audit context; returns (context, token for reset)."""
    ctx = RequestAuditContext()
    return ctx, _request_audit.set(ctx)


def end_request_audit(token) -> None:
    try:
        _request_audit.reset(token)
    except ValueError:  # reset from another context — harmless
        pass


def client_ip(request) -> Optional[str]:
    """The right-most untrusted X-Forwarded-For hop (review m9) — see app/core/client_ip.py."""
    from app.core.client_ip import client_ip as _client_ip
    return _client_ip(request)


def trace_id_of(request) -> Optional[str]:
    header = request.headers.get("X-Cloud-Trace-Context") if request is not None else None
    return header.split("/")[0] if header else None


def emit_audit(
    event_type: "AuditEventType",
    outcome: "AuditOutcome",
    *,
    request=None,
    user_id: Optional[str] = None,
    username: Optional[str] = None,
    role=None,
    reason: Optional[str] = None,
    resource_type: Optional[str] = None,
    resource_ids: Optional[Dict[str, Any]] = None,
    details: Optional[Dict[str, Any]] = None,
    severity: Optional["AuditSeverity"] = None,
    attempted_identifier: Optional[str] = None,
    ip_address: Optional[str] = None,
):
    """Record an EXPLICIT audit event from the code that acted (authentication, admin changes).

    Never raises. Within a request, the middleware then does not add a generic record for
    the same authentication request."""
    try:
        if severity is None:
            severity = {AuditOutcome.SUCCESS: AuditSeverity.LOW, AuditOutcome.DENIED: AuditSeverity.MEDIUM,
                        AuditOutcome.FAILURE: AuditSeverity.MEDIUM}.get(outcome, AuditSeverity.MEDIUM)
        route = request.scope.get("route") if request is not None else None
        event = AuditEvent(
            event_type=event_type,
            severity=severity,
            outcome=outcome,
            user_id=user_id,
            username=username,
            user_role=role,
            ip_address=ip_address or client_ip(request),
            user_agent=request.headers.get("User-Agent") if request is not None else None,
            method=request.method if request is not None else None,
            endpoint=getattr(route, "path", None) or (request.url.path if request is not None else None),
            action=event_type.value,
            resource_type=resource_type,
            resource_ids=dict(resource_ids or {}),
            reason=reason,
            details=dict(details or {}),
            attempted_identifier_hmac=keyed_hash(attempted_identifier) if attempted_identifier else None,
            trace_id=trace_id_of(request),
            source="explicit",
        )
        write = get_audit_logger().log_event(event)
        # K1 (fourteenth review of PR #81): the write's real outcome — durable only once the store confirms it
        return write if isinstance(write, AuditWrite) else NOT_WRITTEN
    except Exception as e:  # noqa: BLE001 — auditing must never break the request
        logger.error(f"Failed to emit audit event: {e}", exc_info=True)
        return NOT_WRITTEN


class AuditLogger:
    """
    Security audit logger with tamper-proof event recording.

    ISO 27001 A.12.4.1 - Event logging
    ISO 27001 A.12.4.2 - Protection of log information
    ISO 27001 A.12.4.3 - Administrator and operator logs
    """

    def __init__(self, audit_log_file: Optional[str] = None, stdout: bool = True):
        """
        Initialize audit logger.

        Args:
            audit_log_file: Optional local file (developer convenience, never relied upon;
                not used on Cloud Run, whose disk is per-instance memory).
            stdout: Write each record as one structured JSON line on stdout (Cloud Logging).
        """
        self.audit_log_file = Path(audit_log_file) if audit_log_file else None
        if self.audit_log_file is not None:
            self.audit_log_file.parent.mkdir(parents=True, exist_ok=True)
        self.stdout = stdout

        # Application logger for operational events
        self.logger = get_logger(__name__)

        self.logger.info(
            "Audit logger initialized",
            extra={
                "audit_log_file": str(self.audit_log_file) if self.audit_log_file else None,
                "audit_durable_store": "firestore:audit_logs",
                "iso27001_control": "A.12.4.1"
            }
        )

    def log_event(self, event: AuditEvent, durable: bool = True):
        """
        Record an audit event: one stdout JSON line at once, then the durable append-only store.

        Never raises and never blocks the caller (CAPA-015, RC-067).

        Args:
            event: Audit event to log
            durable: False only for records deliberately kept out of Firestore (a repeated read
                within the deduplication window, a request that matched no route)

        Returns:
            K1 (fourteenth review of PR #81): the AuditWrite — whether the record was logged, and its durable write
            (NOT_WRITTEN on a failed integrity check or any error: the caller is never told a record exists that does
            not).
        """
        try:
            # Verify event integrity
            if not event.verify_integrity():
                self.logger.error(
                    "Audit event integrity check failed",
                    extra={
                        "event_id": event.event_id,
                        "event_type": event.event_type.value
                    }
                )
                return _attempt_failed(event)

            if event.request_id is None:
                event.request_id = get_request_id()
            record = build_audit_record(event)
            if durable and _needs_budget(record) and not _take_budget(record.get("ip_address") or "unknown"):
                # Review m9: a flood of failed or anonymous requests from one source cannot fill the
                # durable queue; every record still reaches the server log.
                durable = False
                record["details"] = {**record.get("details", {}), "durable_suppressed": True}

            if self.stdout:
                self._write_stdout(record, event)

            if self.audit_log_file is not None:
                with open(self.audit_log_file, 'a', encoding='utf-8') as f:
                    f.write(json.dumps(record, default=str) + '\n')

            future, expected = None, False
            if durable:
                from app.core.logging.audit_sink import get_durable_audit_sink
                expected = durable_write_expected()                         # R8: the one rule
                future = get_durable_audit_sink().submit(record)
            write = AuditWrite(True, future, expected)
            ctx = _request_audit.get()
            if ctx is not None:
                if future is not None:
                    ctx.futures.append(future)
                if event.source == "explicit":
                    ctx.explicit = True
                    ctx.explicit_writes.append(write)

            # Alert on critical security events
            if event.severity == AuditSeverity.CRITICAL:
                self._send_security_alert(event)
            return write

        except Exception as e:
            self.logger.error(
                f"Failed to log audit event: {e}",
                extra={
                    "event_type": event.event_type.value if event else None,
                    "error": str(e)
                },
                exc_info=True
            )
            return _attempt_failed(event)

    @staticmethod
    def _write_stdout(record: Dict[str, Any], event: AuditEvent) -> None:
        """One structured JSON line per record — Cloud Run forwards stdout to Cloud Logging."""
        line = {
            "severity": _CLOUD_SEVERITY.get(event.severity, "INFO"),
            "message": f"AUDIT {record.get('event_type')} {record.get('outcome')}",
            "audit": record,
            "logging.googleapis.com/labels": {"audit": "true"},
        }
        project = os.environ.get("GOOGLE_CLOUD_PROJECT")
        if record.get("trace_id") and project:
            line["logging.googleapis.com/trace"] = f"projects/{project}/traces/{record['trace_id']}"
        sys.stdout.write(json.dumps(line, default=str) + "\n")
        sys.stdout.flush()

    def _severity_to_log_level(self, severity: AuditSeverity) -> int:
        """Map audit severity to logging level."""
        import logging
        mapping = {
            AuditSeverity.LOW: logging.INFO,
            AuditSeverity.MEDIUM: logging.WARNING,
            AuditSeverity.HIGH: logging.ERROR,
            AuditSeverity.CRITICAL: logging.CRITICAL,
        }
        return mapping.get(severity, logging.INFO)

    def _send_security_alert(self, event: AuditEvent) -> None:
        """
        Send alert for critical security events.

        ISO 27001 A.16.1.2 - Reporting information security events
        """
        self.logger.critical(
            f"SECURITY ALERT: {event.event_type.value}",
            extra={
                "alert_type": "security_critical",
                "event_id": event.event_id,
                "description": event.description,
                "user_id": event.user_id,
                "ip_address": event.ip_address,
                "threat_indicators": event.threat_indicators,
                "iso27001_control": "A.16.1.2"
            }
        )

        # TODO: Integrate with alerting system (email, SMS, SIEM)

    def log_authentication(
        self,
        event_type: AuditEventType,
        username: str,
        ip_address: str,
        success: bool,
        reason: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        Log authentication event (ISO 27001 A.9.4.2).

        Args:
            event_type: Type of authentication event
            username: Username attempting authentication
            ip_address: Source IP address
            success: Whether authentication succeeded
            reason: Reason for failure (if applicable)
            metadata: Additional context
        """
        event = AuditEvent(
            event_type=event_type,
            severity=AuditSeverity.MEDIUM if success else AuditSeverity.HIGH,
            outcome=AuditOutcome.SUCCESS if success else AuditOutcome.FAILURE,
            username=username,
            ip_address=ip_address,
            action="authenticate",
            description=reason or ("Authentication successful" if success else "Authentication failed"),
            metadata=metadata or {},
            iso27001_controls=["A.9.4.2"],
        )
        self.log_event(event)

    def log_authorization(
        self,
        user_id: str,
        resource_type: str,
        resource_id: str,
        action: str,
        granted: bool,
        ip_address: Optional[str] = None,
        reason: Optional[str] = None
    ) -> None:
        """
        Log authorization event (ISO 27001 A.9.4.1).

        Args:
            user_id: User attempting access
            resource_type: Type of resource
            resource_id: Resource identifier
            action: Action attempted
            granted: Whether access was granted
            ip_address: Source IP address
            reason: Reason for denial (if applicable)
        """
        event = AuditEvent(
            event_type=AuditEventType.AUTHZ_ACCESS_GRANTED if granted else AuditEventType.AUTHZ_ACCESS_DENIED,
            severity=AuditSeverity.LOW if granted else AuditSeverity.MEDIUM,
            outcome=AuditOutcome.SUCCESS if granted else AuditOutcome.DENIED,
            user_id=user_id,
            ip_address=ip_address,
            resource_type=resource_type,
            resource_id=resource_id,
            action=action,
            description=reason or ("Access granted" if granted else "Access denied"),
            iso27001_controls=["A.9.4.1"],
        )
        self.log_event(event)

    def log_data_access(
        self,
        user_id: str,
        resource_type: str,
        resource_id: str,
        action: str,
        phi_involved: bool = False,
        ip_address: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        Log data access event (ISO 27001 A.9.4.5, HIPAA).

        Args:
            user_id: User accessing data
            resource_type: Type of data accessed
            resource_id: Data identifier
            action: Action performed (read, write, delete)
            phi_involved: Whether PHI was accessed (HIPAA)
            ip_address: Source IP address
            metadata: Additional context
        """
        event_type = AuditEventType.DATA_ACCESS_PHI if phi_involved else AuditEventType.DATA_ACCESS_FILE

        event = AuditEvent(
            event_type=event_type,
            severity=AuditSeverity.HIGH if phi_involved else AuditSeverity.LOW,
            outcome=AuditOutcome.SUCCESS,
            user_id=user_id,
            ip_address=ip_address,
            resource_type=resource_type,
            resource_id=resource_id,
            action=action,
            description=f"Data {action}: {resource_type}/{resource_id}",
            metadata=metadata or {},
            iso27001_controls=["A.9.4.5"],
            hipaa_requirements=["164.312(b) - Audit Controls"] if phi_involved else [],
        )
        self.log_event(event)

    def log_security_event(
        self,
        event_type: AuditEventType,
        description: str,
        severity: AuditSeverity = AuditSeverity.HIGH,
        user_id: Optional[str] = None,
        ip_address: Optional[str] = None,
        threat_indicators: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        Log security incident (ISO 27001 A.16.1.1).

        Args:
            event_type: Type of security event
            description: Description of incident
            severity: Event severity
            user_id: Associated user (if applicable)
            ip_address: Source IP address
            threat_indicators: List of threat indicators
            metadata: Additional context
        """
        event = AuditEvent(
            event_type=event_type,
            severity=severity,
            outcome=AuditOutcome.FAILURE,
            user_id=user_id,
            ip_address=ip_address,
            description=description,
            threat_indicators=threat_indicators or [],
            metadata=metadata or {},
            iso27001_controls=["A.16.1.1", "A.16.1.2"],
        )
        self.log_event(event)

    def log_admin_action(
        self,
        event_type: AuditEventType,
        admin_user_id: str,
        action: str,
        target_user_id: Optional[str] = None,
        description: Optional[str] = None,
        ip_address: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> None:
        """
        Log administrative action (ISO 27001 A.12.4.3).

        Args:
            event_type: Type of admin event
            admin_user_id: Administrator performing action
            action: Action performed
            target_user_id: Target user (if applicable)
            description: Description of action
            ip_address: Source IP address
            metadata: Additional context
        """
        event = AuditEvent(
            event_type=event_type,
            severity=AuditSeverity.HIGH,
            outcome=AuditOutcome.SUCCESS,
            user_id=admin_user_id,
            ip_address=ip_address,
            resource_id=target_user_id,
            action=action,
            description=description or f"Administrative action: {action}",
            metadata=metadata or {},
            iso27001_controls=["A.12.4.3"],
        )
        self.log_event(event)


# Global audit logger instance
_audit_logger: Optional[AuditLogger] = None


def get_audit_logger() -> AuditLogger:
    """Get global audit logger instance."""
    global _audit_logger
    if _audit_logger is None:
        from app.core.config import get_settings
        settings = get_settings()
        # CAPA-015: on Cloud Run (K_SERVICE set) the disk is per-instance memory that vanishes
        # on restart and grows the instance's memory; the durable store is Firestore.
        audit_log_file = None if os.environ.get("K_SERVICE") else getattr(settings, 'AUDIT_LOG_FILE', 'logs/audit.log')
        _audit_logger = AuditLogger(audit_log_file=audit_log_file)
    return _audit_logger
