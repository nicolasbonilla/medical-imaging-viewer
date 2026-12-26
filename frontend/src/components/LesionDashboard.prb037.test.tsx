/**
 * PRB-037 RC-160 (REQ-SAFE-080; items 7, 15) — the lesion table never looks current when it is not, and a reading that
 * was not stored is never shown as stored:
 *  - the table is marked "Outdated" while the open mask has strokes not saved (it is the table of the saved mask);
 *  - a CVS / PRL reading the server did not store is said so and the drop-down goes back to the stored value (it kept
 *    the unsaved value with no warning).
 * Harness of LesionDashboard.prb031.test.tsx.
 */
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor, act } from '@testing-library/react';

const annotateLesions = vi.fn();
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
    annotateLesions: (...a: unknown[]) => annotateLesions(...a),
    confirmAiReview: vi.fn(),
  },
}));
vi.mock('sonner', () => ({ toast: { loading: vi.fn(), success: vi.fn(), error: vi.fn() } }));

import { LesionDashboard } from './LesionDashboard';
import { useSegmentationStore } from '@/store/useSegmentationStore';
import { MAGNIMS_LESION_LABELS } from '@/types/segmentation';

const DIGEST = 'ab'.repeat(32);
const ANALYSIS = {
  segmentation_id: 'seg-1',
  lesions: [{ id: 1, label_id: 1, region: 'Periventricular', voxel_count: 12, volume_mm3: 36, volume_ml: 0.036,
    size_category: 'small', centroid: { z: 3, y: 3, x: 3 }, bounding_box: {} }],
  total_count: 1, total_burden_mm3: 36, total_burden_ml: 0.036,
  regions: { Periventricular: { lesion_count: 1, total_volume_mm3: 36, total_volume_ml: 0.036 } },
  size_distribution: { small: 1, medium: 0, large: 0 }, unique_labels: [1],
};
const STORED = MAGNIMS_LESION_LABELS.filter((l) => l.id !== 0).map(({ id, name, color }) => ({ id, name, color }));
const NOT_CONFIRMED = {
  segmentation_id: 'seg-1', evaluation_status: 'not_evaluated', not_evaluated_reason: 'segmentation_not_confirmed',
  message: 'Not evaluated: requires clinician review of the segmentation.', dis_criteria_version: 'McDonald 2024',
  segmentation_review: { status: 'unconfirmed', source: 'origin_not_recorded', reviewed_by: null, reviewed_at: null,
    reviewed_mask_sha256: null, current_mask_sha256: DIGEST },
  regions: { classified: true, label_scheme: 'magnims', method: 'msmask', removed_small_components: null,
    geometric_region_count: 0, geometric_regions: [], stored_labels: STORED },
};
const GRID = { width: 4, height: 4, depth: 2 };
const VOLUME = new Uint8Array(4 * 4 * 2);

function seedOpen(over: Record<string, unknown>) {
  useSegmentationStore.setState({
    currentSegmentation: {
      segmentation_id: 'seg-1', file_id: 'f.nii.gz', total_slices: 2,
      metadata: { file_id: 'f.nii.gz', created_at: 'T0', modified_at: 'T1', labels: MAGNIMS_LESION_LABELS,
        analysis_data: { lesion_analysis: ANALYSIS } },
    } as any,
    activeSegmentation: { id: 'seg-1', labels: MAGNIMS_LESION_LABELS } as any,
    labelVisibility: Object.fromEntries(MAGNIMS_LESION_LABELS.map((l) => [l.id, l.id !== 0])),
    isOverlayVisible: true,
    lesionOpacity: 0.6,
    maskDigestCallback: vi.fn().mockResolvedValue(DIGEST),
    maskValuesCallback: vi.fn(() => [1, 2, 3, 4]),
    hasUnsavedMaskChanges: false,
    reloadMaskCallback: vi.fn(async () => true),
    overlayOnScreen: 'seg-1',
    overlayImageOnScreen: { segmentationId: 'seg-1', imageFileId: 'f.nii.gz', image: GRID, mask: GRID },
    zoneMapVisible: false, zoneMapOpacity: 0.3, zoneMapMask: VOLUME, zoneMapDims: GRID,
    longitudinalVisible: false, longitudinalTp1Mask: VOLUME, longitudinalTp1Dims: GRID,
    longitudinalTp2Mask: VOLUME, longitudinalTp2Dims: GRID,
    longitudinalSubtractionVisible: false, longitudinalSubtractionVolume: VOLUME, longitudinalSubtractionDims: GRID,
    conformalVisible: false, conformalStatusMask: VOLUME, conformalDims: GRID,
    ...over,
  } as never);
}

const CLASSIFICATION = {
  segmentation_id: 'seg-1', method: 'msmask', total_classified: 1, classification_summary: { Periventricular: 1 },
  lesions: [{ lesion_id: 1, region_id: 1, region: 'Periventricular', confidence: null, volume_mm3: 36, volume_ml: 0.036,
    voxel_count: 12, centroid: { z: 3, y: 3, x: 3 }, distances_mm: { to_ventricle: 1, to_cortex: 9, to_infratentorial: 30 } }],
};

beforeEach(() => {
  for (const f of [getDISAssessment, analyzeLesions, confirmSegmentationReview, annotateLesions]) f.mockReset();
  getDISAssessment.mockResolvedValue(NOT_CONFIRMED);
  analyzeLesions.mockResolvedValue(ANALYSIS);
});

describe('RC-160: the lesion table says when it is not of the mask on screen', () => {
  it('rc160 strokes not saved on the open mask: the table is marked outdated', async () => {
    seedOpen({ hasUnsavedMaskChanges: true });
    render(<LesionDashboard segmentationId="seg-1" />);
    expect(await screen.findByTestId('lesion-analysis-outdated')).toHaveTextContent('Outdated');
  });

  it('rc160 nothing unsaved and no save since the analysis: not marked', async () => {
    seedOpen({});
    render(<LesionDashboard segmentationId="seg-1" />);
    await screen.findByText(/Lesion Analysis/);
    await new Promise((r) => setTimeout(r, 20));
    expect(screen.queryByTestId('lesion-analysis-outdated')).toBeNull();
  });
});

describe('RC-160: a CVS / PRL reading that was not stored is said so and undone on screen', () => {
  function seedClassified() {
    seedOpen({});
    const cur = useSegmentationStore.getState().currentSegmentation as unknown as { metadata: Record<string, unknown> };
    const analysisData = { lesion_analysis: ANALYSIS, classification: CLASSIFICATION,
      lesion_annotations: [{ lesion_id: 1, cvs_status: 'negative', prl_status: null, annotated_by: 'manual' }] };
    useSegmentationStore.setState({
      currentSegmentation: { ...cur, metadata: { ...cur.metadata, analysis_data: analysisData } },
    } as never);
  }

  it('rc160 the server refuses: the error is shown and the stored value comes back', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      annotateLesions.mockRejectedValue(Object.assign(new Error('Request failed'), { response: { data: { detail: 'not stored' } } }));
      seedClassified();
      render(<LesionDashboard segmentationId="seg-1" />);
      const cvs = (await screen.findAllByRole('combobox'))[0] as HTMLSelectElement;
      expect(cvs.value).toBe('negative');
      fireEvent.change(cvs, { target: { value: 'positive' } });
      expect(cvs.value).toBe('positive');
      await act(async () => { vi.advanceTimersByTime(1100); });
      await waitFor(() => expect(screen.getByTestId('lesion-annotation-error')).toHaveTextContent(/not saved.*not stored/));
      expect(cvs.value).toBe('negative');
    } finally {
      vi.useRealTimers();
    }
  });

  it('rc160 the server stores it: no error and the new value stays', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      annotateLesions.mockResolvedValue({ cvs_summary: null, prl_summary: null,
        lesion_annotations: [{ lesion_id: 1, cvs_status: 'positive', prl_status: null }] });
      seedClassified();
      render(<LesionDashboard segmentationId="seg-1" />);
      const cvs = (await screen.findAllByRole('combobox'))[0] as HTMLSelectElement;
      fireEvent.change(cvs, { target: { value: 'positive' } });
      await act(async () => { vi.advanceTimersByTime(1100); });
      await waitFor(() => expect(annotateLesions).toHaveBeenCalledTimes(1));
      expect(screen.queryByTestId('lesion-annotation-error')).toBeNull();
      expect(cvs.value).toBe('positive');
    } finally {
      vi.useRealTimers();
    }
  });
});
