/**
 * PRB-041 (RC-151, REQ-SAFE-074) — the region classification that could not be stored is said on screen.
 *
 * The server answered `durable: false` (the classified mask was kept as a temporary copy) and, since PRB-041,
 * `regions_recorded: false` (the mask is saved, its classification record is not); the card showed neither.
 */
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';

const classifyRegions = vi.fn();
vi.mock('@/api/segmentation', () => ({
  segmentationAPI: {
    getDISAssessment: vi.fn().mockRejectedValue(new Error('offline')),
    analyzeLesions: vi.fn().mockRejectedValue(new Error('offline')),
    confirmSegmentationReview: vi.fn(),
    getSegmentation: vi.fn().mockResolvedValue({ segmentation_id: 'seg-1', metadata: {} }),
    classifyRegions: (...a: unknown[]) => classifyRegions(...a),
    annotateLesions: vi.fn(),
    confirmAiReview: vi.fn(),
  },
}));
vi.mock('sonner', () => ({ toast: { loading: vi.fn(), success: vi.fn(), error: vi.fn() } }));

import { LesionDashboard } from './LesionDashboard';
import { useSegmentationStore } from '@/store/useSegmentationStore';
import en from '@/i18n/locales/en.json';
import es from '@/i18n/locales/es.json';
import de from '@/i18n/locales/de.json';

const LABELS = [{ id: 0, name: 'Background', color: '#000000', opacity: 0, visible: false },
                { id: 1, name: 'Lesion', color: '#FF0000', opacity: 0.5, visible: true }];
const RESULT = {
  segmentation_id: 'seg-1', method: 'geometric', lesions: [], total_classified: 1,
  classification_summary: { Periventricular: 1 }, thresholds_mm: {}, processing_time_ms: 5, mask_updated: true,
  labels_updated: true, durable: true,
};

async function classifyWith(result: Record<string, unknown>) {
  classifyRegions.mockResolvedValue({ ...RESULT, ...result });
  render(<LesionDashboard segmentationId="seg-1" />);
  fireEvent.click(screen.getByRole('button', { name: /Auto-Classify Regions/ }));
  await waitFor(() => expect(screen.getByText('geometric')).toBeInTheDocument());
}

beforeEach(() => {
  classifyRegions.mockReset();
  useSegmentationStore.setState({
    currentSegmentation: { segmentation_id: 'seg-1', file_id: 'f.nii.gz', total_slices: 10,
      metadata: { file_id: 'f.nii.gz', created_at: 'T0', modified_at: 'T1', labels: LABELS, analysis_data: null } } as any,
    activeSegmentation: { id: 'seg-1', patient_id: '', study_id: '', series_id: '', file_id: 'f.nii.gz', name: 'S',
      segmentation_type: 'manual', status: 'in_progress', progress_percentage: 0, slices_annotated: 0, total_slices: 10,
      created_by: 'u', created_at: 'T0', modified_at: 'T1', labels: LABELS } as any,
    labelVisibility: { 0: false, 1: true }, activeLabel: 1, isDirty: false, hasUnsavedMaskChanges: false,
    maskDigestCallback: vi.fn(), reloadMaskCallback: vi.fn().mockResolvedValue(undefined),
  } as never);
});

describe('PRB-041: a classification that was not stored', () => {
  it('rc151 prb041 the card says that the record of the classification was not stored', async () => {
    await classifyWith({ regions_recorded: false });
    expect(screen.getByTestId('classification-not-stored')).toHaveTextContent(en.classify.recordNotStored);
  });

  it('rc151 prb041 the card says that the classified mask was not saved', async () => {
    await classifyWith({ durable: false, mask_storage: 'local' });
    expect(screen.getByTestId('classification-not-stored')).toHaveTextContent(en.classify.maskNotStored);
  });

  it('rc151 prb041 nothing is said when both were stored', async () => {
    await classifyWith({});
    expect(screen.queryByTestId('classification-not-stored')).not.toBeInTheDocument();
  });

  it('rc151 prb041 the two notices exist in the three languages', () => {
    const texts = [en, es, de].flatMap((l) => [l.classify.maskNotStored, l.classify.recordNotStored]);
    expect(texts.every((s) => s.length > 40)).toBe(true);
    expect(new Set(texts).size).toBe(6);
  });
});
