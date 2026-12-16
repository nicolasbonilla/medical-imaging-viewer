# PRB-038 — Review of 2026-12-15: Release, Configuration, Libraries, Languages and Texts

*Software problem report per SPR-001 §1 (layout of PRB-001, as PRB-035 .. PRB-037). Numbering: next free after
PRB-037. GitHub Issue: not raised — owner action.*

**Problem ID**: PRB-038
**Reporter**: AI coding agent, from the review of 2026-12-15 (release, configuration, libraries, languages and texts);
every finding was checked in the code and configuration before any change. Branch `fix/app-review-2026-12` (local, not
pushed).
**Date**: 2026-12-16
**Version**: branch `fix/app-review-2026-12` @ `356b36e` (the defects pre-exist on `main`)
**Severity**: **Major** proposed — *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95)*. After a release a browser could keep the previous client for
an hour (HAZ-029, new); no referrer, permissions or content policy (HAZ-027, HAZ-010); passkeys bound to another domain
and server libraries resolved at build time to versions never tested (HAZ-029); the interface language fixed to
English, performance claims and a short regulatory statement for research tools (HAZ-001); requests with no time limit
and silent tracking failures (HAZ-013, HAZ-012); the header links leaving the viewer without the unsaved-work question
(HAZ-028).
**Status**: OPEN — fixed on the branch, not merged, not deployed, except item 3 (client libraries: blocked by free
disk). *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95).*

Requirements: SRS Addendum O (REQ-SAFE-083 .. REQ-SAFE-086; REQ-SAFE-078 (a) extended). Hazards: **HAZ-029 (new)**,
HAZ-027, HAZ-010, HAZ-001, HAZ-013, HAZ-012, HAZ-028 (RMF Addendum O). **HAZ-030 not used.** Risk controls: RC-164 ..
RC-168; RC-139, RC-141 and RC-142 added to the test manifest. Tests: `frontend/src/**/*.prb038.test.ts(x)` (10 files),
`backend/tests/unit/test_prb038_release_configuration.py`; RC-139 tests renamed `rc139`. Negative controls:
`scripts/safety/prb038_negative_controls.py`, record
`docs/iec62304/records/risk_verification/PRB-038_negative_controls_2026-12-15.json`. Browser check:
`scripts/safety/prb038_csp_headless_check.cjs`, record `PRB-038_csp_headless_check_2026-12-16.json`.
Common cause and the single list of owner decisions of PRB-035 .. PRB-038: **CAPA-017**.

## 1. Findings, cause and fix

| # | What was found (checked) | Cause | Fix (branch) | Control |
|---|---|---|---|---|
| 1 | Hosting: only the literal path `/index.html` had a no-cache rule; header rules match the requested path before the rewrite, so `/login`, `/app/...` (served as `index.html`) took the hosting default `max-age=3600`; other unversioned files likewise. After a release a browser could keep the old client for an hour against the new server | Rule on the file name, not on the requested paths | Two regular expressions that cannot both match: every path outside `/assets/` → `no-cache`; `/assets/...` (fingerprinted by the build) → `public, max-age=31536000, immutable`; the old image / js / css rules removed | RC-164 |
| 2 | No Referrer-Policy, Permissions-Policy or content security policy | Not specified | `strict-origin-when-cross-origin`; camera, microphone, geolocation, payment off; a policy with the production API origin, storage, `'wasm-unsafe-eval'` (onnxruntime), `blob:` / `data:` where the viewer needs them, no framing, no `unsafe-eval` — **report-only** (D1) | RC-164 |
| 3 | `npm audit --omit=dev` in `frontend/`: 10 advisories (1 critical protobufjs; high: react-router, react-router-dom, @remix-run/router, axios, form-data; moderate: @protobufjs/utf8, fflate, follow-redirects, i18next); all but i18next fixable within their major versions | Not run since the last lock | **Not applied**: free disk 1.7 GB then 1.6 GB, below the 2 GB floor — stopped as instructed; the `node_modules` link was not removed and nothing was installed. Recorded in SOUP-001 §5c | — (§4) |
| 4 | i18next fix only in 27.x (major) | — | Not upgraded; the advisory (GHSA-6jcc-5g8w-32mx, recursion in `deepExtend`) is not reachable by others' input (only the app's own three bundled files are loaded); reasoning and residual risk in SOUP-001 §5c (D7) | — |
| 5 | `cloudbuild.yaml` did not set `WEBAUTHN_RP_ID` / `WEBAUTHN_ORIGIN`; `config.py` defaults to `brain-mri-476110.web.app`, users open `app.mstool-ai.com`: passkey sign-in fails there | Domain moved, release file not updated | Both set to `app.mstool-ai.com` in the release command; table with values in `DEPLOYMENT_CHECKLIST.md`; consequence for existing passkeys stated (D2). Production itself was not queried (no cloud) | RC-165 |
| 6 | No session affinity | — | `--session-affinity` added; the checklist says it is best effort and does **not** replace keeping state in Firestore. `--cpu-throttling` and `--min-instances` not touched (a test checks both) | RC-165 |
| 7 | The PACS import runs in the background on the server and can take minutes; the page said only "Import started" | — | The toast and a notice under "Import Jobs" say so, in three languages | RC-167 |
| 8 | Server SOUP pinned with `>=` (PyJWT, webauthn, nilearn, google-auth and the Google libraries): each image build took the newest release, never tested | Minimum versions | Exact pins: PyJWT 2.15.1, webauthn 2.2.0, nilearn 0.13.1 (see Addendum 2), google-auth 2.47.0, google-auth-oauthlib 1.2.1, google-auth-httplib2 0.2.0, google-api-python-client 2.147.0, google-cloud-storage 3.7.0 (google-cloud-aiplatform was already exact). Where the developer environment met the minimum its version was kept; PyJWT 2.15.1 instead of the environment's 2.10.1 (16 published advisories, none for 2.15.1), google-auth 2.47.0 because the environment's 2.35.0 is below the minimum (D3) | RC-165 |
| 9 | python-jose and passlib installed, imported by no module (AST scan of `app/`; mentioned only in comments and documents); python-jose 3.3.0 has 3 published advisories | Left over | Removed; a test checks no module imports them | RC-165 |
| 10 | pytest and pytest-asyncio in `requirements.txt` (shipped in the server image) | — | Moved to `requirements-test.txt` (exact); every CI job that runs pytest installs those pins (`ci.yml` unit and agent-platform jobs, `negative-controls.yml`) | RC-165 |
| 11 | SOUP list: PyJWT — the library that signs and checks the tokens — not recorded; WebAuthn recorded as 2.7.1, which cannot be installed with the pinned `cryptography` 43.0.1; SBOM: aiplatform tagged with the wrong SOUP id (BE-018 instead of BE-012) | Records not cross-checked | SOUP-001 v1.4 draft (BE-031 PyJWT, BE-032..BE-035 Google libraries and `cryptography` with its 5 advisories; BE-013 2.2.0; BE-017 removed); SBOM version 2 (32 components); a test compares both with `requirements.txt` | RC-165 |
| 12 | `lng: 'en'` in `i18n/config.ts`: the language detector's result and the user's stored choice were ignored | Fixed in the code | Removed; `supportedLngs` en / es / de; a regional browser language reduced to its base (es-CO → es) | RC-166 |
| 13 | Keys missing between the three languages (comparison, viewer window levels, segmentation tools, original / preprocessed images); the Spanish and German `clinical.*` block without accents and umlauts ("investigacion", "Laesion", "fuer") | Hand-edited files, no key test | Keys added in all three; accents and umlauts restored; a test compares the key sets and checks the accents. The files also held duplicate keys (en / de: `error`, `colormap`, `viewMode`; es: the same and `windowLevel`); a JSON parser keeps the last value — the one the app already showed — and the rewritten files keep exactly that | RC-166 |
| 14 | `flamesDesc` carried performance figures and comparisons with other tools, the card a "Recommended" label, and the statement read only "Research use only" | Marketing text in a clinical tool | Neutral description; no label; the full statement in all three languages: "Research use only: not a CE-marked medical device and not FDA-cleared" / "Solo investigación: no es un producto sanitario con marcado CE ni autorizado por la FDA" / German equivalent; the same in the result disclaimer of the server | RC-166 |
| 15 | Sign-in: Google, Apple and GitHub buttons that only announced "coming soon"; passkey messages in English only | Placeholders shipped | Buttons removed; the passkey block shown only where the browser supports it; its messages translated; the server's reason shown on failure | RC-166 |
| 16 | Clinical tools: a tool not offered read "Unavailable"; a refused run showed "Request failed with status code 503"; a task whose progress could not be read stopped polling in silence and stayed "running" | — | "Not enabled on this installation" (translated); the server's `detail` (`messageFromRequestError`); the task ends as failed with the reason | RC-166, RC-167 |
| 17 | The CALM-MS (conformal) panel was always shown, while its server routes answer 404 when switched off (the default) | No client flag | Shown only with `VITE_ENABLE_CALM_MS=true` (off in `.env.production`) (D4) | RC-167 |
| 18 | The shared API client had no time limit | — | 60 s by default with a translated message; 300 s for analyses computed while the request is open; none for large uploads and downloads (masks, volumes, NIfTI) (`services/requestTimeouts.ts`) (D5) | RC-167 |
| 19 | `studyAPI.search` called `GET /studies/search`, which the server reads as a study id; `useStudySearch` used it; nothing used either | Dead code | Both removed | RC-167 |
| 20 | The header's logo, Research and breadcrumb links and the user menu's Profile / Sign out left the viewer without the RC-157 question (PRB-037 §4 item 2) | No guard on the header | `confirmLeave` passed from the viewer; Cancel stays | RC-168 |
| 21 | `rc_test_manifest.json` had no entry for RC-139, RC-141, RC-142 | Not added at merge | Entries with their real tests; the RC-139 tests renamed `rc139` (assertions unchanged); negative controls run (§2a). RC-140 does not exist | manifest |
| 22 | RMF rows 1.29 / 1.30 and SRS rows 1.26 / 1.27 said PR #92 and PR #94 were "not merged, not deployed" | Not updated after the merge | Corrected as a fact: merged into `main` (`f506270`, `ff27a80` — checked in git), published (server image `ff27a80`, checked 2026-12-15 by the review; not re-checked here, no cloud). The proposed acceptabilities of HAZ-020 .. HAZ-026 unchanged | — |
| 23 | `backend/startup.py` said the heavy libraries are imported lazily | Out of date | Docstring corrected: importing `app.main` loads numpy, scipy, nibabel and pydicom (measured, about 3 s); SimpleITK, OpenCV and pandas are not loaded at import | — |

**Ruled out / not as reported**: none of the findings was false. Item 3 (client libraries) is not done because of the
disk, not because it was wrong. Two items could not be re-checked against production, because this work makes no call
to the cloud: that the published server lacks the `WEBAUTHN_*` settings (the release file and the defaults show it),
and the published cache headers (the hosting rules show them).

**Found during the work**:

- **Fixed**: the mindGlide tool was described as "SOTA … 60 % better than SAMSEG, 20 % better than WMH-SynthSeg" in the
  tool list the server sends, "SOTA … (Nature Comms 2025)" in the Class C service `ai_segmentation_service.py` (text
  only — *code review required, Class C*), and the FLAMeS route's API documentation carried "Dice 0.74 / F1 0.78,
  outperforming SAMSEG, LST-LPA and LST-AI". All neutral now; a test reads every string of those files (RC-166).
- **Not changed**: the PACS page is mostly in English in every language (§4); `cryptography` 43.0.1 keeps 5 published
  advisories (pinned with google-cloud-aiplatform; SOUP-001 BE-035); `pytest` 8.3.3 has 1 published advisory (temporary
  folders; test tool only); `python-dotenv` stays `>=` (not in the named list).
- **Browser check, first run**: the first headless run of the content-policy check did not map the production API
  host to a closed local port; the login page may then have sent one anonymous `GET /api/v1/auth/registration` (a
  read of whether registration is open, no data) to the production server. The run's log does not record it either
  way. The second run, recorded, mapped the host (`ERR_CONNECTION_REFUSED` only).

## 2. Verification

- **Hosting** (`hosting.prb038.test.ts`, RC-164): the rules applied to real paths (`/`, `/login`, `/app/...`,
  `/index.html`, `/vite.svg`, the model file, near misses such as `/assets`, `/assetsx/y.js`, `/b/assets/x.js`, and the
  fingerprinted `/assets/...` files), exactly one Cache-Control per path, the security headers on every
  path, the policy's directives, and its API origin equal to the one of `.env.production`.
- **Content policy in a real browser** (`prb038_csp_headless_check.cjs`): the production build (`npx vite build`)
  served locally with the `firebase.json` headers, the report-only policy **enforced** for the test, headless Edge, the
  production API host mapped to a closed local port. Result: the login page rendered; WebGL2, a `blob:` worker,
  WebAssembly instantiation, compilation of the real onnxruntime `.wasm`, `fetch` of `data:` and `blob:`, and the
  in-browser FLAMeS module worker all worked; `new Function` blocked (expected; the only violation, caused by the
  probe); no exception. Not exercised: an in-browser model run with WebGPU, where onnxruntime builds functions with
  `new Function` — hence report-only (D1).
- **Release and SOUP** (`test_prb038_release_configuration.py`, RC-165): passkey settings in the release command and
  read by `Settings`; affinity on and the cost settings unchanged; the checklist's table; exact pins of every named
  library, the recorded versions; python-jose and passlib absent and not imported; pytest only in the test file and
  installed by every CI job that runs it; SOUP list and SBOM equal to `requirements.txt`.
- **Pinned versions**: the developer environment does not hold the pins (PyJWT 2.10.1, google-auth 2.35.0, webauthn
  not installed). PyJWT 2.15.1, google-auth 2.47.0, webauthn 2.2.0 (with cbor2, asn1crypto, pyOpenSSL) were installed
  into a separate folder outside the repository (5.2 MB, the environment untouched) and put first on the import path
  for the runs named "pinned" in §2a.
- **Texts and languages** (RC-166): the three files' key sets equal; the review's keys present; accents and umlauts;
  no figure, comparison or "Recommended"; the full statement; the "not enabled" text; the language configuration fixes
  no language and maps es-CO to es (a fresh i18n instance per stored language); the clinical-tools panel and the
  sign-in page rendered in English and Spanish; the server's tool list, the strings of the three server files and the
  result disclaimer.
- **Failure states** (RC-167): a real axios adapter that never answers → the request ends at 60 s with the translated
  message; a refusal is not rewritten; analyses carry 300 s and transfers no limit (the calls themselves are
  inspected); a refused run shows the server's reason; a task whose status cannot be read ends as failed; CALM-MS off
  and on; the PACS flow (connection, search, import, status read failing) ends the tracking and says so.
- **Header links** (RC-168): the viewer with unsaved strokes — breadcrumb, logo and Research ask; Cancel stays on the
  viewer; OK leaves; the header alone: profile and sign-out ask; without `confirmLeave` nothing asks.

### 2a. Results

- **Negative controls** (`scripts/safety/prb038_negative_controls.py`, executed 2026-12-16 on `19409e3`, backend
  offline per PRB-002): **44 of 44 mutations detected by a failing test** — RC-164: 6, RC-165: 8, RC-166: 12 (one in
  the Class C service `ai_segmentation_service.py`), RC-167: 9, RC-168: 4, RC-139: 3, RC-141: 1, RC-142: 1; baseline and
  restored 87 passed / 0 failed, exit 0; restore byte-exact. A first run on `a457c90` detected 41 of 44: the CI check
  of RC-165 accepted a comment naming `requirements-test.txt` (RC165_M6), the SBOM check read the version field and not
  the purl (RC165_M7), and the lesion-count fail-closed branch of RC-139 had had no test since PR #92 (RC139_M1). The
  two tests were strengthened and one test added (`19409e3`, existing assertions unchanged), then every mutation was
  run again; the record holds the second run.
- **Client**: `npx tsc --noEmit` clean; whole vitest suite (`--pool=threads`): 140 files passed, 3 skipped; 996 tests
  passed, 3 skipped, 0 failed; `npx vite build` succeeded (`dist` 62 MB, not tracked).
- **Server** (offline per PRB-002, as `.github/workflows/ci.yml`, developer environment): `tests/unit` 5223 passed,
  53 skipped, 0 failed (run before the manifest entries and the strengthened tests; then
  `test_risk_control_manifest.py` 961 passed, and the two changed files 32 passed); `tests/security` 142 passed,
  5 xfailed; `tests/services` 50 passed (1 deselected as in CI).
- **Server, pinned versions** (PyJWT 2.15.1, google-auth 2.47.0, webauthn 2.2.0 first on the import path):
  `tests/security` and the eight unit files on tokens, sessions and passkeys — 330 passed, 5 xfailed, 0 failed.
- **Disk**: 1.7 GB free at the start, 1.6 GB at the end; this work added the build output (62 MB, not tracked) and the
  pinned-version folder (5.2 MB, outside the repository).

## 3. Decisions and limits (proposed — *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95)*)

- **D1 — content policy report-only.** Verified enforced in a real browser for the login page, the WebGL viewer
  pieces, the workers and WebAssembly, but not for an in-browser model run with WebGPU (onnxruntime uses
  `new Function` there, which the policy blocks without `'unsafe-eval'`). Enforcing it is the owner's decision after the
  published app's reports show no violation.
- **D2 — passkey domain `app.mstool-ai.com`.** Passkeys registered on `brain-mri-476110.web.app` stop working and must
  be registered again; on the web.app address passkey sign-in no longer works.
- **D3 — exact server versions**: PyJWT 2.15.1 and google-auth 2.47.0 are newer than the developer environment
  (2.10.1, 2.35.0); WebAuthn 2.2.0 is older than the 2.7.1 the SOUP list recorded (not installable with the pinned
  `cryptography`).
- **D4 — CALM-MS hidden** unless `VITE_ENABLE_CALM_MS=true`.
- **D5 — request limits**: 60 s by default, 300 s for analyses, none for large transfers.
- **D6 — interface language** from the user's choice, else the browser's base language, else English.
- **D7 — i18next not moved to 27.x** (major); its moderate advisory remains (reasoning in SOUP-001 §5c).
- **D8 — Google, Apple and GitHub sign-in buttons removed** (they did nothing).

## 4. Open — owner actions

The complete, de-duplicated list of PRB-035 .. PRB-038 is in **CAPA-017 §4**. For this report:

1. Severity (Major proposed); HAZ-029 (new) S4 / P3 → P2; RMF Addendum O; decisions D1–D8. *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95).*
2. Client libraries: free at least 2 GB of disk, then `npm ci`, `npm audit fix` (never `--force`), `npx tsc --noEmit`,
   the vitest suite and `npx vite build` in `frontend/`; record the versions in SOUP-001 §5c.
3. After publication: the `curl -sI` checks of `DEPLOYMENT_CHECKLIST.md`, a passkey sign-in on app.mstool-ai.com, then
   the decision to enforce the content policy (D1).
4. Update the developer environment to the pinned server versions (D3).
5. Translate the PACS page (found, not changed).
6. Code review of the text change in the Class C module `ai_segmentation_service.py` (project rule).


## Addendum 2026-12-16: client lockfile fixed without a local install

`npm audit fix --package-lock-only --omit=dev` (no `--force`, nothing installed, no disk used) updated `frontend/package-lock.json` within the current major versions. `npm audit --omit=dev --package-lock-only` afterwards: 3 advisories left, all needing a major version jump: react-router / react-router-dom (high; open redirect via backslash in `<Link>`/`useNavigate`; fix = react-router-dom 7) and i18next (moderate, DoS in deepExtend; fix = i18next 27). The critical (protobufjs) and the other high and moderate advisories are closed. The new lockfile was NOT installed locally (1.6 GB free disk): its verification is the CI job (`npm ci`, `tsc --noEmit`, `vitest`, `vite build`) of the pull request; the change must not be merged unless that job is green. Owner decision: the react-router 7 and i18next 27 migrations (each its own change record). *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95).*

## Addendum 2 2026-12-16: nilearn pin corrected after the first CI run

The first CI run of the pull request failed in every job that installs the server libraries: `nilearn==0.14.1` requires `pandas>=2.3.0`, and `requirements.txt` pins `pandas==2.2.2`. The pin had been copied from the development venv, which has pandas 3.0.6 and therefore differs from the server image. Corrected to `nilearn==0.13.1`, the newest release that accepts pandas 2.2.2 — that is, exactly what `>=0.10.0` resolved to in the deployed image, so the server keeps the version it already runs. RMF RC-165, SOUP-001 (SOUP-BE-020) and the SBOM updated. Verification: the full CI suite on the image versions (pandas 2.2.2, nilearn 0.13.1). The same CI run confirmed the client lockfile of Addendum 1: `npm ci`, `tsc --noEmit`, `vitest` and `vite build` all green. Lesson for D3: the development venv must be brought to the pinned server versions; until then CI is the reference environment. *N. G. Bonilla Vargas — approved 2026-12-16 (PR #95).*
