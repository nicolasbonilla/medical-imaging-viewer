"""Negative controls for PRB-042 (RC-170: what is recorded through one instance of the server is not lost when another
one uses or saves the segmentation) and PRB-043 (RC-171: a reading of the central vein or of the rim stays with the lesion
it was made on and with the person who made it).

Each mutation re-introduces ONE defect the control removes and runs the test file of the control it belongs to. The
machinery (clean tree required, one anchor each, byte-exact restore on exit and on signals, baseline first) is that of
prb038_negative_controls.py. No Class C file is mutated.

Run from the repository root (ONE heavy run at a time on the owner's computer):
    python scripts/safety/prb042_negative_controls.py                 # every mutation
    python scripts/safety/prb042_negative_controls.py --only RC171_U  # only the ones of the page
Output: docs/iec62304/records/risk_verification/PRB-042_negative_controls_2026-12-27.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prb038_negative_controls as base   # noqa: E402  (also changes to the repository root)

SERVICE = "backend/app/services/segmentation_service.py"
READINGS = "backend/app/services/lesion_readings.py"
OPENED = "backend/app/api/routes/segmentation.py"
RECORD = "backend/app/api/routes/segmentation_analysis.py"
CLASSIFY = "backend/app/api/routes/segmentation_regions.py"
ASSISTANT = "backend/app/mcp/ms_clinical_server.py"
DASH = base.F + "components/LesionDashboard.tsx"
API = base.F + "api/segmentation.ts"
INSTANCES = ["be:tests/unit/test_prb042_records_between_instances.py"]
LESIONS = ["be:tests/unit/test_rc171_lesion_readings.py"]
SCREEN = ["fe:src/components/LesionDashboard.rc171.test.tsx"]
REQUEST = ["fe:src/api/segmentation.rc171.test.ts"]
OUT = "docs/iec62304/records/risk_verification/PRB-042_negative_controls_2026-12-27.json"

M = {  # name: ([(file, anchor, replacement)], what it re-introduces, [bound tests]) - read by test_negative_controls_validity.py
    # -- several instances of the server: what is stored is what counts --
    "RC170_S1_stored_records_not_read": (
        [(SERVICE, "                    self._take_stored_records(segmentation_id, entry)\n", "                    pass\n")],
        "an instance that had the segmentation in memory works on the records it loaded with it", INSTANCES),
    "RC170_S2_other_fields_not_taken": (
        [(SERVICE, "                        and here[name] == read.get(name):\n", "                        and False:\n")],
        "a save through an older copy writes back the earlier label names and the earlier review of the draft", INSTANCES),
    "RC170_S3_readings_and_decisions_not_taken": (
        [(SERVICE, "            metadata.analysis_data = merged or theirs.analysis_data\n", "")],
        "a save through an older copy drops the readings and the decisions recorded meanwhile (the defect of PRB-042)",
        INSTANCES),
    "RC170_S4_changes_of_this_copy_undone": (
        [(SERVICE, "            changed = {key for key in {*ours, *before} if ours.get(key, absent) != "
                   "before.get(key, absent)}\n", "            changed = set()\n")],
        "what this instance has just computed is replaced by the stored value before it is saved", INSTANCES),
    "RC170_S5_document_written_without_condition": (
        [(SERVICE, "                    doc_ref.update(document, option=self.db.write_option(last_update_time=read_at))\n",
          "                    doc_ref.update(document)\n")],
        "a record made between the read and the write of a save is written over", INSTANCES),
    "RC170_S6_never_written_and_said_stored": (
        [(SERVICE, "                if attempt == self.DOCUMENT_ATTEMPTS:\n                    raise\n",
          "                pass\n")],
        "a save whose document could not be written is answered as stored", INSTANCES),
    "RC170_S7_record_of_another_session_replaced": (
        [(SERVICE, "                if any(at(stored, path) != at(read or {}, path) for path in records):\n",
          "                if False:\n")],
        "a reading, or the review of a draft, recorded meanwhile by another session is replaced without a word", INSTANCES),
    "RC170_S8_field_written_without_condition": (
        [(SERVICE, "                    doc_ref.update(fields, option=self.db.write_option(last_update_time=read_at))\n",
          "                    doc_ref.update(fields)\n")],
        "the same, when the other record arrives between the comparison and the write", INSTANCES),
    "RC170_S9_conflict_answered_as_stored": (
        [(SERVICE, "        if not stored:        # RC-170: the same field was recorded through another instance a moment "
                   "ago\n", "        if False:\n")],
        "a review of a draft that was not stored is answered as stored", INSTANCES),
    "RC170_S10_list_gives_the_older_copy": (
        [(SERVICE, "                metadata = self._from_document(data)\n",
          "                metadata = (self.segmentations_cache[seg_id][\"metadata\"] if seg_id in self.segmentations_cache\n"
          "                            else self._from_document(data))\n")],
        "the list of segmentations gives the names and records this instance loaded earlier", INSTANCES),
    "RC170_S11_opened_from_the_older_copy": (
        [(OPENED, "        seg_data = segmentation_service.get_current(segmentation_id)\n        if seg_data is None:\n",
          "        seg_data = segmentation_service.get_loaded(segmentation_id)\n        if seg_data is None:\n")],
        "a segmentation is opened with the names and records this instance loaded earlier", INSTANCES),
    "RC170_S12_draft_confirmed_on_an_older_copy": (
        [(OPENED, "    # a review confirmed through another instance is seen, not signed over.\n"
                  "    entry = segmentation_service.get_current(segmentation_id)\n",
          "    entry = segmentation_service.get_loaded(segmentation_id)\n")],
        "a review already confirmed through another instance is taken as not confirmed", INSTANCES),
    # -- a reading belongs to a lesion and to a reader --
    "RC171_S1_reading_kept_by_its_number": (
        [(READINGS, '        number = number_of.get(reading.get("lesion_sha256"))\n',
          '        number = reading.get("lesion_id") if reading.get("lesion_id") in number_of.values() else None\n')],
        "after a lesion is drawn or erased, a reading is shown on the lesion that has its number now (the defect of "
        "PRB-043)", LESIONS),
    "RC171_S2_reading_for_another_table_stored": (
        [(RECORD, '        if shown != dis_gate.footprint_sha256(seg_data["masks_3d"]):\n', "        if False:\n")],
        "a reading entered on a table of other lesions is stored on whatever lesion has that number", LESIONS),
    "RC171_S3_number_without_lesion": (
        [(RECORD, '        if any(not 1 <= ann["lesion_id"] <= len(present) for ann in annotations):\n', "        if False:\n")],
        "a number that is no lesion is not refused as such", LESIONS),
    "RC171_S4_everything_signed_again": (
        [(READINGS, "        changed = {name: new[name] for name in READ if name in new and new[name] != before.get(name)}\n",
          "        changed = {name: new[name] for name in READ if name in new}\n")],
        "a reading that nobody changed is signed by whoever changed another one", LESIONS),
    "RC171_S5_replaced_without_trace": (
        [(READINGS, '            history.append({**before, "ended_at": now, "ended_by": reader, "reason": "read_again"})\n',
          "            pass\n")],
        "the reading that a new one replaces disappears", LESIONS),
    "RC171_S6_lesion_changed_without_trace": (
        [(READINGS, '    history = [{**reading, "ended_at": now, "reason": "lesion_not_in_the_drawing"} for reading in others]\n',
          "    history = []\n")],
        "the reading of a lesion that was changed or erased disappears", LESIONS),
    "RC171_S7_shown_on_an_older_table": (
        [(READINGS, "    if masks_3d is not None and classified and classified == footprint_sha256(masks_3d):\n",
          "    if masks_3d is not None:\n")],
        "readings are numbered for the present lesions while the table on screen still numbers the earlier ones", LESIONS),
    "RC171_S8_opened_with_the_stored_numbers": (
        [(OPENED, '            lesion_readings.metadata_for_this_mask(metadata, seg_data["masks_3d"])), current_user)\n',
          "            metadata), current_user)\n")],
        "a segmentation is opened with the readings on their earlier numbers, and with their history", LESIONS),
    "RC171_S9_classified_without_the_readings": (
        [(CLASSIFY, "            response_data = {**response_data, **lesion_readings.for_this_mask(metadata.analysis_data, "
                    "classified_mask)}\n", "            pass\n")],
        "after a classification the page is not told which number each reading has now", LESIONS),
    "RC171_S10_counts_what_is_not_shown": (
        [(READINGS, '            "cvs_summary": summarize_cvs(here) if here else None,\n',
          '            "cvs_summary": data.get("cvs_summary"),\n')],
        "a reading that is not shown on any lesion still counts in the summary", LESIONS),
    "RC171_S11_numbered_otherwise": (
        [(READINGS, "    voxels = sorted((where[a:b] for a, b in zip(starts, np.r_[starts[1:], ids.size])), key=lambda v: "
                    "int(v[0]))\n",
          "    voxels = sorted((where[a:b] for a, b in zip(starts, np.r_[starts[1:], ids.size])), key=lambda v: -v.size)\n")],
        "the lesions are not numbered as the table on screen numbers them", LESIONS),
    "RC171_S12_assistant_not_told": (
        [(ASSISTANT, '           if analysis_data.get("readings_waiting") else {}),\n', "           if False else {}),\n")],
        "the assistant says that no reading is recorded when there are some that are not counted", LESIONS),
    # -- the page --
    "RC171_U1_every_reading_sent": (
        [(DASH, "    const chosen = Object.values(chosenAnnotationsRef.current);\n",
          "    const chosen = Object.values({ ...storedAnnotationsRef.current, ...chosenAnnotationsRef.current });\n")],
        "every reading on screen is sent at each change, with values read earlier", SCREEN),
    "RC171_U2_table_not_named": (
        [(DASH, "    chosenOnLesionsRef.current = classification?.classified_lesion_footprint_sha256;\n", "")],
        "the page does not say which lesions its table numbers", SCREEN),
    "RC171_U3_earlier_numbers_after_a_classification": (
        [(DASH, "      showStoredReadings(result);       // RC-171: the numbers of the lesions may have moved\n", ""),
         (DASH, "        lesion_annotations: result.lesion_annotations,\n        cvs_summary: result.cvs_summary,\n"
                "        prl_summary: result.prl_summary,\n        readings_waiting: result.readings_waiting,\n", "")],
        "after a classification the readings stay on the numbers they had (the defect of PRB-043, on screen)", SCREEN),
    "RC171_U4_chosen_before_a_classification_sent_after": (
        [(DASH, "      await storeChosenReadings();      // RC-171: chosen a moment ago, on the lesions of the table on "
                "screen\n", "")],
        "a reading chosen right before a classification is sent for the lesions of the earlier table", SCREEN),
    "RC171_U5_waiting_not_said": (
        [(DASH, "      {readingsWaiting > 0 && (\n", "      {Date.now() < 0 && (\n")],
        "stored readings that are not shown are not mentioned", SCREEN),
    "RC171_U6_refused_without_the_reason": (
        [(DASH, "      setAnnotationError(err?.response?.status === 409\n", "      setAnnotationError(Date.now() < 0\n")],
        "the reader is not told that the lesions changed, nor what to do", SCREEN),
    "RC171_U7_chosen_meanwhile_lost": (
        [(DASH, "    chosenAnnotationsRef.current = {};      // what is chosen while this is being stored goes with the next "
                "one\n", ""),
         (DASH, "      showStoredReadings(stored);\n      patchAnalysisData(stored);\n",
          "      chosenAnnotationsRef.current = {};\n      showStoredReadings(stored);\n      patchAnalysisData(stored);\n")],
        "a reading chosen while another one is being stored disappears without a word", SCREEN),
    "RC171_U8_request_without_the_table": (
        [(API, "      { annotations, lesion_footprint_sha256: lesionFootprintSha256 ?? null },\n", "      { annotations },\n")],
        "the request leaves out which lesions the table numbers (the server would refuse every reading)", REQUEST),
}

if __name__ == "__main__":
    base.OUT, base.M = OUT, M
    code = base.main()
    record = json.load(open(OUT, encoding="utf-8"))
    record["class_c_files_mutated"] = []
    json.dump(record, open(OUT, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    sys.exit(code)
