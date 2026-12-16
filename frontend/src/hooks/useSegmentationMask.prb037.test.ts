/**
 * PRB-037 — the local mask (useSegmentationMask):
 *  RC-158 (REQ-SAFE-078; items 4, 5): strokes painted while a save is running stay "not saved"; a mask answer that
 *         arrives after another segmentation was opened (or a new one started) is discarded.
 *  RC-162 (REQ-SAFE-082; item 13): the brush paints exactly the voxels the cursor outline covers, square or circle.
 */
import { describe, it, expect, beforeEach, vi } from 'vitest';
import { renderHook, act } from '@testing-library/react';

const get = vi.fn();
const put = vi.fn();
vi.mock('@/services/apiClient', () => ({
  apiClient: { get: (...a: unknown[]) => get(...a), put: (...a: unknown[]) => put(...a) },
}));

import { useSegmentationMask } from './useSegmentationMask';
import { brushCovers, brushCursorOutline, brushRadius } from '@/utils/brushFootprint';

function loadBuffer(depth: number, height: number, width: number): ArrayBuffer {
  const buf = new ArrayBuffer(12 + depth * height * width);
  const dv = new DataView(buf);
  dv.setUint32(0, depth, true);
  dv.setUint32(4, height, true);
  dv.setUint32(8, width, true);
  return buf;
}

function deferred<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((r) => { resolve = r; });
  return { promise, resolve };
}

const stroke = (x: number, y: number, extra: Record<string, unknown> = {}) =>
  ({ x, y, sliceIndex: 0, brushSize: 1, labelId: 1, erase: false, ...extra });

describe('RC-158: the save and load of the local mask', () => {
  beforeEach(() => { get.mockReset(); put.mockReset(); });

  it('rc158 a stroke painted while the save runs stays not saved', async () => {
    get.mockResolvedValue({ data: loadBuffer(1, 4, 4), headers: { 'x-mask-generation': '1' } });
    const pending = deferred<{ data: { durable: boolean; generation: number } }>();
    put.mockReturnValue(pending.promise);
    const { result } = renderHook(() => useSegmentationMask());
    await act(async () => { await result.current.loadMask('seg-1'); });
    act(() => { result.current.paintStroke(stroke(0, 0)); });

    let saving!: Promise<boolean>;
    act(() => { saving = result.current.saveMask(); });
    act(() => { result.current.paintStroke(stroke(3, 3)); });            // painted during the save
    await act(async () => { pending.resolve({ data: { durable: true, generation: 2 } }); await saving; });
    expect(result.current.state.isDirty).toBe(true);
  });

  it('rc158 a save with no stroke during it marks the mask saved', async () => {
    get.mockResolvedValue({ data: loadBuffer(1, 4, 4), headers: { 'x-mask-generation': '1' } });
    put.mockResolvedValue({ data: { durable: true, generation: 2 } });
    const { result } = renderHook(() => useSegmentationMask());
    await act(async () => { await result.current.loadMask('seg-1'); });
    act(() => { result.current.paintStroke(stroke(0, 0)); });
    await act(async () => { await result.current.saveMask(); });
    expect(result.current.state.isDirty).toBe(false);
  });

  it('rc158 the answer of an earlier load arriving late is discarded', async () => {
    const first = deferred<unknown>();
    get.mockImplementationOnce(() => first.promise)
       .mockResolvedValueOnce({ data: loadBuffer(2, 3, 3), headers: { 'x-mask-generation': '7' } });
    const { result } = renderHook(() => useSegmentationMask());
    let firstLoad!: Promise<boolean>;
    act(() => { firstLoad = result.current.loadMask('seg-A'); });
    await act(async () => { await result.current.loadMask('seg-B'); });
    let ok = true;
    await act(async () => {
      first.resolve({ data: loadBuffer(1, 5, 5), headers: { 'x-mask-generation': '3' } });
      ok = await firstLoad;
    });
    expect(ok).toBe(false);
    expect(result.current.state.dimensions).toEqual({ depth: 2, height: 3, width: 3 });
  });

  it('rc158 a load still running when a new segmentation is started does not replace it', async () => {
    const first = deferred<unknown>();
    get.mockImplementationOnce(() => first.promise);
    const { result } = renderHook(() => useSegmentationMask());
    let load!: Promise<boolean>;
    act(() => { load = result.current.loadMask('seg-A'); });
    act(() => { result.current.initEmptyMask(2, 2, 2); });
    await act(async () => { first.resolve({ data: loadBuffer(1, 5, 5), headers: {} }); await load; });
    expect(result.current.state.dimensions).toEqual({ depth: 2, height: 2, width: 2 });
  });
});

describe('RC-162: the brush paints what the cursor shows', () => {
  for (const shape of ['square', 'circle'] as const) {
    for (const size of [1, 3, 5, 6]) {
      it('rc162 ' + `${shape} size ${size}: the painted voxels are exactly the cursor footprint`, () => {
        const { result } = renderHook(() => useSegmentationMask());
        act(() => { result.current.initEmptyMask(1, 16, 16); });
        act(() => { result.current.paintStroke(stroke(8, 8, { brushSize: size, brushShape: shape })); });
        const slice = result.current.getSliceMask(0)!;
        const r = brushRadius(size);
        for (let y = 0; y < 16; y++) {
          for (let x = 0; x < 16; x++) {
            expect(slice[y * 16 + x], `${x},${y}`).toBe(brushCovers(x - 8, y - 8, size, shape) ? 1 : 0);
          }
        }
        // the cursor outline encloses exactly those voxels (voxel centres inside the outline)
        const o = brushCursorOutline(8, 8, size, shape);
        for (let y = 0; y < 16; y++) {
          for (let x = 0; x < 16; x++) {
            const cx = x + 0.5, cy = y + 0.5;
            const inside = 'radius' in o
              ? Math.hypot(cx - o.cx, cy - o.cy) <= o.radius
              : cx >= o.left && cx <= o.left + o.width && cy >= o.top && cy <= o.top + o.height;
            if (shape === 'square' || r === 0) expect(inside, `${x},${y}`).toBe(slice[y * 16 + x] === 1);
            else if (slice[y * 16 + x] === 1) expect(inside, `${x},${y}`).toBe(true);
          }
        }
      });
    }
  }
});
