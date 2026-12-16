# PRB-037 — Review of 2026-12-15: Viewer, Segmentation and Review Findings (Client Side)

*Software problem report per SPR-001 §1 (layout of PRB-001, as PRB-035 and PRB-036). Numbering: next free after
PRB-036. GitHub Issue: not raised — owner action.*

**Problem ID**: PRB-037
**Reporter**: AI coding agent, from the review of 2026-12-15 (viewer, segmentation and review findings); every finding
was checked in the code before any change. Branch `fix/app-review-2026-12` (local, not pushed).
**Date**: 2026-12-16
**Version**: branch `fix/app-review-2026-12` @ `954f0df` (the defects pre-exist on `main`)
**Severity**: **Major** proposed — *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95)*. Brush work lost without a question or stored as an
assumed 256 × 256 × 1 record, strokes marked saved that were not, a saved segmentation drawn and painted over another
image (HAZ-028, HAZ-006); a zone map stretched over another matrix (HAZ-005); a lesion table and a report that look
current while they are not, readings dropped in silence (HAZ-008, HAZ-003); longitudinal results of another pair and an
overlay not marked as unregistered (HAZ-007); stale 3D volumes (HAZ-009); an in-browser screening score read with the
wrong rule (HAZ-004, Class C, off by default).
**Status**: OPEN — items 1–16 fixed on the branch, not merged, not deployed. *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95).*

Requirements: SRS Addendum N (REQ-SAFE-078 .. REQ-SAFE-082). Hazards: HAZ-028, HAZ-006, HAZ-005, HAZ-008, HAZ-003,
HAZ-007, HAZ-009, HAZ-004 (all existing; RMF Addendum N). **HAZ-029 and HAZ-030 not used.** Risk controls:
RC-157 .. RC-163. Tests: `frontend/src/**/*.prb037.test.ts(x)` (11 files), `backend/tests/unit/
test_rc163_metadata_writes_keep_the_mask.py`. Negative controls: `scripts/safety/prb037_negative_controls.py`, record
`docs/iec62304/records/risk_verification/PRB-037_negative_controls_2026-12-15.json`.

## 1. Findings, cause and fix

Paths relative to `frontend/src` unless stated.

| # | What was found (checked) | Cause | Fix (branch) | Control |
|---|---|---|---|---|
| 1 | Selecting another image, switching to 3D or to several panels unmounts `ImageViewer2D`, where the mask lives (`useSegmentationData` → `useSegmentationMask`): unsaved strokes were lost without a question. Remounted with a `local-` (browser-only) segmentation, the brush painted nothing and Save created a **256 × 256 × 1** record on the server | The mask lives in a view that unmounts; the create used `dims ?? {256, 256, 1}` | Every such action asks first when there is unsaved work (`utils/unsavedWork.ts`: image, 2D/3D, layout, back, open/close/create segmentation); a `local-` segmentation mounted without its mask is closed with a notice; a create needs the mask in memory (never an assumed size). The mask was **not** lifted above the view (§3 D1) | RC-157 |
| 2 | The segmentation panel's "unsaved" dot, its Save button and its close question used the store's `isDirty` (label edits only), never brush strokes; opening or creating a segmentation from the viewer replaced unsaved work without a question | Two "dirty" flags, one read | `isDirty || hasUnsavedMaskChanges` for the dot, Save and close (OK saves first and closes only if the save succeeded; Cancel asks "close without saving?"); the viewer's open / create ask like the draft import | RC-157 |
| 3 | A saved segmentation was opened over whatever image was shown (or the first preprocessed one) and drawn / painted there — stretched or cut, strokes at the wrong voxels | `handleOpenSegmentation` ignored `file_id`; the canvas drew any mask | The image whose `gcs_object_name` equals the segmentation's `file_id` is selected (a notice when it is not in the study); the canvas draws and paints a mask only on its own grid (columns × rows, or swapped as RC-031, and the slice count), otherwise nothing is drawn, the brush is off and a notice names both grids (as `NiivueViewer2D`) | RC-159 |
| 4 | Strokes painted while a save was uploading were marked saved | `isDirty: false` after any successful upload | An edit counter read before the copy; saved only when it did not change | RC-158 |
| 5 | A mask answer arriving after another segmentation was opened (or a new one started, or the mask closed) replaced it | No identity per load | A number per load; a new load, `initEmptyMask` and `clearMask` advance it; an answer with an older number is discarded (also its error); the label values are published only for the segmentation still open | RC-158 |
| 6 | A double click on Save of a new segmentation created two records; a create that succeeded followed by a failed upload created a second record at the retry | No guard; the server id was dropped | One save at a time (`saveInFlightRef`; the store's `isSaving` now set; both Save buttons disabled while saving); the record created by a failed attempt is kept and reused; the AI-draft original is stored once | RC-158 |
| 7 | The lesion table was never marked outdated after a save (it compares `modified_at`, which the save did not update), nor while strokes were unsaved | `modified_at` not updated in the client | The save sets `modified_at`; the table is "Outdated" while the open mask has unsaved strokes (own tooltip) | RC-160 |
| 8 | The report used the stored segmentation while unsaved changes were on screen, and both lesion reads ended in `.catch(() => null)`: a report without the lesion data, in silence | No check; errors swallowed | Report refused with a notice while the open segmentation has unsaved work; a read that fails is named ("Lesion data missing: …") and the report is not requested | RC-160 |
| 9 | Longitudinal: an answer for a pair no longer selected was shown (also its overlay); the 2D visit overlay laid the two raw masks voxel on voxel with no warning. PRB-036 now sends `confluent` / `split` per change; the table did not show them | No pair check; the server does **not** return a registered visit-2 mask (only `registration_applied` and the subtraction volume) | Answers, errors and loading resets of another pair discarded (`selectedPairRef`); the overlay is marked "NOT co-registered" (store flag `longitudinalOverlayRegistered`, always false until the server sends a registered mask — §3 D3); "Confluent" / "Split" badges with tooltips | RC-161 |
| 10 | 3D view: the niivue instances were never released (one WebGL context more per load) and a load replaced while running could still write to the shared reference | No cleanup; `cancelled` checked once | `cancelled` checked after every await; each load releases its own instances (`cleanup()`) when replaced or unmounted; canvases keyed per load (as `NiivueViewer2D`) | RC-162 |
| 11 | The 2D zone map was stretched over an image of another matrix (also the zone colouring of lesions) | No grid check | Drawn only when columns, rows and slices match the image | RC-159 |
| 12 | (PRB-036 §4 item 4) Changing the labels and confirming the AI review called `persist()`: the unchanged mask was uploaded again, its version advanced and the clinician's next save got **409** | Full save path for metadata | `SegmentationService.persist_metadata_fields()` — as RC-151: only the named top-level fields (and `modified_at`) of the metadata document are updated, never the mask; refused (409) when another session stored a newer mask; the review binding enforced first (a voided confirmation stored too); a first durable save still runs `persist()`; not stored → 503 and the cached change discarded | RC-163 |
| 13 | The brush painted a disc while the cursor showed a square (the default shape) or an ellipse half a voxel off | Two rules | One rule (`utils/brushFootprint.ts`) for the paint and the cursor; the shape passed to `paintStroke` | RC-162 |
| 14 | The wheel during a stroke painted other slices that undo could not restore | One undo snapshot per stroke | A slice change mid-stroke takes that slice's snapshot before painting it | RC-162 |
| 15 | A CVS / PRL reading the server refused stayed on screen as chosen, with no warning | `catch` only logged | The error is shown (with the server's reason) and the drop-down goes back to the stored value | RC-160 |
| 16 | `edgeAI.worker.ts` (**Class C**, off by default) applied softmax only when a value lay outside [0, 1] — two logits inside [0, 1] (e.g. 0.2 / 0.9) were read as probabilities; answers had no request id, so a score for an earlier slice could be shown for the current one | Range heuristic; no ids | Output read as the model declares it by its output name (`logits` → softmax; `probabilities` / `probs` → checked, used as given); anything else, or not two finite values → no score (error); every answer carries its request id; `useEdgeAI` uses only the latest load / classify answer | RC-162 |

**Ruled out / not as reported**: none of the sixteen findings was false. Item 12: the client never calls `PUT /labels`
(the label editor keeps labels in the store and saves them with the mask), so the 409 after a label change reaches users
only through other clients; the route was fixed anyway. Item 9: the server cannot provide a registered visit-2 mask
today, so the overlay is labelled instead of being fused only in the registered grid (§3 D3).

**Found during the work, not changed**: the breadcrumbs of the page header (`AppHeader`) leave the viewer by in-app
navigation without the unsaved-work question (`handleBack` asks; the breadcrumbs do not). Closing the tab already warns
(browser "leave page?"). Listed in §4.

## 2. Verification

- Client (vitest, one file per area, the real components with mocked API calls): `ViewerApp.prb037` (open on the own
  image; asks before image / layout / close), `SegmentationPanel.prb037` (dot, Save, close; 2D/3D switch),
  `useSegmentationData.prb037` (local without mask closed, no create; one save at a time; retry reuses the record;
  `modified_at`), `useSegmentationMask.prb037` (edit counter, load numbers; painted footprint = cursor outline for
  square and circle, sizes 1, 3, 5, 6), `SegmentationCanvasLocal.prb037` (mask and zone map only on their grid, notice,
  brush off; overlay notice; brush shape; wheel mid-stroke), `LesionDashboard.prb037`, `AIReportPanel.prb037`,
  `LongitudinalCompare.prb037` (pair race; badges), `ImageViewer3D.prb037` (instances released on a new load, on
  unmount, also when the load was still running), `edgeAI.worker.prb037` (Class C: declared output, refusals, request
  ids), `useEdgeAI.prb037` (stale answers discarded).
- Server: `test_rc163_metadata_writes_keep_the_mask.py` end to end with the PRB-036 in-memory stand-ins (bucket with
  storage generations, metadata store with field updates, the real service and routes): label change, then save with
  `If-Match: 1` → 200 and the mask object untouched; AI confirmation, then save with the loaded generation → 200; a
  label change not stored → 503; labels over a mask another session replaced → 409.
- Negative controls (`scripts/safety/prb037_negative_controls.py`, one mutation at a time, the Class C worker included,
  backend offline per PRB-002): see the record; result in §2a.
- Existing tests whose expectation was the defect were updated and say so: `useSegmentationData.flamesDraft` rc131
  retry (a retry now reuses the record; the draft original is not sent a second time); the test doubles of
  `test_rc047_ai_draft_provenance.py` and `test_rc131_rc132_lesion_review_record.py` got `get` / `update` (the routes now
  read the document and update fields of it). `AIReportPanel.errorCodes` (no `startsWith(` in the panel) holds: the
  unsaved-work check moved to `utils/unsavedWork.ts`.
- Texts: 18 new keys in English, Spanish and German (`segmentation`, `viewer`, `longitudinal`, `lesions`, `report`).

### 2a. Results

- **Negative controls** (`scripts/safety/prb037_negative_controls.py`, executed 2026-12-16 on `a7f00b5`, backend
  offline per PRB-002): **38 of 38 mutations detected by a failing test** (RC-157: 8, RC-158: 4, RC-159: 4, RC-160: 6,
  RC-161: 3, RC-162: 9 — of them 3 in the Class C worker `edgeAI.worker.ts`, RC-163: 4); baseline and restored 62
  passed / 0 failed, exit 0; restore byte-exact. A first run counted a non-zero vitest exit as detection: the exit came
  from an unhandled error of an incomplete report stand-in in `AIReportPanel.prb037.test.tsx` (fixed), and one
  mutation (the report's unsaved-work guard, hidden behind the disabled button) was "detected" only by that exit. The
  script now counts failing tests only, requires a baseline exit 0, and that mutation now removes the panel's
  unsaved-work check itself. After the run, the rc162 test names of `useSegmentationMask.prb037.test.ts` were changed
  from a template literal to a quoted prefix (the manifest gate reads `it('rc162 `); assertions unchanged, so that
  file's hash in the record is of the version before the rename.
- **Client**: `npx tsc --noEmit` clean; whole vitest suite (`--pool=threads`): 133 files, 952 passed, 3 skipped,
  0 failed.
- **Server** (offline per PRB-002, as `.github/workflows/ci.yml`): `tests/unit` 5200 passed, 53 skipped, 1 failed —
  the manifest gate on the rc162 test names (fixed as above; `test_risk_control_manifest.py` then 905 passed);
  `tests/security` 142 passed, 5 xfailed; `tests/services` 50 passed (1 deselected as in CI).

## 3. Decisions and limits (proposed — *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95)*)

- **D1 — the mask is not lifted above the 2D view.** The confirmation closes the hazard with a smaller change; lifting
  `useSegmentationData` to `ViewerApp` would re-render the whole viewer page on every brush event, would keep a mask
  in memory over images of another grid, and in-app navigation would still drop it. Proposed as a later usability
  improvement (keep the strokes across a 3D look).
- **D2 — "unsaved work" includes a browser-only (`local-`) segmentation** even with no stroke: leaving it loses it.
- **D3 — the visit overlay stays drawn, labelled "NOT co-registered".** Fusing only in the registered grid needs the
  server to send visit 2 resampled onto visit 1 (bit-packed, about the size of one mask). Proposed server change.
- **D4 — Class C worker output convention**: a model is scored only when its output tensor is named `logits` or
  `probabilities` / `probs`. A model exported with another name gives no score until renamed (the feature is off).
- **D5 — label and confirmation writes that are not stored answer 503** and the cached change is discarded (as RC-151
  D3), never "saved".

## 4. Open — owner actions

1. Severity (Major proposed); hazards and controls of RMF Addendum N; decisions D1–D5. *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95).*
2. Breadcrumbs of the page header leave the viewer without the unsaved-work question (in-app navigation). Proposed:
   the same question through a router blocker.
3. Server: send visit 2 registered onto visit 1 so the overlay can be fused in one grid (D3).
4. Lifting the mask above the 2D view (D1), if the confirmation proves too frequent in use.
