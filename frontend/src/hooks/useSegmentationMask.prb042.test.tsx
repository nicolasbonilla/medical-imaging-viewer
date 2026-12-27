/**
 * PRB-042 RC-170 (REQ-SAFE-074 (g)) — while the server classifies the regions of the open mask, the mask it makes replaces
 * the one on screen. A stroke, an undo or a redo made meanwhile was replaced with the rest, and the mask was shown as saved:
 * nothing changes it until the new one is loaded, and the view says why.
 */
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { act, render, renderHook, screen } from '@testing-library/react';

const get = vi.fn();
vi.mock('@/services/apiClient', () => ({ apiClient: { get: (...a: unknown[]) => get(...a), put: vi.fn() } }));

import '@/i18n/config';
import { useSegmentationMask } from './useSegmentationMask';
import { DrawingPausedNotice } from '@/components/DrawingPausedNotice';
import { useSegmentationStore } from '@/store/useSegmentationStore';

const stroke = (x: number, y: number) => ({ x, y, sliceIndex: 0, brushSize: 1, labelId: 1, erase: false });
const pause = (id: string, paused: boolean) => act(() => { useSegmentationStore.getState().setDrawingPaused(id, paused); });

async function openMask(id: string) {
  const buf = new ArrayBuffer(12 + 16);
  [1, 4, 4].forEach((n, i) => new DataView(buf).setUint32(4 * i, n, true));
  get.mockResolvedValue({ data: buf, headers: { 'x-mask-generation': '1' } });
  const { result } = renderHook(() => useSegmentationMask());
  await act(async () => { await result.current.loadMask(id); });
  return result;
}

beforeEach(() => { useSegmentationStore.setState({ drawingPausedOn: [], currentSegmentation: null } as never); });

describe('RC-170: nothing is drawn on a mask the server is about to replace', () => {
  it('rc170 prb042 a stroke, an undo and a redo change nothing while it is paused, and do again afterwards', async () => {
    const mask = await openMask('seg-1');
    const drawn = () => Array.from(mask.current.getSliceMask(0)!).filter((v) => v > 0).length;
    const draw = (x: number) => { let began = true;
      act(() => { began = mask.current.beginStroke(0); mask.current.paintStroke(stroke(x, x)); }); return began; };
    expect(draw(0)).toBe(true);
    draw(1);
    act(() => { mask.current.undo(); });
    expect(drawn()).toBe(1);                                   // one stroke drawn, one undone: both ways are possible

    pause('seg-1', true);
    expect(draw(3)).toBe(false);
    act(() => { expect(mask.current.undo()).toBe(false); expect(mask.current.redo()).toBe(false); });
    expect(drawn()).toBe(1);

    pause('seg-1', false);
    act(() => { expect(mask.current.redo()).toBe(true); });
    expect(drawn()).toBe(2);
    expect(draw(3)).toBe(true);
    expect(drawn()).toBe(3);
  });

  it('rc170 prb042 a stroke refused leaves the mask as saved: nothing is announced as not saved', async () => {
    const mask = await openMask('seg-1');
    pause('seg-1', true);
    act(() => { mask.current.beginStroke(0); mask.current.paintStroke(stroke(2, 2)); });
    expect(mask.current.state.isDirty).toBe(false);
    expect(mask.current.canUndo).toBe(false);
  });

  it('rc170 prb042 another segmentation, and a new one not stored yet, can be drawn meanwhile', async () => {
    const mask = await openMask('seg-2');
    pause('seg-1', true);
    act(() => { mask.current.paintStroke(stroke(2, 2)); });
    expect(mask.current.state.isDirty).toBe(true);
    act(() => { mask.current.initEmptyMask(1, 4, 4); });
    act(() => { mask.current.paintStroke(stroke(1, 1)); });
    expect(mask.current.state.isDirty).toBe(true);
  });

  it('rc170 prb042 the view says why, only for the open segmentation, and two can be paused at once', () => {
    useSegmentationStore.setState({ currentSegmentation: { segmentation_id: 'seg-1' } } as never);
    render(<DrawingPausedNotice />);
    expect(screen.queryByTestId('drawing-paused')).toBeNull();
    pause('seg-2', true);
    expect(screen.queryByTestId('drawing-paused')).toBeNull();
    pause('seg-1', true);
    expect(screen.getByTestId('drawing-paused')).toHaveTextContent(/drawing is paused until the classified mask is loaded/);
    pause('seg-2', false);
    expect(screen.getByTestId('drawing-paused')).toBeInTheDocument();
    pause('seg-1', false);
    expect(screen.queryByTestId('drawing-paused')).toBeNull();
    // the 2D view shows it beside Save
    expect(readFileSync(resolve(__dirname, '../components/ImageViewer2D.tsx'), 'utf-8')).toContain('<DrawingPausedNotice />');
  });
});
