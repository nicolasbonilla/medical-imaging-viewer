/**
 * PRB-043 RC-171 (REQ-SAFE-088) — a CVS / PRL reading stays with the lesion it was made on:
 *  - the page sends only what the reader changed, and which lesions its table numbers;
 *  - after a classification the readings are drawn on the numbers the server gives, never on the earlier ones;
 *  - readings whose lesion changed are said to be waiting, and a reading for a table of other lesions is refused aloud;
 *  - a lesion has one number in the panel, the one of the Lesion Table, and its slice is one click away;
 *  - what the panel shows is what the page holds, whole (after a save: hooks/useSegmentationData.rc171.test.tsx).
 * Harness of LesionDashboard.prb037.test.tsx.
 */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';

const annotateLesions = vi.fn();
const classifyRegions = vi.fn();
const getDISAssessment = vi.fn();
const analyzeLesions = vi.fn();
const getSegmentation = vi.fn();
vi.mock('@/api/segmentation', () => ({
  segmentationAPI: {
    getDISAssessment: (...a: unknown[]) => getDISAssessment(...a),
    analyzeLesions: (...a: unknown[]) => analyzeLesions(...a),
    confirmSegmentationReview: vi.fn(),
    getSegmentation: (...a: unknown[]) => getSegmentation(...a),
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

const goToSlice = vi.fn();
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
  render(<LesionDashboard segmentationId="seg-1" onNavigateToSlice={goToSlice} />);
}

/** The drop-downs of the table, in order: CVS and PRL of lesion 1, CVS and PRL of lesion 2, ... */
const dropDowns = async () => (await screen.findAllByRole('combobox')).filter((e) =>
  Array.from((e as HTMLSelectElement).options).some((o) => o.value === 'indeterminate')) as HTMLSelectElement[];
const values = async () => (await dropDowns()).map((e) => e.value);
const wait = (ms: number) => act(async () => { vi.advanceTimersByTime(ms); });

beforeEach(() => {
  vi.useFakeTimers({ shouldAdvanceTime: true });
  for (const f of [annotateLesions, classifyRegions, getDISAssessment, analyzeLesions, getSegmentation, goToSlice]) f.mockReset();
  getSegmentation.mockResolvedValue({ segmentation_id: 'seg-1', metadata: {} });
  useSegmentationStore.setState({ selectedLesion: null } as never);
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

describe('RC-171: a lesion has one number in the panel', () => {
  // by volume: the lesion of slice 3 is number 1 of the Lesion Table, and number 2 of the classification
  const row = (id: number, slice: number, voxels: number) => ({ id, label_id: 1, region: 'Periventricular', voxel_count: voxels,
    volume_mm3: 3 * voxels, volume_ml: 0.003 * voxels, size_category: 'small', centroid: { z: slice, y: slice, x: slice } });
  const twoLesions = { ...table('aa', 2), lesions: [lesion(1), { ...lesion(2), voxel_count: 40, volume_mm3: 120 }] };
  const rows = () => screen.getAllByTestId('classified-lesion').map((r) => r.querySelector('td')!.textContent);

  it('rc171 the table with the drop-downs shows the number of the Lesion Table, the slice and the size', async () => {
    annotateLesions.mockResolvedValue({ lesion_annotations: [reading(2, 'positive')], cvs_summary: counts(1), prl_summary: null });
    open({ lesion_analysis: { ...ANALYSIS, lesions: [row(1, 2, 40), row(2, 1, 12)] }, classification: twoLesions });
    expect(rows()).toEqual(['2slice 2 · 36 mm³', '1slice 3 · 120 mm³']);
    // lesion 1 of the panel is number 2 of the classification: that number is only what is sent
    fireEvent.change(screen.getByLabelText('CVS of lesion 1 (slice 3)'), { target: { value: 'positive' } });
    await wait(1100);
    await waitFor(() => expect(annotateLesions).toHaveBeenCalledTimes(1));
    expect(annotateLesions.mock.calls[0][1]).toEqual([{ lesion_id: 2, cvs_status: 'positive' }]);
  });

  it('rc171 a click shows that lesion on the image, as in the Lesion Table', async () => {
    open({ lesion_analysis: { ...ANALYSIS, lesions: [row(1, 2, 40), row(2, 1, 12)] }, classification: twoLesions });
    fireEvent.click(screen.getAllByTestId('classified-lesion')[1].querySelector('button')!);
    expect(goToSlice).toHaveBeenCalledWith(2);
    expect(useSegmentationStore.getState().selectedLesion?.id).toBe(1);
    expect(screen.getAllByTestId('classified-lesion')[1].className).toMatch(/bg-amber/);
  });

  it('rc171 a lesion that is not in the Lesion Table has no number, and its slice can be opened', async () => {
    open({ lesion_analysis: { ...ANALYSIS, lesions: [row(1, 2, 41)] }, classification: twoLesions });
    expect(rows()).toEqual(['—slice 2 · 36 mm³', '—slice 3 · 120 mm³']);
    fireEvent.click(screen.getAllByTestId('classified-lesion')[0].querySelector('button')!);
    expect(goToSlice).toHaveBeenCalledWith(1);
    expect(useSegmentationStore.getState().selectedLesion).toBeNull();
  });

  it('rc171 nothing is chosen on a table that is about to be replaced', async () => {
    let answer: (v: unknown) => void = () => {};
    classifyRegions.mockImplementation(() => new Promise((resolve) => { answer = resolve; }));
    open({ classification: table('aa', 1) });
    fireEvent.click(screen.getByRole('button', { name: /classify/i }));
    await waitFor(() => expect(classifyRegions).toHaveBeenCalled());
    expect((await dropDowns()).every((e) => e.disabled)).toBe(true);
    await act(async () => { answer({ ...table('bb', 1), mask_updated: false, labels_updated: false, lesion_annotations: [] }); });
    await waitFor(async () => expect((await dropDowns()).some((e) => e.disabled)).toBe(false));
  });
});

describe('RC-171: the panel shows what the page holds, whole', () => {
  // The readings are numbered by the classification stored with them. After a save or a conflict the page takes both from the
  // server (hooks/useSegmentationData.rc171.test.tsx): what is not there any more is not left on screen beside the rest.
  it('rc171 a table and a classification that are not there any more go from the panel', async () => {
    open({ classification: table('aa', 1), lesion_annotations: [reading(1, 'positive')], cvs_summary: counts(1) });
    expect(await values()).toEqual(['positive', '']);
    expect(screen.getByText('T2 Lesion Load')).toBeInTheDocument();
    const cur = useSegmentationStore.getState().currentSegmentation!;
    act(() => { useSegmentationStore.getState().setCurrentSegmentation({ ...cur, metadata: { ...cur.metadata,
      analysis_data: { readings_waiting: 1 } } } as never); });
    expect(screen.queryAllByTestId('classified-lesion')).toHaveLength(0);
    expect(screen.queryByText('T2 Lesion Load')).toBeNull();
    expect(screen.getByTestId('readings-waiting')).toBeInTheDocument();
  });
});

describe('RC-171: the readings that wait', () => {
  it('rc171 reading one lesion does not silence the notice of the others', async () => {
    annotateLesions.mockResolvedValue({ lesion_annotations: [reading(1, 'positive')], cvs_summary: counts(1), prl_summary: null,
      readings_waiting: 2 });
    open({ classification: table('aa', 1), lesion_annotations: [], readings_waiting: 2 });
    fireEvent.change((await dropDowns())[0], { target: { value: 'positive' } });
    await wait(1100);
    await waitFor(() => expect(annotateLesions).toHaveBeenCalledTimes(1));
    expect(screen.getByTestId('readings-waiting')).toBeInTheDocument();
    expect(useSegmentationStore.getState().currentSegmentation?.metadata?.analysis_data?.readings_waiting).toBe(2);
  });

  it('rc171 a person puts them aside, with a click', async () => {
    annotateLesions.mockResolvedValue({ lesion_annotations: [reading(1, 'positive')], cvs_summary: counts(1), prl_summary: null,
      readings_waiting: 0 });
    open({ classification: table('aa', 1), lesion_annotations: [reading(1, 'positive')], readings_waiting: 2 });
    await act(async () => { fireEvent.click(screen.getByTestId('put-waiting-aside')); });
    expect(annotateLesions).toHaveBeenCalledWith('seg-1', [], 'aa', true);
    await waitFor(() => expect(screen.queryByTestId('readings-waiting')).toBeNull());
  });

  it('rc171 not before the regions are classified: the ones that wait may be of lesions that are there', async () => {
    open({ classification: table('aa', 1), lesion_annotations: [], readings_waiting: 2, analysis_mask_modified_at: 'T0' });
    expect(screen.getByTestId('readings-waiting')).toBeInTheDocument();
    expect(screen.queryByTestId('put-waiting-aside')).toBeNull();
  });
});
