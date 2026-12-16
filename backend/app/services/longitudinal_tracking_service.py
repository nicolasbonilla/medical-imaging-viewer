"""
Longitudinal Tracking Service.

Compares lesion masks between two timepoints to detect:
- NEW lesions (only in TP2)
- RESOLVED lesions (only in TP1)
- ENLARGED lesions (in both, TP2 > TP1 by >20%)
- SHRUNK lesions (in both, TP2 < TP1 by >20%)
- STABLE lesions (in both, change ≤20%)
Lesions are the same when their overlap covers >= 50 % of the smaller one (RC-153, PRB-036 F4); a group of several
TP1 lesions now one is flagged "confluent", one TP1 lesion now several "split" — classified by total volume.

Also computes a timeline of total burden across multiple timepoints.

@module services.longitudinal_tracking_service
"""

import numpy as np
from typing import Optional

from app.core.logging import get_logger

logger = get_logger(__name__)

# MAGNIMS / clinical-trial minimum for a COUNTABLE new T2 lesion: ~3 mm diameter.
# This is distinct from (and larger than) the 3 mm³ MSSEG noise floor — a real but
# sub-3mm speck is not a clinically-actionable new lesion. Candidates below this are
# still reported, flagged clinically_significant=False, and excluded from the
# activity/DIT candidate counts. A 3 mm sphere ≈ 14.14 mm³.
NEW_LESION_MIN_DIAMETER_MM = 3.0


def _sphere_volume_mm3(diameter_mm: float) -> float:
    return (4.0 / 3.0) * np.pi * (diameter_mm / 2.0) ** 3


# MAGNIMS region labels in the zone mask (LST-AI/Wiltgen 2024 convention).
_REGION_NAMES = {1: "Periventricular", 2: "Juxtacortical", 3: "Infratentorial", 4: "Deep White Matter"}


def _classify_region(zone_mask: Optional[np.ndarray], mask_indices: np.ndarray):
    """Assign a lesion component to a MAGNIMS region by its zone-mask overlap, using
    the LST-AI priority cascade IT > PV > JC else DWM (most-specific-first, matching
    ms_region_classifier). Returns (region_id, region_name) or (None, None) when no
    zone map is available or the component overlaps no labeled zone voxel."""
    if zone_mask is None or mask_indices is None or len(mask_indices) == 0:
        return None, None
    try:
        vals = zone_mask[mask_indices[:, 0], mask_indices[:, 1], mask_indices[:, 2]]
    except Exception:  # noqa: BLE001 — shape/index mismatch must not break the compare
        return None, None
    counts = {z: int((vals == z).sum()) for z in (1, 2, 3, 4)}
    counts = {z: c for z, c in counts.items() if c > 0}
    if not counts:
        return None, None
    region_id = next((z for z in (3, 1, 2) if counts.get(z)), 4)  # IT>PV>JC else DWM
    return region_id, _REGION_NAMES[region_id]


def _extract_components(mask_3d: np.ndarray, voxel_spacing: tuple[float, float, float]):
    """
    Extract connected components from a binary mask.
    Returns list of dicts with centroid, volume, and component mask indices.
    """
    try:
        from scipy.ndimage import center_of_mass
        from app.services.lesion_metrics import label_lesions, meets_min_volume
    except ImportError:
        logger.error("scipy required for longitudinal tracking")
        return []

    binary = (mask_3d > 0).astype(np.uint8)
    labeled, num = label_lesions(binary)  # RC-030: 18-connectivity (ISBI-2015/MSSEG-2016)
    if num == 0:
        return []

    voxel_vol = float(np.prod(voxel_spacing))
    components = []
    comp_ids = list(range(1, num + 1))
    centroids = center_of_mass(binary, labeled, comp_ids)

    for comp_id, centroid in zip(comp_ids, centroids):
        comp_mask = labeled == comp_id
        voxel_count = int(comp_mask.sum())
        # RC-030: drop sub-noise-floor specks (consistent with analyze_lesions /
        # compute_dis_criteria). This is the MSSEG-2016 evaluation floor, not a
        # validated new/enlarging-lesion threshold.
        if not meets_min_volume(voxel_count, voxel_vol):
            continue
        components.append({
            "id": comp_id,
            "centroid": (float(centroid[0]), float(centroid[1]), float(centroid[2])),
            "voxel_count": voxel_count,
            "volume_mm3": round(voxel_count * voxel_vol, 2),
            "mask_indices": np.argwhere(comp_mask),
        })

    return components


# RC-153 (REQ-SAFE-076, HAZ-007; PRB-036 F4): two lesions of the two visits are the same lesion when their overlap
# covers at least this fraction of the SMALLER one. The former rule (mutual-best IoU >= 0.3) made a lesion that grew
# four-fold (IoU = 1/4 when the old one lies inside the new one) a "resolved" lesion plus a "new" one, and dropped one
# side of every confluence or split as resolved or new.
MIN_OVERLAP_FRACTION_OF_SMALLER = 0.5


def _match_components(comps_a, comps_b, shape, min_overlap_fraction: float = MIN_OVERLAP_FRACTION_OF_SMALLER):
    """Group the lesions of the two visits by overlap.

    A TP1 lesion `a` and a TP2 lesion `b` are linked when |a ∩ b| >= min_overlap_fraction x min(|a|, |b|). The
    linked lesions form groups (connected components of the links):
      - one TP1 lesion, no TP2 lesion  -> resolved;   no TP1 lesion, one TP2 lesion -> new;
      - otherwise a matched group, classified afterwards by its TOTAL volume (enlarged / shrunk / stable) and flagged
        `confluent` (several TP1 lesions -> one TP2 region) and/or `split` (one TP1 lesion -> several TP2 ones).
    Returns (groups, resolved, new): each group is (tp1 components, tp2 components, voxels in common).
    """
    n, m = len(comps_a), len(comps_b)
    if n == 0 or m == 0:
        return [], list(comps_a), list(comps_b)

    lab_a = np.zeros(tuple(shape), dtype=np.int32)
    for i, ca in enumerate(comps_a):
        idx = ca["mask_indices"]
        lab_a[idx[:, 0], idx[:, 1], idx[:, 2]] = i + 1

    inter = {}                                   # (i, j) -> voxels in common
    for j, cb in enumerate(comps_b):
        idx = cb["mask_indices"]
        under = lab_a[idx[:, 0], idx[:, 1], idx[:, 2]]
        ids, counts = np.unique(under[under > 0], return_counts=True)
        for i1, c in zip(ids.tolist(), counts.tolist()):
            inter[(i1 - 1, j)] = int(c)

    parent = list(range(n + m))                  # union-find over TP1 (0..n-1) and TP2 (n..n+m-1)

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for (i, j), c in inter.items():
        smaller = min(comps_a[i]["voxel_count"], comps_b[j]["voxel_count"])
        if smaller and c >= min_overlap_fraction * smaller:
            parent[find(i)] = find(n + j)

    members = {}
    for x in range(n + m):
        members.setdefault(find(x), []).append(x)
    groups, resolved, new = [], [], []
    for xs in members.values():
        a_idx = [x for x in xs if x < n]
        b_idx = [x - n for x in xs if x >= n]
        if not b_idx:
            resolved.extend(comps_a[i] for i in a_idx)
        elif not a_idx:
            new.extend(comps_b[j] for j in b_idx)
        else:
            common = sum(inter.get((i, j), 0) for i in a_idx for j in b_idx)
            groups.append(([comps_a[i] for i in a_idx], [comps_b[j] for j in b_idx], common))
    groups.sort(key=lambda g: min(c["id"] for c in g[1]))
    return groups, resolved, new


def _weighted_centroid(comps):
    total = float(sum(c["voxel_count"] for c in comps))
    return tuple(sum(c["centroid"][k] * c["voxel_count"] for c in comps) / total for k in range(3))


def compare_timepoints(
    mask_tp1: np.ndarray,
    mask_tp2: np.ndarray,
    voxel_spacing: tuple[float, float, float],
    min_overlap_fraction: float = MIN_OVERLAP_FRACTION_OF_SMALLER,
    change_threshold: float = 0.20,
    zone_mask: Optional[np.ndarray] = None,
) -> dict:
    """
    Compare lesion masks from two timepoints.

    Args:
        mask_tp1: 3D mask from earlier timepoint (D, H, W).
        mask_tp2: 3D mask from later timepoint (D, H, W).
        voxel_spacing: (dz, dy, dx) in mm.
        min_overlap_fraction: Overlap, as a fraction of the smaller lesion, that makes two lesions the same one
            (RC-153; see _match_components).
        change_threshold: Volume change fraction to classify as enlarged/shrunk.

    Returns:
        Dict with lesion changes, summary stats, and delta burden.

    Raises:
        ValueError: If mask shapes don't match.
    """
    if mask_tp1.shape != mask_tp2.shape:
        raise ValueError(f"Mask shapes must match: {mask_tp1.shape} vs {mask_tp2.shape}")

    # Region stratification only when the zone mask is on the SAME grid as the masks
    # (fail-closed — a mismatched zone map would mis-assign regions).
    if zone_mask is not None and tuple(zone_mask.shape) != tuple(mask_tp1.shape):
        logger.warning("Zone mask grid %s != mask grid %s; region stratification disabled",
                       zone_mask.shape, mask_tp1.shape)
        zone_mask = None

    voxel_vol = float(np.prod(voxel_spacing))

    comps_a = _extract_components(mask_tp1, voxel_spacing)
    comps_b = _extract_components(mask_tp2, voxel_spacing)

    groups, resolved, new_lesions = _match_components(comps_a, comps_b, mask_tp1.shape, min_overlap_fraction)

    changes = []

    # Matched groups: classified by their TOTAL volume (enlarged / shrunk / stable), then flagged confluent / split
    for group_a, group_b, common in groups:
        vol_a = round(sum(c["volume_mm3"] for c in group_a), 2)
        vol_b = round(sum(c["volume_mm3"] for c in group_b), 2)
        vox_a = sum(c["voxel_count"] for c in group_a)
        vox_b = sum(c["voxel_count"] for c in group_b)
        union = vox_a + vox_b - common
        iou = common / union if union else 0.0
        centroid_b = _weighted_centroid(group_b)
        b_indices = np.concatenate([c["mask_indices"] for c in group_b])
        delta = vol_b - vol_a
        pct = (delta / vol_a * 100) if vol_a > 0 else 0.0

        if pct > change_threshold * 100:
            status = "enlarged"
        elif pct < -change_threshold * 100:
            status = "shrunk"
        else:
            status = "stable"

        region_id, region_name = _classify_region(zone_mask, b_indices)
        changes.append({
            "centroid_z": round(centroid_b[0], 1),
            "centroid_y": round(centroid_b[1], 1),
            "centroid_x": round(centroid_b[2], 1),
            "volume_tp1_mm3": vol_a,
            "volume_tp2_mm3": vol_b,
            "volume_tp1_ml": round(vol_a / 1000, 4),
            "volume_tp2_ml": round(vol_b / 1000, 4),
            "change_mm3": round(delta, 2),
            "change_percent": round(pct, 1),
            "status": status,
            "iou": round(iou, 3),
            "overlap_fraction_of_smaller": round(common / min(vox_a, vox_b), 3) if min(vox_a, vox_b) else 0.0,
            # RC-153: several TP1 lesions now one TP2 region (confluent) / one TP1 lesion now several (split).
            "confluent": len(group_a) > 1,
            "split": len(group_b) > 1,
            "lesions_tp1": len(group_a),
            "lesions_tp2": len(group_b),
            "region_id": region_id,
            "region_name": region_name,
        })

    # New lesions
    new_min_volume = _sphere_volume_mm3(NEW_LESION_MIN_DIAMETER_MM)
    for cb in new_lesions:
        region_id, region_name = _classify_region(zone_mask, cb["mask_indices"])
        changes.append({
            "centroid_z": round(cb["centroid"][0], 1),
            "centroid_y": round(cb["centroid"][1], 1),
            "centroid_x": round(cb["centroid"][2], 1),
            "volume_tp1_mm3": 0,
            "volume_tp2_mm3": cb["volume_mm3"],
            "volume_tp1_ml": 0,
            "volume_tp2_ml": round(cb["volume_mm3"] / 1000, 4),
            "change_mm3": cb["volume_mm3"],
            "change_percent": 100.0,
            "status": "new",
            "iou": 0,
            # MAGNIMS clinical size gate: only ≥3 mm-diameter new lesions are
            # clinically countable (below = likely non-actionable / subthreshold).
            "clinically_significant": bool(cb["volume_mm3"] >= new_min_volume),
            "region_id": region_id,
            "region_name": region_name,
        })

    # Resolved lesions
    for ca in resolved:
        region_id, region_name = _classify_region(zone_mask, ca["mask_indices"])
        changes.append({
            "centroid_z": round(ca["centroid"][0], 1),
            "centroid_y": round(ca["centroid"][1], 1),
            "centroid_x": round(ca["centroid"][2], 1),
            "volume_tp1_mm3": ca["volume_mm3"],
            "volume_tp2_mm3": 0,
            "volume_tp1_ml": round(ca["volume_mm3"] / 1000, 4),
            "volume_tp2_ml": 0,
            "change_mm3": -ca["volume_mm3"],
            "change_percent": -100.0,
            "status": "resolved",
            "iou": 0,
            "region_id": region_id,
            "region_name": region_name,
        })

    # Summary
    burden_tp1 = int((mask_tp1 > 0).sum()) * voxel_vol
    burden_tp2 = int((mask_tp2 > 0).sum()) * voxel_vol
    burden_delta = burden_tp2 - burden_tp1
    burden_pct = (burden_delta / burden_tp1 * 100) if burden_tp1 > 0 else (100.0 if burden_tp2 > 0 else 0.0)

    status_counts = {"new": 0, "resolved": 0, "enlarged": 0, "shrunk": 0, "stable": 0}
    for c in changes:
        status_counts[c["status"]] += 1

    # MAGNIMS activity / DIT CANDIDATE signals (never findings). MAGNIMS-CMSC-NAIMS 2021
    # (Wattjes et al., Lancet Neurol 2021): "New and/or enlarging (active) T2 lesions are a
    # reliable marker of active inflammatory disease" — ONE is enough; McDonald: a new T2
    # lesion on follow-up supports dissemination in time. CAPA-008 erratum: this used ">=2
    # new/enlarging" and attributed it to MAGNIMS; ">=2" is the Canadian treatment-change
    # threshold, not the definition of activity, and it hid a single new or enlarging
    # candidate. We count only clinically-significant (>=3 mm) new lesions. These are CANDIDATE
    # flags — the route stamps registration_verified=False + adjudication_required,
    # and the report builder is barred from asserting DIT/active disease. They exist
    # to surface "worth a radiologist's attention", not to diagnose.
    new_significant = sum(
        1 for c in changes if c["status"] == "new" and c.get("clinically_significant")
    )
    enlarging = status_counts["enlarged"]

    # MAGNIMS region stratification (PV/JC/IT/DWM) of NEW + ENLARGING candidates —
    # what icobrain/Pixyl/NeuroQuant report by McDonald region. Only when a zone map
    # was supplied; None otherwise. Counts are clinically-significant new + enlarging.
    region_stratification = None
    if zone_mask is not None:
        region_stratification = {name: {"new": 0, "enlarging": 0}
                                 for name in _REGION_NAMES.values()}
        region_stratification["Unassigned"] = {"new": 0, "enlarging": 0}
        for c in changes:
            key = c.get("region_name") or "Unassigned"
            if c["status"] == "new" and c.get("clinically_significant"):
                region_stratification[key]["new"] += 1
            elif c["status"] == "enlarged":
                region_stratification[key]["enlarging"] += 1

    return {
        "changes": changes,
        "total_lesions_tp1": len(comps_a),
        "total_lesions_tp2": len(comps_b),
        "burden_tp1_mm3": round(burden_tp1, 2),
        "burden_tp2_mm3": round(burden_tp2, 2),
        "burden_tp1_ml": round(burden_tp1 / 1000, 4),
        "burden_tp2_ml": round(burden_tp2 / 1000, 4),
        "burden_delta_mm3": round(burden_delta, 2),
        "burden_delta_percent": round(burden_pct, 1),
        "status_counts": status_counts,
        # RC-153 (PRB-036 F4): the matching rule and the groups that are not one-to-one.
        "match_rule": {"min_overlap_fraction_of_smaller": float(min_overlap_fraction)},
        "confluent_count": sum(1 for c in changes if c.get("confluent")),
        "split_count": sum(1 for c in changes if c.get("split")),
        # Clinical candidate signals (advisory — see above).
        "new_lesion_min_diameter_mm": NEW_LESION_MIN_DIAMETER_MM,
        "new_clinically_significant_count": new_significant,
        "enlarging_count": enlarging,
        "dit_candidate": new_significant >= 1,
        "activity_candidate": (new_significant + enlarging) >= 1,
        "region_stratification": region_stratification,
    }
