from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime
import asyncio
import warnings
import sys
from contextlib import asynccontextmanager

from app.core.config import get_settings
from app.core.logging import setup_logging, get_logger, AuditMiddleware
from app.core.logging.middleware import LoggingMiddleware
from app.core.security import (
    RateLimitMiddleware,
    IPBlacklistMiddleware,
    InputValidationMiddleware,
    TLSEnforcementMiddleware,
    SecurityHeaderLevel,
)
from app.core.security.baseline_headers import BaselineSecurityHeadersMiddleware
from app.core.exception_handlers import register_exception_handlers
from app.core.container import init_container
from app.api.routes import auth, imaging, segmentation, segmentation_regions, segmentation_analysis, websocket, authentication, patients, studies, documents, ai_segmentation, ai_report, clinical_tools, dicomweb, fhir, conformal
from app.api.routes import agent_scope
from app.models.schemas import HealthCheck
from app.security.agent_scope import AgentScopeMiddleware

settings = get_settings()

# Suppress RuntimeWarnings for unawaited coroutines during development server reload
# These warnings occur when Uvicorn's --reload kills pending requests
# In production (without --reload), these warnings won't appear
if settings.DEBUG:
    warnings.filterwarnings(
        "ignore",
        message="coroutine.*was never awaited",
        category=RuntimeWarning
    )
    # Also suppress at sys level for warnings from external packages like starlette
    if not sys.warnoptions:
        warnings.simplefilter("ignore", RuntimeWarning)

# Initialize structured logging
setup_logging()
logger = get_logger(__name__)

logger.info(
    "Starting MS Brain MRI Viewer API",
    extra={
        "version": settings.APP_VERSION,
        "debug": settings.DEBUG,
        "log_level": settings.LOG_LEVEL
    }
)


# Lifespan event handler for startup and shutdown
@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Lifespan event handler for application startup and shutdown.
    Replaces deprecated on_event decorators.
    """
    # Startup: Create default admin user if no users exist
    try:
        from app.api.routes.auth import auth_service
        from app.security.models import UserCreate, UserRole

        # Check if any users exist in AuthService
        all_users = auth_service.list_users()

        if len(all_users) == 0:
            import secrets
            logger.info("No users found in AuthService - creating default admin user")

            # Create default admin user — credentials from environment (IEC 62304 REQ-SEC-003)
            import os
            username = os.environ.get("ADMIN_DEFAULT_USERNAME", "admin")
            password = os.environ.get("ADMIN_DEFAULT_PASSWORD")
            if not password:
                password = secrets.token_urlsafe(32)
                logger.warning(
                    "SECURITY: No ADMIN_DEFAULT_PASSWORD env var set. "
                    "Generated random password. Set ADMIN_DEFAULT_PASSWORD "
                    "environment variable for deterministic admin setup."
                )
            email = os.environ.get("ADMIN_DEFAULT_EMAIL", "admin@mstool-ai.com")
            full_name = "Administrator"

            user_create = UserCreate(
                username=username,
                email=email,
                password=password,
                full_name=full_name,
                role=UserRole.ADMIN
            )

            # Register user through AuthService (same as registration endpoint)
            created_user = auth_service.register_user(user_create)

            logger.info(
                "Default admin user created successfully",
                extra={
                    "username": username,
                    "user_id": created_user.id,
                    "role": created_user.role.value
                }
            )
            logger.warning(
                "SECURITY WARNING: Default admin credentials in use. "
                "Change password immediately after first login!"
            )
        else:
            logger.info(f"AuthService initialized with {len(all_users)} existing users")
    except Exception as e:
        logger.error(f"Failed to initialize default admin user: {e}", exc_info=True)
        # Don't fail startup - allow app to run even if user creation fails

    # Eleventh review of PR #78, C4 (REQ-SAFE-019; DRAFT): the verified report's device-word list (RC-065) is built
    # here, once, not inside the first report request's 30 s budget
    try:
        from app.services.brain_report_service import warm_report_word_lists
        await asyncio.to_thread(warm_report_word_lists)
    except Exception as e:  # noqa: BLE001 — the first request then builds it (the check never runs without it)
        logger.error(f"Report word-list warm-up failed: {type(e).__name__}")

    yield

    # Shutdown: gracefully handle shutdown
    logger.info("Application shutdown initiated - waiting for pending tasks")
    # CAPA-015 (RC-067): write queued audit records before the instance goes away (Cloud Run
    # allows ~10 s after SIGTERM; every record is already on stdout regardless).
    try:
        from app.core.logging.audit_sink import get_durable_audit_sink
        drained = await asyncio.to_thread(get_durable_audit_sink().flush, 5.0, True)
        if not drained:
            logger.error("AUDIT_SINK_SHUTDOWN_NOT_DRAINED", extra=get_durable_audit_sink().status())
    except Exception as e:  # noqa: BLE001
        logger.error(f"Audit sink flush at shutdown failed: {e}")
    # RC-106 (fifth review of PR #78, V4): the report's one shared provider client and its connection pool
    try:
        from app.services.brain_report_service import close_report_clients
        await close_report_clients()
    except Exception as e:  # noqa: BLE001
        logger.error(f"Report client close at shutdown failed: {type(e).__name__}")
    await asyncio.sleep(0.1)
    logger.info("Application shutdown complete")


def api_docs_enabled(environment: str) -> bool:
    """RC-149 (PRB-035 F11c): the interactive API description (/api/docs, /api/redoc, /api/openapi.json) is a map
    of every route for anyone who can reach the server; it is not served in production."""
    return (environment or "").strip().lower() != "production"


_docs_on = api_docs_enabled(getattr(settings, "ENVIRONMENT", "production"))

# Create FastAPI app with lifespan
app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="MS Brain MRI Viewer API — Multiple Sclerosis lesion analysis",
    docs_url="/api/docs" if _docs_on else None,
    redoc_url="/api/redoc" if _docs_on else None,
    openapi_url="/api/openapi.json" if _docs_on else None,
    lifespan=lifespan
)

# Initialize Dependency Injection Container
container = init_container()
app.container = container

logger.info("DI Container initialized and attached to app")

# Register exception handlers (MUST be before routes)
register_exception_handlers(app)

# RC-121 (HAZ-021, agent platform; DRAFT, PENDING owner approval): an AI agent's study-scoped capability.
# Added first, so it is the INNERMOST layer: the audit and logging layers see its refusals, and the scope it sets
# is current for the routes' object-level checks. Requests without the header pass unchanged.
app.add_middleware(AgentScopeMiddleware)

# Add IP blacklist middleware (ISO 27001 A.13.1.3 - MUST be first to block malicious IPs)
app.add_middleware(IPBlacklistMiddleware)

# Add rate limit middleware (ISO 27001 A.12.2.1 - DoS protection)
rate_limit_enabled = getattr(settings, 'RATE_LIMIT_ENABLED', True)
app.add_middleware(RateLimitMiddleware, enabled=rate_limit_enabled)

# Add input validation middleware (ISO 27001 A.14.2.1 - Injection prevention)
validation_enabled = getattr(settings, 'INPUT_VALIDATION_ENABLED', True)
validation_strict = getattr(settings, 'INPUT_VALIDATION_STRICT', False)   # RC-147: detection by default
app.add_middleware(
    InputValidationMiddleware,
    enabled=validation_enabled,
    strict_mode=validation_strict
)

# Add audit middleware (ISO 27001 A.12.4.1 - Security logging)
app.add_middleware(AuditMiddleware)

# Add logging middleware (Operational logging)
app.add_middleware(LoggingMiddleware)

# Configure CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# RC-149 (PRB-035 F11a): baseline security headers on EVERY response, independent of TLS_ENABLED (which is off on
# Cloud Run). Added after CORS, so it is outside it and also covers preflight and error answers.
app.add_middleware(BaselineSecurityHeadersMiddleware)

# Add TLS enforcement middleware (ISO 27001 A.13.1.1, A.13.2.1 - MUST be after CORS)
tls_enabled = getattr(settings, 'TLS_ENABLED', False)
if tls_enabled:
    # Parse security header level
    header_level_str = getattr(settings, 'SECURITY_HEADER_LEVEL', 'STANDARD')
    header_level = SecurityHeaderLevel[header_level_str]

    # Parse allowed hosts
    allowed_hosts = getattr(settings, 'ALLOWED_HOSTS', [])
    if not allowed_hosts:
        allowed_hosts = None  # No restriction if empty

    app.add_middleware(
        TLSEnforcementMiddleware,
        enabled=tls_enabled,
        enforce_https=getattr(settings, 'TLS_ENFORCE_HTTPS', True),
        redirect_to_https=getattr(settings, 'TLS_REDIRECT_TO_HTTPS', False),
        security_header_level=header_level,
        hsts_enabled=getattr(settings, 'HSTS_ENABLED', False),
        hsts_max_age=getattr(settings, 'HSTS_MAX_AGE', 31536000),
        hsts_include_subdomains=getattr(settings, 'HSTS_INCLUDE_SUBDOMAINS', True),
        hsts_preload=getattr(settings, 'HSTS_PRELOAD', False),
        custom_csp=getattr(settings, 'CUSTOM_CSP', None) or None,
        report_uri=getattr(settings, 'CSP_REPORT_URI', None) or None,
        allowed_hosts=allowed_hosts,
    )

    logger.info(
        "TLS enforcement enabled",
        extra={
            "enforce_https": getattr(settings, 'TLS_ENFORCE_HTTPS', True),
            "hsts_enabled": getattr(settings, 'HSTS_ENABLED', False),
            "security_level": header_level_str,
            "iso27001_control": "A.13.1.1, A.13.2.1"
        }
    )


# Health check endpoint
@app.get("/", response_model=HealthCheck, tags=["Health"])
async def health_check():
    """Health check endpoint."""
    return HealthCheck(
        status="healthy",
        version=settings.APP_VERSION,
        timestamp=datetime.utcnow()
    )


@app.get("/api/health", response_model=HealthCheck, tags=["Health"])
async def api_health_check():
    """API health check endpoint."""
    return HealthCheck(
        status="healthy",
        version=settings.APP_VERSION,
        timestamp=datetime.utcnow()
    )


if settings.DEBUG:
    @app.post("/api/debug/init-db", tags=["Debug"])
    async def init_database():
        """Initialize database (for first deployment) - Now uses Firebase."""
        try:
            from app.core.firebase import get_firebase_app, get_firestore_client
            # Initialize Firebase
            get_firebase_app()
            db = get_firestore_client()
            # Test connection by trying to access collections
            db.collection("patients").limit(1).get()
            return {"status": "success", "message": "Firebase Firestore initialized and connected"}
        except Exception as e:
            return {"status": "error", "message": str(e)}

    @app.get("/api/debug/users", tags=["Debug"])
    async def debug_users():
        """Debug endpoint to check registered users."""
        from app.api.routes.auth import auth_service
        users = auth_service.list_users()

        # Check password storage
        password_info = {}
        for user in users:
            has_password = user.id in auth_service._user_passwords
            password_info[user.username] = {
                "user_id": user.id,
                "has_password_hash": has_password
            }

        return {
            "user_count": len(users),
            "users": [{"id": u.id, "username": u.username, "role": u.role.value} for u in users],
            "password_storage": password_info
        }


# Include routers
# Authentication routes (ISO 27001 A.9.4.2)
app.include_router(authentication.router, prefix=settings.API_V1_STR)
app.include_router(auth.router, prefix=settings.API_V1_STR)
app.include_router(imaging.router, prefix=settings.API_V1_STR)
app.include_router(segmentation.router, prefix=settings.API_V1_STR)
# Region classification/zone-map and analysis endpoints, split out of
# segmentation.py (C3). Same /segmentation prefix; registered after the CRUD
# router so no route is shadowed.
app.include_router(segmentation_regions.router, prefix=settings.API_V1_STR)
app.include_router(segmentation_analysis.router, prefix=settings.API_V1_STR)
app.include_router(websocket.router, prefix=settings.API_V1_STR)

# AI routes (Brain segmentation, anomaly detection, report generation)
app.include_router(ai_segmentation.router, prefix=settings.API_V1_STR)
app.include_router(ai_report.router, prefix=settings.API_V1_STR)

# Validated clinical tools (LST-AI, SynthSeg)
app.include_router(clinical_tools.router, prefix=settings.API_V1_STR)

# CALM-MS conformal second-reader (investigational; dark unless CALM_MS_RESEARCH_ENABLED)
app.include_router(conformal.router, prefix=settings.API_V1_STR)

# EHR routes (Patient management)
app.include_router(patients.router, prefix=settings.API_V1_STR)

# EHR routes (Study management) - Firebase/Firestore backend
app.include_router(studies.router, prefix=settings.API_V1_STR)

# EHR routes (Document management) - Firebase/Firestore backend
app.include_router(documents.router, prefix=settings.API_V1_STR)

# DICOMweb PACS integration (QIDO-RS search, WADO-RS import)
app.include_router(dicomweb.router, prefix=settings.API_V1_STR)

# HL7 FHIR interoperability (ImagingStudy, DiagnosticReport, Patient)
app.include_router(fhir.router, prefix=settings.API_V1_STR)

# Agent platform: study-scoped capability for an agent run (RC-121; issues a signed token, stores nothing)
app.include_router(agent_scope.router, prefix=settings.API_V1_STR)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=settings.HOST,
        port=settings.PORT,
        reload=settings.DEBUG,
        log_level=settings.LOG_LEVEL.lower()
    )
