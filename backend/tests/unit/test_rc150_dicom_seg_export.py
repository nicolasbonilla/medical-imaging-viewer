"""RC-150 (REQ-SAFE-073, HAZ-011, HAZ-006; PRB-036 F1): no DICOM-SEG with a broken colour or an invented geometry.

Before the fix:
- the label colour was written to RecommendedDisplayCIELabValue (US) as [L, r - 128, b - 128]: not CIELab, and negative
  for any colour with red or blue below 128 — the default red included — so `save_dicom` raised and the export route
  answered 500 for nearly every segmentation (the existing tests built the dataset but never WROTE it);
- when a file could be written, its geometry was invented: new Study/Series/Frame-of-Reference UIDs, identity
  orientation, 1 mm pixels, positions [0, 0, k], an empty PatientID, rows/columns in NIfTI order.
Now the colour is real DICOM CIELab (0..65535), the builder refuses to place a segmentation without the source series
geometry, and the route answers 501 with a clear reason (the viewer shows it).
"""
import numpy as np
import pydicom
import pytest

from app.utils import dicom_utils as du
from tests.unit.prb036_helpers import make_service, seed_saved, prb036_client  # noqa: F401  (fixture)


def _lab(hex_colour):
    return du.dicom_cielab_from_hex(hex_colour)


@pytest.mark.unit
def test_rc150_colour_is_dicom_cielab_in_range():
    """Reference CIELab (D65) values: red L 53.24 a 80.09 b 67.20; white L 100 a 0 b 0; black L 0 a 0 b 0."""
    def enc(l, a, b):
        return [round(l * 65535 / 100), round((a + 128) * 65535 / 255), round((b + 128) * 65535 / 255)]

    for got, want in ((_lab("#FF0000"), enc(53.24, 80.09, 67.20)), (_lab("#FFFFFF"), enc(100, 0, 0)),
                      (_lab("#000000"), enc(0, 0, 0)), (_lab("#00FF00"), enc(87.73, -86.18, 83.18))):
        assert all(abs(g - w) <= 40 for g, w in zip(got, want)), (got, want)   # 40/65535 ~ 0.06 L* / 0.16 a*
    for r in range(0, 256, 51):
        for g in range(0, 256, 51):
            for b in range(0, 256, 51):
                assert all(0 <= v <= 65535 for v in _lab(f"#{r:02X}{g:02X}{b:02X}"))


@pytest.mark.unit
def test_rc150_unreadable_colour_is_refused_not_guessed():
    for bad in ("red", "#FF00", "#GG0000", "", None):
        with pytest.raises((ValueError, TypeError)):
            du.dicom_cielab_from_hex(bad)


@pytest.mark.unit
def test_rc150_the_file_is_written_and_reads_back(tmp_path):
    """The step the former tests never ran: WRITING the DICOM-SEG (default red and green labels, the colours that
    made save_dicom fail), then reading it back."""
    mask = np.zeros((3, 8, 9), dtype=np.uint8)
    mask[1, 2:4, 2:5] = 1
    mask[2, 5:7, 1:3] = 2
    labels = [{"id": 1, "name": "PV", "color": "#FF0000"}, {"id": 2, "name": "JC", "color": "#00FF00"}]
    ds = du.create_dicom_seg(mask, labels, allow_placeholder_geometry=True)
    path = tmp_path / "seg.dcm"
    du.save_dicom(ds, str(path))
    back = pydicom.dcmread(str(path))
    assert back.SOPClassUID == du.SEGMENTATION_STORAGE_UID
    assert [list(s.RecommendedDisplayCIELabValue) for s in back.SegmentSequence] == [_lab("#FF0000"), _lab("#00FF00")]
    assert int(back.NumberOfFrames) == 3 * 2


@pytest.mark.unit
def test_rc150_no_dicom_seg_without_the_source_geometry():
    """The builder never places a segmentation at invented coordinates unless a test asks for the placeholder."""
    mask = np.zeros((2, 4, 4), dtype=np.uint8)
    with pytest.raises(du.DicomSegGeometryUnavailableError):
        du.create_dicom_seg(mask, [{"id": 1, "name": "L", "color": "#FF0000"}])


@pytest.mark.unit
def test_rc150_export_route_answers_501_with_the_reason(prb036_client, tmp_path, monkeypatch):
    svc = make_service(tmp_path)
    seed_saved(svc)
    called = []
    monkeypatch.setattr(du, "create_dicom_seg", lambda *a, **k: called.append(1))
    r = prb036_client(svc).get("/api/v1/segmentation/seg-1/export/dicom-seg")
    assert r.status_code == 501, r.text[:300]
    message = r.json()["error"]["message"]
    assert "not available" in message and "position, orientation and pixel spacing" in message
    assert called == []                                    # nothing was built
    assert r.headers.get("content-type", "").startswith("application/json")
