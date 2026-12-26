# PRB-042 — A Record Made Through One Server Instance Can Be Lost When Another Instance Saves

*Software problem report per SPR-001 §1 (layout of PRB-040). Numbering: next free after PRB-041. GitHub Issue: not raised —
owner action.*

**Problem ID**: PRB-042
**Reporter**: AI coding agent, in the last check of the change of PRB-040.
**Date**: 2026-12-26
**Version**: `main` @ `504b027` (published).
**Severity**: **Major** proposed — *pending owner approval*. What a radiologist recorded can disappear without notice. No
dissemination-in-space result is changed by it.
**Status**: OPEN — fixed on branch `fix/lesion-records-kept` (2026-12-27), not merged, not deployed. The branch
`feat/typical-lesions-dis`, on which it is based, corrects the same fault for the confirmation of dissemination in space
(PRB-040, finding 4). *pending owner approval*.

Requirement: REQ-SAFE-074 (f), new part (SRS Addendum R). Hazard: HAZ-028 (existing), cause (bx) (RMF Addendum R). Risk
control: RC-170 (new). Tests: `backend/tests/unit/test_prb042_records_between_instances.py`; its first three were written as the
reproduction and failed on the code of 2026-12-26. Negative controls: the mutations named `RC170_…` of
`scripts/safety/prb042_negative_controls.py`, record
`docs/iec62304/records/risk_verification/PRB-042_negative_controls_2026-12-27.json`.

## 1. Finding and cause

The published server can run on up to five instances. Each one keeps its own copy of a segmentation and, before using it,
compares only the version of the stored mask with its own (RC-151). Some records are stored as single fields of the metadata
document and do not change that version: the readings of the central vein and of the paramagnetic rim, the decisions on a
follow-up, and the review of an AI draft.

| # | What can happen | Consequence |
|---|---|---|
| 1 | One of these is recorded through one instance. Another instance, which had loaded the segmentation before, saves it: it writes the metadata document whole, with its earlier copy | The record is overwritten, without notice. The review of an AI draft is also kept as an object of its own (RC-131); the readings and the decisions are only in the document |
| 2 | Readings of two lesions are recorded through two instances. The second one adds its reading to the list it holds and stores that list | The first reading is lost, without notice |

**Use**: it takes two sessions on the same segmentation at the same time, served by different instances; the server keeps each
browser on one instance while it can (`--session-affinity`). It is not known to have happened.

**Cause**: the metadata were taken as belonging to the mask. PRB-036 (decision D4) had seen that a field changed through
another instance is not seen until the segmentation is loaded again, and judged it safe; it is not when that instance then
saves.

## 2. Correction

| # | What the server does now (`services/segmentation_service.py`) |
|---|---|
| 1 | Before a segmentation is used, added to or written whole, the metadata document is read. Each field, and each entry of the analysis data, that this instance has not changed since it last read or wrote the document takes the stored value (`_take_stored_records`). The confirmation of dissemination in space keeps its own rule |
| 2 | Every write says when the document it was compared with was read. If something else was written in between, the store refuses it and it is compared and tried again, five times at most (`_update_document`, `_write_document`) |
| 3 | Two records of the same field at the same time: the second is refused and said (409 or 503), and the page shows what is stored. Results that are computed can be computed again and do not refuse a record |
| 4 | The list of segmentations and the segmentation that is opened give what is stored, not the copy of the instance that answers |

A change of the label names through an instance that holds an earlier version is refused, as before (RC-163): the names were
chosen for the version on the screen.

## 3. Verification

{{VERIFICATION}}

## 4. Limits

- Two pages open on the same instance are not compared with each other.
- While the metadata store cannot be read, an instance goes on with its own copy. A record made in that state is refused.
- A document that keeps changing while it is being saved is tried five times; the save is then answered as not durable.
- The rules of the store were reproduced in memory (update times, refused writes). Nothing was written on the published
  database for this work.

## 5. Owner actions

1. Severity, part (f) of REQ-SAFE-074, RC-170, and whether a CAPA is needed (proposed: none). *pending owner approval*.
