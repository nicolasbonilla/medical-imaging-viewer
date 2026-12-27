"""PRB-043 (RC-171, REQ-SAFE-088; HAZ-007, HAZ-008, HAZ-028): a reading of the central vein or of the paramagnetic rim
stays with the lesion it was made on and with the person who made it.

The lesion table is numbered by the region classification in raster order. A reading was stored with that number only, and
the page sent every reading again at each change:
  - a lesion drawn or erased moves the numbers, so after the next classification a reading was shown on another lesion;
  - a reading whose number no longer existed was not shown, and still counted in the summary;
  - every reading was signed by whoever changed one, and values a page had read earlier replaced those of another reader;
  - the page numbered the same lesion in two ways, and one lesion read again silenced the notice of all the others.

Pure functions, and the real routes with the real SegmentationService on an in-memory store. Offline (PRB-002).
"""
import numpy as np
import pytest

from app.models.schemas import SegmentationMetadata
from app.services import dis_review_gate as gate
from app.services import lesion_readings as readings
from app.services.lesion_analysis_service import analyze_lesions
from app.services.ms_region_classifier import (
    classify_from_zone_mask, classify_lesions_geometric, classify_lesions_with_parcellation,
)
from tests.unit.prb036_helpers import make_service, prb036_client, seed_saved  # noqa: F401  (fixture)
from tests.unit.test_prb003_dis_requires_confirmed_segmentation import _run, ms_server  # noqa: F401  (fixture)

URL = "/api/v1/segmentation/seg-1"
A, B, C = (slice(2, 4), slice(3, 6), slice(3, 6)), (slice(6, 8), slice(12, 15), slice(12, 15)), (0, 9, 9)


def _mask(*lesions, shape=(10, 20, 20)):
    m = np.zeros(shape, dtype=np.uint8)
    for where in lesions:
        m[where] = 1
    return m


def _random_mask(seed):
    rng = np.random.default_rng(seed)
    m = np.zeros((24, 40, 40), dtype=np.uint8)
    for _ in range(14):
        z, y, x = rng.integers(1, 20), rng.integers(1, 34), rng.integers(1, 34)
        a, b, c = rng.integers(1, 5, 3)
        m[z:z + a, y:y + b, x:x + c] = 1
    return m


# ------------------------------------------------------------------ the lesions, numbered as the table numbers them
def _table(result):
    return [(d["lesion_id"], d["voxel_count"]) for d in result["lesions"]]


def _by_parcellation(mask):
    parcellation = np.full(mask.shape, 2, dtype=np.int32)
    parcellation[:, :8], parcellation[10:14, 18:22, 18:22] = 3, 4
    return classify_lesions_with_parcellation(mask, parcellation, voxel_spacing=(1.0, 1.0, 1.0))


def _by_zones(mask):
    zones = np.ones(mask.shape, dtype=np.uint8)
    zones[:, 20:] = 2
    return classify_from_zone_mask(mask, zones, voxel_spacing=(1.0, 1.0, 1.0))


@pytest.mark.unit
@pytest.mark.parametrize("classify", [lambda m: classify_lesions_geometric(m, voxel_spacing=(1.0, 1.0, 1.0)),
                                      _by_parcellation, _by_zones], ids=["geometric", "parcellation", "zones"])
@pytest.mark.parametrize("order", ["C", "F"])
def test_rc171_the_lesions_are_numbered_as_the_table_of_every_classification(classify, order):
    """Also when the classification removed the lesions below the minimum size, and whatever the memory order."""
    removed = 0
    for seed in range(6):
        mask = np.array(_random_mask(seed), order=order)
        result = classify(mask)
        found = readings.lesions(result["classified_mask"])
        assert _table(result) == [(lesion["lesion_id"], lesion["voxels"]) for lesion in found]
        removed += int((mask > 0).sum()) > int((result["classified_mask"] > 0).sum())
        # and each number is the same lesion, not only one of the same size
        for detail, lesion in zip(result["lesions"], found):
            one = np.zeros_like(mask)
            z, y, x = (int(round(detail["centroid"][axis])) for axis in "zyx")
            from app.services.lesion_metrics import label_lesions
            components, _ = label_lesions(result["classified_mask"] > 0)
            if components[z, y, x]:
                one[components == components[z, y, x]] = 1
                assert readings.lesions(one)[0]["sha256"] == lesion["sha256"]
    assert removed, "no seed has a lesion below the minimum size: the case is not tested"


@pytest.mark.unit
def test_rc171_a_lesion_is_the_same_only_with_the_same_voxels():
    first, second = readings.lesions(_mask(A, B))
    assert (first["lesion_id"], first["voxels"], second["lesion_id"]) == (1, 18, 2)
    assert readings.lesions(_mask(A, B) * 3) == [first, second]                     # whatever its region
    moved = readings.lesions(_mask(C, A, B))
    assert [lesion["sha256"] for lesion in moved[1:]] == [first["sha256"], second["sha256"]]   # numbers move, lesions do not
    edited = _mask(A, B)
    edited[2, 6, 3] = 1
    assert readings.lesions(edited)[0]["sha256"] != first["sha256"]
    assert readings.lesions(_mask(A, B, shape=(10, 20, 21)))[0]["sha256"] != first["sha256"]   # another grid
    assert readings.lesions(_mask()) == []


@pytest.mark.unit
@pytest.mark.parametrize("classify", [lambda m: classify_lesions_geometric(m, voxel_spacing=(1.0, 1.0, 1.0)),
                                      _by_parcellation, _by_zones], ids=["geometric", "parcellation", "zones"])
@pytest.mark.parametrize("seed", range(6))
def test_rc171_every_lesion_of_the_classification_is_one_row_of_the_lesion_table(classify, seed):
    """The page shows one number per lesion, the one of the lesion table (by volume), and finds its row by its voxels and
    its centre (frontend/src/utils/lesionPairs.ts): both tables have to measure the same lesions the same way."""
    def measures(lesions):
        return [(les["voxel_count"], *(les["centroid"][axis] for axis in "zyx")) for les in lesions]

    result = classify(_random_mask(seed))
    table = analyze_lesions(result["classified_mask"], (1.0, 1.0, 1.0), None)["lesions"]
    assert len(table) > 3 and len(set(measures(table))) == len(table)
    assert sorted(measures(table)) == sorted(measures(result["lesions"]))
    assert [les["id"] for les in table] == list(range(1, len(table) + 1))


# --------------------------------------------------------------------------------------------- what is recorded
def _read(stored, given, mask, reader="u-1", now="T1", **over):
    """(what is stored after the reading, what its history gains)"""
    here, waiting, ended = readings.record(stored, given, readings.lesions(mask), reader, now, **over)
    return [*here, *waiting], ended


def _cvs(some):
    return [(r["lesion_id"], r["cvs_status"]) for r in some]


@pytest.mark.unit
def test_rc171_only_what_changes_is_signed_by_who_changes_it():
    stored, ended = _read(None, [{"lesion_id": 1, "cvs_status": "positive"}, {"lesion_id": 2, "cvs_status": "negative"}],
                          _mask(A, B), "u-1", "T1")
    assert ended == [] and [r["cvs_status_by"] for r in stored] == ["u-1", "u-1"]
    # another reader reads the rim of lesion 2; the page also sends what it already showed
    stored, ended = _read(stored, [{"lesion_id": 1, "cvs_status": "positive", "prl_status": None},
                                   {"lesion_id": 2, "cvs_status": "negative", "prl_status": "positive"}],
                          _mask(A, B), "u-2", "T2")
    one, two = stored
    assert (one["cvs_status_by"], one["annotated_by"], one["annotated_at"]) == ("u-1", "u-1", "T1")
    assert (two["cvs_status_by"], two["cvs_status_at"], two["prl_status_by"], two["prl_status_at"]) == (
        "u-1", "T1", "u-2", "T2")
    assert [(e["lesion_id"], e["prl_status"], e["ended_by"], e["ended_at"], e["reason"]) for e in ended] == [
        (2, None, "u-2", "T2", "read_again")]


@pytest.mark.unit
def test_rc171_a_field_that_is_not_given_is_not_changed_and_one_given_empty_is_withdrawn():
    stored, _ = _read(None, [{"lesion_id": 1, "cvs_status": "positive", "prl_status": "negative", "notes": "clear"}],
                      _mask(A))
    stored, _ = _read(stored, [{"lesion_id": 1, "cvs_status": "indeterminate"}], _mask(A), "u-2")
    assert (stored[0]["cvs_status"], stored[0]["prl_status"], stored[0]["notes"]) == ("indeterminate", "negative", "clear")
    stored, ended = _read(stored, [{"lesion_id": 1, "cvs_status": None, "prl_status": None, "notes": None}], _mask(A), "u-3")
    assert stored == [] and ended[0]["cvs_status"] == "indeterminate" and ended[0]["ended_by"] == "u-3"


@pytest.mark.unit
def test_rc171_a_reading_whose_lesion_changed_waits_and_is_not_put_on_another_lesion():
    stored, _ = _read(None, [{"lesion_id": 1, "cvs_status": "positive"}, {"lesion_id": 2, "cvs_status": "negative"}],
                      _mask(A, B))
    now = _mask(C, B)                                                       # A erased, C drawn: B is still number 2
    here, others = readings.of_these_lesions(stored, readings.lesions(now))
    assert [(r["lesion_id"], r["cvs_status"]) for r in here] == [(2, "negative")]
    assert [r["cvs_status"] for r in others] == ["positive"]
    stored, ended = _read(stored, [{"lesion_id": 1, "prl_status": "positive"}], now, "u-2", "T2")
    here, waiting = readings.of_these_lesions(stored, readings.lesions(now))
    assert [(r["lesion_id"], r["cvs_status"], r["prl_status"]) for r in here] == [(1, None, "positive"), (2, "negative", None)]
    assert [(r["cvs_status"], r["cvs_status_by"]) for r in waiting] == [("positive", "u-1")] and ended == []
    # the erased lesion is drawn again as it was: its reading is there, and the one of the lesion erased now waits
    here, waiting = readings.of_these_lesions(stored, readings.lesions(_mask(A, B)))
    assert _cvs(here) == [(1, "positive"), (2, "negative")] and [r["prl_status"] for r in waiting] == ["positive"]


@pytest.mark.unit
def test_rc171_the_readings_that_wait_end_when_a_person_puts_them_aside():
    stored, _ = _read(None, [{"lesion_id": 1, "cvs_status": "positive"}, {"lesion_id": 2, "cvs_status": "negative"}],
                      _mask(A, B))
    stored, ended = _read(stored, [], _mask(C, B), "u-2", "T2", put_aside=True)
    assert _cvs(stored) == [(2, "negative")]                    # the one whose lesion is there stays
    assert [(e["cvs_status"], e["cvs_status_by"], e["ended_by"], e["ended_at"], e["reason"]) for e in ended] == [
        ("positive", "u-1", "u-2", "T2", "put_aside")]


@pytest.mark.unit
def test_rc171_the_readings_that_wait_have_a_limit_and_the_oldest_go_to_the_history():
    many = [{"lesion_id": 1, "lesion_sha256": f"{i:064x}", "cvs_status": "positive"} for i in range(readings.HISTORY_CAP + 3)]
    stored, ended = _read(many, [{"lesion_id": 1, "cvs_status": "negative"}], _mask(A))
    assert len(stored) == readings.HISTORY_CAP + 1 and stored[1:] == many[3:]
    assert [e["lesion_sha256"] for e in ended] == [r["lesion_sha256"] for r in many[:3]]


@pytest.mark.unit
def test_rc171_a_reading_stored_with_its_number_only_is_never_put_on_a_lesion():
    before = [{"lesion_id": 1, "cvs_status": "positive", "prl_status": None, "annotated_by": "u-0"}]
    here, others = readings.of_these_lesions(before, readings.lesions(_mask(A, B)))
    assert here == [] and others == before
    assert readings.of_these_lesions(None, []) == ([], []) and readings.of_these_lesions(["x"], []) == ([], [])


@pytest.mark.unit
def test_rc171_the_history_keeps_the_most_recent():
    assert len(readings.capped([{"n": i} for i in range(500)])) == readings.HISTORY_CAP
    assert readings.capped([{"n": i} for i in range(500)])[-1] == {"n": 499}


# ----------------------------------------------------------------------------------------------- what is shown
def _analysis(mask, stored, **over):
    return {"classification": {"classified_lesion_footprint_sha256": gate.footprint_sha256(mask)},
            "lesion_annotations": stored, "cvs_summary": {"stale": True}, "prl_summary": {"stale": True}, **over}


@pytest.mark.unit
def test_rc171_shown_with_the_numbers_of_the_table_and_counted_again():
    stored, _ = _read(None, [{"lesion_id": 1, "cvs_status": "positive"}, {"lesion_id": 2, "prl_status": "positive"}],
                      _mask(A, B))
    now = _mask(C, A)                                                       # A is number 2 now, B was erased
    shown = readings.for_this_mask(_analysis(now, stored), now)
    assert [(r["lesion_id"], r["cvs_status"]) for r in shown["lesion_annotations"]] == [(2, "positive")]
    assert shown["readings_waiting"] == 1
    assert shown["cvs_summary"]["cvs_positive"] == 1 and shown["prl_summary"]["prl_positive"] == 0


@pytest.mark.unit
def test_rc171_nothing_is_shown_while_the_table_is_of_other_lesions():
    stored, _ = _read(None, [{"lesion_id": 1, "cvs_status": "positive"}], _mask(A, B))
    nothing = {"lesion_annotations": [], "readings_waiting": 1, "cvs_summary": None, "prl_summary": None}
    assert readings.for_this_mask(_analysis(_mask(A, B), stored), _mask(C, A, B)) == nothing      # drawn since
    assert readings.for_this_mask(_analysis(_mask(A, B), stored, classification=None), _mask(A, B)) == nothing
    assert readings.for_this_mask(_analysis(_mask(A, B), stored), None) == nothing
    assert readings.for_this_mask({}, _mask(A)) == {} and readings.for_this_mask(None, _mask(A)) == {}


@pytest.mark.unit
def test_rc171_the_metadata_of_an_answer_carries_no_history_and_the_stored_one_is_not_touched():
    stored, _ = _read(None, [{"lesion_id": 1, "cvs_status": "positive"}], _mask(A))
    data = _analysis(_mask(A), stored, lesion_annotations_history=[{"lesion_id": 9}], zone_map_seg_id="z")
    metadata = SegmentationMetadata(file_id="f", labels=[], analysis_data=data)
    shown = readings.metadata_for_this_mask(metadata, _mask(A)).analysis_data
    assert "lesion_annotations_history" not in shown and shown["zone_map_seg_id"] == "z" and shown["readings_waiting"] == 0
    assert shown["cvs_summary"]["cvs_positive"] == 1
    assert metadata.analysis_data == data                                   # what is stored stays as it was
    only_history = SegmentationMetadata(file_id="f", labels=[], analysis_data={"lesion_annotations_history": [{}]})
    assert readings.metadata_for_this_mask(only_history, _mask(A)).analysis_data == {}
    without = SegmentationMetadata(file_id="f", labels=[], analysis_data={"zone_map_seg_id": "z"})
    assert readings.metadata_for_this_mask(without, _mask(A)) is without


# ------------------------------------------------------------------------- through the routes, as the page uses them
@pytest.fixture
def page(prb036_client, tmp_path, monkeypatch):  # noqa: F811
    """One stored segmentation with lesions A and B, and what the page does with it."""
    import app.api.routes.segmentation_regions as regions_route
    monkeypatch.setattr(regions_route, "prepare_geometric_image", lambda affine, native, shape: np.ones(shape, np.uint8))
    service = make_service(tmp_path)
    seed_saved(service)
    monkeypatch.setattr(service, "list_segmentations", lambda file_id=None, file_ids=None: [], raising=False)

    class Page:
        def __init__(self):
            self.service, self.client = service, prb036_client(service)

        def draw(self, mask):
            import struct
            generation = service.gcs_bucket.store["segmentations/seg-1/masks.nii.gz"][0]
            r = self.client.put(f"{URL}/mask/binary", headers={"If-Match": str(generation)},
                                content=struct.pack("<III", *mask.shape) + np.ascontiguousarray(mask).tobytes())
            assert r.status_code == 200, r.text[:300]

        def classify(self):
            r = self.client.post(f"{URL}/classify-regions", json={"method": "geometric"})
            assert r.status_code == 200, r.text[:300]
            self.table = r.json()
            return self.table

        def read(self, *given, **over):
            return self.client.post(f"{URL}/lesion-annotations", json={
                "lesion_footprint_sha256": self.table["classified_lesion_footprint_sha256"],
                "annotations": list(given), **over})

        def opened(self):
            r = self.client.get(URL)
            assert r.status_code == 200, r.text[:300]
            return r.json()["metadata"]["analysis_data"]

        def stored(self):
            return service.db.docs["seg-1"]["analysis_data"]
    return Page()


@pytest.mark.unit
def test_rc171_after_a_lesion_is_drawn_the_reading_follows_its_lesion(page):
    """The failure of PRB-043: the reading of lesion 1 was then shown on another lesion."""
    page.draw(_mask(A, B))
    assert [d["voxel_count"] for d in page.classify()["lesions"]] == [18, 18]
    r = page.read({"lesion_id": 1, "cvs_status": "positive"})
    assert r.status_code == 200, r.text[:300]
    assert [(x["lesion_id"], x["cvs_status"]) for x in r.json()["lesion_annotations"]] == [(1, "positive")]
    assert [(x["lesion_id"], x["cvs_status"]) for x in page.opened()["lesion_annotations"]] == [(1, "positive")]

    drawn = _mask(A, B)
    drawn[0:2, 14:17, 3:6] = 1                                              # not touching A; it will be number 1
    page.draw(drawn)
    before = page.opened()                                                  # not classified yet: no number is right
    assert before["lesion_annotations"] == [] and before["readings_waiting"] == 1 and before["cvs_summary"] is None

    table = page.classify()
    assert len(table["lesions"]) == 3
    for answer in (table, page.opened()):
        assert [(x["lesion_id"], x["cvs_status"]) for x in answer["lesion_annotations"]] == [(2, "positive")]
        assert answer["readings_waiting"] == 0 and answer["cvs_summary"]["cvs_positive"] == 1


@pytest.mark.unit
def test_rc171_one_lesion_read_again_does_not_silence_the_others(page):
    page.draw(_mask(A, B))
    page.classify()
    assert page.read({"lesion_id": 1, "cvs_status": "positive"}, {"lesion_id": 2, "cvs_status": "positive"}).status_code == 200
    grown = _mask(A, B)
    grown[4, 3, 3] = grown[8, 12, 12] = 1                                   # one voxel more in each
    page.draw(grown)
    assert page.classify()["readings_waiting"] == 2
    r = page.read({"lesion_id": 1, "cvs_status": "positive"})
    assert r.status_code == 200 and _cvs(r.json()["lesion_annotations"]) == [(1, "positive")]
    assert r.json()["readings_waiting"] == 2                                # the notice stays
    shown = page.opened()
    assert shown["readings_waiting"] == 2 and shown["cvs_summary"]["cvs_positive"] == 1
    assert "lesion_annotations_history" not in page.stored() or not page.stored()["lesion_annotations_history"]

    assert page.read().status_code == 400 and page.read(put_aside_waiting="yes").status_code == 400
    r = page.read(put_aside_waiting=True)
    assert r.status_code == 200, r.text[:300]
    assert r.json()["readings_waiting"] == 0 and _cvs(r.json()["lesion_annotations"]) == [(1, "positive")]
    assert [(e["cvs_status"], e["reason"], e["ended_by"]) for e in page.stored()["lesion_annotations_history"]] == [
        ("positive", "put_aside", "u-1")] * 2
    assert page.opened()["readings_waiting"] == 0


@pytest.mark.unit
def test_rc171_a_lesion_drawn_again_as_it_was_has_its_reading_again(page):
    page.draw(_mask(A, B))
    page.classify()
    assert page.read({"lesion_id": 1, "cvs_status": "positive"}).status_code == 200
    page.draw(_mask(B))                                                     # erased, and another lesion read meanwhile
    page.classify()
    assert page.read({"lesion_id": 1, "cvs_status": "negative"}).json()["readings_waiting"] == 1
    page.draw(_mask(A, B))
    assert page.classify()["readings_waiting"] == 0
    assert _cvs(page.opened()["lesion_annotations"]) == [(1, "positive"), (2, "negative")]


@pytest.mark.unit
def test_rc171_a_reading_for_a_table_of_other_lesions_is_refused(page):
    page.draw(_mask(A, B))
    page.classify()
    drawn = _mask(A, B)
    drawn[0:2, 14:17, 3:6] = 1
    page.draw(drawn)
    for sent in ({}, {"lesion_footprint_sha256": None}, {"lesion_footprint_sha256": "0" * 64}):   # an earlier page, too
        r = page.read({"lesion_id": 1, "cvs_status": "positive"}, **sent)
        assert r.status_code == 409 and "Nothing was saved" in r.text, (sent, r.text[:300])
    assert "lesion_annotations" not in page.stored()
    page.classify()
    r = page.read({"lesion_id": 4, "cvs_status": "positive"})
    assert r.status_code == 400 and "no lesion with that number" in r.text
    r = page.read({"lesion_id": 0, "cvs_status": "positive"})
    assert r.status_code == 400
    assert "lesion_annotations" not in page.stored()


@pytest.mark.unit
def test_rc171_what_is_stored_says_which_lesion_who_and_what_was_before(page):
    page.draw(_mask(A, B))
    page.classify()
    assert page.read({"lesion_id": 2, "cvs_status": "positive"}).status_code == 200
    r = page.read({"lesion_id": 2, "cvs_status": "negative"})
    assert r.status_code == 200
    kept, = page.stored()["lesion_annotations"]
    assert kept["lesion_sha256"] == readings.lesions(_mask(A, B))[1]["sha256"] and kept["lesion_voxels"] == 18
    assert kept["cvs_status"] == "negative" and kept["cvs_status_by"] == kept["annotated_by"]
    assert [e["cvs_status"] for e in page.stored()["lesion_annotations_history"]] == ["positive"]
    assert "lesion_annotations_history" not in r.json() and "lesion_annotations_history" not in page.opened()
    assert page.stored()["cvs_summary"]["cvs_negative"] == 1


@pytest.mark.unit
def test_rc171_the_record_of_the_classification_does_not_hold_the_readings(page):
    page.draw(_mask(A, B))
    page.classify()
    assert page.read({"lesion_id": 1, "cvs_status": "positive"}).status_code == 200
    page.classify()
    assert "lesion_annotations" not in page.stored()["classification"]
    assert page.stored()["lesion_annotations"][0]["cvs_status"] == "positive"


@pytest.mark.unit
@pytest.mark.parametrize("waiting", [0, 2])
def test_rc171_the_assistant_is_told_of_the_readings_that_are_not_counted(ms_server, monkeypatch, waiting):  # noqa: F811
    async def api_get(path, params=None):
        if path.endswith("/dis-assessment"):
            return {"evaluation_status": "not_evaluated"}
        if path.endswith("/lesion-analysis"):
            return {"total_count": 2, "lesions": []}
        return {"metadata": {"analysis_data": {"cvs_summary": None, "prl_summary": None, "readings_waiting": waiting}}}
    monkeypatch.setattr(ms_server, "api_get", api_get)
    out = _run(ms_server.summarize_dis_items("seg-1"))
    assert out["clinician_recorded_cvs"] is None
    if waiting:
        assert out["clinician_readings_not_counted"].startswith("2 stored central vein")
    else:
        assert "clinician_readings_not_counted" not in out
