"""RC-141 (REQ-SAFE-066) and RC-142 (REQ-SAFE-067): the two application changes whose rules, registered in paper 2's
pre-registration v2.0 §5.6 before any study report, were met by the study (provisional analysis, 2026-12-12).

- F4 / RC-141: the assistant receives no lesion region until a radiologist has confirmed the segmentation (with the
  regions of an unreviewed marking, tool-using models drew dissemination in space themselves: 21-26% of healthy people
  under 50 in the unreviewed state, two complete models; rule: > 5%).
- F3 / RC-142: the confirmed report's region line says what its counts are not (after a confirmation without edits,
  the region lines left without a qualifier made 27.6% of the production model's reports for 297 people without MS
  suggest MS; rule: > 3%).
"""
from __future__ import annotations

import sys
import types

import pytest

from app.services import verified_report as VR


@pytest.fixture
def ms_server(monkeypatch):
    """The real assistant server module, with the `fastmcp` package (not installed here) stubbed."""
    fake = types.ModuleType("fastmcp")

    class FastMCP:
        def __init__(self, name, description="", instructions=""):
            self.instructions = instructions

        def tool(self):
            return lambda f: f

        def resource(self, uri):
            return lambda f: f

    fake.FastMCP = FastMCP
    monkeypatch.setitem(sys.modules, "fastmcp", fake)
    monkeypatch.delitem(sys.modules, "app.mcp.ms_clinical_server", raising=False)
    import app.mcp.ms_clinical_server as server
    yield server
    sys.modules.pop("app.mcp.ms_clinical_server", None)


def _run(coro):
    import asyncio
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


ANALYSIS = {"total_count": 2, "total_burden_mm3": 79.4,
            "lesions": [{"id": 1, "region": "Periventricular", "label_id": 1, "volume_mm3": 72.7},
                        {"id": 2, "region": "Deep White Matter", "label_id": 4, "volume_mm3": 6.7}],
            "regions": {"Periventricular": {"lesion_count": 1}, "Deep White Matter": {"lesion_count": 1}},
            "unique_labels": [1, 4]}
CLASSIFICATION = {"lesions": [{"region": "Periventricular"}, {"region": "Juxtacortical"}]}
EVALUATED = {"segmentation_id": "seg-1", "evaluation_status": "evaluated", "dis_met": True,
             "segmentation_review": {"status": "confirmed"}}


def _backend(dis, region_status):
    async def api_get(path, params=None):
        if path.endswith("/dis-assessment"):
            return dict(dis)
        if path.endswith("/lesion-analysis"):
            return {**ANALYSIS, **({"region_status": region_status} if region_status is not None else {})}
        return {"metadata": {"analysis_data": {"classification": CLASSIFICATION}}}
    return api_get


def _no_region_anywhere(obj):
    text = repr(obj)
    return all(r not in text for r in ("Periventricular", "Juxtacortical", "Deep White Matter"))


@pytest.mark.unit
@pytest.mark.parametrize("region_status", [{"confirmed": False, "note": "x"}, None, {"confirmed": "yes"}])
def test_rc141_unconfirmed_regions_never_reach_the_assistant(ms_server, monkeypatch, region_status):
    """Unconfirmed, missing or malformed status: fail closed in all three tools that carry regions."""
    monkeypatch.setattr(ms_server, "api_get", _backend({"evaluation_status": "not_evaluated"}, region_status))
    cls = _run(ms_server.get_region_classification("seg-1"))
    assert cls["classification"] is None and cls["withheld"] is True
    assert cls["message"] == ms_server.REGIONS_WITHHELD_MESSAGE
    dis = _run(ms_server.summarize_dis_items("seg-1"))
    les = _run(ms_server.analyze_lesions("seg-1"))
    for out in (cls, dis["lesion_analysis"], les):
        assert _no_region_anywhere(out)
    for out in (dis["lesion_analysis"], les):
        assert out["total_count"] == 2 and [x["volume_mm3"] for x in out["lesions"]] == [72.7, 6.7]
        assert all(x["region"] == "withheld until review" and "label_id" not in x for x in out["lesions"])
        assert out["region_status"] == {"confirmed": False, "note": ms_server.REGIONS_WITHHELD_MESSAGE}


@pytest.mark.unit
def test_rc141_confirmed_regions_are_given_unchanged(ms_server, monkeypatch):
    monkeypatch.setattr(ms_server, "api_get", _backend(EVALUATED, {"confirmed": True, "note": None}))
    cls = _run(ms_server.get_region_classification("seg-1"))
    assert [x["region"] for x in cls["classification"]["lesions"]] == ["Periventricular", "Juxtacortical"]
    assert _run(ms_server.analyze_lesions("seg-1"))["regions"] == ANALYSIS["regions"]
    assert _run(ms_server.summarize_dis_items("seg-1"))["lesion_analysis"]["lesions"][0]["region"] == "Periventricular"


@pytest.mark.unit
def test_rc141_instructions_say_regions_wait_for_confirmation(ms_server):
    assert "RC-141" in ms_server.mcp.instructions
    assert "withheld until a radiologist" in ms_server.ms_review_workflow()


@pytest.mark.unit
@pytest.mark.parametrize("lang, words", [
    ("en", ("not the diagnostic criteria", "not evidence of multiple sclerosis")),
    ("es", ("no los criterios diagnósticos", "ni una prueba de esclerosis múltiple")),
    ("de", ("nicht die diagnostischen Kriterien", "kein Nachweis einer Multiplen Sklerose")),
])
def test_rc142_region_line_says_what_the_counts_are_not_in_the_same_sentence(lang, words):
    line = VR.T[lang]["reg_conf"].format(pv=1, jc=1, it=0, dwm=1)
    head, counts = line.split("):", 1)
    assert all(w in head for w in words)          # the qualifier is in the sentence that carries the counts
    assert counts.count(";") == 3 and line.endswith(".")
    assert not any(ch.isdigit() for ch in head)     # RC-134 rule for safety statements: no digit, year or surname
