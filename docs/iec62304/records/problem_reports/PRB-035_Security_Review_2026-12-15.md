# PRB-035 — Server Security Review of 2026-12-15: Twelve Confirmed Findings

*Software problem report per SPR-001 §1 (layout of PRB-001, as PRB-032). Numbering: next free after PRB-034. GitHub
Issue: not raised — owner action.*

**Problem ID**: PRB-035
**Reporter**: AI coding agent, from the server security review of 2026-12-15; every finding was checked in the code
before any change. Branch `fix/app-review-2026-12` (local, not pushed).
**Date**: 2026-12-15
**Version**: `main` @ `ff27a80` (pre-existing in every case)
**Severity**: **Major** proposed — *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95)*. Unauthorized access to patient data and to data-changing
actions by signed-in users of the wrong role or with a deactivated account (HAZ-010), unverified uploads (HAZ-009) and
disclosure of patient identifiers through logs, caches and open database rules (HAZ-027, new).
**Status**: OPEN — F1–F12 fixed on the branch, not merged, not deployed; the rules files are changed but NOT
published. *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95).*

Requirements: SRS Addendum L (REQ-SAFE-068 .. REQ-SAFE-072). Hazards: HAZ-010, HAZ-009, HAZ-027 (new; RMF
Addendum L). Risk controls: RC-143 .. RC-149. Tests: `backend/tests/unit/test_rc143_*.py` .. `test_rc149_*.py`.
Negative controls: `scripts/safety/prb035_negative_controls.py`, record
`docs/iec62304/records/risk_verification/PRB-035_negative_controls_2026-12-15.json`.

## 1. Findings, cause and fix

No finding was false: all twelve were confirmed in the code at `ff27a80`.

| # | What was found (confirmed) | Cause | Fix (branch) | Control / test |
|---|---|---|---|---|
| F1 | `PATCH /auth/me` accepted `role` and `is_active` (the role check covered only some cases); `get_current_user` trusted the token alone, so a deactivated, locked, demoted or deleted account kept working until its token expired | The own-profile route reused the administrator's update model; the account state was never re-read | `OwnProfileUpdate` (email and full name only, any other field refused: 400 `VALIDATION_ERROR`, the application's convention, not 422); `get_current_active_user` re-reads the stored account (`account_state.py`, cache 15 s) and refuses an unknown, inactive or locked account or a role other than the token's (generic 401; 503 when the store cannot be read and no copy younger than 5 min exists) | RC-143 / UT-RC143 |
| F2 | The rate limit and the input-validation middleware exempted every path (`'/'` in the bypass list, prefix match); the CAPTCHA response carried its own answer (`challenge_text`) | Prefix match on `'/'`; the CAPTCHA was a text challenge | `should_bypass`: `'/'` only by equality, other entries at a path boundary; login limited per address; the segmentation prefix takes the general limit (its 5/min "run" limit would have blocked painting and saving); validation runs on every route in **detection mode** by default (see §3, D2); passwords, tokens and credential blobs are never validated; the validators no longer write the typed value to the audit log; the CAPTCHA is a distorted PNG image, the answer stays on the server | RC-147 / UT-RC147 |
| F3 | Missing permission checks: document `DELETE` (with `hard_delete`) and `PATCH`; segmentation `DELETE`; study creation, series creation, upload init and completion | Routes written before the RBAC sweep | `hard_delete` administrator only, soft delete and `PATCH` need PATIENT_UPDATE; segmentation delete needs SEGMENTATION_DELETE; study, series and upload need IMAGE_UPLOAD | RC-146 / UT-RC146 |
| F4 | Patient identifiers in logs and answers: the request log wrote the concrete path and the query (record numbers, file names, tokens); the patient-creation log wrote the MRN; the MRN lookup answered "Patient with MRN … not found"; `GET /auth/me` accepted `?token=` | Logging of `request.url`; diagnostic messages | Logs carry the route template only (`/api/v1/patients/by-mrn/{mrn}`), never the query; no MRN in the creation log; MRN 404 is "Patient not found" (as a refused authorization); `/me` reads the bearer header only | RC-149 / UT-RC149 |
| F5 | Uploads: the signed URL had no size limit and allowed overwriting; completion trusted the client's size and checksum; any extension was stored | The signed URL carried no conditions; completion did not read the object | Signed headers `x-goog-content-length-range: 0,<MAX_UPLOAD_SIZE>` and `x-goog-if-generation-match: 0` (returned to the client, which sends them); completion reads the real size, the first bytes (DICOM `DICM` at 128; NIfTI-1/2 header; gzip then NIfTI header) and the SHA-256 from storage, and deletes a refused object; extension allow-list `.dcm .dicom .nii .nii.gz` | RC-148 / UT-RC148 |
| F6 | `firestore.rules` let any signed-in Firebase user read and write patients, studies and documents; `storage.rules` let any signed-in user read and write every patient's images, documents and segmentations | Rules from the prototype | Both files deny everything (the server uses the Admin SDK, which the rules do not govern; the web client does not use Firebase). **Not published** | RC-149 / UT-RC149 |
| F7 | Passkey sign-in did not read the stored account (inactive or locked accounts could start and complete it); passkeys survived the deletion of their user | The passkey routes used the in-memory copy; deletion did not touch `webauthn_credentials` | Begin and complete read the store (`find_stored_user`) and refuse before verifying; deleting a user deletes its passkeys (`passkey_cleanup.py`), the count is in the audit record | RC-145 / UT-RC145 |
| F8 | Care-team revoke (`DELETE /patients/{patient_id}/care-team/{assignment_id}`) revoked an assignment of any patient | The service did not compare the record's patient with the route's | `revoke(..., patient_id)` answers 404 "Assignment not found" on a mismatch or without a patient id | RC-146 / UT-RC146 |
| F9 | Token revocation lived in one process (a logout on one Cloud Run instance left the token valid on the others); errors returned details of the token failure | Per-process set; diagnostic messages | Revocation list in Firestore `revoked_access_tokens/{jti}` with `expires_at`, behind an interface tests replace (`revocation_store.py`); negative cache 15 s; one generic message "Could not validate credentials" | RC-144 / UT-RC144 |
| F10 | Account enumeration: locked and inactive accounts answered 403 with their state; passkey begin answered differently for an unknown user and for a user without passkeys | Diagnostic messages | Same 401 "Incorrect username or password" as a wrong password; passkey begin and complete always "Invalid credentials" (see §3, D4) | RC-145 / UT-RC145 |
| F11 | Security headers only on some answers; patient images could be kept by shared caches (`Cache-Control: public, max-age=3600` on two NIfTI routes) and masks were `no-cache`, not `no-store`; the API description (`/api/docs`, `/api/redoc`, `/api/openapi.json`) served in production | Headers set per route; docs always on | Baseline middleware on every answer (nosniff, frame DENY, no referrer, HSTS, `no-store` when absent); `private, no-store` on NIfTI, mask and conformal data; docs off in production | RC-149 / UT-RC149 |
| F12 | The websocket channel authorized the connection, never the file id of each message | No per-message check | Per message: account state re-read and `require_imaging_access` on the file id; the same "File not found" when it does not exist or may not be seen. The client does not use the channel (feature flag only) and its slice call (`imaging_service.get_slice`) does not exist, so it was never functional; it is kept, authorized, not retired | RC-146 / UT-RC146 |

## 2. Verification

- Seven test files, 57 test functions (93 cases), all with fake objects (no cloud): `test_rc143_account_state_every_request.py`,
  `test_rc144_shared_token_revocation.py`, `test_rc145_passkeys_and_uniform_signin_errors.py`,
  `test_rc146_role_checks_on_changing_routes.py`, `test_rc147_request_limits_validation_captcha.py`,
  `test_rc148_upload_integrity.py`, `test_rc149_exposure_headers_logs_rules.py` (helpers `prb035_helpers.py`).
- Negative controls: one or more mutation per control re-introduces the defect in the real source, one at a time
  (`scripts/safety/prb035_negative_controls.py`): **22 of 22 mutations detected** (RC-143: 2, RC-144: 1, RC-145: 3,
  RC-146: 5, RC-147: 3, RC-148: 3, RC-149: 5); baseline and restored 93 passed / 0 failed. A first run detected 21 of
  22: the log mutation sat on a branch of `route_template` the request log does not use; it was moved to the call
  site (the real defect) and the whole run repeated. Record in the JSON file above.
- Existing tests whose expectation was the defect were updated and say so (locked/inactive sign-in 403 → 401; the
  input-validation middleware is no longer bypassed for every path; websocket admission needs a stored account).
- Whole suites (`tests/unit`, `tests/security`, `tests/services`, offline per PRB-002): see the traceability matrix
  row and the PR description. Final run on `f4dcf7b` (2026-12-15): 5092 passed, 1 failed, 53 skipped, 5 xfailed
  (before: 4948 passed, the same 1 failed). Pre-existing failure, unchanged: `tests/security/test_encryption.py::
  TestEncryptedRedisClient::test_set_get_encrypted_value`.

## 3. Decisions and limits (proposed — *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95)*)

- **D1 — 400, not 422.** An extra field on `PATCH /auth/me` is refused with 400 `VALIDATION_ERROR` (`extra_forbidden`),
  the application's format for every validation error; no route answers 422.
- **D2 — input validation in detection mode.** The middleware now runs on every route, but
  `INPUT_VALIDATION_STRICT` defaults to **False**: a detection is logged and audited, the request goes on. Reasons: the
  keyword patterns match ordinary clinical text by substring (a surname "Richard" contains CHAR, "stable" contains
  TABLE), and PRB-032 §4 asks for a false-positive check before blocking. The RMF precondition (no typed value in the
  audit log) is met. PRB-032 C1–C5 (detection gaps) remain open; C3 is now covered on the upload path by RC-148
  (content checked at completion). Blocking needs the owner's decision after a false-positive study.
- **D3 — rate limit.** Login 5 per minute per address: a hospital behind one address shares that budget. The
  segmentation routes take the general limit (100 per minute).
- **D4 — uniform sign-in errors (user experience).** A locked legitimate user reads "Incorrect username or password"
  for the 30 minutes of the lock, and an inactive one always; the lock, its end and the reason are in the log and the
  audit trail for an administrator. This was chosen over telling an attacker which accounts exist.
- **D5 — CAPTCHA.** An image can still be read by OCR; the brute-force controls remain the account lock and the rate
  limit. A stronger challenge needs an external service (cost; owner decision).
- **D6 — revocation fails open.** If the revocation store cannot be read, a token is accepted (logged as
  `ACCESS_REVOCATION_STORE_UNAVAILABLE`); a logout takes effect on other instances within 15 s, a deactivation within
  15 s (account-state cache). Tokens live 15 min (RC-068).
- **D7 — websocket.** Kept with per-message authorization; the token may still arrive in the query of the websocket
  URL (RC-017, browsers cannot set headers on websockets). Retiring the unused channel is an option.
- **D8 — role changes.** Technicians can no longer delete segmentations or change or delete documents.

## 4. Open — owner actions

1. Severity (Major proposed) and the decisions D1–D8. *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95).*
2. **Publish the rules** (`firestore.rules`, `storage.rules`) — not done by this change; check first that nothing
   outside this repository reads the database with a client SDK.
3. **Bucket CORS**: allow the request headers `x-goog-content-length-range` and `x-goog-if-generation-match` on the
   upload bucket, or browser uploads fail. Not verified.
4. **Firestore TTL policy** on `revoked_access_tokens.expires_at` (so expired entries are removed).
5. The document upload flow (`document_service_firestore.py`) does not yet sign size and no-overwrite conditions; the
   MRN-conflict error of patient creation still returns the MRN in its details (to the caller only, not logged).
   The operator script `scripts/verify_isbi_migration.py` answered the CAPTCHA with the leaked `challenge_text`; it no
   longer works after this change (left unchanged).
6. Strict input validation (D2) and a stronger CAPTCHA (D5).

## Addendum 2026-12-16: integration-test fixture after the first CI run

The first CI run of PR #95 failed 13 integration tests (`tests/integration`, not run locally before) with 401: their shared `async_client` fixture signs a token for an account (`test-user-001`) that exists in no user store, and RC-143 now refuses such a token on every request — the control working as designed. The fixture now places that account (active, admin, the token's role) in an in-memory user store, both as the routes' `get_user_storage` and as the RC-143 account reader, and removes both afterwards; nothing reaches a cloud service. Production code unchanged. Local run: integration 25 passed, 1 failing only because the local environment lacks `webauthn` (installed in CI); security suite 142 passed, 5 expected failures. Lesson: the integration directory is part of the offline suite to run before a push. *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95).*
