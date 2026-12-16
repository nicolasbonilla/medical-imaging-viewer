"""
API Routes for Validated Clinical Tools (LST-AI, SynthSeg).

Provides endpoints to invoke, monitor, and retrieve results from
validated neuroimaging analysis tools running as Docker sidecars.

All tool outputs include validation_source metadata documenting
the tool version, academic citation, and regulatory status.

@module api.routes.clinical_tools
"""

import re

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, StrictBool
from typing import List, Dict, Any, Literal, Optional

from app.security import get_current_active_user
from app.security.models import User
from app.security.patient_access_dependency import require_imaging_access
from app.security.resource_access import authorize_patient_id, authorize_study_id
from app.security.ownership import initiators
from app.core.logging import get_logger
from app.core.container import get_storage_service, get_tool_runner_service
from app.core.interfaces.ai_interface import (
    LSTAISegmentRequest,
    SynthSegRequest,
    FLAMeSSegmentRequest,
    ToolTask,
)

logger = get_logger(__name__)

router = APIRouter(prefix="/clinical", tags=["Clinical Tools"])


async def _authorized_inputs(file_ids, patient_id, study_id, user: User):
    """CAPA-009 (RC-036): every input image must belong to a patient the caller may access,
    and to ONE patient; a given patient_id / study_id must be that same patient. Returns the
    parsed, patient-authorized storage paths (RC-027) to use instead of the raw client ids."""
    from app.security.storage_access import extract_patient_id_from_path

    paths, owners = [], set()
    for fid in file_ids:
        ref = await require_imaging_access(fid, user)
        paths.append(ref.object_path)
        owners.add(extract_patient_id_from_path(ref.object_path))
    if len(owners) != 1:
        raise HTTPException(status_code=400, detail="All input images must belong to one patient")
    owner = owners.pop()
    if patient_id:
        await authorize_patient_id(patient_id, user)
        if str(patient_id) != str(owner):
            raise HTTPException(status_code=400, detail="patient_id does not match the input images")
    if study_id:
        if str(await authorize_study_id(study_id, user)) != str(owner):
            raise HTTPException(status_code=400, detail="study_id does not belong to the images' patient")
    return paths


class SkullStripRequest(BaseModel):
    file_id: str = Field(..., min_length=1, max_length=500)


@router.post("/skull-strip")
async def skull_strip(
    request: SkullStripRequest,
    tool_runner=Depends(get_tool_runner_service),
    current_user: User = Depends(get_current_active_user),
):
    """The FLAIR without its skull, for the in-browser AI (REQ-FUNC-115, RC-101). Nothing is stored; 503 when the worker is not configured,
    and the browser then reads the file as it is, where the input gates refuse an image that still has its skull."""
    paths = await _authorized_inputs([request.file_id], None, None, current_user)
    if not tool_runner.is_skull_strip_available():
        raise HTTPException(status_code=503, detail="Skull removal is not available")
    try:
        brain, model = await tool_runner.skull_strip(paths[0])
    except Exception as exc:
        code = getattr(getattr(exc, "response", None), "status_code", None)
        logger.warning("Skull removal failed", extra={"reason": type(exc).__name__, "status_code": code})
        raise HTTPException(status_code=502, detail="The skull could not be removed")
    return Response(content=brain, media_type="application/gzip", headers={
        "Cache-Control": "no-store", "X-Strip-Model": model if re.fullmatch(r"[0-9a-f]{12}", model or "") else "",
        "Access-Control-Expose-Headers": "X-Strip-Model"})


class QualityGateRequest(BaseModel):
    file_id: str = Field(..., min_length=1, max_length=500)
    physician_confirmed_flair: StrictBool = False   # S3: a deliberate attestation, never coerced from "true"/1
    # G17: 'pending' before the run; at the final consultation the outcome the browser REPORTS for the image the AI
    # read (K4, twelfth review: client-reported — the server cannot verify it; RC-043 / RC-049 are the real controls).
    skull: Literal["pending", "stripped", "unknown"] = "pending"
    # K5 (twelfth review): the single-use token of the consultation that allowed the run; only a final consultation
    # presenting it is recorded as the AI run (CLINICAL_AI_RUN)
    run_token: Optional[str] = Field(default=None, max_length=4096)


@router.post("/quality-gate")
async def quality_gate(
    body: QualityGateRequest,
    request: Request,
    storage_service=Depends(get_storage_service),
    current_user: User = Depends(get_current_active_user),
):
    """The single quality gate before the in-browser AI (REQ-FUNC-117, REQ-SAFE-052/054; RC-122, RC-126).
    Read only, nothing stored. The inputs are derived here from the stored file (never from the file name) — except
    the skull outcome, which is client-reported: the in-browser pipeline reports it and the server cannot verify it
    (twelfth review, K4; RC-043 / RC-049 in the browser are the real controls, the gate records the report and
    withholds the output unless it says 'stripped'). The decision comes through the agent platform (approval, kill
    switches: fail closed). K5: a consultation that allows a run returns a single-use run token; only the final
    consultation presenting it is recorded as the AI run.
    The response carries the derived inputs (the browser re-checks the decision with the same rule, gate.ts) and
    its subject — the file id it was made for and the file's version (G18: a stale answer never acts).

    Second review of PR #81, finding 1: behind QUALITY_GATE_ENFORCED; the approval and both kill switches are read
    before any read of the study (a refusal downloads nothing and reads no stored record). Sixteenth review (R1): the
    caller is authorized FIRST (CAPA-009), so a caller without access gets the same 404 as on every image route, in
    every state of the agent — never a gate answer or record. Tenth review (S1): no consultation cache — every
    consultation is evaluated and audited (an attestation included); ONE per-user rate limit comes before any
    authorization, storage or Firestore read; over it, 429 with the seconds to wait (code gate_rate_limited)."""
    from fastapi.responses import JSONResponse
    from app.core.config import get_settings
    from app.services import quality_gate as qg

    if not get_settings().QUALITY_GATE_ENFORCED:
        # U1 (eighth review of PR #81): the body is the app's ordinary 404 (as if the route did not exist, flags off =
        # the base); an explicit machine code in a header tells the browser that the gate is not enabled here
        return JSONResponse(status_code=404, content={"error": {"code": "HTTP_404", "message": "Not Found", "details": {}}},
                            headers={"X-Quality-Gate-Code": "gate_not_enabled",
                                     "Access-Control-Expose-Headers": "X-Quality-Gate-Code"})
    import asyncio
    actor = qg.actor_for(current_user, request)
    wait = qg.rate_limit(str(getattr(current_user, "id", "")))
    if wait is not None:
        return qg.rate_limited_response(wait)
    # R1 (sixteenth review, CAPA-009): the caller is authorized for the file BEFORE any answer, audit or record of the
    # gate, in every state of the agent — an unauthorized caller gets CAPA-009's 404, never a refusal of the gate
    paths = await _authorized_inputs([body.file_id], None, None, current_user)
    if not qg.platform_allows():
        refused = await asyncio.to_thread(qg.run_quality_gate, {"mode": "single", "visits": []}, actor=actor)
        return {**refused, "subject": {"file_id": body.file_id, "version": None}}
    inputs, version = await qg.single_study_inputs(paths[0], storage_service, bucket=get_settings().GCS_BUCKET_NAME,
                                                   physician_confirmed_flair=body.physician_confirmed_flair,
                                                   skull=body.skull)
    user_id = str(getattr(current_user, "id", ""))
    study_key = qg.study_of(paths[0]) or paths[0]
    # K3 (fourteenth review): a stored file whose version cannot be established gets no run permission — the gate stops
    # with its reason (version_not_established) instead of a permission the browser could never use
    inputs["version_established"] = bool(version)
    claim = None
    if body.skull != "pending":
        # K2 / K5 (fourteenth review): the run token CLAIMED in the ledger with the request's digest, off the event loop
        claim = await asyncio.to_thread(qg.claim_final, body.run_token, file_id=paths[0], version=version,
                                        user_id=user_id, attested=body.physician_confirmed_flair, skull=body.skull)
        if claim.status == "replay":               # a lost answer: the stored decision, never re-evaluated
            await asyncio.to_thread(qg.audit_replay, claim.answer, actor=actor, study_key=study_key)
            return {**claim.answer, "replayed": True}
        if claim.status == "in_progress":          # the same request is still being decided: wait, then ask again
            return qg.rate_limited_response(claim.wait_s, code="gate_run_in_progress")
        inputs["run_confirmed"] = claim.status == "fresh"   # M1 (thirteenth review, P2): no confirmed run, no output
    ran = claim is not None and claim.status == "fresh"
    # S1 (fifteenth review): evaluate (no audit) -> settle the decision in the token's document -> audit -> answer
    try:
        result, record = await asyncio.to_thread(qg.consult_quality_gate, inputs, study_key=study_key, actor=actor)
    except Exception:
        if ran:                                    # K2: a failed evaluation never burns the token
            await asyncio.to_thread(qg.release_final, claim)
        raise
    subject = {"file_id": body.file_id, "version": version}
    answer = {**result, "inputs": inputs, "subject": subject}
    if body.skull == "pending" and result.get("ai_may_run") is True and version:
        answer["run_token"] = qg.run_token(paths[0], version, user_id, body.physician_confirmed_flair)
        answer["run_token_ttl_s"] = qg.RUN_TOKEN_TTL_S
    if ran and (record.get("fault") or (result.get("platform") or {}).get("allowed") is not True):
        await asyncio.to_thread(qg.release_final, claim)     # a platform fault or refusal is no decision to keep
        ran = False
    if ran:
        stored = await asyncio.to_thread(qg.settle_final, claim, answer)
        if stored is None:                         # not stored: FAIL CLOSED — no release, no AI-run record
            await asyncio.to_thread(qg.release_final, claim)
            failed = qg.unavailable_answer(subject, result.get("trace_id"))
            await asyncio.to_thread(qg.audit_unavailable, failed, actor=actor, study_key=study_key)
            return failed
        if stored.get("trace_id") != answer.get("trace_id"):    # another attempt's decision was stored first
            await asyncio.to_thread(qg.audit_replay, stored, actor=actor, study_key=study_key)
            return {**stored, "replayed": True}
    await asyncio.to_thread(qg.audit_quality_gate, result, record, study_key=study_key, actor=actor,
                            releases_output=ran)
    return answer


@router.get("/tools", response_model=List[Dict[str, Any]])
async def list_clinical_tools(
    tool_runner=Depends(get_tool_runner_service),
    current_user: User = Depends(get_current_active_user),
):
    """
    List available validated clinical tools with status, version, and citation.

    Returns tool availability (depends on sidecar container configuration),
    academic citations, required inputs, and FDA regulatory status.
    """
    tools = tool_runner.list_tools()

    # Optionally check live health
    for tool in tools:
        if tool.get("available"):
            tool["healthy"] = await tool_runner.check_sidecar_health(tool["id"])

    return tools


@router.post("/lst-ai/segment", response_model=ToolTask)
async def run_lstai_segmentation(
    request: LSTAISegmentRequest,
    tool_runner=Depends(get_tool_runner_service),
    current_user: User = Depends(get_current_active_user),
):
    """
    Submit LST-AI MS lesion segmentation task.

    Requires both T1-weighted and FLAIR MRI NIfTI files.
    LST-AI uses a 3x 3D U-Net ensemble with test-time augmentation
    to produce a binary lesion mask and MAGNIMS 2021 zone classification.

    Returns a task_id for status polling via GET /clinical/task/{task_id}.

    Reference:
        Wiltgen T, et al. LST-AI: a deep learning ensemble for accurate
        MS lesion segmentation. NeuroImage: Clinical 2024;42:103611.
    """
    t1_path, flair_path = await _authorized_inputs(
        [request.t1_file_id, request.flair_file_id], request.patient_id, request.study_id, current_user)
    task_id = await tool_runner.run_lstai(
        t1_file_id=t1_path,
        flair_file_id=flair_path,
        patient_id=request.patient_id,
        study_id=request.study_id,
    )
    initiators.record("clinical-task", task_id, current_user)   # CAPA-009

    task = await tool_runner.get_task_status(task_id)
    return task


@router.post("/flames/segment", response_model=ToolTask)
async def run_flames_segmentation(
    request: FLAMeSSegmentRequest,
    tool_runner=Depends(get_tool_runner_service),
    current_user: User = Depends(get_current_active_user),
):
    """
    Submit a FLAMeS MS-lesion segmentation task (single FLAIR, research model).

    FLAMeS is a published research model for automatic MS-lesion segmentation
    (nnU-Net v2, Dataset004_WML). This docstring is published in the API
    documentation, so it carries no performance figure or comparison (RC-166,
    PRB-038). It needs only a FLAIR volume, so it works even when a
    co-registered T1 is unavailable. Inference runs on a scale-to-zero GPU worker.

    Returns a task_id for status polling via GET /clinical/task/{task_id}. When
    complete, the segmentation is loadable via the standard segmentation endpoints.

    INVESTIGATIONAL / research-use only — the output is a review DRAFT, not an
    autonomous diagnosis.

    Reference:
        Dereskewicz E, et al. FLAMeS: a robust deep learning model for automated
        multiple sclerosis lesion segmentation. J Neuroimaging 2025;35(5)
        (doi:10.1111/jon.70085; medRxiv 2025.05.19.25327707). Weights CC-BY-4.0,
        Zenodo 17955359. (CAPA-009: first author corrected; was "Ballerini A".)
    """
    (flair_path,) = await _authorized_inputs(
        [request.flair_file_id], request.patient_id, request.study_id, current_user)
    task_id = await tool_runner.run_flames(
        flair_file_id=flair_path,
        patient_id=request.patient_id,
        study_id=request.study_id,
    )
    initiators.record("clinical-task", task_id, current_user)   # CAPA-009

    task = await tool_runner.get_task_status(task_id)
    return task


@router.post("/synthseg/parcellate", response_model=ToolTask)
async def run_synthseg_parcellation(
    request: SynthSegRequest,
    tool_runner=Depends(get_tool_runner_service),
    current_user: User = Depends(get_current_active_user),
):
    """
    Submit SynthSeg brain parcellation task.

    SynthSeg is contrast-agnostic — works on T1, T2, FLAIR, or any MRI contrast.
    Produces a parcellation mask with 30+ brain structures using FreeSurfer labels,
    plus per-structure volume measurements.

    Returns a task_id for status polling via GET /clinical/task/{task_id}.

    Reference:
        Billot B, et al. SynthSeg: Segmentation of brain MRI scans of any
        contrast and resolution without retraining.
        Medical Image Analysis 2023;83:102789.
    """
    (image_path,) = await _authorized_inputs(
        [request.file_id], request.patient_id, request.study_id, current_user)
    task_id = await tool_runner.run_synthseg(
        file_id=image_path,
        patient_id=request.patient_id,
        study_id=request.study_id,
    )
    initiators.record("clinical-task", task_id, current_user)   # CAPA-009

    task = await tool_runner.get_task_status(task_id)
    return task


@router.get("/task/{task_id}", response_model=ToolTask)
async def get_task_status(
    task_id: str,
    tool_runner=Depends(get_tool_runner_service),
    current_user: User = Depends(get_current_active_user),
):
    """
    Poll the status of an async clinical tool task.

    Status progression:
        pending → downloading → processing → storing → completed/failed

    When status is 'completed', the segmentation_id field contains the ID
    of the resulting segmentation (loadable via standard segmentation endpoints).
    """
    initiators.authorize("clinical-task", task_id, current_user, "Task")   # CAPA-009
    task = await tool_runner.get_task_status(task_id)
    return task


@router.get("/task/{task_id}/result")
async def get_task_result(
    task_id: str,
    tool_runner=Depends(get_tool_runner_service),
    current_user: User = Depends(get_current_active_user),
):
    """
    Get the full result of a completed clinical tool task.

    Includes the segmentation_id, validation metadata (tool version,
    citation, regulatory status), and processing time.

    Raises 404 if task not found, 400 if task not yet completed.
    """
    initiators.authorize("clinical-task", task_id, current_user, "Task")   # CAPA-009
    task = await tool_runner.get_task_status(task_id)

    if task.status.value == "failed" and task.error == "Task not found":
        raise HTTPException(status_code=404, detail="Task not found")

    if task.status.value not in ("completed", "failed"):
        raise HTTPException(
            status_code=400,
            detail=f"Task is still {task.status.value}. Poll GET /clinical/task/{task_id} for updates.",
        )

    return {
        "task": task.model_dump(),
        "validation": {
            "source": task.validation_source,
            "citation": tool_runner._get_citation(task.validation_source)
            if hasattr(tool_runner, "_get_citation")
            else "",
            "fda_status": "research_only",
            "disclaimer": (
                # RC-166 (PRB-038): the regulatory status in full.
                "This analysis was performed by a research tool. Research use only: "
                "not a CE-marked medical device and not FDA-cleared. Every result must "
                "be reviewed by a qualified clinician."
            ),
        },
    }
