"""API routes for segmentation ANALYSIS.

Comparison (Dice / agreement map), lesion analysis + McDonald DIS
assessment, longitudinal tracking, lesion annotations and DICOM-SEG
export. Split out of segmentation.py (C3 decomposition): same
/segmentation prefix, same handlers, mounted in main.py after the
CRUD router so no route is shadowed.
"""

from fastapi import APIRouter, HTTPException, Depends, Request
from fastapi.responses import Response
from datetime import datetime
from typing import Optional
import inspect
import sys
import numpy as np

import struct

from app.security import get_current_active_user
from app.security.models import User
# HAZ-010 / RC-029 (CAPA-007): these routes were split out of segmentation.py (C3,
# 2026-07-10) after RC-029 was wired there, and never received object-level authorization.
from app.security.resource_access import require_segmentation_access, authorize_mask_specs
from app.core.logging import get_logger
from app.utils import resolve_voxel_spacing, VoxelSpacingUnavailableError
from app.core.interfaces.storage_interface import IStorageService
from app.core.container import get_segmentation_service, get_storage_service
from app.services.segmentation_service import SegmentationService
from app.services.segmentation_comparison_service import (
    compare_two_masks,
    compute_agreement_map,
)
from app.services.lesion_analysis_service import (
    analyze_lesions,
    compute_dis_criteria,
    has_current_size_rule,
    MAGNIMS_REGIONS,
)
from app.services.longitudinal_tracking_service import compare_timepoints
from app.services import longitudinal_candidate_safety as lcs
from app.services import quality_gate as qg
# PRB-003 (RC-070): DIS only on a segmentation a clinician confirmed for its current mask.
from app.services import dis_review_gate as dis_gate
from app.services import lesion_readings
from app.core.config import get_settings
from app.utils import load_nifti_from_bytes

settings = get_settings()

router = APIRouter(prefix="/segmentation", tags=["segmentation"])
logger = get_logger(__name__)


async def _voxel_spacing_from_source_image(file_id, storage_service, context: str):
    """Resolve (dz, dy, dx) in mm from a segmentation's SOURCE IMAGE.

    RC-024 required real voxel geometry, but every analysis route resolved it from
    the SEGMENTATION metadata via resolve_voxel_spacing() — and SegmentationMetadata
    never carries pixel_spacing/slice_thickness (it has no `extra_fields`). So
    resolve_voxel_spacing(seg_metadata) always raised and lesion-analysis /
    dis-assessment / compare returned 500 for every call. (The RC-024 unit test used
    a mock object WITH extra_fields, so it never exercised the real metadata.)

    The geometry lives on the source image. NIfTI zooms are native (za0, za1, zk);
    the internal mask is (D,H,W)=(k,a0,a1), so the spacing order is (zk, za0, za1).
    """
    if not file_id:
        raise VoxelSpacingUnavailableError(
            f"{context}: segmentation has no source image file_id; cannot resolve voxel spacing."
        )
    try:
        file_data = await storage_service.download_file(settings.GCS_BUCKET_NAME, file_id)
        img, _ = load_nifti_from_bytes(file_data, normalize=False)
        zooms = img.header.get_zooms()[:3]
    except Exception as e:
        raise VoxelSpacingUnavailableError(
            f"{context}: could not read voxel geometry from source image {file_id}: {e}"
        )
    spacing = lcs.voxel_spacing(img)                 # the ONE rule (eleventh review of PR #81)
    if spacing is None:
        raise VoxelSpacingUnavailableError(
            f"{context}: source image {file_id} has no usable voxel spacing (zooms={zooms})."
        )
    return spacing


async def _load_source_intensity(file_id, storage_service, context: str):
    """Load a segmentation's SOURCE MRI intensities for longitudinal registration.

    Returns (intensity_internal_3d float32, spacing) or (None, None) on ANY failure.
    Best-effort by contract: registration is advisory and must never block or 500 the
    comparison — a missing/unreadable source image simply disables registration and
    the caller falls back to the index-aligned comparison (candidate firewall intact).

    The array is returned in the SAME internal order as the mask ((k,a0,a1), RC-031),
    so it lines up voxel-for-voxel with the segmentation grid.
    """
    if not file_id:
        return None, None, None
    try:
        file_data = await storage_service.download_file(settings.GCS_BUCKET_NAME, file_id)
        img, data = load_nifti_from_bytes(file_data, normalize=False)
        data = np.asarray(data, dtype=np.float32)
        if data.ndim != 3:
            return None, None, None
        intensity = np.transpose(data, (2, 0, 1))  # native (a0,a1,k) -> internal (k,a0,a1)
        spacing = lcs.rc062_voxel_spacing(img)     # the ONE helper, shared with the quality gate's prediction (S3)
        return intensity, spacing, img  # img (with affine) enables MSMask atlas region mapping
    except Exception as e:  # noqa: BLE001 — advisory; never block the comparison
        logger.warning(f"[{context}] source intensity load failed; registration disabled: {e}")
        return None, None, None


def _source_acquisition(file_id):
    """RC-062 (CAPA-013): acquisition record of a segmentation's source image, or None.

    Read from the image's instance record (written from the DICOM header at PACS import).
    None — no record, no source image, unreadable — makes the comparison abstain."""
    return lcs.read_source_acquisition(file_id)


def _memo_acquisition(file_id, memo):
    """The acquisition record of a source image, read once per request (E2, first review of PR #81)."""
    if not file_id:
        return None
    if file_id not in memo:
        memo[file_id] = _source_acquisition(file_id)
    return memo[file_id]


def _attestation(body) -> tuple:
    """F1 (third review of PR #81): the physician's per-visit FLAIR attestation of a comparison — validated by the ONE
    pydantic model qg.PairAttestation (strict booleans, no other key; thirteenth review)."""
    from pydantic import ValidationError
    raw = body.get("quality_gate_attestation") if isinstance(body, dict) else None
    if raw is None:
        return (False, False)
    try:
        a = qg.PairAttestation.model_validate(raw)
    except ValidationError:
        raise HTTPException(status_code=400, detail="quality_gate_attestation must map tp1/tp2 to true or false")
    return (a.tp1, a.tp2)


async def _gate_setup(specs, body, segmentation_service, storage_service, current_user, request):
    """The ONE gate set-up of the comparison and the SEL search (tenth review of PR #81): returns
    (gate, metas, acq_memo, visit_check, pair). With QUALITY_GATE_ENFORCED off: (None, {}, {}, None, None) — nothing is
    read and the routes run as on the base branch (G26). Twelfth review (K1/K2): the gate carries a signed token of its
    decision bound to the pair (both segmentation ids, source files and versions) and the clinician; the answer carries
    the pair, which the report checks against the token.

    C2 (first review): the gate decides from the STORED records before any mask, image, registration or atlas is
    loaded. Second review, findings 2 and 4: each segmentation's metadata is read ONCE here (``metas``, for the
    loaders); missing or unreadable metadata is an unknown source, so the gate ABSTAINS with its reason — never a 404
    or a 500. Fifth review (G26): the request's quality_gate_attestation is read only here, after the flag. Ninth
    review (G35): an invalid request keeps its own 400, and the visit check runs before the gate; its result is
    returned for the route (O3). E2: the independent reads run concurrently and each acquisition record is read once
    (``acq_memo``, reused by RC-062)."""
    if not settings.QUALITY_GATE_ENFORCED:
        return None, {}, {}, None, None
    attestation = _attestation(body)
    import asyncio
    for spec in specs:
        if spec.get("type") not in ("segmentation", "instance"):
            raise HTTPException(status_code=400, detail=f"Unknown mask type: {spec.get('type')}")
    metas: dict = {}
    acq_memo: dict = {}

    async def _meta(spec):
        if spec.get("type") != "segmentation":
            return None                          # an instance mask has no source image: the gate abstains
        try:
            meta = await segmentation_service.get_metadata(spec.get("id"))
        except Exception as e:  # noqa: BLE001 — unknown source: the gate abstains with its reason
            logger.warning("Segmentation metadata unreadable for the quality gate", extra={"error": str(e)})
            meta = None
        metas[spec.get("id")] = meta
        return meta

    async def _header(source):
        if not source:
            return None, None
        version = await qg.file_version(storage_service, settings.GCS_BUCKET_NAME, source)
        return version, await qg.visit_header_fields(storage_service, settings.GCS_BUCKET_NAME, source, version_key=version)

    async def _records(source):
        if not source:
            return None, None
        acq, desc = await asyncio.to_thread(qg.stored_records, source)
        acq_memo[source] = acq
        return acq, desc

    sources = [getattr(m, "file_id", None) for m in await asyncio.gather(*(_meta(s) for s in specs))]
    # K8 (fourteenth review of PR #81): the cheap visit check FIRST (a 400 for the same mask, visit or a reversed order:
    # G35) — a pair it refuses starts no header download and no record read; then the reads, concurrently
    visit_check = await _visit_check(specs[0], specs[1], sources[0], sources[1])
    records, read = await asyncio.gather(asyncio.gather(*(_records(s) for s in sources)),
                                         asyncio.gather(*(_header(s) for s in sources)))
    gate = await asyncio.to_thread(qg.comparison_gate, *sources, headers=[h for _, h in read], records=list(records),
                                   attestation=attestation, visit_ok=visit_check.get("status") == "ok",
                                   user=current_user, request=request)
    pair = {label: {"id": spec.get("id"), "source": source, "version": qg.version_text(version)}
            for label, spec, source, (version, _) in zip(("tp1", "tp2"), specs, sources, read)}
    gate = {**gate, "token": qg.decision_token(gate, pair, getattr(current_user, "id", ""))}
    return gate, metas, acq_memo, visit_check, pair


def _sel_input_type_error():
    raise HTTPException(status_code=400,
                        detail="SEL detection requires segmentation-type inputs "
                               "(needs the source FLAIR intensities).")


def _source_visit(file_id):
    """Review of PR #63: the study (visit) and study date of a segmentation's source image, or None.
    Returns an awaitable in production (study service); tests may return the record directly."""
    return lcs.read_source_visit(file_id)


async def _visit_check(spec_tp1, spec_tp2, source_tp1, source_tp2) -> dict:
    """Visit 2 must be a different, later visit than visit 1. Same visit or wrong order: the
    comparison is refused (400). Unknown dates: the result abstains (RC-062)."""
    if spec_tp1.get("id") == spec_tp2.get("id") or (source_tp1 and source_tp1 == source_tp2):
        raise HTTPException(status_code=400, detail="Choose two different visits: both timepoints are the same.")

    async def visit(file_id):
        if not file_id:
            return None
        v = _source_visit(file_id)
        return await v if inspect.isawaitable(v) else v

    check = lcs.check_visit_order(await visit(source_tp1), await visit(source_tp2))
    if check["status"] == "same_visit":
        raise HTTPException(status_code=400, detail="Choose two different visits: both segmentations belong to the same visit.")
    if check["status"] == "wrong_order":
        raise HTTPException(status_code=400, detail="Visit 2 must be later than visit 1.")
    return check


def _stored_review(segmentation_service, tp1_id, tp2_id, entry=None):
    """Review of PR #63: the reader decisions stored for this pair, or None when none were recorded.
    Raises when they cannot be read — the caller reports it instead of showing 'awaiting review'.
    `entry`: the copy the caller is about to write (read again here, it could be another one)."""
    if entry is None:                                    # RC-170: with the decisions recorded through another instance
        entry = segmentation_service.get_current(tp2_id)
    if entry is None:
        raise RuntimeError("follow-up segmentation not loaded")
    analysis = getattr(entry["metadata"], "analysis_data", None) or {}
    reviews = analysis.get("longitudinal_reviews") or {}
    if not isinstance(reviews, dict):
        raise RuntimeError("stored decisions are not readable")
    record = reviews.get(tp1_id)
    if record is not None and not isinstance(record, dict):
        raise RuntimeError("stored decisions for this pair are not readable")
    return record


# Single source of truth: the guard lives in the Class C classifier (HAZ-005, RC-032).
from app.services.ms_region_classifier import looks_mni as _looks_mni  # noqa: E402


def _require_comparable_grid(shape_tp1, shape_tp2) -> None:
    """Reject a longitudinal comparison of two masks that don't share a voxel grid.

    Audit A-3. Both timepoints are loaded in the SAME canonical internal order
    (RC-031 for segmentations, the (2,0,1) transpose for instances / A-1), so equal
    shapes mean the same grid and a voxel-wise lesion comparison is valid. When the
    shapes DIFFER the old code transposed TP2 to whatever permutation made the sizes
    line up — but matching dimension SIZES does not imply matching anatomical AXES,
    and when two dims are equal (square in-plane) the permutation is ambiguous and
    was picked arbitrarily. That silently produced a plausible-but-wrong longitudinal
    result (new/resolved/enlarged lesion counts) — a Class C hazard.

    A real spatial mismatch between two independent acquisitions needs resampling /
    registration, not an axis permutation. We fail loud instead of guessing.
    """
    if tuple(shape_tp1) == tuple(shape_tp2):
        return
    same_dims = sorted(shape_tp1) == sorted(shape_tp2)
    if same_dims:
        detail = (
            f"Timepoint masks share the same voxel dimensions but in a different "
            f"axis order (TP1={tuple(shape_tp1)}, TP2={tuple(shape_tp2)}). Both are "
            f"loaded in the canonical orientation, so this indicates genuinely "
            f"different acquisitions; a voxel-wise longitudinal comparison requires "
            f"spatial registration/resampling, which is not applied here. Comparison "
            f"refused to avoid a silently mis-aligned result."
        )
    else:
        detail = (
            f"Timepoint masks are on different voxel grids "
            f"(TP1={tuple(shape_tp1)}, TP2={tuple(shape_tp2)}); they must be "
            f"registered/resampled to a common grid before comparison."
        )
    raise HTTPException(status_code=400, detail=detail)


@router.post("/compare")
async def compare_masks(
    request: Request,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    storage_service: IStorageService = Depends(get_storage_service),
    current_user: User = Depends(get_current_active_user),
):
    """
    Compare 2+ segmentation/expert masks.

    Request body:
    {
      "masks": [
        {"type": "segmentation", "id": "<segmentation_id>", "label": "My Seg"},
        {"type": "instance", "id": "<instance_id>", "label": "Expert 1"}
      ]
    }

    For type "segmentation": loads from segmentation cache/storage.
    For type "instance": loads NIfTI from GCS and converts to binary mask.

    Returns pairwise comparison metrics (Dice, Hausdorff, volume diff).
    """
    try:
        body = await request.json()
        mask_specs = body.get("masks", [])

        if len(mask_specs) < 2:
            raise HTTPException(status_code=400, detail="At least 2 masks required")
        await authorize_mask_specs(mask_specs, current_user)   # CAPA-007 RC-029

        # Load all masks
        loaded_masks = []
        # RC-024: compare_two_masks REQUIRES real voxel geometry (Hausdorff in mm,
        # volume). This route never resolved it -> compare_two_masks raised
        # VoxelSpacingUnavailableError -> 500 on every call (dead endpoint).
        # Resolve from the first mask that carries geometry: a segmentation's
        # SOURCE IMAGE, or an instance NIfTI's own header.
        resolved_spacing = None
        for spec in mask_specs:
            mask_type = spec.get("type")
            mask_id = spec.get("id")
            label = spec.get("label", mask_id)

            if mask_type == "segmentation":
                # Load from segmentation cache (marker-aware, correctly oriented).
                entry = segmentation_service.get_current(mask_id)      # RC-151: the stored version
                if entry is None or entry.get("masks_3d") is None:
                    raise HTTPException(status_code=404, detail=f"Segmentation {mask_id} not found")
                mask_3d = entry["masks_3d"]
                loaded_masks.append({"mask": (mask_3d > 0).astype(np.uint8), "label": label})
                if resolved_spacing is None:
                    try:
                        meta = entry.get("metadata")
                        resolved_spacing = await _voxel_spacing_from_source_image(
                            getattr(meta, "file_id", None), storage_service,
                            context=f"segmentation {mask_id}",
                        )
                    except VoxelSpacingUnavailableError:
                        pass

            elif mask_type == "instance":
                # CAPA-007 (RC-027 class): a client-supplied "gcs_path" was used directly as
                # the storage key — any authenticated caller could read any stored object.
                # Only the authorized instance's own object path is used now.
                from app.core.container import get_study_service
                instance = await get_study_service().get_instance(mask_id)
                gcs_path = instance.gcs_object_name
                file_data = await storage_service.download_file(
                    settings.GCS_BUCKET_NAME, gcs_path
                )
                img, data = load_nifti_from_bytes(file_data, normalize=False)
                mask = (data > 0).astype(np.uint8)
                if mask.ndim == 3:
                    mask = np.transpose(mask, (2, 0, 1))  # RC-031: native (a0,a1,k) -> internal (k,a0,a1)
                loaded_masks.append({"mask": mask, "label": label})
                if resolved_spacing is None:
                    # Mask is transposed to internal (k,a0,a1) above, so spacing must be (zk,za0,za1) — NOT
                    # (zk,za1,za0): the a0/a1 swap fed anisotropic in-plane spacing to distance_transform_edt ->
                    # wrong Hausdorff/ASSD on non-square pixels (audit). The ONE rule: lcs.voxel_spacing.
                    resolved_spacing = lcs.voxel_spacing(img)
            else:
                raise HTTPException(status_code=400, detail=f"Unknown mask type: {mask_type}")

        if resolved_spacing is None:
            raise HTTPException(
                status_code=400,
                detail="Voxel spacing unavailable for the provided masks; cannot compute mm-based comparison metrics.",
            )

        # Compute pairwise metrics. RC-154 (REQ-SAFE-075, HAZ-001; PRB-036 F5): a pair on different voxel grids has
        # NO metrics — every figure is null and the reason is given. It used to answer dice 0.0, volumes 0 and
        # diff 0 % next to an "error" field the screen did not read, so the screen showed "Dice 0.000, Δvol 0.0 %"
        # for two masks that were never compared. When no pair can be compared the request is refused (422).
        comparisons = []
        for i in range(len(loaded_masks)):
            for j in range(i + 1, len(loaded_masks)):
                shape_a, shape_b = loaded_masks[i]["mask"].shape, loaded_masks[j]["mask"].shape
                if shape_a != shape_b:
                    logger.warning("Masks on different grids: pair not compared", extra={
                        "shape_a": str(shape_a), "shape_b": str(shape_b)})
                    comparisons.append({
                        "label_a": loaded_masks[i]["label"],
                        "label_b": loaded_masks[j]["label"],
                        "comparable": False,
                        "not_comparable_reason": (
                            f"The two masks are on different voxel grids ({tuple(shape_a)} and {tuple(shape_b)}): "
                            "they were not compared, so no overlap, distance or volume figure exists for this pair."),
                        "dice": None,
                        "hausdorff_mm": None,
                        "volume": None,
                        "per_slice_dice": [],
                    })
                    continue
                result = compare_two_masks(
                    loaded_masks[i]["mask"],
                    loaded_masks[j]["mask"],
                    loaded_masks[i]["label"],
                    loaded_masks[j]["label"],
                    voxel_spacing=resolved_spacing,
                )
                result["comparable"] = True
                comparisons.append(result)

        if comparisons and not any(c.get("comparable") for c in comparisons):
            raise HTTPException(status_code=422, detail=" ".join(
                c["not_comparable_reason"] for c in comparisons[:1]) + " Choose masks of the same image.")

        return {"comparisons": comparisons, "mask_count": len(loaded_masks)}

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error comparing masks", extra={"error": str(e)})
        raise HTTPException(status_code=500, detail=f"Comparison failed: {str(e)}")


@router.post("/agreement-map")
async def get_agreement_map(
    request: Request,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    storage_service: IStorageService = Depends(get_storage_service),
    current_user: User = Depends(get_current_active_user),
):
    """
    Compute voxel-wise agreement map across N masks.

    Returns binary data: [depth:4][height:4][width:4][mask_count:4][agreement_data:D*H*W bytes]
    Each voxel value = number of masks that agree (0 to N).
    """
    try:
        body = await request.json()
        mask_specs = body.get("masks", [])

        if len(mask_specs) < 2:
            raise HTTPException(status_code=400, detail="At least 2 masks required")
        await authorize_mask_specs(mask_specs, current_user)   # CAPA-007 RC-029

        loaded_masks = []
        for spec in mask_specs:
            mask_type = spec.get("type")
            mask_id = spec.get("id")

            if mask_type == "segmentation":
                mask_3d = segmentation_service.get_current_mask(mask_id)      # RC-151: the stored version
                if mask_3d is None:
                    raise HTTPException(status_code=404, detail=f"Segmentation {mask_id} not found")
                loaded_masks.append((mask_3d > 0).astype(np.uint8))

            elif mask_type == "instance":
                # Lazy study-service resolution — see compare_masks (avoids a
                # Firestore/ADC dependency for segmentation-only requests).
                from app.core.container import get_study_service
                instance = await get_study_service().get_instance(mask_id)
                file_data = await storage_service.download_file(
                    settings.GCS_BUCKET_NAME, instance.gcs_object_name
                )
                _, data = load_nifti_from_bytes(file_data, normalize=False)
                mask = (data > 0).astype(np.uint8)
                if mask.ndim == 3:
                    mask = np.transpose(mask, (2, 0, 1))  # RC-031: native (a0,a1,k) -> internal (k,a0,a1)
                loaded_masks.append(mask)

        agreement = compute_agreement_map(loaded_masks)
        depth, height, width = agreement.shape

        header = struct.pack('<IIII', depth, height, width, len(loaded_masks))
        binary_data = header + agreement.tobytes()

        return Response(
            content=binary_data,
            media_type="application/octet-stream",
            headers={
                "Content-Length": str(len(binary_data)),
                "X-Mask-Count": str(len(loaded_masks)),
            }
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error computing agreement map", extra={"error": str(e)})
        raise HTTPException(status_code=500, detail=f"Agreement map failed: {str(e)}")


# =============================================================================
# Lesion Analysis Endpoints
# =============================================================================

@router.get("/{segmentation_id}/lesion-analysis")
async def get_lesion_analysis(
    segmentation_id: str,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    storage_service: IStorageService = Depends(get_storage_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-007 RC-029: object-level authorization (404 if not the caller's patient).
    _authorized=Depends(require_segmentation_access),
):
    """
    Analyze lesions in a segmentation using connected components.

    Returns per-lesion statistics (volume, centroid, bounding box),
    region summary, total burden, and size distribution.
    """
    try:
        # Load segmentation (RC-151: reloaded when another instance stored a newer mask)
        seg_data = segmentation_service.get_current(segmentation_id)
        if seg_data is None:
            raise HTTPException(status_code=404, detail=f"Segmentation {segmentation_id} not found")
        masks_3d = seg_data["masks_3d"]
        metadata = seg_data["metadata"]

        # Stale check — return cached result if mask hasn't changed
        cached = metadata.analysis_data or {}
        mask_mod = metadata.modified_at.isoformat()
        # PRB-003 (review of PR #68, finding 3): the regions of the lesions are candidates until a radiologist
        # confirmed the classified segmentation — every response says which.
        state = dis_gate.review_state(metadata, masks_3d)
        region_status = dis_gate.region_status(state)
        # PRB-045 (RC-151): a table made of THIS mask. The time alone is not enough: the result of the criteria, stored
        # after a region was corrected by hand, gave the table from before the correction the time of the new mask.
        if (cached.get("analysis_mask_modified_at") == mask_mod and "lesion_analysis" in cached
                and cached.get("analysis_mask_sha256") == state["current_mask_sha256"]):
            logger.info("Returning cached lesion analysis for %s", segmentation_id)
            result = dict(cached["lesion_analysis"])
            result["segmentation_id"] = segmentation_id
            result["region_status"] = region_status
            return result

        # Build label map from metadata
        label_map = {}
        for lbl in metadata.labels:
            if hasattr(lbl, 'id') and hasattr(lbl, 'name'):
                label_map[lbl.id] = lbl.name
            elif isinstance(lbl, dict):
                label_map[lbl.get("id", 0)] = lbl.get("name", f"Label {lbl.get('id', 0)}")

        # Use MAGNIMS defaults if no custom labels
        if not label_map or all(lid == 0 for lid in label_map):
            label_map = MAGNIMS_REGIONS

        # RC-024 (CAPA-001 CA-5): voxel spacing is REQUIRED. This previously
        # defaulted to (1.0, 1.0, 1.0) whenever metadata was absent — and to
        # 1.0 slice thickness via `st or 1.0` even when pixel spacing WAS
        # present. Lesion volumes are voxel_count x product(spacing), so a 3 mm
        # study reported volumes understated 3x, with full apparent precision,
        # feeding the MAGNIMS lesion-size thresholds that determine DIS.
        # RC-024 fix: spacing comes from the SOURCE IMAGE, not the segmentation
        # metadata (which never carries it — see _voxel_spacing_from_source_image).
        voxel_spacing = await _voxel_spacing_from_source_image(
            metadata.file_id, storage_service, context=f"segmentation {segmentation_id}"
        )

        result = analyze_lesions(masks_3d, voxel_spacing, label_map)
        result["segmentation_id"] = segmentation_id

        # Persist analysis result in metadata (the region status is computed per response, never stored). RC-170
        # (PRB-042): beside what the copy holds NOW. The entries as they were before the image was read (`cached`) lack a
        # reading recorded during that wait: put back, they made it look withdrawn, and the next save erased it.
        if segmentation_service.still_holds(segmentation_id, seg_data):
            metadata.analysis_data = {
                **(metadata.analysis_data or {}),
                "lesion_analysis": result,
                "analysis_mask_modified_at": mask_mod,
                "analysis_mask_sha256": state["current_mask_sha256"],
            }
            # RC-151 (PRB-036 F2): the analysis is stored in the metadata only — the mask object is never uploaded
            # again (that advanced its version and refused the clinician's next save with 409).
            segmentation_service.persist_analysis(
                segmentation_id, ("lesion_analysis", "analysis_mask_modified_at", "analysis_mask_sha256"))
        result = {**result, "region_status": region_status}

        logger.info("Lesion analysis completed and cached", extra={
            "segmentation_id": segmentation_id,
            "lesion_count": result["total_count"],
            "total_burden_ml": result["total_burden_ml"],
        })

        return result

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error analyzing lesions", extra={
            "segmentation_id": segmentation_id,
            "error": str(e),
        })
        raise HTTPException(status_code=500, detail=f"Lesion analysis failed: {str(e)}")


def _label_map(labels) -> dict:
    """Label id -> name of a segmentation's label scheme (MAGNIMS names when none is defined)."""
    label_map = {}
    for lbl in labels or []:
        if hasattr(lbl, 'id') and hasattr(lbl, 'name'):
            label_map[lbl.id] = lbl.name
        elif isinstance(lbl, dict):
            label_map[lbl.get("id", 0)] = lbl.get("name", f"Label {lbl.get('id', 0)}")
    if not label_map or all(lid == 0 for lid in label_map):
        label_map = MAGNIMS_REGIONS
    return label_map


async def lesion_table(segmentation_id, segmentation_service, storage_service) -> dict:
    """The lesion measurements of a STORED segmentation, computed on the server and storing nothing.

    PRB-003 (second review of PR #68, N7): the AI report never takes a lesion table from the client — it is derived
    here for the report's own segmentation, so a table of another segmentation (with or without its
    `segmentation_id`) can never be put next to this segmentation's DIS state. Compute-only (RC-033)."""
    seg_data = segmentation_service.get_current(segmentation_id)       # RC-151: the stored version
    if seg_data is None:
        raise HTTPException(status_code=404, detail=f"Segmentation {segmentation_id} not found")
    masks_3d = np.array(seg_data["masks_3d"], dtype=np.uint8, copy=True)   # a copy of the stored mask
    metadata = seg_data["metadata"]
    label_map = _label_map(list(metadata.labels or []))
    voxel_spacing = await _voxel_spacing_from_source_image(
        metadata.file_id, storage_service, context=f"segmentation {segmentation_id}"
    )
    result = analyze_lesions(masks_3d, voxel_spacing, label_map)
    result["segmentation_id"] = segmentation_id
    return result


def completed_years(birth, on) -> int:
    """Age in completed years on a date (a birthday not yet reached that year is not counted)."""
    return on.year - birth.year - ((on.month, on.day) < (birth.month, birth.day))


async def patient_age_for_dis(file_id) -> tuple:
    """REQ-SAFE-064 / RC-138: (age in completed years, basis) of the segmented image's patient, for the 2024 McDonald
    additional-evidence block — on the study date when the study and its date can be read, otherwise today.

    The patient and the study come from the image's own storage path (`patients/{id}/studies/{id}/...`; the route
    has already authorized this segmentation's patient). Anything that cannot be read gives (None, "unknown"): the
    block then says it could not be checked, never "does not apply". Nothing is written; no identifier is logged."""
    from datetime import date as _date
    from uuid import UUID
    from app.security.storage_access import extract_patient_id_from_path

    patient_id = extract_patient_id_from_path(str(file_id)) if file_id else None
    if patient_id is None:
        return None, "unknown"
    try:
        from app.core.container import get_patient_service
        patient = await get_patient_service().get_patient(UUID(patient_id))
        birth = getattr(patient, "birth_date", None)
    except Exception as e:  # noqa: BLE001 — an unreadable record is "unknown", never a failure of the DIS route
        logger.warning("RC-138: patient birth date not readable for the DIS block (%s)", type(e).__name__)
        return None, "unknown"
    if isinstance(birth, datetime):
        birth = birth.date()
    if not isinstance(birth, _date):
        return None, "unknown"

    reference, basis = None, "today"
    parts = str(file_id).split("/")
    if len(parts) >= 4 and parts[2] == "studies":
        try:
            from app.core.container import get_study_service
            study = await get_study_service().get_study(UUID(parts[3]))
            study_patient = getattr(study, "patient_id", None)
            if study_patient is None or str(study_patient) == patient_id:   # never another patient's study
                study_date = getattr(study, "study_date", None)
                if isinstance(study_date, datetime):
                    reference = study_date.date()
                elif isinstance(study_date, _date):
                    reference = study_date
        except Exception as e:  # noqa: BLE001 — no study date: today's date, and the block says so
            logger.warning("RC-138: study date not readable for the DIS block (%s)", type(e).__name__)
    if reference is not None:
        basis = "study_date"
    else:
        reference = _date.today()
    age = completed_years(birth, reference)
    if age < 0:                              # a birth date after the reference date: not a usable age
        return None, "unknown"
    return age, basis


def _with_additional_evidence(result: dict, external_evidence: dict, age_years, age_basis: str) -> dict:
    """REQ-SAFE-064 / RC-138: the additional-evidence block of THIS request (the age of today's read and the evidence
    the clinician entered now) — also on a cached result, which never carries another request's age or entries."""
    from app.services.lesion_analysis_service import additional_evidence_2024
    result["additional_evidence_2024"] = additional_evidence_2024(
        age_years, external_evidence.get("vascular_risk_or_migraine"),
        spinal_cord_involved=external_evidence.get("spinal_cord_involved"),
        csf_specific=external_evidence.get("csf_specific"), age_basis=age_basis)
    return result


async def assess_dis(segmentation_id, segmentation_service, storage_service,
                     external_evidence: Optional[dict] = None, *, store: bool = True) -> dict:
    """The DIS assessment of a stored segmentation — evaluated only on classified, confirmed regions.

    PRB-003 (RC-070, REQ-SAFE-038; HAZ-008): DIS is computed only when the mask's labels are MAGNIMS regions
    assigned by the region classification to these lesions, an AI draft has its own review, and a
    radiologist's DIS confirmation is bound to the SHA-256 of the current mask and label scheme (see
    `dis_review_gate`). Otherwise the explicit "not evaluated" state is returned: nothing is computed,
    nothing is cached and no stored conclusion is served. PRB-040 (RC-169): the rule reads only the lesions the
    radiologist judged typical of multiple sclerosis in that confirmation; every other confirmed lesion is counted
    apart (`confirmed_lesion_count`), and a stored result of another judgement is computed again, never served.
    Shared by the DIS route and the AI report route;
    `store=False` keeps a caller compute-only (the report route stores nothing). The gate and the computation
    run on one snapshot of the mask and labels, so a save during the spacing download cannot mix two masks,
    and a result is cached only if the stored mask is still the snapshot (review of PR #68, finding 8).
    """
    seg_data = segmentation_service.get_current(segmentation_id)       # RC-151: the stored version
    if seg_data is None:
        raise HTTPException(status_code=404, detail=f"Segmentation {segmentation_id} not found")
    masks_3d = np.array(seg_data["masks_3d"], dtype=np.uint8, copy=True)   # snapshot
    metadata = seg_data["metadata"]
    labels = list(metadata.labels or [])

    state = dis_gate.review_state(metadata, masks_3d)
    if not state["confirmed"]:
        logger.info("DIS not evaluated", extra={
            "segmentation_id": segmentation_id, "reason": state["reason"], "source": state["source"],
        })
        return dis_gate.not_evaluated(segmentation_id, state)

    external_evidence = dict(external_evidence or {})
    # Only the brain-only assessment (no external evidence) is cached — a
    # parameterized result must not overwrite or be served from that cache.
    any_external = any(v is not None for v in external_evidence.values())
    # REQ-SAFE-064 / RC-138: the patient's age for the 2024 additional-evidence block (it changes no DIS result, so
    # it does not make the result uncacheable; the block is rebuilt for every request, also on a cached result)
    age_years, age_basis = await patient_age_for_dis(getattr(metadata, "file_id", None))

    # Stale check — return the cached result if the mask hasn't changed and it was evaluated (a block
    # stored before PRB-003, or a "not evaluated" one, is never served as a result).
    cached = metadata.analysis_data or {}
    if (not any_external
            and dis_gate.is_evaluated(cached.get("dis_assessment"))
            # RC-133 (review of the papers-in-app change, finding 2): a result stored before the 3-mm size rule is
            # recomputed, never served — it may count components under 3 mm
            and has_current_size_rule(cached.get("dis_assessment"))
            # PRB-040 (RC-169): nor a result of another judgement of the same mask, or of none (every lesion counted)
            and dis_gate.same_judgement(cached.get("dis_assessment"), state)
            and (cached["dis_assessment"].get("segmentation_review") or {}).get("current_mask_sha256")
            == state["current_mask_sha256"]
            # PRB-045: and of these labels; by its own record, never by the time of the lesion table
            and (cached["dis_assessment"].get("segmentation_review") or {}).get("current_labels_sha256")
            == state["current_labels_sha256"]):
        logger.info("Returning cached DIS assessment for %s", segmentation_id)
        result = dict(cached["dis_assessment"])
        result["segmentation_id"] = segmentation_id
        _with_additional_evidence(result, external_evidence, age_years, age_basis)   # RC-138
        return dis_gate.evaluated(result, state)

    # Build label map (from the snapshot of the labels the gate checked)
    label_map = {}
    for lbl in labels:
        if hasattr(lbl, 'id') and hasattr(lbl, 'name'):
            label_map[lbl.id] = lbl.name
        elif isinstance(lbl, dict):
            label_map[lbl.get("id", 0)] = lbl.get("name", f"Label {lbl.get('id', 0)}")

    if not label_map or all(lid == 0 for lid in label_map):
        label_map = MAGNIMS_REGIONS

    # RC-024 (CAPA-001 CA-5): voxel spacing is REQUIRED, from the SOURCE IMAGE, not the
    # segmentation metadata (which never carries it — see _voxel_spacing_from_source_image).
    voxel_spacing = await _voxel_spacing_from_source_image(
        metadata.file_id, storage_service, context=f"segmentation {segmentation_id}"
    )

    # PRB-040 (RC-169): the rule counts the lesions judged typical only; the whole mask gives what is not counted.
    result = compute_dis_criteria(
        dis_gate.only_typical_lesions(masks_3d, state["typical_lesions"]), label_map, voxel_spacing,
        **external_evidence, age_years=age_years
    )
    result = dis_gate.with_confirmed_counts(result, compute_dis_criteria(masks_3d, label_map, voxel_spacing))
    result["additional_evidence_2024"]["age_basis"] = age_basis     # RC-138: on which date the age was taken
    result["segmentation_id"] = segmentation_id
    result = dis_gate.evaluated(result, state)

    # Only persist the brain-only (unparameterized) assessment to the cache;
    # a result that folds in external evidence must not become the cached one.
    now_entry = segmentation_service.get_loaded(segmentation_id)
    still_stored = now_entry is seg_data and dis_gate.SegmentationService.mask_sha256(
        now_entry["masks_3d"]) == state["current_mask_sha256"]
    if store and not any_external and still_stored:
        metadata.analysis_data = {
            **(metadata.analysis_data or {}),      # RC-170: what the copy holds now, as in the lesion analysis
            "dis_assessment": result,
        }
        # RC-151 (PRB-036 F2): metadata only, never the mask object again. PRB-045: and never the time or the digest of the
        # mask of the lesion table, which this result did not make.
        segmentation_service.persist_analysis(segmentation_id, ("dis_assessment",))

    logger.info("DIS assessment completed", extra={
        "segmentation_id": segmentation_id,
        "dis_met_brain": result.get("dis_met_brain", False),
        "brain_regions_with_lesions": result.get("brain_regions_with_lesions", 0),
        "total_topographies_involved": result.get("total_topographies_involved", 0),
        "dit_waiver_supported": result.get("dit_waiver_supported", False),
        "external_evidence": any_external,
        "confirmed_by": state["reviewed_by"],
    })
    return result


@router.get("/{segmentation_id}/dis-assessment")
async def get_dis_assessment(
    segmentation_id: str,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    storage_service: IStorageService = Depends(get_storage_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-007 RC-029: object-level authorization (404 if not the caller's patient).
    _authorized=Depends(require_segmentation_access),
    # 2024 McDonald external evidence the brain MRI cannot supply. None = not
    # assessed (default; identical to prior behavior and cacheable).
    spinal_cord_involved: Optional[bool] = None,
    optic_nerve_involved: Optional[bool] = None,
    cvs_positive: Optional[bool] = None,
    prl_present: Optional[bool] = None,
    csf_specific: Optional[bool] = None,
    # REQ-SAFE-064 / RC-138: vascular comorbidities, vascular risk factors or migraine, entered by the clinician
    # (None = not entered). Only the 2024 additional-evidence block reads it; no DIS result depends on it.
    vascular_risk_or_migraine: Optional[bool] = None,
):
    """
    Evaluate McDonald 2024 DIS (Dissemination in Space) criteria.

    McDonald 2024 (Montalban et al., 2025): DIS requires ≥2 of 5 regions
    (PV, JC, IT, spinal cord, optic nerve). Brain MRI supplies 3 of 5; the spinal
    cord / optic nerve and the supportive specificity markers (central vein sign,
    paramagnetic rim lesion, CSF-specific finding) are optional external evidence.
    Decision support only — never a diagnosis (CMSC guidance).

    PRB-003 (RC-070): evaluated only on a segmentation a radiologist confirmed for its current mask;
    otherwise 200 with `evaluation_status = "not_evaluated"` and no met / not met (see `assess_dis`).
    """
    try:
        external_evidence = {
            "spinal_cord_involved": spinal_cord_involved,
            "optic_nerve_involved": optic_nerve_involved,
            "cvs_positive": cvs_positive,
            "prl_present": prl_present,
            "csf_specific": csf_specific,
            "vascular_risk_or_migraine": vascular_risk_or_migraine,
        }
        # Second review of PR #68, N5: who confirmed is shown to radiologists and administrators only.
        return dis_gate.dis_for_viewer(
            await assess_dis(segmentation_id, segmentation_service, storage_service, external_evidence),
            current_user)

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Error computing DIS assessment", extra={
            "segmentation_id": segmentation_id,
            "error": str(e),
        })
        raise HTTPException(status_code=500, detail=f"DIS assessment failed: {str(e)}")


# =============================================================================
# Longitudinal Tracking Endpoints
# =============================================================================

@router.post("/longitudinal/compare")
async def compare_longitudinal(
    request: Request,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    storage_service: IStorageService = Depends(get_storage_service),
    current_user: User = Depends(get_current_active_user),
):
    """
    Compare lesion masks from two timepoints.

    Request body:
    {
      "tp1": {"type": "segmentation"|"instance", "id": "<id>"},
      "tp2": {"type": "segmentation"|"instance", "id": "<id>"}
    }

    Returns lesion-by-lesion changes (new, resolved, enlarged, shrunk, stable),
    total burden delta, and summary counts.
    """
    outcome = qg.OutcomeRecord()                     # K6 (fourteenth review): one outcome record on every path
    try:
        body = await request.json()
        tp1_spec = body.get("tp1")
        tp2_spec = body.get("tp2")

        if not tp1_spec or not tp2_spec:
            raise HTTPException(status_code=400, detail="Both tp1 and tp2 are required")
        await authorize_mask_specs([tp1_spec, tp2_spec], current_user)   # CAPA-007 RC-029
        gate, metas, acq_memo, gate_visit_check, pair = await _gate_setup(
            [tp1_spec, tp2_spec], body, segmentation_service, storage_service, current_user, request)
        if gate is not None and gate.get("ai_output_allowed") is not True:
            return {**qg.abstained_comparison(gate), "pair": pair}
        outcome = qg.OutcomeRecord(gate, pair=pair, user=current_user, request=request)

        async def load_mask(spec):
            """Return (mask, voxel_spacing, source_intensity, nib_img, source_file_id) —
            spacing resolved from the SOURCE IMAGE (never the segmentation metadata,
            RC-024), None if unavailable. source_intensity is the FLAIR/MRI volume in
            internal order for optional longitudinal registration, or None (registration
            disabled). source_file_id locates the acquisition record (RC-062)."""
            mask_type = spec.get("type")
            mask_id = spec.get("id")

            if mask_type == "segmentation":
                _m = segmentation_service.get_current_mask(mask_id)      # RC-151: the stored version
                if _m is None:
                    raise HTTPException(status_code=404, detail=f"Segmentation {mask_id} not found")
                spacing = None
                intensity = None
                nib_img = None
                file_id = None
                try:
                    meta = metas[mask_id] if mask_id in metas else await segmentation_service.get_metadata(mask_id)
                    file_id = getattr(meta, "file_id", None)
                    # One download resolves the spacing, the registration intensities,
                    # AND the nib image (for MSMask atlas region mapping); all best-effort.
                    intensity, spacing, nib_img = await _load_source_intensity(
                        file_id, storage_service, f"longitudinal/{mask_id}"
                    )
                except Exception:  # noqa: BLE001 — spacing is best-effort; a metadata/cache
                    spacing, intensity, nib_img = None, None, None  # must not 500 (finding D5)
                return _m, spacing, intensity, nib_img, file_id

            elif mask_type == "instance":
                # Lazy study-service resolution — see compare_masks (avoids a
                # Firestore/ADC dependency for segmentation-only requests).
                from app.core.container import get_study_service
                instance = await get_study_service().get_instance(mask_id)
                file_data = await storage_service.download_file(
                    settings.GCS_BUCKET_NAME, instance.gcs_object_name
                )
                img, data = load_nifti_from_bytes(file_data, normalize=False)
                mask = (data > 0).astype(np.uint8)
                if mask.ndim == 3:
                    mask = np.transpose(mask, (2, 0, 1))  # RC-031: native (a0,a1,k) -> internal (k,a0,a1)
                spacing = lcs.voxel_spacing(img)     # native (za0, za1, zk) -> internal (k, a0, a1); best-effort
                # Instance-type input IS a binary mask image (data>0), not an
                # intensity MRI, so it carries no FLAIR to register — disable
                # registration for this timepoint (index-aligned fallback). It has no
                # source image either, so its acquisition cannot be established (RC-062).
                return mask, spacing, None, None, None
            else:
                raise HTTPException(status_code=400, detail=f"Unknown mask type: {mask_type}")

        mask_tp1, spacing_tp1, intensity_tp1, img_tp1, source_tp1 = await load_mask(tp1_spec)
        mask_tp2, _spacing_tp2, intensity_tp2, _img_tp2, source_tp2 = await load_mask(tp2_spec)

        logger.info("Longitudinal masks loaded", extra={
            "tp1_shape": str(mask_tp1.shape),
            "tp2_shape": str(mask_tp2.shape),
            "tp1_nonzero": int(np.count_nonzero(mask_tp1)),
            "tp2_nonzero": int(np.count_nonzero(mask_tp2)),
        })

        # Both masks are loaded in the SAME canonical internal order, so a valid
        # voxel-wise comparison requires identical grids. A size-matching axis
        # permutation (the old behavior) silently mis-aligned square/permuted
        # volumes — audit A-3. Fail loud on any grid mismatch instead.
        _require_comparable_grid(mask_tp1.shape, mask_tp2.shape)
        visit_check = gate_visit_check or await _visit_check(tp1_spec, tp2_spec, source_tp1, source_tp2)   # review of PR #63; O3

        # Binarize masks (labels > 0 → 1) for comparison
        mask_tp1_bin = (mask_tp1 > 0).astype(np.uint8)
        mask_tp2_bin = (mask_tp2 > 0).astype(np.uint8)

        # Spacing from TP1 (the common grid). compare_timepoints REQUIRES voxel_spacing —
        # omitting it raised TypeError → 500 for every request (the endpoint was dead).
        # Counts are voxel-overlap based, so a (1,1,1) fallback keeps the mL burden the only
        # clearly-approximate output. NOTE (adversarial finding D3): the 3 mm³ lesion noise
        # floor IS spacing-dependent (voxels × prod(spacing)); with the fallback, near-floor
        # components real geometry would drop may survive → a few extra CANDIDATES. That is
        # bounded by the candidate framing below + surfaced via `spacing_resolved`; it never
        # feeds a finding. Prefer resolving true spacing; the fallback only prevents a 500.
        spacing = spacing_tp1 if spacing_tp1 is not None else (1.0, 1.0, 1.0)

        # KEYSTONE HARMONIZATION: when BOTH source FLAIR intensities are available and
        # match their mask grids, rigidly co-register TP2→TP1 (fail-closed) and compute
        # the change candidates on the ALIGNED masks — removing the misregistration
        # false positives that an index-aligned IoU manufactures from head-position/tilt
        # differences (the exact hazard the candidate firewall warns about). SIENA/
        # icobrain/Pixyl all co-register before longitudinal comparison. registration
        # remains ADVISORY: registration_verified stays False and, if registration fails
        # closed (degenerate mask, non-convergence, any ITK error) it transparently falls
        # back to the index-aligned comparison. Registration is only attempted within the
        # SAME voxel grid (the A-3 guard above); it corrects pose, not grid mismatch.
        can_register = (
            intensity_tp1 is not None and intensity_tp2 is not None
            and intensity_tp1.shape == mask_tp1_bin.shape
            and intensity_tp2.shape == mask_tp2_bin.shape
        )

        # MAGNIMS region stratification (feature D): build a PV/JC/IT/DWM zone map on
        # TP1's grid from the MSMask atlas (LST-AI/Wiltgen 2024, CPU-only). GATED:
        # - only when the input is plausibly MNI-normalized (the atlas is MNI152; on
        #   native/oblique data it would mint confidently-WRONG regions — Finding F1);
        # - only on the REGISTERED path — applying a TP1 zone map to UN-registered TP2
        #   lesions mis-assigns by the head-motion offset (Finding F2).
        # Fail-soft: any failure → no region breakdown (never blocks / mis-assigns).
        zone_mask = None
        region_atlas_note = None
        if img_tp1 is not None and can_register:
            if _looks_mni(img_tp1.affine, img_tp1.shape):
                try:
                    from app.services.ms_region_classifier import generate_zone_map_atlas
                    zres = generate_zone_map_atlas(img_tp1, spacing)
                    zm_native = np.asarray(zres.get("zone_mask"))
                    if zm_native.ndim == 3:
                        zm_internal = np.transpose(zm_native, (2, 0, 1))  # native->internal
                        if zm_internal.shape == mask_tp1_bin.shape:
                            zone_mask = zm_internal.astype(np.uint8)
                            region_atlas_note = (
                                "MAGNIMS regions from the MSMask MNI152 atlas (adapted from LST-AI) — "
                                "CANDIDATE, atlas-based; assumes MNI-space input and is not "
                                "lesion-scale certified. Radiologist adjudication required."
                            )
                except Exception as e:  # noqa: BLE001 — advisory; never block the comparison
                    logger.warning(f"[longitudinal] zone-map region stratification skipped: {e}")
            else:
                logger.info("[longitudinal] region stratification skipped: TP1 not MNI-normalized")

        if can_register:
            from app.services.registration_service import registered_change_candidates
            result = registered_change_candidates(
                intensity_tp1, intensity_tp2, mask_tp1_bin, mask_tp2_bin, spacing,
                zone_mask=zone_mask,
            )
        else:
            result = compare_timepoints(mask_tp1_bin, mask_tp2_bin, voxel_spacing=spacing)
            result["registration_applied"] = False
            result["registration_reason"] = (
                "source intensities unavailable for one or both timepoints; "
                "index-aligned comparison"
            )
        if region_atlas_note:
            result["region_atlas_note"] = region_atlas_note

        registration_applied = bool(result.get("registration_applied"))

        # SAFETY FRAMING (adversarial finding): registration here is ADVISORY and NEVER
        # certified. Even co-registered, a residual few-mm misalignment can mint a phantom
        # "new" lesion, and whole-brain overlap Dice cannot certify lesion-scale alignment
        # (REG-VV dossier). So every count remains an UNADJUDICATED CANDIDATE, not a
        # finding, and must not drive dissemination-in-time / diagnosis until a reader
        # adjudicates it. registration_verified is hard-False regardless.
        result["registration_verified"] = False
        result["adjudication_required"] = True
        result["spacing_resolved"] = spacing_tp1 is not None
        result["alignment"] = (
            "rigidly co-registered (TP2→TP1), NOT verified at lesion scale"
            if registration_applied
            else "equal array shape; NOT spatially co-registered (index-aligned)"
        )

        # CAPA-013 (HAZ-007). RC-062: abstain when the acquisition of the two visits differs or
        # cannot be established. RC-060: unconfirmed candidates only — the legacy activity/DIT
        # flags are removed and reader decisions apply only to the masks they were given for.
        # RC-061: the measured false-candidate rate from the versioned asset.
        acquisition_check = lcs.compare_acquisitions(
            _memo_acquisition(source_tp1, acq_memo), _memo_acquisition(source_tp2, acq_memo),   # E2: read once
            spacing_tp1, _spacing_tp2,
        )
        both_saved = tp1_spec.get("type") == "segmentation" and tp2_spec.get("type") == "segmentation"
        binding = lcs.mask_binding(mask_tp1, mask_tp2) if both_saved else None
        stored_review, review_read_failed = None, False
        if both_saved:
            try:
                stored_review = _stored_review(segmentation_service, tp1_spec.get("id"), tp2_spec.get("id"))
            except Exception as e:  # noqa: BLE001 — reported in the response, never silently "unreviewed"
                logger.error("Stored longitudinal decisions could not be read", extra={"error": str(e)})
                review_read_failed = True
        status_counts = result.get("status_counts") or {}
        # G24 / G25: RC-062 exactly as on the base branch, then the gate, which only adds (one function)
        result = qg.present_gated_comparison(
            result, acquisition_check=acquisition_check,
            evidence=lcs.load_false_candidate_evidence(),
            binding=binding, stored_review=stored_review,
            visit_check=visit_check, review_read_failed=review_read_failed, gate=gate,
        )
        if gate is not None:
            result["pair"] = pair                     # K2: the pair the signed decision is bound to
        # G31 (eighth review): what the user finally received — released only when the comparison is shown
        outcome.record(released=result.get("abstained") is not True, withheld_by="rc062",
                       study_key=qg.study_of(source_tp2) or "")

        logger.info("Longitudinal comparison completed (unconfirmed candidates, registration unverified)", extra={
            "new": status_counts.get("new"),
            "resolved": status_counts.get("resolved"),
            "enlarged": status_counts.get("enlarged"),
            "spacing_resolved": result["spacing_resolved"],
            "registration_applied": registration_applied,
            "acquisition_check": acquisition_check["status"],
        })

        return result

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Longitudinal comparison failed", extra={"error": str(e)})
        raise HTTPException(status_code=500, detail=f"Longitudinal comparison failed: {str(e)}")
    finally:
        outcome.close(sys.exc_info()[1])             # K6: withheld with its error code when nothing was recorded


@router.post("/longitudinal/review")
async def review_longitudinal_candidates(
    request: Request,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user),
):
    """Record a radiologist's decision on longitudinal change candidates (CAPA-013, RC-060).

    Body: {"tp1": {"type": "segmentation", "id"}, "tp2": {...},
           "review_binding": {"tp1_mask_sha256", "tp2_mask_sha256"} (from the comparison),
           "decisions": [{"candidate_key": "c_<16 hex>", "decision": "confirmed" | "rejected"}]}

    - every referenced segmentation is authorized first (RC-029; 404 otherwise);
    - only a radiologist may decide (403) — as for the AI-draft review (RC-047);
    - the decision is bound to the masks the reader compared: the binding must equal the SHA-256
      of both stored masks now (409 otherwise); decisions recorded for other masks are discarded;
    - stored on the follow-up segmentation with the authenticated reader and the time; a
      candidate key that matches no candidate of the comparison counts for nothing.
    Writes a record: deliberately NOT on the AI assistant's compute-only list (RC-033).
    """
    from app.security.models import UserRole

    body = await request.json()
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="Invalid request body")
    tp1_spec, tp2_spec = body.get("tp1"), body.get("tp2")
    if not isinstance(tp1_spec, dict) or not isinstance(tp2_spec, dict):
        raise HTTPException(status_code=400, detail="Both tp1 and tp2 are required")
    await authorize_mask_specs([tp1_spec, tp2_spec], current_user)   # CAPA-007 RC-029
    if getattr(current_user, "role", None) != UserRole.RADIOLOGIST:
        raise HTTPException(status_code=403,
                            detail="Only a radiologist can confirm or reject a change candidate.")
    if tp1_spec.get("type") != "segmentation" or tp2_spec.get("type") != "segmentation":
        raise HTTPException(status_code=400,
                            detail="Decisions can be recorded only between two saved segmentations.")
    error = lcs.validate_decisions(body.get("decisions"))
    if error:
        raise HTTPException(status_code=400, detail=error)
    binding = lcs.validate_binding(body.get("review_binding"))
    if binding is None:
        raise HTTPException(status_code=409, detail=(
            "No comparison to bind the decision to (no candidates were shown for this pair). "
            "Compare the visits again."))

    tp1_id, tp2_id = tp1_spec.get("id"), tp2_spec.get("id")
    entry_tp1 = segmentation_service.get_current(tp1_id)     # RC-151: the stored versions
    entry_tp2 = segmentation_service.get_current(tp2_id)
    if entry_tp1 is None or entry_tp2 is None:
        raise HTTPException(status_code=404, detail="Segmentation not found")
    current = lcs.mask_binding(entry_tp1["masks_3d"], entry_tp2["masks_3d"])
    if binding != current:
        raise HTTPException(status_code=409, detail=(
            "The segmentations changed since this comparison was shown. Compare the visits again, "
            "review the candidates, then record your decision."))

    metadata = entry_tp2["metadata"]
    try:
        record = _stored_review(segmentation_service, tp1_id, tp2_id, entry_tp2)
    except Exception as e:  # noqa: BLE001 — never overwrite decisions that could not be read
        raise HTTPException(status_code=500, detail=(
            "The decisions already recorded for this pair could not be read; nothing was recorded. "
            "Try again.")) from e
    analysis = dict(metadata.analysis_data or {})
    reviews = dict(analysis.get("longitudinal_reviews") or {})
    record = dict(record or {})
    history = list(record.get("history") or [])      # append-only: every decision ever recorded
    same_masks = (record.get("tp1_mask_sha256") == current["tp1_mask_sha256"]
                  and record.get("tp2_mask_sha256") == current["tp2_mask_sha256"])
    decisions = dict(record.get("decisions") or {}) if same_masks else {}   # other masks never carry over
    now = datetime.utcnow().isoformat() + "Z"
    for d in body["decisions"]:
        entry = {
            "decision": d["decision"],
            "reviewed_by": current_user.username,
            "reviewed_by_id": current_user.id,
            "reviewed_at": now,
        }
        decisions[d["candidate_key"]] = entry
        history.append({"candidate_key": d["candidate_key"], **entry, **current})
    reviews[tp1_id] = {**current, "decisions": decisions, "history": history}
    metadata.analysis_data = {**analysis, "longitudinal_reviews": reviews}
    metadata.modified_at = datetime.utcnow()
    # RC-151 (PRB-036 F2): the decisions are metadata — the mask object is never uploaded again. A decision that was
    # not stored is reported, never answered as recorded.
    if segmentation_service.persist_analysis(tp2_id, ("longitudinal_reviews",), include_modified_at=True) != "firestore":
        segmentation_service.discard_cached(tp2_id)      # the in-memory decisions were not stored: drop them
        raise HTTPException(status_code=503, detail=(
            "Your decisions could not be recorded (the stored segmentation could not be updated, or it changed "
            "meanwhile). Nothing was recorded. Compare the visits again and record them again."))
    if getattr(segmentation_service, "cache", None):
        await segmentation_service.cache.delete(f"seg:metadata:{tp2_id}")
    logger.info("Longitudinal candidate decisions recorded", extra={
        "segmentation_id": tp2_id, "decisions": len(body["decisions"]),
    })
    return {"success": True, "recorded": len(body["decisions"]), "review_binding": current}


@router.post("/longitudinal/sel")
async def detect_slowly_expanding_lesions(
    request: Request,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    storage_service: IStorageService = Depends(get_storage_service),
    current_user: User = Depends(get_current_active_user),
):
    """Detect Slowly-Expanding Lesion (SEL) CANDIDATES between two timepoints.

    SELs (Elliott et al. 2019) are the vanguard 'smoldering disease' biomarker — a
    PRE-EXISTING lesion showing concentric expansion, found via the Jacobian
    determinant of a DEFORMABLE (diffeomorphic-demons) TP2→TP1 registration. This is
    an explicit, heavier on-demand analysis (deformable registration), separate from
    the fast rigid change compare.

    Class C: SINGLE-INTERVAL (2 timepoints) → CANDIDATES only; the published SEL
    definition confirms monotonic expansion over ≥2 intervals (≥3 timepoints). Fail-
    closed (no SELs, never false ones); a reader must adjudicate. Requires
    segmentation-type inputs (SEL needs the source FLAIR intensities).
    """
    outcome = qg.OutcomeRecord()                     # K6 (fourteenth review): one outcome record on every path
    try:
        body = await request.json()
        tp1_spec = body.get("tp1")
        tp2_spec = body.get("tp2")
        if not tp1_spec or not tp2_spec:
            raise HTTPException(status_code=400, detail="Both tp1 and tp2 are required")
        await authorize_mask_specs([tp1_spec, tp2_spec], current_user)   # CAPA-007 RC-029
        if settings.QUALITY_GATE_ENFORCED and any(s.get("type") != "segmentation" for s in (tp1_spec, tp2_spec)):
            _sel_input_type_error()                  # gate on: before the gate (it needs each source image)
        gate, metas, acq_memo, gate_visit_check, pair = await _gate_setup(
            [tp1_spec, tp2_spec], body, segmentation_service, storage_service, current_user, request)
        if gate is not None and gate.get("ai_output_allowed") is not True:
            return qg.abstained_sel(gate, pair=pair)
        outcome = qg.OutcomeRecord(gate, pair=pair, user=current_user, request=request)

        async def _load(spec):
            if spec.get("type") != "segmentation":   # gate off: where the base branch checked it (G26)
                _sel_input_type_error()
            mask = segmentation_service.get_current_mask(spec["id"])      # RC-151: the stored version
            if mask is None:
                raise HTTPException(status_code=404, detail=f"Segmentation {spec['id']} not found")
            meta = metas[spec["id"]] if spec["id"] in metas else await segmentation_service.get_metadata(spec["id"])
            file_id = getattr(meta, "file_id", None)
            intensity, spacing, _img = await _load_source_intensity(
                file_id, storage_service, f"sel/{spec['id']}")
            return (mask > 0).astype(np.uint8), spacing, intensity, file_id

        mask_tp1, spacing_tp1, intensity_tp1, source_tp1 = await _load(tp1_spec)
        mask_tp2, _sp2, intensity_tp2, source_tp2 = await _load(tp2_spec)

        _require_comparable_grid(mask_tp1.shape, mask_tp2.shape)
        # Review of PR #63: the SEL search is withheld exactly when the change candidates are
        # (different or unknown acquisition, unknown visit order; same visit / wrong order refused).
        visit_check = gate_visit_check or await _visit_check(tp1_spec, tp2_spec, source_tp1, source_tp2)   # O3
        acquisition_check = lcs.compare_acquisitions(
            _memo_acquisition(source_tp1, acq_memo), _memo_acquisition(source_tp2, acq_memo),   # E2: read once
            spacing_tp1, _sp2,
        )
        if lcs.rc062_withholds(acquisition_check, visit_check):   # G25: RC-062's one predicate (the gate stopped above)
            outcome.record(released=False, withheld_by="rc062", study_key=qg.study_of(source_tp2) or "")   # G31
            return qg.abstained_sel(gate, pair=pair, reason=lcs._abstention_caveat(acquisition_check, visit_check),
                                    acquisition_check=acquisition_check, visit_check=visit_check,
                                    **({"withheld_by": "rc062"} if gate is not None else {}))
        if intensity_tp1 is None or intensity_tp2 is None:
            raise HTTPException(status_code=422,
                                detail="Source FLAIR intensities unavailable for one or both "
                                       "timepoints; SEL detection needs them.")
        if intensity_tp1.shape != mask_tp1.shape or intensity_tp2.shape != mask_tp2.shape:
            raise HTTPException(status_code=422, detail="Intensity/mask grid mismatch.")

        spacing = spacing_tp1 if spacing_tp1 is not None else (1.0, 1.0, 1.0)

        from app.services.sel_detection_service import detect_sels
        sel = detect_sels(intensity_tp1, intensity_tp2, mask_tp1, mask_tp2, spacing)

        logger.info("SEL detection completed", extra={
            "ok": sel.ok, "n_existing": sel.n_existing, "n_sel": sel.n_sel, "reason": sel.reason,
        })
        outcome.record(released=sel.ok is True, withheld_by="sel", study_key=qg.study_of(source_tp2) or "")   # G31
        return {
            "ok": sel.ok,
            "reason": sel.reason,
            "sels": sel.sels,
            "n_existing": sel.n_existing,
            "n_sel": sel.n_sel,
            "background_expanding_fraction": sel.background_expanding_fraction,
            "voxel_expansion_floor": sel.voxel_expansion_floor,
            **({"quality_gate": gate, "pair": pair} if gate is not None else {}),
            **({"withheld_by": "sel"} if gate is not None and sel.ok is not True else {}),   # G30 extended (ninth review)
            # Class C candidate firewall.
            "registration_verified": False,
            "adjudication_required": True,
            "spacing_resolved": spacing_tp1 is not None,
            "method": "rigid→diffeomorphic-demons Jacobian; expanding-fraction vs "
                      "per-subject noise floor; single-interval (2 timepoints)",
            "caveat": (
                "SEL candidates are UNADJUDICATED and SINGLE-INTERVAL. The validated SEL "
                "definition confirms MONOTONIC expansion across ≥2 intervals (≥3 timepoints); "
                "a 2-timepoint Jacobian is a weaker candidate sensitive to deformable-"
                "registration noise. The false-positive control is APPROXIMATE: the noise "
                "floor is estimated from normal-appearing tissue, which under-represents "
                "lesion-boundary registration noise and is biased downward by global brain "
                "atrophy — it is not a guaranteed false-positive rate. A reader must "
                "adjudicate before any clinical use."
            ),
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("SEL detection failed", extra={"error": str(e)})
        raise HTTPException(status_code=500, detail=f"SEL detection failed: {str(e)}")
    finally:
        outcome.close(sys.exc_info()[1])             # K6: withheld with its error code when nothing was recorded


# =============================================================================
# CVS / PRL Lesion Annotations (clinician readings; McDonald 2024 supportive markers)
# =============================================================================

LESION_MARKER_STATUSES = (None, "positive", "negative", "indeterminate")


@router.post("/{segmentation_id}/lesion-annotations")
async def annotate_lesions(
    segmentation_id: str,
    body: dict,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-007 RC-029: object-level authorization (404 if not the caller's patient).
    _authorized=Depends(require_segmentation_access),
):
    """
    Save a clinician's CVS/PRL readings for individual lesions.

    The central vein sign (CVS) and paramagnetic rim lesions (PRL) are read by a person on
    susceptibility-sensitive MRI. McDonald 2024 (Montalban et al., Lancet Neurology 2025)
    uses them as SUPPORTIVE evidence in specific situations only; this route records the
    readings and counts them, it does not evaluate the criteria.

    CAPA-008:
    - `annotated_by` is the authenticated user, never a value sent by the client;
    - a status other than positive / negative / indeterminate / null is refused (400);
    - the former "40% rule" is withdrawn: it is not part of McDonald 2024.

    PRB-043 (RC-171, REQ-SAFE-088):
    - a reading is stored with the lesion it was made on, not with its number only. The page says which lesions its
      table numbers (`lesion_footprint_sha256`, given by the region classification); 409 when they are not the ones of
      the stored mask, because the same number would then be another lesion;
    - a field that is not sent is not changed, and what is not changed stays signed by whoever read it;
    - a reading whose lesion is no longer in the drawing waits: it is not shown or counted, and the answer says how many
      there are, until a person puts them aside (`put_aside_waiting`), who is recorded with them in the history.

    Body: { lesion_footprint_sha256, annotations: [{ lesion_id, cvs_status, prl_status, notes }], put_aside_waiting }
    """
    try:
        annotations = body.get("annotations", [])
        put_aside = body.get("put_aside_waiting") is True
        if not annotations and not put_aside:
            raise HTTPException(status_code=400, detail="No annotations provided")
        for ann in annotations:
            if not isinstance(ann, dict) or not isinstance(ann.get("lesion_id"), int) \
                    or isinstance(ann.get("lesion_id"), bool):
                raise HTTPException(status_code=400, detail="Each annotation needs an integer lesion_id")
            for field in ("cvs_status", "prl_status"):
                if ann.get(field) not in LESION_MARKER_STATUSES:
                    raise HTTPException(
                        status_code=400,
                        detail=f"{field} must be one of positive, negative, indeterminate or null",
                    )

        seg_data = segmentation_service.get_current(segmentation_id)       # RC-151: the stored version
        if seg_data is None:
            raise HTTPException(status_code=404, detail=f"Segmentation {segmentation_id} not found")
        metadata = seg_data["metadata"]

        # RC-171: the numbers of the page's table are numbers of these lesions, or nothing is stored
        shown = str(body.get("lesion_footprint_sha256") or "").strip().lower()
        if shown != dis_gate.footprint_sha256(seg_data["masks_3d"]):
            raise HTTPException(status_code=409, detail=(
                "The lesions of this table are not the ones of the stored segmentation (it changed after its regions "
                "were classified, or this page is an earlier version). Nothing was saved. Reload the page, classify the "
                "regions again, then enter the reading."))
        present = lesion_readings.lesions(seg_data["masks_3d"])
        if any(not 1 <= ann["lesion_id"] <= len(present) for ann in annotations):
            raise HTTPException(status_code=400, detail="There is no lesion with that number. Nothing was saved.")

        # CAPA-008: the reader is the authenticated user, not a client-supplied label.
        analysis = metadata.analysis_data or {}
        readings, waiting, ended = lesion_readings.record(
            analysis.get("lesion_annotations"), annotations, present, current_user.id, datetime.utcnow().isoformat(),
            put_aside=put_aside)
        cvs_summary = lesion_readings.summarize_cvs(readings)
        prl_summary = lesion_readings.summarize_prl(readings)
        metadata.analysis_data = {
            **analysis,
            "lesion_annotations": [*readings, *waiting],
            "lesion_annotations_history": lesion_readings.capped(
                [*(analysis.get("lesion_annotations_history") or []), *ended]),
            "cvs_summary": cvs_summary,
            "prl_summary": prl_summary,
        }
        # RC-151 (PRB-036 F2): the readings are metadata — the mask object is never uploaded again; a reading that
        # was not stored is reported, never answered as saved. RC-170: nor is another session's reading replaced.
        if segmentation_service.persist_analysis(segmentation_id, (
                "lesion_annotations", "lesion_annotations_history", "cvs_summary", "prl_summary")) != "firestore":
            segmentation_service.discard_cached(segmentation_id)
            raise HTTPException(status_code=503, detail=(
                "The lesion readings could not be saved (the stored segmentation could not be updated, or it "
                "changed meanwhile). Nothing was saved. Reload the segmentation and enter them again."))

        logger.info("Lesion annotations saved", extra={
            "segmentation_id": segmentation_id,
            "annotations_count": len(readings),
            "cvs_positive": cvs_summary["cvs_positive"],
            "prl_positive": prl_summary["prl_positive"],
        })

        return {
            "segmentation_id": segmentation_id,
            "annotations_count": len(readings),
            "lesion_annotations": readings,
            "readings_waiting": len(waiting),
            "cvs_summary": cvs_summary,
            "prl_summary": prl_summary,
        }

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Lesion annotation failed", extra={"error": str(e)})
        raise HTTPException(status_code=500, detail=f"Lesion annotation failed: {str(e)}")


# =============================================================================
# DICOM-SEG Export
# =============================================================================

# RC-150 (PRB-036 F1): the message the viewer shows when the DICOM-SEG export is asked for.
DICOM_SEG_UNAVAILABLE_MESSAGE = (
    "DICOM-SEG export is not available yet: the position, orientation and pixel spacing of the original DICOM "
    "series are not stored with the segmentation, and a file without them would be placed wrongly in a PACS viewer. "
    "The lesion table can still be exported as CSV.")


@router.get("/{segmentation_id}/export/dicom-seg")
async def export_dicom_seg(
    segmentation_id: str,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-007 RC-029: object-level authorization (404 if not the caller's patient).
    _authorized=Depends(require_segmentation_access),
):
    """
    Export a segmentation as a DICOM Segmentation (DICOM-SEG) object — NOT AVAILABLE (501).

    RC-150 (REQ-SAFE-073, HAZ-011, HAZ-006; PRB-036 F1). The former export (1) failed for every label colour with red
    or blue below 128 (the default red included): the colour was written as [L, r-128, b-128] into an unsigned
    attribute; and (2) when it did write a file, the geometry was invented — new Study/Series/Frame-of-Reference UIDs,
    identity orientation, 1 mm pixels, positions [0, 0, k], an empty PatientID, rows and columns in NIfTI order — so
    a PACS viewer would draw the lesions in another place than the images, or attach them to no study at all.
    The source images are stored as NIfTI; the geometry of the source DICOM series is not kept with the
    segmentation, so the real geometry cannot be written. Until it is, the export is refused with this message.
    Authorization still runs first (RC-029: 404 for a segmentation the caller may not see).
    """
    logger.info("DICOM-SEG export refused: source series geometry unavailable (RC-150)",
                extra={"segmentation_id": segmentation_id})
    raise HTTPException(status_code=501, detail=DICOM_SEG_UNAVAILABLE_MESSAGE)
