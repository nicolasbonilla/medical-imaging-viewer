"""
Application configuration with secure environment variable management.

Implements ISO 27001 A.9.2.4 (Management of secret authentication information)
and A.10.1.2 (Key management).

@module core.config
"""

import os
import secrets
import warnings
from typing import List, Union
from functools import lru_cache
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class SecuritySettings(BaseSettings):
    """Security-specific settings (ISO 27001 A.9.4.2, A.9.4.3, A.10.1.1)."""

    # JWT Configuration (ISO 27001 A.9.4.2)
    JWT_SECRET_KEY: str = Field(default="", description="JWT signing secret key")
    JWT_ALGORITHM: str = Field(default="HS256")
    # CAPA-015 (RC-068, REQ-SEC-025): short-lived access token; the session continues through a
    # rotating refresh token (app/security/refresh_tokens.py). Was 60 min with no refresh at all.
    JWT_ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(default=15, ge=5, le=1440)
    JWT_REFRESH_TOKEN_EXPIRE_DAYS: int = Field(default=7, ge=1, le=30)   # legacy, unused
    # Refresh session: dies after this long without a refresh (idle) and, whatever happens, this
    # long after sign-in (absolute). Justification in refresh_tokens.py; owner decision D-2.
    REFRESH_TOKEN_IDLE_MINUTES: int = Field(default=30, ge=16, le=720)
    REFRESH_TOKEN_ABSOLUTE_HOURS: int = Field(default=12, ge=1, le=168)
    # Review m5: the immediately previous refresh token, presented again within this many seconds
    # while its successor is unused, gets the same successor (lost response / two tabs).
    REFRESH_TOKEN_REUSE_GRACE_SECONDS: int = Field(default=30, ge=0, le=120)

    # Password Policy (ISO 27001 A.9.4.3)
    PASSWORD_MIN_LENGTH: int = Field(default=12, ge=8, le=128)
    PASSWORD_REQUIRE_UPPERCASE: bool = True
    PASSWORD_REQUIRE_LOWERCASE: bool = True
    PASSWORD_REQUIRE_DIGIT: bool = True
    PASSWORD_REQUIRE_SPECIAL: bool = True
    PASSWORD_MAX_AGE_DAYS: int = Field(default=90, ge=30, le=365)
    PASSWORD_HISTORY_COUNT: int = Field(default=5, ge=3, le=24)

    # Account Lockout Policy (ISO 27001 A.9.4.2)
    ACCOUNT_LOCKOUT_THRESHOLD: int = Field(default=5, ge=3, le=10)
    ACCOUNT_LOCKOUT_DURATION_MINUTES: int = Field(default=30, ge=15, le=1440)

    # Encryption Configuration (ISO 27001 A.10.1.1, A.10.1.2)
    ENCRYPTION_MASTER_KEY: str = Field(default="", description="Master encryption key")
    KDF_ITERATIONS: int = Field(default=100_000, ge=100_000, le=1_000_000)
    KDF_ALGORITHM: str = Field(default="SHA256")
    KEY_ROTATION_DAYS: int = Field(default=90, ge=30, le=365)

    @field_validator('JWT_SECRET_KEY')
    @classmethod
    def validate_jwt_secret_key(cls, v: str) -> str:
        """Validate JWT secret key strength (ISO 27001 A.9.2.4)."""
        if not v:
            if os.getenv("ENVIRONMENT") == "production":
                raise ValueError("JWT_SECRET_KEY must be set in production environment")
            warnings.warn("JWT_SECRET_KEY not set, using temporary key. NEVER use in production!")
            return secrets.token_urlsafe(64)
        if len(v) < 32:
            raise ValueError("JWT_SECRET_KEY must be at least 32 characters long")
        return v

    @model_validator(mode="after")
    def refresh_idle_outlives_access_token(self):
        """CAPA-015 review M1: the client renews ~2 min before the access token expires; a refresh
        session that dies earlier would end every session at the first renewal. Refuse to start
        (Cloud Run then keeps the previous revision) instead of running with that configuration."""
        if self.REFRESH_TOKEN_IDLE_MINUTES <= self.JWT_ACCESS_TOKEN_EXPIRE_MINUTES + 2:
            raise ValueError(
                f"REFRESH_TOKEN_IDLE_MINUTES ({self.REFRESH_TOKEN_IDLE_MINUTES}) must be longer than "
                f"JWT_ACCESS_TOKEN_EXPIRE_MINUTES ({self.JWT_ACCESS_TOKEN_EXPIRE_MINUTES}) + 2 minutes"
            )
        return self

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=True, extra="ignore")


class Settings(BaseSettings):
    """Application settings with environment variable support."""

    # Application Configuration
    APP_NAME: str = Field(default="MS Brain MRI Viewer")
    APP_VERSION: str = Field(default="1.0.0")
    DEBUG: bool = Field(default=False)
    ENVIRONMENT: str = Field(default="production")
    API_V1_STR: str = Field(default="/api/v1")

    # Server Configuration
    HOST: str = Field(default="0.0.0.0")
    PORT: int = Field(default=8000, ge=1, le=65535)

    # CORS Configuration
    # Note: Annotated with Union[str, List[str]] to prevent Pydantic from JSON-decoding string values
    CORS_ORIGINS: Union[str, List[str]] = Field(default=["http://localhost:5173", "http://localhost:3000"])

    @field_validator('CORS_ORIGINS', mode='before')
    @classmethod
    def parse_cors_origins(cls, v) -> List[str]:
        if isinstance(v, str):
            # Parse comma-separated string
            return [origin.strip() for origin in v.split(',')]
        return v

    # Legacy properties for backward compatibility
    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15

    # PostgreSQL Database Configuration
    DB_HOST: str = Field(default="localhost")
    DB_PORT: int = Field(default=5432, ge=1, le=65535)
    DB_NAME: str = Field(default="medical_imaging")
    DB_USER: str = Field(default="postgres")
    DB_PASSWORD: str = Field(default="")
    DB_ECHO: bool = Field(default=False)  # SQL logging
    DB_POOL_SIZE: int = Field(default=20, ge=5, le=100)
    DB_MAX_OVERFLOW: int = Field(default=10, ge=0, le=50)
    DB_POOL_TIMEOUT: int = Field(default=30, ge=10, le=120)
    DB_POOL_RECYCLE: int = Field(default=1800, ge=300, le=7200)  # 30 min

    # Google Cloud Storage Configuration
    GCS_BUCKET_NAME: str = Field(default="brain-mri-medical-images")
    GCS_PROJECT_ID: str = Field(default="")
    GCS_CREDENTIALS_FILE: str = Field(default="")  # Empty = use default credentials in Cloud Run
    GCS_SIGNED_URL_EXPIRATION_MINUTES: int = Field(default=60, ge=5, le=1440)
    GCS_MAX_UPLOAD_CONCURRENCY: int = Field(default=4, ge=1, le=16)

    # Upload Configuration
    MAX_DICOM_UPLOAD_SIZE: int = Field(default=2_147_483_648, ge=1_000_000)  # 2GB
    MAX_DOCUMENT_UPLOAD_SIZE: int = Field(default=104_857_600, ge=1_000_000)  # 100MB
    ALLOWED_DOCUMENT_TYPES: List[str] = Field(default=[
        "application/pdf",
        "application/msword",
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "image/jpeg",
        "image/png"
    ])

    @field_validator('ALLOWED_DOCUMENT_TYPES', mode='before')
    @classmethod
    def parse_allowed_document_types(cls, v):
        if isinstance(v, str):
            return [t.strip() for t in v.split(',')]
        return v

    # Upload Configuration
    MAX_UPLOAD_SIZE: int = Field(default=524_288_000, ge=1_000_000, le=1_073_741_824)
    ALLOWED_EXTENSIONS: List[str] = Field(default=[".dcm", ".nii", ".nii.gz", ".img", ".hdr"])

    @field_validator('ALLOWED_EXTENSIONS', mode='before')
    @classmethod
    def parse_allowed_extensions(cls, v):
        if isinstance(v, str):
            return [ext.strip() for ext in v.split(',')]
        return v

    # Redis Configuration
    REDIS_HOST: str = Field(default="localhost")
    REDIS_PORT: int = Field(default=6379, ge=1, le=65535)
    REDIS_DB: int = Field(default=0, ge=0, le=15)
    REDIS_PASSWORD: str = Field(default="")
    REDIS_MAX_CONNECTIONS: int = Field(default=50, ge=1, le=1000)

    # Cache TTL
    CACHE_STORAGE_FILES_TTL: int = Field(default=300, ge=60, le=3600)
    CACHE_IMAGES_TTL: int = Field(default=1800, ge=300, le=7200)
    CACHE_METADATA_TTL: int = Field(default=600, ge=60, le=3600)
    CACHE_DEFAULT_TTL: int = Field(default=3600, ge=300, le=86400)

    # Logging (ISO 27001 A.12.4.1)
    LOG_LEVEL: str = Field(default="INFO")
    LOG_FORMAT: str = Field(default="json")
    LOG_FILE: str = Field(default="logs/app.log")
    LOG_MAX_BYTES: int = Field(default=10_485_760, ge=1_000_000)
    LOG_BACKUP_COUNT: int = Field(default=10, ge=1, le=100)

    @field_validator('LOG_LEVEL')
    @classmethod
    def validate_log_level(cls, v: str) -> str:
        valid_levels = ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"]
        v_upper = v.upper()
        if v_upper not in valid_levels:
            raise ValueError(f"LOG_LEVEL must be one of: {', '.join(valid_levels)}")
        return v_upper

    # AI/ML Configuration
    VERTEX_AI_PROJECT_ID: str = Field(default="", description="GCP project for Vertex AI endpoints")
    VERTEX_AI_REGION: str = Field(default="us-central1")
    VERTEX_AI_ENDPOINT_INTERACTIVE: str = Field(default="", description="Endpoint ID for interactive segmentation (SAM-Med3D/nnInteractive)")
    VERTEX_AI_ENDPOINT_AUTO: str = Field(default="", description="Endpoint ID for auto brain segmentation (SynthSeg)")
    VERTEX_AI_ENDPOINT_ANOMALY: str = Field(default="", description="Endpoint ID for brain anomaly detection")
    AI_INFERENCE_TIMEOUT_SECONDS: int = Field(default=120, ge=30, le=600)
    AI_MAX_CONCURRENT_REQUESTS: int = Field(default=5, ge=1, le=20)

    # Validated Clinical Tools Configuration
    LSTAI_ENDPOINT: str = Field(default="", description="LST-AI sidecar HTTP endpoint (e.g., http://lst-ai:5000)")
    LSTAI_ENABLED: bool = Field(default=False)
    LSTAI_TIMEOUT_SECONDS: int = Field(default=900, ge=60, le=3600)
    SYNTHSEG_ENDPOINT: str = Field(default="", description="SynthSeg sidecar HTTP endpoint (e.g., http://synthseg:5001)")
    SYNTHSEG_ENABLED: bool = Field(default=False)
    SYNTHSEG_TIMEOUT_SECONDS: int = Field(default=300, ge=60, le=1200)
    MINDGLIDE_ENDPOINT: str = Field(default="", description="mindGlide sidecar HTTP endpoint (e.g., http://mindglide:5002)")
    MINDGLIDE_ENABLED: bool = Field(default=False)
    MINDGLIDE_TIMEOUT_SECONDS: int = Field(default=600, ge=60, le=1800)
    # FLAMeS — vanguard externally-validated single-FLAIR MS-lesion segmenter
    # (nnU-Net v2, Dataset004_WML, CC-BY-4.0; Dice 0.74 / F1 0.78). Runs as a
    # scale-to-zero Cloud Run GPU (L4) worker OUT of the main service, over a
    # GCS-URI contract (no shared volume — Cloud Run services don't share a FS).
    # Dark until FLAMES_ENABLED=true and FLAMES_ENDPOINT are set post-deploy.
    FLAMES_ENDPOINT: str = Field(default="", description="FLAMeS GPU worker URL (Cloud Run, e.g., https://flames-worker-xxxxx.run.app)")
    FLAMES_ENABLED: bool = Field(default=False)
    # Skull removal for the in-browser AI (REQ-FUNC-115): a private, CPU-only, scale-to-zero worker. Dark until both are set.
    SKULL_STRIP_ENABLED: bool = Field(default=False)
    SKULL_STRIP_ENDPOINT: str = Field(default="", description="Skull-removal worker URL (Cloud Run)")
    SKULL_STRIP_TIMEOUT_SECONDS: int = Field(default=180, ge=30, le=280)
    FLAMES_TIMEOUT_SECONDS: int = Field(default=900, ge=60, le=3600)
    FLAMES_THRESHOLD: float = Field(default=0.5, ge=0.05, le=0.95, description="Lesion-probability binarization threshold")
    CLINICAL_TOOLS_SHARED_VOLUME: str = Field(default="/tmp/clinical-tools-shared", description="Shared volume for NIfTI I/O with sidecar containers")

    # CALM-MS conformal second-reader (REQ-FUNC-CALM-001) — INVESTIGATIONAL / research
    # only. Default OFF. The clinical guarantee is valid only for FLAMeS-derived
    # probability maps on the calibration grid, and full V&V (mimic-cohort validation,
    # reader study, PCCP) is NOT yet complete, so the endpoint stays dark until enabled.
    CALM_MS_RESEARCH_ENABLED: bool = Field(default=False)

    # Self-registration (PRB-020, REQ-SEC-030/031) — default OFF. Accounts are created by an
    # administrator (POST /api/v1/auth/users). When true, POST /api/v1/auth/register creates a VIEWER
    # account for anyone who can reach the server; it is IGNORED unless ENVIRONMENT is development, local, test or testing
    # (app.security.registration_policy): offering a device that is not CE-marked to anyone who signs up
    # can count as "making available" under EU MDR arts. 2(27), 6. Turning it on in production needs a
    # code change, a code review and the owner's regulatory decision.
    SELF_REGISTRATION_ENABLED: bool = Field(default=False)

    # Longitudinal TP2->TP1 registration "verified change" flip (REQ-FUNC-LONG-010) —
    # INVESTIGATIONAL. Default OFF and PERMANENTLY blocked on in-hand data: the registration
    # service runs in SHADOW (truthfully co-registered overlay; registration_verified stays
    # false, candidate firewall intact), but asserting VERIFIED change needs a lesion-scale QC
    # gate + validation on adjudicated multi-session intensity pairs that public data cannot
    # provide (see docs/longitudinal-registration/REG-VV-DOSSIER.md). Do NOT flip without a
    # green dossier + code review.
    LONG_REGISTRATION_VERIFIED_ENABLED: bool = Field(default=False)

    # Claude API Configuration (for report generation)
    ANTHROPIC_API_KEY: str = Field(default="", description="Anthropic API key for Claude")
    # REQ-SAFE-051 / RC-106 (DRAFT, PENDING owner approval): the model of the verified report's two comments. Only
    # an id of brain_report_service.REPORT_MODELS is called (claude-sonnet-5-5, claude-haiku-5-5); any other id —
    # the former default claude-sonnet-4-5-20250929, retiring on 2026-11-30, included — gives a measurements-only
    # report with the reason stated. Production does not set CLAUDE_MODEL, so this default is what it calls.
    CLAUDE_MODEL: str = Field(default="claude-sonnet-5-5")
    CLAUDE_MAX_TOKENS: int = Field(default=4096, ge=256, le=16384)
    # REQ-SAFE-051 / RC-105 (DRAFT): the kill switch of the AI comments. false (REPORT_LLM_ENABLED=false): no model
    # is called; every report is the code-written measurements with the note "interpretive text not requested".
    REPORT_LLM_ENABLED: bool = Field(default=True)

    # REQ-FUNC-120 / RC-132 (DRAFT): the reader-study set read WITHOUT the AI draft first — the share of images, chosen
    # by a keyed hash of the image id (services/lesion_review_record.py). 0 (the default) switches the set off; a study
    # sets it (e.g. 0.2) AND its own secret key — without a key the set stays off, so no reader can predict it from
    # the source code.
    READER_STUDY_UNAIDED_FRACTION: float = Field(default=0.0, ge=0.0, le=1.0)
    READER_STUDY_KEY: str = Field(default="")

    # WebAuthn / Passkeys Configuration
    WEBAUTHN_RP_ID: str = Field(default="brain-mri-476110.web.app", description="Relying Party ID (domain)")
    WEBAUTHN_RP_NAME: str = Field(default="MSTool-AI", description="Relying Party display name")
    WEBAUTHN_ORIGIN: str = Field(default="https://brain-mri-476110.web.app", description="Expected origin for WebAuthn")

    # MCP (Model Context Protocol) Configuration
    MCP_ENABLED: bool = Field(default=False)
    MCP_IMAGING_PORT: int = Field(default=8001, ge=1, le=65535)
    MCP_SEGMENTATION_PORT: int = Field(default=8002, ge=1, le=65535)
    MCP_REPORT_PORT: int = Field(default=8003, ge=1, le=65535)
    MCP_PACS_PORT: int = Field(default=8004, ge=1, le=65535)
    MCP_MS_CLINICAL_PORT: int = Field(default=8005, ge=1, le=65535)

    # PACS / DICOM Connectivity
    PACS_HOST: str = Field(default="", description="PACS server hostname or IP")
    PACS_PORT: int = Field(default=104, ge=1, le=65535)
    PACS_AE_TITLE: str = Field(default="", description="PACS Application Entity title")
    PACS_CALLING_AE: str = Field(default="BRAIN_VIEWER", description="Local AE title for C-FIND/C-MOVE")

    # Performance Optimization Flags
    ENABLE_BINARY_PROTOCOL: bool = Field(default=False)
    ENABLE_WEBSOCKET: bool = Field(default=False)
    WEBSOCKET_MAX_CONNECTIONS: int = Field(default=100, ge=10, le=10000)
    WEBSOCKET_HEARTBEAT_INTERVAL: int = Field(default=30, ge=10, le=300)

    ENABLE_PREFETCHING: bool = Field(default=True)
    PREFETCH_SLICES: int = Field(default=3, ge=1, le=10)
    PREFETCH_PRIORITY: str = Field(default="normal")

    USE_REDIS_SCAN: bool = Field(default=True)
    REDIS_SCAN_COUNT: int = Field(default=100, ge=10, le=1000)

    ENABLE_CACHE_WARMING: bool = Field(default=False)
    CACHE_WARMING_ON_STARTUP: bool = Field(default=False)

    # Single quality gate (REQ-FUNC-117, REQ-SAFE-054, RC-123/RC-126; DRAFT, PENDING owner approval). OFF: the
    # longitudinal routes behave exactly as before. ON: every comparison is decided by the gate, which fails
    # closed — while the 'quality-gate' agent is not approved or a switch is off, NO comparison shows candidates
    # (owner decision D-QG-2: switch it on together with MSTOOL_AGENTS_SWITCH / MSTOOL_AGENT_SWITCH__QUALITY_GATE).
    QUALITY_GATE_ENFORCED: bool = Field(default=False)
    # Twelfth review of PR #81 (K1/K5): the DEDICATED HMAC-SHA256 secret of the gate's signed decision and run tokens
    # (Secret Manager in production). Empty: a key derived from the server secret for this purpose only is used (never
    # the JWT signing key itself) — set it before switching the gate on (D-QG-2).
    QUALITY_GATE_TOKEN_SECRET: str = Field(default="")

    # Security Middleware Configuration (ISO 27001 A.14.2.1)
    RATE_LIMIT_ENABLED: bool = Field(default=True)
    INPUT_VALIDATION_ENABLED: bool = Field(default=True)
    # RC-147 (PRB-035 F2a): detection only by default. The middleware now runs on every route (it never did: '/' in
    # its exempt list matched every path), records what it would refuse (field and rule, never the value) and lets
    # the request go on. Blocking (True) is an owner decision after the false-positive check the RMF requires: the
    # keyword rules refuse ordinary text (a surname such as Richard contains CHAR, "stable" contains TABLE).
    INPUT_VALIDATION_STRICT: bool = Field(default=False)

    # TLS/SSL Configuration (ISO 27001 A.13.1.1, A.13.2.1)
    TLS_ENABLED: bool = Field(default=False)
    TLS_CERT_FILE: str = Field(default="/path/to/cert.pem")
    TLS_KEY_FILE: str = Field(default="/path/to/key.pem")
    TLS_MIN_VERSION: str = Field(default="1.3")
    TLS_ENFORCE_HTTPS: bool = Field(default=True)
    TLS_REDIRECT_TO_HTTPS: bool = Field(default=False)

    # HSTS Configuration
    HSTS_ENABLED: bool = Field(default=False)
    HSTS_MAX_AGE: int = Field(default=31536000, ge=86400)  # 1 year minimum
    HSTS_INCLUDE_SUBDOMAINS: bool = Field(default=True)
    HSTS_PRELOAD: bool = Field(default=False)

    # Security Headers Configuration
    SECURITY_HEADER_LEVEL: str = Field(default="STANDARD")
    CUSTOM_CSP: str = Field(default="")
    CSP_REPORT_URI: str = Field(default="")

    # Allowed Hosts (Host header validation)
    ALLOWED_HOSTS: List[str] = Field(default=[])

    @field_validator('ALLOWED_HOSTS', mode='before')
    @classmethod
    def parse_allowed_hosts(cls, v):
        if isinstance(v, str):
            return [host.strip() for host in v.split(',') if host.strip()]
        return v

    @field_validator('TLS_MIN_VERSION')
    @classmethod
    def validate_tls_version(cls, v: str) -> str:
        valid_versions = ["1.2", "1.3"]
        if v not in valid_versions:
            raise ValueError(f"TLS_MIN_VERSION must be one of: {', '.join(valid_versions)}")
        return v

    @field_validator('SECURITY_HEADER_LEVEL')
    @classmethod
    def validate_security_header_level(cls, v: str) -> str:
        valid_levels = ["MINIMAL", "STANDARD", "STRICT", "PARANOID"]
        v_upper = v.upper()
        if v_upper not in valid_levels:
            raise ValueError(f"SECURITY_HEADER_LEVEL must be one of: {', '.join(valid_levels)}")
        return v_upper

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=True, extra="ignore")

    def model_post_init(self, __context) -> None:
        """Post-initialization: Load security settings and validate."""
        # Load security settings
        security = SecuritySettings()
        
        # Update legacy fields
        self.SECRET_KEY = security.JWT_SECRET_KEY
        self.ALGORITHM = security.JWT_ALGORITHM
        self.ACCESS_TOKEN_EXPIRE_MINUTES = security.JWT_ACCESS_TOKEN_EXPIRE_MINUTES

        # Security warnings for production
        if self.ENVIRONMENT == "production":
            if self.DEBUG:
                warnings.warn("DEBUG mode enabled in production. This is a security risk.")


@lru_cache()
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()
