"""Negative controls for PRB-035 (server security review of 2026-12-15): RC-143 .. RC-149.

Each mutation re-introduces ONE defect the fix removed (or removes one sub-control it added) in the real source, one at
a time, and runs only the test file of the control it belongs to. The script:
  - refuses to start if any file it mutates has uncommitted changes (it restores bytes from a snapshot);
  - asserts every anchor occurs exactly once in the LF text, writes the mutation with the file's own line endings,
    restores the exact original bytes after each mutation, on exit and on SIGTERM/SIGBREAK/SIGHUP;
  - runs the backend tests offline per PRB-002 (a credentials file and a gcloud configuration folder that do not
    exist, an offline project id, no model-provider key); nothing reaches a cloud service;
  - checks the baseline passes first and records the failing test names per mutation.

Run from the repository root:
    python scripts/safety/prb035_negative_controls.py              # every mutation
    python scripts/safety/prb035_negative_controls.py --only RC147 # only the mutations whose name starts with RC147
Output: docs/iec62304/records/risk_verification/PRB-035_negative_controls_2026-12-15.json
NEVER run this while anything else edits the files it mutates.
"""
import atexit
import datetime
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
os.chdir(ROOT)
PY = os.path.join(ROOT, "backend", "venv", "Scripts", "python.exe")
if not os.path.exists(PY):
    PY = os.path.join(ROOT, "..", "..", "..", "backend", "venv", "Scripts", "python.exe")   # a worktree of the repo
if not os.path.exists(PY):
    PY = sys.executable
OUT = "docs/iec62304/records/risk_verification/PRB-035_negative_controls_2026-12-15.json"

T = {
    "RC143": "tests/unit/test_rc143_account_state_every_request.py",
    "RC144": "tests/unit/test_rc144_shared_token_revocation.py",
    "RC145": "tests/unit/test_rc145_passkeys_and_uniform_signin_errors.py",
    "RC146": "tests/unit/test_rc146_role_checks_on_changing_routes.py",
    "RC147": "tests/unit/test_rc147_request_limits_validation_captcha.py",
    "RC148": "tests/unit/test_rc148_upload_integrity.py",
    "RC149": "tests/unit/test_rc149_exposure_headers_logs_rules.py",
}

SVC = "backend/app/security/auth.py"
MODELS = "backend/app/security/models.py"
JWT = "backend/app/security/jwt_manager.py"
AUTHN = "backend/app/api/routes/authentication.py"
AUTHR = "backend/app/api/routes/auth.py"
DOCS = "backend/app/api/routes/documents.py"
SEGR = "backend/app/api/routes/segmentation.py"
STR = "backend/app/api/routes/studies.py"
CARE = "backend/app/services/care_team_service.py"
WSS = "backend/app/services/websocket_service.py"
RLM = "backend/app/core/security/rate_limit_middleware.py"
CAPTCHA = "backend/app/security/captcha.py"
VALM = "backend/app/core/security/validation_middleware.py"
SSVC = "backend/app/services/study_service_firestore.py"
STORE = "backend/app/services/storage_service.py"
HDR = "backend/app/core/security/baseline_headers.py"
MAIN = "backend/app/main.py"
LOGM = "backend/app/core/logging/middleware.py"
PAT = "backend/app/api/routes/patients.py"
FRULES = "firestore.rules"

M = {  # name: ([(file, anchor, replacement), ...], what it re-introduces, bound test file)
    # ── RC-143: own profile, account state read on every request ──
    "RC143_M1_account_state_not_applied": (
        [(SVC, "    reason = refusal_reason(stored, current_user.role)\n", "    reason = None\n")],
        "a deactivated, locked, demoted or deleted account keeps working until its token expires", T["RC143"]),
    "RC143_M2_own_profile_accepts_extra_fields": (
        [(MODELS, '    model_config = ConfigDict(extra="forbid")\n', '    model_config = ConfigDict(extra="ignore")\n')],
        "PATCH /auth/me silently accepts role and is_active", T["RC143"]),
    # ── RC-144: revocation shared between instances, generic error ──
    "RC144_M1_revocation_only_in_this_process": (
        [(JWT, "        return get_revocation_check().is_revoked(jti)\n", "        return False\n")],
        "a logout on one instance leaves the token valid on the others", T["RC144"]),
    # ── RC-145: passkeys read the stored account; uniform sign-in errors; passkeys deleted with the user ──
    "RC145_M1_locked_account_told_apart": (
        [(AUTHN, '            raise HTTPException(\n                status_code=status.HTTP_401_UNAUTHORIZED,\n'
                 '                detail=GENERIC_LOGIN_ERROR,\n                headers={"WWW-Authenticate": "Bearer"},\n'
                 '            )\n        else:\n',
          '            raise HTTPException(\n                status_code=status.HTTP_403_FORBIDDEN,\n'
          '                detail="Account is locked",\n                headers={"WWW-Authenticate": "Bearer"},\n'
          '            )\n        else:\n')],
        "a locked account answers differently from a wrong password (account enumeration)", T["RC145"]),
    "RC145_M2_passkey_ignores_account_state": (
        [(AUTHR, "        if not user or _passkey_account_refused(user):\n", "        if not user:\n")],
        "a passkey sign-in starts for an inactive or locked account", T["RC145"]),
    "RC145_M3_passkeys_survive_user_deletion": (
        [(SVC, "            removed = delete_all_credentials_for_user(user_id)\n", "            removed = 0\n")],
        "the passkeys of a deleted user stay in the store", T["RC145"]),
    # ── RC-146: role and object checks on routes that change data ──
    "RC146_M1_hard_delete_document_any_role": (
        [(DOCS, "    if hard_delete and current_user.role != UserRole.ADMIN:\n", "    if False:\n")],
        "a non-administrator erases a document permanently", T["RC146"]),
    "RC146_M2_segmentation_delete_view_permission": (
        [(SEGR, "require_permission(Permission.SEGMENTATION_DELETE)", "require_permission(Permission.SEGMENTATION_VIEW)")],
        "a viewer or technician deletes a segmentation", T["RC146"]),
    "RC146_M3_upload_init_view_permission": (
        [(STR, "    request: UploadInitRequest,\n    study_service: IStudyService = Depends(get_study_service),\n"
               "    current_user: User = Depends(require_permission(Permission.IMAGE_UPLOAD))",
          "    request: UploadInitRequest,\n    study_service: IStudyService = Depends(get_study_service),\n"
          "    current_user: User = Depends(require_permission(Permission.IMAGE_VIEW))")],
        "a viewer starts an image upload", T["RC146"]),
    "RC146_M4_care_team_revoke_any_patient": (
        [(CARE, '        if patient_id is None or str((snapshot.to_dict() or {}).get("patient_id", "")) != str(patient_id):\n',
          "        if False:\n")],
        "a care-team assignment of another patient is revoked through this patient's route", T["RC146"]),
    "RC146_M5_websocket_message_not_authorized": (
        [(WSS, "    async def _authorized_file(self, connection_id: str, file_id: str) -> Optional[str]:\n",
          "    async def _authorized_file(self, connection_id: str, file_id: str) -> Optional[str]:\n"
          "        return file_id\n")],
        "a websocket message reads any file id without authorization", T["RC146"]),
    # ── RC-147: exemptions by exact match, limits applied, detection mode, image CAPTCHA ──
    "RC147_M1_root_exempts_every_path": (
        [(RLM, "            if path == '/':\n", "            if path.startswith('/'):\n")],
        "'/' exempts every path from the rate limit and the input validation (the defect as found)", T["RC147"]),
    "RC147_M2_captcha_returns_its_answer": (
        [(CAPTCHA, "        return challenge_id, render_captcha_image(challenge_text)\n",
          "        return challenge_id, challenge_text\n")],
        "the CAPTCHA response carries its own answer in plain text", T["RC147"]),
    "RC147_M3_secrets_validated": (
        [(VALM, "            if str(key).lower() in UNVALIDATED_FIELDS:\n", "            if False:\n")],
        "passwords and credential blobs go through the keyword validators", T["RC147"]),
    # ── RC-148: signed upload conditions, size, content and checksum verified at completion ──
    "RC148_M1_checksum_not_checked": (
        [(SSVC, '    if digest.lower() != (declared_sha256 or "").lower():\n', "    if False:\n")],
        "a stored file that does not match the declared checksum is accepted", T["RC148"]),
    "RC148_M2_content_not_checked": (
        [(SSVC, "    if not content_matches_kind(kind, head):\n", "    if False:\n")],
        "a file that is not DICOM or NIfTI is accepted under an allowed extension", T["RC148"]),
    "RC148_M3_overwrite_allowed": (
        [(STORE, '        headers["x-goog-if-generation-match"] = "0"\n', "        pass\n")],
        "a signed upload URL can overwrite an existing object", T["RC148"]),
    # ── RC-149: exposure (logs, caches, API description, rules) ──
    "RC149_M1_patient_images_cacheable": (
        [(HDR, 'PATIENT_DATA_CACHE_CONTROL = "private, no-store"\n', 'PATIENT_DATA_CACHE_CONTROL = "public, max-age=3600"\n')],
        "patient images and masks kept by shared caches", T["RC149"]),
    "RC149_M2_api_docs_in_production": (
        [(MAIN, '    return (environment or "").strip().lower() != "production"\n', "    return True\n")],
        "the API description served in production", T["RC149"]),
    "RC149_M3_concrete_path_logged": (
        [(LOGM, "        template = route_template(request)\n", "        template = str(request.url)\n")],
        "the concrete path and query (record numbers, file names) written to the log", T["RC149"]),
    "RC149_M4_mrn_404_tells_apart": (
        [(PAT, '        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Patient not found")\n'
               "    # CAPA-009 (RC-036)",
          '        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Patient with MRN {mrn} not found")\n'
          "    # CAPA-009 (RC-036)")],
        "an unknown record number answered differently, with the MRN echoed", T["RC149"]),
    "RC149_M5_firestore_rules_open": (
        [(FRULES, "      allow read, write: if false;\n", "      allow read, write: if request.auth != null;\n")],
        "any signed-in Firebase user reads and writes the database directly (the defect as found)", T["RC149"]),
}


def offline_env(tmp):
    """PRB-002: backend tests never reach a real cloud service or the model provider."""
    env = dict(os.environ)
    for name in ("ANTHROPIC_API_KEY", "FIRESTORE_EMULATOR_HOST"):
        env.pop(name, None)
    env.update({"GOOGLE_APPLICATION_CREDENTIALS": os.path.join(tmp, "no-such-credentials.json"),
                "CLOUDSDK_CONFIG": os.path.join(tmp, "empty-gcloud"), "GOOGLE_CLOUD_PROJECT": "mstool-offline-tests"})
    os.makedirs(env["CLOUDSDK_CONFIG"], exist_ok=True)
    return env


def run_backend(env, tests):
    r = subprocess.run([PY, "-m", "pytest", *tests, "-q", "-p", "no:cacheprovider", "-o", "log_cli=false",
                        "--timeout=120"],
                       cwd="backend", capture_output=True, text=True, encoding="utf-8", errors="replace", env=env,
                       timeout=1200)
    f = re.search(r"(\d+) failed", r.stdout)
    p = re.search(r"(\d+) passed", r.stdout)
    e = re.search(r"(\d+) error", r.stdout)
    return {"exit": r.returncode, "failed": int(f.group(1)) if f else 0,
            "passed": int(p.group(1)) if p else 0, "errors": int(e.group(1)) if e else 0,
            "failing_tests": sorted(set(re.findall(r"(?:FAILED|ERROR) \S+::(\S+)", r.stdout)))}


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


_RAW = {}


def _restore():
    for p, b in _RAW.items():
        try:
            if open(p, "rb").read() != b:
                open(p, "wb").write(b)
        except OSError:
            open(p, "wb").write(b)


def _on_signal(signum, _frame):
    _restore()
    raise SystemExit(f"interrupted by signal {signum}; every mutated file restored")


def main():
    only = sys.argv[sys.argv.index("--only") + 1] if "--only" in sys.argv else None
    files = sorted({e[0] for edits, _w, _t in M.values() for e in edits})
    dirty = subprocess.run(["git", "status", "--porcelain", "--", *files], capture_output=True, text=True).stdout
    if dirty.strip():
        raise SystemExit(f"uncommitted changes in {dirty.split()}: commit them first (the script restores bytes)")
    _RAW.update({p: open(p, "rb").read() for p in files})
    atexit.register(_restore)
    for sig in ("SIGTERM", "SIGBREAK", "SIGHUP"):
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), _on_signal)
    text = {p: b.decode("utf-8").replace("\r\n", "\n") for p, b in _RAW.items()}
    eol = {p: "\r\n" if b"\r\n" in b else "\n" for p, b in _RAW.items()}
    for name, (edits, _w, _t) in M.items():
        for path, anchor, _r in edits:
            c = text[path].count(anchor)
            assert c == 1, f"{name}: anchor occurs {c}x in {path}, expected 1"
    tests = sorted(set(T.values()))
    res = {"executed": datetime.datetime.now().isoformat(timespec="seconds"),
           "tree": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
           "method": "one mutation at a time; each anchor asserted to occur exactly once (LF text); the bound test file "
                     "of the mutated control runs (backend pytest offline per PRB-002); original bytes restored after "
                     "each mutation, on exit and on signals, and verified at the end; the baseline must pass first",
           "hash_basis": "sha256 of the UTF-8 text with LF line endings",
           "source_sha256": {p: sha(text[p]) for p in files},
           "test_sha256": {t: sha(open("backend/" + t, encoding="utf-8").read().replace("\r\n", "\n")) for t in tests},
           "tests": tests, "baseline": {}, "mutations": {}}
    with tempfile.TemporaryDirectory() as tmp:
        env = offline_env(tmp)
        res["baseline"] = run_backend(env, tests)
        print("baseline", res["baseline"]["passed"], "passed", res["baseline"]["failed"], "failed", flush=True)
        if res["baseline"]["failed"] or res["baseline"]["errors"] or not res["baseline"]["passed"]:
            raise SystemExit("the baseline must pass before the mutations mean anything")
        try:
            for name, (edits, what, test) in M.items():
                if only and not name.startswith(only):
                    continue
                touched = {}
                for path, anchor, repl in edits:
                    touched[path] = touched.get(path, text[path]).replace(anchor, repl, 1)
                for path, mutated in touched.items():
                    assert mutated != text[path], name
                    open(path, "w", encoding="utf-8", newline=eol[path]).write(mutated)
                out = run_backend(env, [test])
                out.update({"reintroduces": what, "test": test, "applied": True,
                            "executed": datetime.datetime.now().isoformat(timespec="seconds"),
                            "detected": bool(out["failed"] or out["errors"] or out["exit"] != 0)})
                res["mutations"][name] = out
                for path in touched:
                    open(path, "wb").write(_RAW[path])
                print(f"{name:46s} detected={out['detected']} {out['failing_tests'][:2]}", flush=True)
        finally:
            _restore()
        for p in files:   # the restore is byte-exact
            assert open(p, "rb").read() == _RAW[p], p
        res["restored"] = run_backend(env, tests)
    undetected = sorted(n for n, v in res["mutations"].items() if not v["detected"])
    res["summary"] = {"mutations": len(res["mutations"]), "detected": len(res["mutations"]) - len(undetected),
                      "undetected": undetected}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(res, open(OUT, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    r = res["restored"]
    print(f"restored {r['passed']} passed / {r['failed']} failed | detected {res['summary']['detected']} of "
          f"{res['summary']['mutations']} -> {OUT}")
    return 1 if undetected or r["failed"] or r["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
