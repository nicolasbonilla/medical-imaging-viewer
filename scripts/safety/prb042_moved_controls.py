"""Twelve earlier negative controls, run again on the change of PRB-042, PRB-043 and PRB-045.

RC-170, RC-171 and RC-151 moved or surrounded the code these mutations change. Those whose place moved were pointed to the new
one in their own script; here all run with the tests bound there and with the machinery of prb038_negative_controls.py (clean
tree required, one anchor each, byte-exact restore on exit and on signals, baseline first). No Class C file is mutated.

    python scripts/safety/prb042_moved_controls.py
Output: docs/iec62304/records/risk_verification/PRB-042_moved_controls_2026-12-27.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prb038_negative_controls as base   # noqa: E402  (also changes to the repository root)
import capa008_negative_controls as capa008   # noqa: E402
import prb003_negative_controls as prb003   # noqa: E402
import prb036_negative_controls as prb036   # noqa: E402
import prb037_negative_controls as prb037   # noqa: E402
import prb040_negative_controls as prb040   # noqa: E402
import release_2026_10_25_negative_controls as release   # noqa: E402

OUT = "docs/iec62304/records/risk_verification/PRB-042_moved_controls_2026-12-27.json"

M = {}
for name in ("C1_client_chosen_reader", "C3_forty_percent_rule_in_api"):
    path, anchor, replacement, what = capa008.M[name]
    M[f"CAPA008_{name}"] = ([(path, anchor, replacement)], what, [f"be:{t}" for t in capa008.TESTS])
for name in ("G6_metadata_route_serves_stored_dis", "G7_list_route_serves_stored_dis"):
    edits, what = prb003.M[name]
    M[f"PRB003_{name}"] = (edits, what, [f"be:{t}" for t in prb003.BACKEND_TESTS])
edits, what = prb003.M["F13_no_refresh_after_saving"]
M["PRB003_F13_no_refresh_after_saving"] = (edits, what, [f"fe:{t}" for t in prb003.FRONTEND_TESTS])
edits, what, test = prb036.M["RC151_M1_lesion_analysis_reuploads_the_mask"]
M["RC151_M1_lesion_analysis_reuploads_the_mask"] = (edits, what, [f"be:{test}"])
for name in ("RC160_M2_failed_reading_kept_on_screen", "RC160_M6_save_keeps_old_modified_at"):
    M[name] = prb037.M[name]
for name in ("RC169_S18_stored_confirmation_not_read", "RC169_S19_earlier_confirmation_written_back",
             "RC169_S20_new_labels_keep_a_confirmation_not_seen"):
    M[name] = prb040.M[name]
edits, tests, what = release.M["I37_classify_allowed_anywhere"]
M["RELEASE_I37_classify_allowed_anywhere"] = (edits, what, [f"fe:{t.removeprefix('frontend/')}" for t in tests])

if __name__ == "__main__":
    base.OUT, base.M = OUT, M
    code = base.main()
    record = json.load(open(OUT, encoding="utf-8"))
    record["class_c_files_mutated"] = []
    json.dump(record, open(OUT, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    sys.exit(code)
