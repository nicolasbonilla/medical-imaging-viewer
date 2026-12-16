# CAPA-017 — Full Application Review of 2026-12-15: No Test Covered Whole User Flows or the Published Configuration

**CAPA ID**: CAPA-017
**Date Opened**: 2026-12-16 (DRAFT — opening, severity and actions *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95)*)
**Source**: the full application review of 2026-12-15, recorded in four problem reports, each finding checked in the
code before any change:
[PRB-035](../problem_reports/PRB-035_Security_Review_2026-12-15.md) (server security),
[PRB-036](../problem_reports/PRB-036_Clinical_Chain_Review_2026-12-15.md) (clinical chain),
[PRB-037](../problem_reports/PRB-037_Viewer_Segmentation_Review_2026-12-15.md) (viewer, segmentation and review),
[PRB-038](../problem_reports/PRB-038_Release_Config_Texts_Review_2026-12-15.md) (release, configuration, libraries,
languages and texts).
**Severity**: **Major** (proposed; QP-002 §5) — *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95)*. The device is not in clinical use; the
defects reached the published application (PRB-035 .. PRB-038 §1).
**Owner**: *(to be assigned — a person; the AI coding agent cannot own a CAPA)*
**Status**: DRAFT. Corrections implemented on branch `fix/app-review-2026-12` (local, not pushed). Nothing merged,
nothing deployed. *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95).* Effectiveness is not verified.
**Identifiers**: REQ-SAFE-068 .. REQ-SAFE-086; HAZ-027, HAZ-028, HAZ-029 (new); RC-143 .. RC-168; RC-139, RC-141 and
RC-142 bound to their tests in the manifest by PRB-038. SRS / RMF Addenda L, M, N, O; traceability Annexes L .. O.
**Procedure**: QP-002 (`docs/qms/QP-002_CAPA_Procedure.md`) · SPR-001

---

## 1. Problem

One review of the whole application on 2026-12-15 found, in four areas, defects that unit tests of single functions
could not see and that were in the published application:

- **Server security (PRB-035)**: access and validation gaps across routes, revocation, rate limits, uploads and stored
  rules (RC-143 .. RC-149).
- **Clinical chain (PRB-036)**: a DICOM-SEG with a placeholder geometry, analyses that re-uploaded the mask (the
  clinician's next save refused), volumes computed with a client spacing, longitudinal matching that split one growing
  lesion, figures of incomparable masks shown as zero (RC-150 .. RC-156).
- **Viewer and segmentation (PRB-037)**: unsaved strokes lost without a question, a mask drawn on another image, results
  that looked current while they were not, a Class C worker reading logits as probabilities (RC-157 .. RC-163).
- **Release and texts (PRB-038)**: the client cached for an hour after a release, no referrer, permissions or content
  policy, passkeys bound to another domain, server libraries resolved at build time to untested versions, the
  language fixed to English, performance claims and a short regulatory statement for research tools, requests without
  a time limit, silent tracking failures (RC-164 .. RC-168).

## 2. Common cause

**No test covered a whole user flow or the published configuration.** The tests checked functions one by one: none
drove a flow a user follows across components and routes (open, paint, change image, save, analyse, report; run a tool
and follow its task; leave the viewer by the header), and none read what is actually released — the hosting headers,
the release command, the exact library versions, the texts in the three languages. Each part behaved as its own test
expected; the defects lived between the parts and in the release.

Contributing: (a) library versions given as minimums, so the tested set and the released set could differ;
(b) configuration documented in prose (checklist) without a test that compares it with the release file; (c) records
written by hand and not cross-checked (the SOUP list missed the token-signing library; two version rows said "not
merged" after the merge; three approved controls had no manifest entry).

## 3. Actions

| # | Action | Where | Status |
|---|---|---|---|
| CA-17.1 | Flow tests with the real components and routes and stand-ins only at the network or storage edge: viewer flows (PRB-037: `*.prb037.test.tsx`, RC-157 .. RC-162), server flows with in-memory bucket and metadata store (PRB-036: RC-151, RC-163), header and user-menu flows (RC-168), tool and PACS task tracking (RC-167) | branch `fix/app-review-2026-12` | Implemented — *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95)* |
| CA-17.2 | Tests that read the released configuration: hosting headers (`hosting.prb038.test.ts`, RC-164), release command, checklist, exact pins, SOUP list and SBOM against `requirements.txt`, CI jobs (`test_prb038_release_configuration.py`, RC-165), the three language files (RC-166) | same | Implemented — *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95)* |
| CA-17.3 | The content security policy verified in a real browser on the production build (`scripts/safety/prb038_csp_headless_check.cjs`), before it is enforced | same | Implemented; enforcement is decision 17 below |
| CA-17.4 | Server SOUP pinned exactly; unused libraries removed; test tools out of the server image | same | Implemented — *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95)* |
| CA-17.5 | Every control of the four reports bound in `rc_test_manifest.json` to tests named after it, each with a real negative control, reverted and recorded (`scripts/safety/prb035..prb038_negative_controls.py`) | same | Implemented (records in `records/risk_verification/`) |
| CA-17.6 | Records corrected as facts (PR #92 / #94 rows; SOUP list; SBOM) | same | Implemented — *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95)* |
| CA-17.7 | Client libraries updated within their major versions (`npm audit fix`, never `--force`) | owner's computer | **Open** — blocked by free disk (decision 20) |

**Effectiveness check (proposed)**: at the next full review, no defect of the kinds above (lost work between
components, release configuration that differs from the documented one, untested library versions, untranslated or
overstated texts) found in the published application. *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95).*

## 4. Owner decisions and actions — one list (PRB-035 .. PRB-038, de-duplicated)

Items already closed by a later report are not repeated: PRB-035 §4 item 5 (document uploads signed, MRN in the
error) — closed by RC-156 (PRB-036); PRB-036 §4 item 4 (label and confirmation writes re-upload the mask) — closed by
RC-163 (PRB-037); PRB-037 §4 item 2 (header breadcrumbs) — closed by RC-168 (PRB-038).

*Approvals*

1. **PRB-035**: severity Major; RMF Addendum L, HAZ-027 (new); decisions D1–D8 (400 not 422; input validation in
   detection mode; login rate 5 per minute per address; uniform sign-in errors; no CAPTCHA change; revocation fails
   open within 15 s; websocket kept with per-message authorisation; technicians no longer delete segmentations or
   change documents).
2. **PRB-036**: severity Major; RMF Addendum M, HAZ-028 (new) S4 / P4 → P2; decisions D1–D5 (DICOM-SEG refused until
   the geometry is stored; the false-candidate rate withheld; 503 when not stored; mask version check only; overlap
   0.5 of the smaller lesion).
3. **PRB-037**: severity Major; RMF Addendum N; decisions D1–D5 (mask not lifted; a browser-only segmentation counts as
   unsaved; overlay labelled "NOT co-registered"; Class C worker output convention; 503 for label writes not stored).
4. **PRB-038**: severity Major; RMF Addendum O, HAZ-029 (new) S4 / P3 → P2; decisions D1–D8 of PRB-038 §3 (listed as
   items 17–22 below where they need an action).
5. This CAPA: severity, common cause, actions and effectiveness check; assign a person as owner.

*Publication and cloud settings (nothing is published by these changes)*

6. Publish the branch (server and client) after the approvals; then run `bash test_endpoints.sh`, check the headers
   with the `curl -sI` lines of `DEPLOYMENT_CHECKLIST.md`, and a passkey sign-in on app.mstool-ai.com.
7. Publish the Firestore and Storage rules (`firestore.rules`, `storage.rules`) — check first that nothing outside this
   repository reads the database with a client SDK (PRB-035 §4 item 2).
8. Bucket CORS: allow the request headers `x-goog-content-length-range` and `x-goog-if-generation-match` on the upload
   bucket, for images and documents, or browser uploads fail (PRB-035 §4 item 3, PRB-036 §4 item 6). Not verified.
9. Firestore TTL policy on `revoked_access_tokens.expires_at` (PRB-035 §4 item 4).

*Clinical and measurement choices*

10. RC-133, 3 mm rule: keep it centre to centre (a lesion of 3 voxels at 1 mm measures 2 mm) or measure edge to edge
    (PRB-036 §4 item 2).
11. Re-measure the false-candidate rate on the new matching rule — needs cloud spend; your approval of the cost first
    (PRB-036 D2, §4 item 3).
12. DICOM-SEG: store the source series geometry with the segmentation, then build and verify the real export (PRB-036
    D1, §4 item 5).
13. Server: send visit 2 registered onto visit 1, so the longitudinal overlay can be fused in one grid (PRB-037 D3).
14. Keep the mask across a 3D look (lift it above the 2D view) if the save-or-discard question proves too frequent in
    use (PRB-037 D1).

*Security choices*

15. Strict input validation (blocking) — only after a false-positive study of the keyword patterns on real clinical text
    (PRB-035 D2).
16. A stronger CAPTCHA needs an external service (cost) — keep the account lock and rate limit only, or buy one
    (PRB-035 D5). The operator script `scripts/verify_isbi_migration.py` no longer works since the CAPTCHA answer left
    the response: update or retire it. Optionally retire the unused websocket channel (PRB-035 D7).
17. Content security policy: it ships **report-only**. Enforce it (header name `Content-Security-Policy`) after the
    reports of the published app show no violation, and after one in-browser AI run with WebGPU (onnxruntime needs
    `new Function` there; not exercised in the headless check) (PRB-038 D1).

*Release and library choices (PRB-038)*

18. Passkey domain `app.mstool-ai.com`: passkeys registered on `brain-mri-476110.web.app` stop working and must be
    registered again; users of the web.app address can no longer sign in with a passkey (PRB-038 D2).
19. Server library versions: PyJWT 2.15.1 (the developer environment has 2.10.1, with 16 published advisories),
    google-auth 2.47.0 (the developer environment has 2.35.0, below the minimum), WebAuthn 2.2.0 (the SOUP list said
    2.7.1, which cannot be installed with `cryptography` 43.0.1). Update the developer environment to the pins.
    `cryptography` 43.0.1 keeps 5 published advisories until google-cloud-aiplatform allows a newer one (PRB-038 D3).
20. Client libraries: free disk space (at least 2 GB; 1.6 GB free on 2026-12-16), then in `frontend/` run `npm ci`,
    `npm audit fix` (never `--force`), `npx tsc --noEmit`, the vitest suite and `npx vite build`; record the versions in
    SOUP-001 §5c. 10 advisories (1 critical, 5 high, 4 moderate) remain until then (PRB-038 §4).
21. i18next stays on its major version (moderate advisory, not reachable by others' input); a change to 27.x is its own
    change with a full text check (PRB-038 D7).
22. CALM-MS panel hidden unless `VITE_ENABLE_CALM_MS=true` (and the server routes on); request limits 60 s / 300 s /
    none for transfers; interface language from the browser; the Google, Apple and GitHub sign-in buttons removed
    (PRB-038 D4–D6, D8).
23. The PACS page is mostly in English in every language (found, not changed): translate it in a later change
    (PRB-038 §1).
