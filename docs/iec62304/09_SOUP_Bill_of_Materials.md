# MSTool-AI: SOUP Bill of Materials

## Software of Unknown Provenance — Complete Inventory

**Document ID**: SOUP-001 | **Version**: 1.4 DRAFT (2026-12-16 — PRB-038: exact server versions, PyJWT recorded as the token signing library, python-jose removed, known advisories; N. G. Bonilla Vargas — approved 2026-12-16 (PR #95)) — previous: 1.3 DRAFT (2026-11-10 — verified AI report: SOUP-BE-029, SOUP-BE-030 added, SOUP-BE-011 annotated; branch `feat/report-agent-verified` (draft PR; not merged, not deployed) — N. G. Bonilla Vargas — approved 2026-11-13 (PR #78)) — previous: 1.2 DRAFT (2026-10-17, approved by N. G. Bonilla Vargas 2026-10-23 (PR #52/#51/#53/#59/#49/#62/#63)) — last approved: 1.1 | **Date**: September 28, 2026 (v1.0: April 12, 2026)

| Version | Date | Author | Change | Approved By |
|---------|------|--------|--------|-------------|
| 1.0 | 2026-04-12 | Development Team | Initial release | — |
| 1.4 (draft) | 2026-12-16 | Development Team | PRB-038 (RC-165, REQ-SAFE-084). Server SOUP pinned exactly in `backend/requirements.txt` (were `>=`, so each image build took the newest release, never tested): SOUP-BE-013 WebAuthn corrected 2.7.1 → **2.2.0** (2.7.1 cannot install with `cryptography==43.0.1`; 2.2.0 is what `>=2.1.0` resolved to); SOUP-BE-020 nilearn pinned **0.13.1** — what `>=0.10.0` resolved to in the deployed image, the newest release that accepts `pandas==2.2.2` (0.14.x needs pandas >= 2.3.0; a first pin to the development venv's 0.14.1 made the CI install fail) (closes the "not pinned" note of v1.1, CAPA-006 PA-6.5); SOUP-BE-017 python-jose **removed** (never imported; 3 published advisories) and passlib removed (never imported, no SOUP row); SOUP-BE-031 **PyJWT 2.15.1** added — the library that actually signs and checks the access tokens (`jwt_manager.py`), not recorded before; 2.15.1 rather than the test environment's 2.10.1, which has 16 published advisories; SOUP-BE-032 google-auth 2.47.0, SOUP-BE-033 Google API client libraries, SOUP-BE-034 google-cloud-storage 3.7.0 and SOUP-BE-035 cryptography 43.0.1 (5 published advisories) added. pytest moved to `requirements-test.txt` (test tool, not SOUP). Client: the npm audit of 2026-12-16 recorded under §5c. | N. G. Bonilla Vargas — approved 2026-12-16 (PR #95) |
| 1.3 (draft) | 2026-11-10 | Development Team | Verified AI report (REQ-FUNC-116, REQ-SAFE-051, HAZ-017). SOUP-BE-029 (Claude Sonnet 5.5, the report model's new default) and SOUP-BE-030 (Claude Haiku 5.5, allowed alternative) added: the hosted model was not recorded as a SOUP item before; the previous default `claude-sonnet-4-5-20250929` retires on 2026-11-30 and is refused. SOUP-BE-011 annotated: the pinned SDK 0.44.0 predates `thinking` / `output_config` (sent as extra body fields) | **N. G. Bonilla Vargas — approved 2026-11-13 (PR #78)** |
| 1.2 (draft) | 2026-10-17 | Development Team | CP-FLAMES-BROWSER-001. (a) SOUP-FE-008 ONNX Runtime Web corrected 1.21.0 → **1.24.1**: v1.0 recorded the declared minimum (`^1.21.0` in `package.json`), not the version actually built; `package-lock.json` resolved 1.24.1 (`npm ls`, 2026-10-17). `package.json` now pins `1.24.1` exactly (CMP-001 §5: no `^` for production SOUP). Known anomaly added. (b) SOUP-FE-014 added: FLAMeS model weights (data, Class C). (c) SOUP-FE-015 added: Neurodesk white-matter-lesions code ported to TypeScript (Apache-2.0). (d) SBOM: onnxruntime-web version and its SOUP id (was SOUP-FE-006, the NiiVue id) corrected | N. G. Bonilla Vargas — approved 2026-10-23 (PR #52/#51/#53/#59/#49/#62/#63) |
| 1.1 | 2026-09-28 | Development Team | CAPA-006 (HAZ-005). (a) SOUP-BE-020 nilearn reclassified B → **C**. It resamples the MSMask atlas zone map for the Class C MAGNIMS region classifier. Purpose was "Brain atlas"; version was "0.10.0+". Recorded as not pinned (`>=0.10.0`), with open action CAPA-006 PA-6.5; `backend/requirements.txt` not changed. (b) SOUP-BE-025 added: the MSMask atlas data file, a Class C input that had no SOUP or provenance entry. (c) Summary recounted from the tables. v1.0 stated Class B 20 / Class A 10; the tables held 21 / 9. | N. G. Bonilla Vargas — approved 2026-10-17 (PR #43) |

---

## Frontend SOUP Items

| SOUP ID | Name | Version | Manufacturer | License | Safety Class | Purpose | Known Anomalies |
|---------|------|---------|-------------|---------|-------------|---------|----------------|
| SOUP-FE-001 | React | 18.3.1 | Meta Platforms | MIT | B | UI rendering framework | None known (2026-04) |
| SOUP-FE-002 | TypeScript | 5.6.2 | Microsoft | Apache-2.0 | A | Build-time type checking | None known |
| SOUP-FE-003 | Vite | 5.4.8 | Evan You / Vite Team | MIT | A | Build tool (dev/production) | None known |
| SOUP-FE-004 | Zustand | 4.5.5 | Daishi Kato | MIT | B | State management | None known |
| SOUP-FE-005 | TanStack React Query | 5.56.2 | Tanner Linsley | MIT | B | Server state caching | None known |
| SOUP-FE-006 | NiiVue | 0.67.0 | NiiVue Contributors | BSD-2 | B | WebGL2 NIfTI volume rendering | None known |
| SOUP-FE-007 | Three.js | 0.169.0 | Three.js Contributors | MIT | B | 3D WebGL scene management | None known |
| SOUP-FE-008 | ONNX Runtime Web | **1.24.1** (pinned exactly since 2026-10-17; v1.0–1.1 recorded "1.21.0", the declared minimum `^1.21.0`, not the built version) | Microsoft | MIT | **C** | Browser AI inference (WebGPU/WASM): Edge-AI screening (`edgeAI.worker.ts`) and the in-browser FLAMeS prototype (`flamesInBrowser.worker.ts`, flag OFF) | 1.24.1: the WebGPU backend has no 3D convolution ("Only Conv1d and Conv2d are supported") — FLAMeS therefore runs on WebAssembly only (WebGPU attempt restarts the whole job on WebAssembly, RC-044); 1.29.0 adds 3D convolution but an integrated GPU lost the device (DESIGN.md §7.1). WebAssembly multi-threading requires a cross-origin-isolated page (not the case on app.mstool-ai.com, COOP-COEP-IMPACT.md) |
| SOUP-FE-009 | Axios | 1.7.7 | Matt Zabriskie | MIT | B | HTTP client | None known |
| SOUP-FE-010 | Tailwind CSS | 3.4.13 | Tailwind Labs | MIT | A | Styling | None known |
| SOUP-FE-011 | Framer Motion | 12.23 | Framer | MIT | A | UI animation | None known |
| SOUP-FE-012 | i18next | 25.6.3 | i18next contributors | MIT | A | Internationalization | None known |
| SOUP-FE-013 | Lucide React | 0.447.0 | Lucide contributors | ISC | A | Icons | None known |
| SOUP-FE-014 | FLAMeS model weights, fold 0, converted to ONNX (data; added 2026-10-17, draft) | Zenodo 10.5281/zenodo.17955359 **v2.0** (Dataset004_WML, checkpoint sha256 `4fc7db24e7c1541b59023df2a2f498a964eb629fe38f4eaec763297dd3fdf861`) → `flames-fold0.onnx`, 61,642,305 B, sha256 `2a10bb9d72dc33381a3f44dd6a59ec612dfd87534e02f15488b426ae127176ae` (pinned in `plan.ts`; not in git — CMP-001 §6) | Dereskewicz, La Rosa et al. (J Neuroimaging 2025;35(5):e70085) | **CC BY 4.0** (Zenodo record licence; attribution + changes shown in the app, REQ-FUNC-097) | **C** | MS-lesion segmentation model executed in the browser (REQ-FUNC-093) | Single fold without mirroring over-segments relative to the 5-fold ensemble (Neurodesk, MSLesSeg test n = 22: Dice 0.608 vs 0.647, AVD 84 % vs 45 %); trained on FLAIR only and skull-stripped input (RC-043, RC-049); clinical accuracy on our population not measured |
| SOUP-FE-015 | Neurodesk webapps — `packages/white-matter-lesions` (portions ported to TypeScript), `apps/white-matter-lesions/scripts/export_model.py` (adapted) (added 2026-10-17, draft) | `main`, read 2026-10-17 | Neurodesk | **Apache-2.0** (per-package `LICENSE`) | **C** (ported code runs in the Class C path) | Resampling kernels and sliding-window structure (`preprocess.ts`, `slidingWindow.ts`); ONNX export | Ported code is verified against nnunetv2/scipy fixtures, not against Neurodesk; see `services/flames/NOTICE.md` for the changes |

## Backend SOUP Items

| SOUP ID | Name | Version | Manufacturer | License | Safety Class | Purpose | Known Anomalies |
|---------|------|---------|-------------|---------|-------------|---------|----------------|
| SOUP-BE-001 | FastAPI | 0.115.0 | Sebastian Ramirez | MIT | B | REST API framework | None known |
| SOUP-BE-002 | Python | 3.11 | Python Software Foundation | PSF-2.0 | B | Runtime environment | None known |
| SOUP-BE-003 | Uvicorn | 0.35.0 *(was 0.32.0; required by fastmcp 3.2.4 — N. G. Bonilla Vargas — approved 2026-11-14 (PR #79), PR #79, D-AGT-7)* | Encode | BSD-3 | B | ASGI server | None known |
| SOUP-BE-004 | nibabel | 5.3.0 | NiBabel Contributors | MIT | **C** | NIfTI file I/O | None known |
| SOUP-BE-005 | pydicom | 2.4.4 | pydicom contributors | MIT | **C** | DICOM file parsing | None known |
| SOUP-BE-006 | SimpleITK | 2.3.1 | Insight Software Consortium | Apache-2.0 | B | Medical image processing | None known |
| SOUP-BE-007 | NumPy | 1.26.4 | NumPy Developers | BSD-3 | **C** | Array operations (volumetry) | None known |
| SOUP-BE-008 | SciPy | 1.13.1 | SciPy Developers | BSD-3 | **C** | EDT, connected components | None known |
| SOUP-BE-009 | scikit-image | 0.24.0 | scikit-image contributors | BSD-3 | B | Image analysis | None known |
| SOUP-BE-010 | OpenCV | 4.10.0 | OpenCV contributors | Apache-2.0 | B | Computer vision | None known |
| SOUP-BE-011 | Anthropic SDK | 0.44.0 | Anthropic | MIT | **C** | Claude API (report generation) | None known *(2026-11-10, N. G. Bonilla Vargas — approved 2026-11-13 (PR #78): predates the `thinking` and `output_config` request fields — the verified report sends them as extra body fields; an unknown content block (a thinking block) is returned as an unvalidated text block, so the answer is read by block type (RC-106); verified offline against a fake transport. Upgrade proposed as its own change.)* |
| SOUP-BE-012 | Google Cloud AI Platform | 1.136.0 | Google | Apache-2.0 | **C** | Vertex AI inference | None known |
| SOUP-BE-013 | WebAuthn (py) | **2.2.0** *(v1.0–1.3 said 2.7.1, which cannot be installed with `cryptography==43.0.1`; `>=2.1.0` resolved to 2.2.0; pinned 2026-12-16, PRB-038)* | Duo Labs | BSD-3 | B | FIDO2 authentication (passkeys); relying party `app.mstool-ai.com` set at deploy (RC-165) | None known (OSV, 2026-12-16). Newer releases need cryptography ≥ 43.0.3 (see SOUP-BE-035) |
| SOUP-BE-014 | FastMCP | 3.2.4 *(was 2.3.0 — N. G. Bonilla Vargas — approved 2026-11-14 (PR #79), PR #79, D-AGT-7)* | FastMCP contributors | MIT | A | MCP server framework | the 8 advisories of 2.3.0 are closed; one moderate advisory remains, GHSA-7xgj-8392-5q4r (component authorization with transforms), not applicable: no component authorization, transform or proxy template is used; fix 3.4.10 needs Starlette ≥ 1.0.1 (D-AGT-8) |
| SOUP-BE-015 | Firebase Admin | 7.1.0 | Google | Apache-2.0 | B | Auth, Firestore, Storage | None known |
| SOUP-BE-016 | Pydantic | 2.11.7 *(was 2.9.0; required by fastmcp 3.2.4 and mcp 1.30.0 — N. G. Bonilla Vargas — approved 2026-11-14 (PR #79), PR #79, D-AGT-7; full backend suite in CI)* | Samuel Colvin | MIT | B | Data validation | None known |
| ~~SOUP-BE-017~~ | ~~python-jose~~ — **removed 2026-12-16 (PRB-038)** | ~~3.3.0~~ | Michael Davis | MIT | — | Was listed as "JWT management", but no module imported it: the tokens are signed and checked with PyJWT (SOUP-BE-031) | 3.3.0 had published advisories (GHSA-3qf3-8w2g-rqmx, GHSA-6c5p-j8vq-pqhj, GHSA-cjwg-qfpm-7377) — shipped in the image although unused |
| SOUP-BE-018 | Argon2-cffi | 23.1.0 | Hynek Schlawack | MIT | B | Password hashing | None known |
| SOUP-BE-019 | httpx | 0.28.1 | Encode | BSD-3 | B | Async HTTP (DICOMweb) | None known |
| SOUP-BE-020 | nilearn | **0.13.1, pinned exactly since 2026-12-16 (PRB-038)** = the version in the deployed image (v1.1–1.3: `>=0.10.0`, not pinned; the development venv resolved 0.14.1 on 2026-09-28, with pandas 3, which differs from the image; v1.0: "0.10.0+") | nilearn contributors | BSD-3 | **C** (B until 2026-09-28) | Resamples the MSMask atlas zone map onto the patient image grid (`nilearn.image.resample_to_img`, nearest neighbour) in `ms_region_classifier.generate_zone_map_atlas`, a Class C function (HAZ-005). This is its only live use. v1.0: "Brain atlas" | None known. **Open action (CAPA-006 PA-6.5)**: pin the version and review nilearn as Class C SOUP (functional and performance requirements, known anomalies). The `requirements.txt` comment "Harvard-Oxford via nilearn" is stale: it refers to `services/atlas_provider.py`, which no module imports |
| SOUP-BE-021 | matplotlib | 3.9.2 | Matplotlib Developers | PSF-2.0 | A | Visualization | None known |
| SOUP-BE-022 | pandas | 2.2.2 | pandas contributors | BSD-3 | A | Data processing | None known |
| SOUP-BE-023 | Redis (py) | 5.1.0 | Redis contributors | MIT | B | Caching | None known |
| SOUP-BE-024 | SQLAlchemy | 2.0.25 | Michael Bayer | MIT | B | ORM | None known |
| SOUP-BE-025 | MSMask atlas (data file) — `backend/data/msmask/sub-mni152_space-mni_msmask.nii.gz`, deployed as `/app/data/msmask/` (added 2026-09-28) | sha256 `2ad50b1433a040a4d5b58ac064f984211b466f83081fc5d344ff13eff56cdd0f` (277,729 bytes). Per `scripts/download_msmask.py`, extracted from the LST-AI v1.1.0 release asset `lst_data.zip` (`atlas/sub-mni152_space-mni_msmask.nii.gz`); committed 2026-02-28 (247c1b8). The committed file's origin has not been independently re-verified against the release | LST-AI (Wiltgen et al., NeuroImage: Clinical 2024; 42: 103611), github.com/CompImg/LST-AI | **To be confirmed**: not stated in the repository. The LST-AI licence is recorded as not confirmed permissive (`docs/reviews/Lesion_Segmentation_Review_2026-07.md` §7.4) | **C** | MNI152 tissue labels (1 CSF, 2 GM/cortex, 3 WM, 4 ventricles, 5 infratentorial; 193x229x193 at 1 mm, grid centre (0, -18, 18)). The MAGNIMS atlas zone map is built from it (`generate_zone_map_atlas`, HAZ-005) | None known. Its use here is an adaptation whose region accuracy has not been measured (HAZ-005). It is applied only to MNI-like grids (RC-032, REQ-SAFE-021) |
| SOUP-BE-026 | SynthStrip model weights `synthstrip.1.pt` (sha256 37417f80…3e33), in `strip-worker` only *(DRAFT, N. G. Bonilla Vargas — approved 2026-11-07 (PR #77))* | 1 | Hoopes, Mora, Dalca, Fischl, Hoffmann (MGH) | MIT or CC BY 4.0, as stated on the FreeSurfer SynthStrip page; legal confirmation pending | C | Removes the skull before the in-browser AI (RC-101) | Not assessed |
| SOUP-BE-027 | nipreps-synthstrip, in `strip-worker` only *(DRAFT)* | 0.0.1 | NiPreps | To confirm | C | Runs the SynthStrip model | Not assessed |
| SOUP-BE-028 | PyTorch (CPU), in `strip-worker` only *(DRAFT)* | 2.15.0 | PyTorch Foundation | BSD-3-Clause | C | Runtime of the SynthStrip model | Not assessed |
| SOUP-BE-029 | Claude Sonnet 5.5 (hosted model, Claude API), model id `claude-sonnet-5-5` *(N. G. Bonilla Vargas — approved 2026-11-13 (PR #78))* | `claude-sonnet-5-5` (no date suffix; called with thinking `between_tools` — no extended thinking — and effort `low`, as pre-registered for the agents benchmark) | Anthropic | Commercial terms of the Claude API (customer agreement; data-processing terms: owner decision, CAPA-014 D-3) | **C** | Writes the two interpretive comments of the verified AI report (REQ-FUNC-116); never the numbers or statuses; every answer checked (RC-103) | Language model: may write unsupported or diagnostic text (HAZ-003) — withheld by RC-103; declines in five categories (refusal → measurements-only draft); temperature / top_p / top_k with non-default values are rejected (none sent); retirement date not yet announced (check at each monthly SOUP review: RETIRED_OR_RETIRING_MODELS); NOT measured in the agents benchmark yet (the Claude arms are prepared, not run) |
| SOUP-BE-031 | PyJWT *(added 2026-12-16, PRB-038 — N. G. Bonilla Vargas — approved 2026-12-16 (PR #95))* | **2.15.1** (pinned exactly; was `>=2.10.1`, the test environment has 2.10.1) | José Padilla and contributors | MIT | B | Signs and checks the access tokens (`app/security/jwt_manager.py`, HS256); the token signing library of the authentication (HAZ-010) | None known for 2.15.1 (OSV, 2026-12-16). 2.10.1 has 16 published advisories (among them GHSA-hxm8-2xgr-2p9m non-canonical signatures bypass a raw-token revocation check, GHSA-42vr-xj54-vc7v and GHSA-w7vc-732c-9m39 unauthenticated denial of service, GHSA-752w-5fwx-jx9f unknown `crit` headers accepted); most concern `PyJWK` / `PyJWKClient`, which the app does not use |
| SOUP-BE-032 | google-auth *(added 2026-12-16, PRB-038)* | **2.47.0** (pinned; the minimum google-cloud-aiplatform 1.136.0 requires; the local test environment has 2.35.0, below it — the tests of PRB-038 were run with 2.47.0) | Google | Apache-2.0 | B | Credentials of the Google client libraries (storage, Firestore, Vertex) | None known (OSV, 2026-12-16) |
| SOUP-BE-033 | Google API client libraries: google-api-python-client, google-auth-oauthlib, google-auth-httplib2 *(added 2026-12-16, PRB-038)* | **2.147.0 / 1.2.1 / 0.2.0** (pinned; versions of the test environment) | Google | Apache-2.0 | A | Google Drive integration (no clinical computation) | None known (OSV, 2026-12-16) |
| SOUP-BE-034 | google-cloud-storage *(added 2026-12-16, PRB-038)* | **3.7.0** (pinned; was `>=3.1.1`; version of the test environment; firebase-admin 7.1.0 needs ≥ 3.1.1) | Google | Apache-2.0 | B | Images, masks and documents in Cloud Storage; signed upload and download URLs | None known (OSV, 2026-12-16) |
| SOUP-BE-035 | cryptography *(row added 2026-12-16, PRB-038; the pin is unchanged)* | 43.0.1 (pinned) | Python Cryptographic Authority | Apache-2.0 / BSD | B | Encryption of stored secrets, TLS helpers; dependency of PyJWT, WebAuthn, firebase-admin | **5 published advisories** (OSV, 2026-12-16): GHSA-537c-gmf6-5ccf and GHSA-79v4-65xg-pq4g (vulnerable OpenSSL in the wheels), GHSA-jwv3-5hgf-82ww, GHSA-m959-cc7f-wv43 (certificate verification), GHSA-r6ph-v2qm-q3c2 (missing subgroup validation). Upgrade is an owner decision (it also allows WebAuthn ≥ 2.3) |
| SOUP-BE-030 | Claude Haiku 5.5 (hosted model, Claude API), model id `claude-haiku-5-5` *(N. G. Bonilla Vargas — approved 2026-11-13 (PR #78))* | `claude-haiku-5-5` (thinking `disabled`, effort `low`, as pre-registered) | Anthropic | As SOUP-BE-029 | **C** | Allowed alternative model of the two comments (`CLAUDE_MODEL`); not the default | As SOUP-BE-029; NOT measured in the agents benchmark yet |

## Summary

| Category | Count |
|----------|-------|
| Total SOUP items | 44 *(v1.4 draft: + SOUP-BE-031..035, − SOUP-BE-017)* (v1.2: 40; v1.1: 38; v1.0: 37) — v1.2 draft adds SOUP-FE-014, SOUP-FE-015 |
| Safety Class C | 11 (ONNX, nibabel, pydicom, NumPy, SciPy, Anthropic, Google AI, nilearn, MSMask atlas, FLAMeS weights, Neurodesk-derived code) (v1.1: 9; v1.0: 7) |
| Safety Class B | 23 *(v1.4: 20 − python-jose + PyJWT, google-auth, google-cloud-storage, cryptography)* (v1.0 stated 20; the v1.0 tables held 21, nilearn now C) |
| Safety Class A | 10 *(v1.4: + Google API client libraries)* (v1.0 stated 10; the v1.0 tables held 9) |

The counts cover the main tables (the rows of §5b and the hosted-model rows SOUP-BE-026..030 are counted as before).

**Last vulnerability review**: 2026-12-16 for the server rows changed by PRB-038 (OSV) and the client (`npm audit --omit=dev`, §5c); the other rows: April 12, 2026
**Next scheduled review**: May 12, 2026

---

*SOUP anomalies are reviewed monthly using npm audit, pip-audit, and NVD database queries.*

## 5b. Agent platform SOUP rows (N. G. Bonilla Vargas — approved 2026-11-14 (PR #79))

*Proposed 2026-11-10 on branch `feat/agent-platform` (draft PR #79). N. G. Bonilla Vargas — approved 2026-11-14 (PR #79). The agent platform (`backend/app/agent_platform/`) adds **no** third-party package: it uses the Python standard library only. The rows below record SOUP the agents already depend on, as observed on 2026-11-10, with their machine-readable cards in `backend/app/agent_platform/cards/`.*

| SOUP ID | Name | Version | Manufacturer | License | Safety Class | Purpose | Known Anomalies |
|---------|------|---------|-------------|---------|-------------|---------|----------------|
| SOUP-AI-001 | Claude Sonnet 4.5 (remote model, `claude-sonnet-4-5-20250929`), Anthropic API, `anthropic-version: 2023-06-01`, via SOUP-BE-011 | snapshot 20250929 | Anthropic | Commercial terms of service (no licence to the weights) | **C** *(proposed)* | Drafts the report text from measurements only (RC-064); card `report-drafter.json` | **Deprecated; retires 2026-11-30** (Anthropic deprecations page, read 2026-11-10). Unsupported content without a check: 452/452 drafts in the agents benchmark for the models tested so far (Claude not yet measured). Retention / data-processing terms pending (CAPA-014 D-3) |
| SOUP-AI-002 | MCP Python SDK (`mcp`), transitive dependency of SOUP-BE-014 FastMCP | **1.30.0, pinned exactly in `requirements.txt`** *(was 1.12.4 — fifth review of PR #79, D-AGT-7; fastmcp 3.2.4 accepts `mcp>=1.24.0,<2.0`)* | Model Context Protocol project | MIT | A *(as SOUP-BE-014)* | Protocol layer of the STDIO assistant servers; speaks MCP revision **2025-11-25** (`LATEST_PROTOCOL_VERSION`, read from the published 1.30.0 wheel; was 2025-06-18) | Pinned; the card's `sdk_pins` is checked against `requirements.txt` on every PR and the CI install against the card. OSV, read 2026-11-11: no advisory for 1.30.0; the 4 advisories of 1.12.4 (HTTP and WebSocket transports) are closed. N. G. Bonilla Vargas — approved 2026-11-14 (PR #79) |
| — (test tool, not SOUP) | agents-benchmark deterministic verifier v3 (`backend/tests/agent_platform/graders/report_verifier_v3/`) | research/agents-benchmark @ f3c1976, SHA-256 bound | in-house | — | — | Code-based grader of the offline eval harness only; never shipped in the application | One measured miss kept as a capability case ("fulfil dissemination in space" not flagged) |
| — (standard, not SOUP) | OpenTelemetry GenAI semantic conventions | **v1.37.0** (pinned) | OpenTelemetry | Apache-2.0 (specification) | — | Names and kinds of the agent spans (`tracing.py`); no OpenTelemetry package is used | Development stability; later moved to the semantic-conventions-genai repository without a release |

## 5c. Client libraries with published advisories (npm audit, 2026-12-16 — PRB-038, N. G. Bonilla Vargas — approved 2026-12-16 (PR #95))

`npm audit --omit=dev` in `frontend/` on 2026-12-16: **10 advisories — 1 critical, 5 high, 4 moderate**.

| Package (as resolved in `package-lock.json`) | Severity | Fix |
|---|---|---|
| protobufjs (≤ 7.6.5, via onnxruntime-web) | critical | within the same major (`npm audit fix`) |
| react-router, react-router-dom, @remix-run/router (React Router 6) | high | within the same major |
| axios (1.0.0 – 1.19.0; SOUP-FE-009 lists 1.7.7) | high | within the same major |
| form-data (4.0.0 – 4.0.5, via axios) | high | within the same major |
| @protobufjs/utf8, fflate, follow-redirects | moderate | within the same major |
| i18next (< 26.3.4; SOUP-FE-012, 25.6.3) | moderate | **only in 27.x — a major version change** |

**Not applied in PRB-038.** `npm audit fix` (without `--force`) needs a real `npm ci` in the working copy, and the
computer's disk had 1.7 GB free (below the 2 GB floor set for this work): stopped, as instructed. Owner action: free
space, then in `frontend/` run `npm ci`, `npm audit fix` (never `--force`), `npx tsc --noEmit`, the whole vitest suite
and `npx vite build`, and record the new versions here and in `package.json` / `package-lock.json`.
**i18next 27 (major) is not proposed**: its advisory (GHSA-6jcc-5g8w-32mx, moderate) is a denial of service through
`deepExtend` recursing into inherited built-ins when resources are merged; the app loads only its own three bundled
translation files (no resources from users or the network), so the path is not reachable by others' input. A major
change of the translation library touches every screen and needs its own change and a full text check (owner
decision, CAPA-017 list). Residual risk: the moderate advisory remains until then.

## 6. CycloneDX Software Bill of Materials

A machine-readable SBOM in CycloneDX 1.5 format is maintained at `docs/iec62304/SBOM_CycloneDX.json`.

- Contains all SOUP items with versions and purl identifiers
- Each component tagged with IEC 62304 safety class (A/B/C)
- Updated with each major/minor release when dependencies change
- Compliant with NTIA minimum elements, EU Cybersecurity Act Annex IV
