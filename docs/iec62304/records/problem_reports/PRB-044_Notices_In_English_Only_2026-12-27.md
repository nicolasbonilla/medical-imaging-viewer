# PRB-044 — 120 Texts of the Interface Were Shown in English Whatever the Language

*Software problem report per SPR-001 §1 (layout of PRB-043). Numbering: next free after PRB-043. GitHub Issue: not raised —
owner action.*

**Problem ID**: PRB-044
**Reporter**: AI coding agent, while completing the texts of the lesion card.
**Date**: 2026-12-27
**Version**: `main` @ `504b027` (published).
**Severity**: **Minor** proposed — *pending owner approval*. No notice was missing: each one was shown, in English. No
calculation, label or count depends on them.
**Status**: OPEN — fixed on branch `fix/lesion-records-kept`, not merged, not deployed. *pending owner approval*.

Requirement: REQ-SAFE-085 (b), extended (SRS Addendum R). Hazard: HAZ-001 (existing), cause (bz) (RMF Addendum R). Risk
control: RC-166, extended. Tests: `frontend/src/i18n/usedKeys.prb044.test.ts`,
`frontend/src/components/safetyNotices.prb044.test.tsx`. Negative controls: the mutations named `RC166_…` of
`scripts/safety/prb042_negative_controls.py`, record
`docs/iec62304/records/risk_verification/PRB-042_negative_controls_2026-12-27.json`.

## 1. Finding, cause and fix

Each text of the interface has a key and, in the code, its English wording as a reserve. 120 keys used by the code were in none
of the three language files, so a Spanish or German screen showed the reserve. They were in 23 files of the interface. The ones
that matter for safety:

| Where | What it says |
|---|---|
| 2D viewer | Patient not identified; orientation unknown; laterality not labelled; image not in the standard orientation |
| AI draft | Not reviewed and not saved; what a confirmation means; when it is cancelled; why it is refused |
| FLAMeS in the browser | An empty result does not show that there are no lesions; the confirmation of the FLAIR sequence |
| Lesion card | Decision support only; the statement on dissemination in time; the review zones |
| Two versions of a drawing | What to do when somebody else saved the segmentation meanwhile, and that discarding one's own drawing cannot be undone. This notice was written in the code without a key, and is not one of the 120 |

The names of the regions (periventricular, juxtacortical, infratentorial, deep white matter) also came in English from the
server, inside sentences in Spanish or German.

**Cause**: RC-166 (PRB-038) compared the three files with each other. They had the same keys, and the same ones missing.

**Fix**: the 120 texts in the three languages; the English ones are the ones that were in the code, unchanged. The lesion card
translates the names of the regions (`utils/regionText.ts`); what is stored and exported keeps the English names. One key
(`study.modality.MR`) could not have a text, because `study.modality` is a text itself; it is now `study.modalityMR`. In the other sense, the lists of studies and of documents asked for
`common.error`, which is a group of texts: when one of these lists could not be loaded, a technical message stood in the place
of its title. They now ask for a text.

**Prevention**: a test reads every key written in the code and looks for it in the three files.

## 2. Verification

- `usedKeys.prb044.test.ts`, 3 passed: it reads every key written in the code and looks for it in the three files; it also
  compares the values of each text in the three languages. `safetyNotices.prb044.test.tsx`, 8 passed: the notices of the viewer
  and the one of two versions of a drawing in the three languages, and the names of the regions in the lesion card.
- Negative controls (`cf43cac`): 5 of 5 mutations detected (a notice without its Spanish text, a text added to the code
  without its translations, the regions in English, a translation that leaves out a number, the notice of two versions in
  English). In the run on `c5021c3` the last one was not detected: its test did not look at the warning that comes after "Discard my
  edits". It now looks for it in the three languages, and the whole run was repeated.

## 3. Limits

- A text whose key is put together while the application runs is not seen by the test, nor is a text written without a key. A
  search on 2026-12-27 found texts without a key in the page of the image archive, in the profile page and in the buttons of the
  language and of the theme; none is a safety notice, and they are not corrected here.
- The Spanish and German texts were written by the AI coding agent. A reader with each language as a mother tongue has not
  checked them.

## 4. Owner actions

1. Severity, the extension of REQ-SAFE-085 (b) and of RC-166, and whether a CAPA is needed (proposed: none). *pending owner
   approval*.
2. Read the Spanish texts on screen after publication.
