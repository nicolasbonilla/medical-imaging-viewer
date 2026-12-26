# PRB-043 — A Reading of the Central Vein or of the Rim Could Be Shown on Another Lesion

*Software problem report per SPR-001 §1 (layout of PRB-041). Numbering: next free after PRB-042. GitHub Issue: not raised —
owner action.*

**Problem ID**: PRB-043
**Reporter**: AI coding agent, while correcting PRB-042.
**Date**: 2026-12-26
**Version**: `main` @ `504b027` (published). In the code since commit `a637cdf` (2026-03-14), which added the readings.
**Severity**: **Major** proposed — *pending owner approval*. A reading made by a physician could appear, without notice, on a
lesion he did not read, or count without being shown on any. These readings do not enter the dissemination-in-space result;
the 2024 McDonald criteria use them as supporting evidence.
**Status**: OPEN — fixed on branch `fix/lesion-records-kept`, not merged, not deployed. *pending owner approval*.

Requirement: REQ-SAFE-088 (new, SRS Addendum R). Hazards: HAZ-007, HAZ-008, HAZ-028 (existing), cause (by) (RMF Addendum R).
Risk control: RC-171 (new). Tests: `backend/tests/unit/test_rc171_lesion_readings.py`,
`frontend/src/components/LesionDashboard.rc171.test.tsx`, `frontend/src/api/segmentation.rc171.test.ts`. Negative controls: the
mutations named `RC171_…` of `scripts/safety/prb042_negative_controls.py`, record
`docs/iec62304/records/risk_verification/PRB-042_negative_controls_2026-12-27.json`.

## 1. Findings, cause and fix

| # | What the application did (`main` @ `504b027`) | Fix |
|---|---|---|
| 1 | A reading was stored with the number of the lesion only. The region classification numbers the lesions in the order in which they appear in the image, so drawing, erasing or joining a lesion moves the numbers of the others. After the next classification a reading was shown on the lesion that had its number by then | A reading is stored with a digest of the voxels of its lesion. Which lesion of the present mask it belongs to is worked out each time (`services/lesion_readings.py`) |
| 2 | A reading whose number no longer existed was shown on no lesion and still counted in the summary | Only what is shown is counted. The card says how many readings have no lesion now, and asks for the lesion to be read again; the assistant is told too |
| 3 | A reading could be entered on a table made before the last change of the mask, and was stored on whatever lesion had that number | The page sends which lesions its table numbers; the server refuses the reading when they are not the stored ones (409), or when the number is no lesion (400) |
| 4 | The page sent every reading at each change. All of them were then signed with the name and the time of whoever changed one, and values that the page had read earlier replaced those of another reader | Only the field that was changed is sent, and only that is signed, sign by sign |
| 5 | A reading that was changed or withdrawn left no trace | It goes to a history, with who ended it and when (200 entries) |

**Effect**: the counts of central-vein-positive and rim-positive lesions, which the card and the assistant report as counts,
could rest on lesions that nobody had read. No region, volume or dissemination-in-space result depends on them.

**Use**: the logs of the published server that could be read on 2026-12-26 hold no region classification, and without one no
reading can be entered.

**Cause**: the number of a row was used as the name of a lesion. The numbers were stable while the mask did not change, and the
tests of the readings never changed it.

**Prevention**: the tests go through the real routes as the page uses them: draw, classify, read, draw again, classify again.

## 2. Verification

{{VERIFICATION}}

## 3. Limits

- A lesion changed by one voxel is another lesion, and has to be read again. Whether the change is small enough for the
  reading to hold is a judgement, and the application does not make it.
- Two pages open on the same instance of the server are not compared with each other: the later choice for the same lesion and
  the same sign replaces the earlier one, which stays in the history with its reader.
- Readings stored before this change have a number only. They are kept and said, and none is put on a lesion.
- The readings were not described in the instructions for use (IFU-001); a paragraph is proposed (§9.4, version 1.4 draft).

## 4. Owner actions

1. Severity, REQ-SAFE-088, RC-171, and whether a CAPA is needed (proposed: none; the cause is corrected for the only records
   that were kept by the number of a lesion). *pending owner approval*.
2. After publication: on one test segmentation, enter a reading, draw another lesion, save, classify the regions again and
   check that the reading is still on its lesion.
