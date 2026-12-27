"""PRB-045 (RC-151, REQ-SAFE-074; HAZ-005, HAZ-028): a lesion table is given as the present one only when it was made of the
present mask.

The time of the analysed mask was one for the lesion table and for the result of the criteria. After a radiologist corrected
the region of a lesion by hand, saved and confirmed, the result of the criteria was stored with the time of the new mask: the
table from before the correction, still stored beside it, had that time from then on. It was answered as the present one,
"Analyse" gave it back, the mark "Outdated" went, and the lesion was in one region in the table and in another in the result.

The real application and the real SegmentationService on an in-memory store. Offline (PRB-002).
"""
import pytest

import app.api.routes.segmentation_analysis as an_routes
from tests.unit.test_prb042_two_requests_on_one_copy import URL, _confirmation, two  # noqa: F401  (two is a fixture)


@pytest.fixture
def made(monkeypatch):
    """How many times the table and the criteria were computed by the analysis routes."""
    calls = {"table": 0, "criteria": 0}
    for name, what in (("analyze_lesions", "table"), ("compute_dis_criteria", "criteria")):
        def counted(*a, _real=getattr(an_routes, name), _what=what, **k):
            calls[_what] += 1
            return _real(*a, **k)
        monkeypatch.setattr(an_routes, name, counted)
    return calls


async def _region_corrected_and_confirmed(it):
    """Classified; one lesion moved to another region by hand; saved; confirmed. Returns that lesion's slice and region."""
    assert (await it.classify()).status_code == 200
    assert (await it.http.get(f"{URL}/lesion-analysis")).status_code == 200
    drawn = it.service.get_current("seg-1")["masks_3d"].copy()
    lesion = drawn[6:8]
    region = 1 if int(lesion.max()) != 1 else 3
    lesion[lesion > 0] = region
    assert (await it.save(drawn)).status_code == 200
    regions = (await it.http.get(f"{URL}/dis-assessment")).json()["regions"]
    assert regions["correction_count"] == 1
    r = await it.http.post(f"{URL}/review/confirm", json={
        **_confirmation(it.service, regions), "region_corrections_sha256": regions["corrections_sha256"]})
    assert r.status_code == 200, r.text[:300]
    return region


def _regions(table):
    return sorted(lesion["region"] for lesion in table["lesions"])


@pytest.mark.unit
def test_rc151_prb045_after_a_region_is_corrected_the_table_and_the_criteria_say_the_same(two, made):  # noqa: F811
    async def story(it):
        region = await _region_corrected_and_confirmed(it)
        name = {1: "Periventricular", 3: "Infratentorial"}[region]
        dis = (await it.http.get(f"{URL}/dis-assessment")).json()
        assert dis["evaluation_status"] == "evaluated" and dis["region_details"][name]["present"] is True
        table = (await it.http.get(f"{URL}/lesion-analysis")).json()
        assert made["table"] == 1 and _regions(table).count(name) == 1, "the table is the one from before the correction"
        assert table["regions"][name]["lesion_count"] == 1
    two.run(story)


@pytest.mark.unit
def test_rc151_prb045_the_page_goes_on_saying_that_the_table_is_outdated_until_it_is_made_again(two):  # noqa: F811
    async def story(it):
        async def outdated():
            stored = (await it.http.get(URL)).json()["metadata"]
            return stored["modified_at"] != stored["analysis_data"]["analysis_mask_modified_at"]
        await _region_corrected_and_confirmed(it)
        assert await outdated()
        assert (await it.http.get(f"{URL}/dis-assessment")).json()["evaluation_status"] == "evaluated"
        assert await outdated(), "the result of the criteria gave its time to the table"
        assert (await it.http.get(f"{URL}/lesion-analysis")).status_code == 200
        assert not await outdated()
    two.run(story)


@pytest.mark.unit
def test_rc151_prb045_a_table_of_the_present_mask_is_not_made_twice_and_one_of_unknown_mask_is(two, made):  # noqa: F811
    async def story(it):
        assert (await it.classify()).status_code == 200                     # it makes the table too
        first = (await it.http.get(f"{URL}/lesion-analysis")).json()
        assert made["table"] == 0 and len(first["lesions"]) == 2
        stored = it.stored()["analysis_data"]
        assert stored["analysis_mask_sha256"] == it.service.mask_sha256(it.stored_mask())
        # one stored before this rule says only its time: made again, and its mask is said from then on
        entry = it.service.get_current("seg-1")
        entry["metadata"].analysis_data.pop("analysis_mask_sha256")
        assert it.service.persist_analysis("seg-1", ("analysis_mask_sha256",)) == "firestore"
        for _ in range(2):
            assert (await it.http.get(f"{URL}/lesion-analysis")).json()["lesions"] == first["lesions"]
            assert made["table"] == 1
        assert it.stored()["analysis_data"]["analysis_mask_sha256"] == it.service.mask_sha256(it.stored_mask())
    two.run(story)


@pytest.mark.unit
def test_rc151_prb045_the_result_of_the_criteria_is_kept_for_its_own_mask_and_labels(two, made):  # noqa: F811
    async def story(it):
        await _region_corrected_and_confirmed(it)
        first = (await it.http.get(f"{URL}/dis-assessment")).json()
        computed = made["criteria"]
        assert first["evaluation_status"] == "evaluated" and computed > 0
        assert (await it.http.get(f"{URL}/dis-assessment")).json()["dis_met_brain"] == first["dis_met_brain"]
        assert made["criteria"] == computed                                 # stored, though the table is of another mask
        # other labels: confirmed again, computed again
        labels = (await it.http.get(URL)).json()["metadata"]["labels"]
        assert (await it.http.put(f"{URL}/labels", json=labels[:5])).status_code == 200
        regions = (await it.http.get(f"{URL}/dis-assessment")).json()["regions"]
        r = await it.http.post(f"{URL}/review/confirm", json={
            **_confirmation(it.service, regions), "region_corrections_sha256": regions["corrections_sha256"]})
        assert r.status_code == 200, r.text[:300]
        assert (await it.http.get(f"{URL}/dis-assessment")).json()["evaluation_status"] == "evaluated"
        assert made["criteria"] > computed
    two.run(story)
