"""Negative controls for PRB-037 (viewer, segmentation and review defects of the 2026-12-15 review): RC-157 .. RC-163.

Each mutation re-introduces ONE defect the fix removed (or removes one sub-control it added) in the real source, one at
a time, and runs only the test files of the control it belongs to. The script:
  - refuses to start if any file it mutates, or any bound test file, has uncommitted changes (it restores bytes);
  - asserts every anchor occurs exactly once in the LF text, writes the mutation with the file's own line endings,
    restores the exact original bytes after each mutation, on exit and on SIGTERM/SIGBREAK/SIGHUP;
  - runs the frontend tests with vitest (threads pool, JSON report) and the backend tests offline per PRB-002 (a
    credentials file and a gcloud configuration folder that do not exist, an offline project id, no model-provider
    key); nothing reaches a cloud service;
  - checks the baseline passes first and records the failing test names per mutation.

Run from the repository root (ONE heavy run at a time on the owner's computer):
    python scripts/safety/prb037_negative_controls.py              # every mutation
    python scripts/safety/prb037_negative_controls.py --only RC162 # only the mutations whose name starts with RC162
Output: docs/iec62304/records/risk_verification/PRB-037_negative_controls_2026-12-15.json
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
OUT = "docs/iec62304/records/risk_verification/PRB-037_negative_controls_2026-12-15.json"

# bound tests: "fe:" = frontend (relative to frontend/), "be:" = backend (relative to backend/)
T = {
    "VIEWER": "fe:src/ViewerApp.prb037.test.tsx",
    "PANELS": "fe:src/components/SegmentationPanel.prb037.test.tsx",
    "DATA": "fe:src/hooks/useSegmentationData.prb037.test.tsx",
    "MASK": "fe:src/hooks/useSegmentationMask.prb037.test.ts",
    "CANVAS": "fe:src/components/SegmentationCanvasLocal.prb037.test.tsx",
    "LESIONS": "fe:src/components/LesionDashboard.prb037.test.tsx",
    "REPORT": "fe:src/components/AIReportPanel.prb037.test.tsx",
    "LONG": "fe:src/components/LongitudinalCompare.prb037.test.tsx",
    "V3D": "fe:src/components/ImageViewer3D.prb037.test.tsx",
    "WORKER": "fe:src/workers/edgeAI.worker.prb037.test.ts",
    "EDGE": "fe:src/hooks/useEdgeAI.prb037.test.tsx",
    "RC163": "be:tests/unit/test_rc163_metadata_writes_keep_the_mask.py",
}

F = "frontend/src/"
UW = F + "utils/unsavedWork.ts"
VA = F + "ViewerApp.tsx"
SP = F + "components/SegmentationPanel.tsx"
CP = F + "components/ControlPanel.tsx"
SD = F + "hooks/useSegmentationData.ts"
SM = F + "hooks/useSegmentationMask.ts"
CV = F + "components/SegmentationCanvasLocal.tsx"
LD = F + "components/LesionDashboard.tsx"
RP = F + "components/AIReportPanel.tsx"
LC = F + "components/LongitudinalCompare.tsx"
LR = F + "components/LongitudinalResultPanel.tsx"
V3 = F + "components/ImageViewer3D.tsx"
WK = F + "workers/edgeAI.worker.ts"            # Class C
EA = F + "hooks/useEdgeAI.ts"
ROUTE = "backend/app/api/routes/segmentation.py"
SVC = "backend/app/services/segmentation_service.py"

M = {  # name: ([(file, anchor, replacement), ...], what it re-introduces, [bound tests])
    # -- RC-157: unsaved work is never dropped without asking --
    "RC157_M1_confirm_never_asks": (
        [(UW, "  if (!hasUnsavedSegmentationWork()) return true;\n", "  return true;\n")],
        "changing image / layout / segmentation never asks, whatever is unsaved", [T["VIEWER"], T["PANELS"]]),
    "RC157_M2_strokes_are_not_unsaved_work": (
        [(UW, "  return s.hasUnsavedMaskChanges || s.isDirty || ", "  return s.isDirty || ")],
        "brush strokes not saved do not count as unsaved work (only label edits did)", [T["VIEWER"]]),
    "RC157_M3_panel_counts_labels_only": (
        [(SP, "  const hasUnsavedWork = isDirty || hasUnsavedMaskChanges;\n", "  const hasUnsavedWork = isDirty;\n")],
        "the panel's dot, Save and close count label edits only (the store's isDirty)", [T["PANELS"]]),
    "RC157_M4_view_switch_does_not_ask": (
        [(CP, "if (mode !== viewMode && !confirmDiscardUnsavedWork()) return; ", "")],
        "the 2D / 3D switch unmounts the mask being edited without asking", [T["PANELS"]]),
    "RC157_M5_layout_change_does_not_ask": (
        [(VA, "    if (layout !== multiLayout && !confirmDiscardUnsavedWork()) return;\n", "")],
        "the panel layout change unmounts the mask being edited without asking", [T["VIEWER"]]),
    "RC157_M6_image_change_does_not_ask": (
        [(VA, "      if (instanceId !== selectedInstanceId && !confirmDiscardUnsavedWork()) return;\n", "")],
        "selecting another image unmounts the mask being edited without asking", [T["VIEWER"]]),
    "RC157_M7_close_segmentation_does_not_ask": (
        [(VA, "    if (!confirmDiscardUnsavedWork()) return;\n    // Toggle off", "    // Toggle off")],
        "closing / opening a segmentation from the list drops unsaved work without asking", [T["VIEWER"]]),
    "RC157_M8_local_without_mask_stays_open": (
        [(SD, "    } else if (!segmentationMask.hasMask()) {\n", "    } else if (false) {\n")],
        "a browser-only segmentation without its mask stays open (dead brush; a save would create a record)",
        [T["DATA"]]),
    # -- RC-158: save and load integrity --
    "RC158_M1_strokes_during_save_marked_saved": (
        [(SM, "      const unsavedSince = editCountRef.current !== editsInCopy;\n",
          "      const unsavedSince = false;\n")],
        "strokes painted while a save runs are marked saved", [T["MASK"]]),
    "RC158_M2_late_load_answer_applied": (
        [(SM, "      if (seq !== loadSeqRef.current) return false;   // RC-158: a newer load, a new or a closed mask since\n",
          "")],
        "the answer of an earlier load replaces the mask opened since", [T["MASK"]]),
    "RC158_M3_second_save_runs": (
        [(SD, "    if (saveInFlightRef.current) return false;\n", "")],
        "a second click on Save while the first runs creates a second record", [T["DATA"]]),
    "RC158_M4_retry_creates_again": (
        [(SD, "          if (kept && kept.tempId === currentSegmentation.segmentation_id) {\n",
          "          if (false) {\n")],
        "a retry after a failed upload creates a new record instead of using the one created", [T["DATA"]]),
    # -- RC-159: a mask / zone map only on its own grid; a segmentation opens on its own image --
    "RC159_M1_mask_drawn_on_any_grid": (
        [(CV, "  const maskOffGrid = !!maskGrid && segmentationMask.isLoaded && (\n",
          "  const maskOffGrid = false && !!maskGrid && segmentationMask.isLoaded && (\n")],
        "the mask is drawn and painted on an image of another grid", [T["CANVAS"]]),
    "RC159_M2_slices_not_compared": (
        [(CV, "    || (knownDepth !== null && maskGrid.depth !== knownDepth));\n", "    || false);\n")],
        "a mask with another number of slices is drawn and painted on the image", [T["CANVAS"]]),
    "RC159_M3_zone_map_on_any_grid": (
        [(CV, "    w === imageWidth && h === imageHeight && (knownDepth === null || depth === knownDepth),\n",
          "    true,\n")],
        "the zone map is stretched over an image of another matrix", [T["CANVAS"]]),
    "RC159_M4_opened_over_the_shown_image": (
        [(VA, "      if (ownImage.id !== selectedInstanceId) setSelectedInstanceId(ownImage.id);\n", "")],
        "a saved segmentation opens over whatever image is shown, not its own", [T["VIEWER"]]),
    # -- RC-160: results that are not current are said so --
    "RC160_M1_table_current_with_unsaved_strokes": (
        [(LD, "  const outdatedByUnsavedEdits = !!analysis && isOpen && hasUnsavedMaskChanges;\n",
          "  const outdatedByUnsavedEdits = false;\n")],
        "the lesion table looks current while the open mask has strokes not saved", [T["LESIONS"]]),
    "RC160_M2_failed_reading_kept_on_screen": (
        [(LD, "      // RC-160: back to what is stored, and said so (with the server's reason when it gave one)\n"
              "      drawReadings();\n", "")],      # re-anchored, PRB-043
        "a CVS / PRL reading the server did not store stays shown as chosen", [T["LESIONS"]]),
    "RC160_M3_failed_reading_not_said": (
        [(LD, "      {annotationError && (\n", "      {false && annotationError && (\n")],
        "a CVS / PRL reading that was not stored is not said", [T["LESIONS"]]),
    "RC160_M4_report_with_unsaved_work": (
        [(RP, "  const unsavedSegmentationWork = useSegmentationStore(segmentationWorkUnsaved);\n",
          "  const unsavedSegmentationWork = false;\n")],
        "the report panel does not see unsaved work: no notice, the button enabled, the report requested",
        [T["REPORT"]]),
    "RC160_M5_missing_lesion_data_silent": (
        [(RP, "      if (missing.length > 0) {\n        setMissingLesionData(missing);\n        return;\n      }\n", "")],
        "a lesion reading that cannot be read is left out of the report in silence", [T["REPORT"]]),
    "RC160_M6_save_keeps_old_modified_at": (
        [(SD, "            setCurrentSegmentation({ ...cur, metadata: { ...cur.metadata, modified_at: savedAt } });\n",
          "            setCurrentSegmentation({ ...cur });\n")],
        "a save does not move the time the lesion table compares with (never outdated after a save)", [T["DATA"]]),
    # -- RC-161: longitudinal comparison --
    "RC161_M1_answer_for_old_pair_shown": (
        [(LC, "      // RC-161: the selection changed while this pair was compared — its result and overlay are not shown\n"
              "      if (selectedPairRef.current !== requested) return;\n", "")],
        "a comparison answered after another pair was chosen is shown under the new pair", [T["LONG"]]),
    "RC161_M2_overlay_not_labelled": (
        [(CV, "      {longVisible && longTp1Mask && longTp2Mask && !longRegistered && (\n", "      {false && (\n")],
        "the visit overlay of the stored masks is not labelled as not co-registered", [T["CANVAS"]]),
    "RC161_M3_confluent_not_shown": (
        [(LR, "                            {change.confluent && (\n", "                            {false && (\n")],
        "a confluent change (lesions that merged) is not named in the table", [T["LONG"]]),
    # -- RC-162: viewer fidelity --
    "RC162_M1_paint_is_always_a_disc": (
        [(SM, "applyBrush(sliceData, width, height, x, y, brushSize, value, brushShape, canOverwrite);",
          "applyBrush(sliceData, width, height, x, y, brushSize, value, 'circle', canOverwrite);")],
        "the brush paints a disc while the cursor shows a square", [T["MASK"]]),
    "RC162_M2_canvas_drops_brush_shape": (
        [(CV, "      brushShape,   // RC-162: the shape the cursor shows\n", "")],
        "the canvas does not pass the cursor's brush shape to the paint", [T["CANVAS"]]),
    "RC162_M3_wheel_mid_stroke_not_undoable": (
        [(CV, "      segmentationMask.beginStroke(sliceIndex);\n      strokeSliceRef.current = sliceIndex;\n    }\n",
          "      strokeSliceRef.current = sliceIndex;\n    }\n")],
        "a slice reached with the wheel during a stroke is painted without its undo snapshot", [T["CANVAS"]]),
    "RC162_M4_volume_instance_not_released": (
        [(V3, "      (created as Niivue | null)?.cleanup?.();\n", "")],
        "the 3D volume view never releases its niivue instance (WebGL contexts pile up)", [T["V3D"]]),
    "RC162_M5_multiplanar_instances_not_released": (
        [(V3, "      createdMp.forEach((nv) => nv.cleanup?.());   // RC-162\n", "")],
        "the multiplanar view never releases its niivue instances", [T["V3D"]]),
    "RC162_M6_worker_softmax_by_range": (
        [(WK, "  if (kind === 'logits') {\n",
          "  if (values[0] < 0 || values[0] > 1 || values[1] < 0 || values[1] > 1) {\n")],
        "Class C worker: softmax only when a value lies outside [0, 1] (logits inside it taken as probabilities)",
        [T["WORKER"]]),
    "RC162_M7_worker_undeclared_output_accepted": (
        [(WK, "  if (kind === null) {\n", "  if (kind === null && false) {\n")],
        "Class C worker: an output that does not declare its kind is still scored", [T["WORKER"]]),
    "RC162_M8_worker_result_without_request_id": (
        [(WK, "self.postMessage({ type: 'result', requestId, payload: result }",
          "self.postMessage({ type: 'result', payload: result }")],
        "Class C worker: a result does not name the request it answers", [T["WORKER"]]),
    "RC162_M9_hook_uses_stale_answers": (
        [(EA, "        if (!forLatestLoad && !forLatestClassify) return;\n", ""),
         (EA, "            if (!forLatestClassify) return;\n", "")],
        "the screening hook shows the score of an earlier slice for the slice on screen", [T["EDGE"]]),
    # -- RC-163: label and AI-confirm writes keep the mask --
    "RC163_M1_labels_reupload_the_mask": (
        [(ROUTE, "            storage = segmentation_service.persist_metadata_fields(segmentation_id, (\"labels\",))\n",
          "            storage = segmentation_service.persist(segmentation_id)\n")],
        "changing the labels uploads the mask again (the next save is refused with 409)", [T["RC163"]]),
    "RC163_M2_confirm_reuploads_the_mask": (
        [(ROUTE, "            storage = segmentation_service.persist_metadata_fields(\n"
                 "                segmentation_id, (\"ai_provenance\", \"ai_review_record\"))\n",
          "            storage = segmentation_service.persist(segmentation_id)\n")],
        "confirming the AI review uploads the mask again (the next save is refused with 409)", [T["RC163"]]),
    "RC163_M3_labels_over_a_newer_mask": (
        [(SVC, "                logger.error(\"Metadata fields not stored: the stored mask could not be checked\",\n"
               "                             extra={\"segmentation_id\": segmentation_id, \"error_type\": type(e).__name__})\n"
               "                return None\n"
               "            if stored_generation != known:\n",
          "                logger.error(\"Metadata fields not stored: the stored mask could not be checked\",\n"
          "                             extra={\"segmentation_id\": segmentation_id, \"error_type\": type(e).__name__})\n"
          "                return None\n"
          "            if False:\n")],
        "labels are written over a mask another session replaced", [T["RC163"]]),
    "RC163_M4_label_write_failure_silent": (
        [(ROUTE, "        if storage is None or storage == \"local\":\n"
                 "            segmentation_service.discard_cached(segmentation_id)   # the stored record stays what it was\n",
          "        if False:\n"
          "            segmentation_service.discard_cached(segmentation_id)   # the stored record stays what it was\n")],
        "a label change that was not stored is reported as saved", [T["RC163"]]),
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
    out = os.path.join(tmp, "prb037_negctl_vitest.json")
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
           "class_c_files_mutated": [WK],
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
