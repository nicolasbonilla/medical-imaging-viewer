# PRB-042 — What a Clinician Records Can Be Lost When the Same Segmentation Is Used Twice at Once

*Software problem report per SPR-001 §1 (layout of PRB-040). Numbering: next free after PRB-041. GitHub Issue: not raised —
owner action.*

**Problem ID**: PRB-042
**Reporter**: AI coding agent, in the last check of the change of PRB-040 (findings 1 and 2); another AI session, asked to
review the correction of those two on its own (findings 3 to 7).
**Date**: 2026-12-26; findings 3 to 7, 2026-12-27
**Version**: `main` @ `504b027` (published).
**Severity**: **Major** proposed — *pending owner approval*. What a radiologist recorded or drew, and was told is saved, can
disappear without notice. No dissemination-in-space result is changed by it.
**Status**: OPEN — fixed on branch `fix/lesion-records-kept` (2026-12-27), not merged, not deployed. The branch
`feat/typical-lesions-dis`, on which it is based, corrects the same fault for the confirmation of dissemination in space
(PRB-040, finding 4). *pending owner approval*.

Requirement: REQ-SAFE-074 (f) and (g), new parts (SRS Addendum R). Hazard: HAZ-028 (existing), cause (bx) (RMF Addendum R).
Risk control: RC-170 (new). Tests: `backend/tests/unit/test_prb042_records_between_instances.py`; its first three were written
as the reproduction and failed on the code of 2026-12-26. For findings 3 to 7,
`backend/tests/unit/test_prb042_two_requests_on_one_copy.py`, `frontend/src/hooks/useSegmentationMask.prb042.test.tsx` and
`frontend/src/components/LesionDashboard.prb042.test.tsx`. Negative controls: the mutations named `RC170_…` of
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

The same happens inside one instance (findings 3 to 6), and between a long operation on one and a save on another (finding 7).
Three operations first read the image of the study, or compare two masks, which takes seconds; the instance attends other
requests meanwhile, and what the operation had read before is no longer what is there:

| # | What can happen | Consequence |
|---|---|---|
| 3 | A reading is recorded while the lesions of that segmentation are being measured, or its dissemination in space assessed. Both put back the entries as they were before | The reading, answered as saved, is not shown, and the next save erases it from the stored document |
| 4 | A drawing is saved while its regions are being classified | The regions of the earlier drawing are stored over it: the drawing, answered as saved, is lost |
| 5 | On the page that asked for a classification, somebody goes on drawing until the answer arrives | The classified mask replaces the one on screen with those strokes in it, and the page shows it as saved |
| 6 | Two radiologists confirm the same AI draft, or judge the lesions of the same segmentation, at the same moment; or one does while the mask is saved again | Both are told that it is recorded; one signature is stored, or one for a mask that is no longer there |
| 7 | A drawing is saved through another instance while its regions are being classified | The drawing is kept, but the answer is a fault of the server, in English, that does not say what happened |

**Use**: findings 1 and 2 take two sessions on the same segmentation at the same time, served by different instances; the server
keeps each browser on one instance while it can (`--session-affinity`). Findings 3 and 5 take one person, who enters a reading or
draws in the seconds that an analysis or a classification lasts. None is known to have happened; the logs of the published
server that could be read on 2026-12-26 hold no region classification.

**Cause**: the metadata were taken as belonging to the mask. PRB-036 (decision D4) had seen that a field changed through
another instance is not seen until the segmentation is loaded again, and judged it safe; it is not when that instance then
saves. And what was read before a wait was taken as still being there after it.

## 2. Correction

| # | What the server does now (`services/segmentation_service.py`) |
|---|---|
| 1 | Before a segmentation is used, added to or written whole, the metadata document is read. Each field, and each entry of the analysis data, that this instance has not changed since it last read or wrote the document takes the stored value (`_take_stored_records`). The confirmation of dissemination in space keeps its own rule |
| 2 | Every write of a record, and every write of the whole document, says when the document it was compared with was read. If something else was written in between, the store refuses it and it is compared and tried again, five times at most (`_update_document`, `_write_document`). The results that are computed (lesion table, dissemination in space, classification) are written as fields without that condition: they can be computed again |
| 3 | Two records of the same field at the same time: the second is refused and said (409 or 503), and the page goes back to the last values it knew. A computed result never refuses a record |
| 4 | The list of segmentations, the segmentation that is opened and its mask are what is stored, not the copy of the instance that answers |
| 5 | An operation that waited asks, before it writes, whether its copy is still the one in use (`still_holds`), and puts its result beside what that copy holds then |
| 6 | A classification stores nothing, and says so (409), when the drawing it began with is no longer the stored one, whichever instance saved it; this instance then drops its copy. A confirmation is refused (409) when the copy, the mask or the record it read has changed; what another instance recorded meanwhile is read first |

And in the page (`hooks/useSegmentationMask.ts`, `components/LesionDashboard.tsx`): while the regions of the open segmentation
are being classified it cannot be drawn on, and the view says why (`components/DrawingPausedNotice.tsx`); one classification
is asked for at a time, also from a lesion panel that was closed and opened again; another segmentation opened meanwhile is
not reloaded.

A change of the label names through an instance that holds an earlier version is refused, as before (RC-163): the names were
chosen for the version on the screen.

## 3. Verification

{{VERIFICATION}}

## 4. Limits

- Two pages open on the same instance are not compared with each other: the later value of the same field replaces the earlier
  one. Two drawings are: the second save is refused, as before, and the person chooses which one stays.
- Between the last comparison of a judgement of the lesions and its write some milliseconds pass. Two judgements made through
  two instances within them are both answered as recorded: the later one is in force, and both stay in the history.
- While the metadata store cannot be read, an instance goes on with its own copy. A record made in that state is refused.
- A document that keeps changing while it is being saved is tried five times; the save is then answered as not durable.
- The rules of the store were reproduced in memory (update times, refused writes). Nothing was written on the published
  database for this work.

## 5. Owner actions

1. Severity, parts (f) and (g) of REQ-SAFE-074, RC-170, and whether a CAPA is needed (proposed: none). *pending owner
   approval*.
