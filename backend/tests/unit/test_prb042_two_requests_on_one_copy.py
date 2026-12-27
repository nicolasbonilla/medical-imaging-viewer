"""PRB-042 (RC-170, REQ-SAFE-074; HAZ-007, HAZ-011, HAZ-028): two requests on the SAME copy of a segmentation.

A route that reads the image of the study waits for seconds, and the server attends other requests meanwhile. What was
read before the wait is not what is stored after it:
  - the lesion analysis and the DIS assessment put back the entries as they were, without a reading recorded meanwhile:
    the reading, answered as saved, was not shown, and the next save erased it from the stored document;
  - the region classification stored the regions of the drawing it began with over one saved, and answered as saved,
    meanwhile;
  - of two people confirming the same AI draft, or the same regions, at once, both were told that it was recorded, with one
    signature stored.

The real application and the real SegmentationService on an in-memory store; the download of the image waits until the
other request has been answered. Offline (PRB-002).
"""
import asyncio
import struct

import httpx
import numpy as np
import pytest
from fastapi import Request

import app.api.routes.segmentation as seg_routes
import app.api.routes.segmentation_analysis as an_routes
import app.api.routes.segmentation_regions as regions_route
import app.security.resource_access as ra
from app.core import container
from app.main import app
from app.models.schemas import AIProvenance, ClinicianReview, SegmentationMetadata
from app.security import get_current_active_user
from app.services import dis_review_gate as gate
from tests.unit.prb036_helpers import (
    D, FILE, H, LABELS, W, SourceStorage, lesion_mask, make_service, seed_saved, source_nifti_bytes, user,
)

URL = "/api/v1/segmentation/seg-1"


class SlowImage(SourceStorage):
    """The image of the study. `hold()`: every download waits for `release()`; `waiting` says that one has begun."""

    def __init__(self):
        super().__init__()
        self._gate, self.waiting, self.downloads = None, asyncio.Event(), 0

    def hold(self):
        self._gate, self.waiting, self.downloads = asyncio.Event(), asyncio.Event(), 0

    def release(self):
        self._gate.set()
        self._gate = None

    async def download_file(self, bucket, file_id):
        if self._gate is not None:
            held = self._gate
            self.downloads += 1
            self.waiting.set()
            await held.wait()
        return source_nifti_bytes(self.zooms)


@pytest.fixture
def two(tmp_path, monkeypatch):
    """`run(story)`: what happens on one server with the stored segmentation seg-1 (two lesions), as `story` tells it."""
    async def allow(*a, **k):
        return None

    async def no_age(*a, **k):
        return None, "unknown"

    def who(request: Request):
        name = request.headers.get("x-who", "u-1")
        return user().model_copy(update={"id": name, "username": name})

    for module, name in ((seg_routes, "require_imaging_access"), (seg_routes, "authorize_file_scope"),
                         (an_routes, "authorize_mask_specs")):
        monkeypatch.setattr(module, name, allow)
    for module in (an_routes, regions_route):
        monkeypatch.setattr(module, "patient_age_for_dis", no_age)
    for name in ("_seg_patient_service", "_seg_care_team_service"):
        monkeypatch.setattr(seg_routes, name, lambda: None)
    monkeypatch.setattr(regions_route, "prepare_geometric_image", lambda affine, native, shape: np.ones(shape, np.uint8))
    service = make_service(tmp_path)
    seed_saved(service)
    monkeypatch.setattr(service, "list_segmentations", lambda file_id=None, file_ids=None: [], raising=False)

    class Two:
        def __init__(self):
            self.service, self.image, self.http = service, None, None

        def stored(self):
            return service.db.docs["seg-1"]

        def stored_readings(self):
            return [(r["lesion_id"], r["cvs_status"]) for r in self.stored()["analysis_data"].get("lesion_annotations", [])]

        def stored_mask(self):
            """What is durably stored, read by a server that has nothing in memory."""
            other = make_service(tmp_path, bucket=service.gcs_bucket, db=service.db)
            return other.get_current("seg-1")["masks_3d"]

        async def save(self, mask):
            generation = service.gcs_bucket.store["segmentations/seg-1/masks.nii.gz"][0]
            return await self.http.put(f"{URL}/mask/binary", headers={"If-Match": str(generation)},
                                       content=struct.pack("<III", *mask.shape) + np.ascontiguousarray(mask).tobytes())

        async def classify(self):
            return await self.http.post(f"{URL}/classify-regions", json={"method": "geometric"})

        async def read(self, table, lesion, cvs):
            r = await self.http.post(f"{URL}/lesion-annotations", json={
                "lesion_footprint_sha256": table["classified_lesion_footprint_sha256"],
                "annotations": [{"lesion_id": lesion, "cvs_status": cvs}]})
            assert r.status_code == 200, r.text[:300]
            return r.json()

        async def while_it_waits(self, request, *others):
            """`request` begins and waits for the image; `others` are answered; then the image arrives."""
            self.image.hold()
            first = asyncio.create_task(request)
            await asyncio.wait_for(self.image.waiting.wait(), 10)
            answers = [await other for other in others]
            self.image.release()
            return (await asyncio.wait_for(first, 10), *answers)

        def run(self, story):
            async def tell():
                self.image = SlowImage()
                app.dependency_overrides[container.get_segmentation_service] = lambda: service
                app.dependency_overrides[container.get_storage_service] = lambda: self.image
                app.dependency_overrides[get_current_active_user] = who
                app.dependency_overrides[ra.require_segmentation_access] = lambda: None
                transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
                async with httpx.AsyncClient(transport=transport, base_url="http://testserver", timeout=20) as self.http:
                    await story(self)
            loop = asyncio.new_event_loop()        # never asyncio.run(): it removes the loop that later tests share
            try:
                loop.run_until_complete(asyncio.wait_for(tell(), 30))
            finally:
                loop.close()

    yield Two()
    app.dependency_overrides.clear()


def _confirmation(service, regions=None):
    """What the page sends to confirm the stored mask; `regions`: the regions the DIS card shows, all lesions typical."""
    entry = service.get_current("seg-1")
    body = {"mask_sha256": service.mask_sha256(entry["masks_3d"]), "displayed_image_file_id": FILE,
            "drawn_labels_sha256": gate.drawn_labels_sha256(gate.stored_labels(entry["metadata"].labels))}
    return body if regions is None else {
        **body, "geometric_regions_reviewed_sha256": regions.get("geometric_regions_sha256"),
        "typical_lesions": [lesion["first_voxel"] for lesion in regions["dis_lesions"]], "regions_without_typical_lesion": []}


# ------------------------------------------------------------------ a reading answered as saved is not erased
@pytest.mark.unit
def test_rc170_prb042_a_reading_recorded_while_the_lesions_are_measured_stays(two):
    async def story(it):
        table = (await it.classify()).json()
        drawn = it.service.get_current("seg-1")["masks_3d"].copy()
        drawn[6:8][drawn[6:8] > 0] = 2                      # one region corrected by hand: the lesions are the same
        assert (await it.save(drawn)).status_code == 200
        analysis, _ = await it.while_it_waits(it.http.get(f"{URL}/lesion-analysis"), it.read(table, 1, "positive"))
        assert analysis.status_code == 200 and len(analysis.json()["lesions"]) == 2
        shown = (await it.http.get(URL)).json()["metadata"]["analysis_data"]
        assert [(r["lesion_id"], r["cvs_status"]) for r in shown["lesion_annotations"]] == [(1, "positive")]
        assert (await it.save(drawn)).status_code == 200    # this erased it from the stored document
        assert it.stored_readings() == [(1, "positive")]
        assert it.stored()["analysis_data"]["lesion_analysis"]["total_count"] == 2
    two.run(story)


@pytest.mark.unit
def test_rc170_prb042_a_reading_recorded_while_the_dis_is_assessed_stays(two):
    async def story(it):
        table = (await it.classify()).json()
        regions = (await it.http.get(f"{URL}/dis-assessment")).json()["regions"]
        confirmed = await it.http.post(f"{URL}/review/confirm", json=_confirmation(it.service, regions))
        assert confirmed.status_code == 200, confirmed.text[:300]
        dis, _ = await it.while_it_waits(it.http.get(f"{URL}/dis-assessment"), it.read(table, 1, "positive"))
        assert dis.status_code == 200 and dis.json()["evaluation_status"] == "evaluated"
        await it.read(table, 2, "negative")                 # this erased the first one
        assert it.stored_readings() == [(1, "positive"), (2, "negative")]
    two.run(story)


# ------------------------------------------------------------- a drawing answered as saved is not replaced
def _with_a_new_lesion():
    mask = lesion_mask()
    mask[8:10, 3:7, 14:18] = 1
    return mask


@pytest.mark.unit
def test_rc170_prb042_a_drawing_saved_while_its_regions_are_classified_is_kept(two):
    async def story(it):
        drawn = _with_a_new_lesion()
        classified, saved = await it.while_it_waits(it.classify(), it.save(drawn))
        assert saved.status_code == 200 and saved.json()["durable"] is True
        assert classified.status_code == 409 and "saved again while its regions were being classified" in classified.text
        assert np.array_equal(it.stored_mask(), drawn)
        assert "classification" not in (it.stored().get("analysis_data") or {})
        assert (await it.classify()).status_code == 200     # and the regions of what was saved can be classified
        assert np.array_equal(it.stored_mask() > 0, drawn > 0)
    two.run(story)


@pytest.mark.unit
def test_rc170_prb042_a_drawing_saved_on_another_server_while_its_regions_are_classified_is_kept(two, tmp_path):
    async def story(it):
        drawn = _with_a_new_lesion()
        other = make_service(tmp_path, bucket=it.service.gcs_bucket, db=it.service.db)

        async def saved_there_and_opened_here():
            other.get_current("seg-1")["masks_3d"] = drawn
            assert other.persist("seg-1") == "gcs"
            return await it.http.get(URL)                   # this server loads it: another copy
        classified, opened = await it.while_it_waits(it.classify(), saved_there_and_opened_here())
        assert opened.status_code == 200
        assert classified.status_code == 409, "the regions of the earlier drawing were answered as stored"
        assert np.array_equal(it.stored_mask(), drawn)
    two.run(story)


@pytest.mark.unit
def test_rc170_prb042_a_drawing_saved_on_another_server_that_this_one_has_not_loaded_is_kept_and_said(two, tmp_path):
    async def story(it):
        drawn = _with_a_new_lesion()
        other = make_service(tmp_path, bucket=it.service.gcs_bucket, db=it.service.db)

        async def saved_there():
            other.get_current("seg-1")["masks_3d"] = drawn
            assert other.persist("seg-1") == "gcs"
        classified, _ = await it.while_it_waits(it.classify(), saved_there())
        assert classified.status_code == 409 and "saved again while its regions were being classified" in classified.text
        assert "seg-1" not in it.service.segmentations_cache      # the copy with the regions of the earlier drawing is gone
        assert np.array_equal(it.stored_mask(), drawn)
        assert "classification" not in (it.stored().get("analysis_data") or {})
        assert (await it.classify()).status_code == 200
        assert np.array_equal(it.stored_mask() > 0, drawn > 0)
    two.run(story)


# ------------------------------------------------------------------------- one signature is not put over another
def _as_ai_draft(service):
    draft = AIProvenance(model_name="FLAMeS", model_version="v1", model_sha256="a" * 64, fold=0,
                         source_checkpoint_sha256="b" * 64, pipeline_version="p1", runtime="test",
                         generated_at="2026-12-26T00:00:00Z", lesion_count=2, annotated_voxels=36, sequence_evidence="header")
    service.segmentations_cache["seg-1"] = {
        "metadata": SegmentationMetadata(file_id=FILE, labels=LABELS, ai_provenance=draft),
        "masks_3d": lesion_mask(), "image_shape": (H, W, D), "source_format": "nifti"}
    assert service.persist("seg-1", force=True) == "gcs"


@pytest.mark.unit
def test_rc170_prb042_of_two_confirmations_of_an_ai_draft_at_once_one_is_recorded_and_the_other_refused(two):
    async def story(it):
        _as_ai_draft(it.service)
        body = _confirmation(it.service)

        async def confirm(name):
            return await it.http.post(f"{URL}/ai-review/confirm", json=body, headers={"x-who": name})
        it.image.hold()
        both = [asyncio.create_task(confirm("dr-one")), asyncio.create_task(confirm("dr-two"))]
        while it.image.downloads < 2:
            await asyncio.sleep(0.005)
        it.image.release()
        answers = dict(zip(("dr-one", "dr-two"), await asyncio.gather(*both)))
        assert sorted(r.status_code for r in answers.values()) == [200, 409], [r.text[:200] for r in answers.values()]
        signed, refused = sorted(answers, key=lambda name: answers[name].status_code)
        assert "Nothing was recorded" in answers[refused].text
        assert it.stored()["ai_provenance"]["reviewed_by"] == signed
        assert refused not in str(it.stored())
    two.run(story)


async def _two_lesions_that_can_count(it):
    """Classified, then each lesion in a region of the criteria, by hand. Returns the regions as the DIS card shows them."""
    assert (await it.classify()).status_code == 200
    drawn = it.service.get_current("seg-1")["masks_3d"].copy()
    for slices, region in ((slice(2, 4), 1), (slice(6, 8), 3)):
        drawn[slices][drawn[slices] > 0] = region
    assert (await it.save(drawn)).status_code == 200
    regions = (await it.http.get(f"{URL}/dis-assessment")).json()["regions"]
    assert len(regions["dis_lesions"]) == 2
    return regions


def _judged(service, regions, typical):
    """The confirmation of a radiologist who judges typical the lesions numbered in `typical`, and the others not."""
    lesions = regions["dis_lesions"]
    marked = [lesions[i] for i in typical]
    return {**_confirmation(service, regions), "region_corrections_sha256": regions["corrections_sha256"],
            "typical_lesions": [lesion["first_voxel"] for lesion in marked],
            "regions_without_typical_lesion": sorted({lesion["region"] for lesion in lesions}
                                                     - {lesion["region"] for lesion in marked})}


@pytest.mark.unit
def test_rc170_prb042_of_two_radiologists_judging_the_lesions_at_once_one_is_recorded_and_the_other_refused(two):
    async def story(it):
        regions = await _two_lesions_that_can_count(it)
        judged = {"dr-one": _judged(it.service, regions, [0, 1]), "dr-two": _judged(it.service, regions, [0])}

        async def confirm(name):
            return await it.http.post(f"{URL}/review/confirm", json=judged[name], headers={"x-who": name})
        it.image.hold()
        both = [asyncio.create_task(confirm(name)) for name in judged]
        while it.image.downloads < 2:
            await asyncio.sleep(0.005)
        it.image.release()
        answers = dict(zip(judged, await asyncio.gather(*both)))
        assert sorted(r.status_code for r in answers.values()) == [200, 409], [r.text[:200] for r in answers.values()]
        signed, refused = sorted(answers, key=lambda name: answers[name].status_code)
        assert "Nothing was recorded" in answers[refused].text
        review = it.stored()["clinician_review"]
        assert review["reviewed_by"] == signed and refused not in str(it.stored())
        assert [lesion["first_voxel"] for lesion in review["typical_lesions"]] == judged[signed]["typical_lesions"]
        assert [event["by"] for event in it.stored()["clinician_review_history"]] == [signed]
        # and one after the other, a judgement made on what is stored now is recorded
        assert (await confirm(refused)).status_code == 200
        assert it.stored()["clinician_review"]["reviewed_by"] == refused
    two.run(story)


@pytest.mark.unit
def test_rc170_prb042_a_judgement_recorded_through_another_server_meanwhile_is_not_signed_over(two, tmp_path):
    async def story(it):
        regions = await _two_lesions_that_can_count(it)
        other = make_service(tmp_path, bucket=it.service.gcs_bucket, db=it.service.db)

        async def recorded_there():
            entry = other.get_current("seg-1")
            entry["metadata"].clinician_review = ClinicianReview(
                reviewed_by="dr-other", reviewed_at="2026-12-27T00:00:00Z",
                reviewed_mask_sha256=other.mask_sha256(entry["masks_3d"]),
                reviewed_labels_sha256=gate.labels_sha256(entry["metadata"].labels))
            assert other.persist_metadata("seg-1") == "firestore"
        confirmed, _ = await it.while_it_waits(
            it.http.post(f"{URL}/review/confirm", json=_judged(it.service, regions, [0, 1])), recorded_there())
        assert confirmed.status_code == 409 and "Nothing was recorded" in confirmed.text, confirmed.text[:300]
        assert it.stored()["clinician_review"]["reviewed_by"] == "dr-other"
    two.run(story)


@pytest.mark.unit
@pytest.mark.parametrize("route", ["ai-review/confirm", "review/confirm"])
def test_rc170_prb042_a_confirmation_is_not_recorded_for_a_drawing_saved_meanwhile(two, route):
    async def story(it):
        if route == "ai-review/confirm":
            _as_ai_draft(it.service)
            body = _confirmation(it.service)
        else:
            assert (await it.classify()).status_code == 200
            body = _confirmation(it.service, (await it.http.get(f"{URL}/dis-assessment")).json()["regions"])
        confirmed, saved = await it.while_it_waits(it.http.post(f"{URL}/{route}", json=body), it.save(_with_a_new_lesion()))
        assert saved.status_code == 200
        assert confirmed.status_code == 409 and "Nothing was recorded" in confirmed.text, confirmed.text[:300]
        stored = it.stored()
        assert (stored.get("ai_provenance") or {}).get("review_status") != "confirmed"
        assert not stored.get("clinician_review") and not stored.get("ai_review_record")
    two.run(story)


@pytest.mark.unit
def test_rc170_prb042_a_copy_is_the_one_in_use_only_while_it_is_the_one_stored_under_its_identifier(tmp_path):
    service = make_service(tmp_path)
    entry = seed_saved(service)
    assert service.still_holds("seg-1", entry) and not service.still_holds("seg-2", entry)
    service.discard_cached("seg-1")
    assert not service.still_holds("seg-1", entry)
    assert service.get_current("seg-1") is not entry and not service.still_holds("seg-1", entry)
