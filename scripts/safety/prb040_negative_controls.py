"""Negative controls for PRB-040 (RC-169: DIS counts only the lesions a radiologist judged typical, one by one).

Each mutation re-introduces ONE defect the control removes, in the server (the judgement, the mask the rule reads, the
stored result, the report, the assistant) or in the viewer (the ticks, the button, the request, the result card), and
runs the test file of the control it belongs to. Two more belong to changes made with it: what the history of
confirmations keeps, and PRB-041 (RC-151: the region classification can be stored, and it is said when it is not).
S18-S22 and U14-U20 are the five defects the independent review of this change found: what is stored is what counts, on
every instance of the server and on screen.
The machinery (clean tree required, one anchor each, byte-exact restore
on exit and on signals, baseline first) is that of prb038_negative_controls.py. No Class C file is mutated.

Run from the repository root (ONE heavy run at a time on the owner's computer):
    python scripts/safety/prb040_negative_controls.py                 # every mutation
    python scripts/safety/prb040_negative_controls.py --only RC169_S  # only the server ones
Output: docs/iec62304/records/risk_verification/PRB-040_negative_controls_2026-12-26.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prb038_negative_controls as base   # noqa: E402  (also changes to the repository root)

GATE = "backend/app/services/dis_review_gate.py"
CONFIRM = "backend/app/api/routes/segmentation.py"
DIS_ROUTE = "backend/app/api/routes/segmentation_analysis.py"
SERVICE = "backend/app/services/segmentation_service.py"
CLASSIFY = "backend/app/api/routes/segmentation_regions.py"
DASH = base.F + "components/LesionDashboard.tsx"
API = base.F + "api/segmentation.ts"
SERVER = ["be:tests/unit/test_rc169_typical_lesions.py"]
STORED = ["be:tests/unit/test_prb041_classification_stored.py"]
NOT_STORED = ["fe:src/components/LesionDashboard.prb041.test.tsx"]
SCREEN = ["fe:src/components/LesionDashboard.rc169.test.tsx"]
REQUEST = ["fe:src/utils/drawnLabels.digest.test.ts"]
OUT = "docs/iec62304/records/risk_verification/PRB-040_negative_controls_2026-12-26.json"

M = {  # name: ([(file, anchor, replacement)], what it re-introduces, [bound tests]) - read by test_negative_controls_validity.py
    # -- the judgement --
    "RC169_S1_confirmation_without_judgement_counts_all": (
        [(GATE, '    typical = getattr(record, "typical_lesions", None)\n'
                "    if not isinstance(typical, (list, tuple)):\n"
                "        return None\n",
          '    typical = getattr(record, "typical_lesions", None)\n'
          "    if not isinstance(typical, (list, tuple)):\n"
          '        return {"typical_lesions": regions["dis_lesions"], "regions_without_typical_lesion": []}\n')],
        "a confirmation that says nothing about the lesions makes DIS evaluable, with every lesion counted (the defect "
        "of PRB-040)", SERVER),
    "RC169_S2_region_not_judged_accepted": (
        [(GATE, "        elif n and region not in declared and region not in with_typical:\n", "        elif False:\n")],
        "a region with lesions that can count, neither marked nor declared, is accepted in silence", SERVER),
    "RC169_S3_marked_and_declared_accepted": (
        [(GATE, "    if both:\n", "    if False:\n")],
        "a region with a typical lesion that is also declared without any is accepted", SERVER),
    "RC169_S4_lesion_not_in_the_list_accepted": (
        [(GATE, "    if unknown:\n", "    if False:\n")],
        "a lesion that is not in the list is dropped in silence from the judgement", SERVER),
    "RC169_S5_lesions_under_3_mm_offered": (
        [(GATE, "            if spacing is None or largest_extent_at_least(",
          "            if True or largest_extent_at_least(")],
        "lesions under 3 mm, which the rule does not count, are listed to be judged", SERVER),
    # -- the mask the rule reads, and what the result says --
    "RC169_S6_every_lesion_reaches_the_rule": (
        [(GATE, "    out[np.isin(out, sorted(DIS_BRAIN_REGIONS)) & ~keep[components]] = 0\n", "")],
        "the lesions not judged typical stay in the mask the rule reads", SERVER),
    "RC169_S7_dis_route_counts_every_lesion": (
        [(DIS_ROUTE, '        dis_gate.only_typical_lesions(masks_3d, state["typical_lesions"]), label_map, voxel_spacing,\n',
          "        masks_3d, label_map, voxel_spacing,\n")],
        "the DIS route evaluates the whole mask", SERVER),
    "RC169_S8_classification_route_counts_every_lesion": (
        [(CLASSIFY, '                        dis_gate.only_typical_lesions(classified_mask, review["typical_lesions"]), label_map,\n',
          "                        classified_mask, label_map,\n")],
        "the result stored by the region classification counts the whole mask", SERVER),
    "RC169_S9_lesions_not_counted_not_stated": (
        [(GATE, '"confirmed_lesion_count": full["qualifying_lesion_count"],',
          '"confirmed_lesion_count": detail["qualifying_lesion_count"],')],
        "the result does not say how many lesions of the region could have counted", SERVER),
    # -- stored results and repeated confirmations --
    "RC169_S10_result_of_another_judgement_served": (
        [(DIS_ROUTE, '            and dis_gate.same_judgement(cached.get("dis_assessment"), state)\n', "")],
        "a stored result of another judgement (or of none) is served as the result of this one", SERVER),
    "RC169_S11_new_judgement_taken_as_a_repetition": (
        [(CONFIRM, "    already = already and dis_gate.same_judgement(state, judgement)   # RC-169: another judgement is a "
                   "new confirmation\n", "")],
        "a confirmation with another judgement is answered as a repetition and the new judgement is lost", SERVER),
    "RC169_S15_history_without_the_lesions": (
        [(CONFIRM, '        typical_lesion_voxels=[",".join(map(str, les["first_voxel"])) for les in judgement["typical_lesions"]],\n',
          "")],
        "the history of confirmations does not say which lesions counted from each moment", SERVER),
    # -- PRB-041: the metadata store refuses a list inside a list --
    "RC151_S16_classification_that_cannot_be_stored": (
        [(GATE, '            {"first": les["first"], "voxels": les["voxels"],\n'
                '             "region": les["labels"][0] if len(les["labels"]) == 1 else 0}\n',
          '            [les["first"], les["voxels"], les["labels"][0] if len(les["labels"]) == 1 else 0]\n')],
        "the classification record holds a list inside a list again: the published store refuses it and it is lost with "
        "the server's memory (the defect of PRB-041)", STORED),
    "RC151_S17_record_not_stored_in_silence": (
        [(CLASSIFY, '                    **response_data, "regions_recorded": False, "storage_warning": (\n',
          '                    **response_data, "_": (\n')],
        "a classification record that could not be stored is written in the server log only", STORED),
    # -- several instances of the server: the stored confirmation is the authority --
    "RC169_S18_stored_confirmation_not_read": (
        [(SERVICE, "                    self._take_stored_records(segmentation_id, entry)\n", "                    pass\n")],
        "an instance that had the segmentation in memory serves the result of the earlier judgement", SERVER),
    "RC169_S19_earlier_confirmation_written_back": (
        [(SERVICE, "        self._take_stored_review(stored, metadata)\n        if not isinstance(metadata, SegmentationMetadata):\n",
          "        if not isinstance(metadata, SegmentationMetadata):\n")],
        "a save through an older copy writes the earlier judgement back over the later one, or drops a confirmation it "
        "had not seen without a trace", SERVER),
    "RC169_S20_new_labels_keep_a_confirmation_not_seen": (
        [(SERVICE, "            document = self._take_stored_records(segmentation_id, seg_data, writing=names)\n",
          "            document = self.db.collection(SEGMENTATIONS_COLLECTION).document(segmentation_id).get()\n")],
        "new labels stored through a copy that had not seen the confirmation leave it standing", SERVER),
    "RC169_S21_voiding_not_stored_yet_undone": (
        [(SERVICE, "                for event in metadata.clinician_review_history or []):\n            review = None\n",
          "                for event in metadata.clinician_review_history or []):\n            pass\n")],
        "a voiding that could not be stored is undone by the stored confirmation and recorded twice", SERVER),
    "RC169_S22_confirmed_on_an_older_copy": (
        [(CONFIRM, "    entry = segmentation_service.get_current(segmentation_id)   # PRB-040: the stored mask and the "
                   "stored confirmation\n", "    entry = segmentation_service.get_loaded(segmentation_id)\n")],
        "the first judgement given again after another one is recorded as a repetition, not as a new confirmation",
        SERVER),
    # -- the report and the assistant --
    "RC169_S12_report_without_the_judgement": (
        [(base.VR, '        f += [*_typical_lines(dis, t), t["dis_ext"]]\n', '        f += [t["dis_ext"]]\n')],
        "the report gives the result without saying how many lesions of each region were judged typical", SERVER),
    "RC169_S13_report_says_automatic_count": (
        [(base.VR, 'DIS_RULE_LABEL = ("count of the locations of the lesions a radiologist judged typical, one by one (brain '
                   'MRI); not the "\n                  "full diagnostic criteria")',
          'DIS_RULE_LABEL = "automatic count of lesion locations (brain MRI); not the full diagnostic criteria"')],
        "the record given to the report model says again that the result is an automatic count of lesion locations",
        SERVER),
    "RC169_S14_regions_of_the_lesions_to_judge_given": (
        [(base.MCP, "    withheld = DIS_CONCLUSION_KEYS | DIS_REGION_STATE_KEYS      # RC-141: no region of any lesion before "
                    "the review\n",
          "    withheld = DIS_CONCLUSION_KEYS\n")],
        "the assistant receives the region of each lesion to judge before the radiologist has judged them", SERVER),
    # -- the viewer --
    "RC169_U1_typical_without_opening_the_slice": (
        [(DASH, "disabled={!judgeAllowed || !openedToJudge.has(key) || r.none}", "disabled={!judgeAllowed || r.none}")],
        "a lesion can be marked typical without opening its slice", SCREEN),
    "RC169_U2_judged_while_not_open_or_not_saved": (
        [(DASH, "  const judgeAllowed = ticksAllowed && !hasUnsavedMaskChanges;", "  const judgeAllowed = true;")],
        "lesions can be judged while the segmentation is not open, is not drawn or has unsaved changes", SCREEN),
    "RC169_U3_confirm_with_an_incomplete_judgement": (
        [(DASH, "                          || !allGeometricChecked || !judgement.complete}",
          "                          || !allGeometricChecked}"),
         (DASH, "    if (!judgement.complete) return;\n", "")],
        "Confirm is offered and accepted with regions not judged", SCREEN),
    "RC169_U4_typical_and_none_in_one_region": (
        [(DASH, "disabled={!judgeAllowed || r.typical.length > 0}", "disabled={!judgeAllowed}")],
        "\"none is typical\" can be stated in a region with a lesion marked typical", SCREEN),
    "RC169_U5_judgement_not_sent": (
        [(DASH, "          typicalLesions: judgement.regions.flatMap((r) => r.typical.map((les) => les.first_voxel)),\n",
          "          typicalLesions: [],\n")],
        "the confirmation does not send the lesions marked typical", SCREEN),
    "RC169_U6_judgement_outlives_the_mask": (
        [(DASH, "  }, [judgedList, isOpen]);\n", "  }, []);\n")],
        "the marks stay when the saved mask or the list changes, or another segmentation is opened", SCREEN),
    "RC169_U7_dialog_does_not_name_the_judgement": (
        [(DASH, "    const dialogText = judgement.regions.length > 0\n",
          "    const dialogText = Date.now() < 0 && judgement.regions.length > 0\n")],
        "the confirmation dialog does not name what is declared typical", SCREEN),
    "RC169_U8_result_does_not_name_the_lesions": (
        [(DASH, "            {disOk.typical_lesions && (\n", "            {Date.now() < 0 && disOk.typical_lesions && (\n")],
        "the result card does not name the lesions it counts", SCREEN),
    "RC169_U9_not_drawn_not_explained": (
        [(DASH, "                    {isOpen && !drawnOnScreen && (\n", "                    {Date.now() < 0 && (\n")],
        "with the segmentation open but not drawn, everything is switched off and the card does not say why", SCREEN),
    "RC169_U11_old_result_shown_while_judging_again": (
        [(DASH, "  const disOk = isDisEvaluated(dis) && !disHeldForUnsavedChanges && !judgingAgain ? dis : null;\n",
          "  const disOk = isDisEvaluated(dis) && !disHeldForUnsavedChanges ? dis : null;\n")],
        "the result of the first judgement stays on screen, and the lesions cannot be judged again", SCREEN),
    "RC169_U12_not_met_without_its_limits": (
        [(DASH, "            {!(disOk.dis_met_brain ?? disOk.dis_met) && (\n", "            {Date.now() < 0 && (\n")],
        "a result that is not met does not say that it does not exclude multiple sclerosis", SCREEN),
    "RC169_U14_judgement_interrupted_by_any_reading": (
        [(DASH, "  useEffect(() => { setJudgingAgain(false); }, [confirmationRead, isOpen]);\n",
          "  useEffect(() => { setJudgingAgain(false); }, [dis, isOpen]);\n")],
        "an analysis pressed while he judges again brings the first result back and drops his marks", SCREEN),
    "RC169_U15_left_as_it_was_from_memory": (
        [(DASH, "onClick={() => { void leaveAsItWas(); }}",
          "onClick={() => { setConfirmError(null); setConfirmRefusal(null); setJudgingAgain(false); }}")],
        "\"leave it as it was\" shows the result kept in memory, not what is stored", SCREEN),
    "RC169_U16_error_not_followed_by_a_reading": (
        [(DASH, "      void fetchDis().catch((readError) => {\n",
          "      void Promise.resolve().catch((readError) => {\n")],
        "a confirmation without an answer that was recorded all the same is not shown", SCREEN),
    "RC169_U17_evidence_left_out_of_a_reading": (
        [(DASH, "      const evidence = disEvidenceRef.current;\n", "      const evidence: DISExternalEvidence = {};\n")],
        "the result is read without the evidence whose boxes are still ticked", SCREEN),
    "RC169_U18_evidence_not_read_stays_marked": (
        [(DASH, "          disEvidenceRef.current = disEvidenceShown.current;\n"
                "          setDisEvidence(disEvidenceShown.current);\n", "")],
        "a box stays ticked although the result with it could not be read", SCREEN),
    "RC169_U19_not_assessed_said_of_what_is_marked": (
        [(DASH, "                {disOk.spinal_cord_evaluated || disOk.optic_nerve_evaluated\n",
          "                {Date.now() < 0\n")],
        "the text says that the spinal cord and the optic nerve were not assessed although one is marked", SCREEN),
    "RC169_U20_same_judgement_again_never_ends": (
        [(DASH, "      judgingEndsWithNextRead.current = true;      // also when it is the judgement that was already "
                "stored\n", "")],
        "the same judgement given again leaves the card judging, without its result", SCREEN),
    "RC151_U13_not_stored_not_shown": (
        [(DASH, "            {(classification.durable === false || classification.regions_recorded === false) && (\n",
          "            {Date.now() < 0 && (\n")],
        "the card does not say that the classified mask or its record was not stored", NOT_STORED),
    "RC169_U10_request_without_the_judgement": (
        [(API, "        typical_lesions: onScreen.typicalLesions,\n"
               "        regions_without_typical_lesion: onScreen.regionsWithoutTypicalLesion,\n", "")],
        "the request leaves out the judgement given on screen (the server would refuse every confirmation)", REQUEST),
}

if __name__ == "__main__":
    base.OUT, base.M = OUT, M
    code = base.main()
    record = json.load(open(OUT, encoding="utf-8"))
    record["class_c_files_mutated"] = []
    json.dump(record, open(OUT, "w", encoding="utf-8"), indent=2, ensure_ascii=False)
    sys.exit(code)
