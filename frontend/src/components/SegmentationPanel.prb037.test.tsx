/**
 * PRB-037 RC-157 (REQ-SAFE-078; items 1, 2) — unsaved brush strokes count as unsaved work everywhere:
 *  - the segmentation panel showed its "unsaved" dot, enabled Save and asked before closing only for label edits
 *    (the store's isDirty), never for brush strokes (hasUnsavedMaskChanges);
 *  - the 2D / 3D switch of the side panel unmounted the 2D view (and the mask in it) without asking.
 * The real panels; their data queries and sub-panels replaced.
 */
import React from 'react';
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

vi.mock('@niivue/niivue', async () => (await import('@/test/fakeNiivue')).niivueModule);
vi.mock('@/api/segmentation', () => ({
  segmentationAPI: {
    listSegmentationsByFileIds: vi.fn(async () => []),
    listSegmentations: vi.fn(async () => []),
    getSegmentation: vi.fn(),
    deleteSegmentation: vi.fn(),
  },
}));
vi.mock('./ClinicalToolsPanel', () => ({ ClinicalToolsPanel: () => null }));
vi.mock('./ConformalPanel', () => ({ ConformalPanel: () => null }));
vi.mock('./SegmentationList', () => ({ SegmentationList: () => null }));
vi.mock('@/hooks/usePatients', () => ({ usePatient: () => ({ data: null }), useMedicalHistory: () => ({ data: null }) }));
vi.mock('@/api/study', () => ({ studyAPI: new Proxy({}, { get: () => async () => [] }) }));
vi.mock('./LongitudinalCompare', () => ({ LongitudinalCompare: () => null }));
vi.mock('./SegmentationComparison', () => ({ SegmentationComparison: () => null }));

import '@/i18n/config';
import { SegmentationPanel } from './SegmentationPanel';
import ControlPanel from './ControlPanel';
import { useSegmentationStore } from '@/store/useSegmentationStore';
import { useViewerStore } from '@/store/useViewerStore';

const qc = () => new QueryClient({ defaultOptions: { queries: { retry: false } } });

function openSegmentation(strokes: boolean, labels = false) {
  useViewerStore.setState({ currentSeries: { id: 's', file_id: 'f.nii.gz' }, allFileIds: ['f.nii.gz'] } as never);
  useSegmentationStore.setState({
    activeSegmentation: {
      id: 'seg-1', patient_id: '', study_id: '', series_id: '', name: 'Lesions', segmentation_type: 'manual',
      ai_provenance: null, status: 'in_progress', progress_percentage: 0, slices_annotated: 0, total_slices: 10,
      created_by: 'u', labels: [{ id: 0, name: 'Background', color: '#000000', opacity: 0, visible: false }],
      created_at: 'T0', modified_at: 'T1',
    } as never,
    currentSegmentation: {
      segmentation_id: 'seg-1', file_id: 'f.nii.gz', total_slices: 10,
      metadata: { file_id: 'f.nii.gz', created_at: 'T0', modified_at: 'T1', labels: [] },
    } as never,
    hasUnsavedMaskChanges: strokes,
    isDirty: labels,
    isSaving: false,
  });
}

let confirm: ReturnType<typeof vi.spyOn>;
beforeEach(() => { confirm = vi.spyOn(window, 'confirm'); });
afterEach(() => { confirm.mockRestore(); });

describe('RC-157: brush strokes not saved are unsaved work in the segmentation panel', () => {
  it('rc157 strokes only: the unsaved dot shows and Save is enabled', () => {
    openSegmentation(true);
    render(<QueryClientProvider client={qc()}><SegmentationPanel /></QueryClientProvider>);
    expect(screen.getByTestId('segmentation-unsaved-dot')).toBeInTheDocument();
    expect(screen.getByTestId('segmentation-save-button')).not.toBeDisabled();
  });

  it('rc157 nothing unsaved: no dot, Save disabled', () => {
    openSegmentation(false);
    render(<QueryClientProvider client={qc()}><SegmentationPanel /></QueryClientProvider>);
    expect(screen.queryByTestId('segmentation-unsaved-dot')).toBeNull();
    expect(screen.getByTestId('segmentation-save-button')).toBeDisabled();
  });

  it('rc157 closing with strokes not saved asks; Cancel twice keeps the segmentation open', async () => {
    openSegmentation(true);
    confirm.mockReturnValue(false);
    render(<QueryClientProvider client={qc()}><SegmentationPanel /></QueryClientProvider>);
    fireEvent.click(screen.getByTitle(/close/i));
    await waitFor(() => expect(confirm).toHaveBeenCalledTimes(2));
    expect(useSegmentationStore.getState().currentSegmentation?.segmentation_id).toBe('seg-1');
  });

  it('rc157 closing with strokes not saved: OK saves first, and a failed save keeps it open', async () => {
    openSegmentation(true);
    confirm.mockReturnValue(true);
    const save = vi.fn(async () => false);
    useSegmentationStore.setState({ saveCallback: save } as never);
    render(<QueryClientProvider client={qc()}><SegmentationPanel /></QueryClientProvider>);
    fireEvent.click(screen.getByTitle(/close/i));
    await waitFor(() => expect(save).toHaveBeenCalledTimes(1));
    expect(useSegmentationStore.getState().currentSegmentation?.segmentation_id).toBe('seg-1');
  });
});

describe('RC-157: the 2D / 3D switch asks before dropping unsaved strokes', () => {
  beforeEach(() => {
    useViewerStore.getState().reset();
    useViewerStore.setState({ viewMode: '2d', currentSeries: { id: 's', name: 'f', format: 'nifti', file_id: 'f.nii.gz',
      total_slices: 4, metadata: { rows: 4, columns: 4, slices: 4 }, slices: [] } } as never);
  });

  it('rc157 3D with strokes not saved: asked; Cancel stays in 2D', () => {
    openSegmentation(true);
    useViewerStore.setState({ viewMode: '2d' } as never);
    confirm.mockReturnValue(false);
    render(<QueryClientProvider client={qc()}><ControlPanel /></QueryClientProvider>);
    fireEvent.click(screen.getByRole('button', { name: '3D' }));
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(useViewerStore.getState().viewMode).toBe('2d');
  });

  it('rc157 3D with nothing unsaved: not asked', () => {
    openSegmentation(false);
    useViewerStore.setState({ viewMode: '2d' } as never);
    render(<QueryClientProvider client={qc()}><ControlPanel /></QueryClientProvider>);
    fireEvent.click(screen.getByRole('button', { name: '3D' }));
    expect(confirm).not.toHaveBeenCalled();
    expect(useViewerStore.getState().viewMode).toBe('3d');
  });
});
