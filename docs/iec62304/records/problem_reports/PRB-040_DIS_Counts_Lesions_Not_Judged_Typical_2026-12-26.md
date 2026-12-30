# PRB-040 — Dissemination in Space Counts Lesions That No Radiologist Judged Typical

*Software problem report per SPR-001 §1 (layout of PRB-001, as PRB-035 .. PRB-039). Numbering: next free after PRB-039.
GitHub Issue: not raised — owner action.*

**Problem ID**: PRB-040
**Reporter**: AI coding agent, while comparing the application's dissemination-in-space (DIS) rule with the 2024 McDonald
criteria and with the registered plan of paper 2.
**Date**: 2026-12-26
**Version**: `main` @ `504b027` (published)
**Severity**: **Major** proposed — N. G. Bonilla Vargas — approved 2026-12-30 (PR #97). A DIS result shown as met can rest on lesions that the criteria
do not count (HAZ-008). The nearest case, PRB-028, was classed Major; SPR-001 §2 classes a safety impact as Critical, so the
choice between the two is the owner's. The dashboard, the report draft and the assistant already said, beside a met result,
that it was an automatic count of lesion locations and not evidence of multiple sclerosis without a physician's review.
**Status**: OPEN — fixed on branch `feat/typical-lesions-dis`, not merged, not deployed. N. G. Bonilla Vargas — approved 2026-12-30 (PR #97).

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

**Added after the review of the change, before any merge**: once a result is shown, the radiologist can judge the lesions again
from the start, and the earlier result stays recorded until the new confirmation; the history of confirmations keeps which
lesions were judged typical (it kept their number only); the dashboard says, as the report draft and the assistant did, that a
result that is not met does not exclude multiple sclerosis; the heading of the result is in the language of the screen.

**Found by the independent review of the change, before any merge, and corrected on the branch:**

| # | What the branch did | Fix |
|---|---|---|
| 4 | The published server can run on up to five instances, each with its own copy of a segmentation. When the lesions were judged again through one instance, another one that already had the segmentation in memory could serve the earlier result, and a save through it could write the earlier confirmation back over the later one. New labels saved through a copy that had not seen a confirmation left it standing | The stored confirmation is read before a result is given, before another confirmation, and before the metadata are written whole or their labels changed (`SegmentationService._take_stored_review`) |
| 5 | After a confirmation that ended in an error, "Leave it as it was" showed the result kept in memory, although the confirmation might have been recorded | What is stored is read again, after the error and on leaving; if it cannot be read, no result is shown |
| 6 | Any reading of the DIS state, for instance "Analyze", ended the second judgement and lost its marks | Only another confirmation, or none any more, ends it |
| 7 | After a confirmation or an analysis the result was read without the external evidence, whose boxes stayed ticked (older than this change) | Every reading carries the evidence marked. If the result with it cannot be read, the box goes back and the card says so |
| 8 | The text of a result that is not met said that the spinal cord and the optic nerve were not assessed, also when one of them was marked | It then says that the result reads the brain MRI only, without what is marked |

**Cause**: PRB-003 (RC-070, RC-071) asked whether a radiologist had confirmed the lesions and the regions of a mask. It did
not ask what the criteria ask of each lesion, and the confirmation is one act for the whole mask.

**Prevention**: a requirement of its own (REQ-SAFE-087); one function decides what the rule reads and both routes use it; a
stored result is served only for the same judgement; tests and negative controls for each of these.

`lesion_analysis_service.compute_dis_criteria` (Class C) and the frozen claim check of the report draft are not changed.

## 2. Verification

- Server: `test_rc169_typical_lesions.py`, 69 passed. The list of lesions (size, order, 40 per region, a record without the
  voxel size); every way in which a judgement can be incomplete or wrong; one typical lesion per region, and none; a
  confirmation recorded before the rule; a change of the mask; a stored result of another judgement; lesions under 3 mm; the
  report draft in the three languages; the assistant before and after the judgement; two instances of the server that share
  the storage and the metadata store (a later confirmation, a save through an earlier copy, new labels, a change not stored
  yet).
- Viewer: `LesionDashboard.rc169.test.tsx`, 39 passed.
- Negative controls: 42 of 42 mutations detected (22 on the server, 20 in the viewer; three of the 42 are those of PRB-041),
  one at a time on `abf6d70`; baseline 123 passed, restored 123 passed.
- The tests that exercise the gate, the stored segmentation, the report draft, the assistant and the dashboard, those above
  among them, offline per PRB-002: 90 server files (3,408 passed) and 26 viewer files (204 passed), no failure. On the server
  79 were skipped: they need a database, a library or data that the development computer does not hold (all 12 of
  `test_segmentation_route_characterization.py` among them), or do not apply to the case.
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
    judgement;
  - their stand-in of the metadata store could not give back what was stored, which the server now reads:
    `test_persist_durability.py`, `test_segmentation_concurrency_a2.py`, `test_rc047_ai_draft_provenance.py`,
    `test_rc131_rc132_lesion_review_record.py`.
- Three anchors of `prb028_031_negative_controls.py` and three of `prb003_negative_controls.py` (F12, F15, W32) follow the
  lines that moved; the mutations are the same. The three of PRB-003 were run again on `abf6d70`, 3 of 3 detected (record
  `PRB-003_negative_controls_typical_lesions_2026-12-26.json`); those of PRB-028/031 were not.
- Left to continuous integration, when the branch is pushed: the complete suites, the type check of the whole client and the
  build.
- The card was looked at in images made from the real component and the real styles, with invented data, in five states and in
  the three languages (not in the running application). Two defects of its look were corrected.

## 3. Limits

- The residual risk is in RMF Addendum Q: marking without looking is still possible, lesion by lesion; a wrong statement that
  no lesion of a region is typical can give a wrong "not met"; every earlier confirmation has to be given again.
- The report draft says "judged typical" without "of multiple sclerosis": the frozen claim check refuses that phrase anywhere
  in a report. The dashboard and the assistant's instructions say it in full.
- The names of the regions on screen are in English in the three languages, as in the rest of the card (found, not changed).
- How much the change alters what readers conclude has not been measured.
- Found while building the change and older than it: the record of the region classification could not be stored. It has its
  own problem report, PRB-041, and is corrected on the same branch.
- Found by the last check of the change and older than it: other records of a radiologist can still be lost between two
  instances of the server. They have their own problem report, PRB-042, which is open and not corrected on this branch.

## 4. Owner actions

1. Severity, requirement, risk control and residual risk (SRS and RMF Addendum Q, Annex Q). N. G. Bonilla Vargas — approved 2026-12-30 (PR #97).
2. One design point: whether "none of its lesions is typical" should also ask for the slices to be opened (proposed: no; the
   screen says that a result that is not met does not exclude multiple sclerosis).
3. The agent cards `ms-clinical-assistant` and `report-drafter` 2026-12-26.1 (`approved_by` empty): the re-validation steps
   of RVP-AGT-001 named in their entries, before approval.
4. Merge and publication of the branch, together with PRB-041. After it, DIS is not evaluated on any segmentation confirmed
   before, until its regions are classified and its lesions judged.
