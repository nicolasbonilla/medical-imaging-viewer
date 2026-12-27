"""API routes for MAGNIMS region classification and zone-map generation.

Split out of segmentation.py (C3 decomposition): these two endpoints carried
the heaviest inline algorithms. Behaviour is unchanged — same paths, same
router prefix (/segmentation), same handlers. Mounted alongside the CRUD
router in main.py.
"""

from fastapi import APIRouter, HTTPException, Depends, Request
from datetime import datetime
import numpy as np

from app.security import get_current_active_user
from app.security.models import User
from app.core.exceptions import ConflictException
from app.core.logging import get_logger
from app.utils import VoxelSpacingUnavailableError
from app.core.interfaces.storage_interface import IStorageService
from app.core.container import get_segmentation_service, get_storage_service
from app.core.container import get_patient_service as _patient_service
# HAZ-010 / RC-029 (CAPA-006 review): these routes were split out of segmentation.py
# (C3) after RC-029 was wired there, and never received object-level authorization.
from app.security.resource_access import require_segmentation_access, authorize_file_scope
from app.services.segmentation_service import SegmentationService

# PRB-010: colours stored with the MAGNIMS region labels — the app's ONE region mapping
# (frontend/src/utils/regionColors.ts, Okabe-Ito colour-blind-safe; a test checks they agree).
# Was red / green / blue / gold: the overlay disagreed with the legend, and periventricular red
# against juxtacortical green cannot be told apart with red-green colour blindness.
MAGNIMS_REGION_LABEL_COLORS = {
    "Periventricular": "#E69F00",
    "Juxtacortical": "#56B4E9",
    "Infratentorial": "#009E73",
    "Deep White Matter": "#D55E00",   # vermillion (PR #71 review m1; was reddish purple #CC79A7)
}
from app.services.lesion_analysis_service import (
    analyze_lesions,
    compute_dis_criteria,
    MAGNIMS_REGIONS,
)
from app.services.ms_region_classifier import (
    classify_lesions_with_parcellation,
    classify_lesions_with_atlas,
    classify_lesions_geometric,
    classify_from_zone_mask,
    looks_mni,
    NotMNISpaceError,
    looks_like_freesurfer_parcellation,
    ZONE_MAP_DESCRIPTION,
    prepare_geometric_image,
    GeometricPreconditionError,
    generate_zone_map,
    generate_zone_map_atlas,
)
from app.core.config import get_settings
from app.utils import load_nifti_from_bytes
# Same geometry source PR #23 gave lesion-analysis / DIS / compare: SegmentationMetadata
# never carries spacing, so resolve_voxel_spacing(seg_metadata) ALWAYS raised and these
# region routes returned 500 for every call (found 2026-09-28).
from app.api.routes.segmentation_analysis import _voxel_spacing_from_source_image
from app.api.routes.segmentation_analysis import patient_age_for_dis   # REQ-SAFE-064 / RC-138
from app.services import dis_review_gate as dis_gate   # PRB-003 (RC-070)
from app.services import lesion_readings   # PRB-043 (RC-171)


def removed_small_components(before, after, voxel_spacing) -> dict:
    """The lesion components of `before` that the region classification left out of `after` (release 2026-10-25,
    capture finding F09). Every classifier path in the Class C `ms_region_classifier.py` skips components smaller
    than MIN_LESION_VOLUME_MM3 and builds the classified mask from zeros, so those components disappear from the
    stored mask; this states how many, how large and why, without changing the Class C module. Components are
    18-connected, as the classifier labels them (RC-030)."""
    from app.services.lesion_metrics import MIN_LESION_VOLUME_MM3, label_lesions
    labeled, n = label_lesions((np.asarray(before) > 0).astype(np.int32))
    voxel_mm3 = float(np.prod(voxel_spacing))
    components = voxels = 0
    if n:
        sizes = np.bincount(labeled.ravel(), minlength=n + 1)
        kept = np.bincount(labeled[np.asarray(after) > 0], minlength=n + 1)
        gone = (sizes > 0) & (kept == 0)
        gone[0] = False
        components, voxels = int(gone.sum()), int(sizes[gone].sum())
    minimum = float(MIN_LESION_VOLUME_MM3)
    return {
        "components": components,
        "voxels": voxels,
        "volume_mm3": round(voxels * voxel_mm3, 3),
        "min_lesion_volume_mm3": minimum,
        "reason": (f"Lesion components smaller than {minimum:g} mm³ are below the minimum lesion size of the region "
                   "classification; they are not classified and were removed from the mask."),
    }

settings = get_settings()


def _care_team_service():
    from app.services.care_team_service import CareTeamService
    return CareTeamService()

router = APIRouter(prefix="/segmentation", tags=["segmentation"])
logger = get_logger(__name__)

# PRB-042 (RC-170): the images and the zones take a while. What a clinician saved meanwhile is never replaced by the regions
# of the drawing from before.
_SAVED_MEANWHILE = ("The segmentation was saved again while its regions were being classified. What was saved is kept and "
                    "nothing was classified. Classify the regions again.")


# =============================================================================
# Region Classification Endpoint (SynthSeg + EDT / Geometric)
# =============================================================================


async def _attach_review_zones(result, lesion_mask, zone_parcellation, voxel_spacing, source_image):
    """REQ-SAFE-065 / RC-139. Parcellation path: the patient's own lateral ventricles. MSMask (MNI) path: the MNI152
    template's lateral ventricles, stated as such. Other paths: not computed, with the reason."""
    from app.services import periventricular_zones as pvz
    method = result.get("method")
    try:
        if method == "parcellation" and zone_parcellation is not None:
            src_img, _ = await source_image()
            return pvz.annotate_result(result, lesion_mask, np.asarray(zone_parcellation),
                                       pvz.internal_to_native_affine(src_img.affine), voxel_spacing,
                                       "patient parcellation (FreeSurfer/SynthSeg labels)")
        if method == "msmask":
            src_img, _ = await source_image()
            labels = pvz.template_ventricles_internal(src_img.affine, src_img.shape)
            return pvz.annotate_result(result, lesion_mask, labels, pvz.internal_to_native_affine(src_img.affine),
                                       voxel_spacing, "MNI152 template lateral ventricles (not the patient's own)")
        result["review_zones"] = {"applied": False, "study": pvz.STUDY,
                                  "reason": f"not computed for the '{method}' region method (needs lateral-ventricle labels)"}
    except Exception as e:
        logger.warning("[ClassifyRegions] Review zones not computed: %s", type(e).__name__)
        result["review_zones"] = {"applied": False, "study": pvz.STUDY,
                                  "reason": f"review zones not computed ({type(e).__name__})"}
    return result

@router.post("/{segmentation_id}/classify-regions")
async def classify_regions(
    segmentation_id: str,
    request: Request,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    storage_service: IStorageService = Depends(get_storage_service),
    current_user: User = Depends(get_current_active_user),
    # CAPA-002 RC-029 (CAPA-006 review): object-level authorization — this route rewrites
    # the segmentation in place and persists it.
    _authorized=Depends(require_segmentation_access),
):
    """
    Auto-classify lesions into MAGNIMS regions (PV, JC, IT, DWM).

    MAGNIMS contact criterion (IT > PV > JC > DWM). Region-assignment accuracy has
    NOT been measured against expert region labels for any path (HAZ-005,
    residual UNDETERMINED) — the former "~90%+ agreement with expert
    neuroradiologists" claim had no evidence and is withdrawn (CAPA-006).
    The MSMask atlas is MNI152 and no registration is performed, so it is used
    only for MNI-space images (RC-032); otherwise "msmask" returns 422 and "auto"
    falls back to geometric heuristics with `atlas_unavailable_reason` set.

    Request body:
    {
      "parcellation_id": "<optional segmentation_id with FreeSurfer labels>",
      "method": "auto" | "parcellation" | "msmask" | "geometric" | "lst-ai"
    }

    - method "auto" (default): tries parcellation → lst-ai → msmask → geometric (PRB-036 F6c: LST-AI after the
      parcellation, per lesion by the contact rule, lesions outside its zones flagged "no zone coverage")
    - method "lst-ai": uses pre-computed LST-AI MAGNIMS zones (requires LST-AI segmentation)
    - method "parcellation": requires parcellation_id
    - method "msmask": uses the MSMask atlas (MNI-space images only, requires nilearn)
    - method "geometric": uses spatial heuristics only

    The segmentation mask is reclassified IN-PLACE (label values changed from
    binary 1 to MAGNIMS labels 1-4) and saved. The frontend should re-download
    the binary mask after this call.
    """
    try:
        body = await request.json()
        parcellation_id = body.get("parcellation_id")
        method = body.get("method", "auto")

        # Load the lesion segmentation (RC-151: the stored version)
        seg_data = segmentation_service.get_current(segmentation_id)
        if seg_data is None:
            raise HTTPException(
                status_code=404,
                detail=f"Segmentation {segmentation_id} not found",
            )
        lesion_mask = seg_data["masks_3d"]  # (D, H, W), uint8
        began_with = segmentation_service.mask_sha256(lesion_mask)      # RC-170: compared before anything is stored
        metadata = seg_data["metadata"]
        # Review of PR #69, M2: the classification record before this run (its removal may be carried forward).
        previous_classification = (metadata.analysis_data or {}).get("classification")
        if not isinstance(previous_classification, dict):
            previous_classification = None

        # RC-024 (CAPA-001 CA-5): voxel spacing is REQUIRED. This previously
        # defaulted to (1.0, 1.0, 1.0) whenever metadata was absent — and to
        # 1.0 slice thickness via `st or 1.0` even when pixel spacing WAS
        # present. Lesion volumes are voxel_count x product(spacing), so a 3 mm
        # study reported volumes understated 3x, with full apparent precision,
        # feeding the MAGNIMS lesion-size thresholds that determine DIS.
        voxel_spacing = await _voxel_spacing_from_source_image(
            metadata.file_id, storage_service, context=f"segmentation {segmentation_id}"
        )
        voxel_ml = float(np.prod(voxel_spacing)) / 1000.0
        _source = {}

        async def _source_image():
            # Downloaded and decoded once per request, shared by the atlas and geometric paths.
            if "img" not in _source:
                raw = await storage_service.download_file(settings.GCS_BUCKET_NAME, metadata.file_id)
                _source["img"], _source["data"] = load_nifti_from_bytes(raw, normalize=False)
            return _source["img"], _source["data"]

        result = None
        zone_parcellation = None          # REQ-SAFE-065: the parcellation used, for the review zones
        atlas_unavailable_reason = None   # the atlas REFUSED this image (not MNI)
        atlas_error = None                # the atlas path FAILED (fault, not a refusal)
        geometric_unavailable_reason = None
        geometric_error = None

        # --- Try parcellation-based classification ---
        if result is None and method in ("auto", "parcellation") and parcellation_id:
            try:
                # Load parcellation mask
                parc_data = segmentation_service.get_loaded(parcellation_id)
                if parc_data is None:
                    if method == "parcellation":
                        raise HTTPException(
                            status_code=404,
                            detail=f"Parcellation {parcellation_id} not found",
                        )
                    logger.warning(
                        "[ClassifyRegions] Parcellation %s not found, falling back",
                        parcellation_id,
                    )

                if parc_data is not None:
                    parcellation_mask = parc_data["masks_3d"]
                    parc_meta = parc_data.get("metadata")
                    parc_desc = getattr(parc_meta, "description", None)
                    if (getattr(parc_meta, "file_id", None) != metadata.file_id
                            or np.shape(parcellation_mask) != np.shape(lesion_mask)):
                        # CAPA-006 review: a parcellation of ANOTHER image (e.g. another
                        # timepoint on the same protocol grid) would be used unregistered.
                        raise HTTPException(
                            status_code=422,
                            detail=f"Segmentation {parcellation_id} is not a parcellation of this "
                                   "image (different image or grid); regions were not assigned.",
                        )
                    if not looks_like_freesurfer_parcellation(
                        np.unique(parcellation_mask), parc_desc,
                        foreground_ml=np.count_nonzero(parcellation_mask) * voxel_ml,
                    ):
                        # CAPA-006 / RC-032: a zone map or lesion mask is not a parcellation.
                        raise HTTPException(
                            status_code=422,
                            detail=f"Segmentation {parcellation_id} is not a FreeSurfer-label "
                                   "parcellation (a MAGNIMS zone map or a lesion mask cannot be "
                                   "used as one); regions were not assigned.",
                        )

                    result = classify_lesions_with_parcellation(
                        lesion_mask, parcellation_mask, voxel_spacing
                    )
                    zone_parcellation = parcellation_mask
                    logger.info(
                        "[ClassifyRegions] Parcellation-based classification succeeded",
                        extra={"segmentation_id": segmentation_id},
                    )
            except HTTPException:
                raise
            except Exception as e:
                if method == "parcellation":
                    raise
                logger.warning(
                    "[ClassifyRegions] Parcellation classification failed: %s. Falling back.",
                    str(e),
                )

        # --- Try parcellation from instance (expert mask as NIfTI) ---
        if result is None and method in ("auto", "parcellation") and not parcellation_id:
            # Check if there is another segmentation for the same file that
            # looks like a parcellation (has FreeSurfer-range labels)
            file_id = metadata.file_id
            all_segs = segmentation_service.list_segmentations(file_id=file_id)
            for candidate in all_segs:
                if candidate.segmentation_id == segmentation_id:
                    continue
                # Load candidate and check for FreeSurfer labels
                try:
                    cand_id = candidate.segmentation_id
                    cand_entry = segmentation_service.get_loaded(cand_id)
                    if cand_entry is not None:
                        cand_mask = cand_entry["masks_3d"]
                        # CAPA-006 / RC-032: the old test (>= 3 of {2,3,4,7,8,10,16,41,42,43})
                        # accepted a MAGNIMS zone map (labels 1-4) and read its DWM label 4 as
                        # the lateral ventricle -> DWM lesions reported Periventricular.
                        cand_desc = getattr(cand_entry.get("metadata"), "description", None)
                        if np.shape(cand_mask) == np.shape(lesion_mask) and looks_like_freesurfer_parcellation(
                            np.unique(cand_mask), cand_desc,
                            foreground_ml=np.count_nonzero(cand_mask) * voxel_ml,
                        ):
                            logger.info(
                                "[ClassifyRegions] Found parcellation candidate: %s",
                                cand_id,
                            )
                            result = classify_lesions_with_parcellation(
                                lesion_mask, cand_mask, voxel_spacing
                            )
                            zone_parcellation = cand_mask
                            break
                except Exception:
                    continue

        # --- LST-AI pre-computed MAGNIMS zones (PRB-036 F6c, RC-155) ---
        # After the parcellation (a FreeSurfer parcellation of this image is the stronger evidence). The former path ran
        # first, labelled voxel by voxel (one lesion could get several regions), never compared the grids, and put
        # every lesion outside the LST-AI zones in Deep White Matter without saying so. Now: same grid required; each
        # lesion by the shared contact rule (classify_from_zone_mask, as the atlas path); a lesion outside every zone
        # is flagged "no zone coverage" (atlas_coverage False) and counted in `lesions_without_zone_coverage`.
        lst_ai_unavailable_reason = None
        if result is None and method in ("auto", "lst-ai"):
            for candidate in segmentation_service.list_segmentations(file_id=metadata.file_id):
                cand_id = candidate.segmentation_id
                if cand_id == segmentation_id:
                    continue
                try:
                    cand_entry = segmentation_service.get_loaded(cand_id)
                except Exception as e:  # noqa: BLE001 — an unreadable candidate is skipped, said in the log
                    logger.warning(f"[ClassifyRegions] LST-AI candidate check failed: {type(e).__name__}")
                    continue
                if cand_entry is None:
                    continue
                cand_meta = cand_entry.get("metadata")
                vs = getattr(cand_meta, "validation_source", None) or (
                    cand_meta.get("validation_source") if isinstance(cand_meta, dict) else None)
                if not (vs and "lst-ai" in str(vs)):
                    continue
                cand_mask = cand_entry["masks_3d"]
                if np.shape(cand_mask) != np.shape(lesion_mask):
                    lst_ai_unavailable_reason = (
                        f"The LST-AI zone map is on another voxel grid {tuple(np.shape(cand_mask))} than this "
                        f"segmentation {tuple(np.shape(lesion_mask))}; its zones were not used.")
                    logger.warning("[ClassifyRegions] LST-AI zones skipped: grid mismatch",
                                   extra={"segmentation_id": segmentation_id, "source": cand_id})
                    continue
                zone_result = classify_from_zone_mask(lesion_mask, cand_mask, voxel_spacing)
                uncovered = 0
                for lesion in zone_result.get("lesions", []):
                    if not lesion.get("atlas_coverage"):
                        lesion["zone_coverage"] = "none"     # "no zone coverage": no LST-AI zone under the lesion
                        uncovered += 1
                zone_result.update({
                    "method": "lst-ai",
                    "validation_source": str(vs),
                    "zone_source_segmentation_id": cand_id,
                    "lesions_without_zone_coverage": uncovered,
                })
                if uncovered:
                    zone_result["zone_coverage_note"] = (
                        f"{uncovered} lesion(s) lie outside every LST-AI zone (no zone coverage): no zone supports "
                        "their region; they are listed as Deep White Matter only because that is the default of the "
                        "contact rule. Check their region.")
                result = zone_result
                logger.info("[ClassifyRegions] LST-AI zones applied per lesion",
                            extra={"segmentation_id": segmentation_id, "source": cand_id,
                                   "lesions_without_zone_coverage": uncovered})
                break

            if result is None and method == "lst-ai":
                if lst_ai_unavailable_reason:
                    raise HTTPException(status_code=422, detail=lst_ai_unavailable_reason)
                raise HTTPException(
                    status_code=400,
                    detail="LST-AI method requested but no LST-AI segmentation found. "
                           "Run LST-AI segmentation first via /clinical/lst-ai/segment.",
                )

        # --- MSMask atlas-based classification ---
        if result is None and method in ("auto", "msmask"):
            try:
                file_id = metadata.file_id

                # HAZ-005 / RC-032: the MSMask atlas is MNI152 and nothing is registered, so the
                # SOURCE image must be on an MNI grid (header checked on the image as loaded).
                src_img, _ = await _source_image()
                if not looks_mni(src_img.affine, src_img.shape, src_img.header):
                    raise NotMNISpaceError(
                        "Atlas-based (MSMask) region classification requires an image registered "
                        "to MNI152 space; this image is not on an MNI grid (anisotropic or oblique "
                        "voxels, non-MNI field of view or position, or no spatial transform). "
                        "Regions were not assigned from the atlas."
                    )

                # The zone map is always generated fresh (in the lesion mask's axis order, shape-
                # checked). A PERSISTED zone map is never reused for classification (CAPA-006):
                # generate-zone-map overwrote its blob without the RC-031 orientation marker, so
                # after a reload it came back transposed ((k, a1, a0)) — an IndexError on MNI
                # grids (silent geometric fallback) and silently transposed zones on square ones.
                result = classify_lesions_with_atlas(
                    lesion_mask, src_img, voxel_spacing
                )
                logger.info(
                    "[ClassifyRegions] MSMask atlas classification applied (fresh)",
                    extra={"segmentation_id": segmentation_id},
                )
            except NotMNISpaceError as e:
                if method == "msmask":
                    raise HTTPException(status_code=422, detail=str(e))
                atlas_unavailable_reason = str(e)
                logger.warning(
                    "[ClassifyRegions] MSMask skipped (image not in MNI space) — falling back",
                    extra={"segmentation_id": segmentation_id},
                )
            except FileNotFoundError as e:
                if method == "msmask":
                    raise HTTPException(status_code=400, detail=str(e))
                atlas_error = f"MSMask atlas not available: {e}"
                logger.error("[ClassifyRegions] %s. Falling back.", atlas_error)
            except ImportError as e:
                if method == "msmask":
                    raise HTTPException(
                        status_code=400,
                        detail=f"MSMask requires nilearn: {e}",
                    )
                atlas_error = f"MSMask requires nilearn: {e}"
                logger.error("[ClassifyRegions] %s. Falling back.", atlas_error)
            except Exception as e:
                if method == "msmask":
                    raise HTTPException(status_code=500, detail=str(e))
                # CAPA-006 review: a FAULT in the atlas path used to degrade silently to the
                # geometric path (the finding-4 pattern); it is now reported with the result.
                atlas_error = f"Atlas classification failed ({type(e).__name__})"
                logger.error(
                    "[ClassifyRegions] MSMask classification failed: %s. Falling back.",
                    str(e), exc_info=True,
                )

        # --- Geometric fallback (no parcellation or atlas available) ---
        if result is None and method in ("auto", "geometric"):
            try:
                # The original image: brain outline + orientation for the heuristics
                geo_affine, geo_native = None, None
                try:
                    geo_img, geo_native = await _source_image()
                    geo_affine = geo_img.affine
                except Exception as img_err:
                    logger.warning(
                        "[ClassifyRegions] Could not load image data for geometric: %s",
                        str(img_err),
                    )

                # HAZ-005 / RC-032 (CAPA-006): image in the lesion mask's (k, a0, a1) order,
                # axial inferior->superior slice axis, non-blank — or refuse. Before this the
                # native-order image was silently dropped for a whole-volume "brain" on every
                # non-cubic scan, and the IT rule ran on whatever axis 0 happened to be.
                image_data = prepare_geometric_image(geo_affine, geo_native, lesion_mask.shape)
                result = classify_lesions_geometric(
                    lesion_mask, image_data, voxel_spacing
                )
                logger.info(
                    "[ClassifyRegions] Geometric classification applied (fallback)",
                    extra={"segmentation_id": segmentation_id},
                )
            except GeometricPreconditionError as e:
                if method == "geometric":
                    raise HTTPException(status_code=422, detail=str(e))
                geometric_unavailable_reason = str(e)
                logger.warning(
                    "[ClassifyRegions] Geometric heuristics not applicable — %s",
                    str(e),
                    extra={"segmentation_id": segmentation_id},
                )
            except Exception as e:
                geometric_error = f"Geometric classification failed ({type(e).__name__})"
                logger.error(
                    "[ClassifyRegions] Geometric classification failed: %s",
                    str(e), exc_info=True,
                )

        # RC-032: tell the user WHY the atlas was not used (shown next to the method).
        if result is not None and atlas_unavailable_reason:
            result["atlas_unavailable_reason"] = atlas_unavailable_reason
        if result is not None and atlas_error:
            result["atlas_error"] = atlas_error
        if result is not None and lst_ai_unavailable_reason:
            result["lst_ai_unavailable_reason"] = lst_ai_unavailable_reason

        # --- No method available ---
        if result is None:
            reasons = [r for r in (atlas_unavailable_reason, geometric_unavailable_reason) if r]
            errors = [r for r in (atlas_error, geometric_error) if r]
            if errors:
                # A path FAILED (fault) — not a refusal; never report it as the image's fault.
                raise HTTPException(
                    status_code=500,
                    detail="Region classification failed. " + " ".join(errors + reasons),
                )
            if reasons:
                # RC-032: every applicable path refused this image — say why, never guess.
                raise HTTPException(
                    status_code=422,
                    detail="No region-classification method can be applied validly to this "
                           "image. " + " ".join(reasons),
                )
            raise HTTPException(
                status_code=400,
                detail=f"No classification method available for method '{method}'.",
            )

        # --- REQ-SAFE-065 / RC-139: periventricular review zones (review aid only) ---
        # Labels each lesion lying at a frontal horn cap or in the posterior periventricular zone (independent paper 1
        # study, manuscript). Nothing is removed, re-classified or recounted; DIS is untouched. Any failure leaves the
        # classification as it was and says why (fail closed: no label rather than a wrong one).
        result = await _attach_review_zones(result, lesion_mask, zone_parcellation, voxel_spacing, _source_image)

        # --- Update the segmentation mask in place ---
        classified_mask = result.get("classified_mask")
        if classified_mask is not None:
            # PRB-042 (RC-170): the images and the zones take a while. These are the regions of the drawing this began
            # with: one saved meanwhile, and answered as saved, is never replaced by it.
            if (not segmentation_service.still_holds(segmentation_id, seg_data)
                    or segmentation_service.mask_sha256(seg_data["masks_3d"]) != began_with):
                raise HTTPException(status_code=409, detail=_SAVED_MEANWHILE)
            seg_data["masks_3d"] = classified_mask

            # Update labels to MAGNIMS
            from app.models.schemas import LabelInfo as SchemaLabelInfo
            magnims_labels = [
                SchemaLabelInfo(id=0, name="Background", color="#000000", opacity=0.0, visible=False),
                SchemaLabelInfo(id=1, name="Periventricular", color=MAGNIMS_REGION_LABEL_COLORS["Periventricular"], opacity=0.6, visible=True),
                SchemaLabelInfo(id=2, name="Juxtacortical", color=MAGNIMS_REGION_LABEL_COLORS["Juxtacortical"], opacity=0.6, visible=True),
                SchemaLabelInfo(id=3, name="Infratentorial", color=MAGNIMS_REGION_LABEL_COLORS["Infratentorial"], opacity=0.6, visible=True),
                SchemaLabelInfo(id=4, name="Deep White Matter", color=MAGNIMS_REGION_LABEL_COLORS["Deep White Matter"], opacity=0.6, visible=True),
                SchemaLabelInfo(id=5, name="Active (Gd+)", color="#FF00FF", opacity=0.6, visible=True),
                SchemaLabelInfo(id=6, name="Black Hole (T1)", color="#9932CC", opacity=0.5, visible=True),
            ]
            metadata.labels = magnims_labels
            metadata.modified_at = datetime.utcnow()
            mask_mod = metadata.modified_at.isoformat()     # the analysis below is of this mask, not of a later one

            # Save classified mask to GCS. RC-151 (PRB-036 F6e): the durability is checked and reported — a save that
            # reached only the instance's local copy is lost on restart and invisible to the other instances.
            mask_storage = segmentation_service.persist(segmentation_id)

        # Remove numpy array from response (not JSON serializable)
        response_data = {k: v for k, v in result.items() if k != "classified_mask"}
        response_data["segmentation_id"] = segmentation_id
        response_data["mask_updated"] = classified_mask is not None
        response_data["labels_updated"] = classified_mask is not None
        if classified_mask is not None:
            response_data["mask_storage"] = mask_storage or "none"
            response_data["durable"] = mask_storage == "gcs"
            if mask_storage != "gcs":
                response_data["storage_warning"] = (
                    "The classified segmentation was NOT saved durably (only a temporary copy on this server, lost on "
                    "restart). Its regions and analysis were not stored. Run the classification again.")
                logger.error("[ClassifyRegions] classified mask not stored durably",
                             extra={"segmentation_id": segmentation_id, "mask_storage": mask_storage})
            # Capture finding F09: what the classification removed from the mask, and why — shown before the
            # radiologist confirms (also kept with the stored classification record, for a later session).
            removed = removed_small_components(lesion_mask, classified_mask, voxel_spacing)
            # Review of PR #69, M2: classifying the already classified lesions again (another method, a retry, the
            # next session) finds nothing new to remove; the earlier removal from the same lesions is carried forward
            # instead of being overwritten with 0. A saved mask with other lesions starts again.
            previous = (previous_classification or {}).get("removed_small_components")
            if (isinstance(previous, dict) and previous_classification.get("classified_lesion_footprint_sha256")
                    == dis_gate.footprint_sha256(lesion_mask)):
                removed = {
                    **removed,
                    "components": removed["components"] + int(previous.get("components") or 0),
                    "voxels": removed["voxels"] + int(previous.get("voxels") or 0),
                    "volume_mm3": round(removed["volume_mm3"] + float(previous.get("volume_mm3") or 0.0), 3),
                    "includes_earlier_classifications": True,
                }
            response_data["removed_small_components"] = removed
            # Capture finding F08: the label scheme stored with the mask, so the viewer draws every region at once.
            response_data["labels"] = [
                {"id": lbl.id, "name": lbl.name, "color": lbl.color, "opacity": lbl.opacity, "visible": lbl.visible}
                for lbl in metadata.labels]

        # Sanitize: replace inf/nan with finite values (EDT can produce inf)
        import math

        def _sanitize(obj):
            if isinstance(obj, float):
                if math.isinf(obj) or math.isnan(obj):
                    return 0.0
                return obj
            if isinstance(obj, dict):
                return {k: _sanitize(v) for k, v in obj.items()}
            if isinstance(obj, list):
                return [_sanitize(v) for v in obj]
            # Convert numpy scalars to Python types
            if hasattr(obj, 'item'):
                return _sanitize(obj.item())
            return obj

        response_data = _sanitize(response_data)
        if classified_mask is not None:
            # PRB-003 (review of PR #68, blocker 1; second review, N1): the lesions these regions were assigned to,
            # and each lesion's region. DIS is evaluated only while the stored lesions are these, each carries one
            # region, and a region changed by hand since is acknowledged in the radiologist's confirmation.
            response_data.update(dis_gate.classification_record(classified_mask, voxel_spacing))

        # --- Auto-compute and persist ALL analysis data ---
        # RC-151: only for a durably stored classified mask (a record of regions for a mask that was not stored would
        # describe another mask than the stored one).
        if classified_mask is not None and mask_storage == "gcs":
            try:
                label_map = {}
                for lbl in metadata.labels:
                    if hasattr(lbl, 'id') and hasattr(lbl, 'name'):
                        label_map[lbl.id] = lbl.name
                if not label_map or all(lid == 0 for lid in label_map):
                    label_map = MAGNIMS_REGIONS

                analysis_result = analyze_lesions(classified_mask, voxel_spacing, label_map)
                analysis_result["segmentation_id"] = segmentation_id
                # PRB-003 (RC-070): DIS is stored only for a segmentation a clinician confirmed for
                # THIS mask. Reclassifying changes the mask (region labels), which voids an earlier
                # confirmation (RC-047 / RC-071): the regions must be checked and confirmed again.
                metadata.analysis_data = {**(metadata.analysis_data or {}), "classification": response_data}
                review = dis_gate.review_state(metadata, classified_mask)
                if review["confirmed"]:
                    # REQ-SAFE-064 / RC-138: the patient's age for the 2024 additional-evidence block (no DIS result
                    # depends on it; the DIS route rebuilds the block on every request)
                    age_years, age_basis = await patient_age_for_dis(getattr(metadata, "file_id", None))
                    # PRB-040 (RC-169): the rule counts the lesions judged typical only, as the DIS route does
                    dis_criteria = compute_dis_criteria(
                        dis_gate.only_typical_lesions(classified_mask, review["typical_lesions"]), label_map,
                        voxel_spacing, age_years=age_years)
                    dis_criteria = dis_gate.with_confirmed_counts(
                        dis_criteria, compute_dis_criteria(classified_mask, label_map, voxel_spacing))
                    dis_criteria["additional_evidence_2024"]["age_basis"] = age_basis
                    dis_result = dis_gate.evaluated(dis_criteria, review)
                else:
                    dis_result = dis_gate.not_evaluated(segmentation_id, review)
                dis_result["segmentation_id"] = segmentation_id

                metadata.analysis_data = {
                    **(metadata.analysis_data or {}),
                    "classification": response_data,
                    "lesion_analysis": _sanitize(analysis_result),
                    "dis_assessment": _sanitize(dis_result),
                    "analysis_mask_modified_at": mask_mod,
                    "analysis_mask_sha256": segmentation_service.mask_sha256(classified_mask),      # PRB-045 (RC-151)
                }
                # RC-151 (PRB-036 F2): the mask was stored just above; the analysis goes to the metadata only (a second
                # upload of the same mask advanced its version once more).
                if segmentation_service.persist_analysis(segmentation_id, (
                        "classification", "lesion_analysis", "dis_assessment", "analysis_mask_modified_at",
                        "analysis_mask_sha256")) != "firestore":
                    raise RuntimeError("analysis data not stored")

                logger.info(
                    "[ClassifyRegions] Analysis data persisted (classification + lesion analysis + DIS)",
                    extra={"segmentation_id": segmentation_id},
                )
            except Exception as e:
                logger.warning(
                    "[ClassifyRegions] Failed to persist analysis data: %s", str(e)
                )
                # PRB-041 (RC-151): said in the answer, not only in the log. A copy: the record this server keeps in
                # memory stays as the classification made it.
                response_data = {
                    **response_data, "regions_recorded": False, "storage_warning": (
                        "The segmentation with its regions was saved, but the record of the classification could NOT be "
                        "stored: after a restart of the server, dissemination in space is not evaluated until the regions "
                        "are classified again.")}

        if classified_mask is not None:
            # PRB-043 (RC-171): the lesions may be numbered otherwise from now on: the stored readings go with the
            # answer, each on the lesion it was made on (not part of the stored record of the classification).
            response_data = {**response_data, **lesion_readings.for_this_mask(metadata.analysis_data, classified_mask)}

        logger.info(
            "[ClassifyRegions] Region classification completed",
            extra={
                "segmentation_id": segmentation_id,
                "method": result["method"],
                "total_classified": result["total_classified"],
                "processing_time_ms": result["processing_time_ms"],
            },
        )

        return response_data

    except HTTPException:
        raise
    except ConflictException:
        # PRB-042 (RC-170): saved through another instance of the server, which this one had not loaded. That save is kept;
        # this copy, with the regions of the earlier drawing in it, is dropped.
        segmentation_service.discard_cached(segmentation_id)
        raise HTTPException(status_code=409, detail=_SAVED_MEANWHILE)
    except VoxelSpacingUnavailableError as e:
        # The study's geometry cannot be read: a client-actionable condition, not a server fault.
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.error(
            "[ClassifyRegions] Classification failed",
            extra={"segmentation_id": segmentation_id, "error": str(e)},
            exc_info=True,
        )
        raise HTTPException(
            status_code=500,
            detail=f"Region classification failed: {str(e)}",
        )


# =============================================================================
# MAGNIMS Zone Map Generation
# =============================================================================


@router.post("/generate-zone-map")
async def generate_zone_map_endpoint(
    request: Request,
    segmentation_service: SegmentationService = Depends(get_segmentation_service),
    storage_service: IStorageService = Depends(get_storage_service),
    current_user: User = Depends(get_current_active_user),
):
    """
    Generate a MAGNIMS zone map for a brain MRI.

    Creates a new segmentation where every brain voxel is classified into one of
    the four MAGNIMS regions (Periventricular, Juxtacortical, Infratentorial,
    Deep White Matter).

    Method selection (no accuracy figure has been measured for either — CAPA-006
    withdrew the former "~90%" / "~70%" claims, which had no evidence):
    - If a parcellation with FreeSurfer labels exists: EDT contact rule from its landmarks
    - Otherwise: the MSMask atlas (MNI152), only for MNI-space images — a non-MNI
      image is refused with 422 and no zone map is persisted (RC-032)

    Request body:
    {
      "file_id": "<image file_id>",
      "parcellation_id": "<optional segmentation_id with FreeSurfer labels>"
    }
    """
    try:
        body = await request.json()
        file_id = body.get("file_id")
        parcellation_id = body.get("parcellation_id")

        if not file_id:
            raise HTTPException(
                status_code=400,
                detail="file_id is required",
            )

        # HAZ-010 / RC-029 (CAPA-006 review): this route deletes and creates zone maps for the
        # image — authorize the caller for the image's patient first (404 on denial).
        await authorize_file_scope(
            file_ids=[file_id], user=current_user,
            patient_service=_patient_service(), care_team_service=_care_team_service(),
        )

        # RC-024 (CAPA-001 CA-5): voxel spacing is REQUIRED — generate_zone_map applies
        # distances in millimetres. It comes from the source image header (the parcellation
        # is on the same grid); SegmentationMetadata never carries it (CAPA-006: the old
        # fallback also read undefined `metadata` / `segmentation_id` — a NameError, 500).
        voxel_spacing = await _voxel_spacing_from_source_image(
            file_id, storage_service, context=f"image {file_id}"
        )

        voxel_ml = float(np.prod(voxel_spacing)) / 1000.0

        # --- Find parcellation ---
        parcellation_mask = None
        parc_source = None

        # Explicit parcellation_id
        if parcellation_id:
            parc_data = segmentation_service.get_loaded(parcellation_id)
            if parc_data is None:
                raise HTTPException(
                    status_code=404,
                    detail=f"Parcellation {parcellation_id} not found",
                )
            parcellation_mask = parc_data["masks_3d"]
            parc_meta = parc_data.get("metadata")
            parc_desc = getattr(parc_meta, "description", None)
            if getattr(parc_meta, "file_id", None) != file_id:
                raise HTTPException(
                    status_code=422,
                    detail=f"Segmentation {parcellation_id} is not a parcellation of this image; "
                           "no zone map was generated.",
                )
            if not looks_like_freesurfer_parcellation(
                np.unique(parcellation_mask), parc_desc,
                foreground_ml=np.count_nonzero(parcellation_mask) * voxel_ml,
            ):
                # CAPA-006 / RC-032: a region-classified lesion mask's label 4 (DWM) would be
                # read as the lateral ventricle and the wrong zone map persisted + propagated.
                raise HTTPException(
                    status_code=422,
                    detail=f"Segmentation {parcellation_id} is not a FreeSurfer-label "
                           "parcellation; no zone map was generated.",
                )
            parc_source = parcellation_id
        else:
            # Auto-detect parcellation for this file
            all_segs = segmentation_service.list_segmentations(file_id=file_id)
            for candidate in all_segs:
                cand_id = candidate.segmentation_id
                try:
                    cand_entry = segmentation_service.get_loaded(cand_id)
                    if cand_entry is not None:
                        # Same test as classify-regions (single source of truth, RC-032):
                        # skips zone maps; requires hemispheric/brainstem FreeSurfer labels.
                        cand_mask = cand_entry["masks_3d"]
                        cand_desc = getattr(cand_entry.get("metadata"), "description", None)
                        if looks_like_freesurfer_parcellation(
                            np.unique(cand_mask), cand_desc,
                            foreground_ml=np.count_nonzero(cand_mask) * voxel_ml,
                        ):
                            parcellation_mask = cand_mask
                            parc_source = cand_id
                            break
                except Exception:
                    continue

        # --- Generate zone map ---
        if parcellation_mask is not None:
            # Parcellation-based contact rule (accuracy unmeasured, HAZ-005)
            logger.info("[ZoneMap] Using parcellation-based method (source=%s)", parc_source)
            result = generate_zone_map(parcellation_mask, voxel_spacing)
        else:
            # MSMask atlas (Wiltgen et al. 2024) — MNI-space images only (RC-032)
            logger.info("[ZoneMap] No parcellation found, using MSMask method for file=%s", file_id)
            file_data = await storage_service.download_file(settings.GCS_BUCKET_NAME, file_id)
            img, data = load_nifti_from_bytes(file_data, normalize=False)
            if not looks_mni(img.affine, img.shape, img.header):
                # HAZ-005 / RC-032: never generate (or persist) an atlas zone map off-MNI.
                raise HTTPException(
                    status_code=422,
                    detail="Atlas-based (MSMask) zone maps require an image registered to "
                           "MNI152 space; this image is not on an MNI grid. No zone map "
                           "was generated.",
                )
            # Create in-memory NIfTI (the temp file from load_nifti_from_bytes is
            # already deleted, so img.dataobj is a dead file proxy; we need a new
            # image backed by the in-memory data array for resample_to_img to work)
            import nibabel as nib
            target_img = nib.Nifti1Image(data, img.affine, img.header)
            try:
                result = generate_zone_map_atlas(target_img, voxel_spacing)
            except NotMNISpaceError as e:
                # HAZ-005 / RC-032: never persist an atlas zone map for a non-MNI image.
                raise HTTPException(status_code=422, detail=str(e))
            # Transpose zone_mask from NIfTI native (i,j,k) to display-compatible
            # internal format (k,i,j) using transpose (2,0,1) for 2D overlay.
            zone_mask_raw = result["zone_mask"]
            if zone_mask_raw.ndim == 3:
                result["zone_mask"] = np.transpose(zone_mask_raw, (2, 0, 1))

        zone_mask = result["zone_mask"]

        if zone_mask is None or int(zone_mask.sum()) == 0:
            raise HTTPException(
                status_code=400,
                detail="Failed to generate zone map: no brain voxels detected.",
            )

        # --- Create segmentation with zone mask ---
        from app.models.schemas import LabelInfo as SchemaLabelInfo

        depth, height, width = zone_mask.shape
        magnims_labels = [
            SchemaLabelInfo(id=0, name="Background", color="#000000", opacity=0.0, visible=False),
            SchemaLabelInfo(id=1, name="Periventricular", color=MAGNIMS_REGION_LABEL_COLORS["Periventricular"], opacity=0.6, visible=True),
            SchemaLabelInfo(id=2, name="Juxtacortical", color=MAGNIMS_REGION_LABEL_COLORS["Juxtacortical"], opacity=0.6, visible=True),
            SchemaLabelInfo(id=3, name="Infratentorial", color=MAGNIMS_REGION_LABEL_COLORS["Infratentorial"], opacity=0.6, visible=True),
            SchemaLabelInfo(id=4, name="Deep White Matter", color=MAGNIMS_REGION_LABEL_COLORS["Deep White Matter"], opacity=0.6, visible=True),
        ]

        # create_segmentation expects: file_id: str, image_shape: (H, W, D) tuple
        seg_response = segmentation_service.create_segmentation(
            file_id=file_id,
            image_shape=(height, width, depth),
            labels=magnims_labels,
            description="MAGNIMS Zone Map",
        )
        new_seg_id = seg_response.segmentation_id

        # Write the zone mask into the cache
        segmentation_service.set_mask(new_seg_id, zone_mask.astype(np.uint8))

        # Save to GCS (metadata + masks via standard pipeline). RC-151 (PRB-036 F6d): the tier is checked.
        zone_storage = segmentation_service.persist(new_seg_id)
        zone_durable = zone_storage == "gcs"

        # CAPA-006: no raw GCS overwrite here. persist() already stores the zone map MRI-native
        # with the RC-031 v2 marker; the former overwrite dropped the marker (reloaded transposed).

        # --- Replace existing zone maps for this file (prevent duplicates) ---
        # Only after the new one is created AND persisted (CAPA-006 review: deleting first
        # destroyed them on every refusal, and a persist failure left no zone map at all).
        # RC-151 (PRB-036 F6d): and only when the new one was stored DURABLY — a new zone map kept only in this
        # instance's local copy is lost on restart; deleting the stored ones then left no zone map at all.
        for existing in (segmentation_service.list_segmentations(file_id=file_id) if zone_durable else []):
            eid = existing.segmentation_id
            if eid == new_seg_id:
                continue
            try:
                eentry = segmentation_service.get_loaded(eid)
                if eentry is not None:
                    emeta = eentry.get("metadata")
                    if emeta and getattr(emeta, "description", "") == ZONE_MAP_DESCRIPTION:
                        logger.info("[ZoneMap] Deleting old zone map: %s", eid)
                        segmentation_service.delete_segmentation(eid)
            except Exception:
                logger.warning("[ZoneMap] Could not delete old zone map %s", eid, exc_info=True)

        logger.info(
            "[ZoneMap] Zone map segmentation created",
            extra={
                "segmentation_id": new_seg_id,
                "file_id": file_id,
                "processing_time_ms": result["processing_time_ms"],
            },
        )

        if not zone_durable:
            logger.error("[ZoneMap] new zone map not stored durably; earlier zone maps kept, nothing propagated",
                         extra={"segmentation_id": new_seg_id, "zone_storage": zone_storage})

        # Propagate zone_map_seg_id to all lesion segmentations for this file (only a durably stored zone map)
        try:
            all_segs = segmentation_service.list_segmentations(file_id=file_id) if zone_durable else []
            for seg in all_segs:
                if seg.segmentation_id == new_seg_id:
                    continue
                seg_meta = getattr(seg, 'metadata', None)
                if seg_meta and getattr(seg_meta, 'description', '') == "MAGNIMS Zone Map":
                    continue
                seg_cache = segmentation_service.get_cached(seg.segmentation_id)
                if seg_cache:
                    s_meta = seg_cache["metadata"]
                    s_meta.analysis_data = {
                        **(s_meta.analysis_data or {}),
                        "zone_map_seg_id": new_seg_id,
                    }
                    # RC-151 (PRB-036 F2): metadata only — the lesion mask is never uploaded again.
                    segmentation_service.persist_analysis(seg.segmentation_id, ("zone_map_seg_id",))
                    logger.info(
                        "[ZoneMap] Propagated zone_map_seg_id to %s",
                        seg.segmentation_id,
                    )
        except Exception as e:
            logger.warning("[ZoneMap] Failed to propagate zone_map_seg_id: %s", str(e))

        out = {
            "segmentation_id": new_seg_id,
            "file_id": file_id,
            "durable": zone_durable,
            "zone_stats": result["zone_stats"],
            "total_brain_voxels": result["total_brain_voxels"],
            "processing_time_ms": result["processing_time_ms"],
        }
        if not zone_durable:
            out["storage_warning"] = (
                "The zone map was NOT saved durably (only a temporary copy on this server, lost on restart). The "
                "earlier zone maps were kept. Generate the zone map again.")
        return out

    except HTTPException:
        raise
    except VoxelSpacingUnavailableError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except Exception as e:
        logger.error(
            "[ZoneMap] Zone map generation failed",
            extra={"error": str(e)},
            exc_info=True,
        )
        raise HTTPException(
            status_code=500,
            detail=f"Zone map generation failed: {str(e)}",
        )
