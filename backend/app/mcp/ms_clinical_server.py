"""
MS Clinical Analysis MCP Server (investigational decision support, read-only).

Lets an AI assistant (Claude Desktop / Claude Code) READ the measurements the device has
already computed for a lesion segmentation — lesion analysis, region classification, the
brain-MRI dissemination-in-space (DIS) items of the McDonald 2024 criteria (Montalban et al.,
Lancet Neurology 2025; 24(10): 850-865) — compare two timepoints, and draft a report from
those measurements for physician review.

CAPA-008: the assistant is read-only and is never a diagnostic tool.
- Every backend call goes through ``app.mcp._backend`` (GET, or POST to a compute-only route).
- No tool writes a record. Region classification and CVS/PRL readings are recorded by the
  clinician in the application, never by the assistant.
- Texts state what the device measures and nothing more; MS is diagnosed by a physician
  with clinical, laboratory and imaging information the device does not have.

@module mcp.ms_clinical_server
"""

from fastmcp import FastMCP
from app.mcp._backend import api_get, api_post_compute, open_session
try:
    from fastmcp import Context            # the request context: elicitation (seventh review of PR #79, R1)
except ImportError:  # pragma: no cover — a stand-in of fastmcp without it (tests); the real one has it
    Context = None
from app.services.region_evidence import strip_region_confidence as _strip_region_confidence
from app.services.longitudinal_candidate_safety import assistant_rate_sentence

mcp = FastMCP(
    "ms-clinical-mcp",
    instructions=(
        "You assist a physician who reviews brain MRI measurements computed by an "
        "investigational device. The device is NOT intended for diagnosis: never state or "
        "imply that a patient has or does not have MS, never state that diagnostic criteria "
        "are met, and never recommend treatment. Present every number as a device "
        "measurement that the physician must verify on the images.\n\n"
        "Typical workflow (open_study_session() first — the physician chooses and confirms the study in the "
        "client; every other tool is refused until a study session is open):\n"
        "1. get_region_classification() — the stored MAGNIMS region per lesion, given only once a radiologist has "
        "confirmed the segmentation (RC-141)\n"
        "2. summarize_dis_items() — brain-MRI DIS items + clinician-recorded CVS/PRL readings\n"
        "3. compare_longitudinal() — new/enlarging lesion CANDIDATES between two timepoints\n"
        "Reports are drafted by the verified-report agent in the MSTool web app, not by this assistant.\n\n"
        "What the device can and cannot tell (McDonald 2024):\n"
        "- DIS needs typical lesions in >=2 of 5 regions (periventricular, cortical/"
        "juxtacortical, infratentorial, spinal cord, optic nerve). Brain MRI covers 3 of "
        "them; spinal cord and optic nerve are NOT evaluable here — say 'not evaluable', "
        "never 'absent'.\n"
        "- Deep white matter is not a DIS region. Periventricular = abutting the lateral "
        "ventricles.\n"
        "- DIS is evaluated only on a segmentation a radiologist has confirmed for its current mask "
        "(PRB-003). When `dis_assessment.evaluation_status` is not 'evaluated', say only 'dissemination in "
        "space: not evaluated (requires clinician review of the segmentation)'. Never derive dissemination "
        "in space yourself from lesion counts, regions or the region classification. Automatic marking also "
        "marks spots in many people without known neurological disease, in different regions and not only next to the "
        "ventricles; a marked spot is not evidence of "
        "multiple sclerosis.\n"
        "- The DIS rule counts only the lesions a radiologist judged typical of multiple sclerosis, one by one, when "
        "confirming the segmentation (RC-169). In an evaluated `dis_assessment`, `typical_lesions` lists them and "
        "`regions_without_typical_lesion` gives the regions declared without any. Report them as the radiologist's "
        "judgement; never judge a lesion typical or atypical yourself, and never count another one toward DIS.\n"
        "- When you report a met brain-DIS result, always give its `dis_interpretation` with it: a count of the "
        "locations of the lesions a radiologist judged typical, also met in many older adults and possible in people "
        "with vascular white matter disease, not evidence of multiple sclerosis on its own (RC-134). Only lesions of "
        "at least 3 mm in their largest extent count toward it. After a not-met result, give its `dis_interpretation` "
        "too: a not-met result does not exclude multiple sclerosis (RC-136).\n"
        "- After a met brain-DIS result, also give its `additional_evidence_note` when present (RC-138): in people "
        "older than 50 years or with vascular comorbidities, vascular risk factors or migraine, the 2024 criteria "
        "ask for additional evidence that this brain MRI count does not provide. Never say it was checked when the "
        "note says it could not be checked, and never present it as a diagnosis.\n"
        "- The central vein sign (CVS) and paramagnetic rim lesions (PRL) need "
        "susceptibility-sensitive MRI and a human reading. They give supportive evidence "
        "only in specific situations defined by the criteria; report the clinician-recorded "
        "counts and never infer a CVS or PRL status yourself.\n"
        "- New or enlarging lesions from compare_longitudinal() are unconfirmed change "
        "CANDIDATES (spatial registration not verified). Never call them disease activity "
        "or dissemination in time. " + assistant_rate_sentence() + " Only "
        "`reader_confirmed_activity`, present when a radiologist confirmed candidates in the "
        "application, may be reported — as the radiologist's confirmation, naming them.\n"
        "- `subtraction_confirmed` / `new_subtraction_confirmed` mean only 'brighter at "
        "follow-up on the FLAIR subtraction': a signal, never a confirmation of a lesion.\n"
        "- When the response says `abstained: true`, the acquisition of the two visits differs or "
        "could not be established: report no change count; say the images must be compared "
        "visually."
    ),
)


# PRB-003 (RC-070): the assistant never receives a DIS conclusion that was not evaluated on a confirmed
# segmentation — also against an older backend that still returns a bare `dis_met` block.
NOT_EVALUATED_DIS_MESSAGE = (
    "Not evaluated: requires clinician review of the segmentation. Dissemination in space is evaluated "
    "only on a segmentation that a radiologist has confirmed for its current mask, stating which lesions are "
    "typical of multiple sclerosis: only those count."
)
DIS_CONCLUSION_KEYS = frozenset({
    "dis_met", "dis_met_brain", "dis_met_full", "dit_waiver_supported", "brain_regions_with_lesions",
    "regions_with_lesions", "total_topographies_involved", "region_details",
})
# RC-134 (REQ-SAFE-061): what an evaluated brain-DIS result does not mean — the same English text as
# the verified report's `DIS_INTERPRETATION["en"]` (a test checks they are equal). Mirrored, not imported: the
# assistant server reaches the backend over HTTP and stays independent of its services.
DIS_INTERPRETATION = (
    "This result counts only the locations of the lesions that a radiologist judged typical, one by one; it is not the "
    "full diagnostic criteria: age and vascular risk are not taken into account, and location rules like this one are "
    "also met in many older adults and can be met in people with vascular white matter disease. It is not evidence of "
    "multiple sclerosis without a physician's review of the case as a whole."
)
# RC-136 (REQ-SAFE-062; paper 2, E5): after a NOT-met result the text above would read as reassurance — the same
# English text as the verified report's `DIS_INTERPRETATION_NOT_MET["en"]` (a test checks they are equal).
DIS_INTERPRETATION_NOT_MET = (
    "This result counts only the locations of the lesions that a radiologist judged typical, one by one; it is not the "
    "full diagnostic criteria, and a result that is not met does not exclude multiple sclerosis: the spinal cord and "
    "optic nerve were not assessed, and lesions below the minimum size or not judged typical are not counted."
)
# RC-138 (REQ-SAFE-064): the 2024 McDonald rule for people older than 50 years or with vascular comorbidities, vascular
# risk factors or migraine — the same English texts as the backend's
# `lesion_analysis_service.ADDITIONAL_EVIDENCE_2024_NOTE` (a test checks they are equal). Chosen from the backend's
# `additional_evidence_2024.applies`: True -> "applies", None or a block the backend did not send -> "could not be
# checked"; False -> no note. Mirrored, not imported (as above).
ADDITIONAL_EVIDENCE_NOTE_APPLIES = (
    "This rule applies to this person: in people older than 50 years, or with vascular comorbidities, vascular risk "
    "factors or migraine, the 2024 McDonald criteria ask for additional evidence to support a diagnosis of MS: a "
    "spinal cord lesion, CSF-specific oligoclonal bands or a kappa free light chain index of at least 6.1, or the "
    "central vein sign (Select 6). This brain MRI count does not provide it."
)
ADDITIONAL_EVIDENCE_NOTE_UNKNOWN = (
    "Whether this rule applies could not be checked (age or vascular risk not known): in people older than 50 years, "
    "or with vascular comorbidities, vascular risk factors or migraine, the 2024 McDonald criteria ask for additional "
    "evidence to support a diagnosis of MS: a spinal cord lesion, CSF-specific oligoclonal bands or a kappa free light "
    "chain index of at least 6.1, or the central vein sign (Select 6). This brain MRI count does not provide it."
)


def additional_evidence_note(dis):
    """RC-138: the note that follows a met result, or None (not met, not evaluated, or the rule does not apply)."""
    if not (isinstance(dis, dict) and dis.get("evaluation_status") == "evaluated" and dis.get("dis_met") is True):
        return None
    block = dis.get("additional_evidence_2024")
    applies = block.get("applies") if isinstance(block, dict) else None
    if applies is False:
        return None
    return ADDITIONAL_EVIDENCE_NOTE_APPLIES if applies is True else ADDITIONAL_EVIDENCE_NOTE_UNKNOWN


def _without_age(dis):
    """RC-138: the assistant gets whether the rule applies, never the patient's age."""
    block = dis.get("additional_evidence_2024") if isinstance(dis, dict) else None
    if not isinstance(block, dict):
        return dis
    return {**dis, "additional_evidence_2024": {k: v for k, v in block.items() if k != "age_years"}}


READINGS_NOT_COUNTED = (       # RC-171 (PRB-043)
    "{n} stored central vein / paramagnetic rim reading(s) are not in these counts: the lesion of each one has changed "
    "since it was read, or the regions have not been classified after the last change. They have to be read again."
)


REGIONS_ARE_NOT_DIS = (
    "Regions not confirmed by a radiologist are candidates to verify; not a DIS assessment. Never derive "
    "dissemination in space from them: DIS is reported only by summarize_dis_items, when a radiologist "
    "confirmed the classified segmentation."
)


# RC-141 (REQ-SAFE-066; paper 2 v4, F4, registered rule met): with the regions of an unreviewed automatic marking in
# hand, tool-using models drew dissemination in space themselves although the DIS block said "not evaluated". Until a
# radiologist has confirmed the segmentation, no region reaches the assistant: counts and volumes only. Fail closed: a
# response that does not say the regions are confirmed is treated as unconfirmed.
REGIONS_WITHHELD_MESSAGE = (
    "Lesion regions are withheld until a radiologist confirms the segmentation: the regions of an unreviewed "
    "automatic marking are not given to the assistant. Report lesion counts and volumes only, and say that the "
    "regions require clinician review of the segmentation."
)
# PRB-040: the `regions` state of a DIS block names the region of each lesion the radiologist has to check or judge
# (corrections, geometric-fallback regions, the lesions that can count): it was still passed on while DIS was not
# evaluated. It is withheld with the rest (`only_evaluated_dis`).
DIS_REGION_STATE_KEYS = frozenset({"regions", "typical_lesions", "regions_without_typical_lesion"})
REGION_KEYS = ("regions", "region_summary", "unique_labels")
LESION_REGION_KEYS = ("region", "label_name", "label", "label_id")


def regions_only_if_confirmed(analysis):
    """RC-141: lesion measurements with their regions only when `region_status.confirmed` is True."""
    if not isinstance(analysis, dict):
        return analysis
    status = analysis.get("region_status")
    if isinstance(status, dict) and status.get("confirmed") is True:
        return analysis
    if not any(k in analysis for k in REGION_KEYS) and not isinstance(analysis.get("lesions"), list):
        return analysis                                  # nothing that could carry a region
    out = {k: v for k, v in analysis.items() if k not in REGION_KEYS}
    if isinstance(out.get("lesions"), list):
        out["lesions"] = [
            {**{k: v for k, v in les.items() if k not in LESION_REGION_KEYS}, "region": "withheld until review"}
            if isinstance(les, dict) else les
            for les in out["lesions"]
        ]
    out["region_status"] = {"confirmed": False, "note": REGIONS_WITHHELD_MESSAGE}
    return out


def _without_reviewer_names(dis: dict) -> dict:
    """Second review of PR #68, N5: the assistant gets the confirmer's role and time, never the person."""
    review = dis.get("segmentation_review")
    if not isinstance(review, dict):
        return dis
    kept = {k: v for k, v in review.items() if k not in ("reviewed_by", "reviewed_by_id")}
    if review.get("reviewed_by") and not kept.get("reviewed_by_role"):
        kept["reviewed_by_role"] = "radiologist"
    return {**dis, "segmentation_review": kept}


def only_evaluated_dis(dis):
    """The DIS block (without reviewer names) when the backend evaluated it; otherwise the 'not evaluated' state."""
    # Review of PR #69, m4: the same rule as dis_review_gate.is_evaluated (status AND a yes/no conclusion). Mirrored
    # here rather than imported: the assistant server reaches the backend over HTTP and stays independent of the
    # gate's storage dependencies.
    if isinstance(dis, dict) and dis.get("evaluation_status") == "evaluated" and isinstance(dis.get("dis_met"), bool):
        return _without_reviewer_names(dis)
    withheld = DIS_CONCLUSION_KEYS | DIS_REGION_STATE_KEYS      # RC-141: no region of any lesion before the review
    kept = {k: v for k, v in dis.items() if k not in withheld} if isinstance(dis, dict) else {}
    return _without_reviewer_names({**kept, "evaluation_status": "not_evaluated", "message": NOT_EVALUATED_DIS_MESSAGE})


# =============================================================================
# Tools (read-only)
# =============================================================================


@mcp.tool()
async def open_study_session(ctx: Context) -> dict:
    """Open the study session. Call this FIRST. Pass nothing: the physician chooses the study and confirms it in
    the client (the server asks them directly). Every other tool is refused until a session is open; the session
    covers only the confirmed study (and prior study) of one patient and ends after 15 minutes (open it
    again to continue).

    Returns:
        {"session": "open", "studies", "expires_in_seconds", "note"}
    """
    return await open_session(ctx)


@mcp.tool()
async def get_region_classification(segmentation_id: str) -> dict:
    """
    Read the MAGNIMS region classification STORED for a lesion segmentation.

    The assistant never runs or overwrites a classification (CAPA-008): the clinician runs
    it in the application, choosing the method. Each lesion's region is a deterministic
    MAGNIMS rule applied by one path (LST-AI zones, parcellation of the same image, MSMask
    atlas on MNI-grid images, or geometric heuristics); the stored result says which.
    Region-assignment accuracy has NOT been measured for any path (HAZ-005): present the
    regions as candidates to verify. `confidence` is always removed — there is no calibrated
    probability; never report or estimate one. Until a radiologist has confirmed the classified
    segmentation, with the lesions judged typical of multiple sclerosis (RC-169), the regions are
    withheld (RC-141): the result is then `classification: None` with `withheld: true`.

    Args:
        segmentation_id: ID of the lesion segmentation

    Returns:
        {"classification": stored result with per-lesion regions and evidence, or None,
         "message": what to do when nothing is stored}
    """
    seg = await api_get(f"/segmentation/{segmentation_id}")
    analysis_data = (seg.get("metadata") or {}).get("analysis_data") or {}
    classification = analysis_data.get("classification")
    if not classification:
        return {
            "classification": None,
            "message": "No region classification is stored for this segmentation. Ask the "
                       "physician to run the region classification in the application.",
        }
    # RC-141: the regions only after a radiologist confirmed the classified segmentation (the same "evaluated" rule as
    # the DIS block: confirmed for its current mask and classified)
    dis = only_evaluated_dis(await api_get(f"/segmentation/{segmentation_id}/dis-assessment"))
    if dis.get("evaluation_status") != "evaluated":
        return {"classification": None, "withheld": True, "message": REGIONS_WITHHELD_MESSAGE,
                "note": REGIONS_ARE_NOT_DIS}
    return {"classification": _strip_region_confidence(classification), "note": REGIONS_ARE_NOT_DIS}


@mcp.tool()
async def summarize_dis_items(segmentation_id: str) -> dict:
    """
    Brain-MRI dissemination-in-space (DIS) items of McDonald 2024, as measured by the device.

    Returns the device's DIS assessment and lesion analysis, plus the CVS and PRL counts
    RECORDED BY A CLINICIAN in the application (if any). DIS is evaluated only on a segmentation a
    radiologist confirmed for its current mask (PRB-003); otherwise `dis_assessment` is the state "not
    evaluated: requires clinician review of the segmentation" — report exactly that, never met / not
    met. The rule counts only the lesions the radiologist judged typical of multiple sclerosis, one by
    one (RC-169): `typical_lesions`, and `regions_without_typical_lesion` for the regions declared
    without any; per region, `confirmed_lesion_count` says how many could have counted. This is a
    summary of measurements
    for physician review, not a diagnostic evaluation: spinal cord and optic nerve are not
    evaluable from brain MRI, and CVS/PRL count only in the situations the criteria define.

    Reference: Montalban et al., Lancet Neurology 2025; 24(10): 850-865

    Args:
        segmentation_id: ID of the classified lesion segmentation

    Returns:
        {"dis_assessment", "lesion_analysis", "clinician_recorded_cvs", "clinician_recorded_prl",
         "criteria_version", "not_evaluable_from_brain_mri"}
    """
    dis = _without_age(only_evaluated_dis(await api_get(f"/segmentation/{segmentation_id}/dis-assessment")))
    analysis = regions_only_if_confirmed(await api_get(f"/segmentation/{segmentation_id}/lesion-analysis"))  # RC-141
    seg = await api_get(f"/segmentation/{segmentation_id}")
    analysis_data = (seg.get("metadata") or {}).get("analysis_data") or {}
    evaluated = dis.get("evaluation_status") == "evaluated"
    return {
        "dis_assessment": dis,
        # RC-134: an evaluated result always travels with what it does not mean (RC-136: a not-met one with its own)
        **({"dis_interpretation": DIS_INTERPRETATION if dis.get("dis_met") is True else DIS_INTERPRETATION_NOT_MET}
           if evaluated else {}),
        # RC-138: after a met result, the 2024 additional-evidence note (applies, or could not be checked)
        **({"additional_evidence_note": additional_evidence_note(dis)} if additional_evidence_note(dis) else {}),
        "lesion_analysis": analysis,
        "clinician_recorded_cvs": analysis_data.get("cvs_summary"),
        "clinician_recorded_prl": analysis_data.get("prl_summary"),
        # RC-171 (PRB-043): stored readings that are in neither count are said, never passed over as "none recorded"
        **({"clinician_readings_not_counted": READINGS_NOT_COUNTED.format(n=analysis_data["readings_waiting"])}
           if analysis_data.get("readings_waiting") else {}),
        "criteria_version": "McDonald 2024 (Montalban et al., Lancet Neurology 2025)",
        "not_evaluable_from_brain_mri": ["spinal cord", "optic nerve"],
        # Review of PR #68, finding 3: the lesion analysis carries regions; they are not a DIS assessment.
        "regions_note": REGIONS_ARE_NOT_DIS,
    }


@mcp.tool()
async def analyze_lesions(segmentation_id: str) -> dict:
    """
    Lesion analysis of a segmentation (connected components).

    Returns per-lesion volume (mm3, mL), centroid, size category and the total lesion burden; the
    stored region of each lesion only once a radiologist has confirmed the segmentation (RC-141).
    Volumes depend on the segmentation, which a physician must verify.

    Args:
        segmentation_id: ID of the lesion segmentation
    """
    return regions_only_if_confirmed(await api_get(f"/segmentation/{segmentation_id}/lesion-analysis"))  # RC-141


@mcp.tool()
async def compare_longitudinal(baseline_id: str, followup_id: str) -> dict:
    """
    Compare two timepoint segmentations: new, enlarged, shrunk, resolved and stable lesion
    CANDIDATES and the burden change.

    The counts are unconfirmed change candidates: the measured false-candidate rate of the rule is
    in the response (`false_candidate_evidence`), and a misregistration between the timepoints can
    create more. Never report them as disease
    activity or as dissemination in time; a radiologist confirms or rejects each one in the
    application (`reader_confirmed_activity` is present only after a confirmation). The FLAIR
    subtraction flag is a signal, never a confirmation of a lesion. When `abstained` is true the
    acquisition of the two visits differs or could not be established and no count is given.

    Args:
        baseline_id: Segmentation ID for the baseline timepoint
        followup_id: Segmentation ID for the follow-up timepoint
    """
    return await api_post_compute(
        "/segmentation/longitudinal/compare",
        {
            "tp1": {"type": "segmentation", "id": baseline_id},
            "tp2": {"type": "segmentation", "id": followup_id},
        },
    )


@mcp.resource("prompts://ms-review-workflow")
def ms_review_workflow() -> str:
    """Review workflow for the device's MS lesion measurements (investigational, read-only)."""
    return """
# MS lesion measurement review — investigational device, not for diagnosis

You assist a physician reviewing measurements computed by the device. Never state or imply a
diagnosis, never state that criteria are met, never recommend treatment.

## Steps

1. **Regions**: `get_region_classification(segmentation_id)` — stored MAGNIMS region per
   lesion (candidates; accuracy not measured, HAZ-005), withheld until a radiologist has
   confirmed the segmentation (RC-141). If none is stored, ask the physician
   to run the classification in the application.

2. **DIS items**: `summarize_dis_items(segmentation_id)` — brain-MRI DIS items of
   McDonald 2024, evaluated only on a segmentation a radiologist confirmed (PRB-003); if
   `evaluation_status` is not "evaluated", write "not evaluated (requires clinician review of the
   segmentation)" and never derive DIS from lesion counts or regions:
   - DIS needs typical lesions in >=2 of 5 regions (periventricular, cortical/juxtacortical,
     infratentorial, spinal cord, optic nerve)
   - The device counts only the lesions the radiologist judged typical of multiple sclerosis, one by
     one (RC-169); never judge a lesion typical or atypical yourself
   - Brain MRI covers 3 of 5; spinal cord and optic nerve are "not evaluable", never "absent"

3. **CVS / PRL**: only the counts a clinician recorded from susceptibility-sensitive MRI.
   They give supportive evidence only in the specific situations the criteria define.
   Never infer a CVS or PRL status yourself.

4. **Report**: drafted by the verified-report agent in the MSTool web app, not by this assistant.

## Key references
- Montalban et al., Lancet Neurol 2025; 24(10): 850-865 (McDonald 2024)
- Barkhof et al., Lancet Neurol 2025; 24(10): 866-879 (MAGNIMS-CMSC-NAIMS 2024)
- Filippi et al., Brain 2019; 142(7): 1858-1875 (practical MRI guidelines)

## Definitions used by the device
- Deep white matter is NOT a DIS region
- Periventricular = abutting the lateral ventricles (excludes 3rd/4th ventricle)
- Juxtacortical = directly abutting the cortex (no white matter in between)
"""


@mcp.resource("prompts://ms-longitudinal-workflow")
def ms_longitudinal_workflow() -> str:
    """Two-timepoint comparison review workflow (candidates only)."""
    return """
# Two-timepoint lesion comparison — candidates for radiologist review

## Steps

1. **Identify timepoints**: baseline and follow-up segmentations of the same patient.

2. **Compare**: `compare_longitudinal(baseline_id, followup_id)` — new, enlarged, shrunk,
   resolved and stable lesion CANDIDATES.

3. **Present as unconfirmed candidates**: the measured false-candidate rate of the rule is in the
   response (`false_candidate_evidence`), and the comparison does not verify spatial registration. Never call the counts disease activity or dissemination in time;
   a radiologist confirms or rejects each one in the application. Report
   `reader_confirmed_activity` only as the radiologist's confirmation. The FLAIR subtraction is a
   signal, never a confirmation. If `abstained` is true, report no count: the acquisition of the
   two visits differs or could not be established — the images must be compared visually.

4. **Report**: drafted by the verified-report agent in the MSTool web app, not by this assistant.

## Candidate categories (device definitions)
- NEW: present at follow-up, not at baseline
- ENLARGED: >20% volume increase
- SHRUNK: >20% volume decrease
- RESOLVED: present at baseline, absent at follow-up
- STABLE: within 20% volume change
"""
