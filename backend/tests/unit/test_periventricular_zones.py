"""REQ-SAFE-065 / RC-139: periventricular review zones (review aid). Synthetic phantoms with a known answer."""
import numpy as np
import pytest
from scipy import ndimage

from app.services import periventricular_zones as Z


def phantom():
    """1-mm RAS grid, 60 (x) x 100 (y, posterior->anterior) x 40 (z). Lateral ventricles: x 20-24 (left, 4) and
    36-40 (right, 43), y 20-79, z 18-22."""
    labels = np.zeros((60, 100, 40), np.int16)
    labels[20:25, 20:80, 18:23] = Z.LEFT_LATERAL_VENTRICLE
    labels[36:41, 20:80, 18:23] = Z.RIGHT_LATERAL_VENTRICLE
    return labels, np.eye(4)


def blob(shape, centre, r=2):
    g = np.indices(shape)
    return (sum((g[i] - centre[i]) ** 2 for i in range(3)) <= r * r)


def test_rc139_cap_posterior_and_body():
    labels, A = phantom()
    vent = Z.ventricles_from_labels(labels, A)
    assert set(vent) == {4, 43}
    cap = np.argwhere(blob(labels.shape, (22, 82, 20)))          # just in front of the left anterior tip
    post = np.argwhere(blob(labels.shape, (22, 15, 20)))         # just behind the posterior tip
    body = np.argwhere(blob(labels.shape, (17, 50, 20)))         # beside the middle of the ventricle
    far_front = np.argwhere(blob(labels.shape, (22, 95, 32)))    # anterior but far (> 5 mm)
    assert Z.zone_of_points(cap, A, vent)["zone"] == Z.CAP
    assert Z.zone_of_points(post, A, vent)["zone"] == Z.POSTERIOR
    assert Z.zone_of_points(body, A, vent)["zone"] is None
    assert Z.zone_of_points(far_front, A, vent)["zone"] is None


def test_rc139_limits_are_the_study_limits():
    assert (Z.CAP_POSITION, Z.CAP_DISTANCE_MM, Z.POSTERIOR_POSITION, Z.POSTERIOR_DISTANCE_MM) == (0.85, 5.0, 0.30, 12.0)


def test_rc139_orientation_follows_the_affine():
    """A posterior-anterior flip in the affine (LPS-like) must flip the zones: geometry is read in world y."""
    labels, A = phantom()
    flipped = A.copy(); flipped[1, 1] = -1.0; flipped[1, 3] = 99.0
    vent = Z.ventricles_from_labels(labels, flipped)
    cap_index = np.argwhere(blob(labels.shape, (22, 82, 20)))  # anterior in index space, posterior in world
    assert Z.zone_of_points(cap_index, flipped, vent)["zone"] == Z.POSTERIOR


def test_rc139_no_ventricles_gives_no_label_and_a_reason():
    labels, A = phantom()
    labels[:] = 0
    out = Z.zone_of_points(np.argwhere(blob(labels.shape, (22, 82, 20))), A, Z.ventricles_from_labels(labels, A))
    assert out["zone"] is None and out["reason"]


def test_rc139_zones_for_mask_never_changes_inputs():
    labels, A = phantom()
    lesions = blob(labels.shape, (22, 82, 20)) | blob(labels.shape, (22, 15, 20)) | blob(labels.shape, (17, 50, 20))
    comp, n = ndimage.label(lesions)
    before = (comp.copy(), labels.copy())
    out = Z.zones_for_mask(comp, labels, A)
    assert np.array_equal(comp, before[0]) and np.array_equal(labels, before[1])
    assert len(out) == n == 3
    assert sorted(str(v["zone"]) for v in out.values()) == sorted([Z.CAP, Z.POSTERIOR, "None"])


def test_rc139_internal_order_affine():
    """Internal mask (k, a0, a1) = native (a0, a1, k) transposed (2, 0, 1) (RC-031)."""
    native = np.diag([2.0, 3.0, 5.0, 1.0]); native[:3, 3] = (10, 20, 30)
    internal = Z.internal_to_native_affine(native)
    k, a0, a1 = 4, 6, 7
    world_internal = internal @ np.array([k, a0, a1, 1.0])
    world_native = native @ np.array([a0, a1, k, 1.0])
    assert np.allclose(world_internal, world_native)


def test_rc139_grid_mismatch_is_refused():
    labels, A = phantom()
    with pytest.raises(ValueError):
        Z.zones_for_mask(np.zeros((2, 2, 2), int), labels, A)


def _parcellation_phantom():
    """Internal-order (k, a0, a1) parcellation with lateral ventricles, cortex and white matter, and a native affine."""
    labels, _ = phantom()                                # native (x, y, z) = (a0, a1, k), 1 mm RAS
    labels = labels.copy()
    labels[labels == 0] = 2                              # white matter everywhere else
    labels[:3, :, :] = 3; labels[-3:, :, :] = 42         # a little cortex at the sides
    return np.transpose(labels, (2, 0, 1)), np.eye(4)


def test_rc139_annotate_result_with_the_app_classifier_changes_nothing_but_labels():
    from app.services.ms_region_classifier import classify_lesions_with_parcellation
    labels_internal, native_affine = _parcellation_phantom()
    native_lesions = blob((60, 100, 40), (22, 82, 20)) | blob((60, 100, 40), (22, 15, 20)) | blob((60, 100, 40), (17, 50, 20))
    lesions_internal = np.transpose(native_lesions.astype(np.uint8), (2, 0, 1))
    result = classify_lesions_with_parcellation(lesions_internal, labels_internal, (1.0, 1.0, 1.0))
    regions_before = [(l["lesion_id"], l["region"], l["volume_mm3"]) for l in result["lesions"]]
    summary_before = dict(result["classification_summary"])
    out = Z.annotate_result(result, lesions_internal, labels_internal, Z.internal_to_native_affine(native_affine),
                            (1.0, 1.0, 1.0), "test parcellation")
    assert out["review_zones"]["applied"] is True
    assert [(l["lesion_id"], l["region"], l["volume_mm3"]) for l in out["lesions"]] == regions_before
    assert out["classification_summary"] == summary_before
    assert sorted(str(l["review_zone"]["zone"]) for l in out["lesions"]) == sorted([Z.CAP, Z.POSTERIOR, "None"])
    assert out["review_zones"]["counts"] == {Z.CAP: 1, Z.POSTERIOR: 1}


def test_rc139_annotate_result_fails_closed_on_a_mismatch():
    labels_internal, native_affine = _parcellation_phantom()
    lesions_internal = np.transpose(blob((60, 100, 40), (22, 82, 20)).astype(np.uint8), (2, 0, 1))
    fake = {"lesions": [{"lesion_id": 1, "centroid": {"z": 0.0, "y": 0.0, "x": 0.0}}]}   # wrong centroid
    out = Z.annotate_result(fake, lesions_internal, labels_internal, np.eye(4), (1.0, 1.0, 1.0), "t")
    assert out["review_zones"]["applied"] is False and "review_zone" not in out["lesions"][0]
    out = Z.annotate_result({"lesions": []}, lesions_internal, None, np.eye(4), (1.0, 1.0, 1.0), "t")
    assert out["review_zones"]["applied"] is False and out["review_zones"]["reason"]


def test_rc139_annotate_result_fails_closed_on_a_lesion_count_mismatch():
    """Added by PRB-038 (its negative control found the count check untested): a result with another number of
    lesions than the mask gets no zone at all, even for lesions without a centroid to compare."""
    labels_internal, _ = _parcellation_phantom()
    lesions_internal = np.transpose(blob((60, 100, 40), (22, 82, 20)).astype(np.uint8), (2, 0, 1))
    fake = {"lesions": [{"lesion_id": 1}, {"lesion_id": 2}]}   # two lesions listed, one in the mask
    out = Z.annotate_result(fake, lesions_internal, labels_internal, np.eye(4), (1.0, 1.0, 1.0), "t")
    assert out["review_zones"]["applied"] is False and out["review_zones"]["reason"]
    assert all("review_zone" not in l for l in out["lesions"])


def test_rc139_template_ventricles_land_on_an_mni_grid():
    import nibabel as nib
    tpl = nib.load(str(Z._mni_ventricles_path()))
    internal = Z.template_ventricles_internal(tpl.affine, tpl.shape)
    native = np.asanyarray(tpl.dataobj)
    assert internal.shape == (tpl.shape[2], tpl.shape[0], tpl.shape[1])
    assert np.array_equal(np.transpose(internal, (1, 2, 0)), native)
