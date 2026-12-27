# PRB-045 — A Lesion Table From Before a Correction Was Given as the Present One

*Software problem report per SPR-001 §1 (layout of PRB-041). Numbering: next free after PRB-044. GitHub Issue: not raised —
owner action.*

**Problem ID**: PRB-045
**Reporter**: another AI session, in the light check of the correction of PRB-042 and PRB-043.
**Date**: 2026-12-27
**Version**: `main` @ `504b027` (published). In the code since commit `a637cdf` (2026-03-14), which added the stored results.
**Severity**: **Major** proposed — *pending owner approval*. The lesion table could name for a lesion a region that the
radiologist had corrected, with nothing to say that it was old. The dissemination-in-space result was right.
**Status**: OPEN — fixed on branch `fix/lesion-records-kept`, not merged, not deployed. *pending owner approval*.

Requirement: REQ-SAFE-074 (b), extended (SRS Addendum R). Hazards: HAZ-005, HAZ-028 (existing), cause (ca) (RMF Addendum R).
Risk control: RC-151 (existing), extended. Tests: `backend/tests/unit/test_rc151_prb045_table_of_this_mask.py`. Negative
controls: the mutations named `RC151_…` of `scripts/safety/prb042_negative_controls.py`, record
`docs/iec62304/records/risk_verification/PRB-042_negative_controls_2026-12-27.json`.

## 1. Finding, cause and fix

| What the application did (`main` @ `504b027`) | Fix |
|---|---|
| A radiologist corrected the region of a lesion by hand, saved and confirmed. When the dissemination in space was then evaluated, its result was stored with the time of the new mask, in the same field that says of which mask the lesion table is. The table from before the correction, still stored beside it, had that time from then on: the mark "Outdated" went, and "Analyse" gave the same table back | The lesion table has a time and a digest of its mask of its own, written only when the table is made. It is given as the present one only when both are those of the stored mask. The result of the criteria is kept for its own mask and labels, and does not touch them |

**Effect**: the lesion was in one region in the table, in its file (CSV) and in what the assistant is given, and in another in
the dissemination-in-space card. The patient's report was not affected: the server computes its table again.

**Use**: the logs of the published server that could be read on 2026-12-26 hold no region classification, which this takes.

**Cause**: one field for two results.

## 2. Verification

- `test_rc151_prb045_table_of_this_mask.py`, 4 passed: a segmentation is classified, a region is corrected by hand, saved and
  confirmed through the routes the page uses. The table and the result of the criteria name the same region; the mark
  "Outdated" stays until the table is made again; a table of the present mask is not made twice; the result of the criteria is
  kept for its own mask and labels.
- Negative controls (`cf43cac`): 4 of 4 mutations detected.

## 3. Limits

- A table stored before this change that had already lost the mark is shown without it until "Analyse" is pressed; the
  server then makes it again.

## 4. Owner actions

1. Severity, the extension of REQ-SAFE-074 (b) and of RC-151, and whether a CAPA is needed (proposed: none). *pending owner
   approval*.
