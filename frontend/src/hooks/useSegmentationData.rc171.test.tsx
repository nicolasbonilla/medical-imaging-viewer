/**
 * PRB-043 RC-171 (REQ-SAFE-088 (e)) — after a save, and after a conflict with another person's save, the page shows what the
 * server holds, as a whole: each reading with the classification that numbers it, the lesion table with its time, the labels.
 *  - a reading of a lesion that the save changed is not shown nor counted, also when the lesion panel was closed;
 *  - "Discard and load": the readings of the other version were put, by number, on the lesions of the table on screen;
 *  - "Replace the newer version with mine": nothing was read again;
 *  - what cannot be read is said: no reading is shown, or nothing is discarded.
 * The real save (useSegmentationData), the real lesion panel and the real question about the conflict, on a server of this
 * file. The mask: 8 slices of 4 x 5.
 */
import React from 'react';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const apiGet = vi.fn();
const apiPut = vi.fn();
vi.mock('@/services/apiClient', () => ({
  apiClient: { get: (...a: unknown[]) => apiGet(...a), put: (...a: unknown[]) => apiPut(...a), post: vi.fn() },
}));
const getSegmentation = vi.fn();
const annotateLesions = vi.fn();
vi.mock('@/api/segmentation', () => ({
  segmentationAPI: {
    getSegmentation: (...a: unknown[]) => getSegmentation(...a),
    annotateLesions: (...a: unknown[]) => annotateLesions(...a),
    listSegmentationsByFileIds: vi.fn().mockResolvedValue([]),
    analyzeLesions: vi.fn(),
    classifyRegions: vi.fn(),
    getDISAssessment: vi.fn(async () => ({ segmentation_id: 'seg-1', evaluation_status: 'not_evaluated',
      not_evaluated_reason: 'segmentation_not_confirmed', message: 'Not evaluated', dis_criteria_version: 'McDonald 2024' })),
  },
}));
const toastError = vi.fn();
vi.mock('sonner', () => ({ toast: { loading: vi.fn(), success: vi.fn(), warning: vi.fn(), info: vi.fn(),
  error: (...a: unknown[]) => toastError(...a) } }));

import i18n from '@/i18n/config';
import { useSegmentationData } from './useSegmentationData';
import { LesionDashboard } from '@/components/LesionDashboard';
import { SegmentationConflictDialog } from '@/components/SegmentationConflictDialog';
import { useSegmentationStore } from '@/store/useSegmentationStore';
import { useViewerStore } from '@/store/useViewerStore';
import { MAGNIMS_LESION_LABELS } from '@/types/segmentation';

const FILE = 'patients/p1/studies/s1/flair.nii.gz';
const [D, H, W] = [8, 4, 5];
const NAMES_BEFORE = [{ id: 0, name: 'Background', color: '#000000', opacity: 0, visible: false },
  { id: 1, name: 'Lesion', color: '#FF0000', opacity: 0.5, visible: true }];

/** What the server holds for lesions on these slices (0-based), numbered in the order of the slices. */
function version(slices: number[], readings: Record<number, string>, over: Record<string, unknown> = {}, meta: Record<string, unknown> = {}) {
  const at = (z: number) => ({ z, y: 1, x: 1 });
  const positive = Object.values(readings).filter((v) => v === 'positive').length;
  return {
    segmentation_id: 'seg-1', file_id: FILE, total_slices: D,
    metadata: {
      file_id: FILE, created_at: 'T0', modified_at: 'T1', labels: MAGNIMS_LESION_LABELS, ...meta,
      analysis_data: {
        analysis_mask_modified_at: 'T1',
        lesion_analysis: {
          segmentation_id: 'seg-1', total_count: slices.length, total_burden_mm3: 36, total_burden_ml: 0.036, unique_labels: [1],
          regions: { Periventricular: { lesion_count: slices.length, total_volume_mm3: 36, total_volume_ml: 0.036 } },
          size_distribution: { small: slices.length, medium: 0, large: 0 },
          lesions: slices.map((z, i) => ({ id: i + 1, label_id: 1, region: 'Periventricular', voxel_count: 12, volume_mm3: 36,
            volume_ml: 0.036, size_category: 'small', centroid: at(z) })),
        },
        classification: {
          segmentation_id: 'seg-1', method: 'msmask', total_classified: slices.length, classified_lesion_footprint_sha256: slices.join('-'),
          classification_summary: { Periventricular: slices.length },
          lesions: slices.map((z, i) => ({ lesion_id: i + 1, region_id: 1, region: 'Periventricular', confidence: null, volume_mm3: 36,
            volume_ml: 0.036, voxel_count: 12, centroid: at(z), distances_mm: { to_ventricle: 1, to_cortex: 9, to_infratentorial: 30 } })),
        },
        lesion_annotations: Object.entries(readings).map(([id, cvs]) => ({ lesion_id: Number(id), cvs_status: cvs, prl_status: null })),
        cvs_summary: positive ? { total_evaluated: positive, cvs_positive: positive, cvs_negative: 0, meets_select6: false } : null,
        prl_summary: null, readings_waiting: 0, ...over,
      },
    },
  };
}

/** The stored mask: one voxel on each of these slices. */
function drawing(slices: number[]) {
  const buffer = new ArrayBuffer(12 + D * H * W);
  [D, H, W].forEach((n, i) => new DataView(buffer).setUint32(4 * i, n, true));
  const mask = new Uint8Array(buffer, 12);
  for (const z of slices) mask[z * H * W + W + 1] = 1;
  return { data: buffer, headers: { 'x-mask-generation': '1' } };
}

let page: ReturnType<typeof useSegmentationData>;
let showPanel: (shown: boolean) => void;
/** The save and its question, always there, and the panel, which goes when its section is folded (as in the viewer). */
function Page({ panel }: { panel: boolean }) {
  const [shown, setShown] = React.useState(panel);
  showPanel = setShown;
  page = useSegmentationData({});
  const { state, dismissConflict } = page.segmentationMask;
  return (
    <>
      <SegmentationConflictDialog conflict={state.conflict} busy={state.isSaving || state.isLoading || page.isReadingOther}
        onOverwrite={() => { void page.overwriteSegmentation(); }} onDiscardReload={() => { void page.discardAndReload(); }}
        onDismiss={dismissConflict} />
      {shown && <LesionDashboard segmentationId="seg-1" />}
    </>
  );
}

const store = () => useSegmentationStore.getState();
const settle = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function open(seg: ReturnType<typeof version>, slices: number[], { panel = true } = {}) {
  apiGet.mockResolvedValue(drawing(slices));
  useSegmentationStore.setState({ currentSegmentation: seg } as never);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={client}><Page panel={panel} /></QueryClientProvider>);
  await settle();
}
const draw = (sliceIndex: number) => act(() => {
  page.segmentationMask.paintStroke({ x: 3, y: 2, sliceIndex, brushSize: 1, labelId: 1, erase: false });
});
const save = () => act(async () => { await page.saveSegmentation(); });
/** The central vein of the lesion on each slice, as the panel says it (slices counted from 1). */
const readings = () => Object.fromEntries(screen.queryAllByLabelText(/^CVS of/).map((e) =>
  [Number(/slice (\d+)/.exec(e.getAttribute('aria-label')!)![1]), (e as HTMLSelectElement).value]));
const outdated = () => screen.queryByTestId('lesion-analysis-outdated') !== null;
const press = (name: string) => act(async () => { fireEvent.click(await screen.findByRole('button', { name })); });
const refuseTheSave = () => apiPut.mockRejectedValueOnce(Object.assign(new Error('Conflict'), { response: { status: 409, data: {} } }));
const offline = () => new Promise<never>((_, reject) => { setTimeout(() => reject(new Error('offline')), 0); });      // as a network fails: not at once
const discardAndLoad = async () => {
  await press('Discard my edits and load the newer version…');
  await press('Discard and load');
  await settle();
};
function later<T>() {
  let answer!: (v: T) => void;
  const promise = new Promise<T>((r) => { answer = r; });
  return { promise, answer };
}

beforeEach(async () => {
  await i18n.changeLanguage('en');
  for (const f of [apiGet, apiPut, getSegmentation, annotateLesions, toastError]) f.mockReset();
  apiPut.mockResolvedValue({ data: { durable: true, generation: 2 } });
  store().reset?.();
  useSegmentationStore.setState({ currentSegmentation: null, activeSegmentation: null, drawingPausedOn: [], hasUnsavedMaskChanges: false,
    selectedLesion: null } as never);
  useViewerStore.setState({ currentStudyId: 's1', allFileIds: [], currentSeries: null });
});
afterEach(() => { vi.useRealTimers(); });

describe('RC-171: after a save, the readings are those of the lesions as they are drawn', () => {
  // the lesion of slice 3 was drawn on: its reading waits
  const afterTheSave = version([2, 6], {}, { readings_waiting: 1 }, { modified_at: 'T2' });

  it('rc171 a reading of a lesion that the save changed is not shown nor counted, and is said to wait', async () => {
    getSegmentation.mockResolvedValue(afterTheSave);
    await open(version([2, 6], { 1: 'positive' }), [2, 6]);
    expect(readings()).toEqual({ 3: 'positive', 7: '' });
    draw(2);
    expect(getSegmentation).not.toHaveBeenCalled();
    await save();
    await waitFor(() => expect(readings()).toEqual({ 3: '', 7: '' }));
    expect(screen.queryByTestId('cvs-prl-readings')).toBeNull();
    expect(screen.getByTestId('readings-waiting')).toBeInTheDocument();
    expect(outdated()).toBe(true);                              // the table is of the drawing from before
  });

  it('rc171 also when the panel was closed while it was saved', async () => {
    getSegmentation.mockResolvedValue(afterTheSave);
    await open(version([2, 6], { 1: 'positive' }), [2, 6], { panel: false });
    draw(2);
    await save();
    act(() => showPanel(true));
    await waitFor(() => expect(screen.getByTestId('readings-waiting')).toBeInTheDocument());
    expect(readings()).toEqual({ 3: '', 7: '' });
    expect(outdated()).toBe(true);
  });

  it('rc171 a reading stored while they were being read again stays', async () => {
    const answer = later<unknown>();
    getSegmentation.mockReturnValueOnce(answer.promise)
      .mockResolvedValue(version([2, 6], { 1: 'positive', 2: 'negative' }, {}, { modified_at: 'T2' }));
    annotateLesions.mockResolvedValue({ lesion_annotations: [{ lesion_id: 1, cvs_status: 'positive' }, { lesion_id: 2, cvs_status: 'negative' }],
      cvs_summary: null, prl_summary: null, readings_waiting: 0 });
    await open(version([2, 6], { 1: 'positive' }), [2, 6]);
    draw(4);
    await save();
    vi.useFakeTimers({ shouldAdvanceTime: true });
    fireEvent.change(screen.getByLabelText(/^CVS of .*slice 7/), { target: { value: 'negative' } });
    await act(async () => { vi.advanceTimersByTime(1100); });
    await waitFor(() => expect(annotateLesions).toHaveBeenCalledTimes(1));
    await act(async () => { answer.answer(version([2, 6], { 1: 'positive' }, {}, { modified_at: 'T2' })); });
    expect(readings()).toEqual({ 3: 'positive', 7: 'negative' });
    await waitFor(() => expect(getSegmentation).toHaveBeenCalledTimes(2));
    expect(readings()).toEqual({ 3: 'positive', 7: 'negative' });
  });

  it('rc171 when they cannot be read again none is shown, and how many there are is said', async () => {
    getSegmentation.mockRejectedValue(new Error('offline'));
    await open(version([2, 6], { 1: 'positive', 2: 'negative' }, { readings_waiting: 1 }), [2, 6]);
    draw(2);
    await save();
    await waitFor(() => expect(readings()).toEqual({ 3: '', 7: '' }));
    expect(screen.queryByTestId('cvs-prl-readings')).toBeNull();
    expect(screen.getByTestId('readings-waiting')).toHaveTextContent('3');
  });

  it('rc171 without an analysis nothing is asked for again', async () => {
    const plain = version([2, 6], {});
    await open({ ...plain, metadata: { ...plain.metadata, analysis_data: null } } as never, [2, 6]);
    draw(2);
    await save();
    expect(apiPut).toHaveBeenCalledTimes(1);
    expect(getSegmentation).not.toHaveBeenCalled();
  });
});

describe('RC-171: two people saved the same segmentation', () => {
  // this page: lesions on slices 3 and 7, the one of slice 3 read as positive. The other person added one on slice 1, saved,
  // classified the regions again (the lesion of slice 3 is number 2 from then on) and read the new one as negative.
  const mine = () => version([2, 6], { 1: 'positive' }, {}, { labels: NAMES_BEFORE });
  const theirs = version([0, 2, 6], { 1: 'negative', 2: 'positive' }, { analysis_mask_modified_at: 'T5' }, { modified_at: 'T5' });

  it('rc171 "Discard and load": every reading is on its own lesion, with the other table and the other labels', async () => {
    refuseTheSave();
    getSegmentation.mockResolvedValue(theirs);
    await open(mine(), [2, 6]);
    draw(4);
    await save();
    expect(readings()).toEqual({ 3: 'positive', 7: '' });
    apiGet.mockResolvedValue(drawing([0, 2, 6]));
    await discardAndLoad();
    await waitFor(() => expect(readings()).toEqual({ 1: 'negative', 3: 'positive', 7: '' }));
    expect(outdated()).toBe(false);
    await waitFor(() => expect(screen.queryByRole('dialog')).toBeNull());
    expect(page.segmentationMask.getMaskSnapshot()).toEqual(new Uint8Array(drawing([0, 2, 6]).data, 12));
    expect(store().currentSegmentation?.metadata?.labels).toEqual(MAGNIMS_LESION_LABELS);
    expect(store().activeSegmentation?.labels.map((l) => l.name)).toEqual(MAGNIMS_LESION_LABELS.map((l) => l.name));    // the ones drawn
  });

  it.each([
    ['what is stored about it', () => getSegmentation.mockImplementationOnce(offline).mockResolvedValue(theirs)],
    ['its mask', () => { getSegmentation.mockResolvedValue(theirs); apiGet.mockImplementationOnce(offline); }],
  ])('rc171 when %s cannot be read nothing is discarded, it is said, and it can be tried again', async (_what, cannotBeRead) => {
    refuseTheSave();
    await open(mine(), [2, 6]);
    draw(4);
    await save();
    const drawn = page.segmentationMask.getMaskSnapshot()!.slice();
    apiGet.mockResolvedValue(drawing([0, 2, 6]));
    cannotBeRead();
    await discardAndLoad();
    await waitFor(() => expect(toastError).toHaveBeenCalledTimes(1));
    expect(String(toastError.mock.calls[0][0])).toMatch(/Nothing was discarded/);
    expect(page.segmentationMask.getMaskSnapshot()).toEqual(drawn);
    expect(store().hasUnsavedMaskChanges).toBe(true);
    expect(readings()).toEqual({ 3: 'positive', 7: '' });
    await press('Discard and load');                            // the question is still there, and answers
    await waitFor(() => expect(readings()).toEqual({ 1: 'negative', 3: 'positive', 7: '' }));
  });

  it('rc171 "Replace the newer version with mine": the table is outdated, and the readings and the labels are the stored ones', async () => {
    refuseTheSave();
    // the lesions of my drawing are other ones: the two readings of the other version wait
    getSegmentation.mockResolvedValue(version([0, 2, 6], {}, { analysis_mask_modified_at: 'T5', readings_waiting: 2 }, { modified_at: 'T6' }));
    await open(mine(), [2, 6]);
    draw(4);
    await save();
    await press('Replace the newer version with mine');
    await waitFor(() => expect(screen.getByTestId('readings-waiting')).toHaveTextContent('2'));
    expect(apiPut.mock.calls[1][2].headers['X-Overwrite']).toBe('true');
    expect(readings()).toEqual({ 1: '', 3: '', 7: '' });
    expect(outdated()).toBe(true);
    expect(store().activeSegmentation?.labels.map((l) => l.name)).toEqual(MAGNIMS_LESION_LABELS.map((l) => l.name));
  });

  it('rc171 the message exists in the three languages, and the viewer asks this page, not the mask alone', () => {
    const texts = ['en', 'es', 'de'].map((lng) => i18n.getResource(lng, 'translation', 'saveConflict.notRead'));
    expect(new Set(texts).size).toBe(3);
    const viewer = readFileSync(resolve(__dirname, '../components/ImageViewer2D.tsx'), 'utf-8');
    expect(viewer).toContain('onOverwrite={() => { void overwriteSegmentation(); }}');
    expect(viewer).toContain('onDiscardReload={() => { void discardAndReload(); }}');
    expect(viewer).toContain('|| isReadingOther}');
  });
});
