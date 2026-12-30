"""Periventricular review zones (REQ-SAFE-065, RC-139) - a REVIEW AID, never a filter.

Source: the independent paper 1 study (manuscript, not peer reviewed; protocol v6; zone rule written post hoc, then
tested on open data new to the study under a plan timestamped before the images were downloaded: main criterion met, two
secondary criteria not met; public code posthoc/zones.py). In healthy adults younger than 50, 62% of the marks of one
tool (FLAMeS), and 44% in the independent controls, lay in two periventricular zones where FLAIR hyperintensity is a
recognized normal finding: the frontal horn caps and the posterior periventricular white matter (PRB-039).

This module only LABELS a lesion component that lies in one of those zones, so that the reviewing physician looks at it
before counting it. It never removes a lesion, never changes a region, a count, or a DIS result (HAZ-026: a true MS
lesion in a zone discounted by the reader; the label says "review", never "normal").

Geometry (identical to the study's frozen rule, posthoc/zones.py):
  t = position of the component's centre along its nearest lateral ventricle, in world y (anterior-posterior):
      (y_centre - y_post) / (y_ant - y_post), with y_post, y_ant = 1st and 99th percentiles of that ventricle's y;
  d = shortest distance (mm) from the component to that ventricle (component points subsampled to at most ~400,
      as in the study);
  frontal horn cap: t >= 0.85 and d <= 5 mm;  posterior periventricular zone: t <= 0.30 and d <= 12 mm.
"world" is scanner RAS space (affine of the image); "nearest ventricle" = the left (label 4) or right (label 43)
lateral ventricle with the smaller distance.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

LEFT_LATERAL_VENTRICLE, RIGHT_LATERAL_VENTRICLE = 4, 43
CAP_POSITION, CAP_DISTANCE_MM = 0.85, 5.0
POSTERIOR_POSITION, POSTERIOR_DISTANCE_MM = 0.30, 12.0
CAP, POSTERIOR = "frontal_horn_cap", "posterior_periventricular"
MIN_VENTRICLE_VOXELS = 50
STUDY = "Independent paper 1 (manuscript, not peer reviewed): automated MS lesion maps in healthy adults"


def _world(affine: np.ndarray, index_points: np.ndarray) -> np.ndarray:
    return (affine[:3, :3] @ index_points.T).T + affine[:3, 3]


def ventricles_from_labels(labels: np.ndarray, affine: np.ndarray) -> dict:
    """{label: (KD-tree of the ventricle's world points, y_post, y_ant)} for each lateral ventricle present."""
    if labels.ndim != 3 or affine.shape != (4, 4):
        raise ValueError("labels must be 3D and affine 4x4")
    out = {}
    for lab in (LEFT_LATERAL_VENTRICLE, RIGHT_LATERAL_VENTRICLE):
        pts = _world(affine, np.argwhere(labels == lab).astype(float))
        if len(pts) >= MIN_VENTRICLE_VOXELS:
            out[lab] = (cKDTree(pts), float(np.percentile(pts[:, 1], 1)), float(np.percentile(pts[:, 1], 99)))
    return out


def zone_of_points(index_points: np.ndarray, affine: np.ndarray, ventricles: dict) -> dict:
    """Zone of one lesion component given its voxel indices (N x 3, same grid as the ventricles)."""
    if not ventricles:
        return {"zone": None, "position": None, "distance_mm": None, "reason": "no lateral ventricle labels"}
    pts = _world(affine, np.asarray(index_points, dtype=float))
    centre = pts.mean(0)
    best = None
    for _, (tree, y_post, y_ant) in ventricles.items():
        d = float(tree.query(pts[:: max(1, len(pts) // 400)])[0].min())
        if best is None or d < best[0]:
            best = (d, (centre[1] - y_post) / (y_ant - y_post))
    d, t = best
    zone = CAP if (t >= CAP_POSITION and d <= CAP_DISTANCE_MM) else POSTERIOR if (t <= POSTERIOR_POSITION and d <= POSTERIOR_DISTANCE_MM) else None
    return {"zone": zone, "position": round(float(t), 4), "distance_mm": round(d, 2), "reason": None}


def zones_for_mask(labelled_components: np.ndarray, labels: np.ndarray, affine: np.ndarray) -> dict:
    """{component id: zone dict} for every component of a labelled lesion array on the grid of `labels`."""
    from scipy import ndimage
    if labelled_components.shape != labels.shape:
        raise ValueError("lesion components and labels must share the grid")
    vent = ventricles_from_labels(labels, affine)
    out = {}
    for number, box in enumerate(ndimage.find_objects(labelled_components), start=1):
        if box is None:
            continue
        vox = np.argwhere(labelled_components[box] == number) + [s.start for s in box]
        out[number] = zone_of_points(vox, affine, vent)
    return out


def internal_to_native_affine(native_affine: np.ndarray) -> np.ndarray:
    """World-from-index affine for the app's internal mask order (k, a0, a1) (RC-031): internal[k, a0, a1] =
    native[a0, a1, k], so internal index (k, a0, a1) maps to native index (a0, a1, k)."""
    perm = np.zeros((4, 4))
    perm[0, 1] = 1.0   # native a0 <- internal axis 1
    perm[1, 2] = 1.0   # native a1 <- internal axis 2
    perm[2, 0] = 1.0   # native k  <- internal axis 0
    perm[3, 3] = 1.0
    return np.asarray(native_affine, dtype=float) @ perm


# --- MNI template ventricles (atlas path) -------------------------------------------------------------------------
# Lateral ventricles (SynthSeg 2.0 labels 4 and 43) of the MNI152 2009c T1 template, segmented with SynthSeg 2.0
# (--robust, FreeSurfer 8.2.0, run mimics-x 2026-11-19); same 193x229x193 1-mm grid as the MSMask atlas. On an MNI-grid
# image these are the TEMPLATE's ventricles, not the patient's: an approximation, stated with every result.
MNI_VENTRICLES_FILE = "mni152_2009c_lateral_ventricles_synthseg.nii.gz"


def _mni_ventricles_path():
    from pathlib import Path
    for p in (Path("/app/data/msmask") / MNI_VENTRICLES_FILE,
              Path(__file__).resolve().parent.parent.parent / "data" / "msmask" / MNI_VENTRICLES_FILE):
        if p.exists():
            return p
    raise FileNotFoundError(MNI_VENTRICLES_FILE)


def template_ventricles_internal(native_affine: np.ndarray, native_shape) -> np.ndarray:
    """Template lateral-ventricle labels copied (nearest neighbour, world coordinates) onto an image grid, returned in
    the app's internal order (k, a0, a1)."""
    import nibabel as nib
    from scipy.ndimage import map_coordinates
    tpl = nib.load(str(_mni_ventricles_path()))
    to_tpl = np.linalg.inv(tpl.affine) @ np.asarray(native_affine, dtype=float)
    shape = tuple(int(s) for s in native_shape[:3])
    grid = np.indices(shape).reshape(3, -1).astype(np.float32)
    where = to_tpl[:3, :3] @ grid + to_tpl[:3, 3:]
    native = map_coordinates(np.asanyarray(tpl.dataobj), where, order=0, mode="constant", cval=0).reshape(shape)
    return np.transpose(native, (2, 0, 1))


# --- attach to a region-classification result ---------------------------------------------------------------------
NOTE = ("Review aid, not a filter: this lesion lies at a frontal horn cap or in the posterior periventricular white "
        "matter, where FLAIR hyperintensity is a recognized normal finding and where automated tools marked most of "
        "the components that met the brain DIS pattern in healthy adults (study below). Review it before counting it; "
        "periventricular MS lesions also occur here. Nothing was removed or recounted.")


def annotate_result(result: dict, lesion_mask: np.ndarray, labels_internal: np.ndarray, affine_internal: np.ndarray,
                    voxel_spacing, anatomy_source: str) -> dict:
    """Add `review_zone` to every lesion of a region-classification result and a `review_zones` summary.

    Lesions are re-derived exactly as the classifiers derive them (label_lesions, 18-connectivity; components under
    MIN_LESION_VOLUME_MM3 skipped; lesion_id in order), and each centroid is checked against the result's: on any
    mismatch nothing is attached (fail closed) and the reason is stated."""
    from app.services.lesion_metrics import MIN_LESION_VOLUME_MM3, label_lesions
    lesions = result.get("lesions") or []
    summary = {"study": STUDY, "anatomy": anatomy_source, "note": NOTE, "limits": {
        "frontal_horn_cap": {"position_min": CAP_POSITION, "distance_max_mm": CAP_DISTANCE_MM},
        "posterior_periventricular": {"position_max": POSTERIOR_POSITION, "distance_max_mm": POSTERIOR_DISTANCE_MM}},
        "counts": {CAP: 0, POSTERIOR: 0}, "applied": False, "reason": None}
    if labels_internal is None or labels_internal.shape != lesion_mask.shape:
        summary["reason"] = "no lateral-ventricle labels on this image's grid"
        result["review_zones"] = summary
        return result
    labelled, n = label_lesions((lesion_mask > 0).astype(np.uint8))
    vent = ventricles_from_labels(labels_internal, affine_internal)
    if not vent:
        summary["reason"] = "no lateral ventricle found in the anatomy"
        result["review_zones"] = summary
        return result
    vox_ml = float(np.prod(voxel_spacing))
    from scipy import ndimage
    found = []
    for number, box in enumerate(ndimage.find_objects(labelled), start=1):
        if box is None:
            continue
        vox = np.argwhere(labelled[box] == number) + [s.start for s in box]
        if len(vox) * vox_ml < MIN_LESION_VOLUME_MM3:
            continue
        found.append((vox, zone_of_points(vox, affine_internal, vent)))
    if len(found) != len(lesions):
        summary["reason"] = "lesion count differs from the classification; nothing attached"
        result["review_zones"] = summary
        return result
    for lesion, (vox, z) in zip(lesions, found):
        c = lesion.get("centroid") or {}
        centre = vox.mean(0)
        if c and not np.allclose([c.get("z"), c.get("y"), c.get("x")], np.round(centre, 1), atol=0.11):
            for l2 in lesions:
                l2.pop("review_zone", None)
            summary["reason"] = "lesion centroids differ from the classification; nothing attached"
            result["review_zones"] = summary
            return result
        lesion["review_zone"] = {"zone": z["zone"], "position": z["position"], "distance_mm": z["distance_mm"]}
        if z["zone"]:
            summary["counts"][z["zone"]] += 1
    summary["applied"] = True
    result["review_zones"] = summary
    return result
