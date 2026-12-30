# PRB-041 — The Record of the Region Classification Could Not Be Stored, and the Screen Did Not Say So

*Software problem report per SPR-001 §1 (layout of PRB-040). Numbering: next free after PRB-040. GitHub Issue: not raised —
owner action.*

**Problem ID**: PRB-041
**Reporter**: AI coding agent, while building the change of PRB-040.
**Date**: 2026-12-26
**Version**: `main` @ `504b027` (published). In the code since commit `4d3e4e9` (2026-10-24, PRB-003, merged with PR #72).
**Severity**: **Major** proposed — N. G. Bonilla Vargas — approved 2026-12-30 (PR #97). A step that a dissemination-in-space (DIS) result needs did not
keep its record. No wrong result follows: without the record the gate stays closed and DIS is "not evaluated". It can be
worked around by classifying again, until the next restart of the server.
**Status**: OPEN — fixed on branch `feat/typical-lesions-dis`, not merged, not deployed. N. G. Bonilla Vargas — approved 2026-12-30 (PR #97).

Requirement: REQ-SAFE-074 (d), extended (SRS Addendum Q). Hazard: HAZ-028 (existing), cause (bv) (RMF Addendum Q). Risk
control: RC-151 (existing), extended. Tests: `backend/tests/unit/test_prb041_classification_stored.py`,
`frontend/src/components/LesionDashboard.prb041.test.tsx`. Negative controls: the mutations named `RC151_…` of
`scripts/safety/prb040_negative_controls.py`, record
`docs/iec62304/records/risk_verification/PRB-040_negative_controls_2026-12-26.json`.

## 1. Findings, cause and fix

| # | What the application did (`main` @ `504b027`) | Fix |
|---|---|---|
| 1 | The record of a region classification described each lesion as a list inside a list (`classified_lesion_regions`, `dis_review_gate.classification_record`). Firestore does not accept an array inside an array, and the published database is Firestore, Standard edition. The whole update was refused: classification, lesion analysis and DIS state stayed in the memory of the server that computed them | One map per lesion (`first`, `voxels`, `region`). The earlier form is still read; it can only be in a local copy |
| 2 | The server wrote the refusal in its log and answered as if everything was stored, because the mask was | The answer says `regions_recorded: false`, with the reason in words (`segmentation_regions.py`) |
| 3 | The screen showed nothing in that case, and nothing either when the classified mask itself had reached a temporary copy only, which the server did say (RC-151, PRB-036) | The classification card says which of the two was not stored and what to do, in English, Spanish and German (`LesionDashboard.tsx`) |

**Effect**: the mask with its regions was stored. After a restart of the server, or on another instance, DIS answered that the
regions were not classified until they were classified again. A later save of the same segmentation from the server that held
the record stored the mask, could not store its metadata, and was reported as not durable.

**Use**: the logs of the published server that could be read on 2026-12-26 hold no region classification (the search asked for
60 days; the platform keeps 30 unless told otherwise).

**Cause**: the stand-ins of the metadata store in the tests accepted any structure, and this failure was written in the log
only.

**Prevention**: `backend/tests/unit/firestore_rules.py`. The stand-ins of the store used by the tests of the stored record now
refuse a list inside a list and the types that the store does not accept.

## 2. Verification

- Server: `test_prb041_classification_stored.py`, 7 passed. The stand-in refuses what the store refuses; the record of a
  classification, and the answer of the classifier, can be stored; after a restart the regions are still classified and DIS
  asks for the confirmation; a save after the classification is durable; a record that was not stored is said in the answer;
  the earlier form is still read.
- Viewer: `LesionDashboard.prb041.test.tsx`, 4 passed.
- With the stricter stand-ins, the server tests of the files that work on the stored record of a segmentation passed (they
  are among those counted in PRB-040, §2): no other field written there has the fault.
- The refusal was not reproduced on the published database: nothing was written there. It follows from the documentation of
  the database and from its edition, read on 2026-12-26.

## 3. Limits

- A segmentation classified before this change has no stored record. It has to be classified again before DIS can be evaluated.
- A document of the store holds 1 MiB at most. A segmentation with a very large number of marks could still be refused; how
  many it takes was not measured. The screen now says so when it happens.

## 4. Owner actions

1. Severity, the extension of REQ-SAFE-074 (d) and of RC-151, and whether a CAPA is needed (proposed: none; the cause is
   corrected in the stand-ins of the tests). N. G. Bonilla Vargas — approved 2026-12-30 (PR #97).
2. After publication: classify one segmentation on the published server, restart it, and check that DIS asks for the
   confirmation and not for a new classification.
