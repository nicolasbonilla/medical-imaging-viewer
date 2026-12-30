/**
 * PRB-040 / RC-169 (REQ-SAFE-087) — DIS counts only the lesions a radiologist judged typical of multiple sclerosis, one
 * by one. DRAFT, PENDING owner approval.
 *
 * The 2024 McDonald criteria count typical lesions; one confirmation of the whole segmentation made every marked lesion
 * count. The DIS card now lists, region by region, the lesions that can count (served by the DIS state: `dis_lesions`),
 * each with a button that opens its slice and a tick "typical of MS" that is live only after that; and one statement per
 * region that none of its lesions is typical. Confirm stays off until every such region has one or the other, the dialog
 * names what is declared, and the result names the lesions it counts.
 */
import fs from 'fs';
import path from 'path';
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor, act, within } from '@testing-library/react';

const getDISAssessment = vi.fn();
const analyzeLesions = vi.fn();
const confirmSegmentationReview = vi.fn();
vi.mock('@/api/segmentation', () => ({
  segmentationAPI: {
    getDISAssessment: (...a: unknown[]) => getDISAssessment(...a),
    analyzeLesions: (...a: unknown[]) => analyzeLesions(...a),
    confirmSegmentationReview: (...a: unknown[]) => confirmSegmentationReview(...a),
    getSegmentation: vi.fn(async () => ({ segmentation_id: 'seg-1', metadata: {} })),
    classifyRegions: vi.fn(),
    annotateLesions: vi.fn(),
    confirmAiReview: vi.fn(),
  },
}));
vi.mock('sonner', () => ({ toast: { loading: vi.fn(), success: vi.fn(), error: vi.fn() } }));

import { DIS_INTERPRETATION_NOT_MET_BRAIN_EN, LesionDashboard } from './LesionDashboard';
import { useSegmentationStore } from '@/store/useSegmentationStore';
import { MAGNIMS_LESION_LABELS } from '@/types/segmentation';

const DIGEST = 'ab'.repeat(32);
const ANALYSIS = {
  segmentation_id: 'seg-1', lesions: [], total_count: 4, total_burden_mm3: 200, total_burden_ml: 0.2,
  regions: {}, size_distribution: { small: 4, medium: 0, large: 0 }, unique_labels: [1, 2],
};
const STORED = MAGNIMS_LESION_LABELS.filter((l) => l.id !== 0).map(({ id, name, color }) => ({ id, name, color }));
const lesion = (n: number, region: number, name: string, voxel: [number, number, number], voxels: number) => ({
  lesion: n, small_component: false, slice: voxel[0], first_voxel: voxel, voxels, region, region_name: name });
const PV1 = lesion(1, 1, 'Periventricular', [2, 2, 2], 45);
const PV2 = lesion(3, 1, 'Periventricular', [6, 2, 2], 18);
const JC = lesion(2, 2, 'Juxtacortical', [7, 12, 12], 27);
const counts = (pv: number, jc: number, it: number, listed?: number) => [
  { region: 1, region_name: 'Periventricular', count: pv, listed: listed ?? pv },
  { region: 2, region_name: 'Juxtacortical', count: jc, listed: jc },
  { region: 3, region_name: 'Infratentorial', count: it, listed: it }];

const pending = (regions: Record<string, unknown> = {}, reason = 'segmentation_not_confirmed', mask = DIGEST) => ({
  segmentation_id: 'seg-1', evaluation_status: 'not_evaluated', not_evaluated_reason: reason,
  message: 'Not evaluated', dis_criteria_version: 'McDonald 2024',
  segmentation_review: { status: reason === 'segmentation_not_confirmed' ? 'unconfirmed' : 'outdated',
    source: 'origin_not_recorded', reviewed_by: null, reviewed_at: null, reviewed_mask_sha256: null,
    current_mask_sha256: mask },
  regions: { classified: true, label_scheme: 'magnims', lesion_count: 4, lesions_valid: true, invalid_lesions: [],
    invalid_lesion_count: 0, corrections: [], correction_count: 0, corrections_sha256: 'ee'.repeat(32),
    listed_limit: 100, removed_small_components: null, stored_labels: STORED, method: 'msmask', geometric_fallback: false,
    geometric_regions: [], geometric_region_count: 0, geometric_regions_sha256: 'aa'.repeat(32),
    dis_lesions: [PV1, JC, PV2], dis_lesion_counts: counts(2, 1, 0), dis_lesions_size_checked: true, ...regions },
});

const segmentation = (id: string, modifiedAt = 'T1') => ({
  segmentation_id: id, file_id: 'f.nii.gz', total_slices: 10,
  metadata: { file_id: 'f.nii.gz', created_at: 'T0', modified_at: modifiedAt, labels: MAGNIMS_LESION_LABELS,
    analysis_data: { lesion_analysis: { ...ANALYSIS, segmentation_id: id } } },
});

/** Segmentation `openId` is open; `onScreen` is the one drawn in the standard 2D view, over its own image. */
function seed(openId = 'seg-1', onScreen: string | null = 'seg-1', modifiedAt = 'T1') {
  useSegmentationStore.setState({
    currentSegmentation: segmentation(openId, modifiedAt) as never,
    activeSegmentation: { id: openId, labels: MAGNIMS_LESION_LABELS } as never,
    labelVisibility: Object.fromEntries(MAGNIMS_LESION_LABELS.map((l) => [l.id, l.id !== 0])),
    isOverlayVisible: true, lesionOpacity: 0.6,
    maskDigestCallback: vi.fn().mockResolvedValue(DIGEST), maskValuesCallback: vi.fn(() => [1, 2]),
    hasUnsavedMaskChanges: false, reloadMaskCallback: vi.fn(async () => true),
    overlayOnScreen: onScreen,
    overlayImageOnScreen: onScreen ? { segmentationId: onScreen, imageFileId: 'f.nii.gz',
      image: { width: 20, height: 20, depth: 10 }, mask: { width: 20, height: 20, depth: 10 } } : null,
    zoneMapVisible: false, zoneColorizeEnabled: false, longitudinalVisible: false,
    longitudinalSubtractionVisible: false, conformalVisible: false,
  } as never);
}

const typicalTick = (n: number) => screen.findByRole('checkbox', { name: new RegExp(`^Lesion ${n} \\(.*: typical of MS$`) });
const noneTick = (region: string) => screen.findByRole('checkbox', { name: `${region}: none of its lesions is typical of MS` });
const confirmButton = () => screen.findByRole('button', { name: /confirm this segmentation/ });
const openSlice = async (slice: number) => fireEvent.click(await screen.findByRole('button', { name: `open slice ${slice}` }));
const show = (onNavigateToSlice = vi.fn()) => {
  render(<LesionDashboard segmentationId="seg-1" onNavigateToSlice={onNavigateToSlice} />);
  return onNavigateToSlice;
};

beforeEach(() => {
  for (const f of [getDISAssessment, analyzeLesions, confirmSegmentationReview]) f.mockReset();
  getDISAssessment.mockResolvedValue(pending());
  analyzeLesions.mockResolvedValue(ANALYSIS);
  confirmSegmentationReview.mockResolvedValue({ reviewed_by: 'dr_rev', reviewed_at: 'x', reviewed_mask_sha256: DIGEST });
  vi.restoreAllMocks();
  vi.spyOn(window, 'confirm').mockReturnValue(true);
  seed();
});

describe('RC-169: the lesions that can count are listed by region, nothing judged beforehand', () => {
  it('rc169 every region with lesions that can count lists them, with nothing ticked and no way to tick them all', async () => {
    show();
    const regions = await screen.findAllByTestId('dis-region-to-judge');
    expect(regions.map((r) => r.getAttribute('aria-label'))).toEqual(['Periventricular', 'Juxtacortical']);
    expect(within(regions[0]).getAllByTestId('dis-lesion-to-judge').map((li) => li.textContent)).toEqual([
      expect.stringMatching(/^Lesion 1 \(slice 3, 45 voxels\)/), expect.stringMatching(/^Lesion 3 \(slice 7, 18 voxels\)/)]);
    expect(within(regions[1]).getAllByTestId('dis-lesion-to-judge')).toHaveLength(1);
    const card = screen.getByTestId('dis-lesions-to-judge');
    expect(card).toHaveTextContent(/Only lesions typical of multiple sclerosis count/);
    // one tick per lesion and one statement per region: no other control
    expect(within(card).getAllByRole('checkbox')).toHaveLength(3 + 2);
    for (const box of within(card).getAllByRole('checkbox')) expect(box).not.toBeChecked();
    expect(within(card).getAllByRole('button').map((b) => b.textContent)).toEqual(['open slice 3', 'open slice 7', 'open slice 8']);
    expect(await confirmButton()).toBeDisabled();
  });

  it('rc169 a lesion can be marked typical only after its slice was opened', async () => {
    const navigate = show();
    expect(await typicalTick(1)).toBeDisabled();
    expect(await typicalTick(3)).toBeDisabled();
    await openSlice(7);
    expect(navigate).toHaveBeenCalledWith(6);
    expect(await typicalTick(3)).not.toBeDisabled();
    expect(await typicalTick(1)).toBeDisabled();           // its own slice was not opened
  });

  it('rc169 nothing can be judged while the segmentation is not open, not drawn or has unsaved changes', async () => {
    seed('seg-2', 'seg-2');                                // another segmentation is open, this card is expanded
    show();
    await openSlice(3);
    for (const box of within(await screen.findByTestId('dis-lesions-to-judge')).getAllByRole('checkbox')) expect(box).toBeDisabled();
    act(() => { seed('seg-1', null); });                   // open, but the view on screen does not draw it
    await openSlice(3);
    for (const box of within(await screen.findByTestId('dis-lesions-to-judge')).getAllByRole('checkbox')) expect(box).toBeDisabled();
    act(() => { seed('seg-1', 'seg-1'); });
    await openSlice(3);
    await waitFor(async () => expect(await typicalTick(1)).not.toBeDisabled());
    act(() => { useSegmentationStore.setState({ hasUnsavedMaskChanges: true } as never); });   // the list is of the saved mask
    for (const box of within(await screen.findByTestId('dis-lesions-to-judge')).getAllByRole('checkbox')) expect(box).toBeDisabled();
  });

  it('rc169 while the segmentation is open but not drawn, the card says which view to use', async () => {
    seed('seg-1', null);
    show();
    expect(await screen.findByTestId('dis-judge-not-drawn')).toHaveTextContent(/Switch to the Standard view .* with Segmentation mode on/);
    act(() => { seed('seg-1', 'seg-1'); });
    await waitFor(() => expect(screen.queryByTestId('dis-judge-not-drawn')).not.toBeInTheDocument());
    expect(screen.getByTestId('dis-lesions-to-judge')).toBeInTheDocument();
  });

  it('rc169 while the segmentation is not open, the card asks to open it', async () => {
    seed('seg-2', 'seg-2');
    show();
    expect(await screen.findByTestId('dis-lesions-to-judge')).toBeInTheDocument();
    expect(screen.getByTestId('dis-open-to-confirm')).toBeInTheDocument();
    expect(screen.queryByTestId('dis-judge-not-drawn')).not.toBeInTheDocument();
  });

  it('rc169 more lesions than the list holds, or a size that was not checked, is said', async () => {
    getDISAssessment.mockResolvedValue(pending({ dis_lesion_counts: counts(57, 1, 0, 40), dis_lesions_size_checked: false }));
    show();
    expect(await screen.findByTestId('dis-judge-not-all-listed')).toHaveTextContent('The 40 largest of 57 are listed');
    expect(screen.getByTestId('dis-judge-size-not-checked')).toHaveTextContent(/under 3 mm does not count, even when it is ticked/);
  });

  it('rc169 with every size checked and every lesion listed neither notice is shown', async () => {
    show();
    await screen.findByTestId('dis-lesions-to-judge');
    expect(screen.queryByTestId('dis-judge-not-all-listed')).not.toBeInTheDocument();
    expect(screen.queryByTestId('dis-judge-size-not-checked')).not.toBeInTheDocument();
  });
});

describe('RC-169: Confirm needs a complete judgement', () => {
  it('rc169 Confirm stays off until every region has a typical lesion or the statement that none is', async () => {
    show();
    await openSlice(3);
    fireEvent.click(await typicalTick(1));
    expect(await confirmButton()).toBeDisabled();          // the juxtacortical region is not judged yet
    fireEvent.click(await confirmButton());
    expect(confirmSegmentationReview).not.toHaveBeenCalled();
    fireEvent.click(await noneTick('Juxtacortical'));
    expect(await confirmButton()).not.toBeDisabled();
    fireEvent.click(await typicalTick(1));                 // the tick taken back
    expect(await confirmButton()).toBeDisabled();
  });

  it('rc169 the confirmation sends the judgement, and the dialog names what is declared', async () => {
    show();
    await openSlice(3);
    await openSlice(7);
    fireEvent.click(await typicalTick(1));
    fireEvent.click(await typicalTick(3));
    fireEvent.click(await noneTick('Juxtacortical'));
    fireEvent.click(await confirmButton());
    await waitFor(() => expect(confirmSegmentationReview).toHaveBeenCalledTimes(1));
    expect(confirmSegmentationReview.mock.calls[0][4]).toEqual({ geometricRegionsReviewedSha256: null,
      displayedImageFileId: 'f.nii.gz', typicalLesions: [[2, 2, 2], [6, 2, 2]], regionsWithoutTypicalLesion: [2] });
    const dialog = (window.confirm as unknown as { mock: { calls: string[][] } }).mock.calls[0][0];
    expect(dialog).toContain('You also declare which lesions are typical of multiple sclerosis');
    expect(dialog).toContain('Periventricular (2 of 2 that can count): Lesion 1 (slice 3, 45 voxels), Lesion 3 (slice 7, 18 voxels)');
    expect(dialog).toContain('Juxtacortical (0 of 1 that can count): none is typical');
    expect(dialog).not.toContain('Infratentorial');        // no lesion there can count: nothing is declared about it
  });

  it('rc169 a typical lesion and "none is typical" exclude each other within a region, not across regions', async () => {
    show();
    await openSlice(3);
    await openSlice(8);
    fireEvent.click(await typicalTick(1));
    expect(await noneTick('Periventricular')).toBeDisabled();
    expect(await noneTick('Juxtacortical')).not.toBeDisabled();
    fireEvent.click(await noneTick('Juxtacortical'));
    expect(await typicalTick(2)).toBeDisabled();
    fireEvent.click(await noneTick('Juxtacortical'));      // taken back: its lesion can be marked again
    expect(await typicalTick(2)).not.toBeDisabled();
  });

  it('rc169 a confirmation refused by the person sends nothing and keeps the judgement', async () => {
    (window.confirm as unknown as { mockReturnValue: (v: boolean) => void }).mockReturnValue(false);
    show();
    fireEvent.click(await noneTick('Periventricular'));
    fireEvent.click(await noneTick('Juxtacortical'));
    fireEvent.click(await confirmButton());
    expect(confirmSegmentationReview).not.toHaveBeenCalled();
    expect(await noneTick('Periventricular')).toBeChecked();
  });

  it('rc169 no lesion that can count: nothing to judge, and the confirmation says so to the server', async () => {
    getDISAssessment.mockResolvedValue(pending({ dis_lesions: [], dis_lesion_counts: counts(0, 0, 0) }));
    show();
    fireEvent.click(await confirmButton());
    await waitFor(() => expect(confirmSegmentationReview).toHaveBeenCalledTimes(1));
    expect(screen.queryByTestId('dis-lesions-to-judge')).not.toBeInTheDocument();
    expect(confirmSegmentationReview.mock.calls[0][4]).toEqual(expect.objectContaining({ typicalLesions: [], regionsWithoutTypicalLesion: [] }));
  });

  it('rc169 a confirmation recorded before the rule says what is missing and can be given again', async () => {
    getDISAssessment.mockResolvedValue(pending({}, 'lesions_not_judged'));
    show();
    expect(await screen.findByTestId('dis-reason-not-judged')).toHaveTextContent(/does not say which lesions are typical/);
    expect(screen.queryByText(/No radiologist has confirmed/)).not.toBeInTheDocument();
    expect(await confirmButton()).toBeDisabled();
    fireEvent.click(await noneTick('Periventricular'));
    fireEvent.click(await noneTick('Juxtacortical'));
    expect(await confirmButton()).not.toBeDisabled();
  });

  it('rc169 the judgement is not offered before the AI draft has its own review', async () => {
    getDISAssessment.mockResolvedValue(pending({}, 'ai_review_missing'));
    show();
    await screen.findByTestId('dis-not-evaluated');
    expect(screen.queryByTestId('dis-lesions-to-judge')).not.toBeInTheDocument();
  });
});

describe('RC-169: a judgement never outlives the mask it was given for', () => {
  async function judgeAll() {
    await openSlice(3);
    fireEvent.click(await typicalTick(1));
    fireEvent.click(await noneTick('Juxtacortical'));
    await waitFor(async () => expect(await confirmButton()).not.toBeDisabled());
  }
  async function expectNothingJudged() {
    await waitFor(async () => expect(await typicalTick(1)).toBeDisabled());
    for (const box of within(await screen.findByTestId('dis-lesions-to-judge')).getAllByRole('checkbox')) expect(box).not.toBeChecked();
    expect(await confirmButton()).toBeDisabled();
  }

  it('rc169 another list clears every tick and statement', async () => {
    show();
    await judgeAll();
    getDISAssessment.mockResolvedValue(pending({ dis_lesions: [PV1, PV2], dis_lesion_counts: counts(2, 0, 0) }));
    fireEvent.click(screen.getByRole('button', { name: 'Analyze' }));
    await waitFor(() => expect(screen.getAllByTestId('dis-region-to-judge')).toHaveLength(1));
    await expectNothingJudged();
  });

  it('rc169 the same list on another mask clears them too; the same state read again does not', async () => {
    show();
    await judgeAll();
    fireEvent.click(screen.getByRole('button', { name: 'Analyze' }));
    await waitFor(() => expect(getDISAssessment).toHaveBeenCalledTimes(2));
    expect(await typicalTick(1)).toBeChecked();
    getDISAssessment.mockResolvedValue(pending({}, 'segmentation_not_confirmed', 'cd'.repeat(32)));
    fireEvent.click(screen.getByRole('button', { name: 'Analyze' }));
    await waitFor(() => expect(getDISAssessment).toHaveBeenCalledTimes(3));
    await expectNothingJudged();
  });

  it('rc169 another segmentation opened: nothing is judged when this one is opened again', async () => {
    show();
    await judgeAll();
    act(() => { seed('seg-2', 'seg-2', 'T9'); });
    act(() => { seed('seg-1', 'seg-1'); });
    await expectNothingJudged();
  });
});

describe('RC-169: the result names the lesions it counts', () => {
  const evaluated = (over: Record<string, unknown> = {}) => ({
    ...pending(), evaluation_status: 'evaluated', not_evaluated_reason: undefined, dis_met: false, dis_met_brain: false,
    brain_regions_with_lesions: 1, brain_regions_evaluated: 3, total_dis_regions: 5, total_topographies_involved: 1,
    supportive_specificity_markers: { central_vein_sign: null, paramagnetic_rim_lesion: null, csf_specific: null },
    region_details: {
      Periventricular: { label_id: 1, present: true, voxel_count: 63, qualifying_lesion_count: 1, confirmed_lesion_count: 2 },
      Juxtacortical: { label_id: 2, present: false, voxel_count: 27, qualifying_lesion_count: 0, confirmed_lesion_count: 1 },
      Infratentorial: { label_id: 3, present: false, voxel_count: 0, qualifying_lesion_count: 0, confirmed_lesion_count: 0 } },
    typical_lesions: [PV2], regions_without_typical_lesion: [2],
    segmentation_review: { status: 'confirmed', source: 'origin_not_recorded', reviewed_by: 'dr_rev', reviewed_at: 'x',
      reviewed_mask_sha256: DIGEST, current_mask_sha256: DIGEST },
    ...over });

  it('rc169 it names the typical lesions by number and slice, and the regions without any', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    show();
    const list = within(await screen.findByTestId('dis-typical-lesions')).getAllByRole('listitem').map((li) => li.textContent);
    expect(list).toEqual([
      'Periventricular (1 of 2 that can count): Lesion 3 (slice 7, 18 voxels)',
      'Juxtacortical (0 of 1 that can count): none is typical',
      'Infratentorial: no lesion that can count']);
    expect(screen.getByTestId('dis-typical-lesions')).toHaveTextContent(/judged typical of MS, one by one \(only these count\)/);
  });

  it('rc169 an evaluated result has no list to judge and no Confirm', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    show();
    await screen.findByTestId('dis-result');
    expect(screen.queryByTestId('dis-lesions-to-judge')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /confirm this segmentation/ })).not.toBeInTheDocument();
  });

  const judgeAgain = async () => fireEvent.click(await screen.findByRole('button', { name: 'Judge the lesions again' }));

  it('rc169 a judgement can be corrected: from the start, and the result of the new one replaces the first', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    show();
    await judgeAgain();
    expect(screen.queryByTestId('dis-result')).not.toBeInTheDocument();          // no result while he judges again
    expect(screen.getByTestId('dis-judging-again')).toHaveTextContent(/stays recorded until you confirm/);
    for (const box of within(screen.getByTestId('dis-lesions-to-judge')).getAllByRole('checkbox')) expect(box).not.toBeChecked();
    expect(await confirmButton()).toBeDisabled();
    await openSlice(3);
    fireEvent.click(await typicalTick(1));
    fireEvent.click(await noneTick('Juxtacortical'));
    getDISAssessment.mockResolvedValue(evaluated({ typical_lesions: [PV1] }));
    fireEvent.click(await confirmButton());
    await waitFor(() => expect(confirmSegmentationReview).toHaveBeenCalledTimes(1));
    expect(confirmSegmentationReview.mock.calls[0][4]).toMatchObject({
      typicalLesions: [PV1.first_voxel], regionsWithoutTypicalLesion: [2] });
    expect(await screen.findByTestId('dis-typical-lesions')).toHaveTextContent(/Lesion 1 \(slice 3, 45 voxels\)/);
    expect(screen.queryByTestId('dis-judging-again')).not.toBeInTheDocument();
  });

  it('rc169 leaving it as it was brings the first result back and records nothing', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    show();
    await judgeAgain();
    await openSlice(3);
    fireEvent.click(await typicalTick(1));
    fireEvent.click(await screen.findByRole('button', { name: 'Leave it as it was' }));
    expect(await screen.findByTestId('dis-typical-lesions')).toHaveTextContent(/Lesion 3 \(slice 7, 18 voxels\)/);
    expect(confirmSegmentationReview).not.toHaveBeenCalled();
    await judgeAgain();                                                          // and his first marks are not kept
    for (const box of within(screen.getByTestId('dis-lesions-to-judge')).getAllByRole('checkbox')) expect(box).not.toBeChecked();
  });

  it('rc169 a new confirmation that could not be read back never shows the result of the first one', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    show();
    await judgeAgain();
    fireEvent.click(await noneTick('Periventricular'));
    fireEvent.click(await noneTick('Juxtacortical'));
    getDISAssessment.mockRejectedValue(new Error('offline'));
    fireEvent.click(await confirmButton());
    expect(await screen.findByTestId('dis-confirmed-unread')).toBeInTheDocument();
    expect(screen.queryByTestId('dis-result')).not.toBeInTheDocument();
  });

  // -- what is on screen is what is stored (independent review of this change) --
  const again = (over: Record<string, unknown> = {}) => evaluated({ typical_lesions: [PV1],       // judged again meanwhile
    segmentation_review: { status: 'confirmed', source: 'origin_not_recorded', reviewed_by: 'dr_other', reviewed_at: 'y',
      reviewed_mask_sha256: DIGEST, current_mask_sha256: DIGEST }, ...over });
  const analyzeAgain = async () => {
    const reads = getDISAssessment.mock.calls.length;
    fireEvent.click(screen.getByRole('button', { name: 'Analyze' }));
    await waitFor(() => expect(getDISAssessment.mock.calls.length).toBeGreaterThan(reads));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Analyze' })).not.toBeDisabled());
  };

  it('rc169 the same confirmation read again does not interrupt the judgement; another one ends it', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    show();
    await judgeAgain();
    await openSlice(3);
    fireEvent.click(await typicalTick(1));
    getDISAssessment.mockResolvedValue(evaluated());                             // a new reply, the same confirmation
    await analyzeAgain();
    expect(screen.getByTestId('dis-judging-again')).toBeInTheDocument();
    expect(await typicalTick(1)).toBeChecked();
    getDISAssessment.mockResolvedValue(again());
    await analyzeAgain();
    expect(await screen.findByTestId('dis-typical-lesions')).toHaveTextContent(/Lesion 1 \(slice 3, 45 voxels\)/);
    expect(screen.queryByTestId('dis-judging-again')).not.toBeInTheDocument();
  });

  it('rc169 leaving it as it was shows what is stored now, not what was read before', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    show();
    await judgeAgain();
    getDISAssessment.mockResolvedValue(again());
    fireEvent.click(await screen.findByRole('button', { name: 'Leave it as it was' }));
    expect(await screen.findByTestId('dis-typical-lesions')).toHaveTextContent(/Lesion 1 \(slice 3, 45 voxels\)/);
  });

  it('rc169 what is stored cannot be read: no result is shown, and it can be tried again', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    show();
    await judgeAgain();
    getDISAssessment.mockRejectedValue(new Error('offline'));
    fireEvent.click(await screen.findByRole('button', { name: 'Leave it as it was' }));
    expect(await screen.findByText('The DIS result could not be read from the server. Try again.')).toBeInTheDocument();
    expect(screen.queryByTestId('dis-result')).not.toBeInTheDocument();
    getDISAssessment.mockResolvedValue(evaluated());
    fireEvent.click(await screen.findByRole('button', { name: 'Leave it as it was' }));
    expect(await screen.findByTestId('dis-typical-lesions')).toHaveTextContent(/Lesion 3 \(slice 7, 18 voxels\)/);
  });

  it('rc169 a confirmation without an answer: what is stored is read again, and it is what is shown', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    show();
    await judgeAgain();
    await openSlice(3);
    fireEvent.click(await typicalTick(1));
    fireEvent.click(await noneTick('Juxtacortical'));
    confirmSegmentationReview.mockRejectedValue(new Error('timeout of 30000ms exceeded'));      // recorded all the same
    getDISAssessment.mockResolvedValue(again());
    fireEvent.click(await confirmButton());
    expect(await screen.findByTestId('dis-typical-lesions')).toHaveTextContent(/Lesion 1 \(slice 3, 45 voxels\)/);
  });

  it('rc169 a refused confirmation keeps the marks, says why and shows no earlier result', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    show();
    await judgeAgain();
    await openSlice(3);
    fireEvent.click(await typicalTick(1));
    fireEvent.click(await noneTick('Juxtacortical'));
    confirmSegmentationReview.mockRejectedValue({ response: { data: { error: { message: 'Not the mask you checked' } } } });
    const reads = getDISAssessment.mock.calls.length;
    fireEvent.click(await confirmButton());
    expect(await screen.findByText('Not the mask you checked')).toBeInTheDocument();
    await waitFor(() => expect(getDISAssessment.mock.calls.length).toBe(reads + 1));
    expect(await typicalTick(1)).toBeChecked();
    expect(screen.queryByTestId('dis-result')).not.toBeInTheDocument();
  });

  it('rc169 the same judgement given again (nothing new is stored) also ends with its result on screen', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    show();
    await judgeAgain();
    await openSlice(7);
    fireEvent.click(await typicalTick(3));
    fireEvent.click(await noneTick('Juxtacortical'));
    fireEvent.click(await confirmButton());
    expect(await screen.findByTestId('dis-typical-lesions')).toHaveTextContent(/Lesion 3 \(slice 7, 18 voxels\)/);
  });

  it('rc169 every reading of the result carries the evidence marked on screen', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    show();
    const cord = () => screen.findByRole('checkbox', { name: 'Spinal cord' });
    fireEvent.click(await cord());
    await waitFor(() => expect(getDISAssessment).toHaveBeenLastCalledWith('seg-1', { spinal_cord_involved: true }));
    await waitFor(async () => expect(await cord()).not.toBeDisabled());
    await analyzeAgain();
    expect(getDISAssessment).toHaveBeenLastCalledWith('seg-1', { spinal_cord_involved: true });
    await judgeAgain();
    fireEvent.click(await noneTick('Periventricular'));
    fireEvent.click(await noneTick('Juxtacortical'));
    getDISAssessment.mockResolvedValue(again());
    fireEvent.click(await confirmButton());
    await screen.findByTestId('dis-result');
    expect(getDISAssessment).toHaveBeenLastCalledWith('seg-1', { spinal_cord_involved: true });
    expect(await cord()).toBeChecked();
    fireEvent.click(await cord());                                               // and none once it is cleared
    await waitFor(() => expect(getDISAssessment).toHaveBeenLastCalledWith('seg-1'));
  });

  it('rc169 evidence whose result could not be read does not stay marked, and the card says so', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    show();
    const nerve = () => screen.findByRole('checkbox', { name: 'Optic nerve' });
    await nerve();
    getDISAssessment.mockRejectedValue(new Error('offline'));
    fireEvent.click(await nerve());
    expect(await screen.findByText('The DIS result could not be read from the server. Try again.')).toBeInTheDocument();
    expect(await nerve()).not.toBeChecked();
    getDISAssessment.mockResolvedValue(evaluated());
    fireEvent.click(await nerve());
    await waitFor(async () => expect(await nerve()).toBeChecked());
    await waitFor(() => expect(screen.queryByText('The DIS result could not be read from the server. Try again.')).not.toBeInTheDocument());
  });

  it('rc169 a reading that fails while a newer one is under way changes neither the boxes nor the message', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    show();
    const nerve = () => screen.findByRole('checkbox', { name: 'Optic nerve' });
    await nerve();
    let fail: (e: Error) => void = () => undefined;
    getDISAssessment.mockReturnValueOnce(new Promise((_, reject) => { fail = reject; }));
    fireEvent.click(await nerve());
    await analyzeAgain();                                                        // carries the box too, and is answered
    expect(getDISAssessment).toHaveBeenLastCalledWith('seg-1', { optic_nerve_involved: true });
    await act(async () => { fail(new Error('offline')); });
    expect(await nerve()).toBeChecked();
    expect(screen.queryByText('The DIS result could not be read from the server. Try again.')).not.toBeInTheDocument();
  });

  it.each([['spinal_cord_evaluated'], ['optic_nerve_evaluated']])(
    'rc169 a result that is not met, with %s: it does not say that they were not assessed', async (flag) => {
      getDISAssessment.mockResolvedValue(evaluated({ [flag]: true }));
      show();
      const text = await screen.findByTestId('dis-interpretation-not-met');
      expect(text).toHaveTextContent(/does not exclude multiple sclerosis: it reads the brain MRI only/);
      expect(text).not.toHaveTextContent(/were not assessed/);
    });

  it('rc169 judging again is offered only on the open segmentation, and only when a lesion can count', async () => {
    getDISAssessment.mockResolvedValue(evaluated({ regions: { ...pending().regions, dis_lesions: [], dis_lesion_counts: counts(0, 0, 0) } }));
    show();
    await screen.findByTestId('dis-result');
    expect(screen.queryByTestId('dis-judge-again')).not.toBeInTheDocument();
  });

  it('rc169 judging again is not offered on a segmentation that is not open', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    seed('seg-2', 'seg-2');
    show();
    await screen.findByTestId('dis-result');
    expect(screen.queryByTestId('dis-judge-again')).not.toBeInTheDocument();
  });

  it('rc169 a result that is not met says that it does not exclude multiple sclerosis; a met one keeps its own words', async () => {
    getDISAssessment.mockResolvedValue(evaluated());
    const { unmount } = render(<LesionDashboard segmentationId="seg-1" />);
    expect(await screen.findByTestId('dis-interpretation-not-met')).toHaveTextContent(/does not exclude multiple sclerosis/);
    expect(screen.queryByTestId('dis-interpretation')).not.toBeInTheDocument();
    unmount();
    getDISAssessment.mockResolvedValue(evaluated({ dis_met: true, dis_met_brain: true, brain_regions_with_lesions: 2 }));
    render(<LesionDashboard segmentationId="seg-1" />);
    expect(await screen.findByTestId('dis-interpretation')).toBeInTheDocument();
    expect(screen.queryByTestId('dis-interpretation-not-met')).not.toBeInTheDocument();
  });
});

describe('RC-169: the three languages', () => {
  const read = (lang: string) => JSON.parse(fs.readFileSync(path.resolve(__dirname, `../i18n/locales/${lang}.json`), 'utf8')).disReview;
  const slots = (text: string) => [...text.matchAll(/{{\w+}}/g)].map((m) => m[0]).sort();

  it('rc169 every text of the DIS review has the same placeholders in English, Spanish and German', () => {
    const en = read('en');
    for (const lang of ['es', 'de']) {
      const other = read(lang);
      for (const [key, text] of Object.entries(en)) {
        expect([...new Set(slots(other[key] ?? ''))], `${lang} ${key}`).toEqual([...new Set(slots(text as string))]);
      }
    }
  });

  it('rc169 the judgement texts are written in each language', () => {
    const [en, es, de] = [read('en'), read('es'), read('de')];
    for (const key of ['reasonNotJudged', 'judgeTitle', 'judgeSizeNotChecked', 'judgeRegion', 'judgeNotAllListed', 'judgeTypical',
      'judgeNone', 'confirmJudgement', 'judgedNone', 'judgedNothing', 'typicalTitle', 'judgeAgain', 'judgeAgainTitle',
      'judgeAgainNote', 'judgeAgainCancel', 'notRead']) {
      expect(new Set([en[key], es[key], de[key]]).size, key).toBe(3);
    }
  });

  it('rc169 the not-met text with evidence marked is written in each language, and in English it is the one of the card', () => {
    const [en, es, de] = ['en', 'es', 'de'].map((lang) => JSON.parse(
      fs.readFileSync(path.resolve(__dirname, `../i18n/locales/${lang}.json`), 'utf8')).lesions);
    expect(en.disInterpretationNotMetBrain).toBe(DIS_INTERPRETATION_NOT_MET_BRAIN_EN);
    expect(es.disInterpretationNotMetBrain).toMatch(/no excluye la esclerosis múltiple: lee solo la resonancia del cerebro/);
    expect(de.disInterpretationNotMetBrain).toMatch(/schließt eine Multiple Sklerose nicht aus: Es stützt sich allein auf die MRT/);
  });
});
