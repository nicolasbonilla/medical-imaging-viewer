/**
 * PRB-037 — the segmentation flow (useSegmentationData):
 *  RC-157 (REQ-SAFE-078; item 1): a segmentation that exists only in this browser, mounted again without its mask in
 *         memory, is closed with a notice — never a record of an assumed size (it was 256 x 256 x 1) on the server.
 *  RC-158 (REQ-SAFE-078; item 6): a second save while one runs does nothing (one record, not two).
 *  RC-160 (REQ-SAFE-080; item 7): a save updates the time of the last mask change the lesion table compares with.
 */
import React from 'react';
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { renderHook, act } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

const apiGet = vi.fn();
const apiPut = vi.fn();
vi.mock('@/services/apiClient', () => ({
  apiClient: { get: (...a: unknown[]) => apiGet(...a), put: (...a: unknown[]) => apiPut(...a), post: vi.fn() },
}));

const createSegmentation = vi.fn();
vi.mock('@/api/segmentation', () => ({
  segmentationAPI: {
    createSegmentation: (...a: unknown[]) => createSegmentation(...a),
    storeAiDraftOriginal: vi.fn(),
    deleteSegmentation: vi.fn(),
    getSegmentation: vi.fn(),
    listSegmentationsByFileIds: vi.fn().mockResolvedValue([]),
  },
}));

const toastWarning = vi.fn();
vi.mock('sonner', () => ({ toast: { warning: (...a: unknown[]) => toastWarning(...a), error: vi.fn(), success: vi.fn(), info: vi.fn() } }));

import { useSegmentationData } from './useSegmentationData';
import { useSegmentationStore } from '@/store/useSegmentationStore';
import { useViewerStore } from '@/store/useViewerStore';
import type { SegmentationResponse } from '@/types';

const FILE = 'patients/p1/studies/s1/flair.nii.gz';
const SHAPE = { rows: 4, columns: 5, slices: 3 };

function wrapper({ children }: { children: React.ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

function serverRecord(id = 'server-1'): SegmentationResponse {
  return {
    segmentation_id: id, file_id: FILE, total_slices: SHAPE.slices,
    metadata: { file_id: FILE, created_at: '2026-01-01T00:00:00Z', modified_at: '2026-01-01T00:00:00Z', labels: [] },
  } as unknown as SegmentationResponse;
}

function deferred<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((r) => { resolve = r; });
  return { promise, resolve };
}

beforeEach(() => {
  apiGet.mockReset();
  apiPut.mockReset();
  createSegmentation.mockReset();
  toastWarning.mockReset();
  apiPut.mockResolvedValue({ data: { durable: true, generation: 1 } });
  useSegmentationStore.getState().reset?.();
  useSegmentationStore.setState({ currentSegmentation: null, activeSegmentation: null });
  useViewerStore.setState({ currentStudyId: 's1', allFileIds: [], currentSeries: null });
});

describe('RC-157: a browser-only segmentation without its mask is closed, never stored at an assumed size', () => {
  it('rc157 mounted again without the mask in memory, it is closed with a notice and nothing is created', async () => {
    useSegmentationStore.setState({ currentSegmentation: { ...serverRecord('local-abc') } });
    const { result } = renderHook(() => useSegmentationData({}), { wrapper });
    expect(useSegmentationStore.getState().currentSegmentation).toBeNull();
    expect(toastWarning).toHaveBeenCalledTimes(1);
    await act(async () => { await result.current.saveSegmentation(); });
    expect(createSegmentation).not.toHaveBeenCalled();
    expect(apiPut).not.toHaveBeenCalled();
  });

  it('rc157 a new segmentation with its mask in memory stays open', () => {
    const { result } = renderHook(() => useSegmentationData({}), { wrapper });
    act(() => { result.current.createSegmentation(FILE, SHAPE); });
    expect(useSegmentationStore.getState().currentSegmentation?.segmentation_id).toMatch(/^local-/);
    expect(toastWarning).not.toHaveBeenCalled();
  });
});

describe('RC-158: one save at a time', () => {
  it('rc158 a second click on Save while the first runs creates no second record', async () => {
    const created = deferred<SegmentationResponse>();
    createSegmentation.mockReturnValue(created.promise);
    const { result } = renderHook(() => useSegmentationData({}), { wrapper });
    act(() => { result.current.createSegmentation(FILE, SHAPE); });
    let first!: Promise<boolean>;
    let second!: Promise<boolean>;
    act(() => {
      first = result.current.saveSegmentation();
      second = result.current.saveSegmentation();
    });
    expect(useSegmentationStore.getState().isSaving).toBe(true);
    await act(async () => { created.resolve(serverRecord()); await first; await second; });
    expect(await second).toBe(false);
    expect(createSegmentation).toHaveBeenCalledTimes(1);
    expect(apiPut).toHaveBeenCalledTimes(1);
    expect(useSegmentationStore.getState().isSaving).toBe(false);
    // the new record is created at the size of the mask in memory
    expect(createSegmentation.mock.calls[0][0]).toMatchObject({ image_shape: SHAPE });
  });

  it('rc158 a retry after a failed upload uploads to the record already created', async () => {
    createSegmentation.mockResolvedValue(serverRecord());
    apiPut.mockRejectedValueOnce(new Error('upload failed'));
    const { result } = renderHook(() => useSegmentationData({}), { wrapper });
    act(() => { result.current.createSegmentation(FILE, SHAPE); });
    await act(async () => { await result.current.saveSegmentation(); });
    await act(async () => { await result.current.saveSegmentation(); });
    expect(createSegmentation).toHaveBeenCalledTimes(1);
    expect(apiPut).toHaveBeenCalledTimes(2);
    expect(String(apiPut.mock.calls[1][0])).toContain('server-1');
  });
});

describe('RC-160: a save moves the time of the last mask change', () => {
  it('rc160 after a save the open segmentation carries a new modification time', async () => {
    const existing = serverRecord('seg-9');
    apiGet.mockResolvedValue({
      data: (() => { const b = new ArrayBuffer(12 + 60); const v = new DataView(b); v.setUint32(0, 3, true); v.setUint32(4, 4, true); v.setUint32(8, 5, true); return b; })(),
      headers: { 'x-mask-generation': '1' },
    });
    useSegmentationStore.setState({ currentSegmentation: existing });
    const { result } = renderHook(() => useSegmentationData({}), { wrapper });
    await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
    act(() => { result.current.segmentationMask.paintStroke({ x: 1, y: 1, sliceIndex: 0, brushSize: 1, labelId: 1, erase: false }); });
    await act(async () => { await result.current.saveSegmentation(); });
    const modified = useSegmentationStore.getState().currentSegmentation?.metadata?.modified_at;
    expect(modified).toBeTruthy();
    expect(Date.parse(modified as string)).toBeGreaterThan(Date.parse('2026-01-01T00:00:00Z'));
  });
});
