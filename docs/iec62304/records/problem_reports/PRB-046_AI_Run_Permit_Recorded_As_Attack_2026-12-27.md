# PRB-046 — The Permit of an AI Run Was Now and Then Recorded as an Attack

*Software problem report per SPR-001 §1 (layout of PRB-041). Numbering: next free after PRB-045. GitHub Issue: not raised —
owner action.*

**Problem ID**: PRB-046
**Reporter**: AI coding agent. A test of the quality gate failed once in the runs of this branch, and passed the next time.
**Date**: 2026-12-27
**Version**: `main` @ `504b027` (published). Since the input check runs on every route (RC-147, PR #95, 2026-12-16).
**Severity**: **Minor** proposed — *pending owner approval*. A false entry in the security record. No request was refused: the
published server records and lets the request go on.
**Status**: OPEN — fixed on branch `fix/lesion-records-kept`, not merged, not deployed. *pending owner approval*.

Requirement: REQ-SAFE-070 (existing, not changed): "shall never validate passwords, tokens or credential blobs". Hazard:
HAZ-010. Risk control: RC-147 (existing). Test: `test_rc147_prb046_the_permit_of_an_ai_run_is_not_taken_for_an_attack`, in
`backend/tests/unit/test_rc147_request_limits_validation_captcha.py`. Negative control:
`RC147_M4_run_permit_checked_as_text`, `scripts/safety/prb042_negative_controls.py`.

## 1. Finding, cause and fix

Before the AI runs in the browser, the server gives the page a signed permit, which the page sends back with the result
(`run_token`). It is a text of random characters. The input check looks for words and signs of an attack in every text it
receives, and the field was not in the list of those it must not read. In 20,000 permits made for this report, 202 (1.0%) held
one by chance, 197 of them two hyphens in a row.

With the setting of the published server the check records and does not refuse. In strict mode the clinician would have been
refused the result of one AI run in a hundred.

**Fix**: `run_token` is in that list (`core/security/validation_middleware.py`), as the tokens of sign-in and of passkeys are.

## 2. Verification

- The test sends a permit with two hyphens in a row and a word of the list, in strict mode: the request reaches its route and
  nothing is recorded. It also checks that the field has the name that the route reads.
- Negative control (`cf43cac`): detected.

## 3. Owner actions

1. Severity, and whether a CAPA is needed (proposed: none). *pending owner approval*.
