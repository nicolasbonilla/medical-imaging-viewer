"""TEST ONLY — PRB-036 (RC-153): the RC-061 evidence asset re-bound to the matching rule in force.

The measured false-candidate rate (`app/services/assets/longitudinal_false_candidate_evidence.json`) was measured on
the former matching rule (IoU >= 0.3). Since PRB-036 the rule is "overlap >= 0.5 of the smaller lesion", so the
device WITHHOLDS the real rate (RC-061: a rate is served only for the rule it was measured on) until it is measured
again on the new rule (owner decision, PRB-036 §3).

The tests of the MACHINERY that serves a rate (the comparison, the report notice, the assistant's sentence, the read
cache) use this copy: the same figures with `applies_to_rule` set to the rule in force — the shape the asset will have
after the new measurement. The real asset is never changed by a test; its withholding has its own test
(test_capa013_longitudinal_candidates.py::test_rc061_evidence_asset_is_versioned_bound_to_the_rule_and_to_its_source).
"""
import json
from pathlib import Path

import pytest


def write_asset_on_rule_in_force(directory) -> Path:
    from app.services import longitudinal_candidate_safety as lcs
    asset = json.loads(Path(lcs.EVIDENCE_ASSET).read_text(encoding="utf-8"))
    asset["applies_to_rule"] = lcs.current_rule_parameters()
    path = Path(directory) / "longitudinal_false_candidate_evidence.on_rule_in_force.json"
    path.write_text(json.dumps(asset), encoding="utf-8")
    return path


@pytest.fixture
def evidence_on_rule_in_force(tmp_path, monkeypatch):
    from app.services import longitudinal_candidate_safety as lcs
    path = write_asset_on_rule_in_force(tmp_path)
    monkeypatch.setattr(lcs, "EVIDENCE_ASSET", path)
    return path
