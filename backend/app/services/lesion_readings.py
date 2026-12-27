"""RC-171 (REQ-SAFE-088, PRB-043): a reading of the central vein or of the paramagnetic rim belongs to the lesion it was
made on and to the person who made it.

The lesion table is numbered by the region classification, in raster order of the first voxel of each lesion: when a
lesion is drawn, erased or changed, the numbers of the others move. A reading was stored with that number only, so
after the next classification it could be shown on another lesion. It is now stored with the lesion itself (a digest of
its voxels), and which reading belongs to which lesion of the present mask is worked out each time, never assumed.

Pure functions, without storage or clock: used by the route that records a reading, by the answers that carry the
metadata of a segmentation and by the region classification."""
from __future__ import annotations

import hashlib
from typing import Any, Dict, Iterable, List, Optional, Tuple

import numpy as np

MARKERS = ("cvs_status", "prl_status")
READ = (*MARKERS, "notes")
HISTORY_CAP = 200


def lesions(masks_3d) -> List[Dict[str, Any]]:
    """The lesions of a mask as the region classification numbers them: 18-connected (RC-030), whatever their label,
    in raster order of the first voxel; each with its voxel count and a digest of its voxels."""
    from app.services.lesion_metrics import label_lesions

    footprint = np.ascontiguousarray(np.asarray(masks_3d) > 0)
    components, count = label_lesions(footprint)
    if not count:
        return []
    flat = np.asarray(components).ravel()
    where = np.flatnonzero(flat)
    ids = flat[where]
    order = np.argsort(ids, kind="stable")             # stable: the voxels of a lesion stay in raster order
    ids, where = ids[order], where[order]
    starts = np.r_[0, np.flatnonzero(np.diff(ids)) + 1]
    voxels = sorted((where[a:b] for a, b in zip(starts, np.r_[starts[1:], ids.size])), key=lambda v: int(v[0]))
    grid = "x".join(str(n) for n in footprint.shape).encode("ascii") + b"|"
    return [{"lesion_id": number, "voxels": int(part.size),
             "sha256": hashlib.sha256(grid + part.astype("<i8").tobytes()).hexdigest()}
            for number, part in enumerate(voxels, 1)]


def of_these_lesions(stored: Any, present: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(the stored readings whose lesion is one of `present`, with its present number; the other ones: their lesion was
    changed or erased, or they were stored before the lesion was recorded with them)."""
    number_of = {lesion["sha256"]: lesion["lesion_id"] for lesion in present}
    here, others = [], []
    for reading in stored if isinstance(stored, (list, tuple)) else []:
        if not isinstance(reading, dict):
            continue
        number = number_of.get(reading.get("lesion_sha256"))
        if number is None:
            others.append(reading)
        else:
            here.append({**reading, "lesion_id": number})
    here.sort(key=lambda reading: reading["lesion_id"])
    return here, others


def record(stored: Any, given: Iterable[Dict[str, Any]], present: List[Dict[str, Any]], reader: str, now: str,
           put_aside: bool = False) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], List[Dict[str, Any]]]:
    """(the readings of the lesions of the drawing, the ones that wait, what the history gains) after `reader` gives new
    ones. The first two are what is stored.

    A field that is not given stays as it was; one given with the value it had stays with whoever read it. Only what
    changes is signed by this reader. What is replaced goes to the history. A reading whose lesion is no longer in the
    drawing waits: reading one lesion again says nothing of the others. It ends when a person puts the ones that wait
    aside (`put_aside`), who is recorded, or when its lesion is drawn again as it was."""
    here, waiting = of_these_lesions(stored, present)
    history = []
    if put_aside:
        history = [{**reading, "ended_at": now, "ended_by": reader, "reason": "put_aside"} for reading in waiting]
        waiting = []
    elif len(waiting) > HISTORY_CAP:       # the document has a maximum size: the oldest ones go to the history
        history = [{**reading, "ended_at": now, "reason": "lesion_not_in_the_drawing"} for reading in waiting[:-HISTORY_CAP]]
        waiting = waiting[-HISTORY_CAP:]
    current = {reading["lesion_id"]: reading for reading in here}
    lesion_of = {lesion["lesion_id"]: lesion for lesion in present}
    for new in given:
        lesion = lesion_of[new["lesion_id"]]
        before = current.get(lesion["lesion_id"], {})
        changed = {name: new[name] for name in READ if name in new and new[name] != before.get(name)}
        if not changed:
            continue
        if before:
            history.append({**before, "ended_at": now, "ended_by": reader, "reason": "read_again"})
        after = {**{name: None for name in READ}, **before, **changed, "lesion_id": lesion["lesion_id"],
                 "lesion_sha256": lesion["sha256"], "lesion_voxels": lesion["voxels"],
                 "annotated_by": reader, "annotated_at": now}
        for marker in MARKERS:
            if marker in changed:
                after[f"{marker}_by"], after[f"{marker}_at"] = reader, now
        if any(after[name] for name in READ):
            current[lesion["lesion_id"]] = after
        else:
            current.pop(lesion["lesion_id"], None)      # nothing is read on this lesion any more
    return [current[number] for number in sorted(current)], waiting, history


def capped(history: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return list(history)[-HISTORY_CAP:]


def summarize_cvs(readings: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Count a clinician's central-vein-sign (CVS) readings (CAPA-008, REQ-SAFE-024).

    Reports counts only; it never states that a criterion is met for a patient.
    McDonald 2024 CVS rule: ">=6 white matter lesions with CVS; or in cases with <10 white
    matter lesions, lesions with CVS outnumbering lesions without CVS" (Montalban et al.,
    Lancet Neurology 2025, as quoted by Solomon et al., Neurology 2026; ECTRIMS 2025 deck
    slide 35: "select 6, or >50% if the number of lesions is <10").
    - `meets_select6`: at least 6 lesions read CVS-positive.
    - `cvs_majority`: CVS-positive readings outnumber CVS-negative ones — counts toward the
      rule only when the scan has fewer than 10 white matter lesions, which the physician
      judges; the device does not combine the two.
    The former "40% rule" is withdrawn: it is an earlier research proposal (Cagol et al. 2024:
    "previously proposed 40% CVS rule"), not part of McDonald 2024."""
    evaluated = [a for a in readings if a.get("cvs_status") in ("positive", "negative")]
    positive = sum(1 for a in evaluated if a.get("cvs_status") == "positive")
    negative = len(evaluated) - positive
    return {
        "total_evaluated": len(evaluated),
        "cvs_positive": positive,
        "cvs_negative": negative,
        "meets_select6": positive >= 6,
        "cvs_majority": positive > negative,
    }


def summarize_prl(readings: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Counts of the clinician's rim readings. ">=1 PRL" is supportive evidence in McDonald 2024 only in the specific
    situation the criteria define."""
    evaluated = [a for a in readings if a.get("prl_status") in ("positive", "negative")]
    positive = sum(1 for a in evaluated if a.get("prl_status") == "positive")
    return {"total_evaluated": len(evaluated), "prl_positive": positive, "meets_criteria": positive >= 1}


def for_this_mask(analysis_data: Optional[Dict[str, Any]], masks_3d) -> Dict[str, Any]:
    """The readings an answer may carry, with the numbers of the lesion table it carries: `lesion_annotations`,
    `cvs_summary`, `prl_summary` and `readings_waiting` (how many are stored but not shown). None is shown while the
    lesions of the stored mask are not the ones that were classified — the table then numbers other lesions — nor when
    its own lesion is not in the mask. Empty when no reading is stored."""
    from app.services.dis_review_gate import footprint_sha256

    data = analysis_data or {}
    stored = [r for r in data.get("lesion_annotations") or [] if isinstance(r, dict)]
    if not stored:
        return {}
    classified = (data.get("classification") or {}).get("classified_lesion_footprint_sha256")
    here: List[Dict[str, Any]] = []
    if masks_3d is not None and classified and classified == footprint_sha256(masks_3d):
        here, _ = of_these_lesions(stored, lesions(masks_3d))
    return {"lesion_annotations": here, "readings_waiting": len(stored) - len(here),
            "cvs_summary": summarize_cvs(here) if here else None,
            "prl_summary": summarize_prl(here) if here else None}


def metadata_for_this_mask(metadata: Any, masks_3d) -> Any:
    """The metadata an answer carries: the readings of `for_this_mask`, and never their history."""
    data = getattr(metadata, "analysis_data", None)
    if not isinstance(data, dict) or not (data.get("lesion_annotations") or "lesion_annotations_history" in data):
        return metadata
    shown = {**{k: v for k, v in data.items() if k not in (
        "lesion_annotations", "lesion_annotations_history", "cvs_summary", "prl_summary")},
        **for_this_mask(data, masks_3d)}
    return metadata.model_copy(update={"analysis_data": shown})
