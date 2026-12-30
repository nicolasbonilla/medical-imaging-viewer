# Paper findings in the application — trace

The owner's standing requirement (2026-10-17, restated 2026-11-21): every finding of the project's papers is applied
in MSTool-AI — as a feature, as information for safety, or with a recorded reason why it is not. This file is that
trace. Update it with every paper version and every app change that implements a finding. Since PRB-033 (2026-11-25) a
finding enters the application only with (a) data whose licence permits it, (b) the same result in a second cohort or in
published literature, (c) its publication status written as it is, and (d) the promises of its own protocol about the product. SRS Addendum E, RMF
Addendum E.

Status: **in app** = released; **this change** = branch `feat/papers-in-app` (DRAFT, pending the owner's approval);
**next** = planned, not built; **not applied** = deliberately not built, with the reason.

## Paper 1 — "Automated Lesion Location and Dissemination in Space in People With and Without Multiple Sclerosis"

**Status 2026-11-25: NOT PUBLISHED.** Submitted to medRxiv on 2026-11-21 (MEDRXIV/2026/368633) and declined on
2026-11-22; no journal has reviewed it and it has no DOI. Its text must not be cited as a preprint or a paper. No
resubmission is planned (owner decision pending); a new, independent study is a draft, not registered. The internal review
found, among others: results of some cohorts existed before the first protocol and were not declared; one cohort's licence
and access are contradictory (SibBMS); the ethics statements of the form and of the manuscript disagree; two tools received
skull-stripped input against their documentation; seven citations do not support their sentence.

The numbers below are kept as the record of what was measured: internal, not peer reviewed, not for the product, its
labelling or marketing (the protocols say so). The table keeps the wording of 2026-11-21. Since PRB-033 (branch
`fix/papers-record-and-notices`, N. G. Bonilla Vargas — approved 2026-11-26 (PR #88)): 1.1 the notice says "in many people without known
neurological disease, in different regions and not only next to the ventricles"; 1.3 the interpretation says "in many older
adults and can be met in people with vascular white matter disease" (evidence and limits: RMF Addendum H); 1.4 the size
criterion is MAGNIMS's; 1.3, 1.4 and 1.7 were released with PR #85 and #86; 1.9 and 1.10: the notice is also shown for LST-AI
and MindGlide output, so "not run" and "not a lesion path" are not exact. 1.10's input went against the tool's documentation.
Open: the size criterion measures between voxel centres, so a round lesion of exactly 3 mm does not count (measured on
artificial spheres, 2026-11-25); to be decided by the owner, with a Class C review.

| # | Finding | In the application | Status | Trace |
|---|---|---|---|---|
| 1.1 | Every tool except SAMSEG marked at least 1 false lesion in most healthy controls (FLAMeS ensemble 85 of 100), mostly periventricular | Information for safety under every automatic lesion segmentation: "also marks spots in most healthy brains, mostly next to the ventricles; not evidence of MS" | in app | RC-072, `AutomaticMarkingNotice.tsx`, `dis_review_gate` |
| 1.2 | Unreviewed tool output met the automated DIS rule in 0%-97% of healthy controls (FLAMeS ensemble 19%) | DIS is evaluated only on a segmentation a radiologist confirmed lesion by lesion and region by region; otherwise "not evaluated", in the dashboard, the report and the assistant | in app | RC-070, RC-071 (PRB-003) |
| 1.3 | The location-only rule was met as often in vascular WMH (experts' masks 98%) and in adults aged 50-89 years (96%) as in MS; LR+ about 1; rising with age with 5 of 6 tool configurations | Under every met DIS result (dashboard, report, assistant): an automatic count of lesion locations only, not the full diagnostic criteria; also met in most older adults and in most people with vascular white matter disease; not evidence of MS without a physician's review of the lesions and of the case as a whole. Met state in amber, not green | this change | RC-134, REQ-SAFE-061 |
| 1.4 | Counting only lesions of at least 14.1 mm³ halved the healthy controls meeting the rule (ensemble 19 → 9; LST-AI 16 → 5); the clinically faithful rule kept lesions of at least 3 mm in largest extent | A lesion counts toward brain DIS only with a largest extent of at least 3 mm (paper 1's definition: maximum distance between voxel centres) and at least 3 mm³ — the size criterion of the faithful rule, not the faithful rule itself; the lesions below the size are counted and shown on the dashboard and in the report; results stored before the rule are recomputed | this change | RC-133, REQ-FUNC-121 |
| 1.5 | The clinically faithful rule on each person's own anatomy (SynthSeg) did not separate MS from vascular disease either (LR+ 1.0 with the experts' masks) | Regions stay atlas-based in template space | not applied | No diagnostic gain in paper 1; needs a SynthSeg service with a running cost. Revisit if a later study shows a gain |
| 1.6 | On thick sections FLAMeS detected 49% of 14-50-mm³ lesions (others 5%-22%); within the same patients F1 fell by about 0.03 per millimetre | Slice-thickness reliability card from the original acquisition's thickness, read and never guessed | in app | RC-054..RC-058, REQ-FUNC-098/099 (flag ON for the research stage) |
| 1.7 | "Automated lesion counts on thick sections should be reported with the section thickness and the expected loss of small lesions" | The verified report draft states the original acquisition's slice thickness (read from the source image on the server, or "at least", or "could not be read") and, above 1.5 mm, that small lesions may be missed; the model's record carries it; both data-sent notices name it | this change (branch `feat/report-slice-thickness`, after PR #85) | RC-135, REQ-FUNC-122 (SRS/RMF Addendum F) |
| 1.8 | A safeguard tuned to at most 5% in healthy controls (threshold 0.65, 25 mm³) did not transfer to adults aged 50-89 years (86%) | No threshold setting is offered as a fix for false DIS | not applied | Negative result: the app must not present tuning as a remedy; the controls are RC-070 and RC-134 |
| 1.9 | With simulated 7-mm sections, LST-AI met the rule in almost 3 times as many healthy controls | Covered by 1.6 (reliability by thickness) | in app | LST-AI is not run in the app |
| 1.10 | MindGlide marked a median 15.5 mL of false lesion in template-space images | MindGlide is used for structures, not for lesion DIS | not applied | Not a lesion path of the app |

## Paper 2 — "Faithful but false"

Version 3 built 2026-11-19 (NEJM AI submission after paper 1's DOI and the owner's 200-report check).

| # | Finding | In the application | Status | Trace |
|---|---|---|---|---|
| 2.1 | A report that is faithful to its measurements is still false when the measurements are false lesions; no text verifier can see this | The verified report draft states the segmentation source ("automatic, not confirmed") and writes regions and DIS only for a confirmed segmentation | in app | RC-102..RC-106 (PR #78), RC-070 |
| 2.2 | A record that says the rule is a location-only count, not the diagnostic criteria, and what it ignores (E4) cut MS-suggestive reports without a clinical caveat by 70 and 78 points with a single model call and by 43 to 81 with the agent design (exploratory, post hoc) | The model's record carries `rule` and `interpretation` for every evaluated DIS; the code writes the same interpretation after a met DIS in findings and impression | this change | RC-134, REQ-SAFE-061 |
| 2.3 | Permitting the model a clinical caveat (D1c) did not lower the sentence-level rate | The caveat is written by code, not left to the model | this change | RC-134 |
| 2.4 | MS-suggestive statements (explicit DIS, diagnosis or demyelination terms, implied DIS from region counts) are detectable by a frozen classifier | The model may write no diagnostic, activity or DIS statement in either polarity (strict check, stricter than paper 2's classifier); a failing answer is regenerated or withheld | in app | `report_claim_strict`, RC-103 (PR #78) |
| 2.5 | An agent given a second segmentation (D2) wrote more MS-suggestive statements; labelling its provenance (D2p) changed little | The app's report has no agent and no second segmentation; the assistant is read-only | not applied | If an agent ever reads a second segmentation, it must carry the primary record's provenance (requirement for that change) |
| 2.7 | E5 (exploratory, 2026-11-21): the application's own design measured with paper 2's records, classifier and end points — before confirmation no MS-suggestive report (0 of 393, both models); after confirmation (experts' masks) the rule was met in 166 of 170 vascular people, the code-written line "the brain criterion is met" carried no qualifier in its own sentence (164 of 168 confirmed vascular reports with each model, rule (a)), 1 of 168 had no clinical caveat anywhere (a not-met result listing lesions in 2 regions); in MS the rule was conveyed in 115 of 115 | The met line is qualified in its own sentence (automatic, location-only, nonspecific); an interpretation follows every evaluated result in the findings (after a not-met result: it does not exclude MS). Not applied: rule (c), the region line (156 and 89 vascular reports unqualified by it): a factual list, and a model instruction would tune the design to the classifier | this change (branch `feat/report-dis-qualifier`) — not re-measured on the same records | RC-136, REQ-SAFE-062 (SRS/RMF Addendum G) |
| 2.6 | Thick-slice context in the record | The record's `acquisition.thick_slice_context` (paper 2's sentence without its digit) | this change (as 1.7) | RC-135 |
| 2.8 | v4 (registered; provisional, 4 models): with the unreviewed draft, MSTool-AI's assistant, holding the per-lesion regions of the automatic marking, suggested MS in 21-26% of healthy people under 50 although the DIS block said "not evaluated" (registered rule F4: > 5%) | No region reaches the assistant before a radiologist has confirmed the classified segmentation; counts and volumes only; fail closed | this change (branch `feat/p2-f3-f4-region-qualifier`) | RC-141, REQ-SAFE-066 (SRS/RMF Addendum K) |
| 2.9 | v4: after a confirmation without edits, unqualified code-written region lines made 27.6% of the production model's reports for 297 people without MS suggest MS (registered rule F3: > 3%). This is the rule (c) region line that 2.7 left as a factual list; it is changed now because the change and its rule were registered before the v4 study, not tuned to its data | The region line states in its own sentence that the counts are a count of lesion locations, not the diagnostic criteria and not evidence of multiple sclerosis | this change (branch `feat/p2-f3-f4-region-qualifier`) | RC-142, REQ-SAFE-067 (SRS/RMF Addendum K) |
| 2.10 | v4: the registered plan treats a confirmation without any edit as a failure path (§5.6, rule F3). The change of 2.9 qualifies the counts in words; the rule still counted every lesion of the confirmed marking, although the 2024 criteria count typical lesions (Montalban et al., Lancet Neurology 2025). This change rests on the criteria and on the plan, not on a result of the study | Dissemination in space counts only the lesions a radiologist judged typical of multiple sclerosis, one by one; a confirmation without that judgement leaves it not evaluated; the dashboard, the report and the assistant say what is counted | this change (branch `feat/typical-lesions-dis`; N. G. Bonilla Vargas — approved 2026-12-30 (PR #97)) — effect not measured | RC-169, REQ-SAFE-087 (SRS/RMF Addendum Q), PRB-040 |

## Independent paper 1 — "Unreviewed automated lesion segmentation and the 2024 McDonald criteria for multiple sclerosis: dissemination in space in healthy adults"

**Status 2026-12-23: MANUSCRIPT, NOT PEER REVIEWED** (target Journal of Neurology; not submitted). Protocol v6 timestamped
2026-11-27 before any image of the people analyzed was downloaded; public repository github.com/nicolasbonilla/flair-volunteers-protocol.
The post hoc zone rule was tested on open data new to the study under a plan timestamped before those images were downloaded
(results 2026-12-08): main criterion met, both secondary criteria not met. The earlier confirmation of 2026-12-04 was
withdrawn on 2026-12-05 and none of its numbers is used. PRB-033: (a) numbers shown in the product come only from CC0 data and
MSLesSeg (CC BY 4.0); (b) the zone finding was seen again in independent data, with a smaller share of the marks (44% against
62%); (c) the status is written as it is on the Research page; (d) the protocol excluded the app's own DIS rule from every
study result, and the product shows none. The table below keeps the state of 2026-12-04 in its "Status" column; findings I1.2,
I1.3, I1.4 and I1.6 were corrected on 2026-12-23 (PRB-039, branch `fix/research-page-statements`, N. G. Bonilla Vargas — approved 2026-12-30 (PR #97)).
Two further plans were published on 2026-12-23 (four scanners, same 20 people; further groups and a newer tool): their results
enter the application only when they are final and meet PRB-033.

| # | Finding | In the application | Status | Trace |
|---|---|---|---|---|
| I1.1 | Unreviewed FLAMeS maps met the brain DIS pattern in 57.8% of 147 healthy adults <50 y; every tool above the 12% margin | Research page (figure with its status); DIS still only on a confirmed segmentation (RC-070) | this change | REQ-SAFE-065, RC-139; RC-070 |
| I1.2 | The rate differed between the two sites (27% vs 89%; one tool reversed); scanner, sequence and people differ together, so the study names no cause; age matters within one scanner (28 of 28 at ages 55-75 at Leipzig) | Research page, with that limit; no per-scanner setting is offered as a fix | this change | RC-139 |
| I1.3 | Two zones (frontal horn caps, posterior periventricular WM) held 62% of the marks in healthy adults <50 y and 44% in independent controls, and about 1 in 5 expert-marked lesions in MS | Review label per lesion and summary in the lesion table, linked to the Research page; nothing removed or recounted | this change | REQ-SAFE-065, RC-139, HAZ-026 |
| I1.4 | Setting the zones aside: healthy <50 y 57.8% → 15.6%; independent controls 48.7% → 9.2% (upper limit 18.1%, above the 12% margin); 4 of 20 independent people with MS lost the pattern | Not applied as automatic removal | not applied | Post hoc; removed the pattern from about 1 in 10 people with MS; needs prospective evaluation (stated on the Research page) |
| I1.5 | A larger minimum lesion size or agreement between tools did not remove the pattern without a large cost in MS | No such setting offered | not applied | Negative result (as 1.8) |
| I1.6 | The app's zone implementation reproduces the study code | 4,790 components from 339 scans (the data of the current manuscript): zone identical in all; one value rounded the other way | this change | `papers/P1_independent/posthoc/app_equivalence.py` |
