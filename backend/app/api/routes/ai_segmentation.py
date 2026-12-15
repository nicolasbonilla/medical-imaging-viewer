"""
AI Segmentation API routes for brain MRI.

Provides endpoints for:
- Interactive AI segmentation (click-based)
- Automatic brain structure segmentation
- Brain anomaly detection
- AI task status polling
- Available models listing

@module api.routes.ai_segmentation
"""

from fastapi import APIRouter, Depends, HTTPException, status
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field

from app.security import get_current_active_user
from app.security.models import User
from app.security.patient_access_dependency import require_imaging_access
from app.security.resource_access import authorize_mask_specs, authorize_patient_id
from app.security.ownership import initiators

from app.core.logging import get_logger
from app.utils import VoxelSpacingUnavailableError
from app.core.container import get_segmentation_service, get_storage_service
from app.core.interfaces.ai_interface import (
    InteractiveSegmentRequest,
    AutoSegmentRequest,
    AnomalyDetectionRequest,
    AITaskResult,
    AnomalyDetectionResult,
    VolumetryResult,
    VolumetryComparisonResult,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/ai", tags=["AI Segmentation"])


def get_ai_service():
    """Dependency to get AI segmentation service from DI container."""
    from app.core.container import get_container
    container = get_container()
    return container.ai_segmentation_service()


async def _authorized_image_request(request, current_user: User):
    """CAPA-009 (RC-036): authorize the image (and any mask) a request names, and replace
    the raw client file_id by the parsed, patient-authorized storage path (RC-027)."""
    ref = await require_imaging_access(request.file_id, current_user)
    mask_id = getattr(request, "current_mask_id", None)
    if mask_id:
        await authorize_mask_specs([{"type": "segmentation", "id": mask_id}], current_user)
    return request.model_copy(update={"file_id": ref.object_path})


# =============================================================================
# Interactive Segmentation
# =============================================================================

@router.post(
    "/segment/interactive",
    response_model=AITaskResult,
    summary="Interactive brain segmentation",
    description="Run interactive 3D brain segmentation from user click points. "
                "The user clicks on a 2D slice and the AI generates a full 3D mask.",
)
async def segment_interactive(
    request: InteractiveSegmentRequest,
    ai_service=Depends(get_ai_service),
    current_user: User = Depends(get_current_active_user),
):
    """Interactive segmentation: click points → 3D mask."""
    request = await _authorized_image_request(request, current_user)   # CAPA-009
    logger.info(
        f"[AI] Interactive segmentation requested: "
        f"file_id={request.file_id}, model={request.model}, "
        f"clicks={len(request.click_points)}"
    )
    result = await ai_service.segment_interactive(request)
    initiators.record("ai-task", getattr(result, "task_id", None), current_user)
    return result


# =============================================================================
# Automatic Brain Structure Segmentation
# =============================================================================

@router.post(
    "/segment/auto",
    response_model=AITaskResult,
    summary="Automatic brain structure segmentation",
    description="Automatically segment 30+ brain structures (hippocampus, "
                "ventricles, cortex, thalamus, etc.) using SynthSeg.",
)
async def segment_auto(
    request: AutoSegmentRequest,
    ai_service=Depends(get_ai_service),
    current_user: User = Depends(get_current_active_user),
):
    """Auto segmentation: file_id → full brain labelmap."""
    request = await _authorized_image_request(request, current_user)   # CAPA-009
    logger.info(
        f"[AI] Auto segmentation requested: "
        f"file_id={request.file_id}, model={request.model}"
    )
    result = await ai_service.segment_auto(request)
    initiators.record("ai-task", getattr(result, "task_id", None), current_user)
    return result


# =============================================================================
# Brain Anomaly Detection
# =============================================================================

@router.post(
    "/anomaly/detect",
    response_model=AnomalyDetectionResult,
    summary="Detect brain anomalies",
    description="Detect brain anomalies including tumors, lesions, hemorrhages, "
                "infarcts, and atrophy patterns. Returns a probability heatmap "
                "and a list of detected anomalies.",
)
async def detect_anomalies(
    request: AnomalyDetectionRequest,
    ai_service=Depends(get_ai_service),
    current_user: User = Depends(get_current_active_user),
):
    """Anomaly detection: file_id → heatmap + anomaly list."""
    request = await _authorized_image_request(request, current_user)   # CAPA-009
    logger.info(
        f"[AI] Anomaly detection requested: "
        f"file_id={request.file_id}, sensitivity={request.sensitivity}"
    )
    # RC-155 (REQ-SAFE-075, HAZ-004; PRB-036 F6b): no detection model exists. This answered 200 with an empty
    # anomaly list — "nothing found" for an image nobody analysed. Now 501 with the reason.
    from app.services.ai_segmentation_service import AnomalyDetectionUnavailableError
    try:
        result = await ai_service.detect_anomalies(request)
    except AnomalyDetectionUnavailableError as e:
        raise HTTPException(status_code=status.HTTP_501_NOT_IMPLEMENTED, detail=str(e))
    return result


# =============================================================================
# Task Status Polling
# =============================================================================

@router.get(
    "/segment/{task_id}/status",
    response_model=AITaskResult,
    summary="Get AI task status",
    description="Poll the status of an async AI segmentation task. "
                "Use this to check progress and get the result when completed.",
)
async def get_task_status(
    task_id: str,
    ai_service=Depends(get_ai_service),
    current_user: User = Depends(get_current_active_user),
):
    """Poll async AI task: task_id → status + result (initiator or administrator only)."""
    initiators.authorize("ai-task", task_id, current_user, "Task")   # CAPA-009
    result = await ai_service.get_task_status(task_id)
    return result


# =============================================================================
# Available Models
# =============================================================================

@router.get(
    "/models",
    response_model=List[Dict[str, Any]],
    summary="List available AI models",
    description="List all available AI models for brain segmentation and their "
                "configuration status. Models that are not configured will return "
                "graceful errors when invoked.",
)
async def list_models(
    ai_service=Depends(get_ai_service),
    current_user: User = Depends(get_current_active_user),
):
    """List available AI models and configuration status."""
    models = await ai_service.list_available_models()
    return models


# =============================================================================
# Brain Structure Labels Reference
# =============================================================================

@router.get(
    "/labels/synthseg",
    summary="Get SynthSeg brain structure labels",
    description="Returns the mapping of SynthSeg label IDs to brain structure "
                "names and colors (FreeSurfer convention).",
)
async def get_synthseg_labels(current_user: User = Depends(get_current_active_user)):
    """Get brain structure label reference."""
    from app.services.ai_segmentation_service import SYNTHSEG_LABELS
    labels = [
        {
            "id": label_id,
            "name": name,
            "color": color,
        }
        for label_id, (name, color) in SYNTHSEG_LABELS.items()
    ]
    return {"labels": labels, "count": len(labels)}


# =============================================================================
# Brain Volumetry
# =============================================================================

class VolumetryRequest(BaseModel):
    """Request for brain volumetry computation."""
    segmentation_id: str = Field(..., description="ID of the segmentation to measure")
    voxel_spacing: Optional[List[float]] = Field(
        default=None,
        description="IGNORED (RC-152, PRB-036 F3): accepted for older clients only. The voxel spacing is always "
                    "read from the segmentation's source image; the request is refused (422) when it cannot be.",
    )
    patient_age: Optional[int] = Field(None, ge=0, le=150)
    patient_sex: Optional[str] = Field(
        None, pattern="^(M|F)$",
        description="Accepted but NOT yet used for normative comparison (audit #6): "
                    "NORMATIVE_VOLUMES is single-sex, so percentiles/abnormality flags are "
                    "age-based only. The response carries normative_sex_stratified=false.")


class VolumetryCompareRequest(BaseModel):
    """Request for longitudinal volumetry comparison."""
    patient_id: str
    timepoints: List[Dict[str, Any]] = Field(
        ...,
        min_length=2,
        description="List of timepoint dicts with study_id, date, structures",
    )


def get_volumetry_service():
    """Lazy-load brain volumetry service (CPU-only, no heavy deps)."""
    from app.services.brain_volumetry_service import BrainVolumetryService
    return BrainVolumetryService()


@router.post(
    "/volumetry/compute",
    response_model=VolumetryResult,
    summary="Compute brain volumetry",
    description="Compute per-structure volumes from a brain segmentation mask. "
                "Compares against normative data when patient age is provided. "
                "Runs on CPU — no GPU required.",
)
async def compute_volumetry(
    request: VolumetryRequest,
    volumetry_service=Depends(get_volumetry_service),
    current_user: User = Depends(get_current_active_user),
    seg_service=Depends(get_segmentation_service),
    storage_service=Depends(get_storage_service),
):
    """Volumetry: segmentation_id → per-structure volumes in mm3 and mL."""
    # CAPA-009 (RC-036): the segmentation must belong to a patient the caller may access.
    await authorize_mask_specs([{"type": "segmentation", "id": request.segmentation_id}], current_user)
    logger.info(
        f"[AI] Volumetry requested: "
        f"segmentation_id={request.segmentation_id}, "
        f"age={request.patient_age}, sex={request.patient_sex}"
    )

    # Load the segmentation mask from storage via SegmentationService
    try:
        seg_id = request.segmentation_id

        # RC-151: the stored version of the segmentation
        seg_data = seg_service.get_current(seg_id)
        if seg_data is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Segmentation {seg_id} not found. "
                       f"Make sure the segmentation is saved before computing volumetry.",
            )
        mask = seg_data["masks_3d"]  # numpy array (D, H, W), dtype=uint8

        if mask is None or mask.size == 0:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Segmentation {seg_id} has no mask data",
            )

        # RC-152 (REQ-SAFE-075, RC-024, HAZ-014/HAZ-002; PRB-036 F3): the voxel spacing comes ONLY from the source
        # image, read by the same function as the lesion routes. Before: the client's value was used (the viewer
        # always sent [1, 1, 1]); when it was [1, 1, 1] the spacing was read from the stored mask's header — which
        # carries an identity 1 mm affine when the source image could not be read at save time — and any failure
        # fell back to 1 mm in silence: volumes in mL and atrophy flags from an assumed geometry. Never assumed now:
        # unreadable -> VoxelSpacingUnavailableError -> 422 VOXEL_SPACING_UNAVAILABLE (exception handler).
        from app.api.routes.segmentation_analysis import _voxel_spacing_from_source_image
        voxel_spacing = await _voxel_spacing_from_source_image(
            getattr(seg_data["metadata"], "file_id", None), storage_service, context=f"segmentation {seg_id}")
        voxel_spacing = tuple(float(v) for v in voxel_spacing)
        if request.voxel_spacing is not None:
            logger.info("[AI] client voxel_spacing ignored (RC-152); source image spacing used")

        result = volumetry_service.compute_volumes(
            mask=mask,
            voxel_spacing=voxel_spacing,
            segmentation_id=seg_id,
            patient_age=request.patient_age,
            patient_sex=request.patient_sex,
        )
        return result

    except HTTPException:
        raise
    except VoxelSpacingUnavailableError:
        raise          # RC-152: 422 by its handler, never a 500 and never an assumed 1 mm
    except Exception as e:
        logger.error(f"[AI] Volumetry computation failed: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Volumetry computation failed: {str(e)}",
        )


@router.post(
    "/volumetry/compare",
    response_model=VolumetryComparisonResult,
    summary="Compare brain volumes longitudinally",
    description="Compare brain structure volumes across multiple timepoints "
                "for longitudinal tracking (atrophy progression, treatment response).",
)
async def compare_volumetry(
    request: VolumetryCompareRequest,
    volumetry_service=Depends(get_volumetry_service),
    current_user: User = Depends(get_current_active_user),
):
    """Longitudinal comparison: timepoints → change percentages + trends."""
    await authorize_patient_id(request.patient_id, current_user)   # CAPA-009 (RC-036)
    logger.info(
        f"[AI] Volumetry comparison requested: "
        f"patient_id={request.patient_id}, timepoints={len(request.timepoints)}"
    )

    result = volumetry_service.compare_timepoints(
        patient_id=request.patient_id,
        timepoints=request.timepoints,
    )
    return result
