/**
 * Lesion Dashboard
 *
 * Displays connected-component lesion statistics, DIS criteria badge,
 * region summary bars, size distribution, total burden, CSV export,
 * and MAGNIMS auto-classification (SynthSeg + EDT / geometric).
 * Click on a lesion row to navigate to its centroid slice.
 *
 * @module components/LesionDashboard
 */

import { useState, useCallback, useEffect, useMemo, useRef, useContext, lazy, Suspense } from 'react';
import { QueryClientContext } from '@tanstack/react-query';
import type { TFunction } from 'i18next';
import { confirmDrawCheck, undrawnText } from '../utils/confirmDrawCheck';
import { useTranslation } from 'react-i18next';
import { toast } from 'sonner';
import {
  Activity,
  Loader2,
  AlertCircle,
  CheckCircle2,
  XCircle,
  Download,
  ChevronDown,
  ChevronUp,
  MapPin,
  Zap,
  Info,
  AlertTriangle,
} from 'lucide-react';
import { segmentationAPI } from '@/api/segmentation';
import { useSegmentationStore } from '@/store/useSegmentationStore';
import {
  MAGNIMS_LESION_LABELS,
  type LesionAnalysisResult,
  type DISAssessment,
  type DISExternalEvidence,
  type DISLesionPart,
  type DISRegionCorrection,
  type DISGeometricRegion,
  type DISCountableLesion,
  type LesionInfo,
  type ClassifiedLesion,
  type RegionClassificationResult,
  type RemovedSmallComponents,
  type ClassificationMethod,
  type LesionAnnotation,
  type SegmentationAnalysisData,
  type CVSSummary,
  type PRLSummary,
  isDisEvaluated,
} from '@/types';
import { AutomaticMarkingNotice } from './AutomaticMarkingNotice';
import { regionEvidence, REGION_ABBREV } from '../utils/regionEvidence';
import { regionText } from '../utils/regionText';
import { rowsOfLesionTable } from '../utils/lesionPairs';
import { FEATURES } from '../config/features';
import { fetchWithSession } from '../services/session';
import { messageFromRequestError, requestDicomSeg } from '../utils/serverError';
import { REGION_DOT_CLASSES, REGION_TEXT_CLASSES } from '@/utils/regionColors';

// CP-SLICE-THICKNESS-001 (DRAFT, RC-058): only reachable through the flag, loaded lazily so that
// nothing of it (component, logic, evidence asset) is fetched while the flag is OFF.
const SliceThicknessReliabilityCard = lazy(() => import('./SliceThicknessReliabilityCard'));


interface LesionDashboardProps {
  segmentationId: string;
  onNavigateToSlice?: (sliceIndex: number) => void;
  /** Called after auto-classify updates the mask on the server — parent should reload mask */
  onMaskUpdated?: () => void;
  /** Storage key of the image this segmentation was drawn on (slice-thickness card, RC-055). */
  sourceFileId?: string;
  /** Instances of the current study (slice-thickness card: original FLAIR of a processed image). */
  studyInstances?: ReadonlyArray<{ gcs_object_name: string; original_filename?: string }>;
}

// MAGNIMS region legend uses the Okabe-Ito colour-blind-safe categorical palette.
// The previous red(Periventricular)/green(Juxtacortical) pairing was indistinguishable
// for the ~8% of males with red-green deficiency — a clinical-safety defect, since these
// are the two most common lesion zones and sit adjacent in the legend and table.
// PRB-010: from the ONE shared mapping, so the overlays on the image use the same colours.
const REGION_COLORS: Record<string, string> = REGION_DOT_CLASSES;

const REGION_TEXT_COLORS: Record<string, string> = REGION_TEXT_CLASSES;

function sizeColor(cat: string): string {
  if (cat === 'large') return 'text-red-400';
  if (cat === 'medium') return 'text-yellow-400';
  return 'text-gray-400';
}

function regionBarWidth(vol: number, maxVol: number): string {
  if (maxVol === 0) return '0%';
  return `${Math.max(4, (vol / maxVol) * 100)}%`;
}


/**
 * RC-134 (REQ-SAFE-061, HAZ-008; SRS/RMF Addendum E, DRAFT — PENDING owner approval): what a met brain-DIS result
 * does not mean, shown under every met result. PRB-033: "many older adults" and
 * "can be met" in vascular disease: RMF Addendum H. No figure of the internal studies is kept in the application.
 * The same text, in each language, as the verified report's code-written line
 * (backend `verified_report.DIS_INTERPRETATION`; a backend test checks that the locales equal it).
 * PRB-040 (RC-169): the rule counts only the lesions the radiologist judged typical, and the text says so.
 */
export const DIS_INTERPRETATION_EN =
  'This result counts only the locations of the lesions that a radiologist judged typical, one by one; it is not the ' +
  'full diagnostic criteria: age and vascular risk are not taken into account, and location rules like this one are ' +
  'also met in many older adults and can be met in people with vascular white matter disease. It is not evidence of ' +
  'multiple sclerosis without a physician\'s review of the case as a whole.';

/** PRB-040: a result that is not met, in the words of the report (backend `verified_report.DIS_INTERPRETATION_NOT_MET`; a
 *  backend test checks that the locales equal it): only the lesions judged typical count, so it is not reassurance. */
export const DIS_INTERPRETATION_NOT_MET_EN =
  'This result counts only the locations of the lesions that a radiologist judged typical, one by one; it is not the ' +
  'full diagnostic criteria, and a result that is not met does not exclude multiple sclerosis: the spinal cord and ' +
  'optic nerve were not assessed, and lesions below the minimum size or not judged typical are not counted.';

/** PRB-040: the same, once something was marked for the spinal cord or the optic nerve: the brain result leaves it out. */
export const DIS_INTERPRETATION_NOT_MET_BRAIN_EN =
  'This result counts only the locations of the lesions that a radiologist judged typical, one by one; it is not the ' +
  'full diagnostic criteria, and a result that is not met does not exclude multiple sclerosis: it reads the brain MRI ' +
  'only, without what is marked below for the spinal cord or the optic nerve, and lesions below the minimum size or ' +
  'not judged typical are not counted.';

const DIS_NOT_READ_EN = 'The DIS result could not be read from the server. Try again.';

/** RC-133 (REQ-FUNC-121): what the per-region count means (MAGNIMS 2021 size: 3 mm in the largest extent, measured
 *  between voxel centres — up to one voxel shorter than the edge-to-edge length on screen); RC-169: of the lesions
 *  judged typical. */
export const QUALIFYING_TOOLTIP_EN =
  'Lesions in this region that the radiologist judged typical and of at least 3 mm in their largest extent, measured ' +
  'between voxel centres (MAGNIMS 2021 size); the region counts toward DIS when this is 1 or more';

/** RC-133: lesions of the DIS regions (those of the lesion table) too short to count, shown instead of dropped. */
export const BELOW_SIZE_EN =
  'Lesions in the DIS regions under 3 mm in their largest extent (between voxel centres), which do not count ' +
  'toward DIS: {{count}}';

/** PRB-040 (RC-169): a lesion that can count toward DIS, by its first voxel and its region (as the geometric ticks). */
const disLesionKey = (les: DISCountableLesion) => `${les.first_voxel.join(',')}:${les.region}`;

/** Interpolates {{name}} placeholders left by `t` (also when no i18n instance is initialised, e.g. in tests). */
function fill(text: string, values: Record<string, unknown>): string {
  return text.replace(/{{\s*(\w+)\s*}}/g, (m, k) => (k in values ? String(values[k]) : m));
}

/**
 * Release 2026-10-25 (film capture, "DWM: 1 lesions"): a lesion count in the user's language — the `…One` text for
 * exactly one (the CLDR "one" category of en, es and de), the `…Other` text for any other count.
 */
function countText(t: TFunction, key: string, n: number, one: string, other: string): string {
  const [suffix, text] = n === 1 ? ['One', one] : ['Other', other];
  return fill(t(`${key}${suffix}`, { defaultValue: text, n }), { n });
}

export function LesionDashboard({ segmentationId, onNavigateToSlice, onMaskUpdated, sourceFileId, studyInstances }: LesionDashboardProps) {
  const { t, i18n } = useTranslation();
  const reloadMaskCallback = useSegmentationStore((s) => s.reloadMaskCallback);
  const currentSegmentation = useSegmentationStore((s) => s.currentSegmentation);
  const hasUnsavedMaskChanges = useSegmentationStore((s) => s.hasUnsavedMaskChanges);
  const [analysis, setAnalysis] = useState<LesionAnalysisResult | null>(null);
  // PRB-003 (RC-070): the DIS state always comes from the gated route. `disOk` is a result the server
  // evaluated on a segmentation a radiologist confirmed; anything else is shown as "not evaluated".
  const [dis, setDis] = useState<DISAssessment | null>(null);
  // The confirmation is bound to the OPEN mask (its SHA-256 is sent): this panel may show another, expanded
  // segmentation (review of PR #68, finding 7).
  const isOpen = currentSegmentation?.segmentation_id === segmentationId;
  // The result belongs to the SAVED mask: while the open mask has unsaved changes it is not shown.
  const disHeldForUnsavedChanges = isDisEvaluated(dis) && isOpen && hasUnsavedMaskChanges;
  // PRB-040: a judgement can be corrected. While he judges the lesions again the result given before is not on screen; it
  // stays recorded until he confirms, and what is stored is read again if he leaves it as it was.
  const [judgingAgain, setJudgingAgain] = useState(false);
  const [leavingAsItWas, setLeavingAsItWas] = useState(false);
  const judgingEndsWithNextRead = useRef(false);      // recorded or left as it was: over once the stored state is read
  // The confirmation the result read rests on. The same one read again (an analysis, other evidence) does not interrupt
  // him; another one, or none any more, does.
  const confirmationRead = isDisEvaluated(dis)
    ? [dis.segmentation_review?.current_mask_sha256, dis.segmentation_review?.reviewed_at,
      ...(dis.typical_lesions ?? []).map(disLesionKey), 'none', ...(dis.regions_without_typical_lesion ?? [])].join('|')
    : '';
  useEffect(() => { setJudgingAgain(false); }, [confirmationRead, isOpen]);
  const disOk = isDisEvaluated(dis) && !disHeldForUnsavedChanges && !judgingAgain ? dis : null;
  const disPending = dis && !disOk ? dis : null;
  // Finding 8: every DIS request takes a ticket; only the reply of the latest request is shown.
  const disSeq = useRef(0);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  // Capture finding F10 (release 2026-10-25): from the click until the DIS state of the confirmed mask is read,
  // the card says what is happening instead of "No radiologist has confirmed this segmentation".
  const [confirmPhase, setConfirmPhase] = useState<null | 'recording' | 'refreshing'>(null);
  // Review of PR #69, B1/M3: the reasons a confirmation was refused because lesions are not drawn.
  const [confirmRefusal, setConfirmRefusal] = useState<string[] | null>(null);
  // Review of PR #69, m1: the classified mask could not be reloaded — the view may show the mask from before.
  const [maskReloadFailed, setMaskReloadFailed] = useState(false);
  // Review of PR #69, m5: the confirmation was recorded but the DIS result could not be read back yet.
  const [confirmedUnread, setConfirmedUnread] = useState(false);
  // Review of PR #69, B1 (1): the sidebar list caches are refreshed after a classification (no provider in some tests).
  const queryClient = useContext(QueryClientContext);
  // Second review of PR #68 (N1): the radiologist acknowledges the region corrections listed (exactly these).
  const [ackedCorrections, setAckedCorrections] = useState<string | null>(null);
  const pendingRegions = disPending && 'regions' in disPending ? disPending.regions ?? null : null;
  const correctionsDigest = pendingRegions?.correction_count ? pendingRegions.corrections_sha256 ?? null : null;
  // PRB-028 (RC-090): the lesions whose region comes from the geometric fallback, checked one by one (a tick each);
  // the confirmation sends the digest of the list only when every listed lesion is ticked. More lesions than the
  // list holds cannot be checked here (no Confirm).
  const geometricDigest = pendingRegions?.geometric_region_count ? pendingRegions.geometric_regions_sha256 ?? null : null;
  const geometricListed = pendingRegions?.geometric_regions ?? [];
  const geometricTooMany = (pendingRegions?.geometric_region_count ?? 0) > geometricListed.length;
  // Review of PR #74: a tick is keyed by the lesion's first voxel AND its region (m5) — and the ticks are cleared when
  // the served list changes; a tick can be given only while THIS segmentation is open and drawn in the standard view,
  // after its "open slice" was pressed (m2); ticks and opened slices are cleared when the segmentation is closed or
  // another one is opened. A tick is the radiologist's statement; it cannot prove the slice was read (RMF-001, RC-090).
  const geometricKey = (g: DISGeometricRegion) => `${g.first_voxel.join(',')}:${g.region}`;
  const [checkedGeometric, setCheckedGeometric] = useState<ReadonlySet<string>>(new Set());
  const [openedGeometric, setOpenedGeometric] = useState<ReadonlySet<string>>(new Set());
  const drawnOnScreen = useSegmentationStore((s) => s.overlayOnScreen) === segmentationId;
  const ticksAllowed = isOpen && drawnOnScreen;
  useEffect(() => { setCheckedGeometric(new Set()); setOpenedGeometric(new Set()); }, [geometricDigest]);
  useEffect(() => {
    if (!isOpen) { setCheckedGeometric(new Set()); setOpenedGeometric(new Set()); }
  }, [isOpen]);
  const allGeometricChecked = !geometricDigest
    || (!geometricTooMany && geometricListed.every((g) => checkedGeometric.has(geometricKey(g))));
  // PRB-040 (RC-169): DIS counts only the lesions the radiologist judges typical of multiple sclerosis, one by one. The
  // lesions that can count are listed by region: a tick each, live only after its slice was opened, and one statement per
  // region that none of them is typical. Nothing is ticked beforehand and nothing ticks several at once. Confirm stays
  // off until every such region has a typical lesion or that statement, never both. All of it is cleared when the saved
  // mask or the list changes, and when the segmentation is closed or another one is opened (as the geometric ticks).
  const [typicalTicks, setTypicalTicks] = useState<ReadonlySet<string>>(new Set());
  const [openedToJudge, setOpenedToJudge] = useState<ReadonlySet<string>>(new Set());
  const [noneTypical, setNoneTypical] = useState<ReadonlySet<number>>(new Set());
  const judgeAllowed = ticksAllowed && !hasUnsavedMaskChanges;      // the list is that of the saved mask
  const judgement = useMemo(() => {
    const regions = (pendingRegions?.dis_lesion_counts ?? []).filter((c) => c.count > 0).map((c) => {
      const lesions = (pendingRegions?.dis_lesions ?? []).filter((les) => les.region === c.region);
      return { ...c, lesions, typical: lesions.filter((les) => typicalTicks.has(disLesionKey(les))),
        none: noneTypical.has(c.region) };
    });
    return { regions, complete: regions.every((r) => (r.typical.length > 0) !== r.none) };
  }, [pendingRegions, typicalTicks, noneTypical]);
  const maskOfList = disPending && 'segmentation_review' in disPending
    ? disPending.segmentation_review?.current_mask_sha256 ?? '' : '';
  const judgedList = [maskOfList, ...(pendingRegions?.dis_lesions ?? []).map(disLesionKey)].join('|');
  useEffect(() => {
    setTypicalTicks(new Set());
    setOpenedToJudge(new Set());
    setNoneTypical(new Set());
  }, [judgedList, isOpen]);
  const lesionText = useCallback((les: DISCountableLesion) => {
    const v = { n: les.lesion ?? '-', slice: les.slice + 1, voxels: les.voxels };
    return fill(t('disReview.judgeLesion', { defaultValue: 'Lesion {{n}} (slice {{slice}}, {{voxels}} voxels)', ...v }), v);
  }, [t]);
  // One region of a judgement in words, the same in the confirm dialog and in the result: how many of the lesions that
  // can count are counted, and which lesions he judged typical — or that none is, or that no lesion can count.
  const judgedText = useCallback(
    (region: string, typical: ReadonlyArray<DISCountableLesion>, counted: number, count: number) => {
      const v = { region: regionText(t, region), n: counted, count, lesions: typical.map(lesionText).join(', ') };
      if (count === 0) return fill(t('disReview.judgedNothing', { defaultValue: '{{region}}: no lesion that can count', ...v }), v);
      return typical.length > 0
        ? fill(t('disReview.judgedTypical', { defaultValue: '{{region}} ({{n}} of {{count}} that can count): {{lesions}}', ...v }), v)
        : fill(t('disReview.judgedNone', { defaultValue: '{{region}} (0 of {{count}} that can count): none is typical', ...v }), v);
    }, [t, lesionText]);
  // Third review of PR #68 (m-1): every list names a lesion as the lesion table does (its number and the slice its row
  // opens); a component below the lesion-size floor, which the table leaves out, is a "small component".
  const geometricText = useCallback((g: DISGeometricRegion) => {
    const v = { n: g.lesion, slice: g.slice + 1, voxels: g.voxels, region: regionText(t, g.region_name) };
    return g.small_component
      ? fill(t('disReview.geometricSmallComponentItem', { defaultValue: 'Small component ({{voxels}} voxels, slice {{slice}}): {{region}}', ...v }), v)
      : fill(t('disReview.geometricRegionItem', { defaultValue: 'Lesion {{n}} (slice {{slice}}, {{voxels}} voxels): {{region}}', ...v }), v);
  }, [t]);
  const correctionText = useCallback((c: DISRegionCorrection) => {
    const v = { n: c.lesion, slice: c.slice + 1, voxels: c.voxels, from: regionText(t, c.classified_region_name), to: regionText(t, c.current_region_name) };
    return c.small_component
      ? fill(t('disReview.smallComponentCorrection', { defaultValue: 'Small component ({{voxels}} voxels, slice {{slice}}): {{from}} → {{to}}', ...v }), v)
      : fill(t('disReview.correctionItem', { defaultValue: 'Lesion {{n}} (slice {{slice}}, {{voxels}} voxels): {{from}} → {{to}}', ...v }), v);
  }, [t]);
  const partText = useCallback((p: DISLesionPart) => {
    const v = { n: p.lesion, slice: p.slice + 1, voxels: p.voxels, label: regionText(t, p.label_name) };
    return p.small_component
      ? fill(t('disReview.smallComponentPart', { defaultValue: 'Small component ({{voxels}} voxels, slice {{slice}}): {{label}}', ...v }), v)
      : fill(t('disReview.lesionPart', { defaultValue: 'Lesion {{n}} (slice {{slice}}, {{voxels}} voxels): {{label}}', ...v }), v);
  }, [t]);
  const [classification, setClassification] = useState<RegionClassificationResult | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [isClassifying, setIsClassifying] = useState(false);
  // RC-170 (PRB-042): also a classification asked for before this panel was closed and opened again. A second one ended
  // the pause of the drawing while the first still ran.
  const classifiedNow = useSegmentationStore((s) => s.drawingPausedOn.includes(segmentationId));
  const classifying = isClassifying || classifiedNow;
  const [error, setError] = useState<string | null>(null);
  const [expanded, setExpanded] = useState(false);
  const [highlightedLesion, setHighlightedLesion] = useState<number | null>(null);
  const [classifyMethod, setClassifyMethod] = useState<ClassificationMethod>('auto');
  const [lesionAnnotations, setLesionAnnotations] = useState<Record<number, Partial<LesionAnnotation>>>({});
  const [cvsSummary, setCvsSummary] = useState<CVSSummary | null>(null);
  const [prlSummary, setPrlSummary] = useState<PRLSummary | null>(null);
  const annotationDebounceRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  // RC-160 (PRB-037 item 15): the CVS / PRL readings as last stored, and as chosen now (read when the save runs). A save
  // that fails puts the drop-downs back to the stored values and says so — it failed silently, the drop-down kept
  // showing a reading that was never recorded.
  // RC-171 (PRB-043): what is chosen here and not stored yet is kept apart, for the lesions of the table it was chosen
  // on: only that is sent (every reading was, and all were then signed by whoever changed one).
  const storedAnnotationsRef = useRef<Record<number, Partial<LesionAnnotation>>>({});
  const chosenAnnotationsRef = useRef<Record<number, Partial<LesionAnnotation>>>({});
  const chosenOnLesionsRef = useRef<string | undefined>(undefined);
  const [annotationError, setAnnotationError] = useState<string | null>(null);
  const [readingsWaiting, setReadingsWaiting] = useState(0);
  // McDonald 2024 external evidence the brain MRI can't supply (spinal cord /
  // optic nerve) + supportive specificity markers. A checked box = present (true);
  // unchecked = not provided. Changing it re-queries the DIS endpoint.
  const [disEvidence, setDisEvidence] = useState<DISExternalEvidence>({});
  const disEvidenceRef = useRef<DISExternalEvidence>(disEvidence);      // what the next reading of the DIS state carries
  const disEvidenceShown = useRef<DISExternalEvidence>(disEvidence);    // what the result on screen was read with
  const [disEvidenceLoading, setDisEvidenceLoading] = useState(false);

  // PRB-003 (RC-070; review of PR #68, finding 8): the only way the panel reads the DIS state; a reply that
  // arrives after a newer request was made is dropped, so an old "met" can never replace a newer state.
  // PRB-040: every reading carries the evidence marked on screen (after a confirmation or an analysis the result came
  // back without it, with the boxes still ticked); when the latest reading fails, the boxes go back to what the result on
  // screen was read with.
  const fetchDis = useCallback(
    async () => {
      const ticket = ++disSeq.current;
      const evidence = disEvidenceRef.current;
      try {
        const r = Object.values(evidence).some((v) => v !== undefined)
          ? await segmentationAPI.getDISAssessment(segmentationId, evidence)
          : await segmentationAPI.getDISAssessment(segmentationId);
        if (ticket === disSeq.current) setDis(r);
        if (ticket === disSeq.current) disEvidenceShown.current = evidence;
        if (ticket === disSeq.current && judgingEndsWithNextRead.current) {
          judgingEndsWithNextRead.current = false;
          setJudgingAgain(false);
        }
        return r;
      } catch (e) {
        if (ticket === disSeq.current) {
          disEvidenceRef.current = disEvidenceShown.current;
          setDisEvidence(disEvidenceShown.current);
        }
        throw e;
      }
    },
    [segmentationId],
  );

  const applyDisEvidence = useCallback(
    async (next: DISExternalEvidence) => {
      const notRead = t('disReview.notRead', DIS_NOT_READ_EN);
      disEvidenceRef.current = next;
      setDisEvidence(next);
      setDisEvidenceLoading(true);
      const reading = fetchDis();
      const ticket = disSeq.current;
      try {
        await reading;
        setError((shown) => (shown === notRead ? null : shown));
      } catch (e) {
        console.error('[LesionDashboard] DIS re-eval failed:', e);
        if (ticket === disSeq.current) setError(notRead);      // a newer reading says itself how it went
      } finally {
        setDisEvidenceLoading(false);
      }
    },
    [fetchDis, t],
  );

  // PRB-040: "leave it as it was" shows what is stored NOW, never the result kept in memory: a confirmation that gave an
  // error may have been recorded, or somebody else may have judged meanwhile. Until it is read, no result is shown.
  const leaveAsItWas = useCallback(async () => {
    setConfirmError(null);
    setConfirmRefusal(null);
    setLeavingAsItWas(true);
    judgingEndsWithNextRead.current = true;
    try {
      await fetchDis();
    } catch (e) {
      console.error('[LesionDashboard] the stored DIS result could not be read:', e);
      judgingEndsWithNextRead.current = false;
      setConfirmError(t('disReview.notRead', DIS_NOT_READ_EN));
    } finally {
      setLeavingAsItWas(false);
    }
  }, [fetchDis, t]);

  const toggleDisEvidence = useCallback(
    (key: keyof DISExternalEvidence) =>
      applyDisEvidence({ ...disEvidence, [key]: disEvidence[key] ? undefined : true }),
    [disEvidence, applyDisEvidence],
  );

  const drawReadings = useCallback(() => {
    const shown = { ...storedAnnotationsRef.current };
    for (const [id, chosen] of Object.entries(chosenAnnotationsRef.current)) {
      shown[Number(id)] = { ...shown[Number(id)], ...chosen };
    }
    setLesionAnnotations(shown);
  }, []);

  /** RC-171: the readings the server says are stored, with the numbers of the table on screen. */
  const showStoredReadings = useCallback((from: Pick<SegmentationAnalysisData,
    'lesion_annotations' | 'cvs_summary' | 'prl_summary' | 'readings_waiting'>) => {
    storedAnnotationsRef.current = Object.fromEntries((from.lesion_annotations ?? []).map((a) => [a.lesion_id, a]));
    setCvsSummary(from.cvs_summary ?? null);
    setPrlSummary(from.prl_summary ?? null);
    setReadingsWaiting(from.readings_waiting ?? 0);
    drawReadings();
  }, [drawReadings]);

  // Auto-populate from persisted analysis_data
  useEffect(() => {
    // Review of PR #69, M1: only the data of THIS dashboard's segmentation — never the open segmentation of another.
    const cached = currentSegmentation?.segmentation_id === segmentationId
      ? currentSegmentation?.metadata?.analysis_data
      : null;
    if (!cached) {
      setAnalysis(null);
      setDis(null);
      setClassification(null);
      setExpanded(false);
      showStoredReadings({});
      return;
    }
    // RC-171: as a whole. Readings numbered by one classification, beside the table of another, are on other lesions.
    setAnalysis(cached.lesion_analysis ?? null);
    if (cached.lesion_analysis) setExpanded(true);
    // PRB-003 (RC-070): a DIS block stored in the metadata is never shown (see the effect below).
    setClassification(cached.classification ?? null);
    showStoredReadings(cached);
  }, [segmentationId, currentSegmentation?.segmentation_id, currentSegmentation?.metadata?.analysis_data, showStoredReadings]);

  // PRB-003 (RC-070): read the DIS state from the gated route whenever a segmentation with stored analysis is
  // opened or its mask is saved again (modified_at) — never from the stored metadata.
  const refreshDis = useCallback(async () => {
    try {
      await fetchDis();
    } catch (e) {
      console.error('[LesionDashboard] DIS state could not be read:', e);
      setDis(null);
    }
  }, [fetchDis]);

  const modifiedAt = currentSegmentation?.metadata?.modified_at;
  useEffect(() => {
    disSeq.current += 1;   // a reply for the previous segmentation or mask is dropped
    setDis(null);
    const stored = useSegmentationStore.getState().currentSegmentation?.metadata?.analysis_data;
    if (stored?.lesion_analysis || stored?.classification) void refreshDis();
  }, [segmentationId, modifiedAt, refreshDis]);

  // RC-047 / RC-071: after the mask changed on the server (region classification), re-read the review
  // records so the AI draft banner and the store never show a confirmation the server has voided.
  const refreshReviewRecords = useCallback(async () => {
    try {
      const fresh = await segmentationAPI.getSegmentation(segmentationId);
      const store = useSegmentationStore.getState();
      const cur = store.currentSegmentation;
      if (cur && cur.segmentation_id === segmentationId) {
        store.setCurrentSegmentation({
          ...cur,
          metadata: {
            ...cur.metadata,
            ai_provenance: fresh.metadata?.ai_provenance ?? null,
            clinician_review: fresh.metadata?.clinician_review ?? null,
          },
        });
      }
      if (store.activeSegmentation && store.activeSegmentation.id === segmentationId) {
        store.setActiveSegmentation({ ...store.activeSegmentation, ai_provenance: fresh.metadata?.ai_provenance ?? null });
      }
    } catch (e) {
      console.error('[LesionDashboard] review records could not be re-read:', e);
    }
  }, [segmentationId]);

  // After a save (or a discard) the DIS state is read again: saving a changed mask voids a confirmation. (The readings,
  // the classification and the table: `useSegmentationData`, also with this panel closed; RC-171.)
  const hadUnsavedChanges = useRef(hasUnsavedMaskChanges);
  useEffect(() => {
    if (isOpen && hadUnsavedChanges.current && !hasUnsavedMaskChanges && dis) void refreshDis();
    hadUnsavedChanges.current = hasUnsavedMaskChanges;
  }, [isOpen, hasUnsavedMaskChanges, dis, refreshDis]);

  // Capture finding F09 (release 2026-10-25): the region classification removes lesion components below the minimum
  // lesion size from the mask; the classification card, the DIS card and the confirm dialog say how many and why.
  // Review of PR #69, M1: the classification card shows this dashboard's own classification result; the DIS card and
  // the confirm dialog take the removal from the server's DIS state of THIS segmentation, which carries it only while
  // the classification record describes the current lesions.
  const removedValsOf = (r: RemovedSmallComponents | null | undefined) => (r && r.components > 0
    ? { components: r.components, voxels: r.voxels, volume: Number(r.volume_mm3.toFixed(1)), min: r.min_lesion_volume_mm3 }
    : null);
  const removedVals = removedValsOf(classification?.removed_small_components);
  const confirmRemovedVals = removedValsOf(pendingRegions?.removed_small_components);
  const removedText = removedVals
    ? fill(t('classify.removedComponents', { defaultValue: 'The region classification removed {{components}} lesion component(s) smaller than {{min}} mm³ from the mask ({{voxels}} voxels, {{volume}} mm³): they are below the minimum lesion size and are not classified. Check that none was a lesion before confirming.', ...removedVals }), removedVals)
    : null;
  const confirmRemovedText = confirmRemovedVals
    ? fill(t('disReview.removedComponents', { defaultValue: 'Before confirming: the region classification removed {{components}} lesion component(s) smaller than {{min}} mm³ ({{voxels}} voxels) from this mask; the confirmation applies to the mask without them.', ...confirmRemovedVals }), confirmRemovedVals)
    : null;

  // RC-071: a radiologist confirms a segmentation without AI provenance, for the exact saved mask.
  const confirmSegmentation = useCallback(async () => {
    const state = useSegmentationStore.getState();
    // Finding 7: the digest is that of the OPEN mask — never confirm another segmentation with it.
    if (state.hasUnsavedMaskChanges || state.currentSegmentation?.segmentation_id !== segmentationId) return;
    // N1: region corrections by hand are listed in the dialog and must have been acknowledged in the card.
    if (correctionsDigest && ackedCorrections !== correctionsDigest) return;
    // PRB-028: every geometric-fallback region listed must have been ticked (and all of them listed).
    if (geometricDigest && !allGeometricChecked) return;
    // PRB-040: in every region with lesions that can count, a lesion marked typical or the statement that none is.
    if (!judgement.complete) return;
    // Release 2026-10-25 (review of PR #69, B1/M3; final check, R1/R2): the browser refuses the confirmation, before
    // any dialog or request, unless the standard 2D view on screen draws this segmentation (segmentation mode on),
    // and every value present in the open mask has a label there, visible and not too faint — on a classified
    // segmentation the label stored on the server for it, same name and colour — with the overlay on and the lesion
    // opacity above the visible minimum; PRB-030: over an image on the mask's grid; PRB-031: with no layer drawn under
    // the lesions above 30 %. The shared check (utils/confirmDrawCheck.ts, also the AI-draft review's). The server
    // checks the drawn label table (`drawn_labels_sha256`) and the image under the mask (`displayed_image_file_id`).
    setConfirmRefusal(null);
    const { problems: undrawn, drawnLabels, displayedImageFileId } = confirmDrawCheck(
      segmentationId, pendingRegions?.classified ? (pendingRegions.stored_labels ?? null) : undefined);
    if (maskReloadFailed || undrawn === null || undrawn.length > 0) {
      setConfirmRefusal([
        ...(maskReloadFailed ? [t('disReview.reloadFailedRefusal', 'The classified mask could not be reloaded: the view may show the mask from before the classification. Reopen the segmentation.')] : []),
        ...(undrawn === null || undrawn.length > 0 ? undrawnText(t, undrawn) : []),
      ]);
      return;
    }
    const listed = (pendingRegions?.corrections ?? []).map(correctionText);
    const question = t(
      'disReview.confirmQuestion',
      'Confirm that you have checked every lesion and its region on every slice of this saved segmentation? Your name, the time and the exact saved mask will be recorded; any later change of the mask cancels this confirmation.',
    );
    const correctionsText = (
      correctionsDigest
        ? `${question}\n\n${fill(t('disReview.confirmCorrections', {
          defaultValue: 'You also confirm these {{count}} region correction(s) made by hand after the region classification:',
          count: pendingRegions?.correction_count ?? listed.length,
        }), {
          defaultValue: 'You also confirm these {{count}} region correction(s) made by hand after the region classification:',
          count: pendingRegions?.correction_count ?? listed.length,
        })}\n${listed.join('\n')}`
        : question
    );
    // PRB-028: the per-lesion check of the geometric-fallback regions is named in the dialog too.
    const geometricVals = { count: pendingRegions?.geometric_region_count ?? geometricListed.length };
    const checkedText = geometricDigest
      ? `${correctionsText}\n\n${fill(t('disReview.confirmGeometric', { defaultValue: 'You also confirm that you checked the region of each of these {{count}} lesions one by one (geometric fallback: coordinate rules, not anatomy).', ...geometricVals }), geometricVals)}`
      : correctionsText;
    // PRB-040: what he declares typical, region by region, is named in the dialog too.
    const dialogText = judgement.regions.length > 0
      ? `${checkedText}\n\n${t('disReview.confirmJudgement', 'You also declare which lesions are typical of multiple sclerosis; only these count toward dissemination in space:')}\n${
        judgement.regions.map((r) => judgedText(r.region_name, r.typical, r.typical.length, r.count)).join('\n')}`
      : checkedText;
    // F09: the components the classification removed are named in the dialog too.
    const ok = window.confirm(confirmRemovedText ? `${dialogText}\n\n${confirmRemovedText}` : dialogText);
    if (!ok) return;
    setConfirmBusy(true);
    setConfirmError(null);
    setConfirmPhase('recording');
    try {
      const digest = await useSegmentationStore.getState().maskDigestCallback?.();
      if (!digest) {
        throw new Error(t('disReview.maskUnreadable', 'The open mask could not be read; reload the segmentation and try again.'));
      }
      const review = await segmentationAPI.confirmSegmentationReview(segmentationId, digest, correctionsDigest ?? null,
        drawnLabels, { geometricRegionsReviewedSha256: geometricDigest, displayedImageFileId,
          typicalLesions: judgement.regions.flatMap((r) => r.typical.map((les) => les.first_voxel)),
          regionsWithoutTypicalLesion: judgement.regions.filter((r) => r.none).map((r) => r.region) });
      const store = useSegmentationStore.getState();
      const cur = store.currentSegmentation;
      if (cur && cur.segmentation_id === segmentationId) {
        store.setCurrentSegmentation({ ...cur, metadata: { ...cur.metadata, clinician_review: review } });
      }
      // F10: recorded — the card says so until the DIS state of the confirmed mask is read (one request, awaited).
      setConfirmPhase('refreshing');
      judgingEndsWithNextRead.current = true;      // also when it is the judgement that was already stored
      try {
        await fetchDis();
      } catch (refreshError) {
        console.error('[LesionDashboard] DIS state could not be read after the confirmation:', refreshError);
        // Review of PR #69, m5: the card says the confirmation was recorded (never "not confirmed") and offers no
        // second confirmation until the next successful read.
        setConfirmedUnread(true);
      }
    } catch (e: any) {
      // The server's reason (409: classification missing, lesions without one region, corrections not acknowledged).
      setConfirmError(e?.response?.data?.error?.message || e?.response?.data?.detail || e?.message || String(e));
      // PRB-040: without an answer it may have been recorded all the same: what is stored is read again.
      void fetchDis().catch((readError) => {
        console.error('[LesionDashboard] DIS state could not be read after a confirmation with an error:', readError);
      });
    } finally {
      setConfirmBusy(false);
      setConfirmPhase(null);
    }
  }, [segmentationId, fetchDis, t, correctionsDigest, ackedCorrections, pendingRegions, correctionText, confirmRemovedText,
      maskReloadFailed, geometricDigest, allGeometricChecked, geometricListed.length, judgement, judgedText]);

  // m5: a new DIS state ends the "recorded, not read" state; m1: another opened segmentation ends the reload failure.
  useEffect(() => { setConfirmedUnread(false); }, [dis]);
  useEffect(() => { setMaskReloadFailed(false); }, [currentSegmentation?.segmentation_id]);

  // Stale check: mask was edited after analysis was computed. RC-160 (PRB-037 item 7): the save now updates
  // `modified_at` of the open segmentation (it did not, so a saved edit never marked the table outdated), and the
  // table is outdated as long as the open mask has strokes not saved (the table is of the saved mask).
  const savedAfterAnalysis = !!(
    analysis &&
    currentSegmentation?.metadata?.modified_at &&
    currentSegmentation?.metadata?.analysis_data?.analysis_mask_modified_at &&
    currentSegmentation.metadata.modified_at !== currentSegmentation.metadata.analysis_data.analysis_mask_modified_at
  );
  const outdatedByUnsavedEdits = !!analysis && isOpen && hasUnsavedMaskChanges;
  const isAnalysisStale = savedAfterAnalysis || outdatedByUnsavedEdits;

  // Helper: patch Zustand currentSegmentation with updated analysis_data. RC-171: the time of the analysed mask goes with a
  // new analysis only, and is the one the mask had when it was asked for (a stored reading removed the "Outdated" mark).
  const openMaskTime = useCallback(() => {
    const cur = useSegmentationStore.getState().currentSegmentation;
    return cur?.segmentation_id === segmentationId ? cur.metadata?.modified_at : undefined;
  }, [segmentationId]);
  const patchAnalysisData = useCallback((patch: Record<string, unknown>, analysedMaskTime?: string) => {
    const store = useSegmentationStore.getState();
    const cur = store.currentSegmentation;
    // Review of PR #69, M1: never write this dashboard's results into another (open) segmentation.
    if (!cur || cur.segmentation_id !== segmentationId) return;
    store.setCurrentSegmentation({
      ...cur,
      metadata: {
        ...cur.metadata,
        analysis_data: {
          ...(cur.metadata?.analysis_data || {}),
          ...patch,
          ...(patch.lesion_analysis ? { analysis_mask_modified_at: analysedMaskTime } : {}),
        },
      },
    });
  }, [segmentationId]);

  const handleAnalyze = useCallback(async () => {
    setIsLoading(true);
    setError(null);
    try {
      const maskTime = openMaskTime();
      const [analysisResult] = await Promise.all([
        segmentationAPI.analyzeLesions(segmentationId),
        fetchDis(),
      ]);
      setAnalysis(analysisResult);
      setExpanded(true);
      patchAnalysisData({ lesion_analysis: analysisResult }, maskTime);
    } catch (err) {
      setError(messageFromRequestError(err));
    } finally {
      setIsLoading(false);
    }
  }, [segmentationId, patchAnalysisData, openMaskTime, fetchDis]);

  /** Store the readings chosen and not stored yet. RC-160: a failed save is shown and undone on screen.
   *  `putAside` (RC-171): the ones that wait end too, signed by this reader; they stay in the history. */
  const storeChosenReadings = useCallback(async (putAside = false) => {
    if (annotationDebounceRef.current) clearTimeout(annotationDebounceRef.current);
    annotationDebounceRef.current = null;
    const chosen = Object.values(chosenAnnotationsRef.current);
    if (!chosen.length && !putAside) return;
    const onLesions = chosen.length ? chosenOnLesionsRef.current : classification?.classified_lesion_footprint_sha256;
    chosenAnnotationsRef.current = {};      // what is chosen while this is being stored goes with the next one
    try {
      const result = putAside
        ? await segmentationAPI.annotateLesions(segmentationId, chosen, onLesions, true)
        : await segmentationAPI.annotateLesions(segmentationId, chosen, onLesions);
      const stored = { lesion_annotations: result.lesion_annotations, cvs_summary: result.cvs_summary,
        prl_summary: result.prl_summary, readings_waiting: result.readings_waiting ?? 0 };
      showStoredReadings(stored);
      patchAnalysisData(stored);
    } catch (err: any) {
      console.error('[LesionDashboard] Failed to save annotations:', err?.message || err);
      // RC-160: back to what is stored, and said so (with the server's reason when it gave one)
      drawReadings();
      const reason = err?.response?.data?.detail || err?.response?.data?.error?.message || err?.message || '';
      setAnnotationError(err?.response?.status === 409
        ? t('lesions.readingsOfOtherLesions', 'The CVS / PRL reading was not saved: the lesions changed after this table was made, so its numbers are no longer theirs. Classify the regions again, then enter the reading.')
        : `${t('lesions.annotationSaveFailed',
          'The CVS / PRL reading was not saved; the previous values are shown again.')}${reason ? ` (${reason})` : ''}`);
    }
  }, [segmentationId, classification, patchAnalysisData, showStoredReadings, drawReadings, t]);

  const handleClassifyRegions = useCallback(async () => {
    // Review of PR #69, m2: only the open segmentation without unsaved changes (it reloads the open mask).
    const st = useSegmentationStore.getState();
    if (st.currentSegmentation?.segmentation_id !== segmentationId || st.hasUnsavedMaskChanges) return;
    if (st.drawingPausedOn.includes(segmentationId)) return;      // RC-170: one at a time
    setIsClassifying(true);
    setError(null);
    // RC-170 (PRB-042): the mask the server makes from this one replaces it here. Nothing is drawn until then: a stroke made
    // meanwhile was replaced with the rest, and the mask was shown as saved.
    st.setDrawingPaused(segmentationId, true);
    try {
      await storeChosenReadings();      // RC-171: chosen a moment ago, on the lesions of the table on screen
      const result = await segmentationAPI.classifyRegions(segmentationId, {
        method: classifyMethod,
      });
      setClassification(result);
      showStoredReadings(result);       // RC-171: the numbers of the lesions may have moved
      patchAnalysisData({
        classification: result,
        lesion_annotations: result.lesion_annotations,
        cvs_summary: result.cvs_summary,
        prl_summary: result.prl_summary,
        readings_waiting: result.readings_waiting,
      });
      // Review of PR #69, B1 (1): the sidebar list (and the per-file lists) were fetched before the classification;
      // they are refreshed so that no later open uses the labels from before it.
      void queryClient?.invalidateQueries({ queryKey: ['segmentations'] });

      // Capture finding F08 (release 2026-10-25): the 2D canvas draws from activeSegmentation.labels. The labels the
      // server stored with the classified mask reach it (and currentSegmentation), every region visible, BEFORE the
      // mask is reloaded. Before, only currentSegmentation was updated, after the reload: lesions labelled 2-4 were not
      // drawn until the study was reopened. (NiiVue's opt-in 2D view and the 3D view do not use the label table: they
      // load the overlay once per segmentation with a fixed colormap and are not reloaded after a classification —
      // review of PR #69, m3; left to PR #71, which rewrites them.)
      if (result.labels_updated) {
        useSegmentationStore.getState().applyServerLabels(segmentationId, result.labels ?? MAGNIMS_LESION_LABELS);
      }

      if (result.mask_updated) {
        // Review of PR #69, m1: a failed reload is shown and blocks the confirmation until the segmentation is reopened.
        // RC-170: another segmentation opened meanwhile is not reloaded (its unsaved strokes would be lost).
        const stillOpen = useSegmentationStore.getState().currentSegmentation?.segmentation_id === segmentationId;
        const reloaded = stillOpen ? await reloadMaskCallback?.() : undefined;
        if (reloaded === false) {
          setMaskReloadFailed(true);
          setError(t('classify.reloadFailed', 'The classified mask could not be reloaded: the view may show the mask from before the classification. Reopen the segmentation before checking or confirming it.'));
        } else {
          setMaskReloadFailed(false);
        }
        onMaskUpdated?.();
        // The region labels changed the mask: any confirmation of the previous mask was voided (RC-047/RC-071).
        await refreshReviewRecords();
      }
      useSegmentationStore.getState().setDrawingPaused(segmentationId, false);

      const maskTime = openMaskTime();
      const [analysisResult] = await Promise.all([
        segmentationAPI.analyzeLesions(segmentationId),
        fetchDis(),
      ]);
      setAnalysis(analysisResult);
      setExpanded(true);
      patchAnalysisData({ lesion_analysis: analysisResult }, maskTime);
    } catch (err: any) {
      setError(err?.response?.status === 409
        ? t('classify.savedMeanwhile', 'The segmentation was saved again while its regions were being classified. What was saved is kept and nothing was classified. Reopen the segmentation, then classify the regions again.')
        : messageFromRequestError(err));
    } finally {
      useSegmentationStore.getState().setDrawingPaused(segmentationId, false);
      setIsClassifying(false);
    }
  }, [segmentationId, classifyMethod, onMaskUpdated, reloadMaskCallback, patchAnalysisData, openMaskTime, refreshReviewRecords,
      fetchDis, queryClient, storeChosenReadings, showStoredReadings, t]);

  const handleLesionClick = useCallback((lesion: LesionInfo) => {
    const current = useSegmentationStore.getState().selectedLesion;
    if (current && current.id === lesion.id) {
      setHighlightedLesion(null);
      useSegmentationStore.getState().setSelectedLesion(null);
      return;
    }
    setHighlightedLesion(lesion.id);
    onNavigateToSlice?.(Math.round(lesion.centroid.z));
    useSegmentationStore.getState().setSelectedLesion(lesion);
  }, [onNavigateToSlice]);

  // RC-171 (PRB-043): one lesion has ONE number in this panel, the one of the Lesion Table and of the DIS card. The table of
  // the classification showed its own (order of appearance) beside the drop-downs of the readings, so lesion 3 there was not
  // lesion 3 above; that number is only sent back with a reading.
  const rowOf = useMemo(() => rowsOfLesionTable(classification?.lesions, analysis?.lesions), [classification, analysis]);
  const showClassifiedLesion = useCallback((lesion: ClassifiedLesion) => {
    const row = rowOf.get(lesion.lesion_id);
    if (row) handleLesionClick(row);
    else if (lesion.centroid) onNavigateToSlice?.(Math.round(lesion.centroid.z));
  }, [rowOf, handleLesionClick, onNavigateToSlice]);

  const handleExportCSV = useCallback(() => {
    if (!analysis) return;
    const headers = ['#', 'Region', 'Volume (mm\u00b3)', 'Volume (mL)', 'Size', 'Centroid Z', 'Centroid Y', 'Centroid X'];
    const quote = (v: string | number) => typeof v === 'string' && v.includes(',') ? `"${v}"` : String(v);
    const rows = analysis.lesions.map((l) => [
      l.id, l.region, l.volume_mm3, l.volume_ml, l.size_category,
      l.centroid.z, l.centroid.y, l.centroid.x,
    ]);
    const csv = [headers.join(','), ...rows.map((r) => r.map(quote).join(','))].join('\n');
    const blob = new Blob([csv], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `lesion_analysis_${segmentationId}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }, [analysis, segmentationId]);

  /** Save CVS/PRL annotation change (debounced 1s): only the field changed, for the lesions of this table (RC-171). */
  const handleAnnotationChange = useCallback((
    lesionId: number,
    field: 'cvs_status' | 'prl_status',
    value: string | null,
  ) => {
    chosenAnnotationsRef.current = {
      ...chosenAnnotationsRef.current,
      [lesionId]: { ...chosenAnnotationsRef.current[lesionId], lesion_id: lesionId, [field]: value },
    };
    chosenOnLesionsRef.current = classification?.classified_lesion_footprint_sha256;
    drawReadings();
    setAnnotationError(null);
    if (annotationDebounceRef.current) clearTimeout(annotationDebounceRef.current);
    annotationDebounceRef.current = setTimeout(() => { void storeChosenReadings(); }, 1000);
  }, [classification, drawReadings, storeChosenReadings]);

  const maxRegionVol = analysis
    ? Math.max(...Object.values(analysis.regions).map((r) => r.total_volume_mm3), 1)
    : 1;

  return (
    <div style={{ background: '#161922', borderRadius: 8, padding: 12, display: 'flex', flexDirection: 'column', gap: 12 }}>
      {/* Header */}
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Activity className="w-4 h-4 text-amber-400" />
          <span className="text-sm font-semibold text-white">
            {t('lesions.title', 'Lesion Analysis')}
          </span>
        </div>
        <div className="flex items-center gap-1.5">
          {isAnalysisStale && (
            <span className="flex items-center gap-0.5 text-[9px] text-amber-400" data-testid="lesion-analysis-outdated"
                  title={outdatedByUnsavedEdits
                    ? t('lesions.outdatedUnsavedTip', 'The mask has edits that are not saved: this table is of the saved mask. Save, then analyse again.')
                    : t('lesions.outdatedTip', 'The mask was edited since this analysis. Analyse again.')}>
              <AlertCircle className="w-3 h-3" /> {t('lesions.outdated', 'Outdated')}
            </span>
          )}
          <button
            onClick={handleAnalyze}
            disabled={isLoading}
            className="px-2 py-1 bg-amber-600 hover:bg-amber-700 disabled:bg-gray-600 disabled:cursor-not-allowed rounded text-xs text-white transition-colors"
          >
            {isLoading ? (
              <Loader2 className="w-3 h-3 animate-spin" />
            ) : (
              t('lesions.analyze', 'Analyze')
            )}
          </button>
        </div>
      </div>

      {annotationError && (
        <div className="flex items-center gap-1 text-red-400 text-xs" role="alert" data-testid="lesion-annotation-error">
          <AlertCircle className="w-3 h-3" />
          <span>{annotationError}</span>
        </div>
      )}

      {error && (
        <div className="flex items-center gap-1 text-red-400 text-xs">
          <AlertCircle className="w-3 h-3" />
          <span>{error}</span>
        </div>
      )}

      {/* Reliability by slice thickness (CP-SLICE-THICKNESS-001, DRAFT, flag OFF) — placed
          before the lesion table so it is read with the list, not after it. */}
      {FEATURES.SLICE_THICKNESS_RELIABILITY && (
        <Suspense fallback={null}>
          <SliceThicknessReliabilityCard sourceFileId={sourceFileId} studyInstances={studyInstances} />
        </Suspense>
      )}

      {/* ================================================================ */}
      {/* LESION TABLE — Primary view, always visible when analysis exists */}
      {/* ================================================================ */}
      {analysis && analysis.lesions.length > 0 && !disOk && (
        <div
          className="flex items-start gap-1 text-[9px] text-amber-300 bg-amber-900/20 border border-amber-700/40 rounded px-1.5 py-1"
          role="note"
          data-testid="regions-not-confirmed"
        >
          <AlertTriangle className="w-3 h-3 flex-shrink-0 mt-px" aria-hidden="true" />
          <span>{t('disReview.regionsNotConfirmed', 'Regions not confirmed by a radiologist; not a DIS assessment.')}</span>
        </div>
      )}
      {analysis && analysis.lesions.length > 0 && (
        <div className="bg-gray-900/60 rounded-lg p-2.5 border border-gray-700/50">
          <div className="flex items-center justify-between mb-2">
            <span className="text-[11px] font-semibold text-white">
              {t('lesions.lesionTable', 'Lesion Table')}
            </span>
            <span className="text-[10px] text-gray-400 font-mono">
              {countText(t, 'lesions.count', analysis.total_count, '{{n}} lesion', '{{n}} lesions')} &middot; {analysis.total_burden_ml.toFixed(2)} mL
            </span>
          </div>
          <div className="max-h-72 overflow-y-auto">
            <table className="w-full text-[10px]">
              <thead className="sticky top-0 bg-gray-900/95 z-10">
                <tr className="text-gray-400 border-b border-gray-600">
                  <th className="text-left py-1 px-1.5">#</th>
                  <th className="text-left py-1 px-1.5">{t('lesions.region', 'Region')}</th>
                  <th className="text-right py-1 px-1.5">mm&sup3;</th>
                  <th className="text-right py-1 px-1.5">mL</th>
                  <th className="text-center py-1 px-1.5">{t('lesions.size', 'Size')}</th>
                </tr>
              </thead>
              <tbody>
                {analysis.lesions.map((lesion) => (
                  <tr
                    key={lesion.id}
                    onClick={() => handleLesionClick(lesion)}
                    className={`cursor-pointer border-b border-gray-800 transition-colors ${
                      highlightedLesion === lesion.id
                        ? 'bg-amber-900/40'
                        : 'hover:bg-gray-700/50'
                    }`}
                  >
                    <td className="py-1 px-1.5 text-gray-400">{lesion.id}</td>
                    <td className="py-1 px-1.5">
                      <span className="flex items-center gap-1">
                        <span className={`w-2 h-2 rounded-full ${REGION_COLORS[lesion.region] ?? 'bg-gray-500'}`} />
                        <span className="text-gray-200">{regionText(t, lesion.region)}</span>
                      </span>
                    </td>
                    <td className="py-1 px-1.5 text-right font-mono text-gray-300">
                      {lesion.volume_mm3.toLocaleString()}
                    </td>
                    <td className="py-1 px-1.5 text-right font-mono text-white font-medium">
                      {lesion.volume_ml.toFixed(3)}
                    </td>
                    <td className={`py-1 px-1.5 text-center font-medium ${sizeColor(lesion.size_category)}`}>
                      {lesion.size_category === 'small' ? 'S' : lesion.size_category === 'medium' ? 'M' : 'L'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ================================================================ */}
      {/* Auto-Classify Regions (MAGNIMS) */}
      {/* ================================================================ */}
      <div className="bg-gray-900/60 rounded-lg p-2 space-y-2 border border-gray-700/50">
        <div className="flex items-center gap-1.5">
          <MapPin className="w-3.5 h-3.5 text-cyan-400" />
          <span className="text-xs font-semibold text-white">
            {t('classify.title', 'MAGNIMS Region Classification')}
          </span>
        </div>
        <p className="text-[9px] text-gray-400 leading-relaxed">
          {t('classify.description',
            'Classify lesions into Periventricular, Juxtacortical, Infratentorial and Deep WM regions (MAGNIMS contact rule). The method used is shown with the result; verify every region before using it for DIS.'
          )}
        </p>

        {/* Method selector */}
        <div className="flex gap-1">
          {(['auto', 'msmask', 'geometric'] as const).map((m) => (
            <button
              key={m}
              onClick={() => setClassifyMethod(m)}
              className={`flex-1 px-1.5 py-1 rounded text-[10px] transition-colors ${
                classifyMethod === m
                  ? 'bg-cyan-600 text-white'
                  : 'bg-gray-700 text-gray-400 hover:bg-gray-600'
              }`}
            >
              {m === 'auto'
                ? t('classify.methodAuto', 'Auto')
                : m === 'msmask'
                ? t('classify.methodMSMask', 'MSMask')
                : t('classify.methodGeometric', 'Geometric')}
            </button>
          ))}
        </div>

        {!(isOpen && !hasUnsavedMaskChanges) && (
          <p className="text-[9px] text-amber-300" data-testid="classify-needs-open-saved">
            {t('classify.needsOpenSaved', 'Open this segmentation and save your changes to classify it: the classification works on the saved mask and reloads the open one.')}
          </p>
        )}
        <button
          onClick={handleClassifyRegions}
          disabled={classifying || !(isOpen && !hasUnsavedMaskChanges)}
          className="w-full flex items-center justify-center gap-1.5 px-2 py-1.5 bg-cyan-600 hover:bg-cyan-700 disabled:bg-gray-600 disabled:cursor-not-allowed rounded text-xs text-white font-medium transition-colors"
        >
          {classifying ? (
            <>
              <Loader2 className="w-3 h-3 animate-spin" />
              {t('classify.classifying', 'Classifying...')}
            </>
          ) : (
            <>
              <Zap className="w-3 h-3" />
              {t('classify.classify', 'Auto-Classify Regions')}
            </>
          )}
        </button>

        {classification && (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-[9px]">
              <span className="text-gray-400">
                {t('classify.method', 'Method')}: <span className="text-cyan-300 font-medium">{classification.method}</span>
              </span>
              <span className="text-gray-400">
                {classification.processing_time_ms}ms
              </span>
            </div>
            {classification.atlas_unavailable_reason && (
              <div
                className="flex items-start gap-1 text-[9px] text-amber-300 bg-amber-900/20 border border-amber-700/40 rounded px-1.5 py-1"
                role="alert"
                data-testid="atlas-unavailable"
              >
                <AlertTriangle className="w-3 h-3 flex-shrink-0 mt-px" aria-hidden="true" />
                <span>
                  {t('classify.atlasUnavailable', 'Atlas regions not used: this image is not in MNI space, so the geometric fallback (coordinate rules, not anatomical landmarks) was applied. Its regions often differ from the atlas: before the DIS confirmation each lesion\'s region must be checked (or corrected) one by one.')}
                </span>
              </div>
            )}
            {classification.atlas_error && (
              <div
                className="flex items-start gap-1 text-[9px] text-amber-300 bg-amber-900/20 border border-amber-700/40 rounded px-1.5 py-1"
                role="alert"
                data-testid="atlas-error"
              >
                <AlertTriangle className="w-3 h-3 flex-shrink-0 mt-px" aria-hidden="true" />
                <span>
                  {t('classify.atlasError', 'Atlas regions could not be computed (internal error), so the geometric fallback was applied. Before the DIS confirmation each lesion\'s region must be checked (or corrected) one by one.')}
                </span>
              </div>
            )}
            {classification.method === 'geometric' && !classification.atlas_unavailable_reason && !classification.atlas_error && (
              <div
                className="flex items-start gap-1 text-[9px] text-amber-300 bg-amber-900/20 border border-amber-700/40 rounded px-1.5 py-1"
                role="alert"
                data-testid="geometric-warning"
              >
                <AlertTriangle className="w-3 h-3 flex-shrink-0 mt-px" aria-hidden="true" />
                <span>
                  {t('classify.geometricWarning', 'Geometric heuristics: coordinate rules, not anatomical landmarks; their accuracy has not been measured and their regions often differ from the atlas. Before the DIS confirmation each lesion\'s region must be checked (or corrected) one by one.')}
                </span>
              </div>
            )}
            {/* PRB-041 (RC-151): the server says when it could not store the classified mask or its record. */}
            {(classification.durable === false || classification.regions_recorded === false) && (
              <div
                className="flex items-start gap-1 text-[9px] text-amber-300 bg-amber-900/20 border border-amber-700/40 rounded px-1.5 py-1"
                role="alert"
                data-testid="classification-not-stored"
              >
                <AlertTriangle className="w-3 h-3 flex-shrink-0 mt-px" aria-hidden="true" />
                <span>
                  {classification.durable === false
                    ? t('classify.maskNotStored', 'The classified segmentation was not saved: the server holds a temporary copy only. Classify the regions again before going on.')
                    : t('classify.recordNotStored', 'The segmentation with its regions is saved, but the record of the classification is not: if the server restarts, DIS is not evaluated until the regions are classified again.')}
                </span>
              </div>
            )}
            {removedText && (
              <div
                className="flex items-start gap-1 text-[9px] text-amber-300 bg-amber-900/20 border border-amber-700/40 rounded px-1.5 py-1"
                role="alert"
                data-testid="classification-removed-components"
              >
                <AlertTriangle className="w-3 h-3 flex-shrink-0 mt-px" aria-hidden="true" />
                <span>{removedText}</span>
              </div>
            )}
            <div className="flex flex-wrap gap-x-2 gap-y-1">
              {Object.entries(classification.classification_summary).map(([region, count]) => (
                <span key={region} className="flex items-center gap-1 text-[9px]">
                  <span className={`w-2 h-2 rounded-full ${REGION_COLORS[region] ?? 'bg-gray-500'}`} />
                  <span className={REGION_TEXT_COLORS[region] ?? 'text-gray-300'}>
                    {regionText(t, region)}: {count}
                  </span>
                </span>
              ))}
            </div>
            {classification.lesions.length > 0 && (
              <div className="text-[9px] text-gray-500" data-testid="classify-no-confidence">
                {t('classify.noConfidence', 'Regions follow a deterministic MAGNIMS rule; no per-lesion confidence is reported.')}
              </div>
            )}
          </div>
        )}
      </div>

      {/* DIS — McDonald 2024. PRB-003 (RC-070): "not evaluated" unless a radiologist confirmed this segmentation
          for its current mask; never met / not met, region presence or a topography count otherwise. */}
      {disPending ? (
        <div
          className="p-2 rounded-lg bg-amber-950/30 border border-amber-700/50 flex flex-col gap-1"
          role="status"
          data-testid="dis-not-evaluated"
        >
          <div className="flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" aria-hidden="true" />
            <span className="text-xs font-bold text-amber-200">
              {judgingAgain && !disHeldForUnsavedChanges
                ? t('disReview.judgeAgainTitle', 'DIS (brain MRI): judging the lesions again')
                : t('disReview.title', 'DIS (brain MRI): not evaluated')}
            </span>
          </div>
          <p className="text-[10px] text-amber-100 leading-snug">
            {t(
              'disReview.body',
              'Dissemination in space requires clinician review of the segmentation: it is evaluated only on a segmentation a radiologist has confirmed, lesion by lesion and region by region, for this exact saved mask, stating which lesions are typical of multiple sclerosis: only those count.',
            )}
          </p>
          {(() => {
            const reason = 'not_evaluated_reason' in disPending ? disPending.not_evaluated_reason : undefined;
            const source = 'segmentation_review' in disPending ? disPending.segmentation_review?.source : undefined;
            const lesionTool = 'information_for_safety' in disPending && !!disPending.information_for_safety;
            // Blocker 1: the confirmation is offered only once the regions are classified (and, for an AI draft,
            // after its own review); finding 7: only on the open segmentation.
            const confirmable = !disHeldForUnsavedChanges
              && (judgingAgain || reason === 'segmentation_not_confirmed' || reason === 'confirmation_outdated'
                || reason === 'lesions_not_judged'
                || reason === 'geometric_regions_not_reviewed');
            if (confirmedUnread) {
              return (
                <p className="text-[10px] text-amber-100" role="status" data-testid="dis-confirmed-unread">
                  {t('disReview.refreshFailed', 'Your confirmation was recorded, but the DIS result could not be read; press Analyze to read it again.')}
                </p>
              );
            }
            if (confirmPhase) {
              return (
                <p className="flex items-center gap-1 text-[10px] text-amber-100" role="status" aria-live="polite"
                   data-testid="dis-confirm-pending">
                  <Loader2 className="w-3 h-3 animate-spin shrink-0" aria-hidden="true" />
                  {confirmPhase === 'recording'
                    ? t('disReview.confirmRecording', 'Recording your confirmation…')
                    : t('disReview.confirmRefreshing', 'Confirmation recorded — reading the DIS result for the confirmed mask…')}
                </p>
              );
            }
            return (
              <>
                {disHeldForUnsavedChanges ? (
                  <p className="text-[10px] text-amber-100/80" data-testid="dis-unsaved-changes">
                    {t('disReview.reasonUnsaved', 'The mask on screen has unsaved changes: the confirmation and the result apply to the saved mask only. Saving a changed mask cancels the confirmation.')}
                  </p>
                ) : judgingAgain ? (
                  <p className="text-[10px] text-amber-100/80" data-testid="dis-judging-again">
                    {t('disReview.judgeAgainNote', 'Judge every lesion listed from the start. The result given before stays recorded until you confirm.')}{' '}
                    <button
                      type="button"
                      className="underline text-amber-300 hover:text-amber-200"
                      disabled={leavingAsItWas || confirmBusy}
                      onClick={() => { void leaveAsItWas(); }}
                    >
                      {t('disReview.judgeAgainCancel', 'Leave it as it was')}
                    </button>
                  </p>
                ) : reason === 'regions_not_classified' ? (
                  <p className="text-[10px] text-amber-100/80" data-testid="dis-regions-not-classified">
                    {t('disReview.reasonRegionsNotClassified', 'The lesions have no MAGNIMS regions from the region classification (or lesions changed since). Run the MAGNIMS region classification, check every region, then confirm.')}
                  </p>
                ) : reason === 'lesion_labels_invalid' ? (
                  <div className="text-[10px] text-amber-100/80" data-testid="dis-lesion-labels-invalid">
                    <p>{t('disReview.reasonLesionLabelsInvalid', 'Every connected lesion must carry exactly one region (periventricular, juxtacortical, infratentorial or deep white matter); Active (Gd+) and Black Hole (T1) are not regions. Correct these lesions, or run the region classification again:')}</p>
                    <ul className="list-disc pl-4">
                      {(pendingRegions?.invalid_lesions ?? []).map((les) => (
                        <li key={les.first_voxel.join('-')} data-testid="dis-invalid-lesion">
                          {les.parts?.length ? (
                            les.parts.map((p, i) => (
                              <div key={i} data-testid="dis-invalid-lesion-part">{partText(p)}</div>
                            ))
                          ) : fill(t('disReview.invalidLesionItem', {
                            defaultValue: 'Lesion {{n}} (slice {{slice}}, {{voxels}} voxels): {{labels}}',
                            n: les.lesion, slice: les.slice + 1, voxels: les.voxels, labels: regionText(t, les.label_names.join(' + ')),
                          }), { n: les.lesion, slice: les.slice + 1, voxels: les.voxels, labels: regionText(t, les.label_names.join(' + ')) })}
                        </li>
                      ))}
                    </ul>
                    {(pendingRegions?.invalid_lesion_count ?? 0) > (pendingRegions?.invalid_lesions?.length ?? 0) && (
                      <p>{fill(t('disReview.moreLesions', { defaultValue: '… and {{count}} more', count: (pendingRegions?.invalid_lesion_count ?? 0) - (pendingRegions?.invalid_lesions?.length ?? 0) }), { defaultValue: '… and {{count}} more', count: (pendingRegions?.invalid_lesion_count ?? 0) - (pendingRegions?.invalid_lesions?.length ?? 0) })}</p>
                    )}
                  </div>
                ) : reason === 'ai_review_missing' ? (
                  <p className="text-[10px] text-amber-100/80">
                    {t('disReview.reasonAiReviewMissing', 'This AI draft must first confirm its own review (AI draft banner in the segmentation panel) for the current mask.')}
                  </p>
                ) : reason === 'geometric_regions_not_reviewed' ? (
                  <p className="text-[10px] text-amber-100/80" data-testid="dis-reason-geometric">
                    {t('disReview.reasonGeometricNotReviewed', 'The regions come from the geometric fallback, and the confirmation did not cover a check of each lesion\'s region one by one. Check (or correct) every region listed, then confirm again.')}
                  </p>
                ) : reason === 'lesions_not_judged' ? (
                  <p className="text-[10px] text-amber-100/80" data-testid="dis-reason-not-judged">
                    {t('disReview.reasonNotJudged', 'The confirmation does not say which lesions are typical of multiple sclerosis, and only typical lesions count. Judge the lesions listed, then confirm again.')}
                  </p>
                ) : reason === 'confirmation_outdated' ? (
                  <p className="text-[10px] text-amber-100/80">
                    {t('disReview.reasonOutdated', 'The segmentation changed after it was confirmed; the confirmation no longer applies.')}
                  </p>
                ) : (
                  <p className="text-[10px] text-amber-100/80">
                    {t('disReview.reasonNotConfirmed', 'No radiologist has confirmed this segmentation.')}
                  </p>
                )}
                <p className="text-[10px] text-amber-100/80">
                  {source === 'ai_draft'
                    ? t('disReview.sourceAiDraft', 'AI draft: check every lesion and region, then confirm the review in the AI draft banner of the segmentation panel.')
                    : source === 'automatic_tool'
                    ? t('disReview.sourceAutomatic', 'Automatic segmentation from a clinical tool: its origin is recorded, its lesions and regions are not checked.')
                    : t('disReview.sourceUnrecorded', 'The origin of this segmentation is not recorded (drawn here or uploaded from another program).')}
                </p>
                {lesionTool && <AutomaticMarkingNotice />}
                {confirmRemovedText && (
                  <p className="text-[10px] text-amber-100" data-testid="dis-removed-components">{confirmRemovedText}</p>
                )}
                {pendingRegions?.edited_after_classification && (
                  <p className="text-[10px] text-amber-100/80" data-testid="dis-edited-after-classification">
                    {t('disReview.editedAfterClassification', 'Region labels were changed by hand after the region classification.')}
                  </p>
                )}
                {!!pendingRegions?.correction_count && (
                  <div className="text-[10px] text-amber-100" data-testid="dis-region-corrections">
                    <p className="font-semibold">
                      {fill(t('disReview.correctionsTitle', {
                        defaultValue: '{{count}} lesion region(s) differ from the region classification (corrected by hand):',
                        count: pendingRegions.correction_count,
                      }), {
                        defaultValue: '{{count}} lesion region(s) differ from the region classification (corrected by hand):',
                        count: pendingRegions.correction_count,
                      })}
                    </p>
                    <ul className="list-disc pl-4">
                      {(pendingRegions.corrections ?? []).map((c) => (
                        <li key={c.first_voxel.join('-')} data-testid="dis-region-correction">
                          {correctionText(c)}
                        </li>
                      ))}
                    </ul>
                    {pendingRegions.correction_count > (pendingRegions.corrections?.length ?? 0) && (
                      <p>{fill(t('disReview.moreLesions', { defaultValue: '… and {{count}} more', count: pendingRegions.correction_count - (pendingRegions.corrections?.length ?? 0) }), { defaultValue: '… and {{count}} more', count: pendingRegions.correction_count - (pendingRegions.corrections?.length ?? 0) })}</p>
                    )}
                  </div>
                )}
                {!!pendingRegions?.geometric_region_count && (
                  <div className="text-[10px] text-amber-100" data-testid="dis-geometric-regions">
                    <p className="font-semibold">
                      {fill(t('disReview.geometricRegionsTitle', {
                        defaultValue: 'The regions of these {{count}} lesion(s) come from the geometric fallback (coordinate rules, not anatomy): open each lesion, check its region (correct it with the brush and save if it is wrong) and tick it.',
                        count: pendingRegions.geometric_region_count,
                      }), {
                        defaultValue: 'The regions of these {{count}} lesion(s) come from the geometric fallback (coordinate rules, not anatomy): open each lesion, check its region (correct it with the brush and save if it is wrong) and tick it.',
                        count: pendingRegions.geometric_region_count,
                      })}
                    </p>
                    {geometricTooMany ? (
                      <p className="text-amber-300" data-testid="dis-geometric-too-many">
                        {fill(t('disReview.geometricTooMany', {
                          defaultValue: '{{count}} lesions: more than the {{max}} that can be checked one by one here. Classify the regions with the atlas (an image registered to MNI space) or a parcellation of this image instead.',
                          count: pendingRegions.geometric_region_count, max: geometricListed.length,
                        }), { count: pendingRegions.geometric_region_count, max: geometricListed.length })}
                      </p>
                    ) : (
                      <ul className="pl-1">
                        {geometricListed.map((g) => {
                          const name = geometricText(g);
                          const vals = { n: g.lesion ?? '-', slice: g.slice + 1 };
                          return (
                            <li key={geometricKey(g)} className="flex items-center gap-1" data-testid="dis-geometric-region">
                              <input
                                type="checkbox"
                                aria-label={fill(t('disReview.acknowledgeGeometricRegion', { defaultValue: 'I have checked the region of lesion {{n}} (slice {{slice}})', ...vals }), vals)}
                                checked={checkedGeometric.has(geometricKey(g))}
                                disabled={!ticksAllowed || !openedGeometric.has(geometricKey(g))}
                                onChange={(e) => {
                                  const next = new Set(checkedGeometric);
                                  if (e.target.checked) next.add(geometricKey(g)); else next.delete(geometricKey(g));
                                  setCheckedGeometric(next);
                                }}
                              />
                              <span>{name}</span>
                              {onNavigateToSlice && (
                                <button
                                  type="button"
                                  className="underline text-amber-300 hover:text-amber-200"
                                  onClick={() => {
                                    setOpenedGeometric((prev) => new Set(prev).add(geometricKey(g)));
                                    onNavigateToSlice(g.slice);
                                  }}
                                >
                                  {fill(t('disReview.openSlice', { defaultValue: 'open slice {{slice}}', slice: g.slice + 1 }), { slice: g.slice + 1 })}
                                </button>
                              )}
                            </li>
                          );
                        })}
                      </ul>
                    )}
                  </div>
                )}
                {confirmable && !geometricTooMany && judgement.regions.length > 0 && (
                  <div className="text-[10px] text-amber-100 flex flex-col gap-1" data-testid="dis-lesions-to-judge">
                    <p className="font-semibold">
                      {t('disReview.judgeTitle', 'Only lesions typical of multiple sclerosis count toward dissemination in space. In each region, open the lesions and tick the typical ones, or state that none of them is typical:')}
                    </p>
                    {/* Confirm is off until the judgement is complete, so the reason why nothing can be ticked is said here */}
                    {isOpen && !drawnOnScreen && (
                      <p className="text-amber-300" data-testid="dis-judge-not-drawn">
                        {t('disReview.undrawnNotOnScreen', 'The view on screen does not draw this segmentation with its region labels. Switch to the Standard view (2D, one panel) with Segmentation mode on to confirm.')}
                      </p>
                    )}
                    {pendingRegions?.dis_lesions_size_checked === false && (
                      <p className="text-amber-300" data-testid="dis-judge-size-not-checked">
                        {t('disReview.judgeSizeNotChecked', 'The size of these lesions was not checked (the regions were classified before this check existed): a lesion under 3 mm does not count, even when it is ticked. A new region classification checks it.')}
                      </p>
                    )}
                    {judgement.regions.map((r) => {
                      const vals = { region: regionText(t, r.region_name), count: r.count, listed: r.listed };
                      return (
                        <div key={r.region} role="group" aria-label={vals.region} data-testid="dis-region-to-judge">
                          <p className="font-semibold">
                            {fill(t('disReview.judgeRegion', { defaultValue: '{{region}} (lesions that can count: {{count}})', ...vals }), vals)}
                          </p>
                          {r.listed < r.count && (
                            <p className="text-amber-300" data-testid="dis-judge-not-all-listed">
                              {fill(t('disReview.judgeNotAllListed', { defaultValue: 'The {{listed}} largest of {{count}} are listed; the statement that none is typical covers all {{count}}.', ...vals }), vals)}
                            </p>
                          )}
                          <ul className="pl-1">
                            {r.lesions.map((les) => {
                              const key = disLesionKey(les);
                              const typicalText = t('disReview.judgeTypical', 'typical of MS');
                              return (
                                <li key={key} className="flex flex-wrap items-center gap-x-1" data-testid="dis-lesion-to-judge">
                                  <span>{lesionText(les)}</span>
                                  {onNavigateToSlice && (
                                    <button
                                      type="button"
                                      className="underline text-amber-300 hover:text-amber-200"
                                      onClick={() => {
                                        setOpenedToJudge((prev) => new Set(prev).add(key));
                                        onNavigateToSlice(les.slice);
                                      }}
                                    >
                                      {fill(t('disReview.openSlice', { defaultValue: 'open slice {{slice}}', slice: les.slice + 1 }), { slice: les.slice + 1 })}
                                    </button>
                                  )}
                                  <label className="flex items-center gap-1">
                                    <input
                                      type="checkbox"
                                      aria-label={`${lesionText(les)}: ${typicalText}`}
                                      checked={typicalTicks.has(key)}
                                      disabled={!judgeAllowed || !openedToJudge.has(key) || r.none}
                                      onChange={(e) => {
                                        const next = new Set(typicalTicks);
                                        if (e.target.checked) next.add(key); else next.delete(key);
                                        setTypicalTicks(next);
                                      }}
                                    />
                                    <span>{typicalText}</span>
                                  </label>
                                </li>
                              );
                            })}
                          </ul>
                          <label className="flex items-center gap-1">
                            <input
                              type="checkbox"
                              checked={r.none}
                              disabled={!judgeAllowed || r.typical.length > 0}
                              onChange={(e) => {
                                const next = new Set(noneTypical);
                                if (e.target.checked) next.add(r.region); else next.delete(r.region);
                                setNoneTypical(next);
                              }}
                            />
                            <span>{fill(t('disReview.judgeNone', { defaultValue: '{{region}}: none of its lesions is typical of MS', ...vals }), vals)}</span>
                          </label>
                        </div>
                      );
                    })}
                  </div>
                )}
                {confirmable && !(geometricDigest && geometricTooMany) && (
                  !isOpen ? (
                    <p className="text-[10px] text-amber-300" data-testid="dis-open-to-confirm">
                      {t('disReview.openToConfirm', 'Open this segmentation to confirm it: the confirmation is bound to the mask on screen.')}
                    </p>
                  ) : hasUnsavedMaskChanges ? (
                    <p className="text-[10px] text-amber-300" data-testid="dis-save-first">
                      {t('disReview.saveFirst', 'Unsaved changes: save them first. Only the saved mask can be confirmed.')}
                    </p>
                  ) : (
                    <>
                      {correctionsDigest && (
                        <label className="flex items-start gap-1 text-[10px] text-amber-100">
                          <input
                            type="checkbox"
                            data-testid="dis-ack-corrections"
                            checked={ackedCorrections === correctionsDigest}
                            onChange={(e) => setAckedCorrections(e.target.checked ? correctionsDigest : null)}
                          />
                          <span>{t('disReview.acknowledgeCorrections', 'I have checked these region corrections and confirm them as mine.')}</span>
                        </label>
                      )}
                      <button
                        onClick={confirmSegmentation}
                        disabled={confirmBusy || (!!correctionsDigest && ackedCorrections !== correctionsDigest)
                          || !allGeometricChecked || !judgement.complete}
                        className="self-start mt-0.5 px-2 py-0.5 rounded bg-amber-700 hover:bg-amber-600 disabled:opacity-50 text-[10px] text-white"
                      >
                        {t('disReview.confirm', 'I have checked every lesion and region — confirm this segmentation')}
                      </button>
                    </>
                  )
                )}
              </>
            );
          })()}
          {confirmRefusal && (
            <div className="text-[10px] text-red-300 border border-red-700/50 rounded px-1.5 py-1" role="alert"
                 data-testid="dis-confirm-refused">
              <p className="font-semibold">
                {t('disReview.notAllDrawn', 'Not confirmed: every lesion must be drawn on screen before you confirm.')}
              </p>
              <ul className="list-disc pl-4">
                {confirmRefusal.map((line) => <li key={line}>{line}</li>)}
              </ul>
            </div>
          )}
          {confirmError && <p className="text-[10px] text-red-300">{confirmError}</p>}
        </div>
      ) : disOk ? (
        // RC-134 (REQ-SAFE-061): a met location rule is not good news and not a diagnosis — it is
        // shown in an attention colour (amber), never as a success (green), and a not-met result as neutral (gray)
        <div className={`flex items-start gap-2 p-2 rounded-lg ${
          (disOk.dis_met_brain ?? disOk.dis_met) ? 'bg-amber-900/25 border border-amber-700/50' : 'bg-gray-800/50 border border-gray-700/50'
        }`} data-testid="dis-result">
          {(disOk.dis_met_brain ?? disOk.dis_met) ? (
            <Info className="w-4 h-4 mt-px text-amber-400 shrink-0" />
          ) : (
            <Info className="w-4 h-4 mt-px text-gray-400 shrink-0" />
          )}
          <div className="flex-1 min-w-0">
            <div className={`text-xs font-bold ${(disOk.dis_met_brain ?? disOk.dis_met) ? 'text-amber-200' : 'text-gray-300'}`}>
              {t('lesions.disBrain', 'DIS (Brain MRI)')}: {disOk.brain_regions_with_lesions ?? disOk.regions_with_lesions}/{disOk.brain_regions_evaluated ?? 3} {t('lesions.regions', 'regions')}
              {(disOk.dis_met_brain ?? disOk.dis_met) ? ` \u2014 ${t('lesions.criterionMet', 'Criterion Met')}` : ` \u2014 ${t('lesions.criterionNotMet', 'Not Met')}`}
            </div>
            <div className="flex flex-wrap gap-x-2 gap-y-0.5 mt-1">
              {Object.entries(disOk.region_details ?? {}).map(([name, detail]) => (
                <span key={name} className="flex items-center gap-0.5 text-[9px]">
                  {/* RC-134: a region with lesions is a fact, not a success — neutral, never green */}
                  {detail.present ? (
                    <CheckCircle2 className="w-2.5 h-2.5 text-gray-300" />
                  ) : (
                    <XCircle className="w-2.5 h-2.5 text-gray-600" />
                  )}
                  <span className={detail.present ? 'text-gray-200' : 'text-gray-500'}>{name}</span>
                  {typeof detail.qualifying_lesion_count === 'number' && (
                    <span
                      className={detail.present ? 'text-gray-300' : 'text-gray-600'}
                      title={t('lesions.qualifyingLesionsTooltip', QUALIFYING_TOOLTIP_EN)}
                    >
                      ({detail.qualifying_lesion_count})
                    </span>
                  )}
                </span>
              ))}
            </div>
            {/* PRB-040 (RC-169): what the result counts — the lesions he judged typical, by region, and the regions
                declared without any or without a lesion that can count */}
            {disOk.typical_lesions && (
              <div className="text-[9px] text-gray-300 mt-1" data-testid="dis-typical-lesions">
                <p className="font-semibold">
                  {t('disReview.typicalTitle', 'Lesions the radiologist judged typical of MS, one by one (only these count):')}
                </p>
                <ul className="list-disc pl-4">
                  {Object.entries(disOk.region_details ?? {}).map(([name, detail]) => (
                    <li key={name}>
                      {judgedText(name, (disOk.typical_lesions ?? []).filter((les) => les.region === detail.label_id),
                        detail.qualifying_lesion_count ?? 0, detail.confirmed_lesion_count ?? 0)}
                    </li>
                  ))}
                </ul>
                {isOpen && (disOk.regions?.dis_lesion_counts ?? []).some((c) => c.count > 0) && (
                  <button
                    type="button"
                    className="underline text-amber-300 hover:text-amber-200 text-[10px]"
                    data-testid="dis-judge-again"
                    onClick={() => {
                      judgingEndsWithNextRead.current = false;
                      setConfirmError(null);
                      setConfirmRefusal(null);
                      setJudgingAgain(true);
                    }}
                  >
                    {t('disReview.judgeAgain', 'Judge the lesions again')}
                  </button>
                )}
              </div>
            )}
            {/* RC-133 (REQ-FUNC-121): lesions under 3 mm in their largest extent are shown, never silently dropped */}
            {(disOk.below_size_lesion_count ?? 0) > 0 && (
              <div className="text-[9px] text-gray-400 mt-1" data-testid="dis-below-size">
                {fill(t('lesions.belowSizeNotCounted', {
                  defaultValue: BELOW_SIZE_EN, count: disOk.below_size_lesion_count,
                }), { defaultValue: BELOW_SIZE_EN, count: disOk.below_size_lesion_count })}
              </div>
            )}
            {/* RC-134 (REQ-SAFE-061): a met result is never shown without what it does not mean */}
            {(disOk.dis_met_brain ?? disOk.dis_met) && (
              <p className="text-[10px] text-amber-100/90 mt-1.5 leading-snug" data-testid="dis-interpretation">
                {t('lesions.disInterpretation', DIS_INTERPRETATION_EN)}
              </p>
            )}
            {/* PRB-040: nor a result that is not met, which now also depends on which lesions he judged typical */}
            {!(disOk.dis_met_brain ?? disOk.dis_met) && (
              <p className="text-[10px] text-gray-300 mt-1.5 leading-snug" data-testid="dis-interpretation-not-met">
                {disOk.spinal_cord_evaluated || disOk.optic_nerve_evaluated
                  ? t('lesions.disInterpretationNotMetBrain', DIS_INTERPRETATION_NOT_MET_BRAIN_EN)
                  : t('lesions.disInterpretationNotMet', DIS_INTERPRETATION_NOT_MET_EN)}
              </p>
            )}
            {/* RC-138 (REQ-SAFE-064): under a met result, the 2024 rule for people older than 50 years or with vascular
                risk or migraine — when it applies AND when it could not be checked (never silent); text from the backend */}
            {(disOk.dis_met_brain ?? disOk.dis_met) && disOk.additional_evidence_2024 &&
              disOk.additional_evidence_2024.applies !== false && disOk.additional_evidence_2024.note && (
              <p className="text-[10px] text-amber-100/90 mt-1.5 leading-snug" data-testid="dis-additional-evidence-2024">
                {disOk.additional_evidence_2024.note_i18n?.[(i18n?.language || 'en').slice(0, 2)]
                  ?? disOk.additional_evidence_2024.note}
              </p>
            )}
            {disOk.note && (
              <div className="text-[8px] text-gray-500 mt-1 italic">{disOk.note}</div>
            )}
            {disOk.segmentation_review && (
              <div className="text-[8px] text-gray-300 mt-0.5" data-testid="dis-confirmed-by">
                {disOk.segmentation_review.reviewed_by
                  ? `${t('disReview.confirmedBy', 'Segmentation confirmed by')} ${disOk.segmentation_review.reviewed_by}`
                  : t('disReview.confirmedByRadiologist', 'Segmentation confirmed by a radiologist')}
              </div>
            )}
            {!!disOk.regions?.correction_count && (
              <div className="text-[8px] text-gray-300" data-testid="dis-confirmed-corrections">
                {fill(t('disReview.confirmedCorrections', {
                  defaultValue: 'Including {{count}} region correction(s) made by hand and acknowledged in the confirmation.',
                  count: disOk.regions.correction_count,
                }), {
                  defaultValue: 'Including {{count}} region correction(s) made by hand and acknowledged in the confirmation.',
                  count: disOk.regions.correction_count,
                })}
              </div>
            )}
            {disOk.dis_criteria_version && (
              <div className="text-[7px] text-gray-600 mt-0.5">{disOk.dis_criteria_version}</div>
            )}
          </div>
        </div>
      ) : !classification && analysis && (
        <div className="flex items-center gap-2 p-2 rounded-lg bg-gray-800/50 border border-gray-700/50">
          <Info className="w-4 h-4 text-gray-500 shrink-0" />
          <span className="text-[10px] text-gray-400">
            {t('lesions.classifyFirst', 'Classify regions first to evaluate DIS criteria')}
          </span>
        </div>
      )}

      {/* McDonald 2024: five-topography integration + external evidence.
          Decision support only — never a diagnosis (CMSC guidance). */}
      {disOk && (
        <div className="p-2 rounded-lg bg-indigo-950/30 border border-indigo-800/40 flex flex-col gap-2">
          <div className="flex items-center justify-between">
            <span className="text-[10px] font-semibold text-indigo-200">
              {t('lesions.mcdonald2024', 'McDonald 2024 · 5 topographies')}
            </span>
            <span className="text-[10px] text-indigo-100 font-bold">
              {disOk.total_topographies_involved}/5
              {disEvidenceLoading && <span className="ml-1 text-indigo-400 animate-pulse">…</span>}
            </span>
          </div>

          {disOk.dit_waiver_supported && (
            <div className="text-[9px] text-emerald-300 bg-emerald-900/20 border border-emerald-800/40 rounded px-1.5 py-1">
              {t(
                'lesions.ditWaiver',
                '≥4 of 5 topographies — dissemination in time may be waived (2024). Clinical correlation required.',
              )}
            </div>
          )}

          {/* External evidence the brain MRI can't supply */}
          <div className="flex flex-wrap gap-x-3 gap-y-1">
            {([
              ['optic_nerve_involved', t('lesions.opticNerve', 'Optic nerve')],
              ['spinal_cord_involved', t('lesions.spinalCord', 'Spinal cord')],
              ['cvs_positive', t('lesions.cvs', 'Central vein sign')],
              ['prl_present', t('lesions.prl', 'Paramagnetic rim')],
              ['csf_specific', t('lesions.csf', 'CSF-specific (OCB/kFLC)')],
            ] as [keyof DISExternalEvidence, string][]).map(([key, label]) => (
              <label key={key} className="flex items-center gap-1 text-[9px] text-gray-300 cursor-pointer select-none">
                <input
                  type="checkbox"
                  className="w-3 h-3 accent-indigo-500"
                  checked={!!disEvidence[key]}
                  disabled={disEvidenceLoading}
                  onChange={() => toggleDisEvidence(key)}
                />
                {label}
              </label>
            ))}
          </div>

          {disOk.specificity_marker_present && (
            <div className="text-[9px] text-indigo-300">
              {t('lesions.specificityPresent', 'Supportive specificity marker present (adds diagnostic specificity).')}
            </div>
          )}

          <div className="text-[8px] text-gray-500 italic">
            {t(
              'lesions.decisionSupport',
              'Radiological decision support only — not a diagnosis. Requires clinical correlation by a neurologist.',
            )}
          </div>
        </div>
      )}

      {/* Additional badges (DWM, active, black holes) */}
      {disOk && (disOk.dwm_lesion_count > 0 || disOk.has_active_lesions || disOk.has_black_holes) && (
        <div className="flex flex-wrap gap-2">
          {disOk.dwm_lesion_count > 0 && (
            <span className="px-1.5 py-0.5 bg-yellow-900/40 border border-yellow-700/50 rounded text-[9px] text-yellow-300">
              {countText(t, 'lesions.dwmCount', disOk.dwm_lesion_count,
                'DWM: {{n}} lesion (not a DIS region)', 'DWM: {{n}} lesions (not a DIS region)')}
            </span>
          )}
          {disOk.has_active_lesions && (
            <span className="px-1.5 py-0.5 bg-fuchsia-900/40 border border-fuchsia-700/50 rounded text-[9px] text-fuchsia-300">
              Gd+ {t('lesions.active', 'Active')}
            </span>
          )}
          {disOk.has_black_holes && (
            <span className="px-1.5 py-0.5 bg-purple-900/40 border border-purple-700/50 rounded text-[9px] text-purple-300">
              T1 {t('lesions.blackHoles', 'Black Holes')}
            </span>
          )}
        </div>
      )}

      {/* RC-171 (PRB-043): readings made on lesions that are no longer in the table are kept, never put on another one */}
      {readingsWaiting > 0 && (
        <div className="flex items-start gap-1 rounded border border-amber-600/50 bg-amber-950/40 px-1.5 py-1 text-[10px] text-amber-200" role="status" data-testid="readings-waiting">
          <AlertTriangle className="w-3 h-3 shrink-0 mt-0.5" />
          <span>
            {t('lesions.readingsWaiting', 'Stored CVS / PRL readings that are not shown or counted: {{n}}. The lesion of each one has changed since it was read, or the regions have not been classified after the last change. Classify the regions; then read again the lesions left without a reading.', { n: readingsWaiting })}
            {classification?.classified_lesion_footprint_sha256 && !isAnalysisStale && (
              <button
                type="button"
                onClick={() => { void storeChosenReadings(true); }}
                disabled={classifying}
                data-testid="put-waiting-aside"
                className="mt-1 block rounded border border-amber-500/60 px-1.5 py-0.5 text-amber-100 hover:bg-amber-900/50 disabled:opacity-50"
              >
                {t('lesions.putWaitingAside', 'Put those earlier readings aside (they stay in the history)')}
              </button>
            )}
          </span>
        </div>
      )}

      {/* Clinician CVS/PRL readings — McDonald 2024 supportive markers (CAPA-008: counts only) */}
      {(cvsSummary || prlSummary) && (
        <div className="bg-gray-900/60 rounded-lg p-2 space-y-1.5 border border-indigo-700/40" data-testid="cvs-prl-readings">
          <div className="flex items-center gap-1.5">
            <Activity className="w-3.5 h-3.5 text-indigo-400" />
            <span className="text-xs font-semibold text-white">
              {t('lesions.markerReadingsTitle', 'CVS / PRL readings (clinician)')}
            </span>
          </div>
          <div className="text-[8px] text-gray-400">
            {t('lesions.markerReadingsNote', 'Read on susceptibility-sensitive MRI. McDonald 2024 uses them as supportive evidence only in specific situations; these are counts, not a criterion.')}
          </div>

          {cvsSummary && (
            <div className="space-y-1">
              <span className="text-[9px] text-gray-400 font-medium">
                CVS (Central Vein Sign)
              </span>
              <div className="flex flex-wrap gap-1.5">
                <span className={`px-1.5 py-0.5 rounded border text-[9px] font-medium ${
                  cvsSummary.meets_select6
                    ? 'bg-green-900/40 text-green-300 border-green-700/50'
                    : 'bg-gray-800 text-gray-400 border-gray-700/50'
                }`}>
                  {cvsSummary.meets_select6 ? <CheckCircle2 className="w-2.5 h-2.5 inline mr-0.5" /> : <XCircle className="w-2.5 h-2.5 inline mr-0.5" />}
                  Select 6: {cvsSummary.cvs_positive}/{cvsSummary.total_evaluated} CVS+
                </span>
                <span className="px-1.5 py-0.5 rounded border text-[9px] font-medium bg-gray-800 text-gray-300 border-gray-700/50">
                  {t('lesions.cvsPosNeg', 'CVS+ {{pos}} · CVS− {{neg}}', { pos: cvsSummary.cvs_positive, neg: cvsSummary.cvs_negative })}
                </span>
              </div>
            </div>
          )}

          {prlSummary && (
            <div className="space-y-1">
              <span className="text-[9px] text-gray-400 font-medium">
                PRL (Paramagnetic Rim Lesions)
              </span>
              <div>
                {/* CAPA-008: neutral count — ">=1 PRL" is not, by itself, a criterion met. */}
                <span className="px-1.5 py-0.5 rounded border text-[9px] font-medium bg-gray-800 text-gray-300 border-gray-700/50">
                  PRL: {prlSummary.prl_positive}/{prlSummary.total_evaluated} positive
                </span>
              </div>
            </div>
          )}

          <div className="text-[7px] text-gray-600">
            Montalban et al., Lancet Neurology 2025; 24(10): 850-865
          </div>
        </div>
      )}

      {analysis && (
        <>
          {/* Total Burden + Size Distribution */}
          <div className="bg-gray-900/50 rounded-lg p-2">
            <div className="flex items-center justify-between">
              <span className="text-[10px] text-gray-400">
                {t('lesions.totalBurden', 'T2 Lesion Load')}
              </span>
              <span className="text-sm font-mono font-bold text-white">
                {analysis.total_burden_ml.toFixed(2)} mL
              </span>
            </div>
            <div className="flex items-center justify-between mt-1">
              <span className="text-[10px] text-gray-400">
                {t('lesions.totalCount', 'Total Lesions')}
              </span>
              <span className="text-xs font-mono text-white">
                {analysis.total_count}
              </span>
            </div>
            <div className="flex gap-2 text-[10px] mt-1.5 pt-1.5 border-t border-gray-700/50">
              <span className="text-gray-400">
                {t('lesions.small', 'Small')}: <span className="text-gray-300">{analysis.size_distribution.small}</span>
              </span>
              <span className="text-yellow-400">
                {t('lesions.medium', 'Medium')}: <span className="text-yellow-300">{analysis.size_distribution.medium}</span>
              </span>
              <span className="text-red-400">
                {t('lesions.large', 'Large')}: <span className="text-red-300">{analysis.size_distribution.large}</span>
              </span>
            </div>
          </div>

          {/* Region Summary Bars */}
          <div className="space-y-1">
            <label className="text-[10px] text-gray-400 block">
              {t('lesions.byRegion', 'By Region')}
            </label>
            {!disOk && (
              <p className="text-[9px] text-amber-300" data-testid="regions-not-confirmed-bars">
                {t('disReview.regionsNotConfirmed', 'Regions not confirmed by a radiologist; not a DIS assessment.')}
              </p>
            )}
            {Object.entries(analysis.regions).map(([name, region]) => (
              <div key={name} className="space-y-0.5">
                <div className="flex items-center justify-between text-[9px]">
                  <span className="flex items-center gap-1">
                    <span className={`w-1.5 h-1.5 rounded-full ${REGION_COLORS[name] ?? 'bg-gray-500'}`} />
                    <span className="text-gray-300">{regionText(t, name)}</span>
                  </span>
                  <span className="text-gray-400">
                    {region.lesion_count} {'\u2014'} {region.total_volume_ml.toFixed(2)} mL
                  </span>
                </div>
                <div className="w-full h-1.5 bg-gray-700 rounded-full overflow-hidden">
                  <div
                    className="h-full bg-amber-500 rounded-full transition-all"
                    style={{ width: regionBarWidth(region.total_volume_mm3, maxRegionVol) }}
                  />
                </div>
              </div>
            ))}
          </div>

          {/* Classification details (expandable) */}
          <button
            onClick={() => setExpanded(!expanded)}
            className="flex items-center gap-1 text-[10px] text-gray-400 hover:text-gray-200 transition-colors"
          >
            {expanded ? <ChevronUp className="w-3 h-3" /> : <ChevronDown className="w-3 h-3" />}
            {t('classify.distanceDetails', 'Classification Distances')} ({analysis.total_count})
          </button>

          {classification?.review_zones?.applied && ((classification.review_zones.counts?.frontal_horn_cap ?? 0)
            + (classification.review_zones.counts?.posterior_periventricular ?? 0)) > 0 && (
            // REQ-SAFE-065 / RC-139: shown with the classification, linked to the study (Research page).
            <div className="mt-2 rounded border border-amber-500/30 bg-amber-500/5 px-2 py-1.5 text-[10px] text-amber-200"
                 data-testid="review-zones-summary">
              {t('classify.reviewZonesSummary', '{{n}} lesion(s) lie in periventricular review zones (frontal horn caps, posterior periventricular white matter), where FLAIR often shows normal hyperintensity in healthy adults. Review them before counting; nothing was removed.', {
                n: (classification.review_zones.counts?.frontal_horn_cap ?? 0) + (classification.review_zones.counts?.posterior_periventricular ?? 0),
              })}{' '}
              <a href="/app/research#zones" target="_blank" rel="noreferrer" className="underline text-amber-300">
                {t('classify.reviewZonesStudy', 'About the study')}
              </a>
              {classification.review_zones.anatomy && (
                <span className="block text-amber-200/70 mt-0.5">
                  {t('classify.reviewZonesAnatomy', 'Ventricles from: {{a}}', { a: classification.review_zones.anatomy })}
                </span>
              )}
            </div>
          )}

          {classification && classification.lesions.length > 0 && expanded && (
            <div className="mt-2">
              <label className="text-[10px] text-gray-400 block mb-1">
                {t('classify.distanceDetails', 'Classification Distances (mm)')}
              </label>
              <div className="max-h-36 overflow-y-auto">
                <table className="w-full text-[9px]">
                  <thead>
                    <tr className="text-gray-500 border-b border-gray-700">
                      <th className="text-left py-0.5 px-1">#</th>
                      <th className="text-left py-0.5 px-1">{t('classify.region', 'Region')}</th>
                      <th className="text-right py-0.5 px-1">PV</th>
                      <th className="text-right py-0.5 px-1">JC</th>
                      <th className="text-right py-0.5 px-1">IT</th>
                      <th
                        className="text-center py-0.5 px-1"
                        title={t('classify.inZoneTooltip', 'Fraction of the lesion inside the assigned MAGNIMS zone (MSMask). Descriptive, not a probability.')}
                      >
                        {t('classify.inZone', 'Lesion % in zone')}
                      </th>
                      <th className="text-center py-0.5 px-1">CVS</th>
                      <th className="text-center py-0.5 px-1">PRL</th>
                    </tr>
                  </thead>
                  <tbody>
                    {classification.lesions.map((cl) => {
                      const row = rowOf.get(cl.lesion_id);
                      const place = { n: row?.id ?? '\u2014', slice: cl.centroid ? Math.round(cl.centroid.z) + 1 : '\u2014', mm3: cl.volume_mm3.toLocaleString() };
                      const readingOf = (marker: string) => fill(t('lesions.readingOf', { defaultValue: '{{marker}} of lesion {{n}} (slice {{slice}})', marker, ...place }), { marker, ...place });
                      return (
                      <tr key={cl.lesion_id} data-testid="classified-lesion" className={`border-b border-gray-800 ${row && highlightedLesion === row.id ? 'bg-amber-900/40' : ''}`}>
                        <td className="py-0.5 px-1 text-gray-400">
                          <button
                            type="button"
                            onClick={() => showClassifiedLesion(cl)}
                            className="text-left hover:text-white"
                            title={t('lesions.showOnImage', 'Show this lesion on the image')}
                          >
                            <span className="font-medium text-gray-200">{place.n}</span>
                            <span className="block whitespace-nowrap text-[8px]">
                              {fill(t('lesions.sliceVolume', { defaultValue: 'slice {{slice}} · {{mm3}} mm³', ...place }), place)}
                            </span>
                          </button>
                        </td>
                        <td className="py-0.5 px-1">
                          <span className="flex items-center gap-1">
                            <span className={`w-1.5 h-1.5 rounded-full ${REGION_COLORS[cl.region] ?? 'bg-gray-500'}`} />
                            <span className={REGION_TEXT_COLORS[cl.region] ?? 'text-gray-300'}>
                              {regionText(t, cl.region)}
                            </span>
                            {cl.review_zone?.zone && (
                              // REQ-SAFE-065 / RC-139: review aid only; the lesion is never removed or recounted.
                              <a
                                href="/app/research#zones"
                                target="_blank"
                                rel="noreferrer"
                                data-testid="review-zone"
                                className="ml-1 px-1 rounded border border-amber-500/40 text-amber-300 bg-amber-500/10 text-[8px] no-underline"
                                title={t('classify.reviewZoneTooltip', 'Review before counting: this lesion lies at a frontal horn cap or in the posterior periventricular zone, where FLAIR often shows normal hyperintensity in healthy adults and where automated tools placed most of the marks that met the DIS pattern in healthy adults (study in Research). Periventricular MS lesions also occur here. Nothing was removed or recounted.')}
                              >
                                {cl.review_zone.zone === 'frontal_horn_cap'
                                  ? t('classify.reviewZoneCap', 'Cap · review')
                                  : t('classify.reviewZonePosterior', 'Posterior zone · review')}
                              </a>
                            )}
                          </span>
                        </td>
                        <td className="py-0.5 px-1 text-right font-mono text-gray-400">
                          {cl.distances_mm?.to_ventricle?.toFixed(1) ?? '-'}
                        </td>
                        <td className="py-0.5 px-1 text-right font-mono text-gray-400">
                          {cl.distances_mm?.to_cortex?.toFixed(1) ?? '-'}
                        </td>
                        <td className="py-0.5 px-1 text-right font-mono text-gray-400">
                          {cl.distances_mm?.to_infratentorial?.toFixed(1) ?? '-'}
                        </td>
                        <td className="py-0.5 px-1 text-center">
                          {(() => {
                            // RC-010 (amended): evidence, never a confidence (HAZ-005).
                            const ev = regionEvidence(cl);
                            if (ev.kind === 'outsideZones') {
                              return (
                                <span
                                  className="inline-flex items-center gap-0.5 text-[8px] text-amber-300"
                                  title={t('classify.outsideZonesTooltip', 'No voxel of this lesion lies in any MSMask white-matter zone (it may be cortical, intraventricular, or the atlas may be misaligned). Deep White Matter was assigned by default, not by the MAGNIMS rule. Verify the location before using it for DIS.')}
                                  data-testid="region-evidence"
                                >
                                  <AlertTriangle className="w-2.5 h-2.5" aria-hidden="true" />
                                  {t('classify.outsideZones', 'No WM zone — DWM by default')}
                                </span>
                              );
                            }
                            if (ev.kind === 'overlap') {
                              return (
                                <span
                                  className="text-[8px] font-mono text-gray-400"
                                  title={t('classify.inZoneTooltip', 'Fraction of the lesion inside the assigned MAGNIMS zone (MSMask). Descriptive, not a probability.')}
                                  data-testid="region-evidence"
                                >
                                  {t('classify.inZoneValue', '{{pct}}% in {{zone}}', {
                                    pct: Math.round(ev.value * 100),
                                    zone: REGION_ABBREV[cl.region] ?? cl.region,
                                  })}
                                </span>
                              );
                            }
                            return <span className="text-[8px] text-gray-600" data-testid="region-evidence">{'\u2014'}</span>;
                          })()}
                        </td>
                        <td className="py-0.5 px-1 text-center">
                          <select
                            value={lesionAnnotations[cl.lesion_id]?.cvs_status ?? ''}
                            onChange={(e) => handleAnnotationChange(cl.lesion_id, 'cvs_status', e.target.value || null)}
                            disabled={classifying}
                            aria-label={readingOf('CVS')}
                            className="bg-gray-800 text-[8px] text-gray-300 border border-gray-700 rounded px-0.5 py-0 w-10"
                          >
                            <option value="">{'\u2014'}</option>
                            <option value="positive">+</option>
                            <option value="negative">{'\u2212'}</option>
                            <option value="indeterminate">?</option>
                          </select>
                        </td>
                        <td className="py-0.5 px-1 text-center">
                          <select
                            value={lesionAnnotations[cl.lesion_id]?.prl_status ?? ''}
                            onChange={(e) => handleAnnotationChange(cl.lesion_id, 'prl_status', e.target.value || null)}
                            disabled={classifying}
                            aria-label={readingOf('PRL')}
                            className="bg-gray-800 text-[8px] text-gray-300 border border-gray-700 rounded px-0.5 py-0 w-10"
                          >
                            <option value="">{'\u2014'}</option>
                            <option value="positive">+</option>
                            <option value="negative">{'\u2212'}</option>
                            <option value="indeterminate">?</option>
                          </select>
                        </td>
                      </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {/* Export CSV */}
          <button
            onClick={handleExportCSV}
            className="flex items-center gap-1 px-2 py-1 bg-gray-700 hover:bg-gray-600 rounded text-[10px] text-gray-300 transition-colors"
          >
            <Download className="w-3 h-3" />
            {t('lesions.exportCSV', 'Export CSV')}
          </button>

          {/* Export DICOM-SEG */}
          <button
            onClick={() => {
              const url = `${import.meta.env.VITE_API_BASE_URL || 'http://localhost:8000'}/api/v1/segmentation/${segmentationId}/export/dicom-seg`;
              const toastId = toast.loading(t('lesions.exportingSeg', 'Exporting DICOM-SEG…'));
              // CAPA-015 RC-069: silent refresh / re-login on 401. RC-150 (PRB-036 F1): a 501 is the server saying the
              // export is not available — its reason is shown, never a generic "failed (501)".
              requestDicomSeg(fetchWithSession, url)
                .then(outcome => {
                  if (outcome.kind === 'unavailable') {
                    toast.error(t('lesions.exportSegUnavailable', outcome.message || 'DICOM-SEG export is not available'),
                      { id: toastId, duration: 10000 });
                    return;
                  }
                  if (outcome.kind === 'failed') throw new Error(outcome.message);
                  const blob = outcome.blob;
                  const a = document.createElement('a');
                  a.href = URL.createObjectURL(blob);
                  a.download = `${segmentationId}_seg.dcm`;
                  a.click();
                  URL.revokeObjectURL(a.href);
                  toast.success(t('lesions.exportSegOk', 'DICOM-SEG exported'), { id: toastId });
                })
                // A clinical data export must NEVER fail silently (Class C): surface it.
                .catch((e) => toast.error(
                  t('lesions.exportSegFail', 'DICOM-SEG export failed') +
                  (e?.message ? `: ${e.message}` : ''), { id: toastId }));
            }}
            className="flex items-center gap-1 px-2 py-1 bg-blue-700/50 hover:bg-blue-600/50 rounded text-[10px] text-blue-300 transition-colors"
          >
            <Download className="w-3 h-3" />
            DICOM-SEG
          </button>
        </>
      )}
    </div>
  );
}
