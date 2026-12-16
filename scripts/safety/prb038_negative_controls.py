"""Negative controls for PRB-038 (release, configuration, libraries, languages and texts of the 2026-12-15 review):
RC-164 .. RC-168, and RC-139 / RC-141 / RC-142 (added to the manifest by PRB-038 with their real tests).

Each mutation re-introduces ONE defect the fix removed (or removes one sub-control it added) in the real source or
configuration, one at a time, and runs only the test files of the control it belongs to. The script:
  - refuses to start if any file it mutates, or any bound test file, has uncommitted changes (it restores bytes);
  - asserts every anchor occurs exactly once in the LF text, writes the mutation with the file's own line endings,
    restores the exact original bytes after each mutation, on exit and on SIGTERM/SIGBREAK/SIGHUP;
  - runs the frontend tests with vitest (threads pool, JSON report) and the backend tests offline per PRB-002 (a
    credentials file and a gcloud configuration folder that do not exist, an offline project id, no model-provider
    key); nothing reaches a cloud service;
  - checks the baseline passes first and records the failing test names per mutation.

Run from the repository root (ONE heavy run at a time on the owner's computer):
    python scripts/safety/prb038_negative_controls.py              # every mutation
    python scripts/safety/prb038_negative_controls.py --only RC164 # only the mutations whose name starts with RC164
Output: docs/iec62304/records/risk_verification/PRB-038_negative_controls_2026-12-15.json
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
OUT = "docs/iec62304/records/risk_verification/PRB-038_negative_controls_2026-12-15.json"

# bound tests: "fe:" = frontend (relative to frontend/), "be:" = backend (relative to backend/)
T = {
    "HOSTING": "fe:src/config/hosting.prb038.test.ts",
    "RELEASE": "be:tests/unit/test_prb038_release_configuration.py",
    "LOCALES": "fe:src/i18n/locales.prb038.test.ts",
    "I18N": "fe:src/i18n/config.prb038.test.tsx",
    "TOOLS": "fe:src/components/ClinicalToolsPanel.prb038.test.tsx",
    "LOGIN": "fe:src/pages/LoginPage.prb038.test.tsx",
    "CLIENT": "fe:src/services/apiClient.prb038.test.tsx",
    "PANEL": "fe:src/components/SegmentationPanel.prb038.test.tsx",
    "PACS": "fe:src/pages/PACSBrowserPage.prb038.test.tsx",
    "VIEWER": "fe:src/ViewerApp.prb038.test.tsx",
    "HEADER": "fe:src/components/AppHeader.prb038.test.tsx",
    "ZONES": "be:tests/unit/test_periventricular_zones.py",
    "RESEARCH": "fe:src/pages/ResearchPage.rc139.test.tsx",
    "PAPER2": "be:tests/unit/test_rc141_rc142_paper2_f3_f4.py",
}

F = "frontend/src/"
FB = "firebase.json"
CB = "cloudbuild.yaml"
REQ = "backend/requirements.txt"
CI = ".github/workflows/ci.yml"
SBOM = "docs/iec62304/SBOM_CycloneDX.json"
CK = "DEPLOYMENT_CHECKLIST.md"
I18 = F + "i18n/config.ts"
EN = F + "i18n/locales/en.json"
ES = F + "i18n/locales/es.json"
DE = F + "i18n/locales/de.json"
CT = F + "components/ClinicalToolsPanel.tsx"
LP = F + "pages/LoginPage.tsx"
AC = F + "services/apiClient.ts"
SM = F + "hooks/useSegmentationMask.ts"
SP = F + "components/SegmentationPanel.tsx"
PB = F + "pages/PACSBrowserPage.tsx"
ST = F + "api/study.ts"
AH = F + "components/AppHeader.tsx"
UM = F + "components/UserMenu.tsx"
VA = F + "ViewerApp.tsx"
RS = F + "pages/ResearchPage.tsx"
TR = "backend/app/services/tool_runner_service.py"
AIS = "backend/app/services/ai_segmentation_service.py"      # Class C
CTR = "backend/app/api/routes/clinical_tools.py"
PZ = "backend/app/services/periventricular_zones.py"
MCP = "backend/app/mcp/ms_clinical_server.py"
VR = "backend/app/services/verified_report.py"

CSP_API = "connect-src 'self' https://brain-mri-7bp6oqdu7a-uc.a.run.app https://storage.googleapis.com blob: data:;"

M = {  # name: ([(file, anchor, replacement), ...], what it re-introduces, [bound tests])
    # -- RC-164: hosting headers --
    "RC164_M1_assets_not_immutable": (
        [(FB, '"value": "public, max-age=31536000, immutable"', '"value": "public, max-age=3600"')],
        "the fingerprinted build files are cached for an hour only (no year, no immutable)", [T["HOSTING"]]),
    "RC164_M2_pages_cached_an_hour": (
        [(FB, '"value": "no-cache"', '"value": "max-age=3600"')],
        "index.html and the other unversioned files are cached for an hour (an old client after a release)",
        [T["HOSTING"]]),
    "RC164_M3_no_referrer_policy": (
        [(FB, '"value": "strict-origin-when-cross-origin"', '"value": "unsafe-url"')],
        "the full address (with patient and study ids) is sent as referrer to other origins", [T["HOSTING"]]),
    "RC164_M4_camera_allowed": (
        [(FB, '"value": "camera=(), microphone=(), geolocation=(), payment=()"',
          '"value": "microphone=(), geolocation=(), payment=()"')],
        "the camera permission is not switched off", [T["HOSTING"]]),
    "RC164_M5_csp_without_wasm": (
        [(FB, "script-src 'self' 'wasm-unsafe-eval';", "script-src 'self';")],
        "the CSP blocks WebAssembly compilation (the in-browser AI of the viewer)", [T["HOSTING"]]),
    "RC164_M6_csp_without_api_origin": (
        [(FB, CSP_API, "connect-src 'self' https://storage.googleapis.com blob: data:;")],
        "the CSP leaves out the API origin the production build calls", [T["HOSTING"]]),
    # -- RC-165: server release configuration and SOUP --
    "RC165_M1_passkey_domain_not_set": (
        [(CB, ",WEBAUTHN_RP_ID=app.mstool-ai.com,WEBAUTHN_ORIGIN=https://app.mstool-ai.com'", "'")],
        "the server keeps the web.app passkey domain while users open app.mstool-ai.com", [T["RELEASE"]]),
    "RC165_M2_no_session_affinity": (
        [(CB, "      - '--session-affinity'\n", "")],
        "no session affinity on the server", [T["RELEASE"]]),
    "RC165_M3_pyjwt_floating": (
        [(REQ, "PyJWT==2.15.1\n", "PyJWT>=2.8.0\n")],
        "the token signing library is not pinned (each image build takes the newest release)", [T["RELEASE"]]),
    "RC165_M4_python_jose_back": (
        [(REQ, "PyJWT==2.15.1\n", "PyJWT==2.15.1\npython-jose[cryptography]==3.3.0\n")],
        "python-jose (unused, with published advisories) is installed again", [T["RELEASE"]]),
    "RC165_M5_pytest_in_server_image": (
        [(REQ, "PyJWT==2.15.1\n", "PyJWT==2.15.1\npytest>=8.0.0\n")],
        "pytest is shipped in the server image", [T["RELEASE"]]),
    "RC165_M6_ci_unit_job_without_pins": (
        [(CI, "          pip install $(grep -E '^(pytest|pytest-asyncio)==' requirements-test.txt | cut -d' ' -f1) pytest-cov pytest-timeout\n",
          "          pip install pytest-cov pytest-timeout\n")],
        "the CI unit job no longer installs pytest after it left requirements.txt", [T["RELEASE"]]),
    "RC165_M7_sbom_differs": (
        [(SBOM, '"purl": "pkg:pypi/PyJWT@2.15.1"', '"purl": "pkg:pypi/PyJWT@2.10.1"')],
        "the SBOM records another PyJWT version than the one installed", [T["RELEASE"]]),
    "RC165_M8_checklist_without_passkey_settings": (
        [(CK, "| `WEBAUTHN_RP_ID` | `app.mstool-ai.com` |", "| `WEBAUTHN_RP_ID` | (optional) |")],
        "the deployment checklist does not list the passkey domain", [T["RELEASE"]]),
    # -- RC-166: texts, languages and claims --
    "RC166_M1_language_fixed_to_english": (
        [(I18, "    fallbackLng: 'en',\n", "    lng: 'en',\n    fallbackLng: 'en',\n")],
        "the language is fixed to English: the user's choice and the browser language are ignored", [T["I18N"]]),
    "RC166_M2_regional_language_not_mapped": (
        [(I18, "      convertDetectedLanguage: (lng: string) => lng.split('-')[0].toLowerCase(),\n", "")],
        "a regional browser language (es-CO) falls back to English", [T["I18N"]]),
    "RC166_M3_missing_key_in_german": (
        [(DE, '    "segmentationReady": "', '    "segmentationReadyX": "')],
        "a key missing in German (English shown inside the German interface)", [T["LOCALES"]]),
    "RC166_M4_spanish_without_accents": (
        [(ES, '"synthsegDesc": "Parcelación cerebral', '"synthsegDesc": "Parcelacion cerebral')],
        "the Spanish clinical texts lose their accents", [T["LOCALES"]]),
    "RC166_M5_performance_claim_in_text": (
        [(EN, "(FLAMeS, a research nnU-Net model). Review and correct every lesion.",
          "(FLAMeS, state-of-the-art: Dice 0.74, outperforms LST-AI). Review and correct every lesion.")],
        "the FLAMeS description carries figures and a comparison again", [T["LOCALES"]]),
    "RC166_M6_short_regulatory_status": (
        [(ES, '"researchOnly": "Solo investigación: no es un producto sanitario con marcado CE ni autorizado por la FDA"',
          '"researchOnly": "Solo investigación"')],
        "the Spanish regulatory status is shortened", [T["LOCALES"]]),
    "RC166_M7_unavailable_label": (
        [(CT, "{flamesTool?.available ? t('clinical.available', 'Available') : t('clinical.unavailable', 'Not enabled on this installation')}",
          "{flamesTool?.available ? t('clinical.available', 'Available') : 'Unavailable'}")],
        "a tool not offered reads \"Unavailable\" (as if broken) and is not translated", [T["TOOLS"]]),
    "RC166_M8_recommended_label_back": (
        [(CT, '          <h4 className="text-xs font-semibold text-white">FLAMeS</h4>\n',
          '          <h4 className="text-xs font-semibold text-white">FLAMeS <span>Recommended</span></h4>\n')],
        "the \"Recommended\" label is shown on a research tool", [T["TOOLS"]]),
    "RC166_M9_passkey_message_english": (
        [(LP, "toast.error(t('auth.passkeyUsernameFirst', 'Enter your username first'))",
          "toast.error('Enter your username first')")],
        "the passkey message is in English whatever the language", [T["LOGIN"]]),
    "RC166_M10_server_tool_claim": (
        [(TR, '"MS lesion and brain structure segmentation (DynUNet, MONAI; research "\n'
              '                    "model). Segments 20 brain structures and lesions. Research use only: "',
          '"SOTA MS lesion and brain structure segmentation (DynUNet, MONAI; research "\n'
          '                    "model). Segments 20 brain structures and lesions. Research use only: "')],
        "the tool list sent by the server claims state of the art again", [T["RELEASE"]]),
    "RC166_M11_class_c_service_claim": (
        [(AIS, '"MS lesion and brain structure segmentation (DynUNet, MONAI; research "\n'
               '                    "model). 20 brain structures and lesions. Research use only: not a "',
          '"MS lesion and brain structure segmentation, 60% better than SAMSEG (DynUNet, MONAI; research "\n'
          '                    "model). 20 brain structures and lesions. Research use only: not a "')],
        "Class C service: the model list claims a comparison with another tool again", [T["RELEASE"]]),
    "RC166_M12_short_disclaimer_in_results": (
        [(CTR, "not a CE-marked medical device and not FDA-cleared.", "not FDA-cleared for diagnostic use.")],
        "the result of a tool carries the short disclaimer again", [T["RELEASE"]]),
    # -- RC-167: client failure states --
    "RC167_M1_no_default_timeout": (
        [(AC, "  timeout: DEFAULT_TIMEOUT_MS,\n  headers: {\n", "  headers: {\n")],
        "a request the server never answers leaves the spinner on screen for ever", [T["CLIENT"]]),
    "RC167_M2_timeout_message_raw": (
        [(AC, "    if (isRequestTimeout(error)) {\n", "    if (false && isRequestTimeout(error)) {\n")],
        "a request that runs out of time shows \"timeout of 60000ms exceeded\"", [T["CLIENT"]]),
    "RC167_M3_mask_download_bounded": (
        [(SM, "        responseType: 'arraybuffer',\n        timeout: TRANSFER_TIMEOUT,\n",
          "        responseType: 'arraybuffer',\n")],
        "a large mask download is cut at 60 s", [T["CLIENT"]]),
    "RC167_M4_tracking_failure_silent": (
        [(CT, "        setTask((prev) => ({\n          ...(prev ?? { task_id: taskId, tool: '', progress: 0, validation_source: '', created_at: new Date().toISOString() }),\n          status: 'failed',\n",
          "        if (Date.now() > 0) return;\n        setTask((prev) => ({\n          ...(prev ?? { task_id: taskId, tool: '', progress: 0, validation_source: '', created_at: new Date().toISOString() }),\n          status: 'failed',\n")],
        "a task whose progress cannot be read stays \"running\" for ever", [T["TOOLS"]]),
    "RC167_M5_http_status_line_shown": (
        [(CT, "      const msg = messageFromRequestError(err);   // RC-167: the server's reason, not the HTTP status line\n"
              "      setFlamesTask({",
          "      const msg = (err as Error).message;\n"
          "      setFlamesTask({")],
        "\"Request failed with status code 503\" instead of the server's reason", [T["TOOLS"]]),
    "RC167_M6_calm_ms_always_shown": (
        [(SP, "                    {FEATURES.CALM_MS && (\n", "                    {(true || FEATURES.CALM_MS) && (\n")],
        "the CALM-MS panel is shown while the server's routes are switched off (404)", [T["PANEL"]]),
    "RC167_M7_pacs_tracking_silent": (
        [(PB, "          status = await dicomwebAPI.getImportStatus(job_id);\n        } catch (err: unknown) {\n",
          "          status = await dicomwebAPI.getImportStatus(job_id);\n        } catch (err: unknown) {\n          if (err) return;\n")],
        "a PACS import whose progress cannot be read is polled in silence for ever", [T["PACS"]]),
    "RC167_M8_pacs_no_background_notice": (
        [(PB, "            <p className=\"text-xs text-gray-400 mb-4\" data-testid=\"pacs-import-background-notice\">\n"
              "              {t('pacs.importInBackground',",
          "            <p className=\"text-xs text-gray-400 mb-4\" data-testid=\"pacs-import-background-notice\">\n"
          "              {false && t('pacs.importInBackground',"),
         (PB, "      toast.success('Import started', {\n        description: t('pacs.importInBackground',",
          "      toast.success('Import started', {\n        description: false && t('pacs.importInBackground',")],
        "the PACS import does not say it runs in the background and can take minutes", [T["PACS"]]),
    "RC167_M9_dead_study_search_back": (
        [(ST, "  // RC-167 (PRB-038): no `search` here",
          "  async search(query: string) {\n    return (await apiClient.get(`${API_PREFIX}/search`, { params: { q: query } })).data;\n  },\n\n"
          "  // RC-167 (PRB-038): no `search` here")],
        "the study search that calls a route the server does not have is back", [T["CLIENT"]]),
    # -- RC-168: header links ask before unsaved work is dropped --
    "RC168_M1_guard_does_nothing": (
        [(AH, "    if (confirmLeave && !confirmLeave()) e.preventDefault();\n", "    void e;\n")],
        "every header link leaves the viewer without asking", [T["HEADER"], T["VIEWER"]]),
    "RC168_M2_viewer_does_not_pass_the_question": (
        [(VA, "        confirmLeave={confirmDiscardUnsavedWork}   // RC-168: the header's links ask like handleBack (RC-157)\n", "")],
        "the viewer's header links do not ask (the question is not passed)", [T["VIEWER"]]),
    "RC168_M3_breadcrumb_unguarded": (
        [(AH, "                    onClick={guardLeave}\n                    className=\"hover:text-blue-400 transition-colors\"\n",
          "                    className=\"hover:text-blue-400 transition-colors\"\n")],
        "a breadcrumb link leaves the viewer without asking", [T["HEADER"], T["VIEWER"]]),
    "RC168_M4_user_menu_unguarded": (
        [(UM, "onClick={() => { if (confirmLeave && !confirmLeave()) return; navigate('/app/profile'); setOpen(false); }}",
          "onClick={() => { navigate('/app/profile'); setOpen(false); }}"),
         (UM, "onClick={() => { if (confirmLeave && !confirmLeave()) return; setOpen(false); logout(); }}",
          "onClick={() => { setOpen(false); logout(); }}")],
        "Profile and Sign out in the user menu drop unsaved work without asking", [T["HEADER"]]),
    # -- RC-139: periventricular review zones (tests named rc139 by PRB-038) --
    "RC139_M1_count_mismatch_attached": (
        [(PZ, "    if len(found) != len(lesions):\n", "    if False:\n")],
        "zones are attached although the lesions differ from the classification", [T["ZONES"]]),
    "RC139_M2_centroid_mismatch_attached": (
        [(PZ, "        if c and not np.allclose(", "        if False and not np.allclose(")],
        "zones are attached although the lesion centroids differ", [T["ZONES"]]),
    "RC139_M3_status_overstated": (
        [(RS, "{t('research.p1.status', 'Manuscript · not yet peer reviewed')}", "{t('research.p1.status', 'Published study')}")],
        "the Research page presents the manuscript as published", [T["RESEARCH"]]),
    # -- RC-141 / RC-142: paper 2 F3 / F4 --
    "RC141_M1_unconfirmed_regions_given": (
        [(MCP, '    if isinstance(status, dict) and status.get("confirmed") is True:\n        return analysis\n',
          '    if True:\n        return analysis\n')],
        "the assistant receives the regions of an unreviewed automatic marking", [T["PAPER2"]]),
    "RC142_M1_region_line_without_qualifier": (
        [(VR, '"reg_conf": "Lesions per MAGNIMS region (a count of lesion locations, not the diagnostic criteria and not "\n'
              '                    "evidence of multiple sclerosis): ',
          '"reg_conf": "Lesions per MAGNIMS region: (a count of lesion locations, not the diagnostic criteria and not "\n'
          '                    "evidence of multiple sclerosis) ')],
        "the region line no longer says, in the sentence with the counts, what the counts are not", [T["PAPER2"]]),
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
    return {"suite": "backend", "exit": r.returncode, "failed": int(f.group(1)) if f else 0,
            "passed": int(p.group(1)) if p else 0, "errors": int(e.group(1)) if e else 0,
            "failing_tests": sorted(set(re.findall(r"(?:FAILED|ERROR) \S+::(\S+)", r.stdout)))}


def run_frontend(tmp, tests):
    out = os.path.join(tmp, "prb038_negctl_vitest.json")
    if os.path.exists(out):
        os.remove(out)
    r = subprocess.run("npx vitest run " + " ".join(tests) + f" --pool=threads --reporter=json --outputFile={out}",
                       cwd="frontend", shell=True, capture_output=True, text=True, encoding="utf-8", errors="replace",
                       timeout=1800)
    if not os.path.exists(out):
        return {"suite": "frontend", "exit": r.returncode, "failed": 0, "passed": 0, "errors": 1, "failing_tests": [],
                "error_files": ["vitest produced no report"]}
    d = json.load(open(out, encoding="utf-8"))
    res = [a for f in d["testResults"] for a in f["assertionResults"]]
    errors = [f["name"].replace("\\", "/").split("/frontend/")[-1] for f in d["testResults"]
              if f["status"] == "failed" and not f["assertionResults"]]
    return {"suite": "frontend", "exit": r.returncode, "failed": sum(a["status"] == "failed" for a in res),
            "passed": sum(a["status"] == "passed" for a in res), "errors": len(errors),
            "failing_tests": [a["title"] for a in res if a["status"] == "failed"], "error_files": errors}


def run(env, tmp, tests):
    fe = [t[3:] for t in tests if t.startswith("fe:")]
    be = [t[3:] for t in tests if t.startswith("be:")]
    parts = ([run_frontend(tmp, fe)] if fe else []) + ([run_backend(env, be)] if be else [])
    return {"exit": max(p["exit"] for p in parts), "failed": sum(p["failed"] for p in parts),
            "passed": sum(p["passed"] for p in parts), "errors": sum(p["errors"] for p in parts),
            "failing_tests": [t for p in parts for t in p["failing_tests"]]}


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def test_path(t):
    return ("frontend/" if t.startswith("fe:") else "backend/") + t[3:]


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
    tests = sorted({t for _e, _w, ts in M.values() for t in ts})
    dirty = subprocess.run(["git", "status", "--porcelain", "--", *files, *map(test_path, tests)],
                           capture_output=True, text=True).stdout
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
        seen = {}
        for path, anchor, _r in edits:
            base = seen.get(path, text[path])
            c = base.count(anchor)
            assert c == 1, f"{name}: anchor occurs {c}x in {path}, expected 1"
            seen[path] = base
    res = {"executed": datetime.datetime.now().isoformat(timespec="seconds"),
           "tree": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip(),
           "method": "one mutation at a time; each anchor asserted to occur exactly once (LF text); the bound test "
                     "files of the mutated control run (frontend vitest, threads pool; backend pytest offline per "
                     "PRB-002); original bytes restored after each mutation, on exit and on signals, and verified at "
                     "the end; the baseline must pass first",
           "hash_basis": "sha256 of the UTF-8 text with LF line endings",
           "class_c_files_mutated": [AIS],
           "source_sha256": {p: sha(text[p]) for p in files},
           "test_sha256": {test_path(t): sha(open(test_path(t), encoding="utf-8").read().replace("\r\n", "\n"))
                           for t in tests},
           "tests": [test_path(t) for t in tests], "baseline": {}, "mutations": {}}
    with tempfile.TemporaryDirectory() as tmp:
        env = offline_env(tmp)
        res["baseline"] = run(env, tmp, tests)
        print("baseline", res["baseline"]["passed"], "passed", res["baseline"]["failed"], "failed", flush=True)
        if (res["baseline"]["failed"] or res["baseline"]["errors"] or res["baseline"]["exit"] != 0
                or not res["baseline"]["passed"]):
            raise SystemExit("the baseline must pass before the mutations mean anything")
        try:
            for name, (edits, what, bound) in M.items():
                if only and not name.startswith(only):
                    continue
                touched = {}
                for path, anchor, repl in edits:
                    touched[path] = touched.get(path, text[path]).replace(anchor, repl, 1)
                for path, mutated in touched.items():
                    assert mutated != text[path], name
                    open(path, "w", encoding="utf-8", newline=eol[path]).write(mutated)
                out = run(env, tmp, bound)
                out.update({"reintroduces": what, "tests": [test_path(t) for t in bound], "applied": True,
                            "executed": datetime.datetime.now().isoformat(timespec="seconds"),
                            # a failing test or a test file that did not run; the exit code alone is not taken
                            # (vitest also exits 1 on an unhandled error outside any assertion)
                            "detected": bool(out["failed"] or out["errors"])})
                res["mutations"][name] = out
                for path in touched:
                    open(path, "wb").write(_RAW[path])
                print(f"{name:46s} detected={out['detected']} {out['failing_tests'][:2]}", flush=True)
        finally:
            _restore()
        for p in files:   # the restore is byte-exact
            assert open(p, "rb").read() == _RAW[p], p
        res["restored"] = run(env, tmp, tests)
    undetected = sorted(n for n, v in res["mutations"].items() if not v["detected"])
    res["summary"] = {"mutations": len(res["mutations"]), "detected": len(res["mutations"]) - len(undetected),
                      "undetected": undetected}
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(res, open(OUT, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    r = res["restored"]
    print(f"restored {r['passed']} passed / {r['failed']} failed | detected {res['summary']['detected']} of "
          f"{res['summary']['mutations']} -> {OUT}")
    return 1 if undetected or r["failed"] or r["errors"] or r["exit"] != 0 else 0


if __name__ == "__main__":
    sys.exit(main())
