"""Negative controls for PRB-042 (RC-170: what is recorded or drawn is not lost when the same segmentation is used twice at
once, on several instances of the server or on one) and PRB-043 (RC-171: a reading of the central vein or of the rim stays
with the lesion it was made on and with the person who made it); for PRB-044 (RC-166: every text that the code names
exists in the three languages, and the lesion card names the regions in the language of the screen); for PRB-045 (RC-151:
a lesion table is given as the present one only when it was made of the present mask); and for PRB-046 (RC-147: the input
check does not read the permit of an AI run).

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
INPUT = "backend/app/core/security/validation_middleware.py"
DASH = base.F + "components/LesionDashboard.tsx"
API = base.F + "api/segmentation.ts"
DRAWING, PAIRS = base.F + "hooks/useSegmentationMask.ts", base.F + "utils/lesionPairs.ts"
VIEW, CONFLICT = base.F + "components/ImageViewer2D.tsx", base.F + "components/SegmentationConflictDialog.tsx"
SAVE = base.F + "hooks/useSegmentationData.ts"
INSTANCES = ["be:tests/unit/test_prb042_records_between_instances.py"]
AT_ONCE = ["be:tests/unit/test_prb042_two_requests_on_one_copy.py"]
LESIONS = ["be:tests/unit/test_rc171_lesion_readings.py"]
OF_THIS_MASK = ["be:tests/unit/test_rc151_prb045_table_of_this_mask.py"]
PERMIT = ["be:tests/unit/test_rc147_request_limits_validation_captcha.py"]
SCREEN = ["fe:src/components/LesionDashboard.rc171.test.tsx"]
SAVED = ["fe:src/hooks/useSegmentationData.rc171.test.tsx"]
CLASSIFYING = ["fe:src/components/LesionDashboard.prb042.test.tsx"]
PAUSED = ["fe:src/hooks/useSegmentationMask.prb042.test.tsx"]
ONE_NUMBER = ["fe:src/utils/lesionPairs.rc171.test.ts"]
REQUEST = ["fe:src/api/segmentation.rc171.test.ts"]
SPANISH, OVERLAY = base.F + "i18n/locales/es.json", base.F + "components/ViewportSafetyOverlay.tsx"
REGIONS = base.F + "utils/regionText.ts"
TEXTS = ["fe:src/i18n/usedKeys.prb044.test.ts", "fe:src/components/safetyNotices.prb044.test.tsx"]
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
        [(OPENED, "        # PRB-042 (RC-170): what is stored, also when it was recorded through another instance of the server\n"
                  "        seg_data = segmentation_service.get_current(segmentation_id)\n",
          "        seg_data = segmentation_service.get_loaded(segmentation_id)\n")],
        "a segmentation is opened with the names and records this instance loaded earlier", INSTANCES),
    "RC170_S12_draft_confirmed_on_an_older_copy": (
        [(OPENED, "    # a review confirmed through another instance is seen, not signed over.\n"
                  "    entry = segmentation_service.get_current(segmentation_id)\n",
          "    entry = segmentation_service.get_loaded(segmentation_id)\n")],
        "a review already confirmed through another instance is taken as not confirmed", INSTANCES),
    "RC170_S13_an_older_drawing_opened": (
        [(OPENED, "        # would be drawn with the names of a later one\n"
                  "        seg_data = segmentation_service.get_current(segmentation_id)\n",
          "        # would be drawn with the names of a later one\n"
          "        seg_data = segmentation_service.get_loaded(segmentation_id)\n")],
        "the drawing this instance loaded earlier is opened with the names of the stored one", INSTANCES),
    # -- two requests on one copy: what was read before a wait is not what is there after it --
    "RC170_S14_analysis_puts_back_the_earlier_entries": (
        [(RECORD, "                **(metadata.analysis_data or {}),\n                \"lesion_analysis\": result,\n",
          "                **cached,\n                \"lesion_analysis\": result,\n")],
        "a reading recorded while the lesions are measured is not shown, and the next save erases it", AT_ONCE),
    "RC170_S15_dis_puts_back_the_earlier_entries": (
        [(RECORD, "            **(metadata.analysis_data or {}),      # RC-170: what the copy holds now, as in the lesion "
                  "analysis\n", "            **cached,\n")],
        "the same, while the dissemination in space is assessed", AT_ONCE),
    "RC170_S16_classified_over_a_later_drawing": (
        [(CLASSIFY, "                    or segmentation_service.mask_sha256(seg_data[\"masks_3d\"]) != began_with):\n",
          "                    or False):\n")],
        "a drawing saved while its regions are classified is replaced by the earlier one", AT_ONCE),
    "RC170_S17_classified_on_a_copy_no_longer_in_use": (
        [(CLASSIFY, "            if (not segmentation_service.still_holds(segmentation_id, seg_data)\n",
          "            if (False\n")],
        "a classification that went to a copy no longer in use is answered as stored", AT_ONCE),
    "RC170_S18_every_copy_taken_as_the_one_in_use": (
        [(SERVICE, "        return self.segmentations_cache.get(segmentation_id) is entry\n", "        return True\n")],
        "a route that waited writes in a copy that has been replaced, and answers that it is recorded", AT_ONCE),
    "RC170_S19_two_signatures_on_one_draft": (
        [(OPENED, "        if (not segmentation_service.still_holds(segmentation_id, entry) or metadata.ai_provenance != "
                  "provenance\n", "        if (not segmentation_service.still_holds(segmentation_id, entry)\n")],
        "two people who confirm the same draft at once are both told that it is recorded; one signature is stored", AT_ONCE),
    "RC170_S20_draft_confirmed_over_a_later_drawing": (
        [(OPENED, "                or segmentation_service.mask_sha256(entry[\"masks_3d\"]) != current):\n",
          "                or False):\n")],
        "the confirmation of a draft is recorded on a drawing saved meanwhile, which nobody confirmed", AT_ONCE),
    "RC170_S21_lesions_confirmed_over_what_is_there_now": (
        [(OPENED, "                                or dis_gate.review_state(metadata, entry[\"masks_3d\"]) != state):\n",
          "                                or False):\n")],
        "of two radiologists who judge the lesions at once both are told that it is recorded, with one judgement stored; and a "
        "judgement is recorded on a drawing saved meanwhile", AT_ONCE),
    "RC170_S22_judged_through_another_instance_unseen": (
        [(OPENED, "        if problem is None and (segmentation_service.get_current(segmentation_id) is not entry\n",
          "        if problem is None and (not segmentation_service.still_holds(segmentation_id, entry)\n")],
        "a judgement recorded meanwhile through another instance of the server is signed over", AT_ONCE),
    "RC170_S23_saved_elsewhere_answered_as_a_fault": (
        [(CLASSIFY, "    except ConflictException:\n", "    except ZeroDivisionError:\n")],
        "a drawing saved meanwhile through another instance: the classification answers with a fault of the server, in English",
        AT_ONCE),
    "RC170_S24_copy_with_the_regions_of_another_drawing_kept": (
        [(CLASSIFY, "        segmentation_service.discard_cached(segmentation_id)\n"
                    "        raise HTTPException(status_code=409, detail=_SAVED_MEANWHILE)\n",
          "        raise HTTPException(status_code=409, detail=_SAVED_MEANWHILE)\n")],
        "this instance goes on with the regions of the earlier drawing, which were not stored", AT_ONCE),
    # -- the lesion table is the one of the present mask --
    "RC151_M10_criteria_give_their_time_to_the_table": (
        [(RECORD, "            \"dis_assessment\": result,\n        }\n",
          "            \"dis_assessment\": result, \"analysis_mask_modified_at\": metadata.modified_at.isoformat(),\n        }\n"),
         (RECORD, "        segmentation_service.persist_analysis(segmentation_id, (\"dis_assessment\",))\n",
          "        segmentation_service.persist_analysis(segmentation_id, (\"dis_assessment\", \"analysis_mask_modified_at\"))\n")],
        "after a corrected region is confirmed, the table from before it loses the mark \"Outdated\" (the defect of PRB-045)",
        OF_THIS_MASK),
    "RC151_M11_table_given_by_its_time_only": (
        [(RECORD, "                and cached.get(\"analysis_mask_sha256\") == state[\"current_mask_sha256\"]):\n",
          "                ):\n")],
        "a table that does not say which mask it was made of is given as the one of the present mask", OF_THIS_MASK),
    "RC151_M12_result_of_other_labels_served": (
        [(RECORD, "            and (cached[\"dis_assessment\"].get(\"segmentation_review\") or {}).get(\"current_labels_sha256\")\n"
                  "            == state[\"current_labels_sha256\"]):\n", "            ):\n")],
        "the result of the criteria computed with other labels is served as the one of these", OF_THIS_MASK),
    "RC147_M4_run_permit_checked_as_text": (
        [(INPUT, '    "run_token",      # PRB-046: the signed permit of one AI run (clinical_tools.py); base64url, like a passkey\n', "")],
        "one permit of an AI run in a hundred is recorded as an attack, or refused in strict mode", PERMIT),
    "RC151_M13_classified_table_without_its_mask": (
        [(CLASSIFY, "                    \"analysis_mask_sha256\": segmentation_service.mask_sha256(classified_mask),      "
                    "# PRB-045 (RC-151)\n", "")],
        "the table made with a classification does not say which mask it is of, and is made again each time", OF_THIS_MASK),
    # -- the page while the server classifies --
    "RC170_U1_drawing_not_paused": (
        [(DASH, "    st.setDrawingPaused(segmentationId, true);\n", "")],
        "what is drawn while the regions are classified is replaced with the rest, and the mask is shown as saved",
        CLASSIFYING),
    "RC170_U2_pause_never_ends": (
        [(DASH, "    } finally {\n      useSegmentationStore.getState().setDrawingPaused(segmentationId, false);\n",
          "    } finally {\n")],
        "after a classification that failed nothing can be drawn any more", CLASSIFYING),
    "RC170_U3_another_segmentation_reloaded": (
        [(DASH, "        const reloaded = stillOpen ? await reloadMaskCallback?.() : undefined;\n",
          "        const reloaded = await reloadMaskCallback?.();\n")],
        "a segmentation opened while another one is classified loses the strokes not saved yet", CLASSIFYING),
    "RC170_U4_stroke_while_paused": (
        [(DRAWING, "    if (drawingPaused(segmentationIdRef.current)) return;\n", "")],
        "a stroke is painted on a mask that is about to be replaced", PAUSED),
    "RC170_U5_undo_and_redo_while_paused": (
        [(DRAWING, "undoStackRef.current.length === 0 || drawingPaused(segmentationIdRef.current)) return false;\n",
          "undoStackRef.current.length === 0) return false;\n"),
         (DRAWING, "redoStackRef.current.length === 0 || drawingPaused(segmentationIdRef.current)) return false;\n",
          "redoStackRef.current.length === 0) return false;\n")],
        "an undo or a redo changes a mask that is about to be replaced", PAUSED),
    "RC170_U6_pause_not_said": (
        [(VIEW, "              <DrawingPausedNotice />\n", "")],
        "the brush does nothing and the view does not say why", PAUSED),
    "RC170_U7_second_classification_meanwhile": (
        [(DASH, "    if (st.drawingPausedOn.includes(segmentationId)) return;      // RC-170: one at a time\n", ""),
         (DASH, "  const classifying = isClassifying || classifiedNow;\n", "  const classifying = isClassifying;\n")],
        "from a panel closed and opened again a second classification starts, and the pause ends with the first", CLASSIFYING),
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
    "RC171_S6_reading_one_lesion_ends_the_others": (
        [(READINGS, "    if put_aside:\n", "    if True:\n")],
        "reading one lesion again silences the notice of the other lesions that changed", LESIONS),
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
    "RC171_S13_put_aside_without_trace": (
        [(READINGS, '        history = [{**reading, "ended_at": now, "ended_by": reader, "reason": "put_aside"} for reading in '
                    'waiting]\n', "")],
        "the readings that a person puts aside disappear, with no record of who did it", LESIONS),
    "RC171_S14_waiting_not_answered": (
        [(RECORD, '            "readings_waiting": len(waiting),\n', '            "readings_waiting": 0,\n')],
        "after a reading is stored the page is told that none waits", LESIONS),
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
        [(API, "      { annotations, lesion_footprint_sha256: lesionFootprintSha256 ?? null, ...(putWaitingAside ? "
               "{ put_aside_waiting: true } : {}) },\n", "      { annotations },\n")],
        "the request leaves out which lesions the table numbers (the server would refuse every reading)", REQUEST),
    "RC171_U9_two_numbers_for_a_lesion": (
        [(DASH, "                      const place = { n: row?.id ?? '\\u2014',", "                      const place = { n: cl.lesion_id,")],
        "the table with the drop-downs numbers the lesions otherwise than the lesion table above it", SCREEN),
    "RC171_U10_not_read_again_after_a_save": (
        [(SAVE, "        if (!serverSeg) void takeWhatIsStored(savedId);\n", "")],
        "the reading of a lesion changed by a save is still shown and counted", SAVED),
    "RC171_U11_earlier_answer_shown_over_a_new_reading": (
        [(SAVE, "      if (cur.metadata?.analysis_data !== before) continue;\n", "")],
        "a reading stored while they were being read again disappears from the screen", SAVED),
    "RC171_U12_outdated_mark_removed_by_a_reading": (
        [(DASH, "          ...(patch.lesion_analysis ? { analysis_mask_modified_at: analysedMaskTime } : {}),\n",
          "          analysis_mask_modified_at: cur.metadata.modified_at,\n")],
        "storing a reading says that a lesion table made before the last save is up to date", CLASSIFYING),
    "RC171_U13_chosen_on_a_table_about_to_go": (
        [(DASH, "                            disabled={classifying}\n                            aria-label={readingOf('CVS')}\n",
          "                            aria-label={readingOf('CVS')}\n")],
        "a reading can be chosen while the regions are classified, on numbers that are about to change", SCREEN),
    "RC171_U14_waiting_silenced_by_a_reading": (
        [(DASH, "readings_waiting: result.readings_waiting ?? 0 };\n", "readings_waiting: 0 };\n")],
        "after one lesion is read the page no longer says that others wait", SCREEN),
    "RC171_U15_number_guessed": (
        [(PAIRS, "    const same = key && times.get(key) === 1 ? rows.get(key) : undefined;\n    if (same?.length === 1) found",
          "    const same = key ? rows.get(key) : undefined;\n    if (same?.length) found")],
        "a lesion that could be two is given the number of one of them", ONE_NUMBER),
    # -- what the page takes from the server it takes whole --
    "RC171_U16_readings_put_on_the_table_on_screen": (
        [(SAVE, "      setCurrentSegmentation(stored);\n      void queryClient",
          "      const cur = useSegmentationStore.getState().currentSegmentation!;\n"
          "      setCurrentSegmentation({ ...cur, metadata: { ...cur.metadata, analysis_data: { ...cur.metadata.analysis_data,\n"
          "        lesion_annotations: stored.metadata.analysis_data?.lesion_annotations } } });\n      void queryClient")],
        "after \"Discard and load\" the readings of the other version are put, by number, on the lesions of the table on screen",
        SAVED),
    "RC171_U17_other_version_with_the_earlier_labels": (
        [(SAVE, "      lastSyncedIdRef.current = null;      // its labels, its author and its origin are taken too\n", "")],
        "the other version is drawn with the names and colours of the one that was discarded", SAVED),
    "RC171_U18_discarded_before_the_other_is_read": (
        [(SAVE, "      const stored = await segmentationAPI.getSegmentation(id);\n"
                "      const loaded = await segmentationMask.discardAndReload();\n",
          "      const loaded = await segmentationMask.discardAndReload();\n"
          "      const stored = await segmentationAPI.getSegmentation(id);\n")],
        "the edits are lost although what is stored about the other version could not be read", SAVED),
    "RC171_U19_question_without_answer": (
        [(SAVE, "    setIsReadingOther(true);\n", "")],
        "after an attempt that failed, the buttons of the question about the two versions do nothing", SAVED),
    "RC171_U20_replaced_and_not_read_again": (
        [(SAVE, "    await takeWhatIsStored(seg.segmentation_id, true);\n", "")],
        "after \"Replace the newer version with mine\" the readings, the table and the labels on screen are the earlier ones", SAVED),
    "RC171_U21_unread_readings_shown": (
        [(SAVE, "      } else if (before) {\n", "      } else if (Date.now() < 0) {\n")],
        "when the readings cannot be read again after a save, the earlier ones go on being shown as valid", SAVED),
    "RC171_U22_table_left_on_screen": (
        [(DASH, "    setAnalysis(cached.lesion_analysis ?? null);\n",
          "    if (cached.lesion_analysis) setAnalysis(cached.lesion_analysis);\n"),
         (DASH, "    setClassification(cached.classification ?? null);\n",
          "    if (cached.classification) setClassification(cached.classification);\n")],
        "a table that the stored version does not have stays on screen beside the rest", SCREEN),
    # -- a notice is read in the language of the screen --
    "RC166_U9_notice_without_its_spanish_text": (
        [(SPANISH, '    "orientationUnknown": "ORIENTACIÓN DESCONOCIDA: no se puede verificar izquierda/derecha",\n', "")],
        "the notice of an unknown orientation is shown in English on a Spanish screen", TEXTS),
    "RC166_U10_code_names_a_text_that_does_not_exist": (
        [(OVERLAY, "t('viewer.orientationNonCanonical',", "t('viewer.orientationNotStandard',")],
        "a text is added to the code without its three translations", TEXTS),
    "RC166_U11_regions_in_english": (
        [(REGIONS, "  return name.split(' + ').map((part) => (KEY[part] ? t(KEY[part], part) : part)).join(' + ');\n",
          "  return KEY[name] ? name : name;\n")],
        "the lesion card names the regions in English inside a Spanish or German sentence", TEXTS),
    "RC166_U12_translation_loses_a_value": (
        [(SPANISH, 'que no cuentan para la DIS: {{count}}",', 'que no cuentan para la DIS",')],
        "a translation leaves out a number that the English text gives", TEXTS),
    "RC166_U13_two_versions_notice_in_english": (
        [(CONFLICT, "{t('saveConflict.discardWarning', ", "{String(")],
        "that discarding one's own drawing cannot be undone is said in English only", TEXTS),
}

if __name__ == "__main__":
    base.OUT, base.M = OUT, M
    code = base.main()
    record = json.load(open(OUT, encoding="utf-8"))
    record["class_c_files_mutated"] = []
    json.dump(record, open(OUT, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    sys.exit(code)
