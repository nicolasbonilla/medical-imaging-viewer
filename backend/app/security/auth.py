"""
Authentication Service.

Implements ISO 27001 A.9.4.2 (Secure log-on procedures),
A.9.2.1 (User registration), and A.9.2.6 (Access rights removal).

Comprehensive authentication with account lockout, password history,
and security event logging.

@module security.auth
"""

import uuid
from typing import Optional, List, Dict
from datetime import datetime, timedelta

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials

from app.core.logging import get_logger
from .models import (
    User,
    UserCreate,
    UserUpdate,
    UserRole,
    Permission,
    PasswordPolicy,
    LoginRequest,
    LoginResponse,
    PasswordChange,
    Token,
    AuditLog,
)
from .password import PasswordManager
from .jwt_manager import TokenManager, get_token_manager
from .rbac import RBACManager
from .user_storage import get_user_storage

logger = get_logger(__name__)

# HTTP Bearer token scheme
security = HTTPBearer()

# RC-144 / RC-143 (PRB-035): one message for every refused credential, whatever the reason.
GENERIC_CREDENTIALS_ERROR = "Could not validate credentials"


class AuthService:
    """
    Authentication service with comprehensive security controls.

    Features:
    - User registration with password validation
    - Secure login with account lockout
    - Password change with history enforcement
    - User management (CRUD operations)
    - Session management
    - Security audit logging

    ISO 27001 Controls:
    - A.9.2.1: User registration and de-registration
    - A.9.4.2: Secure log-on procedures
    - A.9.4.3: Password management
    - A.9.2.6: Removal of access rights
    - A.12.4.1: Event logging

    Example:
        >>> auth = AuthService()
        >>> # Register user
        >>> user = auth.register_user(UserCreate(
        ...     username="john.doe",
        ...     email="john@hospital.com",
        ...     full_name="Dr. John Doe",
        ...     password="SecureP@ssw0rd2025!",
        ...     role=UserRole.RADIOLOGIST
        ... ))
        >>> # Login
        >>> response = auth.login(LoginRequest(
        ...     username="john.doe",
        ...     password="SecureP@ssw0rd2025!"
        ... ))
        >>> response.token.token_type
        'bearer'
    """

    def __init__(
        self,
        password_manager: Optional[PasswordManager] = None,
        token_manager: Optional[TokenManager] = None,
        password_policy: Optional[PasswordPolicy] = None,
    ):
        """
        Initialize authentication service.

        Args:
            password_manager: Password management service
            token_manager: JWT token management service
            password_policy: Password policy configuration
        """
        self.password_manager = password_manager or PasswordManager(password_policy)
        self.token_manager = token_manager or get_token_manager()
        self.password_policy = password_policy or PasswordPolicy()

        # In-memory caches of the persistent user store (the store is the source of truth).
        # CAPA-015 (RC-067): audit events are no longer kept in a per-process list — they go to
        # the durable audit trail (stdout + Firestore `audit_logs`) through _log_audit_event.
        self._users: Dict[str, User] = {}
        self._user_passwords: Dict[str, str] = {}  # user_id -> hashed_password
        self._password_history: Dict[str, List[str]] = {}  # user_id -> [hashes]

        # Persistent storage for Cloud Run
        from app.security.user_storage import get_user_storage
        self._storage = get_user_storage()

        # Load existing users from persistent storage on startup
        self._load_users_from_storage()

        logger.info("AuthService initialized")

    def register_user(
        self,
        user_create: UserCreate,
        created_by: Optional[str] = None
    ) -> User:
        """
        Register a new user (ISO 27001 A.9.2.1).

        Args:
            user_create: User creation request
            created_by: User ID of creator (for audit)

        Returns:
            Created user

        Raises:
            HTTPException: If username/email already exists or validation fails

        Example:
            >>> auth = AuthService()
            >>> user = auth.register_user(UserCreate(
            ...     username="jane.smith",
            ...     email="jane@hospital.com",
            ...     full_name="Dr. Jane Smith",
            ...     password="SecureP@ssw0rd2025!",
            ...     role=UserRole.RADIOLOGIST
            ... ))
            >>> user.username
            'jane.smith'

        ISO 27001: A.9.2.1 (User registration)
        """
        # Check if username already exists — in the persistent store too (PRB-024): an account written by
        # another server instance or by the register route after start-up is not in this process's memory.
        if (any(u.username == user_create.username for u in self._users.values())
                or self._storage.username_exists(user_create.username)):
            self._log_audit_event(
                action="register_user_failed",
                resource="/auth/register",
                result="failure",
                details={"reason": "username_exists", "username": user_create.username}
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Username already exists"
            )

        # Check if email already exists (memory and persistent store, PRB-024)
        if (any(u.email == user_create.email for u in self._users.values())
                or self._storage.email_exists(user_create.email)):
            self._log_audit_event(
                action="register_user_failed",
                resource="/auth/register",
                result="failure",
                details={"reason": "email_exists", "email": user_create.email}
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Email already exists"
            )

        # Validate password policy
        is_valid, errors = self.password_manager.validate_password_policy(
            user_create.password
        )
        if not is_valid:
            self._log_audit_event(
                action="register_user_failed",
                resource="/auth/register",
                result="failure",
                details={"reason": "password_policy_violation", "errors": errors}
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Password policy violation: {', '.join(errors)}"
            )

        # Generate user ID
        user_id = str(uuid.uuid4())

        # Hash password
        hashed_password = self.password_manager.hash_password(user_create.password)

        # Create user
        now = datetime.utcnow()
        user = User(
            id=user_id,
            username=user_create.username,
            email=user_create.email,
            full_name=user_create.full_name,
            role=user_create.role,
            is_active=True,
            is_locked=False,
            email_verified=False,
            created_at=now,
            updated_at=now,
            last_password_change=now,
            failed_login_attempts=0,
            created_by=created_by,
        )

        # Store user and password in memory
        self._users[user_id] = user
        self._user_passwords[user_id] = hashed_password
        self._password_history[user_id] = [hashed_password]

        # Save to persistent storage. PRB-024: the store is the source of truth (the login route and every
        # other server instance read it); an account that could not be stored does not exist, so a failure
        # here fails the creation instead of leaving an account only this process knows.
        try:
            self._storage.save_user(user, hashed_password, [hashed_password])
            logger.debug(f"User {user.username} saved to persistent storage")
        except Exception as e:
            self._users.pop(user_id, None)
            self._user_passwords.pop(user_id, None)
            self._password_history.pop(user_id, None)
            logger.error(
                "Failed to save user to persistent storage",
                extra={"user_id": user_id, "error": str(e)},
                exc_info=True
            )
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The account could not be stored; it was not created. Try again later.",
            )

        # Review of PR #70, m1: an account created by an administrator (POST /auth/users) is recorded with the
        # administrator as actor and the real route; the new account is the target. Creating an administrator account
        # is recorded a second time as a privileged event.
        self._log_audit_event(
            user_id=created_by or user_id,
            username=None if created_by else user.username,
            action="register_user",
            resource="/auth/users" if created_by else "/auth/register",
            result="success",
            details={"role": user.role.value, "target_user_id": user_id, "target_username": user.username,
                     "created_by": created_by},
        )
        if created_by and user.role == UserRole.ADMIN:
            self._log_audit_event(
                user_id=created_by,
                action="privileged_account_created",
                resource="/auth/users",
                result="success",
                details={"target_user_id": user_id, "role": user.role.value},
            )

        logger.info(
            "User registered",
            extra={
                "user_id": user_id,
                "username": user.username,
                "role": user.role.value,
            }
        )

        return user

    def login(
        self,
        login_request: LoginRequest,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None
    ) -> LoginResponse:
        """
        Authenticate user and return access token (ISO 27001 A.9.4.2).

        Implements:
        - Account lockout after failed attempts
        - Failed login tracking
        - Last login timestamp update
        - Security event logging

        Args:
            login_request: Login credentials
            ip_address: Client IP address (for audit)
            user_agent: Client user agent (for audit)

        Returns:
            LoginResponse with user and token

        Raises:
            HTTPException: If authentication fails

        Example:
            >>> auth = AuthService()
            >>> # Register user first
            >>> auth.register_user(UserCreate(...))
            >>> # Login
            >>> response = auth.login(LoginRequest(
            ...     username="john.doe",
            ...     password="SecureP@ssw0rd2025!"
            ... ))
            >>> response.user.username
            'john.doe'

        ISO 27001: A.9.4.2 (Secure log-on procedures)
        """
        # Find user by username or email
        user = self._find_user_by_username_or_email(login_request.username)

        if not user:
            self._log_audit_event(
                username=login_request.username,
                action="login_failed",
                resource="/auth/login",
                result="failure",
                ip_address=ip_address,
                user_agent=user_agent,
                details={"reason": "user_not_found"}
            )
            # Use generic error message to prevent user enumeration
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect username or password",
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Check if account is locked
        if user.is_locked:
            if user.locked_until and datetime.utcnow() < user.locked_until:
                self._log_audit_event(
                    user_id=user.id,
                    username=user.username,
                    action="login_failed",
                    resource="/auth/login",
                    result="failure",
                    ip_address=ip_address,
                    user_agent=user_agent,
                    details={"reason": "account_locked"}
                )
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Account is locked until {user.locked_until.isoformat()}"
                )
            else:
                # Unlock account if lockout period expired
                user.is_locked = False
                user.locked_until = None
                user.failed_login_attempts = 0

        # Check if account is active
        if not user.is_active:
            self._log_audit_event(
                user_id=user.id,
                username=user.username,
                action="login_failed",
                resource="/auth/login",
                result="failure",
                ip_address=ip_address,
                user_agent=user_agent,
                details={"reason": "account_inactive"}
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Account is inactive"
            )

        # Verify password
        hashed_password = self._user_passwords.get(user.id)
        if not hashed_password or not self.password_manager.verify_password(
            login_request.password,
            hashed_password
        ):
            # Increment failed login attempts
            user.failed_login_attempts += 1

            # Lock account if threshold exceeded
            if user.failed_login_attempts >= self.password_policy.lockout_threshold:
                user.is_locked = True
                user.locked_until = datetime.utcnow() + timedelta(
                    minutes=self.password_policy.lockout_duration_minutes
                )

                self._log_audit_event(
                    user_id=user.id,
                    username=user.username,
                    action="account_locked",
                    resource="/auth/login",
                    result="success",
                    ip_address=ip_address,
                    user_agent=user_agent,
                    details={
                        "reason": "excessive_failed_logins",
                        "failed_attempts": user.failed_login_attempts
                    }
                )

            self._log_audit_event(
                user_id=user.id,
                username=user.username,
                action="login_failed",
                resource="/auth/login",
                result="failure",
                ip_address=ip_address,
                user_agent=user_agent,
                details={
                    "reason": "invalid_password",
                    "failed_attempts": user.failed_login_attempts
                }
            )
            self._persist_login_state(user)   # PRB-024: the store is the source of truth

            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Incorrect username or password",
                headers={"WWW-Authenticate": "Bearer"},
            )

        # Check if password is expired
        if self.password_manager.is_password_expired(user.last_password_change):
            self._log_audit_event(
                user_id=user.id,
                username=user.username,
                action="login_failed",
                resource="/auth/login",
                result="failure",
                ip_address=ip_address,
                user_agent=user_agent,
                details={"reason": "password_expired"}
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Password has expired, please reset your password"
            )

        # Successful login - reset failed attempts
        user.failed_login_attempts = 0
        user.last_login = datetime.utcnow()
        self._persist_login_state(user)   # PRB-024: the store is the source of truth

        # Create access token
        token = self.token_manager.create_access_token(
            user_id=user.id,
            username=user.username,
            role=user.role
        )

        self._log_audit_event(
            user_id=user.id,
            username=user.username,
            action="login_success",
            resource="/auth/login",
            result="success",
            ip_address=ip_address,
            user_agent=user_agent,
            details={"role": user.role.value}
        )

        logger.info(
            "User logged in",
            extra={
                "user_id": user.id,
                "username": user.username,
                "role": user.role.value,
            }
        )

        return LoginResponse(user=user, token=token)

    def change_password(
        self,
        user_id: str,
        password_change: PasswordChange
    ) -> None:
        """
        Change user password (ISO 27001 A.9.4.3).

        Implements:
        - Current password verification
        - Password policy validation
        - Password history enforcement
        - Password change timestamp update

        Args:
            user_id: User identifier
            password_change: Password change request

        Raises:
            HTTPException: If validation fails

        ISO 27001: A.9.4.3 (Password management)

        CAPA-015 (found 2026-10-24): the change was kept in this process's memory only, while
        the login route reads the persistent user store — the OLD password kept working and the
        new one did not (and a user created after start-up got 404). The persistent store is now
        read and written; the in-memory caches follow it.
        """
        user = self._storage.get_user_by_id(user_id) or self._users.get(user_id)
        if not user:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="User not found"
            )
        stored = self._storage.get_user_password_data(user_id) or {}
        if stored.get("password_hash"):
            self._user_passwords[user_id] = stored["password_hash"]
            self._password_history[user_id] = list(stored.get("password_history") or [stored["password_hash"]])

        # Verify current password
        current_hash = self._user_passwords.get(user_id)
        if not current_hash or not self.password_manager.verify_password(
            password_change.current_password,
            current_hash
        ):
            self._log_audit_event(
                user_id=user_id,
                username=user.username,
                action="password_change_failed",
                resource="/auth/change-password",
                result="failure",
                details={"reason": "invalid_current_password"}
            )
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Current password is incorrect"
            )

        # Validate new password policy
        is_valid, errors = self.password_manager.validate_password_policy(
            password_change.new_password
        )
        if not is_valid:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Password policy violation: {', '.join(errors)}"
            )

        # Check password history
        password_history = self._password_history.get(user_id, [])
        if self.password_manager.is_password_in_history(
            password_change.new_password,
            password_history
        ):
            self._log_audit_event(
                user_id=user_id,
                username=user.username,
                action="password_change_failed",
                resource="/auth/change-password",
                result="failure",
                details={"reason": "password_in_history"}
            )
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Password was used recently. Cannot reuse last {self.password_policy.password_history_count} passwords"
            )

        # Hash new password
        new_hash = self.password_manager.hash_password(password_change.new_password)

        # Update password
        self._user_passwords[user_id] = new_hash
        user.last_password_change = datetime.utcnow()

        # Update password history
        password_history.insert(0, new_hash)
        self._password_history[user_id] = password_history[:self.password_policy.password_history_count]

        # Persist (CAPA-015): the login route reads the persistent store. A failure here must
        # fail the change — never report success for a password that does not work.
        user.last_password_change = datetime.utcnow()
        self._storage.save_user(user, new_hash, self._password_history[user_id])
        self._users[user_id] = user

        self._log_audit_event(
            user_id=user_id,
            username=user.username,
            action="password_changed",
            resource="/auth/change-password",
            result="success"
        )

        logger.info(
            "Password changed",
            extra={"user_id": user_id, "username": user.username}
        )

    def find_stored_user(self, identifier: str) -> Optional[User]:
        """RC-145 (PRB-035 F7a): the account by username or e-mail, read from the persistent store (the source of
        truth), never from this instance's copy, so a deactivation or lock made elsewhere is seen. None when absent
        or unreadable (the caller answers with the generic credential error)."""
        if not identifier:
            return None
        try:
            user = self._storage.get_user_by_username(identifier) or self._storage.get_user_by_email(identifier)
        except Exception as e:  # noqa: BLE001
            logger.error("Stored user lookup failed", extra={"error_type": type(e).__name__})
            return None
        if user is not None:
            self._refresh_cached_user(user)
        return user

    def _find_user_by_username_or_email(self, identifier: str) -> Optional[User]:
        """Find user by username or email."""
        for user in self._users.values():
            if user.username == identifier or user.email == identifier:
                return user
        return None

    def _load_users_from_storage(self) -> None:
        """
        Load all users from persistent storage into memory.

        This is called on startup to populate in-memory caches from
        encrypted disk storage, ensuring persistence across Cloud Run restarts.
        """
        try:
            # Get all users from persistent storage
            all_users = self._storage.list_all_users()

            for user in all_users:
                # Load user into memory
                self._users[user.id] = user

                # Load password hash from storage
                pwd_data = self._storage.get_user_password_data(user.id)
                if pwd_data:
                    self._user_passwords[user.id] = pwd_data['password_hash']
                    self._password_history[user.id] = pwd_data.get('password_history', [])

            logger.info(
                "Loaded users from persistent storage",
                extra={"user_count": len(all_users)}
            )
        except Exception as e:
            logger.error(
                "Failed to load users from storage",
                extra={"error": str(e)},
                exc_info=True
            )

    def _stored_password(self, user_id: str):
        """(hash, history) for a profile save, read from the persistent store only; (None, None) when the store gives
        none or cannot be read.

        Re-review of PR #70, R6: this fell back to this process's copy when the store gave nothing. That copy may be
        older than a password changed on another instance, and writing it back would undo that change. The store's
        reader swallows its own errors and answers None, so "unreadable" and "no data" cannot be told apart here —
        both refuse."""
        try:
            stored = self._storage.get_user_password_data(user_id)
        except Exception:
            stored = None
        if stored and stored.get("password_hash"):
            return stored["password_hash"], list(stored.get("password_history") or [stored["password_hash"]])
        return None, None

    def save_profile_keeping_password(self, user: User) -> bool:
        """Write a profile change (role, flags, last login, lockout) to the persistent store without touching the
        password: the stored hash and history are written back unchanged. Returns False — and writes nothing — when
        no password hash is known, because an empty hash would lock the user out (review of PR #70, m2: the
        administrator PATCH and the passkey sign-in wrote '' and always erased the history)."""
        password_hash, history = self._stored_password(user.id)
        if not password_hash:
            logger.error("Profile not saved: the password hash could not be read", extra={"user_id": user.id})
            return False
        self._storage.save_user(user, password_hash, history)
        return True

    def _persist_login_state(self, user: User) -> None:
        """Write lockout counters and last-login to the persistent store (PRB-024).

        The administrator routes now read the store; a lockout kept only in this process's memory would be
        invisible to them and lost on restart (the login ROUTE in authentication.py already persists it).
        Never writes without the stored password hash: an empty hash would lock the user out."""
        try:
            self.save_profile_keeping_password(user)
        except Exception as e:
            logger.error("Failed to persist login state", extra={"user_id": user.id, "error_type": type(e).__name__})

    def _refresh_cached_user(self, user: User) -> None:
        """Bring this process's copy of one account up to date with the persistent store (PRB-024)."""
        self._users[user.id] = user
        try:
            pwd = self._storage.get_user_password_data(user.id)
        except Exception:          # the profile was read; a password-read error is handled where it matters (R6)
            pwd = None
        if pwd and pwd.get("password_hash"):
            self._user_passwords[user.id] = pwd["password_hash"]
            self._password_history[user.id] = list(pwd.get("password_history") or [pwd["password_hash"]])

    def list_users(self) -> List[User]:
        """
        List all registered users — read from the persistent store, the source of truth.

        PRB-024: this returned the in-memory copy loaded once at start-up, so an account created afterwards
        (by the register route, an administrator on another instance, a restart elsewhere) was invisible to
        the administrator, and an account deleted elsewhere was still listed. The caches follow the store.

        Returns:
            List of all users

        ISO 27001: A.9.2.5 (Review of user access rights)
        """
        users = self._storage.list_all_users()
        current = {u.id for u in users}
        for stale in [uid for uid in self._users if uid not in current]:
            self._users.pop(stale, None)
            self._user_passwords.pop(stale, None)
            self._password_history.pop(stale, None)
        for user in users:
            self._refresh_cached_user(user)
        return users

    def get_user_by_id(self, user_id: str) -> Optional[User]:
        """Get a user by ID from the persistent store (PRB-024); None when the store has no such account."""
        user = self._storage.get_user_by_id(user_id)
        if user is None:
            self._users.pop(user_id, None)
            return None
        self._refresh_cached_user(user)
        return user

    def update_user(
        self,
        user_id: str,
        user_update,
        updated_by: Optional[str] = None,
    ) -> User:
        """Update a user's profile fields (the account is read from the persistent store, PRB-024)."""
        user = self.get_user_by_id(user_id)
        if not user:
            raise ValueError(f"User {user_id} not found")

        user = user.model_copy(deep=True)   # change a copy; the cache follows only a successful save
        update_data = user_update.model_dump(exclude_unset=True) if hasattr(user_update, 'model_dump') else user_update
        for field, value in update_data.items():
            if field in ('role',) and updated_by != user_id:
                # Role changes require admin — just set it
                pass
            if hasattr(user, field) and field not in ('id', 'created_at', 'password'):
                setattr(user, field, value)

        user.updated_at = datetime.utcnow()

        # Persist without touching the password (review of PR #70, m2): refuse rather than write an empty hash.
        if not self.save_profile_keeping_password(user):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The account could not be updated: its stored password could not be read. Nothing was changed.",
            )
        self._users[user_id] = user
        from .account_state import invalidate_account
        invalidate_account(user_id)   # RC-143: this instance sees the new state at once

        changed = {"fields_changed": sorted(update_data.keys())}
        if "role" in update_data and update_data["role"] is not None:
            changed["new_role"] = getattr(update_data["role"], "value", update_data["role"])
        self._log_audit_event("user_updated", f"user:{user_id}", "success",
                              user_id=updated_by or user_id, username=user.username, details=changed)
        return user

    def delete_user(self, user_id: str, deleted_by: Optional[str] = None) -> None:
        """Delete a user account (the account is read from the persistent store, PRB-024)."""
        user = self.get_user_by_id(user_id)
        if not user:
            raise ValueError(f"User {user_id} not found")

        # Remove from persistent storage first (review of PR #70, m3): the store returns False when it did not delete
        # (its errors are swallowed there); the account would still sign in, so that is reported, not a 204.
        if not self._storage.delete_user(user_id):
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="The account could not be deleted from the user store; it still exists and can sign in.",
            )

        # Remove from memory
        self._users.pop(user_id, None)
        self._user_passwords.pop(user_id, None)
        self._password_history.pop(user_id, None)
        from .account_state import invalidate_account
        invalidate_account(user_id)   # RC-143: a deleted account is refused at once on this instance

        # RC-145 (PRB-035 F7b): the account's passkeys (users/{id}/webauthn_credentials) go with it; a failure is
        # reported in the log and the audit record (the account itself is gone and can no longer sign in).
        removed = None
        try:
            from .passkey_cleanup import delete_all_credentials_for_user
            removed = delete_all_credentials_for_user(user_id)
        except Exception as e:  # noqa: BLE001
            logger.error("Passkeys of a deleted user not removed", extra={"user_id": user_id,
                                                                          "error_type": type(e).__name__})

        self._log_audit_event("user_deleted", f"user:{user_id}", "success",
                              user_id=deleted_by, username=user.username,
                              details={"passkeys_removed": removed if removed is not None else "failed"})

    def logout(self, token: str) -> None:
        """Revoke an access token (logout). The route records the audit event with its actor."""
        try:
            self.token_manager.revoke_token(token)
        except Exception as e:
            logger.warning(f"Token revocation failed: {e}")

    # CAPA-015 (RC-067): this service's action names -> audit event types.
    _AUDIT_EVENT_TYPES = {
        "register_user": "admin.user.created",
        "register_user_failed": "admin.user.created",
        # Release 2026-10-30 (merge of PR #70 under CAPA-015): an administrator account created by an administrator
        # is recorded a second time as a privileged event (#70, review m1) - a role assignment, not an access grant.
        "privileged_account_created": "authz.role.assigned",
        "login_success": "auth.login.success",
        "login_failed": "auth.login.failed",
        "account_locked": "auth.account.locked",
        "password_changed": "auth.password.change",
        "password_change_failed": "auth.password.change",
        "user_updated": "admin.user.modified",
        "user_deleted": "admin.user.deleted",
        "logout": "auth.logout",
    }

    def _log_audit_event(
        self,
        action: str,
        resource: str,
        result: str,
        user_id: Optional[str] = None,
        username: Optional[str] = None,
        ip_address: Optional[str] = None,
        user_agent: Optional[str] = None,
        details: Optional[dict] = None
    ) -> None:
        """Log security audit event (ISO 27001 A.12.4.1) to the durable audit trail.

        CAPA-015 (RC-067): was appended to a per-process list that vanished on every Cloud Run
        restart. Only identifiers, reason codes and allow-listed details are recorded (the
        record builder drops e-mail addresses and typed names)."""
        from app.core.logging.audit import emit_audit, AuditEventType, AuditOutcome, AuditSeverity

        event_type = AuditEventType(self._AUDIT_EVENT_TYPES.get(action, "authz.access.granted"))
        outcome = AuditOutcome.SUCCESS if result == "success" else AuditOutcome.FAILURE
        details = dict(details or {})
        target = resource.split(":", 1)[1] if resource.startswith("user:") else None
        # Release 2026-10-30 (merge of PR #70): #70 names the account an administrator created in
        # details["target_user_id"] (its resource is the route); recorded as the target, an identifier.
        target = target or (str(details.pop("target_user_id")) if details.get("target_user_id") else None)
        actor = self._users.get(user_id) if user_id else None
        # The username passed by update/delete is the TARGET's; never record it as the actor's.
        actor_username = actor.username if actor else (username if user_id and target in (None, user_id) else None)
        emit_audit(
            event_type,
            outcome,
            user_id=user_id,
            username=actor_username,
            role=getattr(actor, "role", None),
            reason=details.pop("reason", None) or (None if outcome == AuditOutcome.SUCCESS else action),
            resource_type="user" if target else None,
            resource_ids={"target_user_id": target} if target else None,
            details=details,
            ip_address=ip_address,
            severity=AuditSeverity.HIGH if event_type.value.startswith("admin.") else None,
        )


# Dependency for FastAPI routes
async def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    token_manager: TokenManager = Depends(get_token_manager)
) -> User:
    """
    FastAPI dependency to get current authenticated user.

    Args:
        credentials: Bearer token from Authorization header
        token_manager: Token manager instance

    Returns:
        Current user

    Raises:
        HTTPException: If authentication fails

    Example:
        @app.get("/protected")
        async def protected_route(user: User = Depends(get_current_user)):
            return {"message": f"Hello {user.username}"}
    """
    token = credentials.credentials

    try:
        token_data = token_manager.decode_token_data(token)

        # In production, retrieve user from database
        # For now, return a mock user based on token data
        user = User(
            id=token_data.user_id,
            username=token_data.username,
            email=f"{token_data.username}@example.com",
            full_name=token_data.username,
            role=token_data.role,
            is_active=True,
            is_locked=False,
            email_verified=True,
            created_at=datetime.utcnow(),
            updated_at=datetime.utcnow(),
        )

        return user

    except Exception as e:
        # RC-144 (PRB-035 F9b): the reason (expired, revoked, bad signature...) is logged by type only and never
        # returned; the caller always reads the same message.
        logger.warning("Token validation failed", extra={"error_type": type(e).__name__})
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=GENERIC_CREDENTIALS_ERROR,
            headers={"WWW-Authenticate": "Bearer"},
        )


async def get_current_active_user(
    current_user: User = Depends(get_current_user),
    # RC-143: the request's user store (the same dependency the auth routes use; tests override it)
    user_storage=Depends(get_user_storage),
) -> User:
    """
    FastAPI dependency to get current active user.

    Args:
        current_user: Current user from get_current_user

    Returns:
        Current active user

    Raises:
        HTTPException: If user is inactive

    Example:
        @app.get("/active-only")
        async def active_route(user: User = Depends(get_current_active_user)):
            return {"message": "Active users only"}
    """
    if not current_user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Inactive user"
        )

    # RC-143 (REQ-SAFE-068, PRB-035 F1): the token alone is not enough. The account is read from the persistent
    # store (short per-instance cache, app/security/account_state.py) and the request is refused when the account
    # no longer exists, is inactive or locked, or now holds another role than the token. 401 makes the client
    # refresh: the refresh route re-reads the account and issues a token with its current role, or ends the session.
    from starlette.concurrency import run_in_threadpool
    from .account_state import get_account_state_cache, refusal_reason, AccountStoreUnavailable
    try:
        stored = await run_in_threadpool(get_account_state_cache().get, current_user.id,
                                         getattr(user_storage, "lookup_user", None))
    except AccountStoreUnavailable:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Authentication service temporarily unavailable.",
        )
    reason = refusal_reason(stored, current_user.role)
    if reason:
        logger.warning("Request refused: account state", extra={"user_id": current_user.id, "reason": reason})
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=GENERIC_CREDENTIALS_ERROR,
            headers={"WWW-Authenticate": "Bearer"},
        )
    return stored


def require_role(required_role: UserRole):
    """
    FastAPI dependency factory to require specific role.

    Args:
        required_role: Required user role

    Returns:
        Dependency function

    Example:
        @app.get("/admin-only")
        async def admin_route(user: User = Depends(require_role(UserRole.ADMIN))):
            return {"message": "Admin only"}
    """
    async def role_checker(user: User = Depends(get_current_active_user)) -> User:
        if not RBACManager.can_manage_user(user.role, required_role):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role {required_role.value} or higher required"
            )
        return user

    return role_checker


def require_permission(required_permission: Permission):
    """
    FastAPI dependency factory to require specific permission.

    Args:
        required_permission: Required permission

    Returns:
        Dependency function

    Example:
        @app.delete("/images/{id}")
        async def delete_image(
            id: str,
            user: User = Depends(require_permission(Permission.IMAGE_DELETE))
        ):
            return {"message": "Image deleted"}
    """
    async def permission_checker(user: User = Depends(get_current_active_user)) -> User:
        if not RBACManager.has_permission(user.role, required_permission):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Permission {required_permission.value} required"
            )
        return user

    return permission_checker
