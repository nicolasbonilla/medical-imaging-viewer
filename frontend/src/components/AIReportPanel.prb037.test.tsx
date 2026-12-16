/**
 * PRB-037 RC-160 (REQ-SAFE-080; item 8) — the report is written from the SAVED segmentation and from every lesion
 * reading it names:
 *  - while the open segmentation has changes not saved, the report is not requested and the panel says why (the report
 *    described the stored mask while another one was on screen);
 *  - a lesion reading that cannot be read is named and the report is not requested (both reads ended in
 *    `.catch(() => null)`: the report was written without the lesion data, in silence).
 */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { render, screen, fireEvent, waitFor, act, cleanup } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const generateReport = vi.fn();
const analyzeLesions = vi.fn();
const getDISAssessment = vi.fn();
vi.mock('@/api/aiReport', () => ({
  aiReportAPI: {
    generateReport: (...a: unknown[]) => generateReport(...a),
    listTemplates: vi.fn(async () => [{ id: 'general', name: 'General', description: '' }]),
  },
}));
vi.mock('@/api/segmentation', () => ({
  segmentationAPI: {
    analyzeLesions: (...a: unknown[]) => analyzeLesions(...a),
    getDISAssessment: (...a: unknown[]) => getDISAssessment(...a),
  },
}));

import i18n from '@/i18n/config';
import { useSegmentationStore } from '@/store/useSegmentationStore';
import { AIReportPanel } from './AIReportPanel';

function renderPanel() {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false }, mutations: { retry: false } } });
  return render(<QueryClientProvider client={qc}><AIReportPanel /></QueryClientProvider>);
}

beforeEach(async () => {
  generateReport.mockReset();
  generateReport.mockResolvedValue({ report_id: 'r-1', content: 'Draft.', template_type: 'general', language: 'en',
    processing_time_ms: 5, model: null, ai_text: 'Draft.' });
  analyzeLesions.mockReset();
  analyzeLesions.mockResolvedValue({ total_count: 3 });
  getDISAssessment.mockReset();
  getDISAssessment.mockResolvedValue({ evaluation_status: 'not_evaluated' });
  useSegmentationStore.getState().setCurrentSegmentation({ segmentation_id: 'seg-7' } as never);
  useSegmentationStore.setState({ hasUnsavedMaskChanges: false, isDirty: false });
  await act(async () => { await i18n.changeLanguage('en'); });
});
afterEach(() => {
  cleanup();
  useSegmentationStore.getState().setCurrentSegmentation(null);
  useSegmentationStore.setState({ hasUnsavedMaskChanges: false, isDirty: false });
});

describe('RC-160: the report is of the saved segmentation, with all its lesion data', () => {
  it('rc160 strokes not saved: the report is not requested and the panel says to save first', async () => {
    useSegmentationStore.setState({ hasUnsavedMaskChanges: true });
    renderPanel();
    expect(screen.getByTestId('report-unsaved-segmentation')).toHaveTextContent(/not saved/);
    fireEvent.click(screen.getByTestId('report-generate-button'));
    await new Promise((r) => setTimeout(r, 30));
    expect(analyzeLesions).not.toHaveBeenCalled();
    expect(generateReport).not.toHaveBeenCalled();
  });

  it('rc160 a lesion analysis that cannot be read is named and no report is requested', async () => {
    analyzeLesions.mockRejectedValue(new Error('503'));
    renderPanel();
    fireEvent.click(screen.getByTestId('report-generate-button'));
    await waitFor(() => expect(screen.getByTestId('report-missing-lesion-data')).toHaveTextContent(/the lesion analysis/));
    expect(generateReport).not.toHaveBeenCalled();
  });

  it('rc160 with everything saved and read, the report is requested with the lesion data', async () => {
    renderPanel();
    fireEvent.click(screen.getByTestId('report-generate-button'));
    await waitFor(() => expect(generateReport).toHaveBeenCalledTimes(1));
    expect(generateReport.mock.calls[0][0].findings.lesion_analysis).toEqual({ total_count: 3 });
    expect(screen.queryByTestId('report-missing-lesion-data')).toBeNull();
  });
});
