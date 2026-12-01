"""RC-138 (REQ-SAFE-064, HAZ-008; DRAFT — PENDING owner approval): the 2024 McDonald rule for people older than 50 years
or with vascular comorbidities, vascular risk factors or migraine (Solomon et al., Neurology 2026, table 1; Montalban
et al., Lancet Neurology 2025).

The DIS block carries `additional_evidence_2024` — information for safety, never a change of the DIS computation:
  - `applies`: True when the age is MORE than 50 (51 yes, 50 no) or vascular risk / migraine is True; False when the
    age is 50 or less and vascular risk / migraine is False; None when it cannot be known (never read as "no");
  - `evidence_supplied`: a spinal cord lesion or a CSF-specific finding entered by the clinician (the central vein sign
    does not count: it is not recorded whether it was read with Select 6);
  - a code-written note, shown after a met result in the verified report and by the assistant when `applies` is True
    or None.
"""
import ast
import re
from datetime import date, datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from app.services import lesion_analysis_service as LAS
from app.services import verified_report as VR
from app.services.lesion_analysis_service import additional_evidence_2024, compute_dis_criteria

SPACING = (1.0, 1.0, 1.0)
LANGS = ("en", "es", "de")


def _met_mask():
    """Two DIS brain regions with one 3-mm lesion each (periventricular, juxtacortical): brain DIS met."""
    m = np.zeros((12, 12, 12), dtype=np.uint8)
    m[2:5, 2:5, 2:5] = 1
    m[7:10, 7:10, 7:10] = 2
    return m


# ------------------------------------------------------------------ the rule (lesion_analysis_service, Class C)
@pytest.mark.parametrize("age, expected", [(50, None), (51, True), (50.0, None), (30, None), (80, True), (0, None)])
def test_threshold_is_strictly_more_than_50_with_vascular_not_entered(age, expected):
    assert additional_evidence_2024(age)["applies"] is expected


@pytest.mark.parametrize("age, expected", [(50, False), (51, True), (18, False)])
def test_threshold_with_vascular_risk_entered_as_false(age, expected):
    assert additional_evidence_2024(age, False)["applies"] is expected


def test_vascular_risk_or_migraine_applies_at_any_age_and_without_age():
    assert additional_evidence_2024(30, True)["applies"] is True
    assert additional_evidence_2024(None, True)["applies"] is True


def test_unknown_age_is_never_read_as_does_not_apply():
    for vascular in (None, False):
        block = additional_evidence_2024(None, vascular)
        assert block["applies"] is None
        assert block["note"] == LAS.ADDITIONAL_EVIDENCE_2024_NOTE["unknown"]["en"]
        assert block["note"].startswith("Whether this rule applies could not be checked")


def test_note_variants_follow_applies():
    assert additional_evidence_2024(51)["note"] == LAS.ADDITIONAL_EVIDENCE_2024_NOTE["applies"]["en"]
    assert additional_evidence_2024(51)["note_i18n"] == LAS.ADDITIONAL_EVIDENCE_2024_NOTE["applies"]
    off = additional_evidence_2024(40, False)
    assert off["applies"] is False and off["note"] is None and off["note_i18n"] is None


def test_note_states_the_rule_as_read_in_the_source():
    for variant in ("applies", "unknown"):
        en = LAS.ADDITIONAL_EVIDENCE_2024_NOTE[variant]["en"]
        for part in ("older than 50 years", "vascular comorbidities", "vascular risk factors", "migraine",
                     "spinal cord lesion", "CSF-specific oligoclonal bands", "at least 6.1", "Select 6",
                     "This brain MRI count does not provide it."):
            assert part in en, (variant, part)
        # the number of bands is not written (the source gives two different numbers)
        assert not re.search(r"[>≥]\s*2|two (?:or more )?bands|\b2 bands", en)
        assert set(LAS.ADDITIONAL_EVIDENCE_2024_NOTE[variant]) == set(LANGS)


@pytest.mark.parametrize("spinal, csf, expected", [
    (None, None, None), (True, None, True), (None, True, True), (False, True, True),
    (False, None, False), (None, False, False), (False, False, False),
])
def test_evidence_supplied(spinal, csf, expected):
    assert additional_evidence_2024(61, spinal_cord_involved=spinal, csf_specific=csf)["evidence_supplied"] is expected


def test_the_central_vein_sign_does_not_count_as_this_evidence():
    r = compute_dis_criteria(_met_mask(), None, SPACING, cvs_positive=True, age_years=61)
    ae = r["additional_evidence_2024"]
    assert ae["evidence_supplied"] is None and ae["cvs_counted"] is False
    assert "Select 6" in ae["evidence_note"] and "not counted" in ae["evidence_note"]


@pytest.mark.parametrize("bad", [-1, float("nan"), float("inf"), "51", True])
def test_invalid_age_is_refused(bad):
    with pytest.raises(ValueError):
        additional_evidence_2024(bad)


def test_invalid_vascular_entry_is_refused():
    with pytest.raises(ValueError):
        additional_evidence_2024(51, "yes")


# ------------------------------------------------------------------ the DIS result does not change
@pytest.mark.parametrize("kwargs", [
    {}, {"age_years": 51}, {"age_years": 50}, {"age_years": 30, "vascular_risk_or_migraine": True},
    {"age_years": 40, "vascular_risk_or_migraine": False}, {"vascular_risk_or_migraine": True},
])
def test_dis_results_do_not_depend_on_age_or_vascular_risk(kwargs):
    for mask in (_met_mask(), np.where(_met_mask() == 2, 0, _met_mask()).astype(np.uint8)):
        base = compute_dis_criteria(mask, None, SPACING)
        with_age = compute_dis_criteria(mask, None, SPACING, **kwargs)
        assert {k: v for k, v in with_age.items() if k != "additional_evidence_2024"} == \
            {k: v for k, v in base.items() if k != "additional_evidence_2024"}
        assert with_age["additional_evidence_2024"]["changes_dis"] is False


def test_met_result_stays_met_for_people_over_50():
    r = compute_dis_criteria(_met_mask(), None, SPACING, age_years=72)
    assert r["dis_met_brain"] is True and r["dis_met_full"] is True and r["dis_met"] is True
    assert r["additional_evidence_2024"]["applies"] is True


# ------------------------------------------------------------------ the route: age on the study date
# async tests (pytest asyncio_mode = auto), never asyncio.run(): asyncio.run closes the thread's event loop and the
# later tests that call asyncio.get_event_loop() failed in CI (24 failures, PR #91 first run).
def _services(monkeypatch, birth, study_date=None, study_patient=None, fail_study=False):
    from app.core import container

    class Patients:
        async def get_patient(self, pid):
            return SimpleNamespace(birth_date=birth)

    class Studies:
        async def get_study(self, sid):
            if fail_study:
                raise RuntimeError("no study")
            return SimpleNamespace(study_date=study_date, patient_id=study_patient)

    monkeypatch.setattr(container, "get_patient_service", lambda: Patients())
    monkeypatch.setattr(container, "get_study_service", lambda: Studies())


PID, SID = "11111111-1111-4111-8111-111111111111", "22222222-2222-4222-8222-222222222222"
FILE_ID = f"patients/{PID}/studies/{SID}/series/33333333-3333-4333-8333-333333333333/x.gz"


async def test_age_is_taken_on_the_study_date(monkeypatch):
    from app.api.routes.segmentation_analysis import patient_age_for_dis
    _services(monkeypatch, date(1970, 6, 15), datetime(2021, 6, 14, 9, 0, tzinfo=timezone.utc), PID)
    assert await patient_age_for_dis(FILE_ID) == (50, "study_date")       # the day before the birthday
    _services(monkeypatch, date(1970, 6, 15), datetime(2021, 6, 15, 9, 0, tzinfo=timezone.utc), PID)
    assert await patient_age_for_dis(FILE_ID) == (51, "study_date")


async def test_age_falls_back_to_today_when_the_study_date_cannot_be_read(monkeypatch):
    from app.api.routes.segmentation_analysis import patient_age_for_dis, completed_years
    _services(monkeypatch, date(1960, 1, 1), fail_study=True)
    assert await patient_age_for_dis(FILE_ID) == (completed_years(date(1960, 1, 1), date.today()), "today")
    # a study of another patient is never used
    _services(monkeypatch, date(1960, 1, 1), datetime(1990, 1, 1, tzinfo=timezone.utc), "another")
    assert (await patient_age_for_dis(FILE_ID))[1] == "today"


async def test_age_unknown_without_patient_or_birth_date(monkeypatch):
    from app.api.routes.segmentation_analysis import patient_age_for_dis
    assert await patient_age_for_dis("f.nii.gz") == (None, "unknown")
    assert await patient_age_for_dis(None) == (None, "unknown")
    _services(monkeypatch, None)
    assert await patient_age_for_dis(FILE_ID) == (None, "unknown")


def test_cached_result_gets_this_requests_block():
    from app.api.routes.segmentation_analysis import _with_additional_evidence
    cached = {"dis_met_brain": True, "additional_evidence_2024": additional_evidence_2024(30, False)}
    out = _with_additional_evidence(dict(cached), {"vascular_risk_or_migraine": True}, 30, "study_date")
    assert out["additional_evidence_2024"]["applies"] is True
    assert out["additional_evidence_2024"]["age_basis"] == "study_date" and out["dis_met_brain"] is True


# ------------------------------------------------------------------ the verified report
EVALUATED = {"evaluation_status": "evaluated", "regions_with_lesions": 2, "total_dis_regions": 5,
             "region_details": {"Periventricular": {"present": True}, "Juxtacortical": {"present": True},
                                "Infratentorial": {"present": False}}}
LESIONS = {"total_count": 7, "total_burden_mm3": 3132.0, "total_burden_ml": 3.132,
           "size_distribution": {"small": 4, "medium": 2, "large": 1},
           "regions": {r: {"lesion_count": 1} for r in ("Periventricular", "Juxtacortical", "Infratentorial",
                                                         "Deep White Matter")}}
COMMENTS = {
    "en": ("The lesions are mostly small, on a segmentation confirmed by a radiologist.",
           "Lesion burden as measured on the confirmed segmentation."),
    "es": ("Las lesiones son sobre todo pequeñas, en una segmentación confirmada por un radiólogo.",
           "Carga lesional medida en la segmentación confirmada."),
    "de": ("Die Läsionen sind überwiegend klein, auf einer von einem Radiologen bestätigten Segmentierung.",
           "Läsionslast wie an der bestätigten Segmentierung gemessen."),
}


def _routed_view(dis, lang):
    """The path of the report route: rendered part -> RC-064 projection -> record."""
    f, v, _ni = VR.rendered_request({"lesion_analysis": dict(LESIONS), "dis_assessment": dis}, None)
    p = VR.provider_payload(f, v)
    return VR.build_view(p.findings, p.volumetry, lang), p


def _block(age, vascular=None):
    b = additional_evidence_2024(age, vascular)
    b["age_basis"] = "study_date"
    return b


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("age, vascular", [(51, None), (None, None), (30, True), (50, None)])
def test_note_follows_a_met_result_in_findings_and_impression(lang, age, vascular):
    view, _p = _routed_view({**EVALUATED, "dis_met": True, "additional_evidence_2024": _block(age, vascular)}, lang)
    findings, _comp, impression, _lim = VR.skeleton(view, lang)
    line = VR.DIS_ADDITIONAL_EVIDENCE[lang]
    assert line in findings and line in impression
    assert findings[findings.index(line) - 1] == VR.DIS_INTERPRETATION[lang]      # right after RC-134's line
    assembled, fails = VR.check(view, lang, f"[FINDINGS_COMMENT]\n{COMMENTS[lang][0]}\n[IMPRESSION_COMMENT]\n"
                                            f"{COMMENTS[lang][1]}")
    assert fails == [], fails
    assert line in assembled


@pytest.mark.parametrize("lang", LANGS)
def test_no_note_when_the_rule_does_not_apply_or_the_result_is_not_met(lang):
    view, _p = _routed_view({**EVALUATED, "dis_met": True, "additional_evidence_2024": _block(50, False)}, lang)
    assert VR.DIS_ADDITIONAL_EVIDENCE[lang] not in " ".join(sum((b or [] for b in VR.skeleton(view, lang)), []))
    view, _p = _routed_view({**EVALUATED, "dis_met": False, "additional_evidence_2024": _block(70)}, lang)
    assert VR.DIS_ADDITIONAL_EVIDENCE[lang] not in " ".join(sum((b or [] for b in VR.skeleton(view, lang)), []))


def test_the_model_never_receives_the_age_or_the_clinicians_entries():
    view, p = _routed_view({**EVALUATED, "dis_met": True,
                            "additional_evidence_2024": _block(73, True)}, "en")
    sent = repr(p.findings) + VR.first_user_message(view, "en")
    assert "73" not in sent and "age_years" not in sent and "vascular_risk_or_migraine" not in sent
    assert "study_date" not in sent
    assert p.findings["dis_assessment"]["additional_evidence_note"] is True
    assert view["dis"]["additional_evidence"] == VR.DIS_ADDITIONAL_EVIDENCE["en"]
    # one wording for "applies" and "could not be checked": the record does not tell the model the age group
    v_unknown, _ = _routed_view({**EVALUATED, "dis_met": True, "additional_evidence_2024": _block(None)}, "en")
    assert VR.first_user_message(v_unknown, "en") == VR.first_user_message(view, "en")


def test_no_digit_year_or_surname_joins_the_device_words():
    for text in VR.DIS_ADDITIONAL_EVIDENCE.values():
        assert not re.search(r"\d", text), text
        assert "McDonald" not in text and "Montalban" not in text and "Select" not in text


def test_the_device_word_list_covers_the_note():
    from app.services.brain_report_service import _fixed_prompt_word_lists
    from app.services.report_payload_guard import words_of
    words = {w for ws in _fixed_prompt_word_lists() for w in ws}
    assert set(words_of(VR.DIS_ADDITIONAL_EVIDENCE["en"])) <= words


# ------------------------------------------------------------------ the assistant (MCP)
def _mcp_source():
    return (Path(__file__).resolve().parents[2] / "app" / "mcp" / "ms_clinical_server.py").read_text(encoding="utf-8")


def _mcp_const(name):
    tree = ast.parse(_mcp_source())
    return next(ast.literal_eval(node.value) for node in tree.body if isinstance(node, ast.Assign)
                and any(getattr(t, "id", None) == name for t in node.targets))


def _mcp_functions():
    """The assistant's two RC-138 helpers, run from its source (the backend tests do not install `mcp`)."""
    tree = ast.parse(_mcp_source())
    keep = [n for n in tree.body if (isinstance(n, ast.FunctionDef) and n.name in ("additional_evidence_note",
                                                                                   "_without_age"))
            or (isinstance(n, ast.Assign) and any(getattr(t, "id", "").startswith("ADDITIONAL_EVIDENCE_NOTE")
                                                  for t in n.targets))]
    ns: dict = {}
    exec(compile(ast.Module(body=keep, type_ignores=[]), "mcp_rc138", "exec"), ns)
    return ns


def test_the_assistant_carries_the_same_text():
    assert _mcp_const("ADDITIONAL_EVIDENCE_NOTE_APPLIES") == LAS.ADDITIONAL_EVIDENCE_2024_NOTE["applies"]["en"]
    assert _mcp_const("ADDITIONAL_EVIDENCE_NOTE_UNKNOWN") == LAS.ADDITIONAL_EVIDENCE_2024_NOTE["unknown"]["en"]
    src = _mcp_source()
    assert '"additional_evidence_note": additional_evidence_note(dis)' in src
    assert "dis = _without_age(only_evaluated_dis(" in src


def test_the_assistant_note_follows_applies_and_never_carries_the_age():
    ns = _mcp_functions()
    note, without_age = ns["additional_evidence_note"], ns["_without_age"]
    met = {"evaluation_status": "evaluated", "dis_met": True}
    assert note({**met, "additional_evidence_2024": {"applies": True}}) == ns["ADDITIONAL_EVIDENCE_NOTE_APPLIES"]
    assert note({**met, "additional_evidence_2024": {"applies": None}}) == ns["ADDITIONAL_EVIDENCE_NOTE_UNKNOWN"]
    assert note(met) == ns["ADDITIONAL_EVIDENCE_NOTE_UNKNOWN"]          # an older backend: could not be checked
    assert note({**met, "additional_evidence_2024": {"applies": False}}) is None
    assert note({**met, "dis_met": False, "additional_evidence_2024": {"applies": True}}) is None
    assert note({"evaluation_status": "not_evaluated"}) is None
    stripped = without_age({**met, "additional_evidence_2024": {"applies": True, "age_years": 64}})
    assert "age_years" not in stripped["additional_evidence_2024"]
