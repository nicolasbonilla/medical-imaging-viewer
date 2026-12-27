/**
 * PRB-042 RC-170 (REQ-SAFE-074 (g)) — the lesion card while the server classifies the regions of the open mask:
 *  - the drawing of that mask is paused until the classified one is loaded, and is possible again whatever happens;
 *  - another segmentation opened meanwhile is not reloaded (its strokes would be lost);
 *  - one classification at a time, also when the panel was closed and opened again while it ran;
 *  - a segmentation saved again meanwhile is said, in the language of the page.
 * And the "Outdated" mark goes only with a new analysis, made of the mask as it was when it was asked for.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, fireEvent, render, screen, waitFor } from '@testing-library/react';

const classifyRegions = vi.fn();
const analyzeLesions = vi.fn();
const annotateLesions = vi.fn();
vi.mock('@/api/segmentation', () => ({
  segmentationAPI: {
    getDISAssessment: vi.fn(async () => ({ segmentation_id: 'seg-1', evaluation_status: 'not_evaluated',
      not_evaluated_reason: 'segmentation_not_confirmed', message: 'Not evaluated', dis_criteria_version: 'McDonald 2024' })),
    getSegmentation: vi.fn(async () => ({ segmentation_id: 'seg-1', metadata: {} })),
    analyzeLesions: (...a: unknown[]) => analyzeLesions(...a),
    classifyRegions: (...a: unknown[]) => classifyRegions(...a),
    annotateLesions: (...a: unknown[]) => annotateLesions(...a),
  },
}));
vi.mock('sonner', () => ({ toast: { loading: vi.fn(), success: vi.fn(), error: vi.fn() } }));

import i18n from '@/i18n/config';
import { LesionDashboard } from './LesionDashboard';
import { useSegmentationStore } from '@/store/useSegmentationStore';
import { MAGNIMS_LESION_LABELS } from '@/types/segmentation';

const ANALYSIS = {
  segmentation_id: 'seg-1', total_count: 1, total_burden_mm3: 36, total_burden_ml: 0.036, unique_labels: [1],
  lesions: [{ id: 1, label_id: 1, region: 'Periventricular', voxel_count: 12, volume_mm3: 36, volume_ml: 0.036,
    size_category: 'small', centroid: { z: 1, y: 1, x: 1 } }],
  regions: { Periventricular: { lesion_count: 1, total_volume_mm3: 36, total_volume_ml: 0.036 } },
  size_distribution: { small: 1, medium: 0, large: 0 },
};
const TABLE = {
  segmentation_id: 'seg-1', method: 'msmask', total_classified: 1, classification_summary: { Periventricular: 1 },
  classified_lesion_footprint_sha256: 'aa', mask_updated: true, labels_updated: true,
  lesions: [{ lesion_id: 1, region_id: 1, region: 'Periventricular', confidence: null, volume_mm3: 36, volume_ml: 0.036,
    voxel_count: 12, centroid: { z: 1, y: 1, x: 1 }, distances_mm: { to_ventricle: 1, to_cortex: 9, to_infratentorial: 30 } }],
};
const reload = vi.fn(async () => true);
const store = () => useSegmentationStore.getState();
const paused = () => store().drawingPausedOn;
const segmentation = (id: string, analysis_data: unknown = { lesion_analysis: ANALYSIS, classification: TABLE, analysis_mask_modified_at: 'T1' }) => ({
  segmentation_id: id, file_id: 'f.nii.gz', total_slices: 2,
  metadata: { file_id: 'f.nii.gz', created_at: 'T0', modified_at: 'T1', labels: MAGNIMS_LESION_LABELS, analysis_data },
});

function open() {
  useSegmentationStore.setState({
    currentSegmentation: segmentation('seg-1'), activeSegmentation: { id: 'seg-1', labels: MAGNIMS_LESION_LABELS },
    hasUnsavedMaskChanges: false, drawingPausedOn: [], maskDigestCallback: vi.fn().mockResolvedValue('ab'.repeat(32)),
    maskValuesCallback: vi.fn(() => [1]), reloadMaskCallback: reload,
  } as never);
  return render(<LesionDashboard segmentationId="seg-1" />);
}
const classify = () => act(async () => { fireEvent.click(screen.getByRole('button', { name: i18n.t('classify.classify') })); });
function later<T>() {
  let answer!: (v: T) => void;
  let refuse!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => { answer = res; refuse = rej; });
  return { promise, answer, refuse };
}

beforeEach(async () => {
  await i18n.changeLanguage('en');
  for (const f of [classifyRegions, analyzeLesions, annotateLesions, reload]) f.mockReset();
  reload.mockResolvedValue(true);
  analyzeLesions.mockResolvedValue(ANALYSIS);
});
afterEach(async () => { await i18n.changeLanguage('en'); });

describe('RC-170: drawing is paused while the regions of the open mask are classified', () => {
  it('rc170 prb042 from the request until the classified mask is loaded', async () => {
    const answer = later<unknown>();
    const loaded = later<boolean>();
    classifyRegions.mockReturnValue(answer.promise);
    reload.mockReturnValue(loaded.promise);
    open();
    await classify();
    expect(classifyRegions).toHaveBeenCalledTimes(1);
    expect(paused()).toEqual(['seg-1']);
    await act(async () => { answer.answer(TABLE); });
    expect(reload).toHaveBeenCalledTimes(1);
    expect(paused()).toEqual(['seg-1']);                       // the classified mask is on its way
    await act(async () => { loaded.answer(true); });
    await waitFor(() => expect(paused()).toEqual([]));
  });

  it('rc170 prb042 it ends when the classification fails too, and the reason of the server is shown', async () => {
    classifyRegions.mockRejectedValue(Object.assign(new Error('Request failed with status code 500'),
      { response: { status: 500, data: { error: { code: 'X', message: 'The voxel sizes of the image could not be read.' } } } }));
    open();
    await classify();
    expect(await screen.findByText('The voxel sizes of the image could not be read.')).toBeInTheDocument();
    expect(paused()).toEqual([]);
    expect(reload).not.toHaveBeenCalled();
  });

  it('rc170 prb042 another segmentation opened meanwhile is not reloaded', async () => {
    const answer = later<unknown>();
    classifyRegions.mockReturnValue(answer.promise);
    open();
    await classify();
    act(() => { useSegmentationStore.setState({ currentSegmentation: segmentation('seg-2', null) } as never); });
    await act(async () => { answer.answer(TABLE); });
    await waitFor(() => expect(paused()).toEqual([]));
    expect(reload).not.toHaveBeenCalled();
    expect(store().currentSegmentation?.metadata?.analysis_data).toBeNull();     // nor given the results of the first
  });

  it('rc170 prb042 a panel closed and opened again meanwhile starts no second classification: the pause would end with the first', async () => {
    const answer = later<unknown>();
    classifyRegions.mockReturnValue(answer.promise);
    const first = open();
    await classify();
    first.unmount();                                           // its section was folded
    render(<LesionDashboard segmentationId="seg-1" />);
    const button = screen.getByRole('button', { name: i18n.t('classify.classifying') });
    expect(button).toBeDisabled();
    expect(screen.getByLabelText(/^CVS of lesion 1/)).toBeDisabled();
    fireEvent.click(button);
    expect(classifyRegions).toHaveBeenCalledTimes(1);
    expect(paused()).toEqual(['seg-1']);
    await act(async () => { answer.answer(TABLE); });
    await waitFor(() => expect(paused()).toEqual([]));
    expect(screen.getByRole('button', { name: i18n.t('classify.classify') })).toBeEnabled();
    expect(screen.getByLabelText(/^CVS of lesion 1/)).toBeEnabled();
  });

  it.each([
    ['en', /saved again while its regions were being classified/],
    ['es', /se guardó de nuevo mientras se clasificaban sus regiones/],
    ['de', /wurde erneut gespeichert, während ihre Regionen klassifiziert wurden/],
  ])('rc170 prb042 a segmentation saved again meanwhile is said in %s', async (lng, text) => {
    await i18n.changeLanguage(lng);
    classifyRegions.mockRejectedValue(Object.assign(new Error('Conflict'), { response: { status: 409, data: { error: { message: 'x' } } } }));
    open();
    await classify();
    expect(await screen.findByText(text)).toBeInTheDocument();
    expect(paused()).toEqual([]);
  });
});

describe('RC-171: the "Outdated" mark of the lesion table', () => {
  const savedLater = () => act(() => {
    const cur = store().currentSegmentation!;
    store().setCurrentSegmentation({ ...cur, metadata: { ...cur.metadata, modified_at: 'T2' } } as never);
  });

  it('rc171 storing a reading does not remove it', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    annotateLesions.mockResolvedValue({ lesion_annotations: [{ lesion_id: 1, cvs_status: 'positive', prl_status: null }],
      cvs_summary: null, prl_summary: null, readings_waiting: 0 });
    open();
    expect(screen.queryByTestId('lesion-analysis-outdated')).toBeNull();
    savedLater();
    expect(screen.getByTestId('lesion-analysis-outdated')).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(/^CVS of lesion 1/), { target: { value: 'positive' } });
    await act(async () => { vi.advanceTimersByTime(1100); });
    await waitFor(() => expect(annotateLesions).toHaveBeenCalledTimes(1));
    expect(screen.getByTestId('lesion-analysis-outdated')).toBeInTheDocument();
    vi.useRealTimers();
  });

  it('rc171 an analysis asked for before a save is of the mask before it; a new one removes the mark', async () => {
    const answer = later<unknown>();
    analyzeLesions.mockReturnValueOnce(answer.promise);
    open();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Analyze' })); });
    savedLater();
    await act(async () => { answer.answer(ANALYSIS); });
    expect(screen.getByTestId('lesion-analysis-outdated')).toBeInTheDocument();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Analyze' })); });
    await waitFor(() => expect(screen.queryByTestId('lesion-analysis-outdated')).toBeNull());
  });
});
