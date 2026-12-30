"""Negative controls for PRB-039 (RC-139: the Research page says no more than the current manuscript).

Each mutation puts back ONE statement that PRB-039 removed, or drops one it added, in ResearchPage.tsx, and runs the
page's test file. The machinery (clean tree required, one anchor each, byte-exact restore on exit and on signals,
baseline first) is that of prb038_negative_controls.py.

Run from the repository root (ONE heavy run at a time on the owner's computer):
    python scripts/safety/prb039_negative_controls.py
Output: docs/iec62304/records/risk_verification/PRB-039_negative_controls_2026-12-23.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prb038_negative_controls as base   # noqa: E402  (also changes to the repository root)

RS, TEST = base.RS, base.T["RESEARCH"]
OUT = "docs/iec62304/records/risk_verification/PRB-039_negative_controls_2026-12-23.json"
M = {  # name: ([(file, anchor, replacement)], what it re-introduces, [bound tests]) - read by test_negative_controls_validity.py
    "RC139_M4_cause_claimed": (
        [(RS, "Each site had its own scanner, sequence and people, so this comparison cannot tell which of them made the "
              "difference. Age counts too:", "The rate followed the site and its scanner, not age:")],
        "the page says that the scanner, and not age, made the difference between the sites", [TEST]),
    "RC139_M5_unmet_criteria_left_out": (
        [(RS, "The main criterion of that plan was met; its two secondary criteria were not.",
          "Confirmed on independent data.")],
        "the page says the rule was confirmed and leaves out the two criteria it did not meet", [TEST]),
    "RC139_M6_cost_in_ms_left_out": (
        [(RS, ", and 16 of 20 people with MS still met the pattern, down from 20", "")],
        "the page gives the gain in healthy adults without its cost in people with MS", [TEST]),
    "RC139_M7_old_comparison": (
        [(RS, "in 4,790 automatic marks and expert-marked lesions from 339 scans", "in 9,203 lesions from 352 scans")],
        "the comparison of the application with the study counts the data of the withdrawn confirmation", [TEST]),
    "RC139_M8_plan_misdated": (
        [(RS, "under a plan timestamped before those images were downloaded", "under a plan published before those images were downloaded")],
        "the page says that the plan was published before the images were downloaded, which the study corrected in public", [TEST]),
}

if __name__ == "__main__":
    base.OUT, base.M = OUT, M
    code = base.main()
    record = json.load(open(OUT, encoding="utf-8"))
    record["class_c_files_mutated"] = []
    json.dump(record, open(OUT, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    sys.exit(code)
