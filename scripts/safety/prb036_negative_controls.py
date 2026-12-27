"""Negative controls for PRB-036 (clinical-chain review of 2026-12-15): RC-150 .. RC-156.

Each mutation re-introduces ONE defect the fix removed (or removes one sub-control it added) in the real source, one at
a time, and runs only the test file of the control it belongs to. The script:
  - refuses to start if any file it mutates has uncommitted changes (it restores bytes from a snapshot);
  - asserts every anchor occurs exactly once in the LF text, writes the mutation with the file's own line endings,
    restores the exact original bytes after each mutation, on exit and on SIGTERM/SIGBREAK/SIGHUP;
  - runs the backend tests offline per PRB-002 (a credentials file and a gcloud configuration folder that do not
    exist, an offline project id, no model-provider key); nothing reaches a cloud service;
  - checks the baseline passes first and records the failing test names per mutation.

Run from the repository root:
    python scripts/safety/prb036_negative_controls.py              # every mutation
    python scripts/safety/prb036_negative_controls.py --only RC153 # only the mutations whose name starts with RC153
Output: docs/iec62304/records/risk_verification/PRB-036_negative_controls_2026-12-15.json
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
OUT = "docs/iec62304/records/risk_verification/PRB-036_negative_controls_2026-12-15.json"

T = {
    "RC150": "tests/unit/test_rc150_dicom_seg_export.py",
    "RC151": "tests/unit/test_rc151_analysis_keeps_the_mask.py",
    "RC152": "tests/unit/test_rc152_volumetry_spacing_from_source.py",
    "RC153": "tests/unit/test_rc153_longitudinal_overlap_matching.py",
    "RC154": "tests/unit/test_rc154_comparison_needs_one_grid.py",
    "RC155": "tests/unit/test_rc155_no_silent_results.py",
    "RC156": "tests/unit/test_rc156_document_uploads_and_mrn.py",
}

DICOM = "backend/app/utils/dicom_utils.py"                       # Class C
AISVC = "backend/app/services/ai_segmentation_service.py"        # Class C
ANR = "backend/app/api/routes/segmentation_analysis.py"
REG = "backend/app/api/routes/segmentation_regions.py"
AIR = "backend/app/api/routes/ai_segmentation.py"
SEG = "backend/app/services/segmentation_service.py"
LTS = "backend/app/services/longitudinal_tracking_service.py"
DOC = "backend/app/services/document_service_firestore.py"
PAT = "backend/app/services/patient_service_firestore.py"

M = {  # name: ([(file, anchor, replacement), ...], what it re-introduces, bound test file)
    # -- RC-150: DICOM-SEG colour and geometry --
    "RC150_M1_colour_formula_as_found": (
        [(DICOM, "            seg_item.RecommendedDisplayCIELabValue = dicom_cielab_from_hex(label.get('color', '#FF0000'))\n",
          "            _c = label.get('color', '#FF0000')\n"
          "            seg_item.RecommendedDisplayCIELabValue = [int(int(_c[1:3], 16) * 100 / 255), int(_c[1:3], 16) - 128,\n"
          "                                                      int(_c[5:7], 16) - 128]\n")],
        "the colour written as [L, r - 128, b - 128]: not CIELab, negative for red, the file cannot be written", T["RC150"]),
    "RC150_M2_placeholder_geometry_allowed": (
        [(DICOM, "    if not allow_placeholder_geometry:\n        raise DicomSegGeometryUnavailableError(",
          "    if False:\n        raise DicomSegGeometryUnavailableError(")],
        "a DICOM-SEG is built with identity orientation, 1 mm pixels and new UIDs", T["RC150"]),
    "RC150_M3_route_answers_as_exported": (
        [(ANR, "    raise HTTPException(status_code=501, detail=DICOM_SEG_UNAVAILABLE_MESSAGE)\n",
          "    return {\"status\": \"exported\"}\n")],
        "the export route answers as if a file were exported", T["RC150"]),
    # -- RC-151: analysis never rewrites the mask; the stored version; durable saves --
    "RC151_M1_lesion_analysis_reuploads_the_mask": (
        [(ANR, "            segmentation_service.persist_analysis(\n"
               "                segmentation_id, (\"lesion_analysis\", \"analysis_mask_modified_at\", \"analysis_mask_sha256\"))\n",
          "            segmentation_service.persist(segmentation_id)\n")],
        "opening the lesion analysis uploads the mask again (the next save is refused with 409)", T["RC151"]),
    "RC151_M2_analysis_of_an_older_mask_stored": (
        [(SEG, "            if stored != known:\n                logger.warning(\"Analysis not stored: the stored mask changed since it was loaded here\",",
          "            if False:\n                logger.warning(\"Analysis not stored: the stored mask changed since it was loaded here\",")],
        "an analysis of an older mask is stored over the record of the newer one", T["RC151"]),
    "RC151_M3_copy_never_refreshed": (
        [(SEG, "            if stored != known:\n                logger.info(\"This instance's copy of the segmentation is out of date; reloading the stored version\",",
          "            if False:\n                logger.info(\"This instance's copy of the segmentation is out of date; reloading the stored version\",")],
        "each instance analyses its own old copy after another instance saved", T["RC151"]),
    "RC151_M4_local_backup_named_after_the_image": (
        [(SEG, "        new_filename = f\"{segmentation_id}_seg.nii.gz\"\n",
          "        new_filename = f\"{str(metadata.file_id).rsplit('/', 1)[-1].split('.')[0]}_seg.nii.gz\"\n")],
        "the local backup is written under a name the loader never reads", T["RC151"]),
    "RC151_M5_old_zone_maps_deleted_without_a_durable_new_one": (
        [(REG, "        for existing in (segmentation_service.list_segmentations(file_id=file_id) if zone_durable else []):\n",
          "        for existing in segmentation_service.list_segmentations(file_id=file_id):\n")],
        "the stored zone maps are deleted although the new one is only in local memory", T["RC151"]),
    "RC151_M6_classification_record_for_an_unstored_mask": (
        [(REG, "        if classified_mask is not None and mask_storage == \"gcs\":\n",
          "        if classified_mask is not None:\n")],
        "classify-regions stores a region record for a mask that was not stored durably", T["RC151"]),
    # -- RC-152: volumetry spacing from the source image only --
    "RC152_M1_client_spacing_used": (
        [(AIR, "        voxel_spacing = tuple(float(v) for v in voxel_spacing)\n",
          "        voxel_spacing = tuple(float(v) for v in (request.voxel_spacing or voxel_spacing))\n")],
        "the client's voxel spacing ([1, 1, 1] from the viewer) is used", T["RC152"]),
    "RC152_M2_assumed_1_mm_when_unreadable": (
        [(AIR, "        voxel_spacing = await _voxel_spacing_from_source_image(\n"
               "            getattr(seg_data[\"metadata\"], \"file_id\", None), storage_service, context=f\"segmentation {seg_id}\")\n",
          "        try:\n"
          "            voxel_spacing = await _voxel_spacing_from_source_image(\n"
          "                getattr(seg_data[\"metadata\"], \"file_id\", None), storage_service, context=f\"segmentation {seg_id}\")\n"
          "        except VoxelSpacingUnavailableError:\n"
          "            voxel_spacing = (1.0, 1.0, 1.0)\n")],
        "an unreadable source image is measured at an assumed 1 mm", T["RC152"]),
    # -- RC-153: longitudinal matching by overlap --
    "RC153_M1_iou_rule": (
        [(LTS, "        if smaller and c >= min_overlap_fraction * smaller:\n",
          "        if c / (comps_a[i][\"voxel_count\"] + comps_b[j][\"voxel_count\"] - c) >= 0.3:\n")],
        "lesions matched by IoU >= 0.3: a lesion grown x4 in place is one new plus one resolved", T["RC153"]),
    "RC153_M2_confluence_not_flagged": (
        [(LTS, "            \"confluent\": len(group_a) > 1,\n", "            \"confluent\": False,\n")],
        "merged lesions are not flagged confluent", T["RC153"]),
    # -- RC-154: masks on different grids --
    "RC154_M1_zero_figures_for_an_uncompared_pair": (
        [(ANR, "                        \"dice\": None,\n", "                        \"dice\": 0.0,\n")],
        "a pair on different grids shows Dice 0.000", T["RC154"]),
    "RC154_M2_no_refusal_when_nothing_is_comparable": (
        [(ANR, "        if comparisons and not any(c.get(\"comparable\") for c in comparisons):\n", "        if False:\n")],
        "a request where no pair can be compared answers 200", T["RC154"]),
    # -- RC-155: no silent results --
    "RC155_M1_anomaly_detection_empty_result": (
        [(AISVC, "        raise AnomalyDetectionUnavailableError(\n"
                 "            \"Brain anomaly detection is not available: no detection model is installed, and no image was analysed.\")\n",
          "        return AnomalyDetectionResult(anomalies=[], overall_confidence=0.0, processing_time_ms=0)\n")],
        "anomaly detection answers an empty list (nothing found) without analysing", T["RC155"]),
    "RC155_M2_lst_ai_grid_not_checked": (
        [(REG, "                if np.shape(cand_mask) != np.shape(lesion_mask):\n                    lst_ai_unavailable_reason = (",
          "                if False:\n                    lst_ai_unavailable_reason = (")],
        "an LST-AI zone map on another grid is used", T["RC155"]),
    "RC155_M3_uncovered_lesion_not_flagged": (
        [(REG, "                        lesion[\"zone_coverage\"] = \"none\"     # \"no zone coverage\": no LST-AI zone under the lesion\n",
          "                        pass\n")],
        "a lesion outside every LST-AI zone is put in Deep White Matter without saying so", T["RC155"]),
    "RC155_M4_lst_ai_overrides_the_parcellation": (
        [(REG, "        if result is None and method in (\"auto\", \"lst-ai\"):\n", "        if method in (\"auto\", \"lst-ai\"):\n")],
        "LST-AI zones take precedence over the image's own parcellation", T["RC155"]),
    # -- RC-156: document uploads and the record number --
    "RC156_M1_no_size_limit": (
        [(DOC, "        \"\"\"Initialize a new document upload.\"\"\"\n        check_document_upload_size(request.file_size_bytes)      # RC-156\n",
          "        \"\"\"Initialize a new document upload.\"\"\"\n")],
        "a document of any size gets an upload URL", T["RC156"]),
    "RC156_M2_size_not_read_back": (
        [(DOC, "    if size is None or int(size) != int(declared_size) or int(size) > max_document_upload_bytes():\n",
          "    if size is None:\n")],
        "a stored file of another size than declared becomes the patient's document", T["RC156"]),
    "RC156_M3_checksum_not_read_back": (
        [(DOC, "    if (digest or \"\").lower() != (declared_sha256 or \"\").lower():\n", "    if False:\n")],
        "a stored file other than the declared one becomes the patient's document", T["RC156"]),
    "RC156_M4_mrn_echoed": (
        [(PAT, "                message=\"A patient with this record number already exists\",\n",
          "                message=f\"Patient with MRN {data.mrn} already exists\",\n")],
        "the duplicate-MRN error repeats the record number", T["RC156"]),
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
