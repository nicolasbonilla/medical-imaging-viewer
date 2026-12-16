"""
Documents API Routes.

Endpoints for clinical document management with versioning.

@module api.routes.documents
"""

from fastapi import APIRouter, Depends, HTTPException, Query
from typing import Optional, List
from uuid import UUID
import math

from app.security import get_current_active_user, require_permission
from app.security.models import Permission, UserRole
from app.security.resource_access import (
    require_document_access, require_document_list_scope, require_study_access,
    require_version_access, authorize_patient_id, authorize_study_id, authorize_document_id,
)
from app.security.patient_access_dependency import require_patient_access
from app.security.ownership import initiators
from app.security.models import User
from app.core.logging import get_logger
from app.core.exceptions import NotFoundException, ValidationException
from app.core.interfaces.document_interface import IDocumentService
from app.core.container import get_document_service
from app.core.config import get_settings
from app.models.document_schemas import (
    DocumentCreate,
    DocumentUpdate,
    DocumentResponse,
    DocumentSummary,
    DocumentListResponse,
    DocumentSearch,
    DocumentVersionResponse,
    DocumentUploadInit,
    DocumentUploadInitResponse,
    DocumentUploadComplete,
    DocumentUploadCompleteResponse,
    VersionUploadInit,
    VersionUploadInitResponse,
    VersionUploadComplete,
    VersionUploadCompleteResponse,
    DocumentDownloadUrl,
    DocumentCategory,
    DocumentStatus,
)

logger = get_logger(__name__)
router = APIRouter(prefix="/documents", tags=["Documents"])

settings = get_settings()


# =============================================================================
# Document CRUD Endpoints (using Firestore via DI Container)
# =============================================================================

@router.get("", response_model=DocumentListResponse)
async def list_documents(
    patient_id: Optional[UUID] = Query(None, description="Filter by patient"),
    study_id: Optional[UUID] = Query(None, description="Filter by study"),
    category: Optional[DocumentCategory] = Query(None, description="Filter by category"),
    status: Optional[DocumentStatus] = Query(None, description="Filter by status"),
    query: Optional[str] = Query(None, description="Search in title/description"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    document_service: IDocumentService = Depends(get_document_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-028 - object-level authorization.
    _authorized=Depends(require_document_list_scope),
):
    """
    List documents with optional filters and pagination.
    """
    search = DocumentSearch(
        patient_id=patient_id,
        study_id=study_id,
        category=category,
        status=status,
        query=query,
        page=page,
        page_size=page_size,
    )

    documents, total = await document_service.search_documents(search)

    return DocumentListResponse(
        items=documents,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=math.ceil(total / page_size) if total > 0 else 1,
    )


@router.get("/patient/{patient_id}", response_model=DocumentListResponse)
async def list_patient_documents(
    patient_id: UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    document_service: IDocumentService = Depends(get_document_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-028 - object-level authorization.
    _authorized=Depends(require_patient_access),
):
    """
    List all documents for a specific patient.
    """
    documents, total = await document_service.list_patient_documents(
        patient_id, page, page_size
    )

    return DocumentListResponse(
        items=documents,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=math.ceil(total / page_size) if total > 0 else 1,
    )


@router.get("/study/{study_id}", response_model=DocumentListResponse)
async def list_study_documents(
    study_id: UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    document_service: IDocumentService = Depends(get_document_service),
    current_user: User = Depends(get_current_active_user),
    _authorized=Depends(require_study_access),   # CAPA-009 (RC-036)
):
    """
    List all documents linked to a study of a patient the caller may access.
    """
    documents, total = await document_service.list_study_documents(
        study_id, page, page_size
    )

    return DocumentListResponse(
        items=documents,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=math.ceil(total / page_size) if total > 0 else 1,
    )


@router.get("/{document_id}", response_model=DocumentResponse)
async def get_document(
    document_id: UUID,
    document_service: IDocumentService = Depends(get_document_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-028 - object-level authorization.
    _authorized=Depends(require_document_access),
):
    """
    Get a document by ID.
    """
    try:
        return await document_service.get_document(document_id)
    except NotFoundException as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.patch("/{document_id}", response_model=DocumentResponse)
async def update_document(
    document_id: UUID,
    data: DocumentUpdate,
    document_service: IDocumentService = Depends(get_document_service),
    # RC-146 (PRB-035 F3b): changing a document (its status included) is a change of the patient record.
    current_user: User = Depends(require_permission(Permission.PATIENT_UPDATE)),
    # CAPA-002 CA-2.1 RC-028 - object-level authorization.
    _authorized=Depends(require_document_access),
):
    """
    Update document metadata.
    """
    try:
        return await document_service.update_document(document_id, data)
    except NotFoundException as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete("/{document_id}")
async def delete_document(
    document_id: UUID,
    hard_delete: bool = Query(False, description="Permanently delete from storage"),
    document_service: IDocumentService = Depends(get_document_service),
    # RC-146 (PRB-035 F3a): marking a document entered-in-error is a change of the patient record (PATIENT_UPDATE)
    current_user: User = Depends(require_permission(Permission.PATIENT_UPDATE)),
    # CAPA-002 CA-2.1 RC-028 - object-level authorization.
    _authorized=Depends(require_document_access),
):
    """
    Delete a document. By default, marks as entered-in-error.
    Use hard_delete=true to permanently remove from storage (administrators only, RC-146).
    """
    if hard_delete and current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Permanent deletion requires an administrator")
    try:
        await document_service.delete_document(document_id, hard_delete=hard_delete)
        return {"status": "deleted", "document_id": str(document_id)}
    except NotFoundException as e:
        raise HTTPException(status_code=404, detail=str(e))


# =============================================================================
# Version Endpoints
# =============================================================================

@router.get("/{document_id}/versions", response_model=List[DocumentVersionResponse])
async def list_document_versions(
    document_id: UUID,
    document_service: IDocumentService = Depends(get_document_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-028 - object-level authorization.
    _authorized=Depends(require_document_access),
):
    """
    List all versions of a document.
    """
    return await document_service.list_versions(document_id)


@router.get("/versions/{version_id}", response_model=DocumentVersionResponse)
async def get_version(
    version_id: UUID,
    document_service: IDocumentService = Depends(get_document_service),
    current_user: User = Depends(get_current_active_user),
    _authorized=Depends(require_version_access),   # CAPA-009 (RC-036)
):
    """
    Get a specific version of a document of a patient the caller may access.
    """
    try:
        return await document_service.get_version(version_id)
    except NotFoundException as e:
        raise HTTPException(status_code=404, detail=str(e))


# =============================================================================
# Upload Endpoints
# =============================================================================

@router.post("/upload/init", response_model=DocumentUploadInitResponse)
async def init_upload(
    request: DocumentUploadInit,
    document_service: IDocumentService = Depends(get_document_service),
    current_user: User = Depends(get_current_active_user),
):
    """
    Initialize a new document upload.

    Returns a signed URL for direct upload to Google Cloud Storage.
    After uploading to the signed URL, call /upload/complete to finalize.
    """
    # CAPA-009 (RC-036): the patient must be one the caller may access, and a linked
    # study must belong to that same patient.
    await authorize_patient_id(request.patient_id, current_user)
    if request.study_id is not None:
        study_patient = await authorize_study_id(request.study_id, current_user)
        if str(study_patient) != str(request.patient_id):
            raise HTTPException(status_code=400, detail="The study does not belong to this patient")
    try:
        result = await document_service.init_upload(request)
        initiators.record("document-upload", getattr(result, "upload_id", None), current_user)
        return result
    except ValidationException as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/upload/complete", response_model=DocumentUploadCompleteResponse)
async def complete_upload(
    request: DocumentUploadComplete,
    document_service: IDocumentService = Depends(get_document_service),
    current_user: User = Depends(get_current_active_user),
):
    """
    Complete a document upload.

    Verifies the checksum and creates the document record.
    """
    initiators.authorize("document-upload", request.upload_id, current_user, "Upload")   # CAPA-009
    try:
        return await document_service.complete_upload(request)
    except ValidationException as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/versions/upload/init", response_model=VersionUploadInitResponse)
async def init_version_upload(
    request: VersionUploadInit,
    document_service: IDocumentService = Depends(get_document_service),
    current_user: User = Depends(get_current_active_user),
):
    """
    Initialize upload for a new document version.

    Returns a signed URL for uploading the new version.
    """
    await authorize_document_id(request.document_id, current_user)   # CAPA-009 (RC-036)
    try:
        result = await document_service.init_version_upload(request)
        initiators.record("version-upload", getattr(result, "upload_id", None), current_user)
        return result
    except NotFoundException as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValidationException as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/versions/upload/complete", response_model=VersionUploadCompleteResponse)
async def complete_version_upload(
    request: VersionUploadComplete,
    document_service: IDocumentService = Depends(get_document_service),
    current_user: User = Depends(get_current_active_user),
):
    """
    Complete a version upload.

    Creates the new version and updates the document.
    """
    initiators.authorize("version-upload", request.upload_id, current_user, "Upload")   # CAPA-009
    try:
        return await document_service.complete_version_upload(request)
    except ValidationException as e:
        raise HTTPException(status_code=400, detail=str(e))


# =============================================================================
# Download Endpoints
# =============================================================================

@router.get("/{document_id}/download-url", response_model=DocumentDownloadUrl)
async def get_download_url(
    document_id: UUID,
    version: Optional[int] = Query(None, description="Specific version (default: latest)"),
    expiration_minutes: int = Query(60, ge=1, le=1440),
    document_service: IDocumentService = Depends(get_document_service),
    current_user: User = Depends(get_current_active_user),
    _authorized=Depends(require_document_access),   # CAPA-009 (RC-036)
):
    """
    Get a signed download URL for a document of a patient the caller may access.

    Optionally specify a version number to download a specific version.
    """
    try:
        return await document_service.get_download_url(
            document_id,
            version=version,
            expiration_minutes=expiration_minutes,
        )
    except NotFoundException as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/patient/{patient_id}/download-urls", response_model=List[DocumentDownloadUrl])
async def get_patient_download_urls(
    patient_id: UUID,
    expiration_minutes: int = Query(60, ge=1, le=1440),
    document_service: IDocumentService = Depends(get_document_service),
    current_user: User = Depends(get_current_active_user),
    _authorized=Depends(require_patient_access),   # CAPA-009 (RC-036)
):
    """
    Get download URLs for all documents of a patient the caller may access.
    """
    return await document_service.get_patient_documents_urls(
        patient_id, expiration_minutes=expiration_minutes
    )
