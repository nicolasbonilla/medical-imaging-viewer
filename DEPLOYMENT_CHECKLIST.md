# MSTool-AI — Deployment Checklist

## Required Environment Variables on Cloud Run

Every deploy via `cloudbuild.yaml` uses `--update-env-vars` to preserve
these. If any is missing after a deploy, re-set it manually.

| Variable | Purpose | How to set |
|---|---|---|
| `ENVIRONMENT` | Runtime mode (production/development) | `gcloud run services update brain-mri --update-env-vars ENVIRONMENT=production` |
| `REDIS_HOST` | Redis connection for caching/sessions | Same pattern |
| `JWT_SECRET_KEY` | JWT signing key for auth tokens | Same pattern |
| `ENCRYPTION_MASTER_KEY` | AES-256 key for password encryption. **If this is wrong or missing, ALL logins fail with "Key mismatch"** | Same pattern. Value in `backend/.env` |
| `CORS_ORIGINS` | Comma-separated allowed origins. **Must use `,` not `;`** | `--update-env-vars "^;;^CORS_ORIGINS=https://brain-mri-476110.web.app,https://app.mstool-ai.com"` |
| `GOOGLE_CLOUD_PROJECT` | GCP project ID | Set in cloudbuild.yaml |
| `GCS_BUCKET_NAME` | Cloud Storage bucket for medical images | Same pattern |
| `GCS_PROJECT_ID` | GCS project | Same pattern |
| `ANTHROPIC_API_KEY` | Claude API for AI features | Same pattern |

**Verified AI report (REQ-FUNC-116, REQ-SAFE-051 — DRAFT, PENDING owner approval; branch `feat/report-agent-verified`).**
Two optional variables; neither is needed for the default behaviour, so the list above stays 9 names.

| Variable | Purpose | Default when not set |
|---|---|---|
| `CLAUDE_MODEL` | Model of the report's two comments. Only an id of `brain_report_service.REPORT_MODELS` is called (`claude-sonnet-5-5`, `claude-haiku-5-5`); any other id — the retiring `claude-sonnet-4-5-20250929` included — gives a measurements-only report with the reason. **Do not set it to an old id.** | `claude-sonnet-5-5` |
| `REPORT_LLM_ENABLED` | Kill switch of the AI comments: `false` calls no model; every report is the code-written measurements with the note "interpretive text not requested". | `true` |

The previous default, `claude-sonnet-4-5-20250929`, retires on 2026-11-30: without this change the AI report stops
working on 2026-12-01 (production does not set `CLAUDE_MODEL`).

**Passkeys and instance affinity (PRB-038, RC-165, REQ-SAFE-084 — Pending owner approval).** Set by
`cloudbuild.yaml` on every deploy (no manual step):

| Setting | Value | Why |
|---|---|---|
| `WEBAUTHN_RP_ID` | `app.mstool-ai.com` | Passkeys are bound to the domain the users open. Without it the server used its default `brain-mri-476110.web.app` and every passkey sign-in on app.mstool-ai.com failed. |
| `WEBAUTHN_ORIGIN` | `https://app.mstool-ai.com` | The origin the browser reports during a passkey ceremony. |
| `--session-affinity` | on | Requests of one browser go to the same instance while it lives (no cost). Helps the PACS import progress, still kept in one instance's memory. It is **best effort and does not replace keeping that state in Firestore**: an instance can stop or be replaced at any time. |

Consequence: a passkey registered on `brain-mri-476110.web.app` does not work on `app.mstool-ai.com` (and the
reverse); its owner registers a new one after signing in with the password. `--cpu-throttling` and
`--min-instances` are cost decisions of the owner and are not changed by PRB-038.

**Hosting headers (PRB-038, RC-164).** `firebase.json` sends `no-cache` for every page and every file that is not a
fingerprinted build file (`/assets/…`), `public, max-age=31536000, immutable` for `/assets/…`, and
`Referrer-Policy`, `Permissions-Policy` and `Content-Security-Policy-Report-Only` on every response. After a hosting
deploy check with:

```bash
curl -sI https://app.mstool-ai.com/login | grep -i -E "cache-control|referrer-policy|permissions-policy|content-security"
```

Expected: `cache-control: no-cache`. The CSP is in report-only mode: open the viewer and run the in-browser AI with
the browser console open; any line "[Report Only] Refused to …" names a source the policy must allow before it is
enforced (owner decision, PRB-038 D2).

## Verify after deploy

```bash
# 1) Check all env vars present (should show 9 names)
gcloud run services describe brain-mri --region=us-central1 \
  --project=brain-mri-476110 \
  --format="value(spec.template.spec.containers[0].env[].name)"

# 2) Test login works
curl -s -w "\nHTTP: %{http_code}\n" \
  -X POST -H "Content-Type: application/json" \
  -d "{\"username\":\"admin\",\"password\":\"$ADMIN_DEFAULT_PASSWORD\"}" \
  "https://brain-mri-209356685171.us-central1.run.app/api/v1/auth/login" | tail -2

# 3) Test CORS
curl -s -D - -o /dev/null \
  -H "Origin: https://app.mstool-ai.com" \
  "https://brain-mri-7bp6oqdu7a-uc.a.run.app/api/v1/auth/me" 2>&1 | grep "access-control-allow-origin"
```

## Audit trail and session refresh (CAPA-015 — DRAFT, PENDING owner approval)

No new **required** variable. Optional variables (defaults shown):

| Variable | Default | Purpose |
|---|---|---|
| `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` | `15` | Access-token lifetime (was 60) |
| `REFRESH_TOKEN_IDLE_MINUTES` | `30` | Refresh session dies after this long without a refresh (owner decision D-2) |
| `REFRESH_TOKEN_ABSOLUTE_HOURS` | `12` | Fresh sign-in at least once per shift (owner decision D-2) |
| `AUDIT_SINK_BACKEND` | `firestore` | `memory` / `off` only for tests and local runs — the admin banner then says "not durable" |
| `AUDIT_FLUSH_WAIT_MS` | `500` | Longest wait for a request's own audit records (Cloud Run throttles CPU between requests) |
| `AUDIT_READ_DEDUP_SECONDS` | `300` | One durable record per actor, route and resource for repeated reads |
| `REFRESH_TOKEN_BACKEND` | `firestore` | `memory` only for tests |

More optional variables (review of PR #65): `REFRESH_TOKEN_REUSE_GRACE_SECONDS` (`30`),
`AUDIT_HASH_KEY` (secret for the keyed hashes in audit records; if unset it is derived from
`JWT_SECRET_KEY` — rotating that secret then changes every hash), `AUDIT_SOURCE_BUDGET` /
`AUDIT_SOURCE_WINDOW_S` (`30` / `60`: durable ANONYMOUS records per source IP per instance —
an authenticated user's records are always durable), `TRUSTED_PROXY_CIDRS` (unset = the built-in
Firebase Hosting / Fastly egress list in `backend/app/core/client_ip.py`; when set, comma-separated
CIDRs that REPLACE it — a Cloud Run settings update, no rebuild), `TRUST_FORWARDED_FOR` (`1`; `0`
only for local runs without any proxy). The former `TRUSTED_PROXY_HOPS`,
`FIREBASE_HOSTING_PROXY_HOPS` and `FIREBASE_HOSTING_HOSTS` no longer exist (re-review N1: no header
the client sends decides the client address).

**Developers — update your local `backend/.env` (re-review N2).** An old
`JWT_ACCESS_TOKEN_EXPIRE_MINUTES=60` (from earlier templates) now makes the backend refuse to start
(check below): set it to `15` or delete the line, and add `REFRESH_TOKEN_IDLE_MINUTES=30`,
`REFRESH_TOKEN_ABSOLUTE_HOURS=12`. The test suite sets these three values itself and is not affected.

**Session lifetimes check (review M1).** The service refuses to start when
`REFRESH_TOKEN_IDLE_MINUTES` ≤ `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` + 2 (Cloud Run then keeps the
previous revision). Before deploying, read the current values:
`gcloud run services describe brain-mri --region=us-central1 --project=brain-mri-476110 --format="value(spec.template.spec.containers[0].env)"`
— neither variable set means 15 / 30 (fine). Never set the access lifetime back to 60 without
raising the idle limit above 62.

Deployment window and order (the owner runs it; nothing was run by the change):

0. *Release 2026-10-25 (PRs #66, #65, #67, #68 in one release): the order of step 1 below was changed
   at integration because PRB-003 (#68) ships in the same release and needs the FRONTEND FIRST (see
   "Deployment order for PRB-003" below). A new page against the old backend only opens the re-login
   dialog and keeps the work (review M4) and reads both DIS answers; an old page against the new
   backend breaks the lesion panel (PRB-003) and gets 15-minute sessions without silent renewal
   (CAPA-015). The original CAPA-015 order was "backend, then hosting".*
1. **Outside clinical hours, back to back**: deploy hosting first
   (`cd frontend && npm run build && npx firebase deploy --only hosting`), then the backend at once
   (`bash scripts/deploy_backend.sh`).
   `firebase.json` rewrites `/api/v1/auth/**` on the app's own origin to the Cloud Run service
   `brain-mri` (same project), so the `__session` refresh cookie (HttpOnly, Secure,
   SameSite=Strict) is first-party; Firebase Hosting forwards no other cookie name. Between the
   two steps the new page may meet the old backend: a 404/405 from `/refresh` opens the re-login
   dialog and keeps the work (review M4), it never discards it.
   **1b. Client IP — verify BEFORE go-live, i.e. before clinical use resumes (re-review N1; owner
   action; for the 2026-10-25 release this check runs right after the backend deploy, because the
   hosting is deployed first).** The
   backend takes the right-most `X-Forwarded-For` entry and steps left only over published
   Firebase Hosting (Fastly) egress addresses (list in `backend/app/core/client_ip.py`, source
   and date in the file; fetched from https://api.fastly.com/public-ip-list on 2026-10-24 by the
   coordinating agent and matching it exactly — the list changes from time to time, so fetch it
   again first and, if it differs, update the file and its pinned test). Right after the backend deploy, deploy the
   new hosting to a **preview channel** (`cd frontend && npx firebase hosting:channel:deploy
   capa015-ip --expires 1d`), sign in once through the preview URL and once directly against the
   Cloud Run URL, then as administrator read the two newest `auth.login.success` records
   (`GET /api/v1/auth/audit-logs?event_type=auth.login.success&limit=2`): **both `ip_address`
   values must be YOUR public address**. If the preview record shows a proxy address instead,
   Hosting's egress is missing from the list — every user signing in through the app would then
   share ONE login rate-limit bucket (429 at the morning sign-in wave). Fix it without a rebuild:
   `gcloud run services update brain-mri --region=us-central1 --project=brain-mri-476110
   --update-env-vars=^@^TRUSTED_PROXY_CIDRS=<published list + observed range, comma-separated>`,
   then repeat the check. Never put in it a range from which clients reach Cloud Run directly:
   if the proxy address seen is a shared Google Cloud address rather than a Fastly one, do NOT
   trust it (anyone can call Cloud Run from Google Cloud) — stop and decide with the reviewer.
2. Ask users to **reload** the app (a tab still running the old page gets 15-minute sessions and
   no silent renewal until it reloads).
3. **Firestore indexes only**: `firebase deploy --only firestore:indexes` — the three composite
   indexes that filtered `/auth/audit-logs` queries (by actor, event type, outcome) need; without
   them a filtered read answers 503.
4. **Do NOT deploy `firestore.rules` as part of this change** unless the owner decides so after a
   diff. The repository's rules let ANY Firebase-authenticated user read and write `patients`,
   `studies` and `documents`; deploying them could CHANGE the live rules. First compare with the
   live rules (Firebase console → Firestore → Rules, or `firebase firestore:rules:get` if
   available); the backend uses the Admin SDK and does not need the rule changes to work.
5. Optional, recommended: Firestore TTL policies on `refresh_tokens.expires_at` and
   `refresh_token_families.absolute_expires_at`; a log-based alert on
   `AUDIT_SINK_WRITE_FAILED`, `AUDIT_RECORD_DROPPED`, `REFRESH_STORE_UNAVAILABLE`.
6. Verify on **https://app.mstool-ai.com**:
   - `bash test_endpoints.sh --hosting-only` (no password needed): `POST /api/v1/auth/refresh`
     without a cookie must answer FastAPI's **401 JSON** (`{"detail": …}`) — not `index.html`
     (rewrite missing) and not 404/405 (old backend);
   - `bash test_endpoints.sh` (with `ADMIN_DEFAULT_PASSWORD`): check [9] — login through the app
     origin returns `Set-Cookie: __session=…; HttpOnly; Secure; SameSite=Strict; Path=/api/v1/auth`;
   - as administrator, `GET /api/v1/auth/audit-status` answers `"state": "ok"` and
     `GET /api/v1/auth/audit-logs?limit=5` lists the sign-in;
   - the client IP again, on the live app (same check as step 1b, through `app.mstool-ai.com`).
   - if the app is also opened on `brain-mri-476110.firebaseapp.com`, add that origin to
     `CORS_ORIGINS` (refresh refuses origins outside it).

## Deployment order for PRB-003 (DIS only on a confirmed segmentation)

**Deploy the FRONTEND FIRST, then the backend.** From PRB-003 the DIS route answers
`{"evaluation_status": "not_evaluated", ...}` for every segmentation whose regions a radiologist has not
confirmed. A frontend built before PRB-003 reads `region_details` from that answer and the lesion panel
fails (blank panel). The new frontend shows both answers (old and new backend), and the panel now sits in
an error boundary. After both are deployed: open a segmentation, press "Analyze" — the DIS card reads
"DIS (brain MRI): not evaluated" until the regions are classified and a radiologist confirms them.

## In-browser AI with skull removal (REQ-FUNC-115, RC-101 — DRAFT until the owner signs)

In this order, all with `--project=brain-mri-476110` written out (the machine's default project is another product):

1. Skull-removal worker: `cd strip-worker && bash deploy.sh`. It needs the service account `strip-worker@brain-mri-476110.iam.gserviceaccount.com`
   with **no role** (create it once). It grants `roles/run.invoker` on the worker to the main service's account.
2. Backend: `bash scripts/deploy_backend.sh`, then on `brain-mri`: `--update-env-vars SKULL_STRIP_ENABLED=true,SKULL_STRIP_ENDPOINT=<worker URL>`.
3. Model: copy `flames-fold0-2a10bb9d.onnx` (pinned in `plan.ts`, verified by size and SHA-256 in the browser) to `frontend/dist/models/flames/`
   after the build and before `firebase deploy`. It is not in git.
4. Frontend: `cd frontend && npm run build`, step 3, then `npx firebase deploy --only hosting --project brain-mri-476110`. `firebase.json` now
   sends COOP `same-origin` and COEP `credentialless`: the browser AI gets 8 threads.
5. Check: `curl -sI https://app.mstool-ai.com/ | grep -i cross-origin` shows both headers; run the AI on one study with a skull.

Without step 1 or 2 the app still works: an image with a skull is refused by the input gates, with a message that skull removal is not available.

## Reader study: reading before the AI draft (REQ-FUNC-120, RC-132 — DRAFT, N. G. Bonilla Vargas — approved 2026-11-18 (PR #84))

Optional; OFF unless both are set on the backend service (never in the repository):

| Variable | Value | Effect |
|---|---|---|
| `READER_STUDY_UNAIDED_FRACTION` | `0` (default) to `1` | Share of images read without the AI draft first |
| `READER_STUDY_KEY` | a secret string per study (default empty = OFF) | Chooses the images; readers must not know it |

Changing either changes which images are in the set: set them once, before the study starts, and record them in the study protocol.

## Common failures

| Symptom | Cause | Fix |
|---|---|---|
| "Incorrect username or password" | `ENCRYPTION_MASTER_KEY` missing or wrong | Re-set from `backend/.env` |
| CORS blocked in browser | `CORS_ORIGINS` uses `;` instead of `,` | Re-set with comma separator |
| Login works via curl but not browser | CORS + different URL aliases | Add ALL Cloud Run URLs to CORS_ORIGINS |
| 500 on all endpoints | Missing required env var | Check the 9-var list above |
| Passkey sign-in fails on app.mstool-ai.com ("origin" / "RP ID" mismatch) | `WEBAUTHN_RP_ID` / `WEBAUTHN_ORIGIN` not set (default web.app) | Deploy with the current `cloudbuild.yaml` (PRB-038) |
| Blank page after a hosting deploy until the browser is refreshed | HTML cached for an hour, asking for JS files that no longer exist | `firebase.json` from PRB-038 (no-cache for pages); one refresh fixes affected browsers |
| Users asked to sign in again every 15 min; no `__session` cookie | Hosting deployed without the `/api/v1/auth/**` rewrite, or backend older than the rewrite | Deploy backend, then hosting (CAPA-015) |
| Many users refused at sign-in at once (429), or audit records through the app all show the same proxy address | Firebase Hosting's egress address is not in the trusted list (CAPA-015 re-review N1) | Set `TRUSTED_PROXY_CIDRS` (Cloud Run settings update, no rebuild) — step 1b |
| Backend refuses to start locally: refresh idle limit vs access lifetime | Old `JWT_ACCESS_TOKEN_EXPIRE_MINUTES=60` in `backend/.env` | Set 15 / 30 / 12 (see "Developers" above) |
| Red "Audit trail" banner for administrators | Firestore writes of `audit_logs` failing (records kept in the server log) | Check the service account's Firestore access and the logs for `AUDIT_SINK_WRITE_FAILED` |

## Accounts (PRB-020, PRB-024 — DRAFT, PENDING owner approval)

- **Do not set `SELF_REGISTRATION_ENABLED`** on Cloud Run. Self-registration is off by default; with
  `ENVIRONMENT=production` the setting is ignored anyway (a warning is logged). Turning it on for any production use
  needs a code change, a code review and the owner's regulatory decision (EU MDR "making available").
- Check after deploy: `curl -s https://<backend>/api/v1/auth/registration` must answer
  `{"self_registration_enabled":false,"account_creation":"administrator"}`, and the sign-in page must show no
  Register tab.
- Accounts are created by an administrator: `POST /api/v1/auth/users` with an administrator token
  (`username`, `email`, `full_name`, `password`, `role`). The first password is handed over through a separate channel.
- Before the first deployment of this change: review every existing account (`GET /api/v1/auth/users`) and deactivate
  self-registered or unknown accounts (PRB-020 §7).

## Care teams — run BEFORE deploying the backend of PR #70 (PRB-021, PRB-023 — DRAFT, PENDING owner approval)

After this change a clinician sees only the patients of their care team. Records created by clinicians before it have no
assignment, so their creators would see "No patients are assigned to you yet".
1. Save the account list: `GET /api/v1/auth/users` with an administrator token → `users.json`.
2. Dry run (writes nothing; prints patient ids and creator usernames):
   `python scripts/owner/prb021_backfill_creator_care_team.py --project brain-mri-476110 --users-json users.json --granted-by <your admin user id>`
3. Read the plan and the skipped groups (legacy records without provenance, administrator creators, unknown or inactive
   accounts, existing or revoked rows). Then the same command with `--apply`, type `ASSIGN`; keep the backup file it writes
   (unique name; it lists the created ids before each row is written; to undo, revoke exactly those:
   `DELETE /api/v1/patients/{id}/care-team/{assignment_id}` — or, if the backup is lost, every row whose `basis` is
   `prb021_backfill_created_by` granted by you). The script acts only on `brain-mri-476110` and refuses any other project;
   accounts without `"is_active": true` in `users.json` are treated as inactive. Never from an automated agent.
4. Assign the remaining treating clinicians, and triage legacy records (`GET /api/v1/patients/quarantined`), before
   telling users about the change.
5. Only then deploy the backend; after deploy, sign in as a clinician and check that their patients are listed.
