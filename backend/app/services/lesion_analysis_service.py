"""
Lesion Analysis Service.

Connected component analysis for segmentation masks:
- Per-lesion statistics (volume, centroid, bounding box, label)
- Aggregate statistics (count per region, total burden, size distribution)
- McDonald 2024 DIS (Dissemination in Space) assessment
  (Montalban et al., Lancet Neurology 2025; 24(10): 850-865)

@module services.lesion_analysis_service
"""

import numpy as np
from app.utils.spacing_utils import SPACING_REQUIRED, require_spacing
from typing import Optional

from app.core.logging import get_logger

logger = get_logger(__name__)

# MAGNIMS label IDs (must match frontend MAGNIMS_LESION_LABELS)
MAGNIMS_REGIONS = {
    1: "Periventricular",
    2: "Juxtacortical",
    3: "Infratentorial",
    4: "Deep White Matter",
    5: "Active (Gd+)",
    6: "Black Hole (T1)",
}

# McDonald 2024 DIS: 5 regions (PV, JC, IT, spinal cord, optic nerve)
# Brain MRI evaluable regions: PV, JC, IT only
# Spinal cord and optic nerve require separate imaging
DIS_BRAIN_REGIONS = {1, 2, 3}  # PV, JC, IT (brain MRI only)
DIS_TOTAL_REGIONS = 5  # Total McDonald 2024 DIS regions

# RC-030: lesion connectivity (18-conn) and the min-volume noise floor are
# centralised in lesion_metrics — a single source of truth citing ISBI-2015 /
# MSSEG-2016, replacing a duplicated 3.0 literal and scipy's 6-connectivity default.
from app.services.lesion_metrics import (
    MIN_LESION_VOLUME_MM3,
    label_lesions,
)

# REQ-FUNC-121, RC-133 (HAZ-008; SRS/RMF Addendum E, DRAFT — PENDING owner approval): the lesion size that counts
# toward brain DIS. MAGNIMS 2021 (Wattjes et al., Lancet Neurol 2021) counts a lesion of at least 3 mm in its long
# axis; the 3 mm³ floor above is a noise floor (MSSEG-2016), about a fifth of a 3-mm sphere (14.1 mm³). The device
# applies the SIZE criterion — largest extent F >= 3 mm — on top of its volume floor. (PRB-033: the unpublished
# manuscript and the figures of a cohort with an unclear licence that were quoted here were removed; the criterion is
# MAGNIMS's and does not depend on them.) F is the maximum Euclidean distance in mm between the CENTRES of any two of the
# lesion's voxels (3-D maximum Feret diameter of the voxel-centre set; a single voxel has F = 0). Measured between
# centres it is up to one voxel shorter than the edge-to-edge length a reader sees — the conservative direction for
# HAZ-008 (fewer regions counted, never more).
DIS_LESION_MIN_EXTENT_MM = 3.0
_EXTENT_TOL = 1e-6


def largest_extent_at_least(
    voxel_indices: np.ndarray, voxel_spacing: tuple[float, float, float], threshold_mm: float = DIS_LESION_MIN_EXTENT_MM
) -> bool:
    """Is the 3-D maximum Feret diameter of a set of voxel centres at least ``threshold_mm``?

    ``voxel_indices``: (N, 3) array of (z, y, x) indices; ``voxel_spacing``: (dz, dy, dx) in mm, in the same axis
    order. Exact, with two shortcuts: F is at least the largest axis-aligned extent of the centres and at most the
    diagonal of their bounding box; otherwise every pair is compared (in chunks). A port of the research code's
    ``faithful_rule.long_axis_at_least`` on an axis-aligned grid (the app's masks carry spacing, not an affine)."""
    pts = np.asarray(voxel_indices, dtype=float) * np.asarray(voxel_spacing, dtype=float)
    if pts.ndim != 2 or len(pts) < 2:
        return False
    thr = float(threshold_mm) - _EXTENT_TOL
    ext = pts.max(axis=0) - pts.min(axis=0)
    if float(ext.max()) >= thr:
        return True
    if float(np.sqrt((ext * ext).sum())) < thr:
        return False
    for start in range(0, len(pts), 512):
        d = pts[start:start + 512, None, :] - pts[None, :, :]
        if float((d * d).sum(-1).max()) >= thr * thr:
            return True
    return False


def has_current_size_rule(dis_block) -> bool:
    """RC-133: a stored DIS result may be served again only if it was computed with the current lesion size rule —
    a result stored before RC-133 (no `lesion_size_rule`) counted components under 3 mm and is recomputed."""
    rule = dis_block.get("lesion_size_rule") if isinstance(dis_block, dict) else None
    return (isinstance(rule, dict) and rule.get("min_largest_extent_mm") == DIS_LESION_MIN_EXTENT_MM
            and rule.get("min_volume_mm3") == MIN_LESION_VOLUME_MM3)


def _dis_lesion_counts(binary: np.ndarray, voxel_spacing: tuple[float, float, float]) -> tuple[int, int]:
    """(qualifying, below size) 18-connected lesions of one region (RC-030 connectivity): a lesion qualifies when it
    has at least MIN_LESION_VOLUME_MM3 AND its largest extent is at least DIS_LESION_MIN_EXTENT_MM (RC-133). "Below
    size" counts the lesions of at least MIN_LESION_VOLUME_MM3 — the ones the lesion table and the per-region counts
    list — whose largest extent is under 3 mm; a component under the volume floor is noise, counted nowhere (as
    before this change)."""
    from scipy.ndimage import find_objects

    labeled_array, num_features = label_lesions(binary)  # RC-030: 18-connectivity
    if num_features == 0:
        return 0, 0
    voxel_vol_mm3 = float(np.prod(voxel_spacing))
    qualifying = below = 0
    for comp_id, sl in enumerate(find_objects(labeled_array), start=1):
        if sl is None:
            continue
        sub = labeled_array[sl] == comp_id
        idx = np.argwhere(sub) + np.array([s.start for s in sl])
        if idx.shape[0] * voxel_vol_mm3 < MIN_LESION_VOLUME_MM3:
            continue                                   # noise floor: not a lesion of the table, not counted
        if largest_extent_at_least(idx, voxel_spacing):
            qualifying += 1
        else:
            below += 1
    return qualifying, below


def analyze_lesions(
    mask_3d: np.ndarray,
    voxel_spacing: tuple[float, float, float],
    labels: Optional[dict[int, str]] = None,
) -> dict:
    """
    Analyze lesions in a 3D segmentation mask using connected components.

    Args:
        mask_3d: 3D numpy array (D, H, W) with label IDs (0=background).
        voxel_spacing: (dz, dy, dx) in mm.
        labels: Mapping of label_id -> label_name. Uses MAGNIMS defaults if None.

    Returns:
        Dict with lesions list, region summary, total burden, and size distribution.
    """
    # IEC 62304 Class C — Input validation (REQ-SAFE-005)
    if not isinstance(mask_3d, np.ndarray):
        raise ValueError("mask_3d must be a numpy ndarray")
    if mask_3d.ndim != 3:
        raise ValueError(f"mask_3d must be 3D, got {mask_3d.ndim}D")
    if voxel_spacing is not None:
        if not all(isinstance(v, (int, float)) and v > 0 for v in voxel_spacing):
            raise ValueError(f"voxel_spacing values must be positive, got {voxel_spacing}")

    try:
        from scipy.ndimage import label as cc_label, center_of_mass
    except ImportError:
        logger.error("scipy not available for connected component analysis")
        return {"error": "scipy not available", "lesions": [], "regions": {}}

    if labels is None:
        labels = MAGNIMS_REGIONS

    voxel_vol_mm3 = float(np.prod(voxel_spacing))
    lesions = []
    region_summary: dict[str, dict] = {}

    unique_labels = [lid for lid in np.unique(mask_3d) if lid > 0]

    for label_id in unique_labels:
        label_id = int(label_id)
        label_name = labels.get(label_id, f"Label {label_id}")

        # Binary mask for this label
        binary = (mask_3d == label_id).astype(np.uint8)

        # Connected components
        labeled_array, num_features = label_lesions(binary)  # RC-030: 18-connectivity

        if num_features == 0:
            continue

        # Compute centroids for all components at once
        component_ids = list(range(1, num_features + 1))
        centroids = center_of_mass(binary, labeled_array, component_ids)

        filtered_count = 0
        for comp_idx, centroid in zip(component_ids, centroids):
            comp_mask = labeled_array == comp_idx
            voxel_count = int(comp_mask.sum())
            volume_mm3 = voxel_count * voxel_vol_mm3

            # Skip noise components (consistent with ms_region_classifier.py)
            if volume_mm3 < MIN_LESION_VOLUME_MM3:
                continue

            filtered_count += 1

            # Bounding box
            coords = np.argwhere(comp_mask)
            z_min, y_min, x_min = coords.min(axis=0).tolist()
            z_max, y_max, x_max = coords.max(axis=0).tolist()

            # Size category
            if volume_mm3 < 100:
                size_cat = "small"
            elif volume_mm3 < 1000:
                size_cat = "medium"
            else:
                size_cat = "large"

            lesion_info = {
                "id": len(lesions) + 1,
                "label_id": label_id,
                "region": label_name,
                "voxel_count": voxel_count,
                "volume_mm3": round(volume_mm3, 2),
                "volume_ml": round(volume_mm3 / 1000, 4),
                "size_category": size_cat,
                "centroid": {
                    "z": round(float(centroid[0]), 1),
                    "y": round(float(centroid[1]), 1),
                    "x": round(float(centroid[2]), 1),
                },
                "bounding_box": {
                    "z_min": z_min, "z_max": z_max,
                    "y_min": y_min, "y_max": y_max,
                    "x_min": x_min, "x_max": x_max,
                },
            }
            lesions.append(lesion_info)

        # Region summary (use filtered count)
        total_region_voxels = int(binary.sum())
        region_summary[label_name] = {
            "label_id": label_id,
            "lesion_count": filtered_count,
            "total_voxels": total_region_voxels,
            "total_volume_mm3": round(total_region_voxels * voxel_vol_mm3, 2),
            "total_volume_ml": round(total_region_voxels * voxel_vol_mm3 / 1000, 4),
        }

    # Total burden
    total_annotated = int((mask_3d > 0).sum())
    total_burden_mm3 = total_annotated * voxel_vol_mm3

    # Size distribution
    size_dist = {"small": 0, "medium": 0, "large": 0}
    for les in lesions:
        size_dist[les["size_category"]] += 1

    # Sort lesions by volume (largest first)
    lesions.sort(key=lambda l: l["volume_mm3"], reverse=True)
    # Re-number
    for i, les in enumerate(lesions):
        les["id"] = i + 1

    return {
        "lesions": lesions,
        "total_count": len(lesions),
        "total_burden_mm3": round(total_burden_mm3, 2),
        "total_burden_ml": round(total_burden_mm3 / 1000, 4),
        "regions": region_summary,
        "size_distribution": size_dist,
        "unique_labels": [int(l) for l in unique_labels],
    }


# REQ-SAFE-064, RC-138 (HAZ-008; DRAFT — PENDING owner approval): the 2024 McDonald rule for people older than
# 50 years or with vascular comorbidities, vascular risk factors or migraine. Source (open, read): Solomon et al.,
# Neurology 2026 (PMC13528897), table 1: "Age >50, vascular comorbidities, vascular risk factors, or migraine" ->
# one of "CSF-restricted OCBs", "Intrathecal kappa free light chains index >=6.1", "Select 6 CVS" or ">=1 spinal cord
# lesion"; original: Montalban et al., Lancet Neurology 2025 (PMID 40975101). It is a requirement for the DIAGNOSIS: it
# does not change the definition of dissemination in space, and nothing below changes `dis_met_brain` or
# `dis_met_full`. The threshold is strictly MORE than 50 years (51 applies, 50 does not). The number of oligoclonal
# bands is not written (the source gives two different numbers); the text says "CSF-specific oligoclonal bands".
ADDITIONAL_EVIDENCE_AGE_THRESHOLD_YEARS = 50
ADDITIONAL_EVIDENCE_2024_NOTE = {
    # applies is True: the person is older than 50 years or the clinician entered vascular risk or migraine
    "applies": {
        "en": "This rule applies to this person: in people older than 50 years, or with vascular comorbidities, "
              "vascular risk factors or migraine, the 2024 McDonald criteria ask for additional evidence to support "
              "a diagnosis of MS: a spinal cord lesion, CSF-specific oligoclonal bands or a kappa free light chain "
              "index of at least 6.1, or the central vein sign (Select 6). This brain MRI count does not provide it.",
        "es": "Esta regla se aplica a esta persona: en personas mayores de 50 años, o con comorbilidades vasculares, "
              "factores de riesgo vascular o migraña, los criterios de McDonald 2024 piden pruebas adicionales que "
              "apoyen un diagnóstico de esclerosis múltiple: una lesión en la médula espinal, bandas oligoclonales "
              "específicas del LCR o un índice de cadenas ligeras libres kappa de al menos 6,1, o el signo de la vena "
              "central (Select 6). Este recuento en la RM cerebral no las aporta.",
        "de": "Diese Regel gilt für diese Person: Bei Menschen über 50 Jahren oder mit vaskulären Begleiterkrankungen, "
              "vaskulären Risikofaktoren oder Migräne verlangen die McDonald-Kriterien 2024 zusätzliche Befunde, die "
              "eine MS-Diagnose stützen: eine Läsion im Rückenmark, liquorspezifische oligoklonale Banden oder einen "
              "Kappa-Index freier Leichtketten von mindestens 6,1 oder das Zentralvenenzeichen (Select 6). Diese "
              "Zählung im Hirn-MRT liefert sie nicht.",
    },
    # applies is None: the age is not known (and no vascular risk was entered), or the age is 50 or less and the
    # vascular risk was not entered — the application says it could not be checked, it never stays silent
    "unknown": {
        "en": "Whether this rule applies could not be checked (age or vascular risk not known): in people older than "
              "50 years, or with vascular comorbidities, vascular risk factors or migraine, the 2024 McDonald criteria "
              "ask for additional evidence to support a diagnosis of MS: a spinal cord lesion, CSF-specific "
              "oligoclonal bands or a kappa free light chain index of at least 6.1, or the central vein sign "
              "(Select 6). This brain MRI count does not provide it.",
        "es": "No se pudo comprobar si esta regla se aplica (edad o riesgo vascular desconocidos): en personas mayores "
              "de 50 años, o con comorbilidades vasculares, factores de riesgo vascular o migraña, los criterios de "
              "McDonald 2024 piden pruebas adicionales que apoyen un diagnóstico de esclerosis múltiple: una lesión en "
              "la médula espinal, bandas oligoclonales específicas del LCR o un índice de cadenas ligeras libres kappa "
              "de al menos 6,1, o el signo de la vena central (Select 6). Este recuento en la RM cerebral no las aporta.",
        "de": "Ob diese Regel gilt, konnte nicht geprüft werden (Alter oder vaskuläres Risiko unbekannt): Bei Menschen "
              "über 50 Jahren oder mit vaskulären Begleiterkrankungen, vaskulären Risikofaktoren oder Migräne verlangen "
              "die McDonald-Kriterien 2024 zusätzliche Befunde, die eine MS-Diagnose stützen: eine Läsion im "
              "Rückenmark, liquorspezifische oligoklonale Banden oder einen Kappa-Index freier Leichtketten von "
              "mindestens 6,1 oder das Zentralvenenzeichen (Select 6). Diese Zählung im Hirn-MRT liefert sie nicht.",
    },
}
# What counts as this evidence among the clinician's entries: `cvs_positive` does not, because it is not recorded
# whether the central vein sign was read with the Select 6 method.
ADDITIONAL_EVIDENCE_2024_EVIDENCE_NOTE = {
    "en": "Counted as this evidence: a spinal cord lesion or a CSF-specific finding entered by the clinician. A central "
          "vein sign entered here is not counted: it is not recorded whether it was read with the Select 6 method.",
    "es": "Cuenta como esta prueba: una lesión en la médula espinal o un hallazgo específico del LCR introducidos por "
          "el clínico. Un signo de la vena central introducido aquí no cuenta: no consta si se leyó con el método "
          "Select 6.",
    "de": "Als dieser Befund zählt: eine Läsion im Rückenmark oder ein liquorspezifischer Befund, vom Kliniker "
          "eingetragen. Ein hier eingetragenes Zentralvenenzeichen zählt nicht: Es ist nicht festgehalten, ob es mit "
          "der Select-6-Methode gelesen wurde.",
}


def additional_evidence_2024(
    age_years: Optional[float] = None,
    vascular_risk_or_migraine: Optional[bool] = None,
    *,
    spinal_cord_involved: Optional[bool] = None,
    csf_specific: Optional[bool] = None,
    age_basis: Optional[str] = None,
) -> dict:
    """REQ-SAFE-064 / RC-138: the 2024 McDonald additional-evidence block (information for safety, never a diagnosis
    and never a change of the DIS computation).

    `applies`: True when the age is more than 50 years or vascular risk / migraine is True; False when the age is 50
    or less and vascular risk / migraine is False; None when it cannot be known. `evidence_supplied`: True when the
    clinician entered a spinal cord lesion or a CSF-specific finding; False when what was entered is False; None when
    nothing was entered (the central vein sign does not count: see ADDITIONAL_EVIDENCE_2024_EVIDENCE_NOTE).
    `age_basis` (set by the route): "study_date", "today" or "unknown"."""
    # IEC 62304 Class C — input validation (REQ-SAFE-005)
    if age_years is not None:
        if isinstance(age_years, bool) or not isinstance(age_years, (int, float)) or not np.isfinite(age_years) \
                or age_years < 0:
            raise ValueError(f"age_years must be a non-negative number or None, got {age_years!r}")
    for name, value in (("vascular_risk_or_migraine", vascular_risk_or_migraine),
                        ("spinal_cord_involved", spinal_cord_involved), ("csf_specific", csf_specific)):
        if value is not None and not isinstance(value, bool):
            raise ValueError(f"{name} must be True, False or None, got {value!r}")

    if vascular_risk_or_migraine is True or (age_years is not None
                                             and age_years > ADDITIONAL_EVIDENCE_AGE_THRESHOLD_YEARS):
        applies: Optional[bool] = True
    elif age_years is not None and vascular_risk_or_migraine is False:
        applies = False         # 50 or less, and the clinician entered no vascular risk and no migraine
    else:
        applies = None          # not known: never read as "does not apply"

    supplied = [v for v in (spinal_cord_involved, csf_specific) if v is not None]
    evidence_supplied: Optional[bool] = (True if any(v is True for v in supplied)
                                         else False if supplied else None)

    variant = {True: "applies", None: "unknown"}.get(applies)
    note_i18n = dict(ADDITIONAL_EVIDENCE_2024_NOTE[variant]) if variant else None
    return {
        "applies": applies,
        "age_years": age_years,
        "age_basis": age_basis,
        "age_threshold_years": ADDITIONAL_EVIDENCE_AGE_THRESHOLD_YEARS,
        "vascular_risk_or_migraine": vascular_risk_or_migraine,
        "evidence_supplied": evidence_supplied,
        "cvs_counted": False,
        "note": note_i18n["en"] if note_i18n else None,
        "note_i18n": note_i18n,
        "evidence_note": ADDITIONAL_EVIDENCE_2024_EVIDENCE_NOTE["en"],
        "evidence_note_i18n": dict(ADDITIONAL_EVIDENCE_2024_EVIDENCE_NOTE),
        "changes_dis": False,
        "source": "McDonald 2024 (Montalban et al., Lancet Neurology 2025); table 1 of Solomon et al., Neurology 2026",
    }


def compute_dis_criteria(
    mask_3d: np.ndarray,
    labels: Optional[dict[int, str]] = None,
    # RC-024 (CAPA-001 CA-5): required. The sentinel replaces the old
    # (1.0, 1.0, 1.0) default; omitting it now raises instead of assuming.
    voxel_spacing: tuple[float, float, float] = SPACING_REQUIRED,
    *,
    # 2024 McDonald external evidence the brain MRI cannot supply, provided by the
    # clinician from separate imaging / labs. None = not assessed (unchanged
    # behavior); True/False = evidence present/absent.
    spinal_cord_involved: Optional[bool] = None,
    optic_nerve_involved: Optional[bool] = None,
    # Supportive specificity markers (2024): central vein sign, paramagnetic rim
    # lesion, CSF-specific finding (oligoclonal bands or elevated kappa FLC).
    cvs_positive: Optional[bool] = None,
    prl_present: Optional[bool] = None,
    csf_specific: Optional[bool] = None,
    # REQ-SAFE-064 / RC-138: the person's age in completed years (None = not known) and the clinician's entry of
    # vascular comorbidities, vascular risk factors or migraine (None = not entered). They only fill the
    # `additional_evidence_2024` block; no DIS result depends on them.
    age_years: Optional[float] = None,
    vascular_risk_or_migraine: Optional[bool] = None,
) -> dict:
    """
    Evaluate McDonald 2024 Dissemination in Space (DIS) criteria.

    McDonald 2024 (Montalban et al., Lancet Neurology 2025) DIS requires
    typical MS lesions in ≥2 of 5 characteristic regions:
      1. Periventricular (label 1)
      2. Juxtacortical/cortical (label 2)
      3. Infratentorial (label 3)
      4. Spinal cord (separate imaging — supplied via spinal_cord_involved)
      5. Optic nerve (separate imaging — supplied via optic_nerve_involved)

    2024 revisions modeled here (as radiological DECISION SUPPORT, never a
    diagnosis — per CMSC guidance the tool must not assert "McDonald criteria
    met/not met"):
      - The optic nerve is a 5th topography.
      - When ≥4 of the 5 topographies are involved, dissemination in time may be
        waived (dit_waiver_supported) — clinical correlation required.
      - Central vein sign, paramagnetic rim lesions, and CSF-specific findings
        (OCB / elevated kappa FLC) provide supportive specificity.

    Deep White Matter (label 4) is NOT a DIS region per McDonald. The brain MRI
    supplies at most 3 of the 5 topographies; the other two come from the
    optional external-evidence flags above.

    Args:
        mask_3d: 3D numpy array (D, H, W) with MAGNIMS label IDs.
        labels: Mapping of label_id -> label_name.
        voxel_spacing: (dz, dy, dx) in mm — used for minimum volume filter.
        spinal_cord_involved / optic_nerve_involved: external topography evidence.
        cvs_positive / prl_present / csf_specific: supportive specificity markers.
        age_years / vascular_risk_or_migraine: only for the `additional_evidence_2024` block (RC-138).

    Returns:
        Dict with McDonald 2024 DIS assessment integrating brain regions and any
        supplied external evidence.
    """
    voxel_spacing = require_spacing(voxel_spacing, caller="compute_dis_criteria")
    # REQ-SAFE-064 / RC-138: built (and its inputs validated) first; added to the result unchanged at the end
    additional_evidence = additional_evidence_2024(
        age_years, vascular_risk_or_migraine,
        spinal_cord_involved=spinal_cord_involved, csf_specific=csf_specific)
    # IEC 62304 Class C — Input validation (REQ-SAFE-005)
    if not isinstance(mask_3d, np.ndarray):
        raise ValueError("mask_3d must be a numpy ndarray")
    if mask_3d.ndim != 3:
        raise ValueError(f"mask_3d must be 3D, got {mask_3d.ndim}D")
    if voxel_spacing is not None:
        if not all(isinstance(v, (int, float)) and v > 0 for v in voxel_spacing):
            raise ValueError(f"voxel_spacing values must be positive, got {voxel_spacing}")

    try:
        from scipy.ndimage import label as cc_label
    except ImportError:
        logger.error("scipy not available for DIS assessment")
        return {"error": "scipy not available"}

    if labels is None:
        labels = MAGNIMS_REGIONS

    voxel_vol_mm3 = float(np.prod(voxel_spacing))

    # Check each DIS brain region (PV, JC, IT). RC-133 (REQ-FUNC-121): a lesion counts when it has at least the
    # volume floor AND a largest extent of at least 3 mm (MAGNIMS 2021)
    region_presence = {}
    below_size_total = 0
    for region_id in sorted(DIS_BRAIN_REGIONS):
        region_name = labels.get(region_id, f"Label {region_id}")
        binary = (mask_3d == region_id).astype(np.uint8)
        total_voxels = int(binary.sum())

        qualifying_lesions, below_size = (_dis_lesion_counts(binary, voxel_spacing) if total_voxels > 0 else (0, 0))
        below_size_total += below_size

        region_presence[region_name] = {
            "label_id": region_id,
            "present": qualifying_lesions > 0,
            "voxel_count": total_voxels,
            "qualifying_lesion_count": qualifying_lesions,
            # RC-133: lesions of this region (at least the volume floor) under 3 mm in largest extent, which do not
            # count toward DIS — shown, never silently dropped
            "below_size_lesion_count": below_size,
        }

    brain_regions_with_lesions = sum(
        1 for r in region_presence.values() if r["present"]
    )
    dis_met_brain = brain_regions_with_lesions >= 2

    # DWM info (not a DIS region, but clinically relevant)
    dwm_voxels = int((mask_3d == 4).sum())
    dwm_lesion_count = 0
    if dwm_voxels > 0:
        dwm_binary = (mask_3d == 4).astype(np.uint8)
        dwm_labeled, dwm_features = label_lesions(dwm_binary)  # RC-030: 18-connectivity
        for comp_id in range(1, dwm_features + 1):
            comp_voxels = int((dwm_labeled == comp_id).sum())
            if comp_voxels * voxel_vol_mm3 >= MIN_LESION_VOLUME_MM3:
                dwm_lesion_count += 1

    # Additional info: active lesions (Gd+) and black holes
    unique_labels_set = set(int(l) for l in np.unique(mask_3d) if l > 0)
    has_active = 5 in unique_labels_set
    has_black_holes = 6 in unique_labels_set

    # --- 2024 five-topography integration --------------------------------------
    # Fold in any clinician-supplied external evidence. None = not assessed.
    spinal_counts = spinal_cord_involved is True
    optic_counts = optic_nerve_involved is True
    external_topographies = int(spinal_counts) + int(optic_counts)
    total_topographies_involved = min(
        brain_regions_with_lesions + external_topographies, DIS_TOTAL_REGIONS
    )
    dis_met_full = total_topographies_involved >= 2
    # 2024: with lesions in ≥4 of the 5 topographies, dissemination in time may be
    # waived. Radiological signal only — requires clinical correlation.
    dit_waiver_supported = total_topographies_involved >= 4

    supportive = {
        "central_vein_sign": cvs_positive,
        "paramagnetic_rim_lesion": prl_present,
        "csf_specific": csf_specific,  # OCB or elevated kappa FLC
    }
    specificity_marker_present = any(v is True for v in supportive.values())
    external_evidence_provided = any(
        v is not None for v in (
            spinal_cord_involved, optic_nerve_involved,
            cvs_positive, prl_present, csf_specific,
        )
    )

    return {
        "dis_met_brain": dis_met_brain,
        "dis_criteria_version": "McDonald 2024 (Montalban et al., Lancet Neurology 2025)",
        "brain_regions_with_lesions": brain_regions_with_lesions,
        "total_dis_regions": DIS_TOTAL_REGIONS,
        "brain_regions_evaluated": len(DIS_BRAIN_REGIONS),
        # Reflect whether external evidence was actually supplied (was hardcoded False).
        "spinal_cord_evaluated": spinal_cord_involved is not None,
        "optic_nerve_evaluated": optic_nerve_involved is not None,
        "spinal_cord_involved": spinal_cord_involved,
        "optic_nerve_involved": optic_nerve_involved,
        # 2024 five-topography assessment (integrates external evidence).
        "total_topographies_involved": total_topographies_involved,
        "dis_met_full": dis_met_full,
        "dit_waiver_supported": dit_waiver_supported,
        "supportive_specificity_markers": supportive,
        "specificity_marker_present": specificity_marker_present,
        "external_evidence_provided": external_evidence_provided,
        "decision_support_note": (
            "Radiological decision support only — NOT a diagnosis. Under the 2024 "
            "McDonald criteria, dissemination in time may be waived when ≥4 of the "
            "5 topographies are involved; central vein sign, paramagnetic rim "
            "lesions, and CSF-specific findings add specificity. Requires full "
            "clinical correlation by a neurologist."
        ),
        "note": (
            "Brain MRI supplies up to 3 of the 5 McDonald 2024 topographies "
            "(PV, JC, IT); spinal cord and optic nerve are supplied as external "
            "evidence when available."
        ),
        "region_details": region_presence,
        # RC-133 (REQ-FUNC-121): the size a lesion needs to count toward brain DIS, and how many components of the
        # three DIS regions were below it
        "lesion_size_rule": {
            "min_largest_extent_mm": DIS_LESION_MIN_EXTENT_MM,
            "min_volume_mm3": MIN_LESION_VOLUME_MM3,
            "largest_extent": "maximum distance between the centres of any two voxels of the lesion",
            "source": "MAGNIMS 2021 (lesion of at least 3 mm in its long axis)",
        },
        "below_size_lesion_count": below_size_total,
        # REQ-SAFE-064 / RC-138: the 2024 rule for people older than 50 years or with vascular risk or migraine —
        # information for safety; it changes no DIS result above
        "additional_evidence_2024": additional_evidence,
        "dwm_lesion_count": dwm_lesion_count,
        "dwm_voxels": dwm_voxels,
        "has_active_lesions": has_active,
        "has_black_holes": has_black_holes,
        "active_voxels": int((mask_3d == 5).sum()) if has_active else 0,
        "black_hole_voxels": int((mask_3d == 6).sum()) if has_black_holes else 0,
        # Legacy field for backwards compatibility
        "dis_met": dis_met_brain,
        "regions_with_lesions": brain_regions_with_lesions,
        "total_dis_regions_legacy": len(DIS_BRAIN_REGIONS),
    }
