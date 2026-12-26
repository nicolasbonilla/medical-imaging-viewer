# PRB-040 — Dissemination in Space Counts Lesions That No Radiologist Judged Typical

*Software problem report per SPR-001 §1 (layout of PRB-001, as PRB-035 .. PRB-039). Numbering: next free after PRB-039.
GitHub Issue: not raised — owner action.*

**Problem ID**: PRB-040
**Reporter**: AI coding agent, while comparing the application's dissemination-in-space (DIS) rule with the 2024 McDonald
criteria and with the registered plan of paper 2.
**Date**: 2026-12-26
**Version**: `main` @ `504b027` (published)
**Severity**: **Major** proposed — *pending owner approval*. A DIS result shown as met can rest on lesions that the criteria
do not count (HAZ-008). The nearest case, PRB-028, was classed Major; SPR-001 §2 classes a safety impact as Critical, so the
choice between the two is the owner's. The dashboard, the report draft and the assistant already said, beside a met result,
that it was an automatic count of lesion locations and not evidence of multiple sclerosis without a physician's review.
**Status**: OPEN — fixed on branch `feat/typical-lesions-dis`, not merged, not deployed. *pending owner approval*.

Requirement: REQ-SAFE-087, new (SRS Addendum Q); REQ-SAFE-061, REQ-SAFE-062 and REQ-SAFE-066 amended. Hazard: HAZ-008
(existing), cause (bu) (RMF Addendum Q). Risk control: RC-169, new; RC-134, RC-136 and RC-141 extended. Tests:
`backend/tests/unit/test_rc169_typical_lesions.py`, `frontend/src/components/LesionDashboard.rc169.test.tsx`. Negative
controls: `scripts/safety/prb040_negative_controls.py`, record
`docs/iec62304/records/risk_verification/PRB-040_negative_controls_2026-12-26.json`.

## 1. Findings, cause and fix

The 2024 criteria count typical lesions (Montalban et al., Lancet Neurology 2025). The registered plan of paper 2
(pre-registration v2.0, §5.6, rule F3) treats a confirmation without any edit as a failure path; the change that rule led to
(RC-142) qualifies the counts in words and leaves them as they were.

| # | What the application did (`main` @ `504b027`) | Fix |
|---|---|---|
| 1 | One click ("I have checked every lesion and region — confirm this segmentation") made DIS evaluable, and the rule then counted every lesion of the mask of at least 3 mm in the three brain regions. Nothing asked whether any single lesion is typical, so a marking confirmed without looking gave a result on all of the program's marks (`segmentation_analysis.py`, `segmentation_regions.py`) | The confirmation carries a judgement: in every region with lesions that can count, the ones judged typical, one by one, or the statement that none is; otherwise it is refused, naming the regions. The rule reads a mask that keeps, in those regions, the typical lesions only (`only_typical_lesions`). A confirmation without that judgement leaves DIS not evaluated |
| 2 | The dashboard, the report draft and the assistant described the result as "an automatic count of lesion locations only". True then, incomplete now | The same places say that the result counts only the locations of the lesions a radiologist judged typical, in English, Spanish and German. The report draft gives the numbers per region (typical, none, or no lesion that can count); the result card names the lesions |
| 3 | Found while building the change: while DIS was not evaluated, the DIS block still gave the AI assistant its `regions` state, which names the region of each lesion to be checked (corrections by hand, geometric-fallback regions). RC-141 withholds those regions everywhere else | The state is withheld with the rest until DIS is evaluated (RC-141, extended). Otherwise the new list of lesions to judge would have reached the assistant too |

**Cause**: PRB-003 (RC-070, RC-071) asked whether a radiologist had confirmed the lesions and the regions of a mask. It did
not ask what the criteria ask of each lesion, and the confirmation is one act for the whole mask.

**Prevention**: a requirement of its own (REQ-SAFE-087); one function decides what the rule reads and both routes use it; a
stored result is served only for the same judgement; tests and negative controls for each of these.

`lesion_analysis_service.compute_dis_criteria` (Class C) and the frozen claim check of the report draft are not changed.

## 2. Verification

- Server: `test_rc169_typical_lesions.py`, 62 passed. The list of lesions (size, order, 40 per region, a record without the
  voxel size); every way in which a judgement can be incomplete or wrong; one typical lesion per region, and none; a
  confirmation recorded before the rule; a change of the mask; a stored result of another judgement; lesions under 3 mm; the
  report draft in the three languages; the assistant before and after the judgement.
- Viewer: `LesionDashboard.rc169.test.tsx`, 21 passed.
- Negative controls: 24 of 24 mutations detected (14 on the server, 10 in the viewer), one at a time on `6fbc417`; baseline
  87 passed, restored 87 passed.
- Existing tests that exercise the gate, the report draft, the assistant and the dashboard, one file at a time and offline per
  PRB-002: 69 server files and 22 viewer files, no failure. Tests that need a database, a library or data that the
  development computer does not hold were skipped there (all 12 of `test_segmentation_route_characterization.py` among them).
  The types of the changed viewer files were checked (no error).
- Existing tests changed; no check was relaxed:
  - they confirmed a segmentation without saying which lesions are typical, and now say it:
    `test_prb003_dis_requires_confirmed_segmentation.py`, `test_prb003_review1_findings.py`,
    `test_prb003_review2_findings.py`, `test_prb028_geometric_fallback_review.py`, `test_prb028_031_review_findings.py`,
    `test_prb029_prb030_confirm_view_checks.py`, `test_release_2026_10_25_final_check.py`,
    `test_release_2026_10_30_merge.py`, `test_analysis_flow_ci_guard.py`;
  - it expected the old fixed text: `test_capa014_report_provider_payload.py`;
  - they compare the exact arguments of the confirmation: `LesionDashboard.prb003.test.tsx`,
    `LesionDashboard.prb003.review2.test.tsx`, `LesionDashboard.release20261029.test.tsx`,
    `LesionDashboard.release20261030.test.tsx`; and `drawnLabels.digest.test.ts` also checks that the request carries the
    judgement.
- Three anchors of `prb028_031_negative_controls.py` moved to the new lines of the dashboard. Its mutations are the same; it
  was not run again.
- Left to continuous integration, when the branch is pushed: the complete suites, the type check of the whole client and the
  build. The application was not started, and nobody has looked at the new part of the screen yet.

## 3. Limits

- The residual risk is in RMF Addendum Q: marking without looking is still possible, lesion by lesion; a wrong statement that
  no lesion of a region is typical can give a wrong "not met"; every earlier confirmation has to be given again.
- The report draft says "judged typical" without "of multiple sclerosis": the frozen claim check refuses that phrase anywhere
  in a report. The dashboard and the assistant's instructions say it in full.
- The names of the regions on screen are in English in the three languages, as in the rest of the card (found, not changed).
- The Instructions for Use (IFU-001 §9.4) do not describe the confirmation that DIS needs (they did not before this change
  either), and the Detailed Design Specification (`06_…`, last version 1.4 of 2026-10-25) is not updated.
- How much the change alters what readers conclude has not been measured.
- Found while building the change, older than it, not changed, and not checked on the published server: the record of the
  classification holds a list inside a list (`classified_lesion_regions`, since PRB-003), which a Standard edition Firestore
  database does not accept (its documentation). In an offline trial with a store that refuses it, the server kept the
  classification in its memory only (log line "Analysis not stored durably"). After a restart DIS is then not evaluated until
  the regions are classified again, and a later save from the same server is reported as not durable. The gate stays closed:
  no result appears without its confirmation. If it is confirmed, it needs a problem report of its own.

## 4. Owner actions

1. Severity, requirement, risk control and residual risk (SRS and RMF Addendum Q, Annex Q). *pending owner approval*.
2. Two design points: whether "none of its lesions is typical" should also ask for the slices to be opened, and whether the
   screen should offer to judge again once a result is shown (today a change of the mask or of the regions asks for it).
3. The agent cards `ms-clinical-assistant` and `report-drafter` 2026-12-26.1 (`approved_by` empty): the re-validation steps
   of RVP-AGT-001 named in their entries, before approval.
4. Before publication, a check on the published server of the last limit above: whether the classification is stored.
5. Merge and publication of the branch. After it, DIS is not evaluated on any segmentation confirmed before, until it is
   confirmed again.
