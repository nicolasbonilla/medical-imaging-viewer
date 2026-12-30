# PRB-042 — A Record Made Through One Server Instance Can Be Lost When Another Instance Saves

*Software problem report per SPR-001 §1 (layout of PRB-040). Numbering: next free after PRB-041. GitHub Issue: not raised —
owner action.*

**Problem ID**: PRB-042
**Reporter**: AI coding agent, in the last check of the change of PRB-040.
**Date**: 2026-12-26
**Version**: `main` @ `504b027` (published).
**Severity**: **Major** proposed — N. G. Bonilla Vargas — approved 2026-12-30 (PR #97). What a radiologist recorded can disappear without notice. No
dissemination-in-space result is changed by it.
**Status**: OPEN — **not corrected**. The branch `feat/typical-lesions-dis` corrects the same fault for the confirmation of
dissemination in space only (PRB-040, finding 4). N. G. Bonilla Vargas — approved 2026-12-30 (PR #97).

Requirement: REQ-SAFE-074. Hazard: HAZ-028 (existing). Risk control to extend: RC-151. Reproduction:
`backend/tests/unit/test_prb042_records_between_instances.py`, three tests that fail today (strict xfail).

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

## 2. Correction proposed

Read these fields from the store, as the confirmation is read now (`SegmentationService._take_stored_review`), before a record
is added to them and before the document is written whole; keep the ones that belong to a mask only while the mask is the same.
It is a change of its own, with its tests, negative controls and review, after the change of PRB-040.

## 3. Owner actions

1. Severity, and when it is corrected (proposed: in the next change of the application, before any clinical use).
   N. G. Bonilla Vargas — approved 2026-12-30 (PR #97).
