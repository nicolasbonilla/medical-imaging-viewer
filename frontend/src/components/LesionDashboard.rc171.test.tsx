/**
 * PRB-043 RC-171 (REQ-SAFE-088) — a CVS / PRL reading stays with the lesion it was made on:
 *  - the page sends only what the reader changed, and which lesions its table numbers;
 *  - after a classification the readings are drawn on the numbers the server gives, never on the earlier ones;
 *  - readings whose lesion changed are said to be waiting, and a reading for a table of other lesions is refused aloud.
 * Harness of LesionDashboard.prb037.test.tsx.
 */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';

const annotateLesions = vi.fn();
const classifyRegions = vi.fn();
const getDISAssessment = vi.fn();
const analyzeLesions = vi.fn();
vi.mock('@/api/segmentation', () => ({
  segmentationAPI: {
    getDISAssessment: (...a: unknown[]) => getDISAssessment(...a),
    analyzeLesions: (...a: unknown[]) => analyzeLesions(...a),
    confirmSegmentationReview: vi.fn(),
    getSegmentation: vi.fn(async () => ({ segmentation_id: 'seg-1', metadata: {} })),
    classifyRegions: (...a: unknown[]) => classifyRegions(...a),
    annotateLesions: (...a: unknown[]) => annotateLesions(...a),
    confirmAiReview: vi.fn(),
  },
}));
vi.mock('sonner', () => ({ toast: { loading: vi.fn(), success: vi.fn(), error: vi.fn() } }));

import { LesionDashboard } from './LesionDashboard';
import { useSegmentationStore } from '@/store/useSegmentationStore';
import { MAGNIMS_LESION_LABELS } from '@/types/segmentation';
import en from '@/i18n/locales/en.json';
import es from '@/i18n/locales/es.json';
import de from '@/i18n/locales/de.json';

const lesion = (n: number) => ({ lesion_id: n, region_id: 1, region: 'Periventricular', confidence: null, volume_mm3: 36,
  volume_ml: 0.036, voxel_count: 12, centroid: { z: n, y: n, x: n }, distances_mm: { to_ventricle: 1, to_cortex: 9, to_infratentorial: 30 } });
const table = (footprint: string, lesions: number) => ({
  segmentation_id: 'seg-1', method: 'msmask', total_classified: lesions, classification_summary: { Periventricular: lesions },
  lesions: Array.from({ length: lesions }, (_, i) => lesion(i + 1)), classified_lesion_footprint_sha256: footprint,
});
const reading = (lesion_id: number, cvs_status: string | null, prl_status: string | null = null) =>
  ({ lesion_id, cvs_status, prl_status, annotated_by: 'u-1' });
const counts = (positive: number) => ({ total_evaluated: positive, cvs_positive: positive, cvs_negative: 0, meets_select6: false });
const ANALYSIS = {
  segmentation_id: 'seg-1', lesions: [], total_count: 2, total_burden_mm3: 72, total_burden_ml: 0.072,
  regions: { Periventricular: { lesion_count: 2, total_volume_mm3: 72, total_volume_ml: 0.072 } },
  size_distribution: { small: 2, medium: 0, large: 0 }, unique_labels: [1],
};

function open(analysisData: Record<string, unknown>) {
  useSegmentationStore.setState({
    currentSegmentation: {
      segmentation_id: 'seg-1', file_id: 'f.nii.gz', total_slices: 2,
      metadata: { file_id: 'f.nii.gz', created_at: 'T0', modified_at: 'T1', labels: MAGNIMS_LESION_LABELS,
        analysis_data: { lesion_analysis: ANALYSIS, ...analysisData } },
    },
    activeSegmentation: { id: 'seg-1', labels: MAGNIMS_LESION_LABELS },
    hasUnsavedMaskChanges: false,
    maskDigestCallback: vi.fn().mockResolvedValue('ab'.repeat(32)),
    maskValuesCallback: vi.fn(() => [1]),
    reloadMaskCallback: vi.fn(async () => true),
  } as never);
  render(<LesionDashboard segmentationId="seg-1" />);
}

/** The drop-downs of the table, in order: CVS and PRL of lesion 1, CVS and PRL of lesion 2, ... */
const dropDowns = async () => (await screen.findAllByRole('combobox')).filter((e) =>
  Array.from((e as HTMLSelectElement).options).some((o) => o.value === 'indeterminate')) as HTMLSelectElement[];
const values = async () => (await dropDowns()).map((e) => e.value);
const wait = (ms: number) => act(async () => { vi.advanceTimersByTime(ms); });

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  for (const f of [annotateLesions, classifyRegions, getDISAssessment, analyzeLesions]) f.mockReset();
  getDISAssessment.mockResolvedValue({ segmentation_id: 'seg-1', evaluation_status: 'not_evaluated',
    not_evaluated_reason: 'segmentation_not_confirmed', message: 'Not evaluated', dis_criteria_version: 'McDonald 2024' });
  analyzeLesions.mockResolvedValue(ANALYSIS);
});
afterEach(() => { vi.useRealTimers(); });

describe('RC-171: a reading is sent for the lesion it was made on', () => {
  it('rc171 only what the reader changed is sent, with the lesions of the table on screen', async () => {
    annotateLesions.mockResolvedValue({ lesion_annotations: [reading(1, 'positive'), reading(2, null, 'negative')],
      cvs_summary: counts(1), prl_summary: null });
    open({ classification: table('aa', 2), lesion_annotations: [reading(1, 'positive')], cvs_summary: counts(1) });
    expect(await values()).toEqual(['positive', '', '', '']);
    fireEvent.change((await dropDowns())[3], { target: { value: 'negative' } });
    await wait(1100);
    await waitFor(() => expect(annotateLesions).toHaveBeenCalledTimes(1));
    expect(annotateLesions).toHaveBeenCalledWith('seg-1', [{ lesion_id: 2, prl_status: 'negative' }], 'aa');
    await waitFor(async () => expect(await values()).toEqual(['positive', '', '', 'negative']));
  });

  it('rc171 what the server stored is what is shown, also the reading of another session', async () => {
    annotateLesions.mockResolvedValue({ lesion_annotations: [reading(1, 'indeterminate'), reading(2, 'positive')],
      cvs_summary: counts(1), prl_summary: null });
    open({ classification: table('aa', 2), lesion_annotations: [] });
    fireEvent.change((await dropDowns())[2], { target: { value: 'positive' } });
    await wait(1100);
    await waitFor(async () => expect(await values()).toEqual(['indeterminate', '', 'positive', '']));
    expect(useSegmentationStore.getState().currentSegmentation?.metadata?.analysis_data?.lesion_annotations).toHaveLength(2);
  });

  it('rc171 a reading chosen while another one is being stored is stored too', async () => {
    let answer: (v: unknown) => void = () => {};
    annotateLesions.mockImplementationOnce(() => new Promise((resolve) => { answer = resolve; }))
      .mockResolvedValue({ lesion_annotations: [reading(1, 'positive'), reading(2, 'negative')], cvs_summary: null, prl_summary: null });
    open({ classification: table('aa', 2) });
    fireEvent.change((await dropDowns())[0], { target: { value: 'positive' } });
    await wait(1100);
    fireEvent.change((await dropDowns())[2], { target: { value: 'negative' } });
    await act(async () => { answer({ lesion_annotations: [reading(1, 'positive')], cvs_summary: null, prl_summary: null }); });
    expect(await values()).toEqual(['positive', '', 'negative', '']);
    await wait(1100);
    await waitFor(() => expect(annotateLesions).toHaveBeenCalledTimes(2));
    expect(annotateLesions.mock.calls[1][1]).toEqual([{ lesion_id: 2, cvs_status: 'negative' }]);
  });

  it('rc171 a table of other lesions: the reading is refused aloud and undone', async () => {
    annotateLesions.mockRejectedValue(Object.assign(new Error('Conflict'), { response: { status: 409, data: { detail: 'x' } } }));
    open({ classification: table('aa', 1) });
    fireEvent.change((await dropDowns())[0], { target: { value: 'positive' } });
    await wait(1100);
    await waitFor(() => expect(screen.getByTestId('lesion-annotation-error')).toHaveTextContent(/lesions changed after this table was made/));
    expect(await values()).toEqual(['', '']);
  });
});

describe('RC-171: after a classification each reading is on its own lesion', () => {
  it('rc171 the readings are drawn on the numbers the server gives, and one chosen a moment ago is stored before', async () => {
    const order: string[] = [];
    annotateLesions.mockImplementation(async () => { order.push('reading');
      return { lesion_annotations: [reading(1, 'positive', 'negative')], cvs_summary: counts(1), prl_summary: null }; });
    classifyRegions.mockImplementation(async () => { order.push('classification');
      return { ...table('bb', 2), mask_updated: false, labels_updated: false, lesion_annotations: [reading(2, 'positive', 'negative')],
        cvs_summary: counts(1), prl_summary: null, readings_waiting: 0 }; });
    open({ classification: table('aa', 1), lesion_annotations: [reading(1, 'positive')], cvs_summary: counts(1) });
    fireEvent.change((await dropDowns())[1], { target: { value: 'negative' } });
    fireEvent.click(screen.getByRole('button', { name: /classify/i }));
    await waitFor(async () => expect(await values()).toEqual(['', '', 'positive', 'negative']));
    expect(order).toEqual(['reading', 'classification']);
    expect(annotateLesions.mock.calls[0][2]).toBe('aa');
    await wait(1100);
    expect(annotateLesions).toHaveBeenCalledTimes(1);                       // not sent again for the new table
    // and the next reading says which lesions it is for
    fireEvent.change((await dropDowns())[0], { target: { value: 'negative' } });
    await wait(1100);
    await waitFor(() => expect(annotateLesions).toHaveBeenCalledTimes(2));
    expect(annotateLesions.mock.calls[1][2]).toBe('bb');
  });

  it('rc171 readings whose lesion changed are said to be waiting, and are not counted', async () => {
    open({ classification: table('aa', 1), lesion_annotations: [], cvs_summary: null, prl_summary: null, readings_waiting: 3 });
    expect(await screen.findByTestId('readings-waiting')).toHaveTextContent(/not shown or counted/);
    expect(screen.queryByTestId('cvs-prl-readings')).toBeNull();
  });

  it('rc171 both messages exist in the three languages, with how many readings wait', () => {
    for (const { lesions } of [en, es, de]) {
      expect(lesions.readingsWaiting).toContain('{{n}}');
      expect(lesions.readingsOfOtherLesions.length).toBeGreaterThan(80);
    }
    expect(new Set([en, es, de].map((l) => l.lesions.readingsWaiting)).size).toBe(3);
    expect(new Set([en, es, de].map((l) => l.lesions.readingsOfOtherLesions)).size).toBe(3);
  });

  it('rc171 nothing waiting: no notice', async () => {
    open({ classification: table('aa', 1), lesion_annotations: [reading(1, 'positive')], cvs_summary: counts(1), readings_waiting: 0 });
    expect(await screen.findByTestId('cvs-prl-readings')).toBeInTheDocument();
    expect(screen.queryByTestId('readings-waiting')).toBeNull();
  });
});
