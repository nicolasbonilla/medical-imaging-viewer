"""
API routes for segmentation operations.
"""

from fastapi import APIRouter, HTTPException, status, Query, Body, Depends, Request
from fastapi.responses import Response
from typing import List, Optional
from datetime import datetime
import numpy as np

import io
import struct

from app.core.security.baseline_headers import PATIENT_DATA_CACHE_CONTROL  # RC-149
from app.security import get_current_active_user, require_permission
from app.security.models import User, Permission
# CAPA-002 CA-2.1 (RC-029): object-level authorization for segmentations.
from app.security.resource_access import (
    require_segmentation_access,
    authorize_file_scope,
)
from app.security.patient_access_dependency import require_imaging_access
from app.core.container import get_patient_service as _seg_patient_service
from app.core.logging import get_logger


def _seg_care_team_service():
    from app.services.care_team_service import CareTeamService
    return CareTeamService()
from app.models.schemas import (
    LabelInfo,
    PaintStroke,
    SegmentationResponse,
    CreateSegmentationRequest,
)
from app.core.interfaces.imaging_interface import IImagingService
from app.core.interfaces.storage_interface import IStorageService
from app.core.container import get_segmentation_service, get_imaging_service, get_storage_service
from app.services.segmentation_service import SegmentationService
from app.services import dis_review_gate as dis_gate   # PRB-003 (RC-070, RC-071)
from app.services import lesion_readings   # PRB-043 (RC-171)
from app.core.config import get_settings
from app.core.exceptions import ConflictException

settings = get_settings()

router = APIRouter(prefix="/segmentation", tags=["segmentation"])
logger = get_logger(__name__)


@router.post("/create", response_model=SegmentationResponse)
async def create_segmentation(
    request: CreateSegmentationRequest,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user)
):
    """
    Create a new segmentation for an image file.

    Uses dependency injection to get SegmentationService instance.
    Custom exceptions will be caught by global exception handler.
    """
    try:
        # CAPA-002 CA-2.1 RC-029: a caller may only create a segmentation on an
        # image they can access. Authorizes request.file_id (parse + patient).
        await require_imaging_access(request.file_id, current_user)
        # Use image shape from request (provided by frontend)
        image_shape = (
            request.image_shape.rows,
            request.image_shape.columns,
            request.image_shape.slices
        )

        logger.info(
            "Creating segmentation",
            extra={
                "file_id": request.file_id,
                "shape": image_shape,
                "num_labels": len(request.labels)
            }
        )

        # Detect source format from file extension
        source_format = "nifti"  # Default
        if request.file_id.lower().endswith('.dcm'):
            source_format = "dicom"
        elif request.file_id.lower().endswith(('.nii', '.nii.gz')):
            source_format = "nifti"

        logger.debug(
            "Detected source format",
            extra={
                "file_id": request.file_id,
                "source_format": source_format
            }
        )

        # Create segmentation
        segmentation = segmentation_service.create_segmentation(
            file_id=request.file_id,
            image_shape=image_shape,
            labels=request.labels,
            description=request.description,
            source_format=source_format,
            # REQ-SAFE-030: an AI draft keeps its provenance and is stored as 'unreviewed'.
            ai_provenance=request.ai_provenance,
            created_by=current_user.username,
        )
        if request.ai_provenance is not None:
            # RC-132: this user saved an AI draft of this image; a reading recorded later is not a reading before it.
            from app.services import lesion_review_record as lrr
            lrr.mark_ai_draft_saved(segmentation_service, request.file_id, current_user,
                                    datetime.utcnow().isoformat() + "Z")

        return segmentation

    except HTTPException:
        raise          # PR #79 sixth review, C1: an authorization refusal (404) stays a refusal, never a 500
    except Exception as e:
        logger.error(
            "Failed to create segmentation",
            extra={
                "file_id": request.file_id,
                "error": str(e),
                "error_type": type(e).__name__
            },
            exc_info=True
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to create segmentation: {str(e)}"
        )


@router.get("/list", response_model=List[SegmentationResponse])
async def list_segmentations(
    file_id: Optional[str] = Query(None),
    file_ids: Optional[str] = Query(None, description="Comma-separated list of file_ids to query across multiple images"),
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user)
):
    """
    List all segmentations, optionally filtered by file_id or file_ids.

    - file_id: Filter by a single file_id
    - file_ids: Filter by multiple file_ids (comma-separated), useful for study-level queries

    Uses dependency injection to get SegmentationService instance.
    Custom exceptions will be caught by global exception handler.
    """
    try:
        ids_list = [fid.strip() for fid in file_ids.split(",") if fid.strip()] if file_ids else []
        # CAPA-002 CA-2.1 RC-029: authorize the file_id scope before listing.
        # An unscoped listing across all patients is the bulk form of the defect.
        scope = ids_list if ids_list else ([file_id] if file_id else [])
        await authorize_file_scope(
            file_ids=scope, user=current_user,
            patient_service=_seg_patient_service(),
            care_team_service=_seg_care_team_service(),
        )
        if ids_list:
            listed = segmentation_service.list_segmentations(file_ids=ids_list)
        else:
            listed = segmentation_service.list_segmentations(file_id=file_id)
        # PRB-003 (RC-070): a stored DIS block is never served with the metadata (gated DIS route only); who
        # confirmed and the confirmation history only to radiologists and administrators (second review, N5).
        out = []
        from app.services.lesion_review_record import slim   # RC-131: listings carry the record without its lists
        for r in listed:
            # RC-171: the readings on the lesions they were made on, as the lesion table of this segmentation numbers them
            mask = (segmentation_service.get_cached(r.segmentation_id) or {}).get("masks_3d")
            shown, count = dis_gate.metadata_for_viewer(dis_gate.without_stored_dis(
                lesion_readings.metadata_for_this_mask(r.metadata, mask)), current_user)
            if getattr(shown, "ai_review_record", None):
                shown = shown.model_copy(update={"ai_review_record": slim(shown.ai_review_record)})
            out.append(r.model_copy(update={"metadata": shown, "clinician_review_history_count": count}))
        return out
    except HTTPException:
        raise          # PR #79 sixth review, C1: an authorization refusal (404/400) stays a refusal, never a 500
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to list segmentations: {str(e)}"
        )


@router.get("/reader-study/assignment")
async def reader_study_assignment(
    file_id: str = Query(..., min_length=1),
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user),
):
    """RC-132 (REQ-FUNC-120): whether this image is in the reader-study set read WITHOUT the AI draft first, and
    whether the caller has recorded a reading of it. The set is a fixed share of images chosen by a keyed hash of
    the image id (READER_STUDY_UNAIDED_FRACTION, 0 = off), so the answer never depends on the reader."""
    from app.services import lesion_review_record as lrr
    import app.security.resource_access as access

    await authorize_file_scope(            # CAPA-002 CA-2.1 RC-029: the image is the caller's to open
        file_ids=[file_id], user=current_user,
        patient_service=access._patient_service(), care_team_service=access._care_team_service(),
    )
    s = get_settings()
    fraction = float(s.READER_STUDY_UNAIDED_FRACTION or 0.0)
    study_on = fraction > 0 and bool(s.READER_STUDY_KEY)
    in_set = lrr.in_unaided_first_set(file_id, fraction, s.READER_STUDY_KEY)
    # Only radiologists read for the study (they alone can record a reading); other roles are never held back.
    unaided_first = in_set and _radiologist(current_user)
    readings, own_draft = [], False
    if unaided_first:
        same_image = segmentation_service.list_segmentations(file_id=file_id)
        try:
            readings = lrr.own_readings(segmentation_service, same_image, current_user)   # small sidecars only
        except lrr.Unreadable:
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                                detail="The reader-study state of this image could not be read. Try again.")
        own_draft = lrr.ai_draft_saved(segmentation_service, file_id, current_user.id) or any(
            getattr(x.metadata, "ai_provenance", None) is not None
            and getattr(x.metadata, "created_by", None) == current_user.username for x in same_image)
    return {"study_on": study_on, "in_set": in_set, "unaided_first": unaided_first,
            "reading_recorded": bool(readings), "reading_segmentation_ids": [r[0].segmentation_id for r in readings],
            "own_draft_saved": own_draft}


@router.get("/{segmentation_id}", response_model=SegmentationResponse)
async def get_segmentation(
    segmentation_id: str,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """
    Get segmentation metadata and information.

    Uses dependency injection to get SegmentationService instance.
    Custom exceptions will be caught by global exception handler.
    """
    try:
        # PRB-042 (RC-170): what is stored, also when it was recorded through another instance of the server
        seg_data = segmentation_service.get_current(segmentation_id)
        if seg_data is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Segmentation {segmentation_id} not found"
            )
        metadata = seg_data["metadata"]
        total_slices = seg_data["masks_3d"].shape[0]  # D,H,W convention

        # PRB-003 (RC-070): no stored DIS conclusion in the metadata (gated DIS route only); who confirmed and the
        # confirmation history only to radiologists and administrators (second review of PR #68, N5).
        # PRB-043 (RC-171): each reading of the vein or the rim on the lesion it was made on, or not shown.
        shown, history_count = dis_gate.metadata_for_viewer(dis_gate.without_stored_dis(
            lesion_readings.metadata_for_this_mask(metadata, seg_data["masks_3d"])), current_user)
        return SegmentationResponse(
            segmentation_id=segmentation_id,
            file_id=metadata.file_id,
            metadata=shown,
            total_slices=total_slices,
            masks=None,
            clinician_review_history_count=history_count,
        )

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get segmentation: {str(e)}"
        )


@router.post("/{segmentation_id}/paint")
async def apply_paint_stroke(
    segmentation_id: str,
    stroke: PaintStroke = Body(...),
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """
    Apply a paint stroke to the segmentation.

    Uses dependency injection to get SegmentationService instance.
    Custom exceptions will be caught by global exception handler.
    """
    try:
        logger.debug(
            "Received paint stroke",
            extra={
                "segmentation_id": segmentation_id,
                "slice_index": stroke.slice_index,
                "position": {"x": stroke.x, "y": stroke.y},
                "brush_size": stroke.brush_size,
                "label_id": stroke.label_id,
                "erase_mode": stroke.erase
            }
        )

        success = await segmentation_service.apply_paint_stroke(segmentation_id, stroke)
        if not success:
            logger.warning(
                "Paint stroke failed",
                extra={"segmentation_id": segmentation_id}
            )
            raise HTTPException(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                detail="Failed to apply paint stroke"
            )

        logger.info(
            "Paint stroke applied successfully",
            extra={"segmentation_id": segmentation_id, "slice_index": stroke.slice_index}
        )
        return {"success": True, "message": "Paint stroke applied successfully"}

    except ValueError as e:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e)
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to apply paint stroke: {str(e)}"
        )


@router.get("/{segmentation_id}/slice/{slice_index}/mask")
async def get_slice_mask(
    segmentation_id: str,
    slice_index: int,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """
    Get the segmentation mask for a specific slice as base64 encoded image.

    Uses dependency injection to get SegmentationService instance.
    Custom exceptions will be caught by global exception handler.
    """
    try:
        mask = await segmentation_service.get_slice_mask(segmentation_id, slice_index)
        if mask is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Mask not found for slice {slice_index}"
            )

        # Convert mask to base64 image
        mask_base64 = segmentation_service.array_to_base64(mask)

        return {"slice_index": slice_index, "mask_data": mask_base64}

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get slice mask: {str(e)}"
        )


@router.get("/{segmentation_id}/slice/{slice_index}/overlay")
async def get_overlay_image(
    segmentation_id: str,
    slice_index: int,
    window_center: Optional[float] = Query(None),
    window_width: Optional[float] = Query(None),
    colormap: str = Query("gray"),
    show_labels: Optional[str] = Query(None, description="Comma-separated label IDs"),
    t: Optional[int] = Query(None, description="Cache buster"),
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    imaging_service: IImagingService = Depends(get_imaging_service),
    storage_service: IStorageService = Depends(get_storage_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """
    Get overlay image with segmentation on top of base image.
    Returns PNG image directly (not JSON).

    Uses dependency injection to get all required service instances.
    Custom exceptions will be caught by global exception handler.
    """
    from fastapi.responses import Response
    import base64
    import io

    try:
        # Get segmentation metadata
        metadata = await segmentation_service.get_metadata(segmentation_id)
        if metadata is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Segmentation {segmentation_id} not found"
            )

        # Get base image using storage and imaging services
        file_data = await storage_service.download_file(settings.GCS_BUCKET_NAME, metadata.file_id)
        filename = metadata.file_id.split('/')[-1] if metadata.file_id else "unknown"

        # Process image to get slice
        result = imaging_service.process_image(
            file_data=file_data,
            filename=filename,
            slice_range=(slice_index, slice_index + 1)
        )

        # Get base image from slice
        if result.slices and len(result.slices) > 0:
            # Decode base64 image - for now, we'll need to reprocess
            # This is a workaround until we have better caching
            from app.services.imaging_service import ImageFormat
            img_format = imaging_service.detect_format(file_data, filename)

            if img_format == ImageFormat.DICOM:
                pixel_array, _ = imaging_service.load_dicom(file_data)
            elif img_format == ImageFormat.NIFTI:
                pixel_array, _ = imaging_service.load_nifti(file_data)
            else:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Unsupported format: {img_format}"
                )

            # Ensure 3D
            if len(pixel_array.shape) == 2:
                pixel_array = pixel_array[:, :, np.newaxis]

            # Get slice
            base_image = pixel_array[:, :, slice_index]
        else:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Slice {slice_index} not found"
            )

        # Apply window/level if specified
        if window_center is not None and window_width is not None:
            base_image = imaging_service.apply_window_level(
                base_image, window_center, window_width
            )

        # Parse show_labels
        label_ids = None
        if show_labels:
            label_ids = [int(x.strip()) for x in show_labels.split(",")]

        # Generate overlay (returns base64 string with data:image/png;base64, prefix)
        overlay_base64 = await segmentation_service.generate_overlay_image(
            base_image=base_image,
            segmentation_id=segmentation_id,
            slice_index=slice_index,
            show_labels=label_ids
        )

        # Extract base64 data (remove data:image/png;base64, prefix)
        if overlay_base64.startswith('data:image/png;base64,'):
            overlay_base64 = overlay_base64[len('data:image/png;base64,'):]

        # Decode base64 to bytes
        image_bytes = base64.b64decode(overlay_base64)

        # Return PNG image directly
        return Response(
            content=image_bytes,
            media_type="image/png",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate overlay image: {str(e)}"
        )


@router.get("/{segmentation_id}/slice/{slice_index}/segmentation-only")
async def get_segmentation_only(
    segmentation_id: str,
    slice_index: int,
    t: Optional[int] = Query(None, description="Cache buster"),
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """
    Get ONLY the segmentation mask as a transparent PNG overlay.
    Does not include the base MRI image.

    Uses dependency injection to get SegmentationService instance.
    Custom exceptions will be caught by global exception handler.
    """
    from fastapi.responses import Response
    import base64

    try:
        # Generate just the segmentation overlay
        seg_overlay_base64 = await segmentation_service.generate_segmentation_overlay(
            segmentation_id=segmentation_id,
            slice_index=slice_index
        )

        # Extract base64 data
        if seg_overlay_base64.startswith('data:image/png;base64,'):
            seg_overlay_base64 = seg_overlay_base64[len('data:image/png;base64,'):]

        # Decode to bytes
        image_bytes = base64.b64decode(seg_overlay_base64)

        # Return PNG directly
        return Response(
            content=image_bytes,
            media_type="image/png",
            headers={
                "Cache-Control": "no-cache, no-store, must-revalidate",
                "Pragma": "no-cache",
                "Expires": "0"
            }
        )

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to generate segmentation overlay: {str(e)}"
        )


@router.post("/{segmentation_id}/save")
async def save_segmentation(
    segmentation_id: str,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """
    Save segmentation to persistent storage (Firestore + GCS).

    This endpoint should be called:
    - When the user explicitly clicks "Save"
    - When changing slices (to persist paint strokes)
    - Before closing the viewer

    Uses dependency injection to get SegmentationService instance.
    """
    try:
        # Use the async save method
        success = await segmentation_service.save_segmentation_async(segmentation_id)

        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Segmentation {segmentation_id} not found or nothing to save"
            )

        # Get info about saved segmentation
        seg_data = segmentation_service.get_cached(segmentation_id)

        if seg_data:
            source_format = seg_data.get("source_format", "nifti")
            masks_3d = seg_data.get("masks_3d")
            # Count non-zero voxels
            annotated_voxels = int(np.sum(masks_3d > 0)) if masks_3d is not None else 0
            message = f"Segmentation saved to cloud storage ({annotated_voxels} annotated voxels)"
        else:
            message = "Segmentation saved"

        logger.info(
            "Segmentation saved via API",
            extra={"segmentation_id": segmentation_id}
        )

        return {
            "success": True,
            "segmentation_id": segmentation_id,
            "message": message
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Failed to save segmentation",
            extra={"segmentation_id": segmentation_id, "error": str(e)}
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to save segmentation: {str(e)}"
        )


@router.delete("/{segmentation_id}")
async def delete_segmentation(
    segmentation_id: str,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    # RC-146 (PRB-035 F3c): deleting a segmentation needs SEGMENTATION_DELETE (radiologist, administrator).
    current_user: User = Depends(require_permission(Permission.SEGMENTATION_DELETE)),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """
    Delete a segmentation.

    Uses dependency injection to get SegmentationService instance.
    Custom exceptions will be caught by global exception handler.
    """
    try:
        success = segmentation_service.delete_segmentation(segmentation_id)
        if not success:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Segmentation {segmentation_id} not found"
            )

        return {"success": True, "message": "Segmentation deleted successfully"}

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete segmentation: {str(e)}"
        )


@router.put("/{segmentation_id}/labels")
async def update_labels(
    segmentation_id: str,
    labels: List[LabelInfo] = Body(...),
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """
    Update label definitions for a segmentation.

    Uses dependency injection to get SegmentationService instance.
    Custom exceptions will be caught by global exception handler.
    """
    # PRB-003 (review of PR #68, finding 6): a label name is what the DIS rule reads as a region — renaming
    # is limited to clinical staff, and voids a DIS confirmation (bound to the label scheme) when saved.
    from app.security.models import UserRole
    if getattr(current_user, "role", None) not in (UserRole.RADIOLOGIST, UserRole.TECHNICIAN):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only clinical staff (radiologist, technician) can change label definitions.",
        )
    try:
        # The names were chosen for the version on the screen: over an earlier copy of this instance they are refused
        # (409, `persist_metadata_fields`: RC-163 another mask, RC-170 other labels), not put on what is stored now.
        entry = segmentation_service.get_loaded(segmentation_id)
        if entry is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Segmentation {segmentation_id} not found"
            )
        metadata = entry["metadata"]

        # Update labels
        metadata.labels = labels
        metadata.modified_at = datetime.utcnow()

        # RC-163 (PRB-037 item 12): the label table is metadata — stored as fields of the metadata document, never by
        # uploading the unchanged mask again (that advanced its version and the clinician's next save got 409).
        try:
            storage = segmentation_service.persist_metadata_fields(segmentation_id, ("labels",))
        except ConflictException as ce:
            segmentation_service.discard_cached(segmentation_id)
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=ce.message)
        if storage is None or storage == "local":
            segmentation_service.discard_cached(segmentation_id)   # the stored record stays what it was
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                                detail="The labels could not be saved; nothing was changed. Try again.")

        return {"success": True, "message": "Labels updated successfully"}

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to update labels: {str(e)}"
        )


# PRB-042 (RC-170): reading the image and writing the record take seconds; what someone else confirmed or saved meanwhile
# is not signed over, and nothing is answered as recorded that was put in a copy no longer in use.
_CHANGED_MEANWHILE = ("Someone else saved or confirmed this segmentation while your confirmation was being recorded. Nothing "
                      "was recorded. Reload it, check it again, then confirm.")


@router.post("/{segmentation_id}/ai-review/confirm")
async def confirm_ai_review(
    segmentation_id: str,
    body: dict = Body(..., description=('{"mask_sha256": "<SHA-256 of the mask the clinician reviewed>", '
                                        '"drawn_labels_sha256": "<SHA-256 of the label table the mask was drawn '
                                        'with>", "displayed_image_file_id": "<the image under the mask on screen>"}')),
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    storage_service: IStorageService = Depends(get_storage_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """Record that a clinician reviewed an AI-draft segmentation (REQ-SAFE-030, RC-047).

    Only segmentations stored with AI provenance can be confirmed; manual work has nothing to
    confirm (409). Only a radiologist may confirm (403). The reviewer and time are recorded; the
    model identity is never changed. The confirmation is bound to the exact stored mask: the client
    sends the SHA-256 of the mask it reviewed and it must equal the stored mask (409 otherwise —
    unsaved corrections, or another session changed the mask); any later mask change resets it.
    PRB-029 (RC-091): the client also states the label table it drew the mask with (`drawn_labels_sha256`; 409 unless
    the stored one as the viewer draws it) — the same server-side safeguard as the DIS confirmation; the drawn-lesion
    check itself runs in the browser (shared with the DIS confirmation).
    PRB-030 (RC-092): and the image under the mask on screen (`displayed_image_file_id`; 409 unless on the mask's grid,
    in the same study).
    """
    from app.security.models import UserRole

    if getattr(current_user, "role", None) != UserRole.RADIOLOGIST:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a radiologist can confirm the review of an AI draft.",
        )
    # Mutate the authoritative in-memory entry (get_metadata may return a cached copy). RC-170: as it is stored now —
    # a review confirmed through another instance is seen, not signed over.
    entry = segmentation_service.get_current(segmentation_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Segmentation not found")
    metadata = entry["metadata"]
    provenance = metadata.ai_provenance
    if provenance is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This segmentation has no AI provenance; there is no AI draft to confirm.",
        )
    reviewed = str((body or {}).get("mask_sha256", "")).strip().lower()
    current = segmentation_service.mask_sha256(entry["masks_3d"])
    if reviewed != current:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=("The stored mask is not the one you reviewed (unsaved corrections, or the mask changed "
                    "since you opened it). Save or reload, check it again, then confirm."),
        )
    problem = _outdated_viewer_problem(body)                                     # review of PR #74, m7
    if problem is None:
        problem = _drawn_labels_problem(body, metadata)                          # PRB-029 (RC-091)
    own_grid: dict = {}
    if problem is None:
        problem = await _displayed_image_problem(body, metadata, entry["masks_3d"], storage_service,
                                                 current_user, own_grid)         # PRB-030 (RC-092)
    if problem:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=problem)
    newly_confirmed = provenance.review_status != "confirmed" or provenance.reviewed_mask_sha256 != current
    existing = getattr(metadata, "ai_review_record", None) or {}
    # RC-131: a record that could not be made (or none, for this mask) is made again on a repeat confirmation.
    record_wanted = (newly_confirmed or not existing.get("available")
                     or existing.get("reviewed_mask_sha256") != current)
    if record_wanted:
        # RC-131 / RC-132 (REQ-FUNC-119/120): what the reviewer did with each lesion of the draft, which lesions were
        # added, and — when the reviewer recorded a reading before the draft — how the result relates to it. Evidence
        # only: computed off the event loop, never a condition of the confirmation (what cannot be computed is stated).
        from starlette.concurrency import run_in_threadpool
        from app.services import lesion_review_record as lrr
        # the own image's affine as the image check above read it (no second read); unknown: the record says so
        voxel_volume = lrr.voxel_volume_mm3(own_grid["own_affine"]) if "own_affine" in own_grid else None
        record = await run_in_threadpool(
            lrr.build, segmentation_service, segmentation_id, metadata, entry["masks_3d"], current_user,
            lambda: segmentation_service.list_segmentations(file_id=metadata.file_id), voxel_volume)
        record["reviewed_by_role"] = "radiologist"
        if (not segmentation_service.still_holds(segmentation_id, entry) or metadata.ai_provenance != provenance
                or segmentation_service.mask_sha256(entry["masks_3d"]) != current):
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=_CHANGED_MEANWHILE)
        metadata.ai_review_record = record
        update = {"review_record_summary": lrr.banner_summary(record)}
        if newly_confirmed:
            update.update({"review_status": "confirmed", "reviewed_by": current_user.username,
                           "reviewed_at": datetime.utcnow().isoformat() + "Z", "reviewed_mask_sha256": current})
        metadata.ai_provenance = provenance.model_copy(update=update)
        metadata.modified_at = datetime.utcnow()
        # RC-163 (PRB-037 item 12): the confirmation is metadata — stored as fields, never by uploading the unchanged
        # mask again (its version advanced and the clinician's next save got 409). Not stored → said so (503).
        try:
            storage = segmentation_service.persist_metadata_fields(
                segmentation_id, ("ai_provenance", "ai_review_record"))
        except ConflictException as ce:
            segmentation_service.discard_cached(segmentation_id)
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=ce.message)
        if storage is None or storage == "local":
            segmentation_service.discard_cached(segmentation_id)   # the stored record stays unconfirmed
            raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                                detail="The confirmation could not be saved; the draft stays unreviewed. Try again.")
        lrr.store_record(segmentation_service, segmentation_id, record)      # after the confirmation is stored
        logger.info("Lesion review record", extra={"segmentation_id": segmentation_id,
                                                   "record_summary": update["review_record_summary"]})
        if getattr(segmentation_service, "cache", None):
            await segmentation_service.cache.delete(f"seg:metadata:{segmentation_id}")
    return {"success": True, "ai_provenance": metadata.ai_provenance.model_dump(),
            "ai_review_record": getattr(metadata, "ai_review_record", None)}


def _binary_mask(body: bytes) -> np.ndarray:
    """The mask upload's binary format: [depth][height][width] (uint32, little endian) then D*H*W bytes."""
    if len(body) < 12:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid binary data: too short for header")
    depth, height, width = struct.unpack('<III', body[:12])
    if len(body) - 12 != depth * height * width:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Invalid mask size: expected {depth * height * width}, got {len(body) - 12}")
    return np.frombuffer(body[12:], dtype=np.uint8).reshape((depth, height, width)).copy()


@router.put("/{segmentation_id}/ai-draft/original")
async def store_ai_draft_original(
    segmentation_id: str,
    request: Request,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """RC-131 (REQ-FUNC-119): keep the AI draft exactly as the model produced it, once, before any correction is saved.

    Same binary format as the mask upload. Write-once: a second call is refused (409) and never replaces the stored
    draft. Refused: on a segmentation without AI provenance (409), by anyone but who saved the draft (403), once its
    review was confirmed (409), on another grid (400), and when its marked voxels differ from the draft's own record
    (`annotated_voxels`, written when the model produced it): that is not the draft the model produced (409). Stored
    durably or refused (503). The object carries who stored it, when (server time) and its digest."""
    from app.services import lesion_review_record as lrr

    mask = _binary_mask(await request.body())
    entry = segmentation_service.get_loaded(segmentation_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Segmentation not found")
    metadata = entry["metadata"]
    provenance = getattr(metadata, "ai_provenance", None)
    if provenance is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This segmentation has no AI provenance: there is no AI draft to record.")
    if getattr(metadata, "created_by", None) and metadata.created_by != current_user.username:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only who saved this AI draft can record it as the model produced it.")
    if provenance.review_status == "confirmed":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="The review of this draft is already confirmed: the draft can no longer be recorded.")
    known = entry.get("masks_3d")
    if known is not None and tuple(mask.shape) != tuple(known.shape):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"Draft shape {tuple(mask.shape)} != segmentation shape {tuple(known.shape)}.")
    # The draft as produced is recorded only before the clinician's version: the stored mask is still the empty one
    # of the creation (an upload after a correction would pass a corrected mask off as the model's).
    if known is not None and bool(np.any(known)):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=("A version of this segmentation is already saved: the draft as the model produced "
                                    "it can only be recorded before it."))
    marked = int((mask > 0).sum())
    if marked != provenance.annotated_voxels:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=(f"This is not the draft the model produced: it marks {marked} voxels, the draft's "
                                    f"record {provenance.annotated_voxels}."))
    meta = {"kind": lrr.ORIGINAL, "segmentation_id": segmentation_id, "file_id": metadata.file_id,
            "stored_by": current_user.username, "stored_by_id": current_user.id,
            "at": datetime.utcnow().isoformat() + "Z", "mask_sha256": lrr.mask_sha256(mask),
            "annotated_voxels": marked, "model_sha256": provenance.model_sha256,
            "generated_at": provenance.generated_at}
    try:
        stored = lrr.store_once(segmentation_service, segmentation_id, lrr.ORIGINAL, mask, meta)
    except Exception as e:  # noqa: BLE001
        logger.error("AI draft original not stored", extra={"segmentation_id": segmentation_id, "error": str(e)})
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="The draft could not be stored durably. Save again.")
    if not stored:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="The draft of this segmentation is already recorded; it is never replaced.")
    # RC-132: this user has now saved an AI draft of this image — a reading recorded later is not a reading before it.
    lrr.mark_ai_draft_saved(segmentation_service, metadata.file_id, current_user, meta["at"])
    logger.info("AI draft original stored", extra={"segmentation_id": segmentation_id, "annotated_voxels": marked})
    return {"success": True, "mask_sha256": meta["mask_sha256"], "at": meta["at"]}


@router.post("/{segmentation_id}/unaided-read")
async def record_unaided_read(
    segmentation_id: str,
    body: dict = Body(..., description='{"mask_sha256": "<SHA-256 of the saved mask you record as your reading>"}'),
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """RC-132 (REQ-FUNC-120): record a radiologist's own reading of an image BEFORE the AI draft.

    A write-once copy of this segmentation's saved mask, with who and when (server time), compared at the confirmation
    of the AI review of the same image with the draft and the final mask. Radiologists only (403), on their own
    segmentation (403) drawn without AI (409), bound to the saved mask they state (`mask_sha256`; 409 otherwise), only
    on an image of the reader-study set (409), and refused (409) while any AI or automatic segmentation of the image
    is saved, or once the caller ever saved an AI draft of it (a write-once mark that outlives the draft): the reading
    would no longer be independent of a draft. Each segmentation is recorded once (409 on a repeat)."""
    from app.services import lesion_review_record as lrr

    is_reader = _radiologist(current_user)      # (distinct text: the PRB-003 negative control anchors the DIS route)
    if not is_reader:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only a radiologist can record a reading for a reader study.")
    entry = segmentation_service.get_loaded(segmentation_id)
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Segmentation not found")
    metadata = entry["metadata"]
    if getattr(metadata, "ai_provenance", None) is not None or getattr(metadata, "segmentation_type", None) == "automatic":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="Only a segmentation you drew without the AI can be recorded as your reading.")
    if getattr(metadata, "created_by", None) != current_user.username:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN,
                            detail="Only the radiologist who drew this segmentation can record it as their reading.")
    current = segmentation_service.mask_sha256(entry["masks_3d"])
    if str((body or {}).get("mask_sha256", "")).strip().lower() != current:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=("The stored mask is not the one you are recording (unsaved changes, or it changed "
                                    "since you opened it). Save or reload, then record it."))
    s = get_settings()
    if not lrr.in_unaided_first_set(metadata.file_id, float(s.READER_STUDY_UNAIDED_FRACTION or 0.0),
                                    s.READER_STUDY_KEY):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This image is not in the reader-study set read without the AI first.")
    same_image = segmentation_service.list_segmentations(file_id=metadata.file_id)
    if any(getattr(x.metadata, "ai_provenance", None) is not None
           or getattr(x.metadata, "segmentation_type", None) == "automatic" for x in same_image):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=("An AI or automatic segmentation of this image is already saved: a reading recorded "
                                    "now may not be independent of it."))
    if lrr.ai_draft_saved(segmentation_service, metadata.file_id, current_user.id):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail=("You already saved an AI draft of this image: this reading would no longer be "
                                    "your reading before the draft."))
    mask = entry["masks_3d"]
    meta = {"kind": lrr.UNAIDED, "segmentation_id": segmentation_id, "file_id": metadata.file_id,
            "by": current_user.username, "by_id": current_user.id, "at": datetime.utcnow().isoformat() + "Z",
            "mask_sha256": current, "voxels": int((mask > 0).sum())}
    try:
        stored = lrr.store_once(segmentation_service, segmentation_id, lrr.UNAIDED, mask, meta)
    except Exception as e:  # noqa: BLE001
        logger.error("Reading not stored", extra={"segmentation_id": segmentation_id, "error": str(e)})
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            detail="The reading could not be stored durably. Try again.")
    if not stored:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT,
                            detail="This segmentation is already recorded as your reading; it is never replaced.")
    logger.info("Reading before the AI draft recorded", extra={"segmentation_id": segmentation_id})
    return {"success": True, "unaided_read": {k: meta[k] for k in ("segmentation_id", "at", "mask_sha256", "voxels")}}


def _radiologist(user) -> bool:
    from app.security.models import UserRole
    return getattr(user, "role", None) == UserRole.RADIOLOGIST


OUTDATED_VIEWER = ("This viewer is out of date: the confirmation does not state the labels the mask was drawn with or "
                   "the image under it. Reload the page in the browser, check the segmentation again, then confirm.")


def _outdated_viewer_problem(body) -> Optional[str]:
    """Review of PR #74 (m7): a viewer opened before this version sends neither the drawn label table nor the image
    under the mask; it gets one clear answer (reload) instead of the label-table or grid message."""
    b = body or {}
    if not str(b.get("drawn_labels_sha256") or "").strip() or not str(b.get("displayed_image_file_id") or "").strip():
        return OUTDATED_VIEWER
    return None


def _drawn_labels_problem(body, metadata) -> Optional[str]:
    """Release 2026-10-25 (final check of PR #69, R2), shared since PRB-029 by both confirmations: the client states the
    label table it DREW the mask with (`drawn_labels_sha256`); a table other than the stored one AS THE VIEWER DRAWS IT
    (region names in the shared region colours) is refused. A partial, server-side safeguard: whether every lesion was
    drawn is checked in the browser (RMF-001, RC-071 residual risk)."""
    drawn_labels = str((body or {}).get("drawn_labels_sha256", "")).strip().lower()
    as_drawn = dis_gate.stored_labels(getattr(metadata, "labels", None) or [])
    if drawn_labels != dis_gate.drawn_labels_sha256(as_drawn):
        return ("The labels the mask was drawn with on your screen are not the labels stored for this "
                "segmentation (another label preset, or labels changed since it was opened). Reopen the "
                "segmentation, check every lesion with its stored labels, then confirm.")
    return None


async def _displayed_image_problem(body, metadata, masks_3d, storage_service, current_user,
                                   own_grid_out: Optional[dict] = None) -> Optional[str]:
    """PRB-030 (RC-092), both confirmations: the image the standard 2D view drew under the mask lies on the mask's
    grid (services/displayed_image_check.py). Another image than the segmentation's own is authorized for the user
    first (404 otherwise, never read)."""
    from app.services.displayed_image_check import displayed_image_problem

    displayed = str((body or {}).get("displayed_image_file_id") or "").strip()
    own = getattr(metadata, "file_id", None)
    if displayed and displayed != own:
        await authorize_file_scope(
            file_ids=[displayed], user=current_user,
            patient_service=_seg_patient_service(), care_team_service=_seg_care_team_service(),
        )
    return await displayed_image_problem(displayed, own, np.shape(masks_3d), storage_service,
                                         settings.GCS_BUCKET_NAME, own_grid_out=own_grid_out)


@router.post("/{segmentation_id}/review/confirm")
async def confirm_segmentation_review(
    segmentation_id: str,
    body: dict = Body(..., description=('{"mask_sha256": "<SHA-256 of the saved mask the radiologist checked>", '
                                        '"drawn_labels_sha256": "<SHA-256 of the label table the mask was drawn '
                                        'with>", "region_corrections_sha256": "<digest of the region corrections he '
                                        'acknowledges, when the DIS state lists any>", '
                                        '"geometric_regions_reviewed_sha256": "<digest of the geometric-fallback '
                                        'regions he checked one by one, when the DIS state lists any>", '
                                        '"typical_lesions": [[z, y, x], ...] (first voxels of the lesions he judged '
                                        'typical, among the `dis_lesions` of the DIS state), '
                                        '"regions_without_typical_lesion": [region ids he declares without any], '
                                        '"displayed_image_file_id": "<the image under the mask on screen>"}')),
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    storage_service: IStorageService = Depends(get_storage_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """Record a radiologist's DIS confirmation: every lesion and its MAGNIMS region checked (PRB-003, RC-071).

    Dissemination in space is evaluated only after it (RC-070). Conditions (review of PR #68):
    - radiologists only (403);
    - the regions are classified (MAGNIMS label scheme, classification recorded for these lesions) — the
      confirmation is offered only after the region classification (409 otherwise);
    - an AI draft also has its own review (RC-047) for the current mask (409 otherwise);
    - bound to the exact stored mask (the client sends the SHA-256 of the mask it shows; 409 if it differs)
      AND to the label scheme; a later change of either removes it, with an entry in the history;
    - the label table the client drew the mask with (`drawn_labels_sha256`) is the stored one (409 otherwise;
      final check of PR #69, R2);
    - every connected lesion carries exactly one region 1-4 (409 otherwise); a region that differs from the
      classifier's is a correction the radiologist acknowledges by sending `region_corrections_sha256` (the
      digest of the corrections listed in the DIS state); it is recorded in the confirmation (second review, N1);
    - PRB-028 (RC-090): on a classification by the geometric fallback, every lesion left at its geometric region is
      checked one by one: the client sends `geometric_regions_reviewed_sha256`, the digest of the list the DIS state
      serves (409 otherwise, and always when there are more such lesions than the list can hold); recorded;
    - PRB-040 (RC-169): the radiologist judges which lesions are typical of multiple sclerosis: in each region with
      lesions that can count toward DIS (`dis_lesions` of the DIS state), at least one lesion marked as typical
      (`typical_lesions`, first voxels) or the region declared without any (`regions_without_typical_lesion`), never
      both (409 otherwise, naming the regions); recorded, and DIS counts only the lesions judged typical;
    - PRB-030 (RC-092): the image under the mask on screen (`displayed_image_file_id`) lies on the mask's grid, in
      the same study (409 otherwise; 404 for an image the user may not open);
    - idempotent: an existing confirmation of the same mask, labels and judgement keeps its first confirmer; the
      repeat is recorded in the history (the most recent 50 events) with the authenticated user and time. With another
      judgement it is a new confirmation, with its own event;
    - stored as metadata only (the mask object is not rewritten); refused (503, undone) when it could not be
      stored durably; a mask saved meanwhile by another session gives 409 and the cached entry is discarded.
    Writes a record: deliberately NOT on the AI assistant's compute-only list (RC-033).
    """
    from app.models.schemas import ClinicianReview, ClinicianReviewEvent

    if not _radiologist(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only a radiologist can confirm a segmentation.",
        )
    entry = segmentation_service.get_current(segmentation_id)   # PRB-040: the stored mask and the stored confirmation
    if entry is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Segmentation not found")
    segmentation_service.enforce_review_binding(entry)          # an outdated confirmation is voided first
    metadata = entry["metadata"]
    state = dis_gate.review_state(metadata, entry["masks_3d"])
    regions = state["regions"]
    if not regions["classified"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=("Run the MAGNIMS region classification first and check every region: dissemination in "
                    "space is evaluated only on lesions with classified regions."),
        )
    if regions["lesions_valid"] is False:   # second review of PR #68, N1: one region (1-4) per classified lesion
        # Third review of PR #68, m-1: each part named as the lesion table names it.
        listed = "; ".join(" + ".join(
            (f"small component ({p['voxels']} voxels, slice {p['slice'] + 1}): {p['label_name']}" if p['small_component']
             else f"lesion {p['lesion']} (slice {p['slice'] + 1}): {p['label_name']}") for p in les["parts"])
            for les in regions["invalid_lesions"][:5])
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(f"{regions['invalid_lesion_count']} lesion(s) carry no MAGNIMS region or more than one ({listed}). "
                    "Every connected lesion must carry exactly one of periventricular, juxtacortical, "
                    "infratentorial or deep white matter: correct them or run the region classification again."),
        )
    if state["reason"] == dis_gate.REASON_AI_REVIEW:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This is an AI draft: confirm its own review (AI draft banner) for the current mask first.",
        )
    stated = str((body or {}).get("mask_sha256", "")).strip().lower()
    stored_digest = state["current_mask_sha256"]
    if stated != stored_digest:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=("The stored mask is not the one you checked (unsaved changes, or the mask changed since you "
                    "opened it). Save or reload, check it again, then confirm."),
        )
    # Release 2026-10-25 (final check of PR #69, R2): the client states the label table it DREW the mask with; a table
    # other than the stored one (e.g. the "Default" preset selected, which redraws the regions with other names and
    # colours) is refused. A partial, server-side safeguard: whether every lesion was drawn is checked in the browser
    # (RMF-001, RC-071 residual risk). Release 2026-10-30 (merge with PR #71): compared with the stored table AS THE
    # VIEWER DRAWS IT (region names in the shared region colours), the table the client can have drawn. PRB-029: the
    # same check serves the AI-draft review (`_drawn_labels_problem`).
    problem = _outdated_viewer_problem(body) or _drawn_labels_problem(body, metadata)   # review of PR #74, m7
    if problem is None:   # PRB-030 (RC-092): the image under the mask on screen lies on the mask's grid
        problem = await _displayed_image_problem(body, metadata, entry["masks_3d"], storage_service, current_user)
        # RC-170: as it is stored now, also through another instance: the mask, its labels, the classification, and the
        # confirmation in force (two radiologists could confirm at once, and the later one replaced the other unseen)
        if problem is None and (segmentation_service.get_current(segmentation_id) is not entry
                                or dis_gate.review_state(metadata, entry["masks_3d"]) != state):
            problem = _CHANGED_MEANWHILE
    if problem:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=problem)
    # Second review of PR #68, N1: a region changed by hand after the classification is the radiologist's
    # correction — listed to him, acknowledged explicitly (the digest of the listed corrections) and recorded.
    acknowledged = (body or {}).get("region_corrections_sha256")
    acknowledged = str(acknowledged).strip().lower() if acknowledged else None
    if (regions["correction_count"] or acknowledged) and acknowledged != regions["corrections_sha256"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(f"{regions['correction_count']} lesion region(s) differ from the region classification. Check "
                    "the corrections listed and acknowledge them in the confirmation (or run the region "
                    "classification again)."),
        )
    # PRB-028 (RC-090): regions from the geometric fallback are checked lesion by lesion — the client states the digest
    # of the list it was shown and ticked; more lesions than the list holds cannot be checked here.
    geometric_count = regions["geometric_region_count"]
    checked = (body or {}).get("geometric_regions_reviewed_sha256")
    checked = str(checked).strip().lower() if checked else None
    if geometric_count > dis_gate.LESION_LIST_CAP:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(f"{geometric_count} lesion regions come from the geometric fallback, more than the "
                    f"{dis_gate.LESION_LIST_CAP} that can be checked one by one here. Classify the regions with the "
                    "atlas (an image registered to MNI space) or a parcellation of this image instead."),
        )
    if (geometric_count or checked) and checked != regions["geometric_regions_sha256"]:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(f"{geometric_count} lesion region(s) come from the geometric fallback (coordinate rules, not "
                    "anatomy). Check the region of every lesion listed one by one and tick it (correct it with the "
                    "brush and save if it is wrong), then confirm."),
        )
    # PRB-040 (RC-169): the 2024 criteria count typical lesions — the radiologist judges the lesions that can count, one
    # by one; an incomplete judgement (a region neither judged nor declared without any) is refused, naming the regions.
    judgement, incomplete = dis_gate.typical_judgement(
        regions, (body or {}).get("typical_lesions"), (body or {}).get("regions_without_typical_lesion"))
    if incomplete:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=incomplete)
    now = datetime.utcnow().isoformat() + "Z"
    actor_id = str(getattr(current_user, "id", "") or "") or None
    previous = (metadata.clinician_review, list(metadata.clinician_review_history or []))
    already = bool(state["confirmed"])
    already = already and dis_gate.same_judgement(state, judgement)   # RC-169: another judgement is a new confirmation
    review = metadata.clinician_review if already else ClinicianReview(
        reviewed_by=current_user.username, reviewed_by_id=actor_id, reviewed_by_role="radiologist",
        reviewed_at=now, reviewed_mask_sha256=stored_digest, reviewed_labels_sha256=state["current_labels_sha256"],
        reviewed_region_corrections_sha256=regions["corrections_sha256"],
        region_correction_count=regions["correction_count"], region_corrections=regions["corrections"],
        reviewed_geometric_regions_sha256=regions["geometric_regions_sha256"],
        geometric_region_count=geometric_count, geometric_regions=regions["geometric_regions"],
        typical_lesions=judgement["typical_lesions"],
        regions_without_typical_lesion=judgement["regions_without_typical_lesion"],
    )
    event = ClinicianReviewEvent(
        event="confirmation_repeated" if already else "confirmed", by=current_user.username, by_id=actor_id,
        at=now, mask_sha256=stored_digest, labels_sha256=state["current_labels_sha256"],
        region_correction_count=regions["correction_count"], typical_lesion_count=len(judgement["typical_lesions"]),
        typical_lesion_voxels=[",".join(map(str, les["first_voxel"])) for les in judgement["typical_lesions"]],
        regions_without_typical_lesion=judgement["regions_without_typical_lesion"],
    )
    metadata.clinician_review = review
    metadata.clinician_review_history = dis_gate.capped_history([*previous[1], event])   # N5: bounded
    try:
        tier = segmentation_service.persist_metadata(segmentation_id)
    except ConflictException as ce:
        segmentation_service.discard_cached(segmentation_id)   # never keep a confirmation of a stale mask
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=ce.message,
                            headers={"X-Conflict": "segmentation-stale-write"})
    if tier is None:
        metadata.clinician_review, metadata.clinician_review_history = previous
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="The confirmation could not be stored durably; nothing was recorded. Try again.",
        )
    if getattr(segmentation_service, "cache", None):
        await segmentation_service.cache.delete(f"seg:metadata:{segmentation_id}")
    logger.info("DIS confirmation recorded", extra={
        "segmentation_id": segmentation_id, "reviewed_by": current_user.username, "event": event.event,
        "mask_sha256": stored_digest,
        # RC-169: which lesions counted from this moment (also in the history)
        "typical_lesions": [les["first_voxel"] for les in judgement["typical_lesions"]],
        "regions_without_typical_lesion": judgement["regions_without_typical_lesion"],
    })
    return {"success": True, "already_confirmed": already, "clinician_review": review.model_dump(),
            "history_length": len(metadata.clinician_review_history)}


@router.get("/{segmentation_id}/nifti")
async def get_segmentation_nifti(
    segmentation_id: str,
    ref_file_id: Optional[str] = None,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    storage_service: IStorageService = Depends(get_storage_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """
    Serve the segmentation as a raw NIfTI file (.nii.gz) for WebGL-based viewers.

    If ref_file_id is provided, regenerates the NIfTI using the reference MRI's affine matrix,
    ensuring the overlay aligns perfectly with the displayed brain image regardless of how
    the segmentation was originally saved.
    """
    try:
        nifti_data = None
        # Re-review R2: with ref_file_id the response says what was served — "aligned" (realigned onto the
        # reference grid), "as-stored" (not on that grid: served unchanged), "failed" (reference unavailable or
        # alignment error: served unchanged, never a 500). The viewers apply their own grid checks either way.
        alignment = None

        if ref_file_id:
            # Load the EXISTING segmentation NIfTI from GCS (not internal mask)
            existing_bytes = segmentation_service.get_segmentation_nifti(segmentation_id)
            if not existing_bytes:
                raise HTTPException(status_code=404, detail=f"Segmentation NIfTI not found for {segmentation_id}")

            # CAPA-009 (RC-036, RC-027): the reference image is a client-supplied storage path.
            # Parse and authorize it; never use the raw client string as a bucket key.
            _ref = await require_imaging_access(ref_file_id, current_user)
            nifti_data = existing_bytes
            alignment = "failed"
            try:
                ref_blob = segmentation_service.gcs_bucket.blob(_ref.object_path)
                if ref_blob.exists():
                    ref_buffer = io.BytesIO()   # PRB-004 review M1: `io` was not imported (NameError, CAPA-006 PA-6.4)
                    ref_blob.download_to_file(ref_buffer)
                    # PRB-004 review M1 (RC-073): realigned onto the reference grid only when the stored mask IS on
                    # that grid (legacy in-plane transpose undone by the RC-031 marker); then served with the RC-031
                    # marker and the mask's own display range. Otherwise served unchanged — never stamped with the
                    # reference affine (that fabricated an alignment for identity-fallback / other-grid masks).
                    aligned = segmentation_service.align_stored_mask_to_reference(existing_bytes, ref_buffer.getvalue())
                    if aligned is not None:
                        nifti_data, alignment = aligned, "aligned"
                    else:
                        alignment = "as-stored"
            except Exception as align_error:   # re-review R2: never a 500 for an alignment problem
                nifti_data, alignment = existing_bytes, "failed"
                logger.warning("Segmentation NIfTI alignment failed; stored file served unchanged", extra={
                    "segmentation_id": segmentation_id,
                    "error": str(align_error),
                })
            logger.info("Segmentation NIfTI realignment", extra={
                "segmentation_id": segmentation_id,
                "alignment": alignment,
            })
        else:
            # Get the segmentation NIfTI from GCS (original orientation)
            nifti_data = segmentation_service.get_segmentation_nifti(segmentation_id)

        if nifti_data is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Segmentation NIfTI file not found for {segmentation_id}"
            )

        logger.info("Serving segmentation NIfTI file", extra={
            "segmentation_id": segmentation_id,
            "size_bytes": len(nifti_data)
        })

        headers = {
            "Content-Disposition": f'inline; filename="{segmentation_id}_segmentation.nii.gz"',
            "Content-Length": str(len(nifti_data)),
            "Cache-Control": PATIENT_DATA_CACHE_CONTROL,  # RC-149: changes, and is patient data
            "Access-Control-Expose-Headers": "Content-Disposition, Content-Length, X-Mask-Alignment"
        }
        if alignment is not None:
            headers["X-Mask-Alignment"] = alignment
        return Response(content=nifti_data, media_type="application/gzip", headers=headers)

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error serving segmentation NIfTI", extra={
            "segmentation_id": segmentation_id,
            "error": str(e)
        })
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get segmentation NIfTI: {str(e)}"
        )


# =============================================================================
# ITK-SNAP STYLE ARCHITECTURE: Binary mask endpoints for local-first editing
# =============================================================================
# These endpoints enable the frontend to:
# 1. Download the entire 3D mask once at startup
# 2. Edit locally in memory (instant, no network)
# 3. Upload the complete mask only when user clicks "Save"
# =============================================================================

@router.get("/{segmentation_id}/mask/binary")
async def get_binary_mask(
    segmentation_id: str,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """
    Download the complete 3D segmentation mask as raw binary data.

    ITK-SNAP Architecture: The frontend loads this ONCE at startup,
    stores it in memory, and all painting happens locally without
    any network calls. This is how professional segmentation tools work.

    Returns:
        Raw binary data (Uint8Array) with header containing dimensions.
        Format: [depth:4bytes][height:4bytes][width:4bytes][mask_data:D*H*W bytes]
    """
    try:
        # The stored drawing (RC-170): the names of its regions come from the stored document, and a copy loaded before
        # would be drawn with the names of a later one
        seg_data = segmentation_service.get_current(segmentation_id)
        if seg_data is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Segmentation {segmentation_id} not found"
            )
        masks_3d = seg_data["masks_3d"]  # numpy array (D, H, W), dtype=uint8

        # Get dimensions
        depth, height, width = masks_3d.shape

        # Create binary buffer with header
        # Header: 12 bytes (3 x uint32 for dimensions)
        # Data: D * H * W bytes
        import struct
        header = struct.pack('<III', depth, height, width)  # Little-endian uint32
        mask_bytes = masks_3d.tobytes()

        binary_data = header + mask_bytes

        # A-2: the GCS object generation for the bytes we are returning. The client
        # holds this as its OWN concurrency baseline and round-trips it as `If-Match`
        # on save, so two tabs that loaded at different generations are told apart
        # even when they share one instance's cache. None (local tier / unknown) ->
        # header omitted, and the save falls back to the instance baseline.
        generation = segmentation_service.get_generation(segmentation_id)

        exposed = ["X-Mask-Depth", "X-Mask-Height", "X-Mask-Width", "Content-Length"]
        resp_headers = {
            "Content-Length": str(len(binary_data)),
            "X-Mask-Depth": str(depth),
            "X-Mask-Height": str(height),
            "X-Mask-Width": str(width),
            "Cache-Control": PATIENT_DATA_CACHE_CONTROL,   # RC-149
        }
        if generation is not None:
            resp_headers["X-Mask-Generation"] = str(generation)
            exposed.append("X-Mask-Generation")
        resp_headers["Access-Control-Expose-Headers"] = ", ".join(exposed)

        logger.info("Serving binary mask", extra={
            "segmentation_id": segmentation_id,
            "shape": (depth, height, width),
            "size_bytes": len(binary_data),
            "gcs_generation": generation,
        })

        return Response(
            content=binary_data,
            media_type="application/octet-stream",
            headers=resp_headers,
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error serving binary mask", extra={
            "segmentation_id": segmentation_id,
            "error": str(e)
        })
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get binary mask: {str(e)}"
        )


@router.put("/{segmentation_id}/mask/binary")
async def upload_binary_mask(
    segmentation_id: str,
    request: Request,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """
    Upload the complete 3D segmentation mask from the frontend.

    ITK-SNAP Architecture: This is called ONLY when the user clicks "Save".
    All painting happens locally in the frontend - no network calls per stroke.

    Expects:
        Raw binary data (Uint8Array) with header containing dimensions.
        Format: [depth:4bytes][height:4bytes][width:4bytes][mask_data:D*H*W bytes]

    Returns:
        Success confirmation with voxel count
    """
    try:
        # Read raw binary data
        body = await request.body()

        if len(body) < 12:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid binary data: too short for header"
            )

        # Parse header
        import struct
        depth, height, width = struct.unpack('<III', body[:12])
        mask_bytes = body[12:]

        expected_size = depth * height * width
        if len(mask_bytes) != expected_size:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid mask size: expected {expected_size}, got {len(mask_bytes)}"
            )

        # Convert to numpy array. np.frombuffer yields a READ-ONLY view backed by
        # the immutable request bytes; a subsequent in-place /paint edit on this
        # cached array would raise "assignment destination is read-only" -> 500
        # (audit P-1.1). .copy() gives a writable, C-contiguous array.
        masks_3d = np.frombuffer(mask_bytes, dtype=np.uint8).reshape((depth, height, width)).copy()

        # Load existing segmentation to get metadata
        seg_data = segmentation_service.get_loaded(segmentation_id)
        if seg_data is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Segmentation {segmentation_id} not found"
            )

        # Class C guard (audit #12): reject an upload whose dims don't match the
        # segmentation's KNOWN shape. The len==D*H*W self-consistency check above does NOT
        # catch a height/width SWAP (same product, transposed) — persisting it would relocate
        # every voxel (a wrong-location hazard). The mask grid is fixed by the source image.
        existing = seg_data.get("masks_3d")
        known_shape = (tuple(existing.shape) if existing is not None and getattr(existing, "size", 0)
                       else seg_data.get("image_shape"))
        if known_shape is not None and tuple(masks_3d.shape) != tuple(known_shape):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(f"Uploaded mask shape {tuple(masks_3d.shape)} != segmentation shape "
                        f"{tuple(known_shape)}; refusing to persist a dimension mismatch/swap."),
            )

        # A-2 optimistic concurrency. A client that read the mask's GCS generation
        # (X-Mask-Generation on GET) round-trips it as `If-Match` so a save is
        # refused (409) instead of clobbering a newer version written by another
        # session — this is the authoritative guard and the shipped frontend ALWAYS
        # sends it. `X-Overwrite: true` is the deliberate "overwrite anyway" escape
        # hatch (the reconcile UI's explicit choice). With NO If-Match the write
        # falls back to this instance's cached generation; note that `get_loaded`
        # just above may have (re)loaded the CURRENT generation on a cold instance,
        # so the tokenless path is best-effort only and does NOT by itself guarantee
        # anti-clobber — hence the client token is required for the real guarantee. (A-2)
        if_match = request.headers.get("If-Match")
        overwrite = request.headers.get("X-Overwrite", "").strip().lower() in ("1", "true", "yes")
        persist_kwargs = {}
        if overwrite:
            persist_kwargs["force"] = True
        elif if_match is not None:
            try:
                persist_kwargs["expected_generation"] = int(if_match.strip().strip('"'))
            except ValueError:
                # Unparseable token -> ignore it and use the instance baseline
                # (never silently downgrade to an unconditional overwrite).
                pass

        # Update the mask in cache
        seg_data["masks_3d"] = masks_3d
        seg_data["metadata"].modified_at = datetime.utcnow()
        # RC-047: a changed mask voids a confirmed AI review (also enforced again in persist()).
        review_reset = segmentation_service.enforce_review_binding(seg_data)

        # Save to GCS (this is the ONLY time we save during editing). persist()
        # returns the durability tier so we don't claim an unqualified success when
        # only the ephemeral local fallback was written (audit P-4.3).
        try:
            durability = segmentation_service.persist(segmentation_id, **persist_kwargs)
        except ConflictException as ce:
            # Roll back by EVICTING all in-memory state (mask + A-2 generation
            # baseline). Restoring `existing` (this instance's cached mask) is
            # WRONG on a multi-instance deployment: if another instance advanced
            # the durable object, `existing` is stale and would pin an old mask +
            # stale generation, so the clinician's "reload the newer version" would
            # show the OLD mask and loop on conflicts (A-2 Finding 1). Eviction
            # makes the next read (incl. discard-and-reload) fetch the authoritative
            # durable version. The durable object itself is untouched.
            segmentation_service.discard_cached(segmentation_id)
            logger.warning("Binary mask save refused (concurrency conflict)", extra={
                "segmentation_id": segmentation_id,
                "expected_generation": ce.details.get("expected_generation") if ce.details else None,
            })
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=ce.message,
                headers={"X-Conflict": "segmentation-stale-write"},
            )
        durable = durability == "gcs"

        # Count annotated voxels
        annotated_voxels = int(np.sum(masks_3d > 0))
        provenance = getattr(seg_data["metadata"], "ai_provenance", None)
        if provenance is not None and getattr(segmentation_service, "cache", None):
            await segmentation_service.cache.delete(f"seg:metadata:{segmentation_id}")

        logger.info("Binary mask uploaded and saved", extra={
            "segmentation_id": segmentation_id,
            "shape": (depth, height, width),
            "annotated_voxels": annotated_voxels,
            "durability": durability,
        })

        if durable:
            message = f"Mask saved successfully ({annotated_voxels} annotated voxels)"
        else:
            # GCS/Firestore write did not succeed — the data is NOT durably stored.
            # Surface this so the client can keep a local backup and retry.
            message = (
                f"Mask saved to a non-durable local fallback only "
                f"({annotated_voxels} annotated voxels). It may be lost on server "
                f"restart — keep a local copy and retry saving."
            )
            logger.warning("Binary mask NOT durably persisted", extra={
                "segmentation_id": segmentation_id,
                "durability": durability,
            })

        return {
            "success": True,
            "durable": durable,
            "storage": durability or "none",
            "segmentation_id": segmentation_id,
            "shape": {"depth": depth, "height": height, "width": width},
            "annotated_voxels": annotated_voxels,
            "message": message,
            # A-2: the object generation AFTER this write. The client refreshes its
            # baseline with this so its OWN next sequential save matches instead of
            # false-conflicting against the generation it just advanced. None on the
            # local tier (no durable GCS generation).
            "generation": segmentation_service.get_generation(segmentation_id),
            # RC-047: current AI provenance (a confirmed review is reset when the mask changed).
            "ai_provenance": provenance.model_dump() if provenance is not None else None,
            "ai_review_reset": bool(review_reset),
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error uploading binary mask", extra={
            "segmentation_id": segmentation_id,
            "error": str(e)
        })
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to upload binary mask: {str(e)}"
        )


@router.get("/{segmentation_id}/info")
async def get_segmentation_info(
    segmentation_id: str,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 CA-2.1 RC-029 - object-level authorization.
    _authorized=Depends(require_segmentation_access),
):
    """
    Get segmentation metadata and dimensions without downloading the full mask.

    Useful for the frontend to know the mask dimensions before downloading.
    """
    try:
        # Load segmentation (from cache or durable storage)
        seg_data = segmentation_service.get_loaded(segmentation_id)
        if seg_data is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Segmentation {segmentation_id} not found"
            )
        masks_3d = seg_data["masks_3d"]
        metadata = seg_data["metadata"]

        depth, height, width = masks_3d.shape
        annotated_voxels = int(np.sum(masks_3d > 0))

        return {
            "segmentation_id": segmentation_id,
            "file_id": metadata.file_id,
            "shape": {"depth": depth, "height": height, "width": width},
            "total_voxels": depth * height * width,
            "annotated_voxels": annotated_voxels,
            "labels": [label.dict() for label in metadata.labels],
            "created_at": metadata.created_at.isoformat(),
            "modified_at": metadata.modified_at.isoformat(),
            "description": metadata.description
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error getting segmentation info", extra={
            "segmentation_id": segmentation_id,
            "error": str(e)
        })
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to get segmentation info: {str(e)}"
        )
