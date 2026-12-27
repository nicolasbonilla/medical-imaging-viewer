# PRB-043 — A Reading of the Central Vein or of the Rim Could Be Shown on Another Lesion

*Software problem report per SPR-001 §1 (layout of PRB-041). Numbering: next free after PRB-042. GitHub Issue: not raised —
owner action.*

**Problem ID**: PRB-043
**Reporter**: AI coding agent, while correcting PRB-042 (findings 1 to 5) and finding 9 (finding 10); findings 6 to 9, another AI
session asked to review the correction on its own.
**Date**: 2026-12-26; findings 6 to 10, 2026-12-27
**Version**: `main` @ `504b027` (published). In the code since commit `a637cdf` (2026-03-14), which added the readings.
**Severity**: **Major** proposed — *pending owner approval*. A reading made by a physician could appear, without notice, on a
lesion they did not read, or count without being shown on any. These readings do not enter the dissemination-in-space result;
the 2024 McDonald criteria use them as supporting evidence.
**Status**: OPEN — fixed on branch `fix/lesion-records-kept`, not merged, not deployed. *pending owner approval*.

Requirement: REQ-SAFE-088 (new, SRS Addendum R). Hazards: HAZ-007, HAZ-008, HAZ-028 (existing), cause (by) (RMF Addendum R).
Risk control: RC-171 (new). Tests: `backend/tests/unit/test_rc171_lesion_readings.py`,
`frontend/src/hooks/useSegmentationData.rc171.test.tsx`,
`frontend/src/components/LesionDashboard.rc171.test.tsx`, `frontend/src/components/LesionDashboard.prb042.test.tsx`,
`frontend/src/utils/lesionPairs.rc171.test.ts`, `frontend/src/api/segmentation.rc171.test.ts`. Negative controls: the
mutations named `RC171_…` of `scripts/safety/prb042_negative_controls.py`, record
`docs/iec62304/records/risk_verification/PRB-042_negative_controls_2026-12-27.json`.

## 1. Findings, cause and fix

| # | What the application did (`main` @ `504b027`) | Fix |
|---|---|---|
| 1 | A reading was stored with the number of the lesion only. The region classification numbers the lesions in the order in which they appear in the image, so drawing, erasing or joining a lesion moves the numbers of the others. After the next classification a reading was shown on the lesion that had its number by then | A reading is stored with a digest of the voxels of its lesion. Which lesion of the present mask it belongs to is worked out each time (`services/lesion_readings.py`) |
| 2 | A reading whose number no longer existed was shown on no lesion and still counted in the summary | Only what is shown is counted. The card says how many readings have no lesion now, and asks for the lesion to be read again; the assistant is told too. They wait until their lesion is drawn again as it was, or until a person puts them aside, who is recorded |
| 3 | A reading could be entered on a table made before the last change of the mask, and was stored on whatever lesion had that number | The page sends which lesions its table numbers; the server refuses the reading when they are not the stored ones (409), or when the number is no lesion (400) |
| 4 | The page sent every reading at each change. All of them were then signed with the name and the time of whoever changed one, and values that the page had read earlier replaced those of another reader | Only the field that was changed is sent, and only that is signed, sign by sign |
| 5 | A reading that was changed or withdrawn left no trace | It goes to a history, with who ended it and when (200 entries) |
| 6 | The same panel gave each lesion two numbers: by volume in the lesion table and in the dissemination card, by order of appearance in the table where the readings are entered. Whoever looked at lesion 3 in the first and wrote on lesion 3 in the second gave the reading to another lesion | One number for each lesion in the whole panel, the one of the lesion table. Where a reading is entered the row also shows the slice and the volume, and a click shows the lesion on the image |
| 7 | After a changed segmentation was saved, the readings of the changed lesions stayed on screen and in the counts until it was opened again | After each save, also with the panel closed, the page takes what is stored whole: the readings with the table and the classification that number them. While it cannot be read no reading is shown, and how many there are is said |
| 8 | Storing a reading removed the mark "Outdated" from a lesion table made before the last save | The mark goes only with a new analysis, made of the mask as it is |
| 9 | When somebody else had saved the segmentation, "Discard and load" put the other drawing on screen and left the table, the names of the labels and the readings of before beside it | What is stored about the other version is read first and taken whole. When it cannot be read nothing is discarded, and it is said |
| 10 | "Replace the newer version with mine" read nothing again: the lesion table had no mark "Outdated", the review of an AI draft still looked confirmed, and the labels on screen were not the stored ones, which are those of the other version | All of it is read again |

**Effect**: a reading could be stored on a lesion other than the one the physician was looking at (findings 1 and 6), and the
counts of central-vein-positive and rim-positive lesions, which the card and the assistant report as counts, could rest on
lesions that nobody had read. No region, volume or dissemination-in-space result depends on them.

**Use**: the logs of the published server that could be read on 2026-12-26 hold no region classification, and without one no
reading can be entered.

**Cause**: the number of a row was used as the name of a lesion. The numbers were stable while the mask did not change, and the
tests of the readings never changed it; nor did any test look at the two tables together.

**Prevention**: the tests go through the real routes as the page uses them: draw, classify, read, draw again, classify again.

## 2. Verification

- Server: `test_rc171_lesion_readings.py`, 43 passed. A lesion is drawn, the regions are classified again and each
  reading is followed on the lesion it was made on, through the routes the page uses; also what is refused, what goes to the
  history and what the assistant is given. The numbering is compared with the one of the classifier for its three methods.
- Viewer: `useSegmentationData.rc171.test.tsx`, 10 passed. The save, the question about two versions and the lesion
  panel work together, as in the viewer; only the server is simulated. Covered: a save with the panel open and closed, a
  reading stored meanwhile, what is stored that cannot be read, and the two answers to that question.
  `LesionDashboard.rc171.test.tsx`, 16 passed; `LesionDashboard.prb042.test.tsx`, 9 passed;
  `lesionPairs.rc171.test.ts`, 2 passed; `segmentation.rc171.test.ts`, 2 passed; the 62 test files of the lesion
  card, of the drawing, of the lists and of the texts, 430 passed.
- On the server, every lesion of a classification made on simulated masks is one row of the lesion table, with the same number
  of voxels and the same centre: that is how the page finds its number.
- Negative controls (`cf43cac`): 36 of 36 mutations of RC-171 detected.

## 3. Limits

- A lesion changed by one voxel is another lesion, and has to be read again. Whether the change is small enough for the
  reading to hold is a judgement, and the application does not make it.
- Two pages open on the same instance of the server are not compared with each other: the later choice for the same lesion and
  the same sign replaces the earlier one, which stays in the history with its reader.
- The page finds the row of a classified lesion in the lesion table by its number of voxels and its centre, which the server
  computes in the same way for both. A lesion without a pair, or that could be two, is shown without a number, never with a
  wrong one.
- The page does not learn that another person saved the segmentation until it saves, or opens it again. Until then it shows
  the version it opened, with its own readings.
- At most 200 readings wait for a person; the oldest go to the history.
- Readings stored before this change have a number only. They are kept and said, and none is put on a lesion.
- The readings were not described in the instructions for use (IFU-001); a paragraph is proposed (§9.4, version 1.4 draft).

## 4. Owner actions

1. Severity, REQ-SAFE-088, RC-171, and whether a CAPA is needed (proposed: none; the cause is corrected for the only records
   that were kept by the number of a lesion). *pending owner approval*.
2. After publication: on one test segmentation, enter a reading, draw another lesion, save, classify the regions again and
   check that the reading is still on its lesion.
