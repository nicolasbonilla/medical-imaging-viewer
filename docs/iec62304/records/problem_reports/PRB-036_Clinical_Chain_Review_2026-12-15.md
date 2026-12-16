# PRB-036 — Clinical-Chain Review of 2026-12-15: Server Findings

*Software problem report per SPR-001 §1 (layout of PRB-001, as PRB-035). Numbering: next free after PRB-035. GitHub
Issue: not raised — owner action.*

**Problem ID**: PRB-036
**Reporter**: AI coding agent, from the clinical-chain review of 2026-12-15; every finding was checked in the code
before any change. Branch `fix/app-review-2026-12` (local, not pushed).
**Date**: 2026-12-16
**Version**: branch `fix/app-review-2026-12` @ `cdc4947` (the defects pre-exist on `main`)
**Severity**: **Major** proposed — *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95)*. Clinician edits refused or lost after an analysis
rewrote the mask, analyses of an older copy stored as the record (HAZ-028, new), brain volumes at an assumed 1 mm
(HAZ-014, HAZ-002), false "new lesion" candidates for lesions that grew or merged (HAZ-007), agreement figures for
masks that were never compared (HAZ-001), "nothing found" with no analysis (HAZ-004), a DICOM-SEG placed wrongly in a
PACS viewer (HAZ-011, HAZ-006).
**Status**: OPEN — F1–F7 fixed on the branch, not merged, not deployed. *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95).*

Requirements: SRS Addendum M (REQ-SAFE-073 .. REQ-SAFE-077). Hazards: HAZ-011, HAZ-006, HAZ-014, HAZ-002, HAZ-007,
HAZ-001, HAZ-004, HAZ-005, HAZ-009, HAZ-010, HAZ-027 and HAZ-028 (new; RMF Addendum M). HAZ-029 not used. Risk
controls: RC-150 .. RC-156. Tests: `backend/tests/unit/test_rc150_*.py` .. `test_rc156_*.py` (helpers
`prb036_helpers.py`), `frontend/src/utils/serverError.prb036.test.ts`. Negative controls:
`scripts/safety/prb036_negative_controls.py`, record
`docs/iec62304/records/risk_verification/PRB-036_negative_controls_2026-12-15.json`.

## 1. Findings, cause and fix

| # | What was found (checked) | Cause | Fix (branch) | Control / test |
|---|---|---|---|---|
| F1 | DICOM-SEG export: the colour was written as `[L, r - 128, b - 128]` — not CIELab and negative for any colour with red or blue below 128, so writing the file failed (probe: fails for `#FF0000`, the default, and `#00FF00`; works for `#FFFFFF`, `#808080` — "always fails" is therefore not literal). The geometry was a placeholder (new UIDs, identity orientation, 1 mm pixels, positions [0, 0, k], NIfTI row/column order, empty PatientID) | Source images are stored as NIfTI; the source DICOM series geometry is not kept with the segmentation, so the real geometry cannot be taken and verified | Colour: real DICOM CIELab (sRGB → XYZ D65 → L*a*b*, scaled to 0..65535), left out if unreadable. The export answers **501** with the reason (the builder refuses without `allow_placeholder_geometry=True`, kept for structure tests only); the viewer's export button shows the reason (en/es/de) | RC-150 / UT-RC150 (writes the file, reads it back with pydicom) |
| F2 | Opening the lesion analysis or the DIS assessment, recording lesion readings or longitudinal decisions, and propagating a zone map called `persist()`: the unchanged mask was uploaded again, its storage version advanced, and the clinician's next save (sent with the version loaded, `If-Match`) was refused with **409** | Analysis stored through the full save path | `persist_analysis()`: only `analysis_data.<key>` fields of the metadata are updated (dotted-field update), never the mask; not stored when the stored mask changed meanwhile; readings and decisions that could not be stored answer 503 | RC-151 / UT-RC151 |
| F3 | Volumetry used the client's voxel spacing (the viewer always sent `[1, 1, 1]`), for `[1, 1, 1]` the stored mask header (identity 1 mm when the source could not be read at save time), and fell back to 1 mm in silence | Spacing taken from the request | Spacing read from the source image only (`_voxel_spacing_from_source_image`, as the lesion routes); client value ignored; unreadable → 422 `VOXEL_SPACING_UNAVAILABLE`; the viewer no longer sends it and shows the server reason | RC-152 / UT-RC152 |
| F4 | Longitudinal matching one-to-one by IoU ≥ 0.3: a lesion grown ×4 in place (IoU 0.25) became one NEW plus one RESOLVED lesion; two lesions that merged gave one match and a false "resolved"; a split gave false "new" | IoU threshold, one-to-one pairing | Lesions linked when the overlap is ≥ 0.5 of the smaller one; linked lesions form a group (union), classified by total volume; `confluent` / `split` flags and counts; the rule in the result. CAPA-013 candidate labels and controls unchanged | RC-153 / UT-RC153 |
| F5 | Two masks on different grids: `dice 0.0`, volumes 0, difference 0 % next to an `error` field the screen did not read — "Dice 0.000, Δvol 0.0 %" for masks never compared | Zero placeholders | Such a pair has null figures, `comparable: false` and its reason; no comparable pair → 422; the screen shows the reason | RC-154 / UT-RC154 |
| F6a | Local backup written as `<image name>_seg.nii.gz`, read as `<segmentation id>*_seg.nii.gz`: never read back | Two naming rules | Always `{segmentation_id}_seg.nii.gz` | RC-151 |
| F6b | Brain anomaly detection answered 200 with an empty list and confidence 0 — no model exists | Stub left in place | `AnomalyDetectionUnavailableError` → **501** with the reason | RC-155 |
| F6c | LST-AI zone path ran before the parcellation, never compared grids, labelled voxel by voxel (one lesion could get several regions) and forced uncovered voxels to Deep White Matter silently | Order and missing checks | After the parcellation; same grid or refused with the reason (422 when asked for explicitly); lesion by lesion with the shared contact rule; lesions outside every zone marked `zone_coverage: "none"` and counted, with a note | RC-155 |
| F6d | generate-zone-map deleted the stored zone maps even when the new one reached only local memory | No check of the storage tier | Old maps deleted and the link propagated only after a durable save; otherwise `durable: false` and a warning | RC-151 |
| F6e | classify-regions ignored whether the classified mask was stored durably, then stored its analysis anyway | Same | `mask_storage`, `durable` and a `storage_warning` in the answer; no analysis record unless durable | RC-151 |
| F6f | Each server instance analysed its own in-memory copy, also after another instance stored a newer mask | `get_loaded` served the cache | `get_current()`: one metadata query compares the stored mask version with the copy's and reloads when different; used by the analysis, comparison, volumetry and region routes | RC-151 |
| F7a | Patient-document uploads (pending from PRB-035): no size limit, overwritable URL, completion checked only that an object existed | Conditions not signed; nothing read back | Size refused above `MAX_DOCUMENT_UPLOAD_SIZE`; signed declared size and create-only; stored size and SHA-256 read back, object deleted on mismatch | RC-156 / UT-RC156 |
| F7b | Duplicate record-number error put the MRN in the message and the details (pending from PRB-035) | Diagnostic message | "A patient with this record number already exists", no details | RC-156 |
| F7c | `scripts/verify_isbi_migration.py` answered the CAPTCHA with the former `challenge_text` (no longer sent since RC-147) | Script not updated | The operator types the digits of the image (saved to a temporary PNG) on a terminal, or passes an access token in `MSTOOL_ACCESS_TOKEN`; otherwise it stops with instructions. Operator tool, no control | — |

**Ruled out / not as reported**: F1 "fails always" — it fails for the default red and for any colour with red or blue
below 128, not for every colour. The real geometry of F1 could not be taken from the source series (not stored), so
the export is refused rather than "fixed". Every other finding was confirmed as reported.

**Not changed (owner decision)**: the 3 mm rule of `lesion_analysis_service.py` (RC-133) measures centre to centre: a
lesion of 3 voxels at 1 mm measures 2 mm and is not counted. Described only; see §4.

**Found during the work, not changed** (outside the scope given): `PUT /{id}/labels` and the AI-review confirmation
also save the mask again through `persist()` and cause the same 409 on the next save (§4).

## 2. Verification

- Seven backend test files, one per control, with in-memory stand-ins only (a bucket with Cloud Storage generation
  semantics, a metadata store with Firestore field updates, the real `SegmentationService`, the real app routes):
  `test_rc150_dicom_seg_export.py` (writes the DICOM-SEG and reads it back), `test_rc151_analysis_keeps_the_mask.py`
  (analysis keeps generation 1 and the next save with `If-Match: 1` answers 200), `test_rc152_volumetry_spacing_from_source.py`,
  `test_rc153_longitudinal_overlap_matching.py` (synthetic lesions grown ×4, merged, split, remote, touching),
  `test_rc154_comparison_needs_one_grid.py`, `test_rc155_no_silent_results.py`, `test_rc156_document_uploads_and_mrn.py`.
  Frontend: `serverError.prb036.test.ts` (export outcome, server reasons, non-comparable pair).
- Negative controls: one mutation at a time re-introduces a defect in the real source (Class C modules included:
  `dicom_utils.py` 2, `ai_segmentation_service.py` 1) and runs the bound test file
  (`scripts/safety/prb036_negative_controls.py`, offline per PRB-002, executed 2026-12-16 on `092e387`): **23 of 23
  mutations detected** (RC-150: 3, RC-151: 6, RC-152: 2, RC-153: 2, RC-154: 2, RC-155: 4, RC-156: 4); baseline and
  restored 35 passed / 0 failed; restore byte-exact. Record in the JSON file above.
- Client: `npx tsc --noEmit` clean; vitest `serverError.prb036.test.ts` 9 passed; the existing LesionDashboard,
  ControlPanel and translation tests 130 passed (20 files).
- Existing tests whose expectation was the defect were updated and say so: `TestDetectAnomalies` (empty result →
  refusal), the mutual-best IoU test (→ confluent group), DICOM-SEG structure tests (`allow_placeholder_geometry=True`),
  the RC-061 asset test (the real rate is now withheld; the serving machinery is tested with a copy re-bound to the
  rule in force, `tests/unit/rc061_asset_on_rule_in_force.py`), the flags-off identity harness (the PRB-036 fields of
  the comparison answer are the one documented difference), the RC-032 negative-control anchors (moved with the code),
  test doubles given `get_current` / `persist_analysis`.
- The device word list of the verified report (`verified_report.synthetic_payloads`) now also lists a gate-warned
  comparison without a minimum size, so it does not depend on whether the rate is served (found by test RC-125 R4).
- Whole suites (`tests/unit`, `tests/security`, `tests/services`, as `.github/workflows/ci.yml`, offline per PRB-002),
  run on `6ccd9eb` (2026-12-16): unit 5147 passed, 53 skipped, 0 failed; security 142 passed, 5 xfailed; services
  50 passed (1 deselected as in CI). The earlier failure `test_encryption.py::TestEncryptedRedisClient::
  test_set_get_encrypted_value` did not occur in this run (not changed by this work).

## 3. Decisions and limits (proposed — *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95)*)

- **D1 — DICOM-SEG refused (501)** until the source series geometry is stored with the segmentation (UIDs, position
  and orientation per slice, pixel spacing, patient identity) and the mapping NIfTI grid ↔ DICOM frames is verified.
- **D2 — measured false-candidate rate withheld.** The RC-061 rate (8.9 false candidates per patient, 46 % of
  candidates) was measured on the IoU ≥ 0.3 rule; with the overlap rule it no longer applies, so the comparison and
  the report say that no measured rate is available. Re-measuring on the new rule (Paper C pilot data, arm A4) is an
  owner decision (cost).
- **D3 — readings and decisions not stored answer 503**: the clinician sees that nothing was saved (before, the
  answer said "saved" while the record could be lost).
- **D4 — `get_current` checks the mask version only**: an analysis field changed by another instance is not seen
  until reload (fails safe). One extra metadata query per analysis request.
- **D5 — overlap threshold 0.5 of the smaller lesion** (the value the review asked for; proposed). Classified
  by the group's total volume with the existing 20 % change threshold.

## 4. Open — owner actions

1. Severity (Major proposed), HAZ-028 severity S4 / probability P4 → P2, and decisions D1–D5. *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95).*
2. **RC-133, 3 mm rule (not changed):** measured centre to centre, a lesion of 3 voxels at 1 mm gives 2 mm. Keep, or
   measure edge to edge (3 mm for that lesion)?
3. Re-measure the false-candidate rate on the new matching rule (D2) — needs cloud spend; your approval first.
4. `PUT /{id}/labels` and the AI-review confirmation still re-upload the mask (same 409 afterwards).
5. DICOM-SEG: store the source series geometry, then build and verify the real export (D1).
6. Bucket CORS must allow the signed headers for document uploads too (as RC-148), or browser uploads fail.

## Addendum 2026-12-16: assistant card refreshed (RC-117)

The first CI run of PR #95 turned the agent-card check (RC-117, `test_cards.py`) red: F4 (RC-153) changed the matching rule, so the RC-061 rate asset no longer equals the rule and `assistant_rate_sentence()` withholds the measured rate; the ms-clinical-mcp server instructions therefore changed (one sentence, more conservative: every candidate is treated as unconfirmed). This is the intended behaviour, and the control caught it as designed. Card `ms-clinical-assistant` refreshed to version 2026-12-16.1 with its change-log entry (T-3 change, RVP-AGT-001: R-3 = CI run 49713739581; A-1..A-3 offline suites green; A-4 not applicable, no model change; `approved_by` left for the owner). Local run of `tests/agent_platform`: 618 passed, 4 skipped. *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95).*
