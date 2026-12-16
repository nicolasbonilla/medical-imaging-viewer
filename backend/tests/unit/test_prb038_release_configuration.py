"""PRB-038 — release configuration of the server and the texts it sends.

RC-165 (REQ-SAFE-084): what is released is what was verified and matches the domain in use.
  - the deploy step sets the passkey relying party to the domain users open (app.mstool-ai.com); without it the
    server used its default brain-mri-476110.web.app and every passkey sign-in on app.mstool-ai.com failed;
  - session affinity is on (no cost); CPU throttling and min-instances 0 are kept (owner's cost decisions);
  - the named server SOUP is pinned exactly (PyJWT, webauthn, nilearn, google-*), python-jose and passlib are gone
    and nothing imports them, pytest is a test requirement only, and the CI jobs that run pytest after installing
    requirements.txt install its pins from requirements-test.txt.
RC-166 (REQ-SAFE-085): the tool list and the tool result sent by the server state the regulatory status in full and
carry no performance figure or comparison with other tools.
"""
import ast
import json
import re
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[2]
ROOT = BACKEND.parent


def _deploy_args():
    text = (ROOT / "cloudbuild.yaml").read_text(encoding="utf-8")
    start = text.index("- 'deploy'")
    end = text.index("# Cost guardrail", start)
    block = text[start:end]
    return [m.group(1) for m in re.finditer(r"^\s*-\s*'([^']*)'\s*$", block, re.M)]


def _env_vars():
    args = _deploy_args()
    i = args.index("--update-env-vars")
    return dict(kv.split("=", 1) for kv in args[i + 1].split(","))


def _requirements(name):
    pins = {}
    for line in (BACKEND / name).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].strip()
        if not line:
            continue
        m = re.match(r"^([A-Za-z0-9_.\-]+)(\[[^\]]*\])?\s*(==|>=|<=|~=|>|<)?\s*([^\s;]*)", line)
        if m:
            pins[m.group(1).lower()] = (m.group(3), m.group(4))
    return pins


# --------------------------------------------------------------------------- RC-165: deploy configuration

def test_rc165_passkeys_are_bound_to_the_domain_users_open():
    env = _env_vars()
    assert env.get("WEBAUTHN_RP_ID") == "app.mstool-ai.com"
    assert env.get("WEBAUTHN_ORIGIN") == "https://app.mstool-ai.com"
    # the origin's host is the relying party (WebAuthn refuses any other pair)
    assert re.sub(r"^https://", "", env["WEBAUTHN_ORIGIN"]) == env["WEBAUTHN_RP_ID"]


def test_rc165_the_server_reads_the_passkey_settings_from_the_environment(monkeypatch):
    from app.core.config import Settings
    monkeypatch.setenv("WEBAUTHN_RP_ID", "app.mstool-ai.com")
    monkeypatch.setenv("WEBAUTHN_ORIGIN", "https://app.mstool-ai.com")
    s = Settings()
    assert s.WEBAUTHN_RP_ID == "app.mstool-ai.com"
    assert s.WEBAUTHN_ORIGIN == "https://app.mstool-ai.com"


def test_rc165_session_affinity_on_cost_settings_unchanged():
    args = _deploy_args()
    assert "--session-affinity" in args
    # cost decisions of the owner, not changed by PRB-038
    assert "--min-instances=0" in args
    assert "--cpu-throttling" in args
    assert "--no-cpu-throttling" not in args
    assert not any(a.startswith("--set-env-vars") for a in args)   # would erase the secrets set out of band


def test_rc165_deployment_checklist_lists_the_passkey_settings():
    text = (ROOT / "DEPLOYMENT_CHECKLIST.md").read_text(encoding="utf-8")
    # the variable table names each setting with the value to deploy (not only the failure row further down)
    assert "| `WEBAUTHN_RP_ID` | `app.mstool-ai.com` |" in text
    assert "| `WEBAUTHN_ORIGIN` | `https://app.mstool-ai.com` |" in text
    assert "--session-affinity" in text and "does not replace" in text


# --------------------------------------------------------------------------- RC-165: server SOUP

NAMED = ("pyjwt", "webauthn", "nilearn", "google-auth", "google-auth-oauthlib", "google-auth-httplib2",
         "google-api-python-client", "google-cloud-storage", "google-cloud-aiplatform")


@pytest.mark.parametrize("package", NAMED)
def test_rc165_named_soup_is_pinned_exactly(package):
    pins = _requirements("requirements.txt")
    assert package in pins, f"{package} missing from requirements.txt"
    op, version = pins[package]
    assert op == "==" and re.fullmatch(r"\d+(\.\d+)+", version), f"{package} is not pinned exactly: {op}{version}"


def test_rc165_versions_recorded_in_requirements():
    pins = _requirements("requirements.txt")
    assert pins["pyjwt"] == ("==", "2.15.1")          # 2.10.1 has published advisories (PRB-038 §1)
    assert pins["webauthn"] == ("==", "2.2.0")        # newest release installable with cryptography 43.0.1
    assert pins["cryptography"] == ("==", "43.0.1")   # webauthn 2.3+ needs >= 43.0.3: keep the pair consistent
    assert pins["google-auth"][1] >= "2.47.0"         # google-cloud-aiplatform 1.136.0 requires >= 2.47.0


def test_rc165_unused_auth_libraries_removed_and_not_imported():
    pins = _requirements("requirements.txt")
    assert "python-jose" not in pins and "passlib" not in pins
    for path in (BACKEND / "app").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module]
            for n in names:
                assert n.split(".")[0] not in ("jose", "passlib"), f"{path} imports {n}"


def test_rc165_pytest_is_a_test_requirement_only():
    runtime = _requirements("requirements.txt")
    test = _requirements("requirements-test.txt")
    for name in ("pytest", "pytest-asyncio"):
        assert name not in runtime, f"{name} is installed in the server image"
        assert test.get(name, (None,))[0] == "==", f"{name} is not pinned in requirements-test.txt"


def test_rc165_ci_jobs_that_run_pytest_install_it():
    """A job that installs only requirements.txt and then runs pytest would fail after the move."""
    for wf in (ROOT / ".github" / "workflows").glob("*.yml"):
        text = wf.read_text(encoding="utf-8")
        for job in re.split(r"\n  (?=[a-z][a-z0-9_-]*:\n)", text):
            runs_pytest = re.search(r"python -m pytest|scripts/safety/\S+negative_controls\.py", job)
            installs_runtime = re.search(r"pip install -r (?:backend/)?requirements\.txt", job)
            if not (runs_pytest and installs_runtime):
                continue
            # an install command that reads requirements-test.txt (a comment naming the file does not count)
            assert re.search(r"^\s*pip install [^\n#]*requirements-test\.txt", job, re.M), \
                f"{wf.name}: a job runs pytest without installing its pins"


def test_rc165_soup_list_and_sbom_record_the_pinned_versions():
    soup = (ROOT / "docs" / "iec62304" / "09_SOUP_Bill_of_Materials.md").read_text(encoding="utf-8")
    assert re.search(r"SOUP-BE-031 \| PyJWT[^\n]*\*\*2\.15\.1\*\*", soup)
    assert re.search(r"SOUP-BE-013 \| WebAuthn \(py\) \| \*\*2\.2\.0\*\*", soup)
    assert "~~python-jose~~" in soup
    sbom = json.loads((ROOT / "docs" / "iec62304" / "SBOM_CycloneDX.json").read_text(encoding="utf-8"))
    comps = {c["name"]: c["version"] for c in sbom["components"]}
    purls = {c["name"]: c.get("purl") for c in sbom["components"]}
    pins = _requirements("requirements.txt")
    for name in ("PyJWT", "webauthn", "nilearn", "google-auth", "google-cloud-storage", "google-api-python-client"):
        assert comps.get(name) == pins[name.lower()][1], f"SBOM {name} {comps.get(name)} != requirements"
        assert purls.get(name) == f"pkg:pypi/{name}@{pins[name.lower()][1]}", f"SBOM purl of {name}: {purls.get(name)}"
    assert "python-jose" not in comps


# --------------------------------------------------------------------------- RC-166: texts sent by the server

def test_rc166_tool_list_has_no_performance_claim_and_states_the_status():
    from app.services.tool_runner_service import ToolRunnerService
    tools = [t if isinstance(t, dict) else t.model_dump() for t in ToolRunnerService().list_tools()]
    for t in tools:
        d = t["description"]
        assert not re.search(CLAIM, d, re.I), (t["id"], d)
    flames = next(t for t in tools if t["id"] == "flames")
    assert "not a CE-marked medical device and not FDA-cleared" in flames["description"]


CLAIM = r"Dice\s*0\.\d|F1\s*0\.\d|outperform|SOTA|state-of-the-art|better than|\d+\s*% (?:better|more)"


def test_rc166_model_texts_shown_to_users_carry_no_performance_claim():
    """Every string literal in the files that describe the AI tools to the user (incl. the Class C service)."""
    import ast
    for rel in ("app/services/tool_runner_service.py", "app/services/ai_segmentation_service.py",
                "app/api/routes/clinical_tools.py"):
        tree = ast.parse((BACKEND / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                assert not re.search(CLAIM, node.value, re.I), (rel, node.lineno, node.value[:90])


def test_rc166_tool_result_disclaimer_states_the_status_in_full():
    src = (BACKEND / "app" / "api" / "routes" / "clinical_tools.py").read_text(encoding="utf-8")
    assert "Research use only: \"\n                \"not a CE-marked medical device and not FDA-cleared." in src
    assert "Not FDA-cleared for diagnostic use." not in src
