# PRB-039 — The Research Page Says More Than the Current Manuscript

*Software problem report per SPR-001 §1 (layout of PRB-001, as PRB-035 .. PRB-038). Numbering: next free after PRB-038.
GitHub Issue: not raised — owner action.*

**Problem ID**: PRB-039
**Reporter**: AI coding agent, while comparing the application's statements about the independent paper 1 study with the
study's current manuscript, result files and supplement.
**Date**: 2026-12-23
**Version**: `main` @ `504b027` (published)
**Severity**: **Minor** proposed — N. G. Bonilla Vargas — approved 2026-12-30 (PR #97). Information for safety only: no calculation, label, count or
result of the application is affected. The page overstated what is known about the cause of a difference between sites and
about an independent test (HAZ-008, HAZ-026: a reader who trusts the zones more than the evidence allows).
**Status**: OPEN — fixed on branch `fix/research-page-statements`, not merged, not deployed. N. G. Bonilla Vargas — approved 2026-12-30 (PR #97).

Requirement: REQ-SAFE-065, extended (SRS Addendum P). Hazards: HAZ-008, HAZ-026 (existing; RMF Addendum P). Risk control:
RC-139, extended. Test: `frontend/src/pages/ResearchPage.rc139.test.tsx`. Negative controls:
`scripts/safety/prb039_negative_controls.py`, record
`docs/iec62304/records/risk_verification/PRB-039_negative_controls_2026-12-23.json`.

## 1. Findings, cause and fix

| # | What the page said (published since PR #92) | What the study shows | Fix |
|---|---|---|---|
| 1 | "the rate followed the site and its scanner, not age" | Wrong in both halves. The two sites differ in scanner, sequence, people and handling at once, so the study cannot tell which made the difference; and age matters within one scanner (at Leipzig, 28 of 28 adults aged 55 to 75 met the pattern) | The page says that this comparison cannot tell which of them made the difference, and gives the age result |
| 2 | "Confirmed on independent data under a plan published before counting" | That confirmation was withdrawn on 2026-12-05 (two data sets not openly licensed, one of them among the training sets of the tool, and scans wrongly described as 3D). The test in force (open data new to the study; plan timestamped before the images were downloaded; results of 2026-12-08) met its main criterion (48.7% to 9.2% in 76 controls) and neither of its two secondary criteria (upper 95% limits under 12%); 4 of 20 people with MS lost the pattern | Both the result and the unmet criteria are stated, with the cost in people with MS beside the gain |
| 3 | "79% of the 53 MSLesSeg people with MS kept it" | 42 of 53 (79%) *met* it after the rule; 49 met it before, so 42 of 49 kept it | "42 still met it, down from 49" |
| 4 | The zones "held most of the marks in healthy adults" | 62.2% in the study data, 44.4% in the independent data | Both numbers are given |
| 5 | "12% margin derived from expert reading" | The upper 95% limit for 4 of 82 healthy controls of a published blinded reading (Gabelic 2014); no expert read these images | "taken from a published blinded reading of 82 healthy controls" |
| 6 | "9,203 lesions from 352 scans", three rounded differently | That count included the data of the withdrawn confirmation. On the data of the current manuscript: 4,790 components, 339 scans, the same zone in all, one value rounded the other way (Supplementary Table 10) | The current count |
| 7 | "their licences do not allow commercial use or are unclear" (independent data) | True of the withdrawn data, not of the data in force: CC0, and CC BY 4.0 for MSLesSeg | The licences in force |
| 8 | "a protocol fixed in public before the data were seen" | Published and timestamped before any image of the people analyzed was downloaded (those of 30 people set aside for development had been, 13 minutes earlier); MSLesSeg had been used in the author's earlier work | The exact statement |
| 9 | The title of an earlier draft ("... in Most Healthy Young Adults Through Two Periventricular Zones") and "Independent researcher" | The current title and affiliation | Updated |
| 10 | Module comment of `periventricular_zones.py`: "confirmed on independent data" | As 2 | Comment only; no code changed |
| 11 | `README.md`: self-assessment scores with the word "PASS" and no date | Given by the project's own automatic checker in April 2026 (commit `ca2445c`), before the review of December 2026 (CAPA-017) | Dated, without "PASS", and with what they are not |
| 12 | "under a plan published before those images were downloaded" (written by this same proposal on 2026-12-23) | Found on 2026-12-24 while every decision of the study was being repeated: the plan was timestamped on 2026-12-05, before its images were downloaded, but published on 2026-12-06, after a first run of the same images that was cut short and never counted (public note `posthoc/CONFIRMATION_v2_NOTE_2026-12-24.md` of the study repository). No number changes | "under a plan timestamped before those images were downloaded" |

**Cause**: the page was written from the manuscript of 2026-12-04. The study changed afterwards (withdrawn confirmation, new
independent test, corrected reading of the site difference) and nothing tied the page to the current manuscript.

**Prevention**: five tests fix the statements that must not come back (RC-139, extended); `docs/research/papers-in-app.md`
lists the findings with the state of the manuscript they come from, to be reviewed at every new version of a paper.

## 2. Verification

- Client: `ResearchPage.rc139.test.tsx`, 8 passed (3 as before, 5 new).
- Negative controls: 5 of 5 mutations detected (RC139_M4 .. RC139_M8), baseline and restored 8 passed, run again in full on
  2026-12-24 on `ee1a244` (the first four had been detected on 2026-12-23 on `0425986`).
- Every number on the page was compared with `journal_jn/manuscript.md`, its supplement and the published result files of the
  study (repository `flair-volunteers-protocol`).
- Server: a comment changed; `test_periventricular_zones.py`: passed, with `test_prb033_statements_rest_on_checked_sources.py`,
  `test_risk_control_manifest.py` and `test_negative_controls_validity.py` (1,027 passed on 2026-12-24, offline per PRB-002).

## 3. Limits

- The four-scanner experiment and the further groups announced on 2026-12-23 are not on the page: they enter only when their
  results are final and the rules of PRB-033 are met.
- The page is in English in every language of the interface (found, not changed).

## 4. Owner actions

1. Severity (Minor proposed) and the wording of the page, including the study's title. N. G. Bonilla Vargas — approved 2026-12-30 (PR #97).
2. Merge and publication of the branch.
